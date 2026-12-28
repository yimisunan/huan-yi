import os
import json
import re
import time
import uuid
import threading
from pathlib import Path
from urllib.parse import urlsplit, quote as url_quote
import requests
import copy
import hashlib
import io
import queue
from collections import OrderedDict, deque
import webbrowser
from threading import Timer
from flask import Flask, request, send_file, jsonify, abort, Response


try:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
except NameError:
    BASE_DIR = os.getcwd()
CONFIG_FILE = os.path.join(BASE_DIR, 'voice_config.json')
FISH_KEY_CACHE_FILE = os.path.join(BASE_DIR, '.cache', 'fish_api_key.json')
PHONEME_MAP_FILE = os.path.join(BASE_DIR, 'txt文件', 'character_phoneme_map.json')
TTS_MAX_TEXT_LENGTH = 12000
TEMP_AUDIO_MAX_AGE_SECONDS = 6 * 60 * 60
FILE_WRITE_LOCK = threading.RLock()
FISH_HTTP_CONNECT_TIMEOUT = 10
FISH_HTTP_READ_TIMEOUT_PAID = 50
FISH_HTTP_READ_TIMEOUT_FREE = 75
FISH_HTTP_TIMEOUT = (FISH_HTTP_CONNECT_TIMEOUT, FISH_HTTP_READ_TIMEOUT_PAID)
TTS_WAIT_SECONDS = 90
TTS_STREAM_FIRST_TIMEOUT_PAID = 50
TTS_STREAM_FIRST_TIMEOUT_FREE = 75
TTS_STREAM_FIRST_TIMEOUT = TTS_STREAM_FIRST_TIMEOUT_FREE
TTS_STREAM_CHUNK_TIMEOUT = 35
_VERIFIED_DISK_KEYS = {}
_VERIFIED_DISK_KEYS_MAX = 512
_VERIFIED_DISK_LOCK = threading.Lock()
TTS_CACHE_MAX_BYTES = 32 * 1024 * 1024
TTS_CACHE_MAX_ENTRIES = 96
TTS_DISK_CACHE_DIR = os.path.join(BASE_DIR, '.cache', 'tts_audio')
TTS_DISK_CACHE_MAX_BYTES = 48 * 1024 * 1024
TTS_DISK_CACHE_PAID_MAX_BYTES = 32 * 1024 * 1024
TTS_DISK_CACHE_FREE_MAX_BYTES = 16 * 1024 * 1024
TTS_DISK_CACHE_LOCK = threading.Lock()
TTS_STATE_LOCK = threading.Lock()
TTS_SLOTS = threading.BoundedSemaphore(6)
TTS_PREFETCH_SLOTS = threading.BoundedSemaphore(4)
TTS_CACHE = OrderedDict()
TTS_CACHE_PAID_KEYS = set()
TTS_CACHE_TURN_TAGS = {}
TTS_INFLIGHT = {}
TTS_CACHE_BYTES = 0
_TTS_LIVE_ACTIVE = 0
TTS_DIAG_LOCK = threading.Lock()
TTS_DIAG_RING = deque(maxlen=64)
_DIAG_SECRET_RE = re.compile(r'(?:Bearer\s+[A-Za-z0-9._~+/-]{6,}|(?:api[_-]?key|token)\s*[:=]\s*["\']?[A-Za-z0-9._~+/-]{6,}["\']?)', re.I)
_HEX64_RE = re.compile(r'^[0-9a-f]{64}$')

_ORIG_REQUESTS_POST = requests.post
_ORIG_REQUESTS_GET = requests.get
_FISH_SESSION_LOCK = threading.Lock()


def _create_fish_http_session():
    sess = requests.Session()
    adapter = requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=12)
    sess.mount('https://', adapter)
    sess.mount('http://', adapter)
    return sess


_FISH_HTTP_SESSION = _create_fish_http_session()

_FISH_RATE_LOCK = threading.Lock()
_FISH_429_COOLDOWN_UNTIL = 0.0
_FISH_429_STREAK = 0
_FISH_AIMD_MIN = 1
_FISH_AIMD_MAX = 4
_FISH_AIMD_DEFAULT = 4
_FISH_AIMD_LIMIT = _FISH_AIMD_DEFAULT
_FISH_AIMD_OK_STREAK = 0
_FISH_AIMD_RECOVER_STREAK = 6


def _reset_fish_http_session():
    global _FISH_HTTP_SESSION
    with _FISH_SESSION_LOCK:
        old = _FISH_HTTP_SESSION
        _FISH_HTTP_SESSION = _create_fish_http_session()
    try:
        old.close()
    except Exception:
        pass


def _fish_http_post(*args, **kwargs):
    if requests.post is not _ORIG_REQUESTS_POST:
        return requests.post(*args, **kwargs)
    with _FISH_SESSION_LOCK:
        sess = _FISH_HTTP_SESSION
    return sess.post(*args, **kwargs)


def _fish_http_get(*args, **kwargs):
    if requests.get is not _ORIG_REQUESTS_GET:
        return requests.get(*args, **kwargs)
    with _FISH_SESSION_LOCK:
        sess = _FISH_HTTP_SESSION
    return sess.get(*args, **kwargs)


def _record_fish_429():
    global _FISH_429_COOLDOWN_UNTIL, _FISH_429_STREAK, _FISH_AIMD_LIMIT, _FISH_AIMD_OK_STREAK
    with _FISH_RATE_LOCK:
        _FISH_429_STREAK = min(_FISH_429_STREAK + 1, 5)
        _FISH_AIMD_LIMIT = max(_FISH_AIMD_MIN, _FISH_AIMD_LIMIT // 2)
        _FISH_AIMD_OK_STREAK = 0
        wait_sec = min(24.0, 3.0 * (2 ** (_FISH_429_STREAK - 1)))
        _FISH_429_COOLDOWN_UNTIL = time.monotonic() + wait_sec
        return wait_sec


def _record_fish_ok():
    global _FISH_429_COOLDOWN_UNTIL, _FISH_429_STREAK, _FISH_AIMD_LIMIT, _FISH_AIMD_OK_STREAK
    with _FISH_RATE_LOCK:
        _FISH_429_STREAK = 0
        _FISH_429_COOLDOWN_UNTIL = 0.0
        _FISH_AIMD_OK_STREAK += 1
        if _FISH_AIMD_OK_STREAK >= _FISH_AIMD_RECOVER_STREAK and _FISH_AIMD_LIMIT < _FISH_AIMD_MAX:
            _FISH_AIMD_LIMIT += 1
            _FISH_AIMD_OK_STREAK = 0


def _get_fish_aimd_limit():
    with _FISH_RATE_LOCK:
        return int(_FISH_AIMD_LIMIT)


def _reset_fish_aimd(limit=None):
    global _FISH_AIMD_LIMIT, _FISH_AIMD_OK_STREAK, _FISH_429_STREAK, _FISH_429_COOLDOWN_UNTIL
    with _FISH_RATE_LOCK:
        if limit is None:
            _FISH_AIMD_LIMIT = _FISH_AIMD_DEFAULT
        else:
            _FISH_AIMD_LIMIT = max(_FISH_AIMD_MIN, min(_FISH_AIMD_MAX, int(limit)))
        _FISH_AIMD_OK_STREAK = 0
        _FISH_429_STREAK = 0
        _FISH_429_COOLDOWN_UNTIL = 0.0


def _in_fish_429_cooldown():
    with _FISH_RATE_LOCK:
        return time.monotonic() < _FISH_429_COOLDOWN_UNTIL


def _fish_429_cooldown_remaining():
    with _FISH_RATE_LOCK:
        rem = _FISH_429_COOLDOWN_UNTIL - time.monotonic()
        return max(0.0, rem)


def _fish_429_cooldown_due(pad=0.3):
    with _FISH_RATE_LOCK:
        now = time.monotonic()
        if now < _FISH_429_COOLDOWN_UNTIL:
            return _FISH_429_COOLDOWN_UNTIL + max(0.0, float(pad))
        return 0.0


def _sanitize_diag_text(text, max_len=160):
    s = str(text or '').replace('\r', ' ').replace('\n', ' ').strip()
    if not s:
        return ''
    s = _DIAG_SECRET_RE.sub('[REDACTED]', s)
    s = re.sub(r'\s+', ' ', s)
    return s[:max_len]


def _record_tts_diag(
    *,
    source='live_buffered',
    speaker='',
    voice_kind='',
    voice_id='',
    requested_model='',
    effective_model='',
    fallback_applied=False,
    is_paid=False,
    key='',
    cache_hit='miss',
    stream=False,
    ttfb_ms=None,
    total_ms=None,
    audio_bytes_len=0,
    http_status=200,
    upstream_status=None,
    error_code='ok',
    error_stage='',
    error_detail='',
):
    vid = str(voice_id or '').strip()
    entry = {
        'ts': round(time.time(), 3),
        'source': str(source or 'live_buffered'),
        'speaker': str(speaker or ''),
        'voice_kind': str(voice_kind or ''),
        'voice_id_tail': vid[-6:] if vid else '',
        'requested_model': str(requested_model or ''),
        'effective_model': str(effective_model or requested_model or ''),
        'fallback_applied': bool(fallback_applied),
        'is_paid': bool(is_paid),
        'key_prefix': str(key or '')[:12],
        'cache_hit': str(cache_hit or 'miss'),
        'stream': bool(stream),
        'ttfb_ms': int(round(ttfb_ms)) if ttfb_ms is not None else None,
        'total_ms': int(round(total_ms)) if total_ms is not None else None,
        'bytes': int(audio_bytes_len or 0),
        'http_status': int(http_status or 200),
        'upstream_status': int(upstream_status) if upstream_status is not None else None,
        'error_code': str(error_code or 'ok'),
        'error_stage': str(error_stage or ''),
        'error_detail': _sanitize_diag_text(error_detail),
    }
    with TTS_DIAG_LOCK:
        TTS_DIAG_RING.append(entry)
    return entry

app = Flask(__name__, static_folder=None)
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024

class _TtsControllerProxy:
    """延迟绑定语音中控控制器，向 StoryService 暴露游标调度、切幕清理与进度推送钩子。"""

    def prewarm(self, items, *, turn_id='', cursor=0, replace_turn=False, seal_plan=False):
        return prewarm_tts_items(
            items,
            turn_id=turn_id,
            cursor=cursor,
            replace_turn=replace_turn,
            seal_plan=seal_plan,
        )

    def update_cursor(self, turn_id, cursor):
        return update_turn_cursor(turn_id, cursor)

    def alias_turn(self, old_turn_id, new_turn_id):
        return alias_turn_id(old_turn_id, new_turn_id)

    def get_turn_status(self, turn_id, cursor=0):
        return get_turn_tts_status(turn_id, cursor=cursor)

    def retry_failed(self, turn_id=''):
        return retry_failed_turn_items(turn_id)

    def evict_old_free_turns(self, current_turn_id, keep_turns=2):
        return evict_old_free_turns(current_turn_id, keep_turns=keep_turns)

    def set_progress_callback(self, cb):
        return set_tts_progress_callback(cb)

    def set_cursor_hook(self, cb):
        return set_turn_cursor_hook(cb)

    def clear_prewarm(self):
        return clear_prewarm_queue()


_TTS_CONTROLLER = _TtsControllerProxy()

from story_service import register_story_routes
register_story_routes(
    app,
    BASE_DIR,
    tts_prewarmer=lambda items, **kw: prewarm_tts_items(items, **kw),
    tts_controller=_TTS_CONTROLLER,
)

# ==========================================
# Fish Audio API 配置（零硬编码：优先读受保护本地缓存 .cache/fish_api_key.json，其次环境变量）
# ==========================================
FISH_API_KEY = os.environ.get("FISH_API_KEY", "").strip()
FISH_BASE_URL = "https://api.fish.audio"
FISH_TTS_MODEL = "s3-pro-free"  # 默认零成本主力（S3 Pro Free 原生支持 XML 词级标签，不可用时自动无缝回退 S2.1）
FISH_TTS_MODELS = [
    {"id": "s3-pro-free", "name": "S3 Pro Free（新一代零费用主力 · 原生 XML · 推荐）"},
    {"id": "s3-pro", "name": "S3 Pro（新一代稳定生产档 · 原生 XML · $15/M字节）"},
    {"id": "drama-3", "name": "Drama 3（高消费旗舰导演 · 原价$50/M字节）"},
    {"id": "s2.1-pro-free", "name": "S2.1 Pro Free（极速零费用备用 · 响应更快）"},
    {"id": "s2.1-pro", "name": "S2.1 Pro（兼容稳定生产档 · $15/M字节）"},
    {"id": "s2-pro", "name": "S2 Pro（上一代开源 S2）"},
]
FISH_FREE_TTS_MODEL = "s3-pro-free"
VALID_FREE_TTS_MODELS = ("s3-pro-free", "s2.1-pro-free")
VALID_PAID_PREFETCH_MODES = ("off", "lookahead_1", "lookahead_2")
VALID_FREE_MP3_BITRATES = (64, 128)
_FREE_FISH_MODELS = frozenset({"s3-pro-free", "s2.1-pro-free"})
_SCOPED_XML_MODELS = frozenset({"drama-3", "s3-pro", "s3-pro-free"})
_S3_FALLBACK_MAP = {
    "s3-pro-free": "s2.1-pro-free",
    "s3-pro": "s2.1-pro",
}
_S3_FALLBACK_LOCK = threading.Lock()
_S3_FALLBACK_ACTIVE = set()
VOICED_HEROINES = ("沈知韫", "苏婉青", "徐念薇")
FREE_DEFAULT_ROLES = ("旁白", "动作", "徐志北", "徐志北·心声")
VALID_ACTION_VOICE_MODES = ("follow_narrator", "separate", "muted")
VALID_ACTION_VOICE_SCOPES = ("all", "heroines")
VOICE_TIERS = {
    "free": {
        "heroine_model": "s3-pro-free",
        "narrator_model": "s3-pro-free",
        "aliases": ("s3-pro-free", "s2.1-pro-free"),
        "label": "标准免费档（S3 Pro Free · 推荐 · $0）",
    },
    "pro": {
        "heroine_model": "s3-pro",
        "narrator_model": "s3-pro-free",
        "aliases": ("s3-pro", "s2.1-pro"),
        "label": "稳定生产档（三女主 S3 Pro $15/M字节 · 旁白/动作/主角免费）",
    },
    "drama": {
        "heroine_model": "drama-3",
        "narrator_model": "s3-pro-free",
        "aliases": ("drama-3",),
        "label": "旗舰导演档（三女主 Drama 3 高消费 · 旁白/动作/主角免费）",
    },
}
DRAMA3_ROLE_PROFILES = {
    "沈知韫": {
        "temperature": 0.94, "top_p": 0.90, "speed": 1.00, "volume": 0.0,
        "normalize_loudness": False, "quality_guard": False, "latency": "normal",
    },
    "苏婉青": {
        "temperature": 0.98, "top_p": 0.93, "speed": 1.00, "volume": 0.0,
        "normalize_loudness": False, "quality_guard": False, "latency": "normal",
    },
    "徐念薇": {
        "temperature": 0.92, "top_p": 0.88, "speed": 1.02, "volume": 0.0,
        "normalize_loudness": False, "quality_guard": False, "latency": "normal",
    },
}
S3_PRO_ROLE_PROFILES = {
    "沈知韫": {
        "temperature": 0.80, "top_p": 0.84, "speed": 0.99, "volume": 0.0,
        "normalize_loudness": False, "quality_guard": True, "latency": "low",
    },
    "苏婉青": {
        "temperature": 0.84, "top_p": 0.87, "speed": 0.99, "volume": 0.0,
        "normalize_loudness": False, "quality_guard": True, "latency": "low",
    },
    "徐念薇": {
        "temperature": 0.78, "top_p": 0.82, "speed": 1.01, "volume": 0.0,
        "normalize_loudness": False, "quality_guard": True, "latency": "low",
    },
}
S2_ROLE_PROFILES = {
    "沈知韫": {
        "temperature": 0.80, "top_p": 0.84, "speed": 0.99, "volume": 0.0,
        "normalize_loudness": False, "quality_guard": True, "latency": "balanced",
    },
    "苏婉青": {
        "temperature": 0.84, "top_p": 0.87, "speed": 0.99, "volume": 0.0,
        "normalize_loudness": False, "quality_guard": True, "latency": "balanced",
    },
    "徐念薇": {
        "temperature": 0.78, "top_p": 0.82, "speed": 1.01, "volume": 0.0,
        "normalize_loudness": False, "quality_guard": True, "latency": "balanced",
    },
}
FISH_DEFAULT_VOICE_ID = ""
FISH_AUDIO_FORMATS = {
    "mp3": {"mime": "audio/mpeg", "ext": "mp3", "default_rate": 44100, "rates": (32000, 44100)},
    "opus": {"mime": "audio/ogg", "ext": "opus", "default_rate": 48000, "rates": (48000,)},
    "wav": {"mime": "audio/wav", "ext": "wav", "default_rate": 44100, "rates": (8000, 16000, 24000, 32000, 44100)},
}
FISH_DEFAULT_STYLE = {
    "speed": 1.0,
    "volume": 0,
    "normalize_loudness": True,
    "temperature": 0.68,
    "top_p": 0.75,
    "latency": "balanced",
    "chunk_length": 180,
    "min_chunk_length": 40,
    "repetition_penalty": 1.18,
    "condition_on_previous_chunks": True,
    "normalize": True,
    "language": "zh-CN",
    "format": "mp3",
    "mp3_bitrate": 128,
    "opus_bitrate": -1000,
    "sample_rate": 44100,
    "max_new_tokens": 1024,
    "early_stop_threshold": 1.0,
    "quality_guard": True,
    "pronunciation_dictionary_id": "",
    "pronunciation_dictionary_version": "",
}

_VOICE_MUTATING_PATHS = frozenset({
    '/api/fish_key',
    '/api/config',
    '/api/voice_tier',
    '/api/voice_routing',
    '/api/voice_repo',
    '/api/tts/prefetch',
    '/api/tts/turn_cursor',
    '/api/tts/turn_retry_failed',
    '/api/tts/cache/clear',
    '/api/voice_design',
})
_DRAMA3_XML_RE = re.compile(
    r'</?(?:whisper|emphasis|soft|fast|slow|stress|forceful|chinese|english|japanese|korean|cantonese|french|german|spanish)>',
    flags=re.I,
)
_PHONEME_SPAN_RE = re.compile(r'<\|phoneme_start\|>[^<]{1,40}<\|phoneme_end\|>')
_PHONEME_TOKEN_RE = re.compile(r'<\|[^|]{1,40}\|>')
_PHONEME_SPLIT_RE = re.compile(r'(\[[^\]\r\n]{1,180}\]|<\|phoneme_start\|>[^<]{1,40}<\|phoneme_end\|>|<[^>]{1,40}>)')
_PHONEME_CACHE = {'mtime': None, 'pattern': None, 'mapping': {}}


_SUBTEXT_RUBY_RE = re.compile(r'[｛{]([^｜|}\r\n]+)[｜|][^｝}\r\n]+[｝}]')
_SUBTEXT_PAIR_RE = re.compile(r'[｛{]([^｜|}\r\n]+)[｜|]([^｝}\r\n]+)[｝}]')
_LEADING_BRACKET_RE = re.compile(r'^\s*\[([^\]\r\n]{1,180})\]\s*')


@app.before_request
def _voice_request_boundary():
    """为所有非 /api/story/ 的本地语音与配置接口补齐同源与 CSRF 防护。"""
    if not request.path.startswith('/api/') or request.path.startswith('/api/story/'):
        return None
    if urlsplit('http://' + request.host).hostname not in {'127.0.0.1', 'localhost', '::1'}:
        abort(403)
    host_prefix = request.host_url.rstrip('/')
    origin = request.headers.get('Origin')
    if origin and origin.rstrip('/') != host_prefix:
        abort(403)
    referer = request.headers.get('Referer')
    if referer and not (referer == host_prefix or referer.startswith(host_prefix + '/')):
        abort(403)
    if request.headers.get('Sec-Fetch-Site') in {'cross-site', 'same-site'}:
        abort(403)
    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'} and request.path in _VOICE_MUTATING_PATHS:
        if request.headers.get('X-Voice-Client') != '1':
            abort(403)
    return None


def _mask_fish_key(key):
    s = str(key or '').strip()
    if not s:
        return ''
    if len(s) <= 10:
        return s[:2] + '****' + s[-2:] if len(s) > 4 else '****'
    return s[:8] + '****' + s[-4:]


def _validate_fish_key_format(key):
    s = str(key or '').strip()
    if not s or len(s) < 8 or len(s) > 256 or any(ord(ch) <= 32 or ord(ch) == 127 for ch in s):
        return ''
    return s


def _load_cached_fish_key():
    """读取玩家本机受保护缓存 .cache/fish_api_key.json（受 .gitignore、一键同步与新档重置保护）。"""
    if not os.path.isfile(FISH_KEY_CACHE_FILE):
        return ''
    try:
        with open(FISH_KEY_CACHE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict):
            return _validate_fish_key_format(data.get('api_key', ''))
    except Exception:
        return ''
    return ''


def _save_cached_fish_key(raw_key):
    cleaned = _validate_fish_key_format(raw_key)
    if not cleaned:
        raise ValueError('密钥格式无效：请粘贴完整的 Fish Audio API Key（不含空格或换行）。')
    cache_dir = os.path.dirname(FISH_KEY_CACHE_FILE)
    os.makedirs(cache_dir, exist_ok=True)
    tmp_path = f"{FISH_KEY_CACHE_FILE}.{uuid.uuid4().hex}.tmp"
    with FILE_WRITE_LOCK:
        try:
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump({'api_key': cleaned, 'updated_at': int(time.time())}, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(tmp_path, FISH_KEY_CACHE_FILE)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
    return cleaned


def _clear_cached_fish_key():
    with FILE_WRITE_LOCK:
        if os.path.exists(FISH_KEY_CACHE_FILE):
            os.remove(FISH_KEY_CACHE_FILE)


def _resolve_fish_api_key(override_key=None):
    """动态解析 Fish API Key：显式参数/请求头 > 本地受保护缓存 > 环境变量。"""
    if override_key is not None:
        cleaned = _validate_fish_key_format(override_key)
        if cleaned:
            return cleaned, 'request'
    try:
        hdr = request.headers.get('X-Fish-Api-Key', '')
        cleaned_hdr = _validate_fish_key_format(hdr)
        if cleaned_hdr:
            return cleaned_hdr, 'header'
    except RuntimeError:
        pass
    cached = _load_cached_fish_key()
    if cached:
        return cached, 'local_cache'
    env_key = _validate_fish_key_format(os.environ.get('FISH_API_KEY', '') or FISH_API_KEY)
    if env_key:
        return env_key, 'env'
    return '', 'none'


_PHONEME_CACHE_LOCK = threading.Lock()


def _load_phoneme_map():
    """加载专有名词/多音字服务端注音映射（仅对 Fish Audio 请求生效，不污染剧情原文）。"""
    try:
        st = os.stat(PHONEME_MAP_FILE)
        mtime = st.st_mtime
    except OSError:
        return None, {}
    with _PHONEME_CACHE_LOCK:
        if _PHONEME_CACHE['mtime'] == mtime and _PHONEME_CACHE['pattern'] is not None:
            return _PHONEME_CACHE['pattern'], _PHONEME_CACHE['mapping']
        try:
            with open(PHONEME_MAP_FILE, 'r', encoding='utf-8') as f:
                raw = json.load(f)
            mapping = {
                str(k): str(v)
                for k, v in (raw.get('safe_auto_replace') or {}).items()
                if isinstance(k, str) and k and isinstance(v, str) and v
            }
            if not mapping:
                return None, {}
            ordered = sorted(mapping.keys(), key=len, reverse=True)
            pattern = re.compile('|'.join(re.escape(k) for k in ordered))
            _PHONEME_CACHE.update({'mtime': mtime, 'pattern': pattern, 'mapping': mapping})
            return pattern, mapping
        except Exception:
            return None, {}


def _apply_fish_phonemes(text):
    pattern, mapping = _load_phoneme_map()
    if not pattern or not text:
        return text
    parts = _PHONEME_SPLIT_RE.split(text)
    for i in range(0, len(parts), 2):
        if parts[i]:
            parts[i] = pattern.sub(lambda m: mapping[m.group(0)], parts[i])
    return ''.join(parts)


def _strip_edge_voice_markup(text):
    """Edge 链路彻底剥离方括号标签、完整音素注音区间与 Drama 3 词级/语言标签。"""
    cleaned = re.sub(r'\[[^\]]{1,180}\]\s*', '', text)
    cleaned = _PHONEME_SPAN_RE.sub('', cleaned)
    cleaned = _PHONEME_TOKEN_RE.sub('', cleaned)
    cleaned = _DRAMA3_XML_RE.sub('', cleaned)
    return cleaned.strip()


def _clean_inline_cue(raw, max_len=18):
    s = re.sub(r'[\[\]\r\n{}｛｝<>「」『』""\'\'【】*]+', ' ', str(raw or ''))
    s = re.sub(r'\s+', ' ', s).strip(' ，,、。；;：:')
    if len(s) > max_len:
        s = s[:max_len].rstrip(' ，,、。；;：:')
    return s


_SAFE_VOCAL_CUE_RULES = (
    (
        re.compile(r'倦意|倦后的|疲惫|轻按眉心|揉了揉眉心|慵懒|疲倦|困倦'),
        'faintly weary',
        re.compile(r'weary|tired|exhaust|languid|倦|疲|慵懒', re.I),
    ),
    (
        re.compile(r'压低声音|压低嗓音|凑近耳|贴耳|耳畔低语|低语|呢喃'),
        'hushed low tone',
        re.compile(r'whisper|hush|low|murmur|低声|压低|耳语|低语|呢喃', re.I),
    ),
    (
        re.compile(r'呼吸急|呼吸微乱|轻喘|气喘|微微发颤|微颤|嗓音发紧|喉头一紧|声音发紧|声线发紧|抽气'),
        'slightly breathless',
        re.compile(r'breath|pant|gasp|shaky|trembl|crack|喘|颤|抽气|发紧', re.I),
    ),
    (
        re.compile(r'耳根.{0,4}红|泛红|泛粉|耳廓泛红|局促|慌乱|窘迫|别过脸|避开视线|咬唇|羞耻|害羞|紧张'),
        'slightly flustered',
        re.compile(r'fluster|shy|nervous|embarrass|hesitant|慌|羞|窘|局促|紧张', re.I),
    ),
    (
        re.compile(r'轻哼|嘴角.{0,4}勾|极浅.{0,4}笑|冷笑|轻哂|笑意|打趣|玩味|揶揄'),
        'subtle wry smile',
        re.compile(r'laugh|chuckle|amuse|teas|playful|smile|irony|sarcas|笑|哂|打趣|玩味', re.I),
    ),
    (
        re.compile(r'眼尾.{0,8}柔和|带着一丝.{0,6}柔和|神色放软|柔和|轻柔|放软'),
        'soft gentle tone',
        re.compile(r'soft|gentle|warm|tender|柔|轻软|放软', re.I),
    ),
    (
        re.compile(r'指节发白|攥紧|警觉|绷紧|僵住|眉心微蹙|微微蹙眉|冷意|居高临下|审视'),
        'tense restrained tone',
        re.compile(r'tense|guard|restrain|cool|cold|sharp|icy|alert|冷|克制|警觉|绷紧', re.I),
    ),
    (
        re.compile(r'轻叹|叹了口气|叹息|低叹'),
        'soft sigh',
        re.compile(r'sigh|叹', re.I),
    ),
)


def _extract_safe_vocal_cue(raw_hint, existing_tag='', max_chars=32):
    """安全白名单声学词转译：仅提取动作/神态中的纯发声信号并转为短英文导演词，严禁原文或心声入括弧。"""
    src = _clean_inline_cue(raw_hint, max_len=60)
    if not src:
        return ''
    existing = str(existing_tag or '').strip()
    picked = []
    for pat, cue, dup_pat in _SAFE_VOCAL_CUE_RULES:
        if not pat.search(src):
            continue
        if existing and dup_pat.search(existing):
            continue
        candidate = ', '.join(picked + [cue])
        if len(candidate) > max_chars:
            continue
        picked.append(cue)
        if len(picked) >= 2:
            break
    return ', '.join(picked)


def _merge_safe_cue_for_drama3(text, raw_hint):
    """克制融合安全声学短词：仅雪中送炭（无标裸句或单薄句首标），绝不向已有换挡或饱满导演词画蛇添足。"""
    s = str(text or '').strip()
    if not s or not raw_hint:
        return s

    all_tags = _BRACKET_TAG_RE.findall(s)
    # 主模型已写多段情绪换挡（≥2 个方括号标签）时直接原样直通
    if len(all_tags) >= 2:
        return s

    lead = _LEADING_BRACKET_RE.match(s)
    if lead:
        existing = lead.group(1).strip()
        rest = s[lead.end():].lstrip()
        if not existing:
            safe_cue = _extract_safe_vocal_cue(raw_hint, existing_tag='', max_chars=32)
            return f'[{safe_cue}] {rest}'.strip() if safe_cue else s
        # 已有较饱满或复合导演词（>22 字符或含分号）直接原样直通
        if len(existing) > 22 or ';' in existing or '；' in existing:
            return s
        max_add = min(32, 48 - len(existing) - 2)
        if max_add < 12:
            return s
        safe_cue = _extract_safe_vocal_cue(raw_hint, existing_tag=existing, max_chars=max_add)
        if safe_cue:
            return f'[{existing}, {safe_cue}] {rest}'.strip()
        return s

    # 句首无框但句中已有标签：直接原样直通
    if all_tags:
        return s

    # 完全无标签裸句：仅命中安全声学短词时前置短英文提示
    safe_cue = _extract_safe_vocal_cue(raw_hint, existing_tag='', max_chars=32)
    if safe_cue:
        return f'[{safe_cue}] {s}'
    return s


def _extract_subtext_for_drama3(raw_text):
    """Drama 3 专属：剥离 ｛表层台词｜真实潜台词｝ 仅留表层台词，且仅按安全白名单提炼短声学词，严禁原文进括弧。"""
    s = str(raw_text or '')
    matches = list(_SUBTEXT_PAIR_RE.finditer(s))
    if not matches:
        return s, False
    subtext_raw = ''
    for m in matches:
        cand = str(m.group(2) or '').strip()
        if cand:
            subtext_raw = cand
            break
    surface_only = _SUBTEXT_PAIR_RE.sub(r'\1', s).strip()
    if not surface_only:
        return surface_only, False
    if not subtext_raw:
        return surface_only, True
    merged = _merge_safe_cue_for_drama3(surface_only, subtext_raw)
    return merged, True


def _apply_context_hint_for_drama3(text, context_hint, subtext_hint=''):
    """Drama 3 专属：仅通过白名单从相邻动作提炼短英文声学词；彻底忽略 subtext_hint，物理隔离心声防漏读。"""
    _ = subtext_hint  # 保留参数签名兼容旧调用，但物理丢弃以绝心声泄露
    return _merge_safe_cue_for_drama3(text, context_hint)


_DRAMA3_TO_S2_TAG_PAIRS = (
    (re.compile(r'<whisper>(.*?)</whisper>', flags=re.I | re.S), 'whispering'),
    (re.compile(r'<soft>(.*?)</soft>', flags=re.I | re.S), 'soft tone'),
    (re.compile(r'<slow>(.*?)</slow>', flags=re.I | re.S), 'slowly'),
    (re.compile(r'<fast>(.*?)</fast>', flags=re.I | re.S), 'speaking fast'),
    (re.compile(r'<forceful>(.*?)</forceful>', flags=re.I | re.S), 'firm tone'),
)
_DRAMA3_TO_S2_INTIMATE_TAG_PAIRS = (
    (re.compile(r'<whisper>(.*?)</whisper>', flags=re.I | re.S), 'breathy whisper'),
    (re.compile(r'<soft>(.*?)</soft>', flags=re.I | re.S), 'soft breathy whisper'),
    (re.compile(r'<slow>(.*?)</slow>', flags=re.I | re.S), 'slow, breathless'),
    (re.compile(r'<fast>(.*?)</fast>', flags=re.I | re.S), 'hurried, breathless'),
    (re.compile(r'<forceful>(.*?)</forceful>', flags=re.I | re.S), 'firm, breathless'),
)
_D3_PAUSE_TO_S2_RE = (
    (re.compile(r'\[\s*long[\s_-]+pause\s*\]', flags=re.I), '[long-break]'),
    (re.compile(r'\[\s*pause\s*\]', flags=re.I), '[break]'),
)
_INTIMATE_ACTIVE_MOAN_PANT_RE = re.compile(
    r'\[[^\]\r\n]*(?:moan|groan|pant|gasp|whimper|chok|sob|breathless|breathy|ragged|muffled|'
    r'clenched\s*teeth|holding\s*back\s*moan|voice\s*crack|voice\s*break|'
    r'呻吟|低吟|轻哼|呜咽|娇喘|气喘|喘息|哭喘|抽气|哽咽|哭腔|带喘|夹着喘|边喘)[^\]\r\n]*\]',
    flags=re.I,
)
_INTIMATE_BREATH_WORD_RE = re.compile(
    r'(?:moan|groan|pant|gasp|whimper|breathy|breathless|shaky|trembl|chok|sob|breath|'
    r'voice\s*crack|voice\s*break|ragged|muffled|exhausted|whisper|'
    r'呻吟|低吟|轻哼|呜咽|娇喘|气喘|喘|抽气|哽咽|哭腔|颤|破音)',
    flags=re.I,
)
_INTIMATE_MOAN_WORD_RE = re.compile(
    r'(?:moan|groan|whimper|呻吟|低吟|轻哼|呜咽|娇喘)',
    flags=re.I,
)
_SENTENCE_SPLIT_RE = re.compile(r'([。！？!?]+)')
_MID_CLAUSE_PAUSE_RE = re.compile(r'(……|——|[，,、])')


def _normalize_intimate_level(value):
    """规范化亲密声演强度档位：-1(断电余韵) / 0(日常) / 1(初防压喘) / 2(抽送边喘边说) / 3(深陷临界)。"""
    if value is None or isinstance(value, bool):
        return 0
    try:
        lvl = int(float(value))
    except (TypeError, ValueError):
        return 0
    return max(-1, min(3, lvl))


def _degrade_drama3_for_s2(text, *, intimate_level=0):
    """将 Drama 3 配对 XML 与 [pause] 点标签无损降级为 S2.1/S2 原生可识别的英文控制标签；修复闭合标签作用域泄漏，亲密态保留气息连续性。"""
    if not text or ('<' not in text and '[' not in text):
        return text
    lvl = _normalize_intimate_level(intimate_level)
    intimate_ctx = (lvl != 0) or bool(_INTIMATE_ACTIVE_MOAN_PANT_RE.search(text))
    out = text
    if intimate_ctx:
        pause_repl = '[panting]' if lvl >= 2 else '[breath]'
        long_pause_repl = '[shaky breath]' if lvl >= 1 else '[breath]'
        out = _D3_PAUSE_TO_S2_RE[0][0].sub(long_pause_repl, out)
        out = _D3_PAUSE_TO_S2_RE[1][0].sub(pause_repl, out)
    else:
        for pat, repl in _D3_PAUSE_TO_S2_RE:
            out = pat.sub(repl, out)
    if '<' in out:
        tag_pairs = _DRAMA3_TO_S2_INTIMATE_TAG_PAIRS if intimate_ctx else _DRAMA3_TO_S2_TAG_PAIRS
        for pattern, s2_tag in tag_pairs:
            def _convert(match, tag=s2_tag):
                inner = (match.group(1) or '').strip()
                if not inner:
                    return ''
                # 检测闭合标签后的同句剩余文本：若后接实质口语且无紧随的新标签，补回基线语气以防耳语/语速泄漏到整句末尾
                full_s = match.string
                after = full_s[match.end():]
                after_strip = after.lstrip()
                need_restore = False
                if after_strip and not after_strip.startswith('[') and not after_strip.startswith('<'):
                    # 取到下一个标签或句末标点之前的部分
                    next_seg = re.split(r'[\[<。！？!?]', after_strip, maxsplit=1)[0]
                    if _CJK_RE.search(next_seg) or re.search(r'[A-Za-z0-9]', next_seg):
                        need_restore = True
                if not need_restore:
                    return f'[{tag}] {inner}'
                # 优先恢复本句前导情绪标签，无前导则回落到合理基线
                before = full_s[:match.start()]
                sent_before = re.split(r'[。！？!?]', before)[-1]
                prev_tags = _BRACKET_TAG_RE.findall(sent_before)
                restore_cue = ''
                for cand in reversed(prev_tags):
                    c = cand.strip()
                    if c and c.lower() not in ('break', 'long-break', 'pause', 'long pause', tag.lower()):
                        restore_cue = c
                        break
                if not restore_cue:
                    restore_cue = 'breathy' if intimate_ctx else 'normal tone'
                return f'[{tag}] {inner} [{restore_cue}] '
            out = pattern.sub(_convert, out)
        out = _DRAMA3_XML_RE.sub('', out)
    # 折叠紧邻重复的同类控制标签（如 [whispering] [whispering]）
    out = re.sub(r'(\[[^\]\r\n]{1,40}\])\s*\1', r'\1', out)
    return re.sub(r'\s{2,}', ' ', out).strip()


_LEADING_TAG_RUN_RE = re.compile(r'^(?:\s*\[[^\]\r\n]{1,180}\])+\s*')


def _merge_cue_into_leading_bracket(segment, suffix):
    """将生理呼吸底色温和融入紧贴口语的末位前导方括号导演词，避免前导 [panting] 被紧邻 [low, biting] 覆盖。"""
    run = _LEADING_TAG_RUN_RE.match(segment)
    if not run:
        return f'[{suffix}] {segment.lstrip()}'
    prefix_block = segment[:run.end()]
    rest = segment[run.end():].lstrip()
    matches = list(_BRACKET_TAG_RE.finditer(prefix_block))
    if not matches:
        return f'[{suffix}] {segment.lstrip()}'
    last = matches[-1]
    existing = last.group(1).strip()
    if not existing:
        replaced = prefix_block[:last.start()] + f'[{suffix}]' + prefix_block[last.end():]
        return f'{replaced.rstrip()} {rest}'.strip()
    if len(existing) + len(suffix) + 2 <= 165:
        replaced = prefix_block[:last.start()] + f'[{existing}, {suffix}]' + prefix_block[last.end():]
        return f'{replaced.rstrip()} {rest}'.strip()
    return segment


def _reinforce_long_intimate_clause(segment, cue_tag):
    """S2.1 亲密长句中段防回平：单句尾段无标签连续中文 ≥16 字时，在自然逗号/省略号处穿插 1 个轻喘锚点。"""
    last_tag_end = 0
    tag_count = 0
    for m in _BRACKET_TAG_RE.finditer(segment):
        tag_count += 1
        last_tag_end = m.end()
    if tag_count >= 2:
        return segment
    head = segment[:last_tag_end]
    tail = segment[last_tag_end:]
    cjk_total = len(_CJK_RE.findall(tail))
    if cjk_total < 16:
        return segment
    target_cjk = cjk_total // 2
    best_pos = None
    best_dist = 999
    for pm in _MID_CLAUSE_PAUSE_RE.finditer(tail):
        cjk_before = len(_CJK_RE.findall(tail[:pm.end()]))
        cjk_after = cjk_total - cjk_before
        if cjk_before >= 6 and cjk_after >= 4:
            dist = abs(cjk_before - target_cjk)
            if dist < best_dist:
                best_dist = dist
                best_pos = pm.end()
    if best_pos is None:
        return segment
    return f'{head}{tail[:best_pos]} [{cue_tag}] {tail[best_pos:].lstrip()}'


def _apply_intimate_vocal_continuity(text, *, tts_model, intimate_level=0, speaker=''):
    """亲密声演连续性守护器：防止跨句号回弹平静基线、补齐抽送期生理呼吸底色，仅作用于发往 TTS 的合成文本。"""
    s = str(text or '').strip()
    if not s:
        return s
    if speaker and speaker not in VOICED_HEROINES:
        return s
    lvl = _normalize_intimate_level(intimate_level)
    has_intimate_tag = bool(_INTIMATE_ACTIVE_MOAN_PANT_RE.search(s))
    if lvl == 0 and not has_intimate_tag:
        return s

    # 1. 断电余韵（体力 <= 15）：虚软气音耳语，不混入激烈喘息
    if lvl == -1:
        parts = _SENTENCE_SPLIT_RE.split(s)
        out_parts = []
        for idx in range(0, len(parts), 2):
            seg = parts[idx]
            punct = parts[idx + 1] if idx + 1 < len(parts) else ''
            stripped = seg.strip()
            if stripped and _CJK_RE.search(_BRACKET_TAG_RE.sub('', stripped)):
                if not _BRACKET_TAG_RE.search(stripped):
                    cue = 'exhausted, soft breathy whisper' if idx == 0 else 'soft breathy whisper'
                    seg = f'[{cue}] {stripped}'
            out_parts.append(seg + punct)
        return re.sub(r'\s{2,}', ' ', ''.join(out_parts)).strip()

    # 2. 跨句防重置 + 亲密抽送生理底色兜底
    parts = _SENTENCE_SPLIT_RE.split(s)
    out_parts = []
    carry_active = lvl >= 2
    carry_is_moan = lvl >= 3 or bool(_INTIMATE_MOAN_WORD_RE.search(s))
    is_s2_family = str(tts_model or '').strip() != 'drama-3'

    for idx in range(0, len(parts), 2):
        seg = parts[idx]
        punct = parts[idx + 1] if idx + 1 < len(parts) else ''
        stripped = seg.strip()
        spoken_only = _BRACKET_TAG_RE.sub('', stripped).strip()
        has_spoken = bool(_CJK_RE.search(spoken_only) or re.search(r'[A-Za-z0-9]', spoken_only))
        if not stripped or not has_spoken:
            out_parts.append(seg + punct)
            continue

        tags_in_seg = _BRACKET_TAG_RE.findall(stripped)
        lead_run = _LEADING_TAG_RUN_RE.match(stripped)
        lead_tags = _BRACKET_TAG_RE.findall(stripped[:lead_run.end()]) if lead_run else []
        effective_lead_has_breath = bool(lead_tags and _INTIMATE_BREATH_WORD_RE.search(lead_tags[-1]))
        seg_has_breath = any(_INTIMATE_BREATH_WORD_RE.search(t) for t in tags_in_seg)
        seg_has_intimate = bool(_INTIMATE_ACTIVE_MOAN_PANT_RE.search(stripped))
        seg_has_moan = any(_INTIMATE_MOAN_WORD_RE.search(t) for t in tags_in_seg)

        if not tags_in_seg:
            if idx == 0:
                if lvl >= 3:
                    stripped = f'[moaning softly, panting, breathless] {stripped}'
                elif lvl == 2:
                    stripped = f'[panting while speaking, breathy] {stripped}'
                elif lvl == 1:
                    stripped = f'[breathless, shaky breath] {stripped}'
            elif carry_active:
                if lvl >= 3 or carry_is_moan:
                    carry_cue = 'moaning softly, breathy, panting' if lvl >= 3 else 'breathy, panting'
                elif lvl == 2:
                    carry_cue = 'breathy, panting, voice trembling'
                else:
                    carry_cue = 'breathless, voice trembling'
                stripped = f'[{carry_cue}] {stripped}'
        elif lvl >= 2 and (not effective_lead_has_breath if lead_tags else not seg_has_breath):
            # 抽送/深陷期保留角色原情绪词（如 cold/biting），同时温和融合生理气喘底色防冷静断层
            if idx == 0:
                floor = 'panting, voice trembling' if lvl >= 3 else 'breathless, panting lightly'
            else:
                floor = 'moaning softly, breathless' if lvl >= 3 else 'breathless, panting'
            stripped = _merge_cue_into_leading_bracket(stripped, floor)

        if is_s2_family and lvl >= 2:
            mid_cue = 'moaning softly' if (lvl >= 3 or carry_is_moan or seg_has_moan) else 'panting'
            stripped = _reinforce_long_intimate_clause(stripped, mid_cue)

        if seg_has_intimate or seg_has_breath or lvl >= 2:
            carry_active = True
        if seg_has_moan or lvl >= 3:
            carry_is_moan = True

        out_parts.append(stripped + punct)

    return re.sub(r'\s{2,}', ' ', ''.join(out_parts)).strip()


_S2_CN_TAG_ALIAS_MAP = {
    '低声': 'low restrained voice',
    '轻声': 'soft gentle voice',
    '耳语': 'whispering',
    '气音': 'breathy whisper',
    '气声': 'breathy whisper',
    '低语': 'murmuring softly',
    '呢喃': 'soft murmur',
    '克制': 'calm restrained tone',
    '冷淡': 'cool detached tone',
    '冷冽': 'cold restrained tone',
    '冷锐': 'cool restrained tone',
    '平静': 'calm measured tone',
    '平淡': 'calm flat tone',
    '沉稳': 'calm executive tone',
    '从容': 'calm composed tone',
    '松弛': 'relaxed warm voice',
    '轻叹': 'sighing softly',
    '叹息': 'sighing',
    '轻笑': 'small laugh',
    '冷笑': 'cold chuckle',
    '轻哂': 'chuckle',
    '微颤': 'voice trembling',
    '颤抖': 'voice trembling',
    '颤声': 'voice trembling',
    '发抖': 'voice trembling',
    '发虚': 'weak breathless voice',
    '停顿': 'break',
    '短停顿': 'break',
    '长停顿': 'long-break',
    '急促': 'speaking fast',
    '压低声音': 'hushed low voice',
    '压低': 'hushed low voice',
    '哽咽': 'choked up',
    '哭腔': 'soft sobbing',
    '委屈': 'soft vulnerable tone',
    '羞耻': 'shy flustered tone',
    '拘谨': 'shy hesitant tone',
    '试探': 'tentative soft tone',
    '喘息': 'breathless panting',
    '轻喘': 'soft panting',
    '娇喘': 'moaning softly, breathless panting',
    '呻吟': 'moaning softly, breathy',
    '低吟': 'soft low moaning, breathy',
    '轻哼': 'soft breathy moan',
    '呜咽': 'whimpering, breathy',
    '气喘': 'panting, breathless',
    '哭喘': 'sobbing, panting, voice trembling',
    '边喘边说': 'panting while speaking, breathy',
    '夹着喘': 'speaking through panting, breathy',
    '带喘': 'breathy, panting',
    '喘着气': 'breathless, panting',
    '抽气': 'gasp',
    '换气': 'breath',
    '沙哑': 'husky low voice',
    '微哑': 'husky soft voice',
    '低哑': 'husky low voice',
    '发紧': 'tense hushed voice',
    '强忍': 'restrained breathy tone',
    '咬唇': 'restrained breathy tone',
    '失神': 'dazed breathless voice',
    '疲惫': 'tired weak voice',
    '倦意': 'tired soft voice',
    '慵懒': 'languid warm voice',
    '敷衍': 'polite dismissive tone',
    '放慢': 'slowly',
    '语速放慢': 'slowly',
    '语速微缓': 'speaking slowly',
    '语调平淡': 'matter-of-fact calm tone',
    '尾音略松': 'slightly relaxed tone',
    '嗓音温凉': 'calm cool warm voice',
    '带着熟龄从容': 'calm mature poised tone',
    '熟龄从容': 'calm mature poised tone',
    '尾音似笑非笑': 'amused wry tone',
    '俏皮': 'playful light tone',
    '锋利': 'sharp cutting tone',
    '慌乱': 'flustered hurried tone',
}
_S2_CN_KEYWORD_RULES = (
    # 高张力 / 失控 / 否定词必须优先于“克制/压低”，避免“克制不住”被反义误杀成 low restrained voice
    (re.compile(r'克制不住|压不住|绷不住|忍不住|快绷不住|守不住'), 'barely holding back'),
    (re.compile(r'破音|发涩|嗓子发紧|音色发紧'), 'voice cracking'),
    (re.compile(r'哭喘'), 'sobbing, panting, voice trembling'),
    (re.compile(r'边喘边说|夹着喘|带喘|喘着说'), 'panting while speaking, breathy'),
    (re.compile(r'呻吟|低吟|娇喘|轻哼'), 'moaning softly, breathy'),
    (re.compile(r'呜咽'), 'whimpering, breathy'),
    (re.compile(r'哽咽|哭腔|含泪|抽泣|泣声|委屈|鼻音'), 'choked up'),
    (re.compile(r'耳语|气音|气声|贴耳|凑近耳'), 'whispering'),
    (re.compile(r'喘|呼吸急|急促|换气|气息乱'), 'breathless panting'),
    (re.compile(r'颤|发抖|发虚|发软|打颤'), 'voice trembling'),
    (re.compile(r'慌乱|心虚|打岔|掩饰|搪塞|手忙脚乱'), 'flustered, hurried'),
    (re.compile(r'锋利|冷锋|嘲讽|犀利|反讽|挑衅'), 'sharp, cutting'),
    (re.compile(r'俏皮|轻快|打趣|坏笑'), 'playful, light tone'),
    (re.compile(r'沙哑|微哑|低哑|发紧|发哑|哑着'), 'husky low voice'),
    (re.compile(r'强忍|咬唇|憋着|忍着|压着(?!不住)'), 'restrained breathy tone'),
    (re.compile(r'压低(?!不住)|压得.{0,2}低|低声|声音.{0,2}低|压轻|克制(?!不住)|沉稳|从容|稳住'), 'low restrained voice'),
    (re.compile(r'轻柔|温柔|轻哄|放软|松弛|软绵|轻声|呢喃'), 'soft gentle voice'),
    (re.compile(r'倦|疲惫|累|慵懒|困倦'), 'tired soft voice'),
    (re.compile(r'冷淡|冷冽|微冷|冷锐|清冷|平淡|疏离'), 'cool detached tone'),
    (re.compile(r'羞|窘|拘谨|局促|慌|害羞|难为情|试探'), 'shy hesitant tone'),
    (re.compile(r'笑|轻哂|嗤|揶揄'), 'small laugh'),
    (re.compile(r'叹|轻叹'), 'sighing softly'),
    (re.compile(r'微缓|放慢|语速慢|慢下来'), 'slowly'),
)
_CJK_RE = re.compile(r'[\u4e00-\u9fff]')
_BRACKET_TAG_RE = re.compile(r'\[([^\]\r\n]{1,180})\]')


def _normalize_s2_chinese_aliases(text):
    """仅对非 drama-3（S2.1/S2）：英文导演词原样直通，中英混用保留英文段并智能转换中文段。"""
    if not text or '[' not in text:
        return text

    def _repl(match):
        inner = match.group(1).strip()
        if not inner:
            return match.group(0)
        if not _CJK_RE.search(inner):
            return match.group(0)
        segments = [p.strip() for p in re.split(r'[,，、;；]+', inner) if p.strip()]
        if segments and all(p in _S2_CN_TAG_ALIAS_MAP for p in segments):
            return '[' + ', '.join(_S2_CN_TAG_ALIAS_MAP[p] for p in segments) + ']'
        mapped = []
        for seg in segments:
            if not _CJK_RE.search(seg):
                if seg not in mapped:
                    mapped.append(seg)
            elif seg in _S2_CN_TAG_ALIAS_MAP:
                tag = _S2_CN_TAG_ALIAS_MAP[seg]
                if tag not in mapped:
                    mapped.append(tag)
            else:
                for pat, tag in _S2_CN_KEYWORD_RULES:
                    if pat.search(seg) and tag not in mapped:
                        mapped.append(tag)
                        if len(mapped) >= 3:
                            break
            if len(mapped) >= 3:
                break
        if mapped:
            return '[' + ', '.join(mapped[:3]) + ']'
        # 未命中固定别名表但属于简短自然表演描述时，温和保留原文描述而非静默丢弃
        cleaned_keep = _clean_inline_cue(inner, max_len=18)
        if cleaned_keep:
            return f'[{cleaned_keep}]'
        return ''

    out = _BRACKET_TAG_RE.sub(_repl, text)
    return re.sub(r'\s{2,}', ' ', out).strip()


def _infer_voice_tier(cfg):
    if not isinstance(cfg, dict):
        return 'free'
    heroine_models = set()
    for name in VOICED_HEROINES:
        h_cfg = cfg.get(name) or {}
        if str(h_cfg.get('voice') or '').strip().startswith('edge:'):
            return 'custom'
        heroine_models.add(str(h_cfg.get('tts_model') or FISH_TTS_MODEL).strip())
    for role_name in FREE_DEFAULT_ROLES:
        r_cfg = cfg.get(role_name) or {}
        if str(r_cfg.get('voice') or '').strip().startswith('edge:'):
            continue
        if str(r_cfg.get('tts_model') or FISH_FREE_TTS_MODEL).strip() not in _FREE_FISH_MODELS:
            return 'custom'
    if len(heroine_models) == 1:
        hm = next(iter(heroine_models))
        for tier_id, spec in VOICE_TIERS.items():
            aliases = spec.get('aliases') or (spec['heroine_model'],)
            if hm in aliases:
                return tier_id
    return 'custom'


# Edge 免费链路里稳定可用的中文旁白默认（云泽/晓甄多数环境不在免费列表）
EDGE_DEFAULT_VOICE = "zh-CN-YunyangNeural"
EDGE_FALLBACK_VOICES = [
    "zh-CN-YunyangNeural",  # 播音中性 · 旁白首选
    "zh-CN-YunjianNeural",   # 稳重男声
    "zh-CN-YunxiNeural",     # 阳光男声
    "zh-CN-XiaoyiNeural",    # 温柔女声
    "zh-CN-XiaoxiaoNeural",  # 最通用兜底
]

# 静态展示名（动态列表拿不到时用）
EDGE_VOICE_LABELS = {
    "zh-CN-YunyangNeural": "云扬 (专业播音男声 · 旁白首选)",
    "zh-CN-YunjianNeural": "云健 (成熟稳重男声)",
    "zh-CN-YunxiNeural": "云希 (阳光磁性男声)",
    "zh-CN-XiaoyiNeural": "晓伊 (温柔亲切女声)",
    "zh-CN-XiaoxiaoNeural": "晓晓 (通用女声 · 起伏略大)",
    "zh-CN-liaoning-XiaobeiNeural": "晓北 (东北女声)",
    "zh-CN-shaanxi-XiaoniNeural": "晓妮 (陕西女声)",
    "zh-TW-HsiaoChenNeural": "晓臻 (台湾女声)",
    "zh-TW-HsiaoYuNeural": "晓雨 (台湾女声)",
    "zh-TW-YunJheNeural": "云哲 (台湾男声)",
    "zh-HK-HiuMaanNeural": "晓曼 (粤语女声)",
    "zh-HK-HiuGaaiNeural": "晓佳 (粤语女声)",
    "zh-HK-WanLungNeural": "云龙 (粤语男声)",
}

# 明确标记：这些名字常被误当成 Edge 免费音色，实际多数环境不可用
EDGE_UNAVAILABLE_HINTS = {
    "zh-CN-YunzeNeural": "云泽不在 Edge 免费音色列表（多为 Azure 专属）",
    "zh-CN-XiaozhenNeural": "晓甄不在 Edge 免费音色列表（多为 Azure 专属）",
}

default_config = {
    "__settings__": {
        "fish_tts_model": FISH_TTS_MODEL,
        "free_tts_model": FISH_FREE_TTS_MODEL,
        "paid_prefetch_mode": "lookahead_1",
        "free_mp3_bitrate": 64,
        "protagonist_voice_enabled": False,
        "action_voice_mode": "follow_narrator",
        "action_voice_scope": "all",
    },
    "沈知韫": {
        "voice": "fish:",
        "voice_ids": [],
        **FISH_DEFAULT_STYLE,
        "emotion": ""
    },
    "徐念薇": {
        "voice": "fish:",
        "voice_ids": [],
        **FISH_DEFAULT_STYLE,
        "emotion": ""
    },
    "苏婉青": {
        "voice": "fish:",
        "voice_ids": [],
        **FISH_DEFAULT_STYLE,
        "emotion": ""
    },
    "旁白": {
        "voice": "fish:",
        "voice_ids": [],
        "tts_model": FISH_FREE_TTS_MODEL,
        **FISH_DEFAULT_STYLE,
        "mp3_bitrate": 64,
        "speed": 0.94,
        "temperature": 0.58,
        "top_p": 0.66,
        "latency": "balanced",
        "chunk_length": 260,
        "min_chunk_length": 55,
        "repetition_penalty": 1.25,
        "emotion": ""
    },
    "动作": {
        "voice": "",
        "voice_ids": [],
        "tts_model": FISH_FREE_TTS_MODEL,
        **FISH_DEFAULT_STYLE,
        "mp3_bitrate": 64,
        "speed": 1.03,
        "volume": -1.5,
        "temperature": 0.64,
        "top_p": 0.72,
        "latency": "balanced",
        "chunk_length": 220,
        "min_chunk_length": 40,
        "emotion": ""
    },
    "徐志北": {
        "voice": "fish:",
        "voice_ids": [],
        "tts_model": FISH_FREE_TTS_MODEL,
        **FISH_DEFAULT_STYLE,
        "mp3_bitrate": 64,
        "speed": 0.98,
        "volume": 0.0,
        "temperature": 0.60,
        "top_p": 0.70,
        "latency": "balanced",
        "chunk_length": 200,
        "min_chunk_length": 35,
        "emotion": ""
    },
    "徐志北·心声": {
        "voice": "",
        "voice_ids": [],
        "tts_model": FISH_FREE_TTS_MODEL,
        **FISH_DEFAULT_STYLE,
        "mp3_bitrate": 64,
        "speed": 0.94,
        "volume": -2.5,
        "normalize_loudness": False,
        "temperature": 0.56,
        "top_p": 0.68,
        "latency": "balanced",
        "chunk_length": 200,
        "min_chunk_length": 35,
        "emotion": ""
    },
    "default": {
        "voice": "fish:",
        "voice_ids": [],
        **FISH_DEFAULT_STYLE,
        "mp3_bitrate": 64,
        "emotion": ""
    }
}


def _is_fish_voice(voice_str):
    return isinstance(voice_str, str) and voice_str.startswith("fish:")


def _is_edge_voice(voice_str):
    return isinstance(voice_str, str) and voice_str.startswith("edge:")


def _normalize_edge_param(value, kind):
    """统一 Edge rate/pitch/volume 格式，避免空串或错误符号导致无音频。"""
    # 电影旁白默认：略慢略沉，避免播音加速腔
    default_rate = default_config.get("旁白", {}).get("rate", "-8%")
    default_pitch = default_config.get("旁白", {}).get("pitch", "-4Hz")
    if value is None:
        value = ""
    s = str(value).strip()
    if kind == "rate":
        if not s:
            return default_rate
        if not s.endswith("%"):
            # 允许传 5 / +5
            try:
                n = int(float(s.replace("%", "")))
                return f"{n:+d}%"
            except Exception:
                return default_rate
        # 保证有正负号
        num = s[:-1]
        try:
            n = int(float(num))
            return f"{n:+d}%"
        except Exception:
            return default_rate
    if kind == "pitch":
        if not s:
            return default_pitch
        s = s.replace("hz", "Hz").replace("HZ", "Hz")
        if not s.lower().endswith("hz"):
            try:
                n = int(float(s))
                return f"{n:+d}Hz"
            except Exception:
                return default_pitch
        num = s[:-2]
        try:
            n = int(float(num))
            return f"{n:+d}Hz"
        except Exception:
            return default_pitch
    if kind == "volume":
        if not s:
            return "+0%"
        if not s.endswith("%"):
            try:
                n = int(float(s.replace("%", "")))
                return f"{n:+d}%"
            except Exception:
                return "+0%"
        num = s[:-1]
        try:
            n = int(float(num))
            return f"{n:+d}%"
        except Exception:
            return "+0%"
    return s


def _clamp_float(value, default, lo, hi):
    try:
        n = float(value)
        if n != n:
            return default
        return max(lo, min(hi, n))
    except Exception:
        return default


def _clamp_int(value, default, lo, hi):
    try:
        n = int(float(value))
        return max(lo, min(hi, n))
    except Exception:
        return default


def _normalize_bool(value, default=True):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    s = str(value).strip().lower()
    if s in {"1", "true", "yes", "on"}:
        return True
    if s in {"0", "false", "no", "off"}:
        return False
    return default


def _clean_token(value, pattern, max_len=64):
    s = str(value or "").strip()
    if not s or len(s) > max_len:
        return ""
    return s if re.fullmatch(pattern, s) else ""


def _normalize_fish_cfg(cfg):
    cfg = cfg or {}
    latency = str(cfg.get("latency", FISH_DEFAULT_STYLE["latency"]) or FISH_DEFAULT_STYLE["latency"]).strip()
    if latency not in {"low", "normal", "balanced"}:
        latency = FISH_DEFAULT_STYLE["latency"]
    chunk_length = _clamp_int(cfg.get("chunk_length"), FISH_DEFAULT_STYLE["chunk_length"], 100, 300)
    min_chunk_length = min(_clamp_int(cfg.get("min_chunk_length"), FISH_DEFAULT_STYLE["min_chunk_length"], 0, 100), chunk_length)
    fmt = str(cfg.get("format", FISH_DEFAULT_STYLE["format"]) or "mp3").strip().lower()
    if fmt not in FISH_AUDIO_FORMATS:
        fmt = "mp3"
    fmt_meta = FISH_AUDIO_FORMATS[fmt]
    mp3_bitrate = _clamp_int(cfg.get("mp3_bitrate"), FISH_DEFAULT_STYLE["mp3_bitrate"], 64, 192)
    if mp3_bitrate not in (64, 128, 192):
        mp3_bitrate = 128
    try:
        opus_bitrate = int(float(cfg.get("opus_bitrate", FISH_DEFAULT_STYLE["opus_bitrate"])))
    except Exception:
        opus_bitrate = -1000
    if opus_bitrate not in (-1000, 24000, 32000, 48000, 64000):
        opus_bitrate = -1000
    try:
        sample_rate = int(float(cfg.get("sample_rate", fmt_meta["default_rate"])))
    except Exception:
        sample_rate = fmt_meta["default_rate"]
    if sample_rate not in fmt_meta["rates"]:
        sample_rate = fmt_meta["default_rate"]
    return {
        "speed": round(_clamp_float(cfg.get("speed"), FISH_DEFAULT_STYLE["speed"], 0.5, 2.0), 2),
        "volume": round(_clamp_float(cfg.get("volume"), FISH_DEFAULT_STYLE["volume"], -20, 20), 1),
        "normalize_loudness": _normalize_bool(cfg.get("normalize_loudness"), FISH_DEFAULT_STYLE["normalize_loudness"]),
        "temperature": round(_clamp_float(cfg.get("temperature"), FISH_DEFAULT_STYLE["temperature"], 0, 1), 2),
        "top_p": round(_clamp_float(cfg.get("top_p"), FISH_DEFAULT_STYLE["top_p"], 0, 1), 2),
        "latency": latency,
        "chunk_length": chunk_length,
        "min_chunk_length": min_chunk_length,
        "repetition_penalty": round(_clamp_float(cfg.get("repetition_penalty"), FISH_DEFAULT_STYLE["repetition_penalty"], 1.0, 2.0), 2),
        "condition_on_previous_chunks": _normalize_bool(cfg.get("condition_on_previous_chunks"), FISH_DEFAULT_STYLE["condition_on_previous_chunks"]),
        "normalize": _normalize_bool(cfg.get("normalize"), FISH_DEFAULT_STYLE["normalize"]),
        "language": (
            FISH_DEFAULT_STYLE["language"]
            if cfg.get("language") is None
            else _clean_token(cfg.get("language"), r"[A-Za-z0-9_-]{1,35}", 35)
        ),
        "format": fmt,
        "mp3_bitrate": mp3_bitrate,
        "opus_bitrate": opus_bitrate,
        "sample_rate": sample_rate,
        "max_new_tokens": _clamp_int(cfg.get("max_new_tokens"), FISH_DEFAULT_STYLE["max_new_tokens"], 128, 4096),
        "early_stop_threshold": round(_clamp_float(cfg.get("early_stop_threshold"), FISH_DEFAULT_STYLE["early_stop_threshold"], 0.0, 1.0), 2),
        "quality_guard": _normalize_bool(cfg.get("quality_guard"), FISH_DEFAULT_STYLE["quality_guard"]),
        "pronunciation_dictionary_id": _clean_token(cfg.get("pronunciation_dictionary_id"), r"[A-Za-z0-9._:-]{1,128}", 128),
        "pronunciation_dictionary_version": _clean_token(cfg.get("pronunciation_dictionary_version"), r"[A-Za-z0-9._:-]{1,64}", 64),
    }


def _normalize_fish_tts_model(value, default=None):
    model = str(value or default or FISH_TTS_MODEL).strip()
    allowed = {m["id"] for m in FISH_TTS_MODELS}
    fallback = default or FISH_TTS_MODEL
    return model if model in allowed else fallback


def _normalize_voice_ids(cfg, voice):
    """从配置或 voice 解析音色候选 ID 列表（去空、去重、去 fish: 前缀）。"""
    raw = cfg.get("voice_ids") if isinstance(cfg, dict) else None
    ids = []
    if isinstance(raw, list):
        for item in raw:
            ids.extend(re.split(r"[,;\n ]+", str(item)))
    elif isinstance(raw, str) and raw.strip():
        ids = re.split(r"[,;\n ]+", raw)
    if not ids:
        single = str(voice or "").strip()
        if ":" in single:
            single = single.split(":", 1)[1]
        if single.strip():
            ids = [single.strip()]
    out = []
    seen = set()
    for item in ids:
        s = str(item).strip()
        if s.startswith("fish:"):
            s = s[5:].strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _normalize_config(data):
    """按引擎清洗字段：Edge 只保留 rate/pitch/volume；Fish 只保留人物 TTS 参数。"""
    if not isinstance(data, dict):
        return copy.deepcopy(default_config)

    cleaned = {}
    settings = data.get("__settings__", {}) if isinstance(data.get("__settings__", {}), dict) else {}
    allowed_fish_models = {m["id"] for m in FISH_TTS_MODELS}
    fish_tts_model = str(settings.get("fish_tts_model") or FISH_TTS_MODEL).strip()
    if fish_tts_model not in allowed_fish_models:
        fish_tts_model = FISH_TTS_MODEL
    free_tts_model = str(settings.get("free_tts_model") or "").strip()
    if free_tts_model not in VALID_FREE_TTS_MODELS:
        narr_m = str((data.get("旁白") or {}).get("tts_model") or "").strip() if isinstance(data.get("旁白"), dict) else ""
        free_tts_model = narr_m if narr_m in VALID_FREE_TTS_MODELS else FISH_FREE_TTS_MODEL
    paid_prefetch_mode = str(settings.get("paid_prefetch_mode") or "lookahead_1").strip().lower()
    if paid_prefetch_mode not in VALID_PAID_PREFETCH_MODES:
        paid_prefetch_mode = "lookahead_1"
    raw_free_br = settings.get("free_mp3_bitrate")
    if raw_free_br in VALID_FREE_MP3_BITRATES:
        free_mp3_bitrate = int(raw_free_br)
    else:
        narr_br = (data.get("旁白") or {}).get("mp3_bitrate") if isinstance(data.get("旁白"), dict) else None
        free_mp3_bitrate = int(narr_br) if narr_br in VALID_FREE_MP3_BITRATES else 64
    protag_enabled = bool(settings.get("protagonist_voice_enabled", False))
    action_mode = str(settings.get("action_voice_mode") or "follow_narrator").strip().lower()
    if action_mode not in VALID_ACTION_VOICE_MODES:
        action_mode = "follow_narrator"
    action_scope = str(settings.get("action_voice_scope") or "all").strip().lower()
    if action_scope not in VALID_ACTION_VOICE_SCOPES:
        action_scope = "all"
    cleaned["__settings__"] = {
        **settings,
        "fish_tts_model": fish_tts_model,
        "free_tts_model": free_tts_model,
        "paid_prefetch_mode": paid_prefetch_mode,
        "free_mp3_bitrate": free_mp3_bitrate,
        "protagonist_voice_enabled": protag_enabled,
        "action_voice_mode": action_mode,
        "action_voice_scope": action_scope,
    }

    for name, cfg in data.items():
        if name == "__settings__":
            continue
        if not isinstance(cfg, dict):
            cleaned[name] = copy.deepcopy(cfg)
            continue
        voice = cfg.get("voice", "")
        extras = copy.deepcopy(cfg)
        for key in ('voice', 'voice_ids', 'tts_model', 'rate', 'pitch', 'volume', 'emotion',
                    *FISH_DEFAULT_STYLE, 'stability', 'similarity_boost', 'style',
                    'use_speaker_boost', 'use_custom_settings'):
            extras.pop(key, None)
        if _is_edge_voice(voice):
            # 把已知不可用的云泽/晓甄自动替换成稳定默认
            edge_id = voice.split(":", 1)[1] if ":" in voice else EDGE_DEFAULT_VOICE
            if edge_id in EDGE_UNAVAILABLE_HINTS:
                print(f"[配置清洗] {name}: {edge_id} 不可用 → {EDGE_DEFAULT_VOICE}（{EDGE_UNAVAILABLE_HINTS[edge_id]}）")
                edge_id = EDGE_DEFAULT_VOICE
                voice = f"edge:{edge_id}"
            kept_ids = _normalize_voice_ids(cfg, "")
            edge_entry = {
                **extras,
                "voice": voice,
                "rate": _normalize_edge_param(cfg.get("rate", default_config["旁白"].get("rate", "-8%")), "rate"),
                "pitch": _normalize_edge_param(cfg.get("pitch", default_config["旁白"].get("pitch", "-4Hz")), "pitch"),
                "volume": _normalize_edge_param(cfg.get("volume", "+0%"), "volume"),
                "emotion": ""
            }
            if kept_ids:
                edge_entry["voice_ids"] = kept_ids
            cleaned[name] = edge_entry
        else:
            # 长期配置禁止绑定 emotion。
            # 旧版调试时可能把 whispers/angry/laughs 写进 json，加载/保存时一律清空。
            # 正式推演情绪只认台词内标签（由 main_template 把原文送入 TTS）。
            # 调音台「试听情感」仅通过 /api/tts?emotion= 临时注入，不落盘。
            raw_v = str(voice or "").strip()
            if name in ("动作", "徐志北·心声") and raw_v in ("", "fish:"):
                norm_voice = ""
            else:
                norm_voice = raw_v if _is_fish_voice(raw_v) else default_config["default"]["voice"]
            cleaned[name] = {
                **extras,
                "voice": norm_voice,
                "voice_ids": _normalize_voice_ids(cfg, norm_voice),
                "tts_model": _normalize_fish_tts_model(
                    cfg.get("tts_model"),
                    free_tts_model if name in FREE_DEFAULT_ROLES else fish_tts_model
                ),
                **_normalize_fish_cfg(cfg),
                "emotion": ""
            }
    for k, v in default_config.items():
        if k not in cleaned:
            cleaned[k] = copy.deepcopy(v)
    cleaned["__settings__"]["voice_tier"] = _infer_voice_tier(cleaned)
    return cleaned


class ConfigError(Exception):
    pass


def _load_config():
    """读取失败必须显式报错；读取操作不创建或修复磁盘文件。"""
    if not os.path.exists(CONFIG_FILE):
        return copy.deepcopy(default_config)
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            raw = json.load(f)
        if not isinstance(raw, dict) or not raw or any(
            name in raw and not isinstance(raw[name], dict) for name in default_config
        ):
            raise ValueError('配置结构不完整')
        return _normalize_config(raw)
    except (OSError, ValueError, TypeError) as exc:
        raise ConfigError('语音配置读取失败，原文件已保留。请检查 voice_config.json 后重试。') from exc


def _atomic_json_write(path, data):
    tmp_path = f"{path}.{uuid.uuid4().hex}.tmp"
    with FILE_WRITE_LOCK:
        try:
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)


def _save_config(data):
    if not isinstance(data, dict) or not data or not any(
        name != '__settings__' and isinstance(cfg, dict) and isinstance(cfg.get('voice'), str)
        for name, cfg in data.items()
    ):
        raise ValueError('未收到有效的角色音色配置，已取消保存。')
    if any(name in data and not isinstance(data[name], dict) for name in default_config):
        raise ValueError('角色配置格式不正确，已取消保存。')
    with FILE_WRITE_LOCK:
        if os.path.exists(CONFIG_FILE):
            _load_config()
        cleaned = _normalize_config(data)
        _atomic_json_write(CONFIG_FILE, cleaned)
    return cleaned


def _initialize_config():
    with FILE_WRITE_LOCK:
        if not os.path.exists(CONFIG_FILE):
            _atomic_json_write(CONFIG_FILE, copy.deepcopy(default_config))
        else:
            _load_config()

# ==========================================
# 语音仓库（全局长期音色池 · 独立于角色 voice_ids 收藏）
# 落盘：语音仓库/voice_repo.json
# ==========================================
VOICE_REPO_DIR = os.path.join(BASE_DIR, '语音仓库')
VOICE_REPO_FILE = os.path.join(VOICE_REPO_DIR, 'voice_repo.json')


def _load_voice_repo():
    """读取语音仓库；文件缺失或损坏时返回空列表。"""
    if not os.path.exists(VOICE_REPO_FILE):
        return []
    try:
        with open(VOICE_REPO_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        out = []
        seen = set()
        for item in data:
            if not isinstance(item, dict):
                continue
            vid = str(item.get('id') or '').strip()
            if not vid or vid in seen:
                continue
            seen.add(vid)
            out.append({
                'id': vid,
                'name': str(item.get('name') or '').strip(),
                'note': str(item.get('note') or '').strip(),
                'created_at': str(item.get('created_at') or '')
            })
        return out
    except Exception:
        return []


def _normalize_voice_repo_id(value):
    vid = str(value or '').strip()
    vid = re.sub(r'^(?:(?:fish:|reference_id\s*[:=]\s*)\s*)+', '', vid, flags=re.I).strip().strip('\"\'')
    if not vid or len(vid) > 160 or any(ord(ch) < 32 for ch in vid):
        return ''
    return vid


def _save_voice_repo(items):
    """写入语音仓库（先确保目录存在）。"""
    if not os.path.exists(VOICE_REPO_DIR):
        os.makedirs(VOICE_REPO_DIR)
    _atomic_json_write(VOICE_REPO_FILE, items)
    return items


@app.route('/api/voice_repo', methods=['GET'])
def get_voice_repo():
    items = _load_voice_repo()
    return jsonify({'items': items, 'count': len(items)})


@app.route('/api/voice_repo', methods=['POST'])
def add_voice_repo():
    data = request.json or {}
    vid = _normalize_voice_repo_id(data.get('id'))
    if not vid:
        return jsonify({'status': 'error', 'error': '缺少音色 ID', 'msg': '缺少音色 ID'}), 400
    with FILE_WRITE_LOCK:
        items = _load_voice_repo()
        if any(x['id'] == vid for x in items):
            return jsonify({'status': 'error', 'error': '该音色已在语音库中', 'msg': '该音色已在语音库中', 'items': items, 'count': len(items)}), 409
        items.append({
            'id': vid,
            'name': str(data.get('name') or '').strip(),
            'note': str(data.get('note') or '').strip(),
            'created_at': time.strftime('%Y-%m-%d %H:%M:%S')
        })
        _save_voice_repo(items)
    return jsonify({'status': 'success', 'msg': '已加入语音库', 'items': items, 'count': len(items)})


@app.route('/api/voice_repo', methods=['PATCH'])
def update_voice_repo():
    data = request.json or {}
    vid = _normalize_voice_repo_id(data.get('id'))
    if not vid:
        return jsonify({'status': 'error', 'error': '缺少音色 ID', 'msg': '缺少音色 ID'}), 400
    with FILE_WRITE_LOCK:
        items = _load_voice_repo()
        target = next((x for x in items if x['id'] == vid), None)
        if target is None:
            return jsonify({'status': 'error', 'error': '未找到该收藏音色', 'msg': '未找到该收藏音色', 'items': items, 'count': len(items)}), 404
        if 'name' in data:
            target['name'] = str(data.get('name') or '').strip()
        if 'note' in data:
            target['note'] = str(data.get('note') or '').strip()
        _save_voice_repo(items)
    return jsonify({'status': 'success', 'msg': '已更新收藏备注', 'items': items, 'count': len(items)})


@app.route('/api/voice_repo', methods=['DELETE'])
def delete_voice_repo():
    vid = (request.args.get('id') or '').strip()
    if not vid:
        return jsonify({'status': 'error', 'error': '缺少音色 ID', 'msg': '缺少音色 ID'}), 400
    with FILE_WRITE_LOCK:
        items = _load_voice_repo()
        before = len(items)
        items = [x for x in items if x['id'] != vid]
        _save_voice_repo(items)
    return jsonify({'status': 'success', 'msg': '已从语音库删除', 'removed': before - len(items), 'items': items, 'count': len(items)})


def _list_edge_voices_sync():
    """从 edge-tts 拉真实可用中文音色；失败则返回静态白名单。"""
    try:
        import asyncio
        import edge_tts

        async def _fetch():
            voices = await edge_tts.list_voices()
            zh = []
            for v in voices:
                short = v.get("ShortName") or ""
                locale = v.get("Locale") or ""
                if not (short.startswith("zh-") or locale.startswith("zh-")):
                    continue
                gender = v.get("Gender") or ""
                label = EDGE_VOICE_LABELS.get(short)
                if not label:
                    # FriendlyName 形如 Microsoft Yunyang Online (Natural) - Chinese (Mainland)
                    friendly = v.get("FriendlyName") or short
                    label = f"{short} ({gender})" if gender else f"{short} · {friendly}"
                zh.append({
                    "id": short,
                    "name": label,
                    "gender": gender,
                    "locale": locale
                })
            # 去重并稳定排序：男声叙事优先
            seen = set()
            uniq = []
            for item in zh:
                if item["id"] in seen:
                    continue
                seen.add(item["id"])
                uniq.append(item)

            def sort_key(x):
                prefer = {vid: i for i, vid in enumerate(EDGE_FALLBACK_VOICES)}
                return (prefer.get(x["id"], 100), x["id"])

            uniq.sort(key=sort_key)
            return uniq

        return asyncio.run(asyncio.wait_for(_fetch(), timeout=8))
    except Exception as e:
        print(f"⚠️ 拉取 Edge 音色列表失败，使用静态白名单: {e}")
        return [
            {"id": vid, "name": EDGE_VOICE_LABELS.get(vid, vid), "gender": "", "locale": "zh-CN"}
            for vid in EDGE_FALLBACK_VOICES
        ]


def _run_edge_tts(text, voice_id, rate, pitch, volume, output_file):
    import asyncio
    try:
        import edge_tts
    except ImportError:
        return None, '未安装 edge-tts 依赖（请运行 pip install edge-tts）'

    async def synthesize():
        last_error = 'Edge TTS 无音频返回'
        for candidate in dict.fromkeys([voice_id, *EDGE_FALLBACK_VOICES]):
            try:
                if os.path.exists(output_file):
                    os.remove(output_file)
                await edge_tts.Communicate(
                    text, candidate, rate=rate, pitch=pitch, volume=volume
                ).save(output_file)
                if not os.path.isfile(output_file) or os.path.getsize(output_file) == 0:
                    raise ValueError('音频为空')
                return candidate, None
            except Exception as exc:
                last_error = str(exc)
        print(f"⚠️ Edge TTS 全部候选音色合成失败 ({voice_id}): {last_error}")
        return None, last_error

    try:
        return asyncio.run(asyncio.wait_for(synthesize(), timeout=45))
    except Exception as exc:
        err = str(exc) or 'Edge TTS 等待超时'
        print(f"⚠️ Edge TTS 执行异常 ({voice_id}): {err}")
        return None, err

def _get_current_fish_tts_model():
    try:
        cfg = _load_config()
        model = str(cfg.get("__settings__", {}).get("fish_tts_model") or FISH_TTS_MODEL).strip()
    except Exception:
        model = FISH_TTS_MODEL
    allowed = {m["id"] for m in FISH_TTS_MODELS}
    return model if model in allowed else FISH_TTS_MODEL


def _fish_headers(tts_model=None, audio_format='mp3', api_key=None):
    key = api_key or _resolve_fish_api_key()[0]
    if not key:
        return None
    model = str(tts_model or _get_current_fish_tts_model() or FISH_TTS_MODEL).strip()
    allowed = {m["id"] for m in FISH_TTS_MODELS}
    if model not in allowed:
        model = FISH_TTS_MODEL
    fmt_meta = FISH_AUDIO_FORMATS.get(str(audio_format or 'mp3').lower(), FISH_AUDIO_FORMATS['mp3'])
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Accept": fmt_meta["mime"],
        "model": model
    }


def _fish_request_json(url, params=None, timeout=6, retries=0, api_key=None):
    key = api_key or _resolve_fish_api_key()[0]
    if not key:
        return None
    headers = {"Authorization": f"Bearer {key}"}
    last_err = None
    for attempt in range(max(1, int(retries) + 1)):
        try:
            res = _fish_http_get(url, headers=headers, params=params or {}, timeout=timeout)
            if res.status_code == 200:
                return res.json()
            last_err = f"Fish Audio 接口报错 {res.status_code}: {res.text[:300]}"
        except Exception as e:
            last_err = str(e)
            if attempt < max(0, int(retries)):
                time.sleep(0.8 * (attempt + 1))
    if last_err:
        print(f"⚠️ Fish Audio 请求失败（已重试）: {last_err}")
    return None


def _extract_fish_models(data):
    """兼容 Fish /model 返回的多种包装格式。"""
    if not data:
        return []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get('items') or data.get('models') or data.get('data') or data.get('results') or []
    else:
        items = []
    out = []
    for m in items:
        if not isinstance(m, dict):
            continue
        mid = str(m.get('_id') or m.get('id') or m.get('model_id') or m.get('reference_id') or '').strip()
        if not mid:
            continue
        title = m.get('title') or m.get('name') or m.get('nickname') or m.get('description') or mid
        lang = m.get('language') or m.get('locale') or ''
        visibility = m.get('visibility') or m.get('type') or ''
        label = str(title)
        extras = ' · '.join([str(x) for x in [lang, visibility] if x])
        if extras:
            label = f"{label} ({extras})"
        out.append({"id": mid, "name": label})
    # 去重
    seen, uniq = set(), []
    for item in out:
        if item['id'] in seen:
            continue
        seen.add(item['id'])
        uniq.append(item)
    return uniq


def _fish_reference_id(voice_id):
    voice_id = (voice_id or '').strip()
    if voice_id:
        return voice_id
    return FISH_DEFAULT_VOICE_ID


def _build_fish_payload(text, voice_id, cfg=None, tts_model=None, *, expressive_boost=0.0, raw_params=False, intimate_level=0):
    """Fish Audio /v1/tts：构建完整官方 v1 参数载荷（兼容 drama-3 / s2.1-pro / s2.1-pro-free / s2-pro）。"""
    raw_cfg = cfg if isinstance(cfg, dict) else {}
    fish_cfg = _normalize_fish_cfg(raw_cfg)
    fmt = fish_cfg["format"]
    model = str(tts_model or raw_cfg.get("tts_model") or FISH_TTS_MODEL).strip()
    boost = _clamp_float(expressive_boost, 0.0, 0.0, 0.12)
    intimate_lvl = _normalize_intimate_level(intimate_level)
    if model == "drama-3":
        # Drama 3 官方推荐 temp=0.90~1.00, top_p=0.88~0.95；chunk_length / repetition_penalty 等参数对 Drama 3 无效。
        temp = float(fish_cfg["temperature"])
        top_p = float(fish_cfg["top_p"])
        if not raw_params:
            if temp < 0.80:
                temp = 0.92
            if top_p < 0.82:
                top_p = 0.88
        if boost >= 0.01:
            temp = min(1.00, temp + boost)
            top_p = min(0.95, top_p + boost * 0.65)
        payload = {
            "text": text,
            "format": fmt,
            "sample_rate": fish_cfg["sample_rate"],
            "latency": "normal" if fish_cfg["latency"] == "balanced" else fish_cfg["latency"],
            "normalize": fish_cfg["normalize"],
            "temperature": round(temp, 2),
            "top_p": round(top_p, 2),
            "max_new_tokens": fish_cfg["max_new_tokens"],
        }
        # 戏剧表演默认关闭 quality-guard 以保留耳语/破音/笑声；仅当 raw_params=True 对照测试时透传
        use_guard = bool(fish_cfg["quality_guard"]) if (raw_params and "quality_guard" in raw_cfg) else False
        # 极短句（≤10 字，如“徐志北。”、“我让你起来。”）在标准语速下容易一口气滑过，默认微降 5% 留出情绪呼吸空间
        drama3_speed = fish_cfg["speed"]
        if not raw_params and drama3_speed >= 0.98 and '<slow>' not in (text or '').lower():
            spoken_plain = _BRACKET_TAG_RE.sub('', text or '')
            spoken_plain = _DRAMA3_XML_RE.sub('', spoken_plain)
            spoken_plain = re.sub(r'[\s，。！？…、；：""\'\'（）—·,.!?;:\-]+', '', spoken_plain)
            if 1 <= len(spoken_plain) <= 10:
                drama3_speed = round(max(0.90, drama3_speed * 0.95), 2)
    else:
        drama3_speed = fish_cfg["speed"]
        eff_latency = fish_cfg["latency"]
        if not raw_params and eff_latency == "normal":
            # S3 Pro / S3 Pro Free / S2.1 在 latency=normal 下会攒满整块才吐首字节；自动升级为流式低延迟档
            if model == "s3-pro":
                eff_latency = "low"
            elif model in ("s3-pro-free", "s2.1-pro", "s2.1-pro-free"):
                eff_latency = "balanced"
        payload = {
            "text": text,
            "format": fmt,
            "sample_rate": fish_cfg["sample_rate"],
            "latency": eff_latency,
            "normalize": fish_cfg["normalize"],
            "temperature": fish_cfg["temperature"],
            "top_p": fish_cfg["top_p"],
            "chunk_length": fish_cfg["chunk_length"],
            "min_chunk_length": fish_cfg["min_chunk_length"],
            "condition_on_previous_chunks": fish_cfg["condition_on_previous_chunks"],
            "max_new_tokens": fish_cfg["max_new_tokens"],
            "early_stop_threshold": fish_cfg["early_stop_threshold"],
        }
        if model not in ("s2.1-pro", "s2.1-pro-free", "s3-pro", "s3-pro-free"):
            payload["repetition_penalty"] = fish_cfg["repetition_penalty"]
        if boost >= 0.01:
            payload["temperature"] = round(min(0.92, float(payload["temperature"]) + boost), 2)
            payload["top_p"] = round(min(0.90, float(payload["top_p"]) + boost * 0.65), 2)
        # 亲密态或含显式呻吟/喘息/抽气/破音标签时，临时放行 quality-guard 以保留真实气声动态；日常态保持不变
        has_intimate_acoustics = (
            intimate_lvl != 0
            or boost >= 0.04
            or bool(_INTIMATE_ACTIVE_MOAN_PANT_RE.search(text or ''))
        )
        use_guard = bool(fish_cfg["quality_guard"]) and not has_intimate_acoustics
    if fmt == "mp3":
        payload["mp3_bitrate"] = fish_cfg["mp3_bitrate"]
    elif fmt == "opus":
        payload["opus_bitrate"] = fish_cfg["opus_bitrate"]
    if fish_cfg["language"]:
        payload["language"] = fish_cfg["language"]
    if use_guard:
        payload["features"] = ["quality-guard"]
    if fish_cfg["pronunciation_dictionary_id"]:
        dict_ref = {"id": fish_cfg["pronunciation_dictionary_id"]}
        if fish_cfg["pronunciation_dictionary_version"]:
            dict_ref["version"] = fish_cfg["pronunciation_dictionary_version"]
        payload["pronunciation_dictionary"] = [dict_ref]
    ref_id = _fish_reference_id(voice_id)
    if ref_id:
        payload["reference_id"] = ref_id
    payload["prosody"] = {
        "speed": drama3_speed,
        "volume": fish_cfg["volume"],
        "normalize_loudness": fish_cfg["normalize_loudness"]
    }
    if model in _FREE_FISH_MODELS:
        # Fish 免费模型拒绝自定义语速/音量（携带非零 prosody.speed / prosody.volume 会直接 400）；
        # 动作与心声的相对响度差改为前端增益补偿，保证免费声道稳定起播。
        payload["prosody"].pop("speed", None)
        payload["prosody"].pop("volume", None)
    return payload


PUBLIC_FILES = {
    'main_template.html', 'voice_manager.html', 'voice_client.js', 'data.json',
    'story_client.js', 'story_client.css',
    '存档/全局记忆库.txt', '存档/徐志北道具图鉴.txt',
}
IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg', '.avif'}
AUDIO_EXTENSIONS = {'.mp3', '.ogg', '.opus', '.wav', '.m4a', '.webm'}
_AUDIO_EXT_PRIORITY = {'.mp3': 6, '.ogg': 5, '.opus': 5, '.m4a': 4, '.wav': 3, '.webm': 2}
_GREETING_BUCKETS = ('s1', 's2', 's3', 'night', 'default')
_GREETING_BUCKET_PATTERNS = (
    ('s1', re.compile(r'^(?:s1|stage1)(?:$|[_-])', re.I)),
    ('s2', re.compile(r'^(?:s2|stage2)(?:$|[_-])', re.I)),
    ('s3', re.compile(r'^(?:s3|stage3)(?:$|[_-])', re.I)),
    ('night', re.compile(r'^night(?:$|[_-])', re.I)),
)
_AUDIO_ASSETS_CACHE = {}


def _classify_greeting_bucket(stem):
    text = str(stem or '').strip()
    for bucket, pat in _GREETING_BUCKET_PATTERNS:
        if pat.match(text):
            return bucket
    return 'default'


def _audio_dir_sig(audio_root):
    try:
        items = [(audio_root.name, audio_root.stat().st_mtime_ns)]
        amb = audio_root / 'ambient'
        if amb.is_dir():
            items.append(('ambient', amb.stat().st_mtime_ns))
            for p in _iter_ambient_files(amb):
                items.append(('ambient/' + p.relative_to(amb).as_posix(), p.stat().st_mtime_ns))
        greet = audio_root / 'greetings'
        if greet.is_dir():
            items.append(('greetings', greet.stat().st_mtime_ns))
            for sub in sorted(greet.iterdir(), key=lambda x: x.name):
                if not sub.is_dir() or sub.name.startswith('.'):
                    continue
                items.append(('greetings/' + sub.name, sub.stat().st_mtime_ns))
                for p in sorted(sub.iterdir(), key=lambda x: x.name):
                    if p.is_file() and not p.name.startswith('.') and p.suffix.lower() in AUDIO_EXTENSIONS:
                        items.append(('greetings/' + sub.name + '/' + p.name, p.stat().st_mtime_ns))
        return tuple(items)
    except OSError:
        return None


def _iter_ambient_files(folder):
    """递归列出背景音文件：允许按「场景/心绪/主题/提示音」分子目录归档；跳过以 . 或 _ 开头的目录（如 _unused 存放停用文件）。"""
    out = []
    try:
        for cur, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if not d.startswith('.') and not d.startswith('_'))
            for name in sorted(files):
                if name.startswith('.') or Path(name).suffix.lower() not in AUDIO_EXTENSIONS:
                    continue
                out.append(Path(cur) / name)
    except OSError:
        pass
    return out


def _scan_audio_bucket(audio_root, subdir):
    bucket = {}
    folder = audio_root / subdir
    if not folder.is_dir():
        return bucket
    for path in _iter_ambient_files(folder):
        ext = path.suffix.lower()
        prio = _AUDIO_EXT_PRIORITY.get(ext, 0)
        try:
            st = path.stat()
        except OSError:
            continue
        key = path.stem
        rank = (st.st_mtime_ns, prio)
        prev = bucket.get(key)
        if prev is None or rank > prev[0]:
            rel = '/'.join(url_quote(part, safe='') for part in path.relative_to(folder).parts)
            url = '/txt文件/audio/' + subdir + '/' + rel + f'?v={int(st.st_mtime)}'
            bucket[key] = (rank, url, path)
    return bucket


def _scan_greeting_assets(audio_root):
    greetings = {}
    root_dir = audio_root / 'greetings'
    if not root_dir.is_dir():
        return greetings
    for char_dir in sorted(root_dir.iterdir(), key=lambda x: x.name):
        if not char_dir.is_dir() or char_dir.name.startswith('.'):
            continue
        dedup = {}
        for path in char_dir.iterdir():
            if not path.is_file() or path.name.startswith('.'):
                continue
            ext = path.suffix.lower()
            prio = _AUDIO_EXT_PRIORITY.get(ext, 0)
            if not prio:
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            key = path.stem
            rank = (st.st_mtime_ns, prio)
            prev = dedup.get(key)
            if prev is None or rank > prev[0]:
                url = (
                    '/txt文件/audio/greetings/'
                    + url_quote(char_dir.name, safe='') + '/'
                    + url_quote(path.name, safe='')
                    + f'?v={int(st.st_mtime)}'
                )
                dedup[key] = (rank, url)
        if not dedup:
            continue
        grouped = {b: [] for b in _GREETING_BUCKETS}
        for key in sorted(dedup.keys()):
            bucket = _classify_greeting_bucket(key)
            grouped[bucket].append({'id': key, 'url': dedup[key][1]})
        greetings[char_dir.name] = grouped
    return greetings


def scan_audio_assets(root=None):
    """自动扫描 txt文件/audio/ambient/ 与 txt文件/audio/greetings/ 本地音频资产（零配置即放即用）。"""
    base = Path(root or BASE_DIR).resolve()
    audio_root = (base / 'txt文件' / 'audio').resolve()
    empty = {'ambient': {}, 'greetings': {}}
    if not audio_root.is_dir():
        return empty
    sig = _audio_dir_sig(audio_root)
    cache_key = str(audio_root)
    cached = _AUDIO_ASSETS_CACHE.get(cache_key)
    if sig is not None and cached and cached[0] == sig:
        return cached[1]

    ambient_raw = _scan_audio_bucket(audio_root, 'ambient')
    greetings = _scan_greeting_assets(audio_root)
    result = {
        'ambient': {k: v[1] for k, v in ambient_raw.items()},
        'greetings': greetings,
    }
    if sig is not None:
        _AUDIO_ASSETS_CACHE[cache_key] = (sig, result)
    return result


_THUMB_SPECS = {'avatar': (160, 82), 'plate': (720, 84)}


def _resolve_image_thumb(root, image_root, target, thumb_mode):
    if thumb_mode not in _THUMB_SPECS:
        return target
    try:
        rel = target.relative_to(image_root)
    except ValueError:
        return target
    if any(part.startswith(('.', '_')) for part in rel.parts):
        return target
    src_mtime = target.stat().st_mtime_ns
    pre = image_root / '_thumbs' / rel.parent / f'{rel.stem}.{thumb_mode}.webp'
    if pre.is_file():
        try:
            if pre.stat().st_mtime_ns >= src_mtime:
                return pre
        except OSError:
            pass
    try:
        from PIL import Image
    except Exception:
        return pre if pre.is_file() else target
    cache_dir = root / '.round-runtime' / 'thumbs'
    cache_key = hashlib.sha1(f'{rel.as_posix()}:{src_mtime}:{thumb_mode}'.encode('utf-8')).hexdigest()[:20]
    cached = cache_dir / f'{cache_key}.{thumb_mode}.webp'
    if cached.is_file():
        try:
            if cached.stat().st_size > 0:
                return cached
        except OSError:
            pass
    tmp = None
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        max_w, quality = _THUMB_SPECS[thumb_mode]
        with Image.open(target) as im:
            conv = im.convert('RGBA') if im.mode in ('RGBA', 'LA', 'P') else im.convert('RGB')
            w, h = conv.size
            if w > max_w:
                conv = conv.resize((max_w, max(1, int(round(h * (max_w / w))))), Image.Resampling.LANCZOS)
            tmp = cached.with_name(f'{cached.name}.{uuid.uuid4().hex}.tmp.webp')
            conv.save(tmp, format='WEBP', quality=quality, method=4)
            os.replace(tmp, cached)
            tmp = None
        return cached
    except Exception:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        return pre if pre.is_file() else target


def _serve_public_file(filename):
    root = Path(BASE_DIR).resolve()
    target = (root / filename).resolve()
    image_root = (root / 'txt文件' / 'image').resolve()
    audio_root = (root / 'txt文件' / 'audio').resolve()
    image_allowed = target.is_relative_to(image_root) and target.suffix.lower() in IMAGE_EXTENSIONS
    audio_allowed = target.is_relative_to(audio_root) and target.suffix.lower() in AUDIO_EXTENSIONS
    if (not target.is_relative_to(root) or not target.is_file() or
            any(part.startswith('.') for part in Path(filename).parts) or
            not (filename in PUBLIC_FILES or image_allowed or audio_allowed)):
        abort(404)
    serve_path = target
    if image_allowed:
        thumb_mode = (request.args.get('thumb') or '').strip().lower()
        if thumb_mode in _THUMB_SPECS:
            serve_path = _resolve_image_thumb(root, image_root, target, thumb_mode)
    response = send_file(serve_path)
    if filename in {'main_template.html', 'voice_manager.html', 'voice_client.js', 'story_client.js', 'story_client.css', 'data.json'}:
        response.headers['Cache-Control'] = 'no-cache'
    elif image_allowed or audio_allowed:
        response.headers['Cache-Control'] = 'public, max-age=86400'
    return response


@app.route('/<path:filename>')
def public_file(filename):
    return _serve_public_file(filename)


@app.route('/')
def index():
    return _serve_public_file('main_template.html')


@app.route('/admin')
def admin():
    return _serve_public_file('voice_manager.html')


@app.route('/api/audio_assets', methods=['GET'])
def audio_assets_api():
    """返回本地音频资产清单（txt文件/audio/ambient/ 背景音景与 txt文件/audio/greetings/ 角色入场语音）。"""
    assets = scan_audio_assets(BASE_DIR)
    return jsonify({
        'ambient': assets['ambient'],
        'greetings': assets['greetings'],
        'audio_root': 'txt文件/audio/ambient/',
        'greetings_root': 'txt文件/audio/greetings/',
    })


@app.route('/api/fish_key', methods=['GET', 'POST', 'DELETE'])
def fish_key_api():
    """管理本机受保护的 Fish Audio API Key 缓存（.cache/fish_api_key.json），永不回显明文。"""
    if request.method == 'GET':
        key, source = _resolve_fish_api_key()
        return jsonify({
            'configured': bool(key),
            'masked': _mask_fish_key(key) if key else '',
            'source': source,
            'cache_path': '.cache/fish_api_key.json',
        })
    if request.method == 'DELETE':
        try:
            _clear_cached_fish_key()
            with _S3_FALLBACK_LOCK:
                _S3_FALLBACK_ACTIVE.clear()
            key, source = _resolve_fish_api_key()
            return jsonify({
                'status': 'success',
                'msg': '已清除本地缓存密钥' + ('（当前仍检测到环境变量回退）' if key else '。'),
                'configured': bool(key),
                'masked': _mask_fish_key(key) if key else '',
                'source': source,
            })
        except OSError:
            return jsonify({'error': '清除本地密钥缓存失败，请检查文件权限。'}), 503

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({'error': '请求体必须是 JSON 对象。'}), 400
    raw_key = payload.get('api_key', '')
    verify = bool(payload.get('verify', False))
    try:
        saved = _save_cached_fish_key(raw_key)
        with _S3_FALLBACK_LOCK:
            _S3_FALLBACK_ACTIVE.clear()
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    except OSError:
        return jsonify({'error': '写入本地密钥缓存失败，请检查存储空间或权限。'}), 503

    verify_ok = None
    verify_msg = ''
    if verify:
        credit = _fish_request_json(
            f"{FISH_BASE_URL}/wallet/self/api-credit",
            params={"check_free_credit": "true"},
            timeout=6,
            retries=0,
            api_key=saved,
        )
        verify_ok = credit is not None
        verify_msg = '密钥已保存且连通正常。' if verify_ok else '密钥已保存，但余额探针未通过（请核对密钥或网络）。'
    return jsonify({
        'status': 'success',
        'msg': verify_msg or '密钥已保存至本机受保护缓存（.cache/fish_api_key.json）。',
        'configured': True,
        'masked': _mask_fish_key(saved),
        'source': 'local_cache',
        'verified': verify_ok,
    })


@app.route('/api/voice_tier', methods=['POST'])
def voice_tier_api():
    """一键切换三档语音品质：free(全免费推荐) / pro(三女主S3 Pro) / drama(三女主Drama 3高消费)，并联动切换模型级声学画像。"""
    payload = request.get_json(silent=True) or {}
    tier = str(payload.get('tier') or '').strip().lower() if isinstance(payload, dict) else ''
    if tier not in VOICE_TIERS:
        return jsonify({'error': '不支持的语音档位，仅允许 free / pro / drama。'}), 400
    spec = VOICE_TIERS[tier]
    try:
        with FILE_WRITE_LOCK:
            cfg = _load_config()
            settings = cfg.setdefault('__settings__', {})
            free_model = str(settings.get('free_tts_model') or FISH_FREE_TTS_MODEL).strip()
            if free_model not in VALID_FREE_TTS_MODELS:
                free_model = FISH_FREE_TTS_MODEL
            heroine_model = free_model if tier == 'free' else spec['heroine_model']
            if heroine_model == 'drama-3':
                role_profiles = DRAMA3_ROLE_PROFILES
            elif heroine_model == 's3-pro':
                role_profiles = S3_PRO_ROLE_PROFILES
            else:
                role_profiles = S2_ROLE_PROFILES
            settings['fish_tts_model'] = heroine_model
            settings['voice_tier'] = tier
            for heroine in VOICED_HEROINES:
                if isinstance(cfg.get(heroine), dict) and not _is_edge_voice(cfg[heroine].get('voice', '')):
                    cfg[heroine]['tts_model'] = heroine_model
                    prof = role_profiles.get(heroine)
                    if prof:
                        cfg[heroine].update(prof)
            for role_name in FREE_DEFAULT_ROLES:
                if isinstance(cfg.get(role_name), dict) and not _is_edge_voice(cfg[role_name].get('voice', '')):
                    cfg[role_name]['tts_model'] = free_model
            if isinstance(cfg.get('default'), dict) and not _is_edge_voice(cfg['default'].get('voice', '')):
                cfg['default']['tts_model'] = free_model
            cleaned = _save_config(cfg)
        return jsonify({
            'status': 'success',
            'tier': tier,
            'msg': f'已切换至 {spec["label"]}',
            'config': cleaned,
        })
    except ConfigError as exc:
        return jsonify({'error': str(exc)}), 409
    except (ValueError, OSError) as exc:
        return jsonify({'error': f'档位切换失败：{exc}'}), 503


@app.route('/api/voice_design', methods=['POST'])
def voice_design_api():
    """代理 Fish Audio 官方 POST /v1/voice-design（model: voice-design-1），用于 /admin 角色母带工坊生成多组高动态候选 WAV。"""
    api_key, _ = _resolve_fish_api_key()
    if not api_key:
        return jsonify({'error': '尚未配置 Fish Audio 密钥，请在「系统设置」或「声学工坊」填入保存。'}), 503
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': '请求体必须是 JSON 对象。'}), 400
    description = str(data.get('description') or '').strip()
    text = str(data.get('text') or '').strip()
    if len(description) < 5 or len(description) > 500:
        return jsonify({'error': '音色描述需在 5～500 字之间。'}), 400
    if len(text) < 5 or len(text) > 300:
        return jsonify({'error': '试音脚本需在 5～300 字之间。'}), 400
    language = str(data.get('language') or 'zh').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{2,16}', language):
        language = 'zh'
    try:
        count = max(2, min(4, int(data.get('count', 3))))
    except (TypeError, ValueError):
        count = 3
    temperature = round(_clamp_float(data.get('temperature'), 0.9, 0.3, 1.0), 2)
    req_body = {
        'description': description,
        'text': text,
        'language': language,
        'count': count,
        'temperature': temperature,
    }
    headers = {
        'Authorization': f'Bearer {api_key}',
        'model': 'voice-design-1',
        'Content-Type': 'application/json',
    }
    try:
        resp = _fish_http_post(
            f'{FISH_BASE_URL}/v1/voice-design',
            json=req_body,
            headers=headers,
            timeout=60,
        )
        if resp.status_code != 200:
            status = resp.status_code
            if status == 429:
                _record_fish_429()
            msg = 'Voice Design 生成失败，请稍后重试。'
            if status in (401, 403):
                msg = 'Fish Audio 密钥无效或无 Voice Design 权限。'
            elif status in (402, 429):
                msg = 'Fish Audio 额度不足或请求过于频繁，请稍后重试。'
            return jsonify({'error': msg}), (429 if status == 429 else 502)
        raw = resp.json()
        _record_fish_ok()
    except requests.Timeout:
        return jsonify({'error': 'Voice Design 生成超时，请稍后重试。'}), 504
    except (requests.RequestException, ValueError):
        return jsonify({'error': '连接 Fish Audio Voice Design 服务失败。'}), 502

    raw_cands = raw.get('candidates') if isinstance(raw, dict) else None
    if not isinstance(raw_cands, list) or not raw_cands:
        return jsonify({'error': 'Voice Design 未返回有效候选音频。'}), 502
    cleaned = []
    for idx, item in enumerate(raw_cands[:4]):
        if not isinstance(item, dict):
            continue
        b64 = str(item.get('audio_base64') or '').strip()
        if not b64:
            continue
        cleaned.append({
            'id': str(item.get('id') or f'cand_{idx}'),
            'index': int(item.get('index', idx)) if isinstance(item.get('index'), int) else idx,
            'audio_base64': b64,
            'sample_rate': int(item.get('sample_rate') or 44100),
            'duration_ms': int(item.get('duration_ms') or 0),
            'text': str(item.get('text') or text),
            'language': str(item.get('language') or language),
        })
    if not cleaned:
        return jsonify({'error': 'Voice Design 候选音频解码为空。'}), 502
    return jsonify({
        'status': 'success',
        'candidates': cleaned,
        'count': len(cleaned),
    })


@app.route('/api/voice_routing', methods=['POST'])
def voice_routing_api():
    """原子更新主角配音、动作声线路由、免费通道模型/码率与付费预热策略（不覆盖角色详细音色）。"""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not payload:
        return jsonify({'error': '请提供需要更新的语音路由项。'}), 400
    allowed_keys = {
        'protagonist_voice_enabled', 'action_voice_mode', 'action_voice_scope',
        'free_tts_model', 'paid_prefetch_mode', 'free_mp3_bitrate',
    }
    patch_keys = set(payload.keys()) & allowed_keys
    if not patch_keys:
        return jsonify({'error': '未提供合法的语音路由字段。'}), 400
    try:
        with FILE_WRITE_LOCK:
            cfg = _load_config()
            settings = cfg.setdefault('__settings__', {})
            if 'protagonist_voice_enabled' in payload:
                val = payload['protagonist_voice_enabled']
                if not isinstance(val, bool):
                    return jsonify({'error': 'protagonist_voice_enabled 必须为布尔值。'}), 400
                settings['protagonist_voice_enabled'] = val
            if 'action_voice_mode' in payload:
                mode = str(payload['action_voice_mode'] or '').strip().lower()
                if mode not in VALID_ACTION_VOICE_MODES:
                    return jsonify({'error': 'action_voice_mode 仅允许 follow_narrator / separate / muted。'}), 400
                settings['action_voice_mode'] = mode
            if 'action_voice_scope' in payload:
                scope = str(payload['action_voice_scope'] or '').strip().lower()
                if scope not in VALID_ACTION_VOICE_SCOPES:
                    return jsonify({'error': 'action_voice_scope 仅允许 all / heroines。'}), 400
                settings['action_voice_scope'] = scope
            if 'free_tts_model' in payload:
                fm = str(payload['free_tts_model'] or '').strip()
                if fm not in VALID_FREE_TTS_MODELS:
                    return jsonify({'error': 'free_tts_model 仅允许 s3-pro-free / s2.1-pro-free。'}), 400
                settings['free_tts_model'] = fm
                cur_tier = str(settings.get('voice_tier') or _infer_voice_tier(cfg)).strip().lower()
                for role_name in FREE_DEFAULT_ROLES:
                    if isinstance(cfg.get(role_name), dict) and not _is_edge_voice(cfg[role_name].get('voice', '')):
                        cfg[role_name]['tts_model'] = fm
                if isinstance(cfg.get('default'), dict) and not _is_edge_voice(cfg['default'].get('voice', '')):
                    cfg['default']['tts_model'] = fm
                if cur_tier == 'free':
                    settings['fish_tts_model'] = fm
                    for heroine in VOICED_HEROINES:
                        if isinstance(cfg.get(heroine), dict) and not _is_edge_voice(cfg[heroine].get('voice', '')):
                            cfg[heroine]['tts_model'] = fm
            if 'paid_prefetch_mode' in payload:
                pm = str(payload['paid_prefetch_mode'] or '').strip().lower()
                if pm not in VALID_PAID_PREFETCH_MODES:
                    return jsonify({'error': 'paid_prefetch_mode 仅允许 off / lookahead_1 / lookahead_2。'}), 400
                settings['paid_prefetch_mode'] = pm
            if 'free_mp3_bitrate' in payload:
                try:
                    br = int(payload['free_mp3_bitrate'])
                except (TypeError, ValueError):
                    br = -1
                if br not in VALID_FREE_MP3_BITRATES:
                    return jsonify({'error': 'free_mp3_bitrate 仅允许 64 或 128。'}), 400
                settings['free_mp3_bitrate'] = br
                for role_name in FREE_DEFAULT_ROLES:
                    if isinstance(cfg.get(role_name), dict) and not _is_edge_voice(cfg[role_name].get('voice', '')):
                        cfg[role_name]['mp3_bitrate'] = br
                if isinstance(cfg.get('default'), dict) and not _is_edge_voice(cfg['default'].get('voice', '')):
                    cfg['default']['mp3_bitrate'] = br
            cleaned = _save_config(cfg)
        out_settings = cleaned.get('__settings__', {})
        return jsonify({
            'status': 'success',
            'msg': '语音路由已更新',
            'routing': {
                'protagonist_voice_enabled': bool(out_settings.get('protagonist_voice_enabled', False)),
                'action_voice_mode': out_settings.get('action_voice_mode', 'follow_narrator'),
                'action_voice_scope': out_settings.get('action_voice_scope', 'all'),
                'free_tts_model': out_settings.get('free_tts_model', FISH_FREE_TTS_MODEL),
                'paid_prefetch_mode': out_settings.get('paid_prefetch_mode', 'lookahead_1'),
                'free_mp3_bitrate': int(out_settings.get('free_mp3_bitrate', 64)),
            },
            'config': cleaned,
        })
    except ConfigError as exc:
        return jsonify({'error': str(exc)}), 409
    except (ValueError, OSError) as exc:
        return jsonify({'error': f'语音路由保存失败：{exc}'}), 503


@app.route('/api/voices', methods=['GET'])
def get_voices():
    """返回 Fish Audio 可选音色模型。"""
    key, _ = _resolve_fish_api_key()
    if not key:
        return jsonify({"voices": [], "error": "missing FISH_API_KEY", "tts_models": FISH_TTS_MODELS}), 200

    search = (request.args.get("search") or request.args.get("title") or "").strip()
    own_data = None if search else _fish_request_json(f"{FISH_BASE_URL}/model", params={"page_size": 100, "self": "true"}, api_key=key)
    public_params = {"page_size": 100}
    if search:
        public_params["title"] = search[:80]
    else:
        public_params["sort_by"] = "task_count"
    public_data = _fish_request_json(f"{FISH_BASE_URL}/model", params=public_params, api_key=key)
    voice_list = _extract_fish_models(own_data) + _extract_fish_models(public_data)

    # 去重：自己的私有/克隆模型优先，其次公开模型。
    seen, deduped = set(), []
    for item in voice_list:
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        deduped.append(item)
    voice_list = deduped

    # 若后端常量指定了默认音色，但公开/私有列表没返回，也补进下拉框。
    if not search and FISH_DEFAULT_VOICE_ID and not any(v["id"] == FISH_DEFAULT_VOICE_ID for v in voice_list):
        voice_list.insert(0, {"id": FISH_DEFAULT_VOICE_ID, "name": "默认 Fish 音色（来自 FISH_DEFAULT_VOICE_ID）"})

    return jsonify({
        "voices": voice_list,
        "provider": "fish",
        "search": search,
        "count": len(voice_list),
        "mode": "search" if search else "default",
        "tts_model": _get_current_fish_tts_model(),
        "tts_models": FISH_TTS_MODELS
    })


@app.route('/api/edge_voices', methods=['GET'])
def get_edge_voices():
    """返回当前环境真正可用的 Edge 中文音色（动态）。"""
    voices = _list_edge_voices_sync()
    return jsonify({
        "voices": voices,
        "default": EDGE_DEFAULT_VOICE,
        "unavailable_hints": EDGE_UNAVAILABLE_HINTS
    })


@app.route('/api/fish_wallet', methods=['GET'])
def get_fish_wallet():
    """返回 Fish Audio 套餐与 API Credit，用于调音台快速查看余额。"""
    key, _ = _resolve_fish_api_key()
    if not key:
        return jsonify({"ok": False, "error": "missing FISH_API_KEY"}), 200

    package = _fish_request_json(f"{FISH_BASE_URL}/wallet/self/package", timeout=6, retries=0, api_key=key)
    credit = _fish_request_json(
        f"{FISH_BASE_URL}/wallet/self/api-credit",
        params={"check_free_credit": "true"},
        timeout=6,
        retries=0,
        api_key=key,
    )
    warnings = []
    if package is None:
        warnings.append("套餐查询失败（网络或限流），不影响 TTS 生成")
    if credit is None:
        warnings.append("API Credit 查询失败（网络或限流），不影响 TTS 生成")
    return jsonify({
        "ok": not warnings,
        "package": package,
        "api_credit": credit,
        "warnings": warnings
    })


@app.route('/api/config', methods=['GET'])
def get_config():
    try:
        return jsonify(_load_config())
    except ConfigError as exc:
        return jsonify({'error': str(exc)}), 503


@app.route('/api/config', methods=['POST'])
def save_config():
    try:
        cleaned = _save_config(request.get_json(silent=True))
        return jsonify({'status': 'success', 'msg': '配置已保存', 'config': cleaned})
    except ConfigError as exc:
        return jsonify({'error': str(exc)}), 409
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    except OSError:
        return jsonify({'error': '保存失败，原配置已保留，请检查存储空间或权限。'}), 503


def _find_cfg_by_voice(raw_voice_param, speaker='', all_cfg=None):
    all_cfg = all_cfg if isinstance(all_cfg, dict) else _load_config()
    sp_name = str(speaker or '').strip()
    if sp_name and sp_name != '__settings__' and isinstance(all_cfg.get(sp_name), dict):
        return all_cfg[sp_name]
    for k, v in all_cfg.items():
        if k == '__settings__':
            continue
        if isinstance(v, dict) and v.get('voice') == raw_voice_param:
            return v
    if raw_voice_param.startswith('edge:'):
        return all_cfg.get('旁白', default_config['旁白'])
    return {}


def _cleanup_temp_audio():
    vosi_dir = os.path.join(BASE_DIR, 'vosi')
    if not os.path.isdir(vosi_dir):
        return
    cutoff = time.time() - TEMP_AUDIO_MAX_AGE_SECONDS
    for item in Path(vosi_dir).glob('temp_audio_*.mp3'):
        try:
            if item.stat().st_mtime < cutoff:
                item.unlink()
        except OSError:
            pass


def _request_tts_data():
    payload = request.get_json(silent=True) if request.method == 'POST' else None
    return payload if isinstance(payload, dict) else request.args.to_dict(flat=True)


class TtsError(Exception):
    def __init__(
        self,
        message,
        status=502,
        *,
        error_code='tts_error',
        upstream_status=None,
        error_stage='',
        error_detail='',
        retry_after=None,
    ):
        super().__init__(message)
        self.status = int(status or 502)
        self.error_code = str(error_code or 'tts_error')
        self.upstream_status = int(upstream_status) if upstream_status is not None else None
        self.error_stage = str(error_stage or '')
        self.error_detail = _sanitize_diag_text(error_detail)
        self.retry_after = float(retry_after) if retry_after is not None else None


def _is_paid_tts_model(tts_model):
    m = str(tts_model or '').strip().lower()
    return bool(m and m != 'edge' and not m.endswith('-free'))


def _disk_cache_path(key, bucket=None):
    s = str(key or '').strip()
    if not TTS_DISK_CACHE_DIR or not _HEX64_RE.fullmatch(s):
        return ''
    if bucket in ('paid', 'free'):
        return os.path.join(TTS_DISK_CACHE_DIR, bucket, f'{s}.bin')
    return os.path.join(TTS_DISK_CACHE_DIR, f'{s}.bin')


def _disk_cache_candidates(key, *, is_paid=False):
    primary = 'paid' if is_paid else 'free'
    secondary = 'free' if is_paid else 'paid'
    paths = [
        _disk_cache_path(key, primary),
        _disk_cache_path(key),
        _disk_cache_path(key, secondary),
    ]
    return [p for p in paths if p]


_MP3_BITRATES_V1_L1 = (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448, 0)
_MP3_BITRATES_V1_L2 = (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 0)
_MP3_BITRATES_V1_L3 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
_MP3_BITRATES_V2_L1 = (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256, 0)
_MP3_BITRATES_V2_L23 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
_MP3_SAMPLE_RATES = {
    3: (44100, 48000, 32000),  # MPEG 1
    2: (22050, 24000, 16000),  # MPEG 2
    0: (11025, 12000, 8000),   # MPEG 2.5
}


def _parse_mpeg_frame_header(data, pos):
    """解析单个 4 字节 MPEG Audio 帧头，返回 (frame_len, frame_duration_ms) 或 None。"""
    if pos + 4 > len(data):
        return None
    b0, b1, b2 = data[pos], data[pos + 1], data[pos + 2]
    if b0 != 0xFF or (b1 & 0xE0) != 0xE0:
        return None
    ver = (b1 >> 3) & 0x03
    layer = (b1 >> 1) & 0x03
    br_idx = (b2 >> 4) & 0x0F
    sr_idx = (b2 >> 2) & 0x03
    pad = (b2 >> 1) & 0x01
    if ver == 1 or layer == 0 or br_idx in (0, 15) or sr_idx == 3:
        return None
    sr = _MP3_SAMPLE_RATES[ver][sr_idx]
    if ver == 3:
        br_kbps = (_MP3_BITRATES_V1_L3 if layer == 1 else (_MP3_BITRATES_V1_L2 if layer == 2 else _MP3_BITRATES_V1_L1))[br_idx]
    else:
        br_kbps = (_MP3_BITRATES_V2_L1 if layer == 3 else _MP3_BITRATES_V2_L23)[br_idx]
    if br_kbps <= 0 or sr <= 0:
        return None
    bps = br_kbps * 1000
    if layer == 3:  # Layer I
        samples = 384
        frame_len = ((12 * bps // sr) + pad) * 4
    elif layer == 2 or ver == 3:  # Layer II or MPEG1 Layer III
        samples = 1152
        frame_len = (144 * bps // sr) + pad
    else:  # MPEG2 / MPEG2.5 Layer III
        samples = 576
        frame_len = (72 * bps // sr) + pad
    if frame_len < 24:
        return None
    return frame_len, (samples * 1000.0) / sr


def _validate_audio_bytes(audio, fmt='mp3'):
    """纯 Python 音频可用性校验（零原生依赖）：校验容器头、连续有效音频帧与估算时长 > 0。返回 (ok, duration_ms, reason)。"""
    if not audio or not isinstance(audio, (bytes, bytearray, memoryview)):
        return False, 0.0, 'empty_audio'
    data = bytes(audio)
    n = len(data)
    kind = str(fmt or 'mp3').strip().lower()
    if kind in ('mpeg', 'audio/mpeg'):
        kind = 'mp3'
    elif kind in ('ogg', 'audio/ogg', 'audio/opus'):
        kind = 'opus'
    elif kind in ('audio/wav', 'audio/x-wav'):
        kind = 'wav'

    if kind == 'mp3':
        offset = 0
        # 跳过头部零个或多个 ID3v2 标签
        while offset + 10 <= n and data[offset:offset + 3] == b'ID3':
            b6, b7, b8, b9 = data[offset + 6], data[offset + 7], data[offset + 8], data[offset + 9]
            if (b6 | b7 | b8 | b9) & 0x80:
                return False, 0.0, 'corrupt_id3_header'
            tag_size = (b6 << 21) | (b7 << 14) | (b8 << 7) | b9
            footer = 10 if (data[offset + 5] & 0x10) else 0
            offset += 10 + tag_size + footer
            if offset >= n:
                return False, 0.0, 'id3_only_no_frames'
        if n - offset < 48:
            return False, 0.0, 'mp3_payload_too_short'
        # 在偏移后最多 2048 字节窗口内定位连续有效 MPEG 音频帧
        scan_end = min(n - 4, offset + 2048)
        best_frames = 0
        best_dur = 0.0
        pos = offset
        while pos <= scan_end:
            parsed = _parse_mpeg_frame_header(data, pos)
            if parsed is None:
                pos += 1
                continue
            cur = pos
            frames = 0
            dur_ms = 0.0
            # 沿帧边界连续步进验证，最多查 8 帧即可确认结构合法且时长 > 0（耗时 < 0.05ms）
            while cur + 4 <= n and frames < 8:
                step = _parse_mpeg_frame_header(data, cur)
                if step is None:
                    break
                flen, fdur = step
                if cur + flen > n:
                    break
                frames += 1
                dur_ms += fdur
                cur += flen
            if frames > best_frames:
                best_frames = frames
                best_dur = dur_ms
            if frames >= 2 and dur_ms >= 40.0:
                return True, round(dur_ms, 1), 'ok'
            pos += 1
        return False, round(best_dur, 1), f'mp3_invalid_frames(frames={best_frames})'

    if kind == 'wav':
        if n < 44 or data[:4] != b'RIFF' or data[8:12] != b'WAVE':
            return False, 0.0, 'wav_invalid_header'
        pos = 12
        byte_rate = 0
        data_size = 0
        while pos + 8 <= n:
            cid = data[pos:pos + 4]
            csize = int.from_bytes(data[pos + 4:pos + 8], 'little')
            cstart = pos + 8
            if cid == b'fmt ' and csize >= 16 and cstart + 16 <= n:
                byte_rate = int.from_bytes(data[cstart + 8:cstart + 12], 'little')
            elif cid == b'data':
                avail = (n - cstart) if csize == 0 else max(0, min(csize, n - cstart))
                data_size = avail
                break
            pos = cstart + csize + (csize & 1)
        if byte_rate <= 0 or data_size <= 0:
            return False, 0.0, 'wav_empty_data'
        dur_ms = (data_size * 1000.0) / byte_rate
        if dur_ms < 40.0:
            return False, round(dur_ms, 1), 'wav_duration_too_short'
        return True, round(dur_ms, 1), 'ok'

    if kind == 'opus':
        if n < 64 or data[:4] != b'OggS' or b'OpusHead' not in data[:128]:
            return False, 0.0, 'opus_invalid_header'
        # Ogg/Opus 规范：页 0 为 OpusHead、页 1 为 OpusTags，至少需要第 3 页才含实际音轨帧
        ogg_pages = 0
        search_pos = 0
        while ogg_pages < 3:
            idx = data.find(b'OggS', search_pos)
            if idx < 0:
                break
            ogg_pages += 1
            search_pos = idx + 4
        if ogg_pages < 3:
            return False, 0.0, 'opus_truncated'
        return True, 100.0, 'ok'

    return (n > 0), (100.0 if n > 0 else 0.0), ('ok' if n > 0 else 'empty_audio')


def _read_disk_tts_cache(key, *, is_paid=False, audio_fmt=''):
    for path in _disk_cache_candidates(key, is_paid=is_paid):
        if not os.path.isfile(path):
            continue
        try:
            st = os.stat(path)
            if st.st_size <= 0 or st.st_size > TTS_CACHE_MAX_BYTES:
                try:
                    os.unlink(path)
                except OSError:
                    pass
                continue
            with open(path, 'rb') as f:
                data = f.read()
            if not data:
                continue
            if audio_fmt:
                ok_audio, _dur_ms, _reason = _validate_audio_bytes(data, audio_fmt)
                if not ok_audio:
                    with _VERIFIED_DISK_LOCK:
                        _VERIFIED_DISK_KEYS.pop(path, None)
                    try:
                        os.unlink(path)
                    except OSError:
                        pass
                    continue
            try:
                os.utime(path, None)
                st = os.stat(path)
            except OSError:
                pass
            if audio_fmt:
                with _VERIFIED_DISK_LOCK:
                    if len(_VERIFIED_DISK_KEYS) >= _VERIFIED_DISK_KEYS_MAX:
                        _VERIFIED_DISK_KEYS.clear()
                    _VERIFIED_DISK_KEYS[path] = (st.st_mtime_ns, st.st_size, audio_fmt)
            return data
        except OSError:
            continue
    return None


def _write_disk_tts_cache(key, audio, *, is_paid=False):
    bucket = 'paid' if is_paid else 'free'
    limit = TTS_DISK_CACHE_PAID_MAX_BYTES if is_paid else TTS_DISK_CACHE_FREE_MAX_BYTES
    path = _disk_cache_path(key, bucket)
    if not path or not audio or len(audio) > limit:
        return
    bucket_dir = os.path.dirname(path)
    legacy_path = _disk_cache_path(key)
    with TTS_DISK_CACHE_LOCK:
        tmp_path = None
        try:
            os.makedirs(bucket_dir, exist_ok=True)
            tmp_path = f'{path}.{uuid.uuid4().hex}.tmp'
            with open(tmp_path, 'wb') as f:
                f.write(audio)
            os.replace(tmp_path, path)
            tmp_path = None
            with _VERIFIED_DISK_LOCK:
                _VERIFIED_DISK_KEYS.pop(path, None)
            if legacy_path and legacy_path != path and os.path.isfile(legacy_path):
                try:
                    os.unlink(legacy_path)
                    with _VERIFIED_DISK_LOCK:
                        _VERIFIED_DISK_KEYS.pop(legacy_path, None)
                except OSError:
                    pass
            entries = []
            total = 0
            for item in Path(bucket_dir).glob('*.bin'):
                try:
                    st = item.stat()
                    entries.append((st.st_mtime, st.st_size, item))
                    total += st.st_size
                except OSError:
                    continue
            if total > limit:
                entries.sort(key=lambda row: row[0])
                keep_name = os.path.basename(path)
                for _mtime, sz, item in entries:
                    if total <= limit:
                        break
                    if item.name == keep_name:
                        continue
                    try:
                        item.unlink()
                        with _VERIFIED_DISK_LOCK:
                            _VERIFIED_DISK_KEYS.pop(str(item), None)
                        total -= sz
                    except OSError:
                        continue
        except OSError:
            pass
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass


def _tts_key_state(key, *, is_paid=False, audio_fmt=''):
    """返回单个语音缓存键状态：ready（内存或已验真磁盘就绪）/ inflight（合成中）/ none（未缓存或坏文件已清理）。"""
    if not key:
        return 'none'
    with TTS_STATE_LOCK:
        if key in TTS_CACHE:
            return 'ready'
        if key in TTS_INFLIGHT:
            return 'inflight'
    for path in _disk_cache_candidates(key, is_paid=is_paid):
        try:
            if not os.path.isfile(path):
                continue
            st = os.stat(path)
            if st.st_size <= 0 or st.st_size > TTS_CACHE_MAX_BYTES:
                with _VERIFIED_DISK_LOCK:
                    _VERIFIED_DISK_KEYS.pop(path, None)
                try:
                    os.unlink(path)
                except OSError:
                    pass
                continue
            if audio_fmt:
                sig = (st.st_mtime_ns, st.st_size, audio_fmt)
                with _VERIFIED_DISK_LOCK:
                    verified_hit = (_VERIFIED_DISK_KEYS.get(path) == sig)
                if not verified_hit:
                    with open(path, 'rb') as f:
                        raw = f.read()
                    ok_audio, _dur_ms, _reason = _validate_audio_bytes(raw, audio_fmt)
                    if not ok_audio:
                        with _VERIFIED_DISK_LOCK:
                            _VERIFIED_DISK_KEYS.pop(path, None)
                        try:
                            os.unlink(path)
                        except OSError:
                            pass
                        continue
                    with _VERIFIED_DISK_LOCK:
                        if len(_VERIFIED_DISK_KEYS) >= _VERIFIED_DISK_KEYS_MAX:
                            _VERIFIED_DISK_KEYS.clear()
                        _VERIFIED_DISK_KEYS[path] = sig
            return 'ready'
        except OSError:
            continue
    return 'none'


def _is_tts_cached(key, *, is_paid=False, audio_fmt=''):
    return _tts_key_state(key, is_paid=is_paid, audio_fmt=audio_fmt) in ('ready', 'inflight')


def _free_turn_index_path():
    if not TTS_DISK_CACHE_DIR:
        return ''
    return os.path.join(TTS_DISK_CACHE_DIR, 'free', '.turn_index.json')


def _load_free_turn_index_locked():
    idx_path = _free_turn_index_path()
    empty = {'order': [], 'turns': {}}
    if not idx_path or not os.path.isfile(idx_path):
        return empty
    try:
        with open(idx_path, 'r', encoding='utf-8') as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return empty
        turns_in = raw.get('turns') if isinstance(raw.get('turns'), dict) else {}
        turns = {}
        for tid, keys in turns_in.items():
            st = str(tid or '').strip()
            if not st or not isinstance(keys, list):
                continue
            clean_keys = [str(k) for k in keys if isinstance(k, str) and _HEX64_RE.fullmatch(k)]
            if clean_keys:
                turns[st] = list(dict.fromkeys(clean_keys))
        order_in = raw.get('order') if isinstance(raw.get('order'), list) else list(turns.keys())
        order = [str(t) for t in order_in if isinstance(t, str) and t in turns]
        for tid in turns:
            if tid not in order:
                order.append(tid)
        return {'order': order, 'turns': turns}
    except (OSError, ValueError, TypeError):
        return empty


def _save_free_turn_index_locked(idx_data):
    idx_path = _free_turn_index_path()
    if not idx_path:
        return
    tmp_path = None
    try:
        os.makedirs(os.path.dirname(idx_path), exist_ok=True)
        tmp_path = f'{idx_path}.{uuid.uuid4().hex}.tmp'
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(idx_data, f, ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp_path, idx_path)
        tmp_path = None
    except OSError:
        pass
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _record_free_turn_key(turn_id, key):
    tid = _resolve_turn_alias(turn_id)
    if not tid or not key or not _HEX64_RE.fullmatch(str(key)):
        return
    with TTS_DISK_CACHE_LOCK:
        idx_data = _load_free_turn_index_locked()
        bucket = idx_data['turns'].setdefault(tid, [])
        if key not in bucket:
            bucket.append(key)
        if tid in idx_data['order']:
            idx_data['order'].remove(tid)
        idx_data['order'].append(tid)
        _save_free_turn_index_locked(idx_data)


def _disk_cache_usage_stats():
    """统计免费与付费磁盘缓存占用字节数与条目数。"""
    stats = {'free_bytes': 0, 'free_files': 0, 'paid_bytes': 0, 'paid_files': 0}
    if not TTS_DISK_CACHE_DIR:
        return stats
    for bucket in ('free', 'paid'):
        bdir = Path(TTS_DISK_CACHE_DIR) / bucket
        if not bdir.is_dir():
            continue
        cnt = 0
        total = 0
        for item in bdir.glob('*.bin'):
            try:
                total += item.stat().st_size
                cnt += 1
            except OSError:
                continue
        stats[f'{bucket}_bytes'] = total
        stats[f'{bucket}_files'] = cnt
    return stats


def evict_old_free_turns(current_turn_id, keep_turns=2):
    """进入新幕后自动清理早于最近 keep_turns 幕的免费区内存与磁盘缓存；严禁触碰付费区缓存。"""
    global TTS_CACHE_BYTES
    cur_tid = _resolve_turn_alias(current_turn_id)
    keep_n = max(1, int(keep_turns or 2))
    if not cur_tid:
        return {'removed_files': 0, 'removed_mem': 0, 'freed_bytes': 0}
    with TTS_STATE_LOCK:
        inflight_keys = set(TTS_INFLIGHT.keys())
        paid_keys = set(TTS_CACHE_PAID_KEYS)
    expired_keys = set()
    removed_files = 0
    freed_bytes = 0
    with TTS_DISK_CACHE_LOCK:
        idx_data = _load_free_turn_index_locked()
        order = list(idx_data['order'])
        turns = idx_data['turns']
        if cur_tid in order:
            order.remove(cur_tid)
        order.append(cur_tid)
        turns.setdefault(cur_tid, [])
        keep_tids = set(order[-keep_n:])
        drop_tids = [t for t in order if t not in keep_tids]
        keep_keys = set()
        for kt in keep_tids:
            keep_keys.update(turns.get(kt) or ())
        for dt in drop_tids:
            for k in (turns.pop(dt, None) or ()):
                if k not in keep_keys and k not in inflight_keys and k not in paid_keys:
                    expired_keys.add(k)
        idx_data['order'] = [t for t in order if t in keep_tids]
        idx_data['turns'] = {t: turns.get(t, []) for t in idx_data['order']}
        for k in expired_keys:
            fpath = _disk_cache_path(k, 'free')
            if fpath and os.path.isfile(fpath):
                try:
                    sz = os.path.getsize(fpath)
                    os.unlink(fpath)
                    removed_files += 1
                    freed_bytes += sz
                except OSError:
                    continue
        if drop_tids:
            _save_free_turn_index_locked(idx_data)
    removed_mem = 0
    with TTS_STATE_LOCK:
        mem_drop = set(expired_keys)
        for mk, mtid in list(TTS_CACHE_TURN_TAGS.items()):
            resolved_mtid = _resolve_turn_alias(mtid)
            if resolved_mtid and resolved_mtid not in keep_tids and mk not in TTS_CACHE_PAID_KEYS and mk not in TTS_INFLIGHT:
                mem_drop.add(mk)
        for k in mem_drop:
            if k in TTS_CACHE and k not in TTS_CACHE_PAID_KEYS:
                _, old_audio = TTS_CACHE.pop(k)
                TTS_CACHE_BYTES = max(0, TTS_CACHE_BYTES - len(old_audio))
                TTS_CACHE_TURN_TAGS.pop(k, None)
                removed_mem += 1
    return {
        'removed_files': removed_files,
        'removed_mem': removed_mem,
        'freed_bytes': freed_bytes,
        'kept_turns': list(keep_tids),
    }


def clear_tts_cache(scope='free'):
    """按分区手动清理内存与磁盘语音缓存：scope 仅允许 free / paid / all。"""
    global TTS_CACHE_BYTES
    sc = str(scope or 'free').strip().lower()
    if sc not in ('free', 'paid', 'all'):
        raise ValueError('scope 仅允许 free / paid / all。')
    clear_free = sc in ('free', 'all')
    clear_paid = sc in ('paid', 'all')
    removed_mem = 0
    freed_mem_bytes = 0
    with TTS_STATE_LOCK:
        for k in list(TTS_CACHE.keys()):
            if k in TTS_INFLIGHT:
                continue
            is_p = k in TTS_CACHE_PAID_KEYS
            if (is_p and clear_paid) or (not is_p and clear_free):
                _, old_audio = TTS_CACHE.pop(k)
                TTS_CACHE_PAID_KEYS.discard(k)
                TTS_CACHE_TURN_TAGS.pop(k, None)
                TTS_CACHE_BYTES = max(0, TTS_CACHE_BYTES - len(old_audio))
                removed_mem += 1
                freed_mem_bytes += len(old_audio)
    removed_files = 0
    freed_disk_bytes = 0
    with TTS_DISK_CACHE_LOCK:
        buckets = []
        if clear_free:
            buckets.append('free')
        if clear_paid:
            buckets.append('paid')
        for bucket in buckets:
            bdir = Path(TTS_DISK_CACHE_DIR) / bucket if TTS_DISK_CACHE_DIR else None
            if not bdir or not bdir.is_dir():
                continue
            for item in bdir.glob('*.bin'):
                try:
                    sz = item.stat().st_size
                    item.unlink()
                    removed_files += 1
                    freed_disk_bytes += sz
                except OSError:
                    continue
        if clear_free:
            idx_path = _free_turn_index_path()
            if idx_path and os.path.isfile(idx_path):
                try:
                    os.unlink(idx_path)
                except OSError:
                    pass
        with _VERIFIED_DISK_LOCK:
            _VERIFIED_DISK_KEYS.clear()
    return {
        'scope': sc,
        'removed_mem': removed_mem,
        'freed_mem_bytes': freed_mem_bytes,
        'removed_files': removed_files,
        'freed_disk_bytes': freed_disk_bytes,
    }


def _store_mem_tts_cache_locked(key, audio, *, is_paid=False, turn_id=''):
    """在持有 TTS_STATE_LOCK 时写入内存缓存；容量超限时优先淘汰免费音频，保护付费缓存。"""
    global TTS_CACHE_BYTES
    if len(audio) > TTS_CACHE_MAX_BYTES:
        return
    if key in TTS_CACHE:
        _, prev_audio = TTS_CACHE.pop(key)
        TTS_CACHE_BYTES -= len(prev_audio)
    TTS_CACHE[key] = (time.monotonic(), audio)
    TTS_CACHE_BYTES += len(audio)
    if is_paid:
        TTS_CACHE_PAID_KEYS.add(key)
        TTS_CACHE_TURN_TAGS.pop(key, None)
    else:
        TTS_CACHE_PAID_KEYS.discard(key)
        if turn_id:
            TTS_CACHE_TURN_TAGS[key] = _resolve_turn_alias(turn_id)
    while TTS_CACHE and (len(TTS_CACHE) > TTS_CACHE_MAX_ENTRIES or TTS_CACHE_BYTES > TTS_CACHE_MAX_BYTES):
        evict_key = None
        for cand_key in TTS_CACHE:
            if cand_key != key and cand_key not in TTS_CACHE_PAID_KEYS:
                evict_key = cand_key
                break
        if evict_key is None:
            evict_key = next(iter(TTS_CACHE))
        _, old_audio = TTS_CACHE.pop(evict_key)
        TTS_CACHE_PAID_KEYS.discard(evict_key)
        TTS_CACHE_TURN_TAGS.pop(evict_key, None)
        TTS_CACHE_BYTES -= len(old_audio)


def _store_tts_cache(key, audio, *, is_paid=False, turn_id='', audio_fmt=''):
    if not key or not audio:
        return
    if audio_fmt:
        ok_audio, _dur_ms, _reason = _validate_audio_bytes(audio, audio_fmt)
        if not ok_audio:
            return
    with TTS_STATE_LOCK:
        _store_mem_tts_cache_locked(key, audio, is_paid=is_paid, turn_id=turn_id)
    _write_disk_tts_cache(key, audio, is_paid=is_paid)
    if not is_paid and turn_id:
        _record_free_turn_key(turn_id, key)


class _InflightTtsJob:
    """共享在途语音任务：允许后台预热与前台实时流式共用单次合成，首包零额外等待、绝不双扣费。"""

    def __init__(self, *, is_prefetch=False, is_paid=False):
        self.cond = threading.Condition()
        self.chunks = []
        self.audio = None
        self.error = None
        self.done = False
        self.is_prefetch = bool(is_prefetch)
        self.is_paid = bool(is_paid)
        self.effective_model = ''
        self.fallback_applied = False
        self.started_at = time.monotonic()
        self.first_chunk_at = None

    def push_chunk(self, data):
        if not data:
            return
        with self.cond:
            if self.done:
                return
            if self.first_chunk_at is None:
                self.first_chunk_at = time.monotonic()
            self.chunks.append(data)
            self.cond.notify_all()

    def finish_ok(self, audio, *, effective_model='', fallback_applied=False):
        with self.cond:
            if not self.chunks and audio:
                if self.first_chunk_at is None:
                    self.first_chunk_at = time.monotonic()
                self.chunks.append(audio)
            self.audio = audio
            if effective_model:
                self.effective_model = str(effective_model)
            self.fallback_applied = bool(fallback_applied)
            self.done = True
            self.cond.notify_all()

    def finish_error(self, exc):
        with self.cond:
            self.error = exc
            self.done = True
            self.cond.notify_all()

    def wait_done(self, timeout):
        deadline = time.monotonic() + float(timeout)
        with self.cond:
            while not self.done:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return False
                self.cond.wait(timeout=min(0.25, rem))
            return True

    def iter_chunks(self, first_timeout, chunk_timeout, stopped_event):
        idx = 0
        while not stopped_event.is_set():
            with self.cond:
                wait_limit = float(first_timeout if idx == 0 else chunk_timeout)
                deadline = time.monotonic() + wait_limit
                while idx >= len(self.chunks) and not self.done and not stopped_event.is_set():
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        stage = 'stream_ttfb' if idx == 0 else 'stream_idle'
                        msg = '语音首包等待超时，请重试。' if idx == 0 else '语音流式传输中断，请重试。'
                        raise TtsError(msg, 504, error_code='timeout', error_stage=stage)
                    self.cond.wait(timeout=min(0.2, rem))
                if stopped_event.is_set():
                    return
                if idx < len(self.chunks):
                    batch = self.chunks[idx:]
                    idx = len(self.chunks)
                else:
                    if self.error is not None:
                        raise self.error
                    return
            for part in batch:
                if stopped_event.is_set():
                    return
                yield part


def _evict_expired_mem_cache_locked(now):
    global TTS_CACHE_BYTES
    for old_key, (created, audio) in list(TTS_CACHE.items()):
        if now - created > TEMP_AUDIO_MAX_AGE_SECONDS:
            TTS_CACHE_BYTES -= len(audio)
            TTS_CACHE_PAID_KEYS.discard(old_key)
            TTS_CACHE_TURN_TAGS.pop(old_key, None)
            del TTS_CACHE[old_key]


def _run_inflight_owner(
    key,
    inflight_key,
    job,
    producer,
    *,
    stream_factory=None,
    slot_timeout=4,
    force_refresh=False,
    is_paid=False,
    is_prefetch=False,
    acquired=False,
    fb_meta=None,
    count_as_live=None,
    turn_id='',
    audio_fmt='',
):
    """执行在途任务所有者合成：先查磁盘缓存，再占槽流式/缓冲合成，校验音频可用后原子写缓存并唤醒所有观察者。"""
    global _TTS_LIVE_ACTIVE
    live_counted = False
    use_live_counter = (not is_prefetch) if count_as_live is None else bool(count_as_live)
    cache_hit = 'miss'
    try:
        if not force_refresh:
            disk_audio = _read_disk_tts_cache(key, is_paid=is_paid, audio_fmt=audio_fmt)
            if disk_audio:
                cache_hit = 'disk'
                with TTS_STATE_LOCK:
                    _store_mem_tts_cache_locked(key, disk_audio, is_paid=is_paid, turn_id=turn_id)
                job.finish_ok(disk_audio)
                _notify_turn_progress_for_key(key, ok=True)
                return disk_audio, cache_hit
        if use_live_counter:
            with TTS_STATE_LOCK:
                _TTS_LIVE_ACTIVE += 1
                live_counted = True
        if not acquired:
            acquired = TTS_SLOTS.acquire(timeout=slot_timeout)
            if not acquired:
                raise TtsError(
                    '正在处理其他语音，请稍后重试。',
                    429,
                    error_code='slot_busy',
                    error_stage='slot',
                    retry_after=1.0,
                )
        if stream_factory is not None:
            audio = stream_factory(job.push_chunk)
        else:
            audio = producer()
        if not audio:
            raise TtsError('语音服务没有返回音频，请重试。', 502, error_code='empty_audio', error_stage='upstream_read')
        if audio_fmt:
            ok_audio, _dur_ms, reason = _validate_audio_bytes(audio, audio_fmt)
            if not ok_audio:
                raise TtsError(
                    '返回的音频内容不完整或无法解码，请重试。',
                    502,
                    error_code='invalid_audio',
                    error_stage='audio_validate',
                    error_detail=reason,
                )
        eff_model = str((fb_meta or {}).get('effective_model') or '')
        fb_applied = bool((fb_meta or {}).get('fallback_applied'))
        eff_paid = _is_paid_tts_model(eff_model) if eff_model else is_paid
        _store_tts_cache(key, audio, is_paid=eff_paid, turn_id=turn_id, audio_fmt=audio_fmt)
        job.finish_ok(audio, effective_model=eff_model, fallback_applied=fb_applied)
        _notify_turn_progress_for_key(key, ok=True)
        return audio, cache_hit
    except Exception as exc:
        err = exc if isinstance(exc, TtsError) else TtsError(
            '语音生成失败，请检查网络后重试。',
            502,
            error_code='internal',
            error_stage='producer',
            error_detail=f'{type(exc).__name__}: {exc}',
        )
        job.finish_error(err)
        if not is_prefetch:
            _notify_turn_progress_for_key(
                key,
                ok=False,
                error_code=err.error_code,
                error_detail=err.error_detail or str(err),
                skip_if_queued=True,
            )
        raise err from exc
    finally:
        live_became_idle = False
        if live_counted:
            with TTS_STATE_LOCK:
                _TTS_LIVE_ACTIVE = max(0, _TTS_LIVE_ACTIVE - 1)
                live_became_idle = (_TTS_LIVE_ACTIVE == 0)
        if acquired:
            TTS_SLOTS.release()
        with TTS_STATE_LOCK:
            if TTS_INFLIGHT.get(inflight_key) is job:
                TTS_INFLIGHT.pop(inflight_key, None)
        if live_became_idle:
            with _PREWARM_QUEUE_COND:
                _PREWARM_QUEUE_COND.notify_all()


def _cached_tts(
    key,
    producer,
    *,
    slot_timeout=4,
    force_refresh=False,
    is_paid=False,
    is_prefetch=False,
    stream_factory=None,
    cache_only=False,
    fb_meta=None,
    meta_out=None,
    count_as_live=None,
    turn_id='',
    audio_fmt='',
):
    """相同文本、模型和参数共用生成任务；付费/免费分区双层 LRU 缓存，只缓存验真成功的音频。支持 force_refresh 与 cache_only。"""
    inflight_key = f'retake:{key}:{uuid.uuid4().hex}' if force_refresh else key
    acquired = False
    if is_prefetch and not force_refresh:
        # 后台预热先判缓存再抢占槽位；AIMD 与总槽位负责为实时播报保留余量，不再因单条实时播报彻底冻结预热
        key_st = _tts_key_state(key, is_paid=is_paid, audio_fmt=audio_fmt)
        if key_st in ('ready', 'inflight'):
            if isinstance(meta_out, dict):
                meta_out['cache_hit'] = 'skip_cached' if key_st == 'ready' else 'skip_inflight'
            return None
        acquired = TTS_SLOTS.acquire(timeout=slot_timeout)
        if not acquired:
            if isinstance(meta_out, dict):
                meta_out['cache_hit'] = 'skip_slot_busy'
            return None
    with TTS_STATE_LOCK:
        _evict_expired_mem_cache_locked(time.monotonic())
        if not force_refresh and key in TTS_CACHE:
            created, audio = TTS_CACHE.pop(key)
            TTS_CACHE[key] = (created, audio)
            if acquired:
                TTS_SLOTS.release()
                acquired = False
            if isinstance(meta_out, dict):
                meta_out['cache_hit'] = 'mem'
            return audio
        job = None if force_refresh else TTS_INFLIGHT.get(key)
        owner = job is None
        if owner and not cache_only:
            job = _InflightTtsJob(is_prefetch=is_prefetch, is_paid=is_paid)
            TTS_INFLIGHT[inflight_key] = job
    if cache_only and owner:
        disk_audio = _read_disk_tts_cache(key, is_paid=is_paid, audio_fmt=audio_fmt)
        if disk_audio:
            with TTS_STATE_LOCK:
                _store_mem_tts_cache_locked(key, disk_audio, is_paid=is_paid)
            if isinstance(meta_out, dict):
                meta_out['cache_hit'] = 'disk'
            return disk_audio
        raise TtsError('缓存中尚无该句音频。', 404, error_code='cache_miss', error_stage='cache_only')
    if not owner:
        if acquired:
            TTS_SLOTS.release()
            acquired = False
        if is_prefetch:
            if isinstance(meta_out, dict):
                meta_out['cache_hit'] = 'skip_inflight'
            return None
        if not job.wait_done(TTS_WAIT_SECONDS):
            raise TtsError('语音仍在生成，请稍后重试。', 504, error_code='timeout', error_stage='inflight_wait')
        if job.error:
            raise job.error
        if isinstance(meta_out, dict):
            meta_out['cache_hit'] = 'inflight_wait'
            if job.effective_model:
                meta_out['effective_model'] = job.effective_model
            meta_out['fallback_applied'] = job.fallback_applied
        return job.audio
    audio, cache_hit = _run_inflight_owner(
        key,
        inflight_key,
        job,
        producer,
        stream_factory=stream_factory,
        slot_timeout=slot_timeout,
        force_refresh=force_refresh,
        is_paid=is_paid,
        is_prefetch=is_prefetch,
        acquired=acquired,
        fb_meta=fb_meta,
        count_as_live=count_as_live,
        turn_id=turn_id,
        audio_fmt=audio_fmt,
    )
    if isinstance(meta_out, dict):
        meta_out['cache_hit'] = cache_hit
        if job.effective_model:
            meta_out['effective_model'] = job.effective_model
        meta_out['fallback_applied'] = job.fallback_applied
    return audio


def _edge_audio(text, voice_id, rate, pitch, volume):
    vosi_dir = os.path.join(BASE_DIR, 'vosi')
    os.makedirs(vosi_dir, exist_ok=True)
    output_file = os.path.join(vosi_dir, f'temp_audio_{uuid.uuid4().hex}.mp3')
    try:
        used_voice, error = _run_edge_tts(text, voice_id, rate, pitch, volume, output_file)
        if not used_voice:
            raise TtsError('Edge 语音生成失败，请检查网络或切换音色。')
        with open(output_file, 'rb') as audio_file:
            return audio_file.read()
    finally:
        if os.path.exists(output_file):
            os.remove(output_file)


def _resolve_effective_fish_model(tts_model):
    """若账号暂未开放 s3-pro* 且已触发回退标记，则透明映射到对应的 s2.1-pro*。"""
    m = str(tts_model or FISH_TTS_MODEL).strip()
    with _S3_FALLBACK_LOCK:
        if m in _S3_FALLBACK_ACTIVE and m in _S3_FALLBACK_MAP:
            return _S3_FALLBACK_MAP[m]
    return m


def _mark_s3_fallback(tts_model):
    m = str(tts_model or '').strip()
    if m not in _S3_FALLBACK_MAP:
        return ''
    with _S3_FALLBACK_LOCK:
        _S3_FALLBACK_ACTIVE.add(m)
    return _S3_FALLBACK_MAP[m]


def _is_s3_model_unsupported_error(status, err_snippet):
    """仅当上游 400/404/422 明确指向 S3 模型不可用时才触发 S3→S2.1 回退，避免把 prosody/音色参数错判成模型不支持。"""
    if status not in (400, 404, 422):
        return False
    low = str(err_snippet or '').lower()
    if any(p in low for p in ('prosody', 'speed', 'volume', 'normalize_loudness', 'reference_id', 'voice', 'bitrate', 'sample_rate', 'chunk_length')):
        return False
    if status == 404 and ('model' in low or 's3' in low or 'not found' in low):
        return True
    return ('model' in low or 's3-pro' in low) and any(
        k in low for k in ('unsupported', 'not found', 'invalid', 'unknown', 'not available', 'does not exist', 'disabled')
    )


def _fish_audio(
    payload,
    tts_model,
    on_chunk=None,
    api_key=None,
    intimate_level=0,
    fallback_info_out=None,
    _prosody_retried=False,
):
    eff_model = _resolve_effective_fish_model(tts_model)
    is_paid_call = _is_paid_tts_model(eff_model)
    if isinstance(fallback_info_out, dict):
        fallback_info_out['effective_model'] = eff_model
        if eff_model != tts_model:
            fallback_info_out['fallback_applied'] = True
    fmt = str((payload or {}).get('format') or 'mp3').lower()
    headers = _fish_headers(eff_model, fmt, api_key=api_key)
    if not headers:
        raise TtsError(
            '尚未配置 Fish Audio 密钥，请在主页「系统 → 语音与密钥」或「声学工坊」填入保存。',
            503,
            error_code='missing_key',
            error_stage='prepare',
        )
    try:
        response = None
        http_timeout = (
            (FISH_HTTP_CONNECT_TIMEOUT, FISH_HTTP_READ_TIMEOUT_PAID)
            if is_paid_call
            else (FISH_HTTP_CONNECT_TIMEOUT, FISH_HTTP_READ_TIMEOUT_FREE)
        )
        for attempt in range(2):
            connect_started = time.monotonic()
            try:
                response = _fish_http_post(
                    f'{FISH_BASE_URL}/v1/tts', json=payload,
                    headers=headers, timeout=http_timeout, stream=True
                )
                break
            except requests.Timeout:
                raise
            except requests.exceptions.ConnectionError:
                # 移动端切网/长空闲后长连接半开重置：仅在极短建连/写入阶段（未收到响应且耗时 <2s）重置连接池并重试 1 次，避免付费双扣费
                elapsed = time.monotonic() - connect_started
                max_retry_window = 2.0 if is_paid_call else 3.0
                if attempt == 0 and elapsed < max_retry_window:
                    _reset_fish_http_session()
                    continue
                raise
        try:
            if response.status_code != 200:
                status = response.status_code
                wait_sec = None
                if status == 429:
                    wait_sec = _record_fish_429()
                try:
                    err_snippet = _sanitize_diag_text(response.text or '', max_len=240)
                except Exception:
                    err_snippet = ''
                err_low = err_snippet.lower()
                # 1) 免费模型 400/422 因 prosody 字段被拒（合成前校验失败，零计费）：自动剥离 prosody 重试 1 次
                if (
                    status in (400, 422)
                    and eff_model in _FREE_FISH_MODELS
                    and not _prosody_retried
                    and isinstance(payload, dict)
                    and 'prosody' in payload
                    and any(k in err_low for k in ('prosody', 'volume', 'speed', 'normalize_loudness'))
                ):
                    fb_payload = dict(payload)
                    fb_payload.pop('prosody', None)
                    print(f"⚠️ Fish 免费模型 {eff_model} 拒绝 prosody 参数 [{status}]，已自动剥离并重试: {err_snippet}")
                    if isinstance(fallback_info_out, dict):
                        fallback_info_out['prosody_stripped'] = True
                        fallback_info_out['fallback_applied'] = True
                        fallback_info_out['fallback_payload'] = fb_payload
                    return _fish_audio(
                        fb_payload,
                        eff_model,
                        on_chunk=on_chunk,
                        api_key=api_key,
                        intimate_level=intimate_level,
                        fallback_info_out=fallback_info_out,
                        _prosody_retried=True,
                    )
                # 2) 账号暂未灰度 s3-pro* 时自动无缝回退至对应 s2.1-pro*（400/404 不产生计费）
                if eff_model in _S3_FALLBACK_MAP and _is_s3_model_unsupported_error(status, err_snippet):
                    fb_model = _mark_s3_fallback(eff_model)
                    print(f"⚠️ Fish 账号暂不支持 {eff_model} [{status}]，已自动回退至 {fb_model}: {err_snippet}")
                    fb_payload = dict(payload or {})
                    if isinstance(fb_payload.get('text'), str):
                        fb_txt = fb_payload['text']
                        if '<' in fb_txt or '[' in fb_txt:
                            fb_txt = _degrade_drama3_for_s2(fb_txt, intimate_level=intimate_level)
                            fb_txt = _normalize_s2_chinese_aliases(fb_txt)
                        fb_payload['text'] = fb_txt
                    if isinstance(fallback_info_out, dict):
                        fallback_info_out['effective_model'] = fb_model
                        fallback_info_out['fallback_applied'] = True
                        fallback_info_out['fallback_payload'] = fb_payload
                    return _fish_audio(
                        fb_payload,
                        fb_model,
                        on_chunk=on_chunk,
                        api_key=api_key,
                        intimate_level=intimate_level,
                        fallback_info_out=fallback_info_out,
                        _prosody_retried=_prosody_retried,
                    )
                print(f"⚠️ Fish /v1/tts 请求失败 [{status}] model={eff_model}: {err_snippet}")
                if status in (401, 403):
                    raise TtsError(
                        '语音服务授权失败，请检查 Fish Audio 密钥或音色权限。',
                        status,
                        error_code='auth',
                        upstream_status=status,
                        error_stage='upstream_status',
                        error_detail=err_snippet,
                    )
                if status == 402:
                    raise TtsError(
                        'Fish Audio 账户余额不足，请充值或切回免费档。',
                        402,
                        error_code='quota',
                        upstream_status=402,
                        error_stage='upstream_status',
                        error_detail=err_snippet,
                    )
                if status == 429:
                    sec = max(1, int(round(wait_sec or _fish_429_cooldown_remaining() or 3)))
                    raise TtsError(
                        f'语音服务请求过于频繁，请 {sec} 秒后重试。',
                        429,
                        error_code='rate_limit',
                        upstream_status=429,
                        error_stage='upstream_status',
                        error_detail=err_snippet,
                        retry_after=wait_sec or sec,
                    )
                if status in (400, 422):
                    raise TtsError(
                        '语音请求参数被上游拒绝，请检查音色配置或查看语音诊断。',
                        400,
                        error_code='upstream_400',
                        upstream_status=status,
                        error_stage='upstream_status',
                        error_detail=err_snippet,
                    )
                raise TtsError(
                    '语音服务暂时不可用，请稍后重试。',
                    502,
                    error_code='upstream_5xx',
                    upstream_status=status,
                    error_stage='upstream_status',
                    error_detail=err_snippet,
                )
            content_type = response.headers.get('Content-Type', '').lower()
            if content_type and not (content_type.startswith('audio/') or 'octet-stream' in content_type):
                raise TtsError(
                    '语音服务返回了非音频内容，请重试。',
                    502,
                    error_code='non_audio',
                    upstream_status=response.status_code,
                    error_stage='upstream_header',
                    error_detail=content_type,
                )
            parts = []
            size = 0
            for chunk in response.iter_content(chunk_size=4096):
                if not chunk:
                    continue
                size += len(chunk)
                if size > TTS_CACHE_MAX_BYTES:
                    raise TtsError('音频超过传输容量限制。', 413, error_code='too_large', error_stage='upstream_read')
                parts.append(chunk)
                if on_chunk is not None:
                    on_chunk(chunk)
            audio_out = b''.join(parts)
            ok_audio, _dur_ms, reason = _validate_audio_bytes(audio_out, fmt)
            if not ok_audio:
                raise TtsError(
                    '上游返回的音频不完整或无法解码，请重试。',
                    502,
                    error_code='invalid_audio',
                    error_stage='audio_validate',
                    error_detail=reason,
                )
            _record_fish_ok()
            return audio_out
        finally:
            if response is not None:
                response.close()
    except TtsError:
        raise
    except requests.Timeout as exc:
        raise TtsError(
            '语音生成等待超时，请稍后重试。',
            504,
            error_code='timeout',
            error_stage='upstream_timeout',
            error_detail=str(exc),
        ) from exc
    except requests.RequestException as exc:
        raise TtsError(
            '语音服务连接失败，请检查网络后重试。',
            502,
            error_code='network',
            error_stage='upstream_connect',
            error_detail=str(exc),
        ) from exc


_REAL_FISH_AUDIO = _fish_audio


def _stream_cached_tts(
    key,
    factory,
    mimetype='audio/mpeg',
    extra_headers=None,
    *,
    force_refresh=False,
    is_paid=False,
    fb_meta=None,
    diag_ctx=None,
    turn_id='',
    audio_fmt='',
):
    """基于共享 _InflightTtsJob 流式下发：命中内存直接返回，命中预热在途任务立即实时尾随首包，单客户端断开不毒化缓存。"""
    started = time.monotonic()
    inflight_key = f'retake:{key}:{uuid.uuid4().hex}' if force_refresh else key
    diag = diag_ctx if isinstance(diag_ctx, dict) else {}

    with TTS_STATE_LOCK:
        _evict_expired_mem_cache_locked(time.monotonic())
        if not force_refresh and key in TTS_CACHE:
            created, cached_audio = TTS_CACHE.pop(key)
            TTS_CACHE[key] = (created, cached_audio)
            elapsed_ms = (time.monotonic() - started) * 1000.0
            _record_tts_diag(
                source='live_stream',
                speaker=diag.get('speaker', ''),
                voice_kind=diag.get('voice_kind', 'fish'),
                voice_id=diag.get('voice_id', ''),
                requested_model=diag.get('requested_model', ''),
                effective_model=diag.get('requested_model', ''),
                is_paid=is_paid,
                key=key,
                cache_hit='mem',
                stream=True,
                ttfb_ms=elapsed_ms,
                total_ms=elapsed_ms,
                audio_bytes_len=len(cached_audio),
                http_status=200,
                error_code='ok',
            )
            response = Response(cached_audio, mimetype=mimetype)
            response.headers['Cache-Control'] = 'no-store'
            response.headers['X-Accel-Buffering'] = 'no'
            response.headers['X-TTS-Cache'] = 'mem'
            response.headers['X-TTS-Key'] = key[:12]
            response.headers['X-TTS-TTFB-Ms'] = str(int(round(elapsed_ms)))
            if isinstance(extra_headers, dict):
                for hk, hv in extra_headers.items():
                    if hk and hv is not None:
                        response.headers[hk] = str(hv)
            return response
        existing = None if force_refresh else TTS_INFLIGHT.get(key)
        owner = existing is None
        if owner:
            job = _InflightTtsJob(is_prefetch=False, is_paid=is_paid)
            TTS_INFLIGHT[inflight_key] = job
        else:
            job = existing

    owner_cache_hit = {'val': 'inflight_stream' if not owner else 'miss'}
    if owner:
        def _owner_worker():
            try:
                _audio, ch = _run_inflight_owner(
                    key,
                    inflight_key,
                    job,
                    lambda: factory(None),
                    stream_factory=factory,
                    slot_timeout=4,
                    force_refresh=force_refresh,
                    is_paid=is_paid,
                    is_prefetch=False,
                    fb_meta=fb_meta,
                    turn_id=turn_id,
                    audio_fmt=audio_fmt,
                )
                owner_cache_hit['val'] = ch
            except Exception:
                pass
        threading.Thread(target=_owner_worker, daemon=True).start()

    stopped = threading.Event()
    first_timeout = TTS_STREAM_FIRST_TIMEOUT_PAID if is_paid else TTS_STREAM_FIRST_TIMEOUT_FREE
    chunk_iter = job.iter_chunks(first_timeout, TTS_STREAM_CHUNK_TIMEOUT, stopped)
    try:
        first = next(chunk_iter)
    except StopIteration:
        stopped.set()
        if job.error is not None:
            raise job.error
        raise TtsError('语音服务没有返回音频。', 502, error_code='empty_audio', error_stage='stream_first')
    except Exception:
        stopped.set()
        raise

    ttfb_ms = (time.monotonic() - started) * 1000.0
    eff_model = str((fb_meta or {}).get('effective_model') or job.effective_model or diag.get('requested_model') or '')
    fb_applied = bool((fb_meta or {}).get('fallback_applied') or job.fallback_applied)
    cache_hit = owner_cache_hit['val']

    def body():
        total_sent = 0
        stream_err = None
        try:
            total_sent += len(first)
            yield first
            for part in chunk_iter:
                total_sent += len(part)
                yield part
        except Exception as exc:
            stream_err = exc
        finally:
            stopped.set()
            total_ms = (time.monotonic() - started) * 1000.0
            final_eff = str((fb_meta or {}).get('effective_model') or job.effective_model or eff_model)
            final_fb = bool((fb_meta or {}).get('fallback_applied') or job.fallback_applied or fb_applied)
            err_obj = stream_err or (job.error if job.done else None)
            _record_tts_diag(
                source='live_stream',
                speaker=diag.get('speaker', ''),
                voice_kind=diag.get('voice_kind', 'fish'),
                voice_id=diag.get('voice_id', ''),
                requested_model=diag.get('requested_model', ''),
                effective_model=final_eff,
                fallback_applied=final_fb,
                is_paid=is_paid,
                key=key,
                cache_hit=owner_cache_hit['val'],
                stream=True,
                ttfb_ms=ttfb_ms,
                total_ms=total_ms,
                audio_bytes_len=total_sent,
                http_status=200 if err_obj is None else getattr(err_obj, 'status', 502),
                upstream_status=getattr(err_obj, 'upstream_status', None),
                error_code='ok' if err_obj is None else getattr(err_obj, 'error_code', 'stream_error'),
                error_stage='' if err_obj is None else (getattr(err_obj, 'error_stage', '') or 'stream_body'),
                error_detail='' if err_obj is None else (getattr(err_obj, 'error_detail', '') or str(err_obj)),
            )

    response = Response(body(), mimetype=mimetype)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Accel-Buffering'] = 'no'
    response.headers['X-TTS-Cache'] = cache_hit
    response.headers['X-TTS-Key'] = key[:12]
    response.headers['X-TTS-TTFB-Ms'] = str(int(round(ttfb_ms)))
    if fb_applied:
        response.headers['X-TTS-Fallback'] = '1'
    if isinstance(extra_headers, dict):
        for hk, hv in extra_headers.items():
            if hk and hv is not None:
                response.headers[hk] = str(hv)
    if eff_model:
        response.headers['X-Fish-Model'] = eff_model
    response.call_on_close(stopped.set)
    return response


def _prepare_tts_job(data):
    """统一构建 /api/tts 与后台预热任务的规范化载荷与 SHA-256 缓存键，确保 100% 命中。"""
    src_text = str((data or {}).get('voice_script') or (data or {}).get('text') or '')
    raw_input = src_text.strip().replace('【', '').replace('】', '').replace('*', '')
    if len(raw_input) > TTS_MAX_TEXT_LENGTH:
        raise TtsError(f'文本超过 {TTS_MAX_TEXT_LENGTH} 字符上限', 413, error_code='too_long', error_stage='prepare')
    if not raw_input:
        raise TtsError('请提供需要朗读的文本。', 400, error_code='empty_text', error_stage='prepare')
    speaker = str((data or {}).get('speaker') or '').strip()
    raw_voice = str((data or {}).get('voice') or '').strip()
    all_cfg = _load_config()
    matched = _find_cfg_by_voice(raw_voice, speaker=speaker, all_cfg=all_cfg)
    raw_voice_usable = bool(raw_voice and raw_voice != 'fish:')
    matched_voice = str(matched.get('voice') or '').strip()
    voice = raw_voice if raw_voice_usable else matched_voice
    inherited_narrator_edge = False
    inherited_protag_edge = False
    if speaker == '动作' and voice in ('', 'fish:'):
        narrator = all_cfg.get('旁白', default_config['旁白'])
        voice = str(narrator.get('voice') or 'fish:').strip() or 'fish:'
        inherited_narrator_edge = voice.startswith('edge:')
    elif speaker == '徐志北·心声' and voice in ('', 'fish:'):
        protag = all_cfg.get('徐志北', default_config['徐志北'])
        voice = str(protag.get('voice') or 'fish:').strip() or 'fish:'
        inherited_protag_edge = voice.startswith('edge:')
    if not voice:
        voice = 'fish:'
    model_name, _, voice_id = voice.partition(':')
    if not voice_id and ':' not in voice:
        voice_id = voice
    audio_mime = 'audio/mpeg'
    audio_ext = 'mp3'
    stream_factory = None
    resolved_tts_model = 'edge'
    payload = None
    fb_meta = {}
    if model_name == 'edge':
        if voice_id in EDGE_UNAVAILABLE_HINTS or not voice_id:
            voice_id = EDGE_DEFAULT_VOICE
        text = _strip_edge_voice_markup(_SUBTEXT_RUBY_RE.sub(r'\1', raw_input))
        if not text:
            raise TtsError('没有可朗读的文本。', 400, error_code='empty_text', error_stage='prepare')
        if inherited_narrator_edge and not _is_edge_voice(matched_voice):
            edge_rate_default, edge_pitch_default, edge_vol_default = '+0%', '-2Hz', '-10%'
            rate = _normalize_edge_param((data or {}).get('rate') or edge_rate_default, 'rate')
            pitch = _normalize_edge_param((data or {}).get('pitch') or edge_pitch_default, 'pitch')
            volume = _normalize_edge_param((data or {}).get('volume') or edge_vol_default, 'volume')
        elif inherited_protag_edge and not _is_edge_voice(matched_voice):
            edge_rate_default, edge_pitch_default, edge_vol_default = '-6%', '-4Hz', '-15%'
            rate = _normalize_edge_param((data or {}).get('rate') or edge_rate_default, 'rate')
            pitch = _normalize_edge_param((data or {}).get('pitch') or edge_pitch_default, 'pitch')
            volume = _normalize_edge_param((data or {}).get('volume') or edge_vol_default, 'volume')
        else:
            rate = _normalize_edge_param((data or {}).get('rate') or matched.get('rate') or '-8%', 'rate')
            pitch = _normalize_edge_param((data or {}).get('pitch') or matched.get('pitch') or '-4Hz', 'pitch')
            volume = _normalize_edge_param((data or {}).get('volume') or matched.get('volume') or '+0%', 'volume')
        key_data = ['edge', text, voice_id, rate, pitch, volume]
        key = hashlib.sha256(json.dumps(key_data, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        producer = lambda: _edge_audio(text, voice_id, rate, pitch, volume)
    else:
        api_key, _ = _resolve_fish_api_key()
        if not api_key:
            raise TtsError(
                '尚未配置 Fish Audio 密钥，请在主页「系统 → 语音与密钥」或「声学工坊」填入保存。',
                503,
                error_code='missing_key',
                error_stage='prepare',
            )
        runtime_cfg = dict(matched)
        for name in FISH_DEFAULT_STYLE:
            if (data or {}).get(name) is not None:
                runtime_cfg[name] = data[name]
        speed_scale = _clamp_float((data or {}).get('speed_scale'), 1.0, 0.85, 1.10)
        if abs(speed_scale - 1.0) >= 0.005:
            base_spd = _clamp_float(runtime_cfg.get('speed'), FISH_DEFAULT_STYLE['speed'], 0.5, 2.0)
            runtime_cfg['speed'] = round(_clamp_float(base_spd * speed_scale, base_spd, 0.5, 2.0), 2)
        expressive_boost = _clamp_float((data or {}).get('expressive_boost'), 0.0, 0.0, 0.12)
        intimate_level = _normalize_intimate_level((data or {}).get('intimate_level'))
        raw_params = _normalize_bool((data or {}).get('raw_params'), False)
        tts_model = _resolve_effective_fish_model(
            _normalize_fish_tts_model(
                (data or {}).get('tts_model') or matched.get('tts_model') or _get_current_fish_tts_model()
            )
        )
        resolved_tts_model = tts_model
        skip_auto_cue = _normalize_bool((data or {}).get('skip_auto_cue'), False)
        if skip_auto_cue:
            # 由 Stage 1.5 语音导演专精打磨的 voice_script：后端不再叠加机械动作提炼、亲密硬插或 emotion 覆写
            text = _SUBTEXT_RUBY_RE.sub(r'\1', raw_input).strip()
            if tts_model in _SCOPED_XML_MODELS:
                if '<' in text:
                    import voice_director as _vd_mod
                    text = _vd_mod._sanitize_xml_tags(text, allow_xml=True)
            else:
                text = _degrade_drama3_for_s2(text, intimate_level=intimate_level)
                text = _normalize_s2_chinese_aliases(text)
        elif tts_model == 'drama-3':
            text, _ = _extract_subtext_for_drama3(raw_input)
            text = _apply_context_hint_for_drama3(
                text,
                (data or {}).get('context_hint'),
                (data or {}).get('subtext_hint'),
            )
            text = _apply_intimate_vocal_continuity(
                text,
                tts_model=tts_model,
                intimate_level=intimate_level,
                speaker=speaker,
            )
        elif tts_model in _SCOPED_XML_MODELS:
            # S3 Pro / S3 Pro Free：原生保留配对 XML 词级标签与开放自然语言控制词，无需暴力剥离降级
            text = _SUBTEXT_RUBY_RE.sub(r'\1', raw_input).strip()
            text = _apply_intimate_vocal_continuity(
                text,
                tts_model=tts_model,
                intimate_level=intimate_level,
                speaker=speaker,
            )
        else:
            text = _SUBTEXT_RUBY_RE.sub(r'\1', raw_input).strip()
            text = _degrade_drama3_for_s2(text, intimate_level=intimate_level)
            text = _normalize_s2_chinese_aliases(text)
            text = _apply_intimate_vocal_continuity(
                text,
                tts_model=tts_model,
                intimate_level=intimate_level,
                speaker=speaker,
            )
        emotion = '' if skip_auto_cue else str((data or {}).get('emotion') or '').strip()
        existing_tags = len(re.findall(r'\[[^\]\r\n]{1,180}\]', text))
        if emotion and len(emotion) <= 48 and existing_tags < 2:
            allow_emotion = (
                bool(re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9 ，,、_-]+', emotion))
                if tts_model in _SCOPED_XML_MODELS
                else bool(re.fullmatch(r'[A-Za-z0-9 ,_-]+', emotion))
            )
            if allow_emotion:
                text = f'[{emotion}] {text}'
        text = _apply_fish_phonemes(text)
        if not text.strip():
            raise TtsError('没有可朗读的文本。', 400)
        payload = _build_fish_payload(
            text, voice_id, runtime_cfg, tts_model=tts_model,
            expressive_boost=expressive_boost, raw_params=raw_params,
            intimate_level=intimate_level,
        )
        fmt_meta = FISH_AUDIO_FORMATS.get(payload.get('format', 'mp3'), FISH_AUDIO_FORMATS['mp3'])
        audio_mime = fmt_meta['mime']
        audio_ext = fmt_meta['ext']
        key_data = ['fish', tts_model, payload]
        fb_meta = {}
        key = hashlib.sha256(json.dumps(key_data, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        def _run_fish(emit_fn=None):
            if _fish_audio is _REAL_FISH_AUDIO:
                audio_bytes = _fish_audio(
                    payload, tts_model, on_chunk=emit_fn, api_key=api_key,
                    intimate_level=intimate_level, fallback_info_out=fb_meta,
                )
            else:
                audio_bytes = _fish_audio(
                    payload, tts_model, on_chunk=emit_fn, api_key=api_key,
                )
            eff_m = fb_meta.get('effective_model') or tts_model
            fb_p = fb_meta.get('fallback_payload')
            if isinstance(fb_p, dict) and (eff_m != tts_model or fb_meta.get('prosody_stripped')):
                fb_key = hashlib.sha256(
                    json.dumps(['fish', eff_m, fb_p], ensure_ascii=False, sort_keys=True).encode('utf-8')
                ).hexdigest()
                if fb_key != key:
                    _store_tts_cache(fb_key, audio_bytes, is_paid=_is_paid_tts_model(eff_m), audio_fmt=audio_ext)
            return audio_bytes
        producer = lambda: _run_fish(None)
        stream_factory = lambda emit: _run_fish(emit)
    return {
        'key': key,
        'speaker': speaker,
        'voice_id': voice_id,
        'model_name': model_name,
        'tts_model': resolved_tts_model,
        'is_paid': _is_paid_tts_model(resolved_tts_model),
        'audio_mime': audio_mime,
        'audio_ext': audio_ext,
        'producer': producer,
        'stream_factory': stream_factory,
        'payload': payload,
        'fb_meta': fb_meta,
    }


_PREWARM_QUEUE_LOCK = threading.Lock()
_PREWARM_QUEUE_COND = threading.Condition(_PREWARM_QUEUE_LOCK)
_PREWARM_DEQUE = deque()
_PREWARM_QUEUED_KEYS = set()
_PREWARM_ACTIVE_COUNTS = {}
_PREWARM_WORKERS_STARTED = False
_PREWARM_WORKERS_COUNT = 4
_PREWARM_FREE_FISH_ACTIVE_COUNT = 0
_PREWARM_PAID_ACTIVE_COUNT = 0
_PREWARM_PAID_MAX_CONC = 2
_PREWARM_QUEUE_MAX = 48
_PREWARM_FREE_MAX_RETRIES = 2
_PREWARM_RETRY_BACKOFFS = (1.5, 4.0)
_PREWARM_MAX_DEFERS = 12
_NON_RETRYABLE_TTS_ERRORS = frozenset({
    'missing_key', 'auth', 'quota', 'upstream_400', 'too_long', 'empty_text',
})
_SAFE_MANUAL_PAID_RETRY_ERRORS = frozenset({
    'rate_limit', 'missing_key', 'auth', 'quota', 'slot_busy', 'prefetch_deferred', 'queue_overflow', 'slot_starved',
})
_TURN_PLANS = OrderedDict()
_TURN_ALIASES = {}
_TURN_PLAN_MAX = 4
_ACTIVE_TURN_ID = ''
_TTS_PROGRESS_CB = None
_TURN_CURSOR_HOOK = None


def set_tts_progress_callback(cb):
    global _TTS_PROGRESS_CB
    _TTS_PROGRESS_CB = cb if callable(cb) else None


def set_turn_cursor_hook(cb):
    global _TURN_CURSOR_HOOK
    _TURN_CURSOR_HOOK = cb if callable(cb) else None


def clear_prewarm_queue():
    """Discard all queued TTS prewarm jobs & active turn plans (used on new_game/restore/undo/cancel)."""
    global _ACTIVE_TURN_ID
    with _PREWARM_QUEUE_COND:
        dropped = len(_PREWARM_DEQUE)
        _PREWARM_DEQUE.clear()
        _PREWARM_QUEUED_KEYS.clear()
        _TURN_PLANS.clear()
        _TURN_ALIASES.clear()
        _ACTIVE_TURN_ID = ''
        _PREWARM_QUEUE_COND.notify_all()
    return dropped


def _resolve_turn_alias(turn_id):
    tid = str(turn_id or '').strip()
    seen = set()
    while tid and tid not in seen:
        nxt = _TURN_ALIASES.get(tid)
        if not nxt:
            break
        seen.add(tid)
        tid = nxt
    return tid


def alias_turn_id(old_turn_id, new_turn_id):
    """将预览期 request_id 无缝映射到提交后的 segment_id，确保状态查询与切幕清理连贯一致。"""
    global _ACTIVE_TURN_ID
    old_id = _resolve_turn_alias(old_turn_id)
    new_id = str(new_turn_id or '').strip()
    if not old_id or not new_id or old_id == new_id:
        return
    with _PREWARM_QUEUE_COND:
        _TURN_ALIASES[old_id] = new_id
        if len(_TURN_ALIASES) > 64:
            for k in list(_TURN_ALIASES.keys())[:32]:
                _TURN_ALIASES.pop(k, None)
        old_plan = _TURN_PLANS.pop(old_id, None)
        if old_plan is not None:
            cur_plan = _TURN_PLANS.get(new_id)
            if cur_plan is None:
                old_plan['turn_id'] = new_id
                _TURN_PLANS[new_id] = old_plan
            else:
                existing_by_key = {it['key']: it for it in cur_plan['items']}
                for it in old_plan['items']:
                    if it['key'] not in existing_by_key:
                        cur_plan['items'].append(it)
                        existing_by_key[it['key']] = it
                cur_plan['items'].sort(key=lambda r: (r['idx'], r['priority']))
                cur_plan['cursor'] = max(cur_plan.get('cursor', 0), old_plan.get('cursor', 0))
                cur_plan['plan_sealed'] = bool(cur_plan.get('plan_sealed') or old_plan.get('plan_sealed'))
                for fk, fmeta in (old_plan.get('failed_keys') or {}).items():
                    cur_plan.setdefault('failed_keys', {}).setdefault(fk, fmeta)
                for rk, rmeta in (old_plan.get('retrying_keys') or {}).items():
                    cur_plan.setdefault('retrying_keys', {}).setdefault(rk, rmeta)
            _TURN_PLANS.move_to_end(new_id)
        for qjob in _PREWARM_DEQUE:
            if _resolve_turn_alias(qjob.get('turn_id')) == new_id:
                qjob['turn_id'] = new_id
        if _ACTIVE_TURN_ID == old_id:
            _ACTIVE_TURN_ID = new_id
    with TTS_DISK_CACHE_LOCK:
        idx_data = _load_free_turn_index_locked()
        old_keys = idx_data['turns'].pop(old_id, None)
        if old_keys is not None:
            merged = idx_data['turns'].setdefault(new_id, [])
            for k in old_keys:
                if k not in merged:
                    merged.append(k)
            if old_id in idx_data['order']:
                pos = idx_data['order'].index(old_id)
                if new_id in idx_data['order']:
                    idx_data['order'].pop(pos)
                else:
                    idx_data['order'][pos] = new_id
            elif new_id not in idx_data['order']:
                idx_data['order'].append(new_id)
            _save_free_turn_index_locked(idx_data)


def _is_curtain_required_item(kind_str, speaker_str, explicit_flag=None):
    """完整揭幕判定：主线必读句（旁白/动作/对白/主角心声）纳入阻塞门禁，已解锁女主洞察心声后台预热不阻塞。"""
    if isinstance(explicit_flag, bool):
        return explicit_flag
    k = str(kind_str or '').strip().lower()
    spk = str(speaker_str or '').strip()
    if k == 'thought' and spk not in ('徐志北', '徐志北·心声'):
        return False
    return True


def _empty_turn_status(turn_id='', cursor=0):
    return {
        'turn_id': str(turn_id or ''),
        'cursor': max(0, int(cursor or 0)),
        'total': 0,
        'ready': 0,
        'inflight': 0,
        'retrying': 0,
        'pending': 0,
        'failed': 0,
        'free_total': 0,
        'free_ready': 0,
        'head_ready_count': 0,
        'free_head_ready_count': 0,
        'required_total': 0,
        'verified_ready': 0,
        'remaining': 0,
        'required_failed': 0,
        'required_pending': 0,
        'required_inflight': 0,
        'all_verified_ready': False,
        'curtain_failed_terminal': False,
        'plan_sealed': False,
        'last_error_summary': '',
        'aimd_limit': _get_fish_aimd_limit(),
        'cooldown_remaining_sec': round(_fish_429_cooldown_remaining(), 1),
        'items': [],
    }


def _compute_turn_status_from_snapshot(plan_snap, cursor_override=None):
    turn_id = plan_snap['turn_id']
    cursor = int(plan_snap.get('cursor', 0)) if cursor_override is None else max(0, int(cursor_override))
    failed_keys = plan_snap.get('failed_keys') or {}
    retrying_keys = plan_snap.get('retrying_keys') or {}
    queued_keys = plan_snap.get('queued_keys') or set()
    active_keys = plan_snap.get('active_keys') or set()
    plan_sealed = bool(plan_snap.get('plan_sealed', False))
    items_out = []
    ready_cnt = 0
    inflight_cnt = 0
    retrying_all_cnt = 0
    pending_cnt = 0
    failed_cnt = 0
    free_total = 0
    free_ready = 0
    required_total = 0
    verified_ready = 0
    required_retrying = 0
    required_failed = 0
    required_pending = 0
    required_inflight = 0
    last_error_summary = ''
    # head_ready_count：从 cursor 起的连续就绪主线句数（跳过心声，便于先行揭幕软屏障判定前 K 句可连播数）
    head_items = []
    for row in plan_snap['items']:
        key = row['key']
        is_paid = bool(row['is_paid'])
        audio_fmt = str(row.get('audio_fmt') or 'mp3')
        curtain_req = _is_curtain_required_item(row.get('kind', ''), row.get('speaker', ''), row.get('curtain_required'))
        st = _tts_key_state(key, is_paid=is_paid, audio_fmt=audio_fmt)
        fail_meta = failed_keys.get(key) if isinstance(failed_keys, dict) else (None if key not in failed_keys else {})
        retry_meta = retrying_keys.get(key) if isinstance(retrying_keys, dict) else None
        if st == 'ready':
            ready_cnt += 1
        elif st == 'inflight' or key in active_keys:
            if retry_meta:
                st = 'retrying'
                retrying_all_cnt += 1
            else:
                st = 'inflight'
                inflight_cnt += 1
        elif retry_meta and key in queued_keys:
            st = 'retrying'
            retrying_all_cnt += 1
        elif fail_meta is not None:
            st = 'failed'
            failed_cnt += 1
            if not last_error_summary and isinstance(fail_meta, dict):
                last_error_summary = str(fail_meta.get('error_code') or fail_meta.get('error_detail') or '')
        elif key in queued_keys:
            st = 'pending'
            pending_cnt += 1
        else:
            # 兜底：不在缓存、不在途、也不在等待队列的孤儿项绝不假冒 pending 死等，明确记为 failed 以便暴露与一键重拉
            st = 'failed'
            failed_cnt += 1
            if not last_error_summary:
                last_error_summary = 'dropped_from_queue'
        if not is_paid:
            free_total += 1
            if st == 'ready':
                free_ready += 1
        if curtain_req:
            required_total += 1
            if st == 'ready':
                verified_ready += 1
            elif st == 'retrying':
                required_retrying += 1
            elif st == 'failed':
                required_failed += 1
            elif st == 'inflight':
                required_inflight += 1
            else:
                required_pending += 1
        item_info = {
            'idx': row['idx'],
            'kind': row.get('kind', ''),
            'speaker': row.get('speaker', ''),
            'is_paid': is_paid,
            'curtain_required': curtain_req,
            'state': st,
            'key_prefix': key[:12],
        }
        if isinstance(retry_meta, dict) and st == 'retrying':
            item_info['retry_attempt'] = int(retry_meta.get('attempt') or 1)
        if isinstance(fail_meta, dict) and st == 'failed':
            item_info['error_code'] = str(fail_meta.get('error_code') or '')
        items_out.append(item_info)
        if row['idx'] >= cursor and row.get('kind') != 'thought':
            head_items.append(item_info)
    head_items.sort(key=lambda r: r['idx'])
    head_ready_count = 0
    free_head_ready_count = 0
    for hi in head_items:
        if hi['state'] == 'ready':
            head_ready_count += 1
        else:
            break
    for hi in head_items:
        if hi['is_paid']:
            continue
        if hi['state'] == 'ready':
            free_head_ready_count += 1
        else:
            break
    remaining = max(0, required_total - verified_ready)
    all_verified_ready = bool(
        plan_sealed
        and required_total > 0
        and verified_ready >= required_total
        and required_failed == 0
        and required_pending == 0
        and required_inflight == 0
        and required_retrying == 0
    )
    curtain_failed_terminal = bool(
        plan_sealed
        and required_failed > 0
        and required_pending == 0
        and required_inflight == 0
        and required_retrying == 0
    )
    return {
        'turn_id': turn_id,
        'cursor': cursor,
        'total': len(items_out),
        'ready': ready_cnt,
        'inflight': inflight_cnt,
        'retrying': required_retrying,
        'retrying_total': retrying_all_cnt,
        'pending': pending_cnt,
        'failed': failed_cnt,
        'free_total': free_total,
        'free_ready': free_ready,
        'head_ready_count': head_ready_count,
        'free_head_ready_count': free_head_ready_count,
        'required_total': required_total,
        'verified_ready': verified_ready,
        'remaining': remaining,
        'required_failed': required_failed,
        'required_pending': required_pending,
        'required_inflight': required_inflight,
        'all_verified_ready': all_verified_ready,
        'curtain_failed_terminal': curtain_failed_terminal,
        'plan_sealed': plan_sealed,
        'last_error_summary': last_error_summary,
        'aimd_limit': _get_fish_aimd_limit(),
        'cooldown_remaining_sec': round(_fish_429_cooldown_remaining(), 1),
        'items': items_out,
    }


def get_turn_tts_status(turn_id='', cursor=None):
    """查询指定幕（默认当前活跃幕）的语音预热进度。"""
    tid = _resolve_turn_alias(turn_id)
    with _PREWARM_QUEUE_COND:
        if not tid:
            tid = _ACTIVE_TURN_ID
        plan = _TURN_PLANS.get(tid)
        if not plan:
            return _empty_turn_status(tid, cursor=int(cursor or 0))
        snap = {
            'turn_id': plan['turn_id'],
            'cursor': plan.get('cursor', 0),
            'items': [
                {k: v for k, v in r.items() if k != 'job_spec'}
                for r in plan['items']
            ],
            'failed_keys': dict(plan.get('failed_keys') or {}),
            'retrying_keys': dict(plan.get('retrying_keys') or {}),
            'queued_keys': set(_PREWARM_QUEUED_KEYS),
            'active_keys': set(_PREWARM_ACTIVE_COUNTS.keys()),
            'plan_sealed': bool(plan.get('plan_sealed', False)),
        }
    return _compute_turn_status_from_snapshot(snap, cursor_override=cursor)


def _emit_turn_progress(turn_id):
    cb = _TTS_PROGRESS_CB
    if not callable(cb):
        return
    tid = _resolve_turn_alias(turn_id)
    if not tid:
        return
    summary = get_turn_tts_status(tid)
    if summary.get('total', 0) <= 0 and not summary.get('plan_sealed'):
        return
    try:
        cb(summary)
    except Exception:
        pass


def _notify_turn_progress_for_key(
    key,
    *,
    ok=True,
    error_code='',
    error_detail='',
    attempts=1,
    skip_if_queued=False,
):
    matched_tids = []
    with _PREWARM_QUEUE_COND:
        for tid, plan in _TURN_PLANS.items():
            if any(it['key'] == key for it in plan['items']):
                failed_map = plan.setdefault('failed_keys', {})
                retrying_map = plan.setdefault('retrying_keys', {})
                if ok:
                    failed_map.pop(key, None)
                    retrying_map.pop(key, None)
                else:
                    if skip_if_queued and (key in _PREWARM_QUEUED_KEYS or key in retrying_map):
                        continue
                    retrying_map.pop(key, None)
                    failed_map[key] = {
                        'error_code': str(error_code or 'tts_error'),
                        'error_detail': _sanitize_diag_text(error_detail, max_len=120),
                        'attempts': int(attempts or 1),
                    }
                matched_tids.append(tid)
    for tid in matched_tids:
        _emit_turn_progress(tid)


def _release_prewarm_active_locked(key):
    if not key:
        return
    cnt = int(_PREWARM_ACTIVE_COUNTS.get(key) or 0) - 1
    if cnt > 0:
        _PREWARM_ACTIVE_COUNTS[key] = cnt
    else:
        _PREWARM_ACTIVE_COUNTS.pop(key, None)


def _push_prewarm_job_locked(job, *, allow_active_self=False):
    """在持有 _PREWARM_QUEUE_COND 时将预热任务压入队列；满队优先淘汰非活跃幕任务并明确标失败防僵尸 pending。"""
    global _PREWARM_ENQUEUE_SEQ
    k = job['key']
    if k in _PREWARM_QUEUED_KEYS or (not allow_active_self and k in _PREWARM_ACTIVE_COUNTS):
        return False
    if len(_PREWARM_DEQUE) >= _PREWARM_QUEUE_MAX:
        drop_idx = 0
        active_tid = _ACTIVE_TURN_ID
        for idx, qj in enumerate(_PREWARM_DEQUE):
            if active_tid and _resolve_turn_alias(qj.get('turn_id')) != active_tid:
                drop_idx = idx
                break
        dropped = _PREWARM_DEQUE[drop_idx]
        del _PREWARM_DEQUE[drop_idx]
        _PREWARM_QUEUED_KEYS.discard(dropped['key'])
        dtid = _resolve_turn_alias(dropped.get('turn_id'))
        dplan = _TURN_PLANS.get(dtid) if dtid else None
        if dplan is not None:
            dplan.setdefault('retrying_keys', {}).pop(dropped['key'], None)
            dplan.setdefault('failed_keys', {})[dropped['key']] = {
                'error_code': 'queue_overflow',
                'error_detail': '预热队列已满',
                'attempts': int(dropped.get('attempts') or 0),
            }
    _PREWARM_ENQUEUE_SEQ += 1
    job['enqueued_seq'] = _PREWARM_ENQUEUE_SEQ
    _PREWARM_DEQUE.append(job)
    _PREWARM_QUEUED_KEYS.add(k)
    return True


def _requeue_or_fail_prewarm_job(job, *, is_failure, error_code='', error_detail='', defer_delay=1.2, release_active=False):
    """统一处理预热任务失败重试与非故障礼让重入队：保证零丢单、零僵尸 pending、付费绝不超时重发。"""
    key = job['key']
    is_paid = bool(job.get('is_paid'))
    err_code = str(error_code or ('tts_error' if is_failure else 'deferred'))
    requeued = False
    matched_tids = []
    with _PREWARM_QUEUE_COND:
        job_tid = _resolve_turn_alias(job.get('turn_id'))
        if job_tid and job_tid not in _TURN_PLANS:
            # 所属幕已被 clear_prewarm_queue 清理或淘汰，不再僵尸重试抢占新幕槽位
            if release_active:
                _release_prewarm_active_locked(key)
                _PREWARM_QUEUE_COND.notify_all()
            return False
        now = time.monotonic()
        cooldown_due = _fish_429_cooldown_due(0.3)
        if is_failure:
            attempts = int(job.get('attempts') or 0) + 1
            job['attempts'] = attempts
            max_retries = 0 if is_paid else int(job.get('max_retries', _PREWARM_FREE_MAX_RETRIES))
            can_retry = (
                not is_paid
                and attempts <= max_retries
                and err_code not in _NON_RETRYABLE_TTS_ERRORS
            )
            if can_retry:
                backoff_idx = min(attempts - 1, len(_PREWARM_RETRY_BACKOFFS) - 1)
                backoff = float(_PREWARM_RETRY_BACKOFFS[backoff_idx])
                job['next_retry_at'] = max(now + backoff, cooldown_due)
                requeued = _push_prewarm_job_locked(job, allow_active_self=True)
                if requeued:
                    _ensure_prewarm_workers_locked()
            for tid, plan in _TURN_PLANS.items():
                if any(it['key'] == key for it in plan['items']):
                    failed_map = plan.setdefault('failed_keys', {})
                    retrying_map = plan.setdefault('retrying_keys', {})
                    if requeued:
                        failed_map.pop(key, None)
                        retrying_map[key] = {
                            'attempt': attempts,
                            'max_retries': max_retries,
                            'next_retry_at': job['next_retry_at'],
                            'error_code': err_code,
                        }
                    else:
                        retrying_map.pop(key, None)
                        failed_map[key] = {
                            'error_code': err_code,
                            'error_detail': _sanitize_diag_text(error_detail, max_len=120),
                            'attempts': attempts,
                        }
                    matched_tids.append(tid)
        else:
            defers = int(job.get('defer_count') or 0) + 1
            job['defer_count'] = defers
            if defers <= _PREWARM_MAX_DEFERS:
                job['next_retry_at'] = max(now + max(0.3, float(defer_delay)), cooldown_due)
                requeued = _push_prewarm_job_locked(job, allow_active_self=True)
                if requeued:
                    _ensure_prewarm_workers_locked()
            for tid, plan in _TURN_PLANS.items():
                if any(it['key'] == key for it in plan['items']):
                    failed_map = plan.setdefault('failed_keys', {})
                    retrying_map = plan.setdefault('retrying_keys', {})
                    if requeued:
                        failed_map.pop(key, None)
                    else:
                        retrying_map.pop(key, None)
                        failed_map[key] = {
                            'error_code': 'slot_starved',
                            'error_detail': _sanitize_diag_text(error_detail or '预热槽位持续繁忙', max_len=120),
                            'attempts': int(job.get('attempts') or 0),
                        }
                    matched_tids.append(tid)
        if release_active:
            _release_prewarm_active_locked(key)
        if requeued or release_active:
            _PREWARM_QUEUE_COND.notify_all()
    for tid in matched_tids:
        _emit_turn_progress(tid)
    return requeued


def update_turn_cursor(turn_id, cursor):
    """更新活跃幕播放游标，立即唤醒后台预热线程按新游标重排优先级。"""
    tid = _resolve_turn_alias(turn_id)
    cur = max(0, int(cursor or 0))
    if not tid:
        return {'ok': False, 'turn_id': '', 'cursor': cur}
    with _PREWARM_QUEUE_COND:
        plan = _TURN_PLANS.get(tid)
        if plan is not None:
            plan['cursor'] = cur
            _TURN_PLANS.move_to_end(tid)
        _PREWARM_QUEUE_COND.notify_all()
    return {'ok': True, 'turn_id': tid, 'cursor': cur}


def _effective_free_prewarm_limit_locked(live_active):
    """根据 AIMD 限额与当前实时播报活跃数动态计算免费预热并发上限（保留实时专槽，永不彻底停摆）。"""
    aimd = _get_fish_aimd_limit()
    if live_active <= 0:
        return aimd
    # 总槽位 6：为实时请求预留 live_active + 1 个缓冲余量，同时至少留 1 槽给后台继续预热下一句
    reserve_free = max(1, 6 - int(live_active) - 1)
    return max(1, min(aimd, reserve_free, 3))


def _prewarm_worker_loop():
    """四 Worker 游标优先 + AIMD 自适应并发预热池：支持流式共享、实时专槽礼让、单句退避重试与 429 冷却续跑。"""
    global _PREWARM_FREE_FISH_ACTIVE_COUNT, _PREWARM_PAID_ACTIVE_COUNT
    while True:
        claimed_free_fish = False
        claimed_paid = False
        claimed_active_key = ''
        job = None
        with _PREWARM_QUEUE_COND:
            while True:
                while not _PREWARM_DEQUE:
                    _PREWARM_QUEUE_COND.wait(timeout=5.0)
                if _in_fish_429_cooldown():
                    wait_c = min(1.0, max(0.15, _fish_429_cooldown_remaining()))
                    _PREWARM_QUEUE_COND.wait(timeout=wait_c)
                    continue
                with TTS_STATE_LOCK:
                    live_active = _TTS_LIVE_ACTIVE
                eff_free_limit = _effective_free_prewarm_limit_locked(live_active)
                active_tid = _ACTIVE_TURN_ID
                active_plan = _TURN_PLANS.get(active_tid)
                active_cursor = int(active_plan.get('cursor', 0)) if active_plan else 0
                now_mono = time.monotonic()

                picked_idx = None
                best_rank = None
                earliest_due = None
                for idx in range(len(_PREWARM_DEQUE)):
                    cand = _PREWARM_DEQUE[idx]
                    if cand['key'] in _PREWARM_ACTIVE_COUNTS:
                        continue
                    due_at = float(cand.get('next_retry_at') or 0.0)
                    if due_at > now_mono:
                        if earliest_due is None or due_at < earliest_due:
                            earliest_due = due_at
                        continue
                    cand_free_fish = (not cand['is_paid'] and cand.get('model_name') == 'fish')
                    cand_paid = bool(cand['is_paid'])
                    if cand_free_fish and _PREWARM_FREE_FISH_ACTIVE_COUNT >= eff_free_limit:
                        continue
                    if cand_paid and _PREWARM_PAID_ACTIVE_COUNT >= _PREWARM_PAID_MAX_CONC:
                        continue
                    c_tid = _resolve_turn_alias(cand.get('turn_id'))
                    is_active = 0 if (not active_tid or c_tid == active_tid) else 1
                    seq_i = int(cand.get('seq_index', 0))
                    prio = int(cand.get('priority', 2))
                    ahead = 0 if seq_i >= active_cursor else 1
                    dist = (seq_i - active_cursor) if seq_i >= active_cursor else (active_cursor - seq_i + 1000)
                    rank = (is_active, ahead, prio, dist, int(cand.get('enqueued_seq', 0)))
                    if best_rank is None or rank < best_rank:
                        best_rank = rank
                        picked_idx = idx
                if picked_idx is None:
                    wait_s = 0.5
                    if earliest_due is not None:
                        wait_s = max(0.05, min(0.5, earliest_due - now_mono))
                    _PREWARM_QUEUE_COND.wait(timeout=wait_s)
                    continue
                job = _PREWARM_DEQUE[picked_idx]
                del _PREWARM_DEQUE[picked_idx]
                _PREWARM_QUEUED_KEYS.discard(job['key'])
                _PREWARM_ACTIVE_COUNTS[job['key']] = int(_PREWARM_ACTIVE_COUNTS.get(job['key']) or 0) + 1
                claimed_active_key = job['key']
                if not job['is_paid'] and job.get('model_name') == 'fish':
                    _PREWARM_FREE_FISH_ACTIVE_COUNT += 1
                    claimed_free_fish = True
                elif job['is_paid']:
                    _PREWARM_PAID_ACTIVE_COUNT += 1
                    claimed_paid = True
                break
        started = time.monotonic()
        audio_fmt = str(job.get('audio_ext') or 'mp3')
        try:
            if _in_fish_429_cooldown():
                _record_tts_diag(
                    source='prefetch',
                    speaker=job.get('speaker', ''),
                    voice_kind=job.get('model_name', ''),
                    voice_id=job.get('voice_id', ''),
                    requested_model=job.get('tts_model', ''),
                    is_paid=job['is_paid'],
                    key=job['key'],
                    cache_hit='skip_cooldown',
                    http_status=429,
                    error_code='rate_limit',
                    error_stage='prefetch_cooldown',
                    error_detail=f'cooldown {_fish_429_cooldown_remaining():.1f}s',
                )
                _requeue_or_fail_prewarm_job(
                    job,
                    is_failure=False,
                    error_code='rate_limit',
                    error_detail=f'cooldown {_fish_429_cooldown_remaining():.1f}s',
                    defer_delay=max(1.0, _fish_429_cooldown_remaining() + 0.3),
                    release_active=True,
                )
                claimed_active_key = ''
                continue
            key_st = _tts_key_state(job['key'], is_paid=job['is_paid'], audio_fmt=audio_fmt)
            if key_st in ('ready', 'inflight'):
                if key_st == 'ready':
                    _notify_turn_progress_for_key(job['key'], ok=True)
                elif job.get('turn_id'):
                    _emit_turn_progress(job['turn_id'])
                continue
            if not TTS_PREFETCH_SLOTS.acquire(timeout=0.8):
                _record_tts_diag(
                    source='prefetch',
                    speaker=job.get('speaker', ''),
                    voice_kind=job.get('model_name', ''),
                    voice_id=job.get('voice_id', ''),
                    requested_model=job.get('tts_model', ''),
                    is_paid=job['is_paid'],
                    key=job['key'],
                    cache_hit='skip_prefetch_busy',
                    http_status=200,
                    error_code='ok',
                    error_stage='prefetch_slot',
                )
                _requeue_or_fail_prewarm_job(
                    job,
                    is_failure=False,
                    error_code='prefetch_busy',
                    error_detail='prefetch slot busy',
                    defer_delay=1.2,
                    release_active=True,
                )
                claimed_active_key = ''
                continue
            meta_out = {}
            try:
                audio = _cached_tts(
                    job['key'],
                    job['producer'],
                    slot_timeout=0.35,
                    is_paid=job['is_paid'],
                    is_prefetch=True,
                    stream_factory=job.get('stream_factory'),
                    fb_meta=job.get('fb_meta'),
                    meta_out=meta_out,
                    turn_id=job.get('turn_id', ''),
                    audio_fmt=audio_fmt,
                )
                elapsed_ms = (time.monotonic() - started) * 1000.0
                fb_meta = job.get('fb_meta') or {}
                hit_kind = meta_out.get('cache_hit') or ('miss' if audio else 'skip')
                _record_tts_diag(
                    source='prefetch',
                    speaker=job.get('speaker', ''),
                    voice_kind=job.get('model_name', ''),
                    voice_id=job.get('voice_id', ''),
                    requested_model=job.get('tts_model', ''),
                    effective_model=meta_out.get('effective_model') or fb_meta.get('effective_model') or job.get('tts_model', ''),
                    fallback_applied=bool(meta_out.get('fallback_applied') or fb_meta.get('fallback_applied')),
                    is_paid=job['is_paid'],
                    key=job['key'],
                    cache_hit=hit_kind,
                    stream=bool(job.get('stream_factory')),
                    total_ms=elapsed_ms,
                    audio_bytes_len=len(audio) if audio else 0,
                    http_status=200,
                    error_code='ok',
                )
                if hit_kind == 'skip_slot_busy':
                    _requeue_or_fail_prewarm_job(
                        job,
                        is_failure=False,
                        error_code='slot_busy',
                        error_detail='TTS_SLOTS busy',
                        defer_delay=1.2,
                        release_active=True,
                    )
                    claimed_active_key = ''
                elif hit_kind == 'skip_cached':
                    _notify_turn_progress_for_key(job['key'], ok=True)
            except Exception as exc:
                elapsed_ms = (time.monotonic() - started) * 1000.0
                err_code = getattr(exc, 'error_code', 'prefetch_error')
                err_detail = getattr(exc, 'error_detail', '') or f'{type(exc).__name__}: {exc}'
                _record_tts_diag(
                    source='prefetch',
                    speaker=job.get('speaker', ''),
                    voice_kind=job.get('model_name', ''),
                    voice_id=job.get('voice_id', ''),
                    requested_model=job.get('tts_model', ''),
                    effective_model=(job.get('fb_meta') or {}).get('effective_model') or job.get('tts_model', ''),
                    fallback_applied=bool((job.get('fb_meta') or {}).get('fallback_applied')),
                    is_paid=job['is_paid'],
                    key=job['key'],
                    cache_hit='miss',
                    stream=bool(job.get('stream_factory')),
                    total_ms=elapsed_ms,
                    http_status=getattr(exc, 'status', 502),
                    upstream_status=getattr(exc, 'upstream_status', None),
                    error_code=err_code,
                    error_stage=getattr(exc, 'error_stage', 'prefetch'),
                    error_detail=err_detail,
                )
                _requeue_or_fail_prewarm_job(
                    job,
                    is_failure=True,
                    error_code=err_code,
                    error_detail=err_detail,
                    release_active=True,
                )
                claimed_active_key = ''
            finally:
                TTS_PREFETCH_SLOTS.release()
        finally:
            if claimed_free_fish or claimed_paid or claimed_active_key:
                with _PREWARM_QUEUE_COND:
                    if claimed_active_key:
                        _release_prewarm_active_locked(claimed_active_key)
                    if claimed_free_fish:
                        _PREWARM_FREE_FISH_ACTIVE_COUNT = max(0, _PREWARM_FREE_FISH_ACTIVE_COUNT - 1)
                    if claimed_paid:
                        _PREWARM_PAID_ACTIVE_COUNT = max(0, _PREWARM_PAID_ACTIVE_COUNT - 1)
                    _PREWARM_QUEUE_COND.notify_all()


def _ensure_prewarm_workers_locked():
    global _PREWARM_WORKERS_STARTED
    if _PREWARM_WORKERS_STARTED:
        return
    _PREWARM_WORKERS_STARTED = True
    for idx in range(_PREWARM_WORKERS_COUNT):
        threading.Thread(target=_prewarm_worker_loop, name=f'tts-prewarm-{idx}', daemon=True).start()


_PREWARM_ENQUEUE_SEQ = 0


def prewarm_tts_items(items, *, turn_id='', cursor=0, replace_turn=False, seal_plan=False):
    """整幕游标优先后台预热（单批最多 40 句）：4 Worker AIMD 并行、单句自动退避重试、实时专槽礼让与在途流式共享。"""
    global _ACTIVE_TURN_ID
    resolved_tid = _resolve_turn_alias(turn_id)
    cur_pos = max(0, int(cursor or 0))
    if not isinstance(items, (list, tuple)) or not items:
        if resolved_tid and seal_plan:
            with _PREWARM_QUEUE_COND:
                _ACTIVE_TURN_ID = resolved_tid
                _TURN_PLANS[resolved_tid] = {
                    'turn_id': resolved_tid,
                    'cursor': cur_pos,
                    'items': [],
                    'failed_keys': {},
                    'retrying_keys': {},
                    'plan_sealed': True,
                }
                _TURN_PLANS.move_to_end(resolved_tid)
                while len(_TURN_PLANS) > _TURN_PLAN_MAX:
                    _TURN_PLANS.popitem(last=False)
            _emit_turn_progress(resolved_tid)
        return 0
    jobs = []
    plan_rows = []
    seen_keys = set()
    for pos, raw in enumerate(items[:40]):
        if not isinstance(raw, dict):
            continue
        try:
            job = _prepare_tts_job(raw)
        except (TtsError, ConfigError) as exc:
            _record_tts_diag(
                source='prefetch',
                speaker=str(raw.get('speaker') or ''),
                voice_kind='edge' if str(raw.get('voice') or '').startswith('edge:') else 'fish',
                requested_model=str(raw.get('tts_model') or ''),
                cache_hit='skip_prepare',
                http_status=getattr(exc, 'status', 400),
                error_code=getattr(exc, 'error_code', 'prepare_error'),
                error_stage='prepare',
                error_detail=str(exc),
            )
            continue
        key = job['key']
        if key in seen_keys:
            continue
        seen_keys.add(key)
        seq_idx = raw.get('seq_index')
        seq_i = int(seq_idx) if isinstance(seq_idx, int) and seq_idx >= 0 else pos
        prio_raw = raw.get('priority')
        prio = int(prio_raw) if isinstance(prio_raw, int) and 1 <= prio_raw <= 3 else (1 if seq_i < cur_pos + 2 else 2)
        kind_s = str(raw.get('kind') or '').strip()
        curtain_req = _is_curtain_required_item(kind_s, job.get('speaker', ''), raw.get('curtain_required'))
        job['turn_id'] = resolved_tid
        job['seq_index'] = seq_i
        job['priority'] = prio
        job['kind'] = kind_s
        job['curtain_required'] = curtain_req
        job['attempts'] = 0
        job['defer_count'] = 0
        job['max_retries'] = 0 if job['is_paid'] else _PREWARM_FREE_MAX_RETRIES
        job['next_retry_at'] = 0.0
        if resolved_tid:
            plan_rows.append({
                'key': key,
                'idx': seq_i,
                'priority': prio,
                'kind': kind_s,
                'speaker': job.get('speaker', ''),
                'is_paid': bool(job['is_paid']),
                'audio_fmt': str(job.get('audio_ext') or 'mp3'),
                'curtain_required': curtain_req,
                'job_spec': job,
            })
        if not _is_tts_cached(key, is_paid=job['is_paid'], audio_fmt=str(job.get('audio_ext') or 'mp3')):
            jobs.append(job)

    scheduled = 0
    cooldown_due = _fish_429_cooldown_due(0.3)
    in_cooldown = cooldown_due > 0.0
    with _PREWARM_QUEUE_COND:
        plan = None
        if resolved_tid:
            _ACTIVE_TURN_ID = resolved_tid
            plan = _TURN_PLANS.get(resolved_tid)
            if plan is None or replace_turn:
                plan = {
                    'turn_id': resolved_tid,
                    'cursor': cur_pos,
                    'items': list(plan_rows),
                    'failed_keys': {},
                    'retrying_keys': {},
                    'plan_sealed': bool(seal_plan),
                }
                _TURN_PLANS[resolved_tid] = plan
            elif seal_plan:
                # 封口提交以最终定稿句集为唯一权威真源：裁剪流式草稿/精修前过时键，同时保留仍在定稿中的失败/重试状态
                valid_keys = {r['key'] for r in plan_rows}
                plan['cursor'] = max(plan.get('cursor', 0), cur_pos)
                plan['items'] = list(plan_rows)
                plan['failed_keys'] = {k: v for k, v in (plan.get('failed_keys') or {}).items() if k in valid_keys}
                plan['retrying_keys'] = {k: v for k, v in (plan.get('retrying_keys') or {}).items() if k in valid_keys}
                plan['plan_sealed'] = True
            else:
                plan['cursor'] = max(plan.get('cursor', 0), cur_pos)
                existing_by_key = {r['key']: r for r in plan['items']}
                for row in plan_rows:
                    if row['key'] in existing_by_key:
                        existing_by_key[row['key']].update(row)
                    else:
                        plan['items'].append(row)
                        existing_by_key[row['key']] = row
            plan['items'].sort(key=lambda r: (r['idx'], r['priority']))
            _TURN_PLANS.move_to_end(resolved_tid)
            while len(_TURN_PLANS) > _TURN_PLAN_MAX:
                _TURN_PLANS.popitem(last=False)
        # 归属具体幕（turn_id 非空）时遇 429 冷却不再丢弃整幕任务，改为挂冷却延迟入队自动续跑；无 turn_id 临时预取冷却期礼让返回 0
        allow_enqueue = bool(jobs and (not in_cooldown or resolved_tid))
        if allow_enqueue:
            _ensure_prewarm_workers_locked()
            for job in jobs:
                k = job['key']
                if k in _PREWARM_QUEUED_KEYS or k in _PREWARM_ACTIVE_COUNTS:
                    continue
                if plan is not None:
                    prev_fail = (plan.get('failed_keys') or {}).get(k)
                    if prev_fail is not None:
                        prev_code = str(prev_fail.get('error_code') or '')
                        # 已耗尽重试的付费句或不可重试错（401/402/400 等）不因重复预热调用被盲目重发
                        if job['is_paid'] or prev_code in _NON_RETRYABLE_TTS_ERRORS or not seal_plan:
                            continue
                        plan['failed_keys'].pop(k, None)
                if cooldown_due > 0.0:
                    job['next_retry_at'] = cooldown_due
                if _push_prewarm_job_locked(job):
                    scheduled += 1
            if scheduled > 0:
                _PREWARM_QUEUE_COND.notify_all()
    if resolved_tid and (plan_rows or seal_plan):
        _emit_turn_progress(resolved_tid)
    return scheduled


def retry_failed_turn_items(turn_id=''):
    """仅重拉指定幕中已失败的单句（已就绪句零重复计算；付费超时句不批量重拉防双扣费；磁盘状态检查放在锁外防阻塞预热池）。"""
    tid = _resolve_turn_alias(turn_id)
    with _PREWARM_QUEUE_COND:
        if not tid:
            tid = _ACTIVE_TURN_ID
        plan = _TURN_PLANS.get(tid)
        if not plan:
            return {
                'ok': True,
                'turn_id': tid,
                'retried': 0,
                'skipped_paid_timeout': 0,
                'turn_status': _empty_turn_status(tid),
            }
        rows_probe = [
            (r['key'], bool(r.get('is_paid')), str(r.get('audio_fmt') or 'mp3'))
            for r in plan['items']
        ]
    # 在 _PREWARM_QUEUE_COND 锁外完成磁盘验真检查，避免阻塞后台 4-Worker 预热与进度推送
    key_states = {
        k: _tts_key_state(k, is_paid=is_p, audio_fmt=fmt)
        for k, is_p, fmt in rows_probe
    }
    cooldown_due = _fish_429_cooldown_due(0.3)
    retried = 0
    skipped_paid_timeout = 0
    with _PREWARM_QUEUE_COND:
        plan = _TURN_PLANS.get(tid)
        if not plan:
            return {
                'ok': True,
                'turn_id': tid,
                'retried': 0,
                'skipped_paid_timeout': 0,
                'turn_status': _empty_turn_status(tid),
            }
        failed_map = plan.setdefault('failed_keys', {})
        retrying_map = plan.setdefault('retrying_keys', {})
        for row in plan['items']:
            key = row['key']
            is_paid = bool(row.get('is_paid'))
            st = key_states.get(key, 'none')
            if st in ('ready', 'inflight') or key in _PREWARM_QUEUED_KEYS or key in _PREWARM_ACTIVE_COUNTS:
                if st == 'ready':
                    failed_map.pop(key, None)
                    retrying_map.pop(key, None)
                continue
            fail_meta = failed_map.get(key)
            err_code = str((fail_meta or {}).get('error_code') or '')
            if is_paid and err_code not in _SAFE_MANUAL_PAID_RETRY_ERRORS:
                skipped_paid_timeout += 1
                continue
            base_job = row.get('job_spec')
            if not isinstance(base_job, dict):
                continue
            fresh_job = dict(base_job)
            fresh_job['turn_id'] = tid
            fresh_job['attempts'] = 0
            fresh_job['defer_count'] = 0
            fresh_job['max_retries'] = 0 if is_paid else _PREWARM_FREE_MAX_RETRIES
            fresh_job['next_retry_at'] = cooldown_due
            if _push_prewarm_job_locked(fresh_job):
                failed_map.pop(key, None)
                retrying_map[key] = {
                    'attempt': 1,
                    'max_retries': fresh_job['max_retries'],
                    'next_retry_at': cooldown_due,
                    'error_code': err_code or 'manual_retry',
                }
                retried += 1
        if retried > 0:
            _ensure_prewarm_workers_locked()
            _PREWARM_QUEUE_COND.notify_all()
    if tid:
        _emit_turn_progress(tid)
    return {
        'ok': True,
        'turn_id': tid,
        'retried': retried,
        'skipped_paid_timeout': skipped_paid_timeout,
        'turn_status': get_turn_tts_status(tid),
    }


@app.route('/api/tts/prefetch', methods=['POST'])
def tts_prefetch_api():
    """接收前端整幕或局部语音列表，异步预热到内存+磁盘缓存。"""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get('items'), list):
        return jsonify({'error': 'items 必须为列表。'}), 400
    turn_id = str(payload.get('turn_id') or '').strip()
    try:
        cursor = max(0, int(payload.get('cursor', 0) or 0))
    except (TypeError, ValueError):
        cursor = 0
    replace_turn = bool(payload.get('replace_turn', False))
    seal_plan = bool(payload.get('seal_plan', False))
    scheduled = prewarm_tts_items(
        payload['items'],
        turn_id=turn_id,
        cursor=cursor,
        replace_turn=replace_turn,
        seal_plan=seal_plan,
    )
    return jsonify({
        'status': 'accepted',
        'scheduled': scheduled,
        'aimd_limit': _get_fish_aimd_limit(),
        'cooldown': _in_fish_429_cooldown(),
        'cooldown_remaining_sec': round(_fish_429_cooldown_remaining(), 1),
    }), 202


@app.route('/api/tts/turn_status', methods=['GET'])
def tts_turn_status_api():
    """只读查询指定幕（或当前活跃幕）的声韵预热进度，供幕布门禁与诊断面板使用。"""
    turn_id = str(request.args.get('turn_id') or '').strip()
    raw_cursor = request.args.get('cursor')
    cursor = None
    if raw_cursor is not None and str(raw_cursor).strip() != '':
        try:
            cursor = max(0, int(raw_cursor))
        except (TypeError, ValueError):
            cursor = 0
    return jsonify(get_turn_tts_status(turn_id, cursor=cursor))


@app.route('/api/tts/turn_cursor', methods=['POST'])
def tts_turn_cursor_api():
    """接收前端游标推进，重排预热队列并按需触发服务端 Lookahead-1 付费微预拉。"""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({'error': '请求体必须是 JSON 对象。'}), 400
    turn_id = str(payload.get('turn_id') or '').strip()
    try:
        cursor = max(0, int(payload.get('cursor', 0) or 0))
    except (TypeError, ValueError):
        return jsonify({'error': 'cursor 必须为非负整数。'}), 400
    res = update_turn_cursor(turn_id, cursor)
    hook = _TURN_CURSOR_HOOK
    if callable(hook) and turn_id:
        try:
            hook(turn_id, cursor)
        except Exception:
            pass
    status = get_turn_tts_status(turn_id, cursor=cursor)
    return jsonify({**res, 'turn_status': status})


@app.route('/api/tts/turn_retry_failed', methods=['POST'])
def tts_turn_retry_failed_api():
    """仅重拉指定幕（默认当前活跃幕）中的失败单句，不影响已就绪缓存，受 X-Voice-Client CSRF 保护。"""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({'error': '请求体必须是 JSON 对象。'}), 400
    turn_id = str(payload.get('turn_id') or '').strip()
    return jsonify(retry_failed_turn_items(turn_id))


@app.route('/api/tts/cache/clear', methods=['POST'])
def tts_cache_clear_api():
    """手动清理语音缓存（free / paid / all），返回释放统计与当前磁盘占用。"""
    payload = request.get_json(silent=True) or {}
    scope = str((payload if isinstance(payload, dict) else {}).get('scope') or 'free').strip().lower()
    if scope not in ('free', 'paid', 'all'):
        return jsonify({'error': 'scope 仅允许 free / paid / all。'}), 400
    result = clear_tts_cache(scope)
    return jsonify({'status': 'success', **result, 'disk': _disk_cache_usage_stats()})


@app.route('/api/tts/diagnostics', methods=['GET'])
def tts_diagnostics_api():
    """只读返回最近语音合成与预热诊断记录（严格零密钥脱敏，仅限本机同源访问）。"""
    try:
        limit = max(1, min(64, int(request.args.get('limit', 32))))
    except (TypeError, ValueError):
        limit = 32
    with TTS_DIAG_LOCK:
        recent = list(TTS_DIAG_RING)[-limit:]
    recent.reverse()
    with TTS_STATE_LOCK:
        cache_info = {
            'mem_entries': len(TTS_CACHE),
            'mem_bytes': TTS_CACHE_BYTES,
            'mem_paid_entries': len(TTS_CACHE_PAID_KEYS),
            'inflight_count': len(TTS_INFLIGHT),
            'live_active': _TTS_LIVE_ACTIVE,
        }
    disk_stats = _disk_cache_usage_stats()
    cache_info.update({
        'disk_free_bytes': disk_stats['free_bytes'],
        'disk_free_files': disk_stats['free_files'],
        'disk_paid_bytes': disk_stats['paid_bytes'],
        'disk_paid_files': disk_stats['paid_files'],
    })
    with _S3_FALLBACK_LOCK:
        s3_fb = sorted(_S3_FALLBACK_ACTIVE)
    active_turn = get_turn_tts_status('') if _ACTIVE_TURN_ID else None
    if isinstance(active_turn, dict):
        active_turn = {k: v for k, v in active_turn.items() if k != 'items'}
    return jsonify({
        'ok': True,
        'aimd_limit': _get_fish_aimd_limit(),
        'cooldown_remaining_sec': round(_fish_429_cooldown_remaining(), 1),
        's3_fallback_active': s3_fb,
        'cache': cache_info,
        'active_turn': active_turn,
        'recent': recent,
    })


@app.route('/api/tts', methods=['GET', 'POST'])
def tts_api():
    started = time.monotonic()
    data = _request_tts_data()
    job = None
    want_stream = bool(data.get('stream') is True)
    try:
        job = _prepare_tts_job(data)
        retake = (request.method == 'POST') and _normalize_bool(data.get('retake'), False)
        cache_only = (request.method == 'POST') and _normalize_bool(data.get('cache_only'), False)
        is_prefetch_req = (request.method == 'POST') and _normalize_bool(data.get('prefetch'), False)
        turn_id = str((data or {}).get('turn_id') or '').strip()
        model_hdr = {'X-Fish-Model': job['tts_model']}
        if retake:
            model_hdr['X-TTS-Retake'] = '1'
        diag_ctx = {
            'speaker': job.get('speaker', ''),
            'voice_kind': job.get('model_name', ''),
            'voice_id': job.get('voice_id', ''),
            'requested_model': job.get('tts_model', ''),
        }
        if job['model_name'] != 'edge' and want_stream and not cache_only and job['stream_factory'] is not None:
            return _stream_cached_tts(
                job['key'], job['stream_factory'],
                mimetype=job['audio_mime'], extra_headers=model_hdr,
                force_refresh=retake, is_paid=job['is_paid'],
                fb_meta=job.get('fb_meta'), diag_ctx=diag_ctx,
                turn_id=turn_id,
                audio_fmt=job['audio_ext'],
            )
        global _PREWARM_FREE_FISH_ACTIVE_COUNT
        claimed_free_prefetch = False
        if is_prefetch_req and not retake and not cache_only:
            if not _is_tts_cached(job['key'], is_paid=job['is_paid'], audio_fmt=job['audio_ext']):
                if _in_fish_429_cooldown():
                    raise TtsError(
                        '语音限流冷却中，后台预取已礼让。',
                        429,
                        error_code='prefetch_deferred',
                        error_stage='prefetch_cooldown',
                        retry_after=max(1.0, _fish_429_cooldown_remaining()),
                    )
                if not job['is_paid'] and job.get('model_name') == 'fish':
                    with _PREWARM_QUEUE_COND:
                        with TTS_STATE_LOCK:
                            live_active = _TTS_LIVE_ACTIVE
                        eff_limit = _effective_free_prewarm_limit_locked(live_active)
                        if _PREWARM_FREE_FISH_ACTIVE_COUNT >= eff_limit:
                            raise TtsError(
                                '免费语音预热池繁忙，后台预取已礼让。',
                                429,
                                error_code='prefetch_deferred',
                                error_stage='prefetch_free_busy',
                                retry_after=1.0,
                            )
                        _PREWARM_FREE_FISH_ACTIVE_COUNT += 1
                        claimed_free_prefetch = True
        meta_out = {}
        try:
            audio = _cached_tts(
                job['key'],
                job['producer'],
                force_refresh=retake,
                is_paid=job['is_paid'],
                stream_factory=job.get('stream_factory') if not cache_only else None,
                cache_only=cache_only,
                fb_meta=job.get('fb_meta'),
                meta_out=meta_out,
                count_as_live=not is_prefetch_req,
                turn_id=turn_id,
                audio_fmt=job['audio_ext'],
            )
        finally:
            if claimed_free_prefetch:
                with _PREWARM_QUEUE_COND:
                    _PREWARM_FREE_FISH_ACTIVE_COUNT = max(0, _PREWARM_FREE_FISH_ACTIVE_COUNT - 1)
                    _PREWARM_QUEUE_COND.notify_all()
        total_ms = (time.monotonic() - started) * 1000.0
        fb_meta = job.get('fb_meta') or {}
        eff_model = meta_out.get('effective_model') or fb_meta.get('effective_model') or job['tts_model']
        fb_applied = bool(meta_out.get('fallback_applied') or fb_meta.get('fallback_applied'))
        cache_hit = meta_out.get('cache_hit') or 'miss'
        _record_tts_diag(
            source='prefetch_client' if is_prefetch_req else 'live_buffered',
            speaker=job.get('speaker', ''),
            voice_kind=job.get('model_name', ''),
            voice_id=job.get('voice_id', ''),
            requested_model=job['tts_model'],
            effective_model=eff_model,
            fallback_applied=fb_applied,
            is_paid=job['is_paid'],
            key=job['key'],
            cache_hit=cache_hit,
            stream=False,
            ttfb_ms=total_ms,
            total_ms=total_ms,
            audio_bytes_len=len(audio),
            http_status=200,
            error_code='ok',
        )
        response = send_file(io.BytesIO(audio), mimetype=job['audio_mime'], download_name=f"tts.{job['audio_ext']}")
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Fish-Model'] = eff_model
        response.headers['X-TTS-Cache'] = cache_hit
        response.headers['X-TTS-Key'] = job['key'][:12]
        response.headers['X-TTS-TTFB-Ms'] = str(int(round(total_ms)))
        if fb_applied:
            response.headers['X-TTS-Fallback'] = '1'
        if retake:
            response.headers['X-TTS-Retake'] = '1'
        return response
    except ConfigError as exc:
        total_ms = (time.monotonic() - started) * 1000.0
        _record_tts_diag(
            source='live_stream' if want_stream else 'live_buffered',
            speaker=str((data or {}).get('speaker') or ''),
            stream=want_stream,
            total_ms=total_ms,
            http_status=503,
            error_code='config_error',
            error_stage='config',
            error_detail=str(exc),
        )
        resp = jsonify({'error': str(exc), 'error_code': 'config_error'})
        resp.headers['X-TTS-Error-Code'] = 'config_error'
        return resp, 503
    except TtsError as exc:
        total_ms = (time.monotonic() - started) * 1000.0
        fb_meta = (job or {}).get('fb_meta') or {}
        _record_tts_diag(
            source='live_stream' if want_stream else 'live_buffered',
            speaker=(job or {}).get('speaker') or str((data or {}).get('speaker') or ''),
            voice_kind=(job or {}).get('model_name') or '',
            voice_id=(job or {}).get('voice_id') or '',
            requested_model=(job or {}).get('tts_model') or str((data or {}).get('tts_model') or ''),
            effective_model=fb_meta.get('effective_model') or (job or {}).get('tts_model') or '',
            fallback_applied=bool(fb_meta.get('fallback_applied')),
            is_paid=bool((job or {}).get('is_paid')),
            key=(job or {}).get('key') or '',
            cache_hit='miss',
            stream=want_stream,
            total_ms=total_ms,
            http_status=exc.status,
            upstream_status=exc.upstream_status,
            error_code=exc.error_code,
            error_stage=exc.error_stage,
            error_detail=exc.error_detail or str(exc),
        )
        body = {'error': str(exc), 'error_code': exc.error_code}
        if exc.upstream_status is not None:
            body['upstream_status'] = exc.upstream_status
        if exc.retry_after is not None:
            body['retry_after'] = int(round(exc.retry_after))
        resp = jsonify(body)
        resp.headers['X-TTS-Error-Code'] = exc.error_code
        if exc.retry_after is not None:
            resp.headers['Retry-After'] = str(max(1, int(round(exc.retry_after))))
        return resp, exc.status



PREFERRED_BROWSER = "yujianc"  # 默认浏览器：雨见c (com.yjllq.chrome.beta)


def open_browser():
    import os
    import sys
    url = 'http://127.0.0.1:5000'
    try:
        if sys.platform == 'win32' or os.name == 'nt' or not os.path.exists('/system/bin/am'):
            webbrowser.open(url)
            return

        if PREFERRED_BROWSER == "default":
            webbrowser.open(url)
        else:
            pkg_map = {
                "chrome": "com.android.chrome",
                "edge": "com.microsoft.emmx",
                "via": "mark.via",
                "firefox": "org.mozilla.firefox",
                "alook": "alook.browser",
                "yujianc": "com.yjllq.chrome.beta"  # 雨见c
            }

            if PREFERRED_BROWSER == "chooser":
                os.system(f'am start -a android.intent.action.VIEW -d "{url}" --activity-clear-task')
            else:
                pkg = pkg_map.get(PREFERRED_BROWSER.lower())
                if pkg:
                    print(f"\n[系统] 正在底层强制唤醒外部浏览器: {PREFERRED_BROWSER}...")
                    res = os.system(f'am start -a android.intent.action.VIEW -d "{url}" -p {pkg}')
                    if res != 0:
                        print(f"\n[!] 唤醒指令可能受限 (返回码: {res})。但已剥离内置浏览器兜底！")
                else:
                    webbrowser.open(url)
    except Exception as e:
        print(f"⚠️ 自动打开浏览器发生异常: {e}")


def _ensure_audio_dirs():
    """启动时自动创建本地音频目录与 .nomedia（防止安卓系统音乐 App 扫描游戏音频）。"""
    audio_root = Path(BASE_DIR) / 'txt文件' / 'audio'
    try:
        (audio_root / 'ambient').mkdir(parents=True, exist_ok=True)
        greetings_root = audio_root / 'greetings'
        greetings_root.mkdir(parents=True, exist_ok=True)
        for role in VOICED_HEROINES:
            (greetings_root / role).mkdir(parents=True, exist_ok=True)
        nomedia = audio_root / '.nomedia'
        if not nomedia.exists():
            nomedia.write_text('', encoding='utf-8')
    except OSError:
        pass


if __name__ == '__main__':
    try:
        _initialize_config()
    except (ConfigError, OSError) as exc:
        print(f'配置加载异常，原文件已保留：{exc}')
    _ensure_audio_dirs()
    _cleanup_temp_audio()
    print("=======================================")
    print("🚀 双引擎语音中控已启动（Fish Audio旁白/人物，Edge可选回退）")
    print(f"🎙️ Fish 免费旁白模型: {FISH_FREE_TTS_MODEL}")
    print("👉 游戏端访问: http://127.0.0.1:5000")
    print("⚙️ 管理端访问: http://127.0.0.1:5000/admin?v=pro")
    print("=======================================")

    Timer(1.5, open_browser).start()
    app.run(host='127.0.0.1', port=5000, threaded=True)
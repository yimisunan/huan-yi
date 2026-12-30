"""Versioned save storage: pure JSON single-source-of-truth + one-way .txt export.

Authoritative files inside 存档/:
  - 存档/save_state.json   : Schema v4 structured machine state (panels, presence, micro,
                             scoped/domain-tagged buffs [host/actors/zones], just_expired_buffs,
                             counters, mechanics, intimate, vigilance, tasks, items, shop,
                             intel, director, npc_mind, lifecycle, runtime).
  - 存档/memory_store.json : Schema v3 three-track structured memory store (permanent anchors
                             with topic_key/keywords/superseding, scene-scoped rolling episodes
                             with authoritative known_by, bounded epoch chronicle, pending buffer).
  - 存档/近期演播.json      : rolling latest N accepted interaction segments + playback state.

One-way rendered read-only views (exported for human inspection only; never reverse-parsed):
  - 存档/全局记忆库.txt
  - 存档/徐志北道具图鉴.txt
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

SAVE_SCHEMA_VERSION = 5
MEMORY_SCHEMA_VERSION = 4
PHONE_SCHEMA_VERSION = 1
ITEM_BUDGET_MAX_LEVEL = 20  # 道具恢复额度扩容档位上限（与 story_progression.ITEM_BUDGET_MAX_LEVEL 一致）


class IncompatibleSaveVersionError(ValueError):
    """Raised when a stored state or memory schema cannot be read safely."""


SAVE_STATE_PATH = '存档/save_state.json'
MEMORY_STORE_PATH = '存档/memory_store.json'
MEMORY_LAYERS_PATH = MEMORY_STORE_PATH
LEGACY_MEMORY_LAYERS_PATH = '存档/四层记忆.json'
RECENT_PLAYBACK_PATH = '存档/近期演播.json'
PHONE_STORE_PATH = '存档/phone_store.json'
RENDERED_MEMORY_PATH = '存档/全局记忆库.txt'
RENDERED_ITEMS_PATH = '存档/徐志北道具图鉴.txt'


def default_phone_store(save_epoch=''):
    return {
        'version': PHONE_SCHEMA_VERSION,
        'save_epoch': str(save_epoch or ''),
        'threads': {},
        'pending_bridge': [],
        'sent_in_gap': 0,
        'pending_sends': 0,
        'pending_send_locks': [],
        'gap_anchor_id': '',
        'meetup_gap_anchor_id': '',
        'synced_seg_ids': [],
        'pending_mute_flip_adr': False,
        'seized_notices': [],
        'updated_at': 0,
    }

MAX_RECENT_SEGMENTS = 16
MAX_DELIVERED_ITEMS = 40
MAX_HISTORY_ITEMS = 50
MAX_ACTIVE_ANCHORS = 60
MAX_RESOLVED_ANCHORS = 40
MAX_HOT_EPISODES = 24
ARCHIVE_BATCH_EPISODES = 8
HARD_MAX_EPISODES = 32
MAX_CHRONICLE_CHAPTERS = 16
MAX_ERAS = 8
ERA_ARCHIVE_BATCH = 4
HARD_MAX_CHRONICLE = 20
PENDING_FLUSH_MAX_FACTS = 4
PENDING_FLUSH_MAX_CHARS = 360
MAX_ANCHOR_KEYWORDS = 6
ANCHOR_KINDS = ('promise', 'milestone', 'secret', 'clue', 'relationship')
BUFF_DOMAINS = ('sensual', 'physiology', 'medical', 'stealth', 'proxy', 'mental')
BUFF_DOMAIN_LABELS = {
    'sensual': '官能',
    'physiology': '生理',
    'medical': '医疗',
    'stealth': '潜行',
    'proxy': '代行',
    'mental': '心神',
}
BUFF_SCOPES = ('actor', 'host', 'zone')
BUFF_DECAY_MODES = ('global_turn', 'presence_or_clock', 'overnight_decay')
BUFF_TIERS = ('L1', 'L2', 'L3')
MAX_EXPIRED_BUFF_NOTICES = 16
PROLOGUE_MARKER = '【系统隐藏标记：以上为新游戏序幕锚点，剧情从此刻正式开始计算】'
_K01_SECRET_RE = re.compile(r'遗嘱|唯一合法继承人|唯一继承人|千亿家产(?:唯一|全归|归志北)|徐家继承权全归')

HEROINES = ('沈知韫', '苏婉青', '徐念薇')
ACTORS = ('徐志北', '沈知韫', '苏婉青', '徐念薇', '徐承邺')
PRESENCE_ORDER = ('沈知韫', '徐念薇', '苏婉青', '徐志北')
VIGILANCE_TARGETS = ('沈知韫', '苏婉青', '徐念薇', '徐志北')
MICRO_STATES = ('momentary_ease', 'residual_tension', 'confusion_debt')  # Active short-lived psychological aftershock flags synced with npc_mind & lifecycle.micro.

# Single-source tier constants shared across Stage 1/2 compiler, injection_core, voice_director & UI export.
ACUTE_SHAME_ACTIVE = 45
ACUTE_SHAME_PEAK = 50
DEPRAVITY_NEAR_LOCK_MARGIN = 8
DESIRE_TIERS = {
    'subtle': 20,
    'mild': 30,
    'warm': 50,
    'plateau': 60,
    'high': 70,
    'critical': 80,
    'peak_voice': 90,
    'max': 100,
}
ATTR_TIER_THRESHOLDS = {
    'acute_shame_active': ACUTE_SHAME_ACTIVE,
    'acute_shame_peak': ACUTE_SHAME_PEAK,
    'depravity_near_lock_margin': DEPRAVITY_NEAR_LOCK_MARGIN,
    'desire': DESIRE_TIERS,
}
_BUFF_WASHABLE_RE = re.compile(r'秘油|温流|精油|凝胶|药膏|涂抹|外敷|润肤|护手|冷萃|芦荟|退红')
LEGACY_HOST_SKILL_MAP = {
    'biz_radar': 'biz_mastery',
    'biz_leverage_plus': 'biz_mastery',
}


def normalize_host_skills(skills):
    """Migrate legacy host skill IDs (e.g. biz_radar/biz_leverage_plus -> biz_mastery) and deduplicate."""
    if not isinstance(skills, (list, tuple, set)):
        return []
    out = []
    seen = set()
    for raw in skills:
        if not isinstance(raw, str):
            continue
        sid = raw.strip()
        if not sid:
            continue
        sid = LEGACY_HOST_SKILL_MAP.get(sid, sid)
        if sid not in seen:
            seen.add(sid)
            out.append(sid)
    return out
DEFAULT_PRESENCE = {
    '沈知韫': ('徐家主宅', '常住'),
    '徐念薇': ('大学', '工作日在大学'),
    '苏婉青': ('市中心顶层公寓', '常住'),
    '徐志北': ('徐家主宅', '常住'),
}
MEMORY_LAYER_HEADERS = (
    ('L1', '▲ 第一层：【即时运存区】'),
    ('L2', '▲ 第二层：【回想运存区】'),
    ('L3', '▲ 第三层：【近期事实缓存区】'),
    ('L4', '▲ 第四层：【深渊纪元浓缩区】'),
)
_LABEL_RE = re.compile(r'^【(\d+)(?:-(\d+))?】')
_PROLOGUE_LINE_RE = re.compile(r'(?m)^\s*【系统隐藏标记：[^\n]*】\s*$')
# Single source of truth for unambiguous person-referring aliases (shared by scene_chat.references & memory retrieval).
# Avoid bare single-char '姐'/'妈'/'哥' to prevent false positives like '小姐'/'大妈'/'帅哥'; use natural compounds.
PERSON_REFERENCE_ALIASES = {
    '沈知韫': (
        '沈知韫', '知韫', '母亲', '妈妈', '我妈', '咱妈', '你妈', '他妈',
        '找妈', '跟妈', '给妈', '向妈', '叫妈', '喊妈', '妈那边', '妈那里', '妈在',
        '妈睡', '妈回来', '妈今天', '妈刚才', '夫人', '董事长', '沈董', '沈总', '婆婆',
    ),
    '徐念薇': (
        '徐念薇', '念薇', '小薇', '二姐', '姐姐', '我姐', '咱姐', '你姐',
        '找姐', '跟姐', '给姐', '姐那边', '姐那里', '姐回来', '姐在', '二小姐', '徐小姐', '画室',
    ),
    '苏婉青': (
        '苏婉青', '婉青', '嫂子', '嫂嫂', '大嫂', '表嫂', '少奶奶', '苏女士', '大房', '顶层公寓',
    ),
    '徐承邺': (
        '徐承邺', '承邺', '大哥', '哥哥', '我哥', '咱哥', '你哥', '他哥',
        '找哥', '跟哥', '哥那边', '哥那里', '哥打来', '哥回来', '哥在', '长兄', '徐总', '大少爷', '养兄', '老公', '丈夫',
    ),
    '徐志北': ('徐志北', '志北', '小叔', '小少爷'),
}
_ENTITY_ALIAS_MAP = {
    '沈知韫': (*PERSON_REFERENCE_ALIASES['沈知韫'], '妈'),
    '徐念薇': (*PERSON_REFERENCE_ALIASES['徐念薇'], '画室', '画展', '美院', '工作室'),
    '苏婉青': (*PERSON_REFERENCE_ALIASES['苏婉青'], '公寓', '顶层公寓'),
    '徐承邺': (*PERSON_REFERENCE_ALIASES['徐承邺'], '外地', '查岗', '监视'),
    '徐志北': PERSON_REFERENCE_ALIASES['徐志北'],
}


def _sha256_bytes(data):
    if data is None:
        return ''
    if isinstance(data, str):
        data = data.encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + '\n').encode('utf-8')


def _atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('.' + path.name + '.ss-tmp-' + uuid.uuid4().hex)
    try:
        with tmp.open('xb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def default_director():
    return {
        'calm_streak': 0,
        'global_cooldown': 0,
        'turns_since_beat': 99,
        'scene_location': '',
        'scene_turns': 0,
        'clock_tick_acc': 0,
        'sensual_drought': 0,
        'heroine_cd': 0,
        'last_time_slot': '',
        'event_cooldowns': {},
        'consumed_once': [],
        'pending_seeds': [],
        'keepsake_return_seeds': {},
        'active_threads': [],
        'next_thread_seq': 1,
        'offstage_clocks': {},
        'recent_channels': [],
        'recent_motifs': [],
    }


NPC_MIND_TARGETS = ('沈知韫', '苏婉青', '徐念薇', '徐承邺')


# Only locally verified subjects and their source rounds survive normalization.
RELATION_TOPICS = ('约定', '传话', '画稿', '报价', '午餐', '私事', '空间', '接触', '玩家暂停')


def normalize_relations(raw):
    if not isinstance(raw, dict):
        return {}
    result = {}
    for key in ('pending', 'shared'):
        group = raw.get(key)
        if isinstance(group, dict):
            valid = {topic: n for topic, n in group.items()
                     if topic in RELATION_TOPICS and type(n) is int and n > 0}
            if valid:
                result[key] = valid
    return result


def su_cover_confirmed(intel):
    return (intel or {}).get('su_defection_confirmed') is True


def room_actors(intimate, cast):
    known = intimate.get('present_actors') or intimate.get('room_confirmed')
    ordered_cast = list(dict.fromkeys(cast or ()))
    if not known:
        return ordered_cast
    present_set = set(intimate.get('present_actors') or ())
    return [h for h in ordered_cast if h in present_set]


def resolve_device_remote_cast(state, presence, player_location, dev, *, same_room=False):
    """Canonical SSOT for which characters a deployed video/audio device can observe (shared by Phone UI & Mainline)."""
    if not isinstance(dev, dict) or not device_channel(dev):
        return []
    d_loc = str(dev.get('location') or '').strip()
    if not d_loc:
        return []
    st = state if isinstance(state, dict) else {}
    pres = presence if isinstance(presence, dict) else (st.get('presence') or {})
    intl = st.get('intimate') if isinstance(st.get('intimate'), dict) else {}
    vig_loc = effective_npc_location(st, '徐承邺')
    if d_loc == player_location:
        cast_at_player = [
            h for h in HEROINES
            if str((pres.get(h) or {}).get('location') or '') == player_location
        ]
        if vig_loc == player_location:
            cast_at_player.append('徐承邺')
        room_here = set(room_actors(intl, cast_at_player))
        if same_room:
            return [h for h in cast_at_player if h in room_here]
        out = [
            h for h in HEROINES
            if str((pres.get(h) or {}).get('location') or '') == d_loc and h not in room_here
        ]
        if vig_loc == d_loc and '徐承邺' not in room_here:
            out.append('徐承邺')
        return out
    out = [
        h for h in HEROINES
        if str((pres.get(h) or {}).get('location') or '') == d_loc
    ]
    if vig_loc == d_loc:
        out.append('徐承邺')
    return out


def effective_npc_location(state, who):
    """Canonical location lookup across heroines, host, and Xu Chengye (without mutating DEFAULT_PRESENCE)."""
    st = state if isinstance(state, dict) else {}
    name = str(who or '').strip()
    if not name:
        return ''
    if name == '徐承邺':
        vig = st.get('vigilance') if isinstance(st.get('vigilance'), dict) else {}
        raw_pos = str(vig.get('位置') or vig.get('position') or vig.get('location') or '外地').strip()
        if not raw_pos:
            return '外地'
        return '徐家主宅' if raw_pos == '徐家住宅' else raw_pos
    pres = st.get('presence') if isinstance(st.get('presence'), dict) else {}
    info = pres.get(name) if isinstance(pres.get(name), dict) else {}
    loc = str(info.get('location') or '').strip()
    return '徐家主宅' if loc == '徐家住宅' else loc


def default_npc_mind():
    mind = {
        '沈知韫': {
            'mood': '',
            'mood_ttl': 0,
            'preoccupation': '临近股东会终审，一边压制承邺激进扩张、稳住集团，一边以物质周全打发小儿子',
            'impressions': [],
            'aff_delta_last': 0,
            'resentment': 0,
            'last_shift_kind': '',
            'relations': {},
        },
        '苏婉青': {
            'mood': '',
            'mood_ttl': 0,
            'preoccupation': '独守冷清顶层公寓，按日历准备回主宅请安礼数，盘算如何两头应付婆婆与承邺',
            'impressions': [],
            'aff_delta_last': 0,
            'resentment': 0,
            'last_shift_kind': '',
            'relations': {},
        },
        '徐念薇': {
            'mood': '',
            'mood_ttl': 0,
            'preoccupation': '专注赶制秋季美院联展画稿，刻意避开主宅餐桌的虚伪客套与徐家权争，对同住屋檐下的家人保持干净疏离',
            'impressions': [],
            'aff_delta_last': 0,
            'resentment': 0,
            'last_shift_kind': '',
            'relations': {},
        },
        '徐承邺': {
            'mood': '',
            'mood_ttl': 0,
            'preoccupation': '在外高调资本围剿徐氏核心产业，急于用真战绩向沈知韫证明自己理应堂堂正正接权',
            'impressions': [],
            'aff_delta_last': 0,
            'resentment': 0,
            'last_shift_kind': '',
            'relations': {},
        },
    }
    for _h in HEROINES:
        mind[_h]['aff_hist'] = []
        mind[_h]['recover_left'] = 0
    return mind


PRIVACY_LEVELS = ('open_public', 'semi_open', 'thin_wall', 'under_cover', 'locked_private')
PRIVACY_LABELS = {
    'open_public': '公共开放',
    'semi_open': '虚掩半开放',
    'thin_wall': '隔墙有人',
    'under_cover': '同席暗触',
    'locked_private': '反锁私密',
}
ATTIRE_STATES = ('neat', 'disheveled', 'half_undressed', 'nude', 'wet', 'torn')
ATTIRE_LABELS = {
    'neat': '整洁',
    'disheveled': '凌乱滑落',
    'half_undressed': '半褪暴露',
    'nude': '褪尽裸露',
    'wet': '潮湿贴肤',
    'torn': '破损撕裂',
}
INTER_HEROINE_PAIRS = (
    '沈知韫->苏婉青', '沈知韫->徐念薇',
    '苏婉青->沈知韫', '苏婉青->徐念薇',
    '徐念薇->沈知韫', '徐念薇->苏婉青',
)
INTER_HEROINE_LABELS = {
    0: '无觉察',
    1: '疑心端倪',
    2: '撞破掌握',
    3: '默契共谋',
}
BODY_ZONES = ('oral', 'hand', 'chest', 'foot', 'core')
BODY_ZONE_LABELS = {
    'oral': '口舌',
    'hand': '纤手',
    'chest': '胸乳',
    'foot': '玉足',
    'core': '深处',
}
HEROINE_SIGNATURE_ZONES = {
    '沈知韫': 'foot',
    '苏婉青': 'chest',
    '徐念薇': 'hand',
}
KEEPSAKE_KINDS = ('panties', 'stockings', 'bra', 'nightwear', 'accessory')
KEEPSAKE_KIND_LABELS = {
    'panties': '贴身内裤',
    'stockings': '丝袜长袜',
    'bra': '贴身内衣',
    'nightwear': '睡裙家居',
    'accessory': '私密贴物',
}
KEEPSAKE_METHODS = ('stolen', 'taken_intimate', 'gifted')
KEEPSAKE_METHOD_LABELS = {
    'stolen': '暗中偷藏',
    'taken_intimate': '亲密留存',
    'gifted': '亲手交出',
}
KEEPSAKE_CONDITIONS = ('fresh_warm', 'stained_damp', 'faded')
KEEPSAKE_CONDITION_LABELS = {
    'fresh_warm': '尚带体温余香',
    'stained_damp': '沾有微潮水痕',
    'faded': '余香渐淡',
}
KEEPSAKE_ACTIONS = ('sniff_play', 'confront', 'use_intimate', 'return_secret')
KEEPSAKE_ACTION_LABELS = {
    'sniff_play': '私下嗅闻把玩',
    'confront': '当面出示试探',
    'use_intimate': '亲密穿戴复用',
    'return_secret': '悄悄放回原处',
}
KEEPSAKE_ACTIVE_LIMIT = 24

_CANONICAL_TRACE_KINDS = frozenset({
    '吻痕', '红痕', '指印', '咬痕', '勒痕',
    '精液残痕', '湿润水痕', '汗息', '潮红', '腿软潮红',
    '衣领凌乱', '衣衫凌乱', '衣着凌乱', '发丝凌乱', '头发凌乱',
    '妆容微乱', '裙摆凌乱', '极敏余韵', '香气混杂', '体液残留', '水痕',
})
_TRACE_NORM_RULES = (
    (re.compile(r'精液|白浊|白液|浊液|残精|精斑'), '精液残痕'),
    (re.compile(r'体液残|残液'), '体液残留'),
    (re.compile(r'湿润|水痕|湿痕|花液|蜜液|濡湿|水渍|泥泞|爱液'), '湿润水痕'),
    (re.compile(r'吻痕|吻印|草莓印|唇印|吮痕'), '吻痕'),
    (re.compile(r'咬痕|牙印|齿痕|齿印'), '咬痕'),
    (re.compile(r'指印|捏痕|掐痕|握痕|掌印'), '指印'),
    (re.compile(r'勒痕|缚痕|绳痕'), '勒痕'),
    (re.compile(r'红痕|红印|淤红|泛红印'), '红痕'),
    (re.compile(r'(?:发丝|头发|长发|鬓发|马尾).{0,4}(?:乱|散|歪|湿)'), '发丝凌乱'),
    (re.compile(r'(?:妆|口红|唇釉|唇妆|眼妆).{0,4}(?:乱|花|晕|蹭|淡)'), '妆容微乱'),
    (re.compile(r'(?:裙摆|裙角|裙子).{0,4}(?:乱|皱|歪|掀)'), '裙摆凌乱'),
    (re.compile(r'(?:衣领|领口|领子|衣襟|衬衫|肩带|衣衫|衣着|衣服).{0,4}(?:乱|皱|歪|松|滑|敞|解)'), '衣领凌乱'),
    (re.compile(r'汗息|汗渍|汗液|薄汗|香汗|微汗|sweat', re.I), '汗息'),
    (re.compile(r'极敏|高敏余韵|余韵未平'), '极敏余韵'),
    (re.compile(r'腿软|发软|瘫软'), '腿软潮红'),
    (re.compile(r'潮红|绯红|红晕|酡红'), '潮红'),
    (re.compile(r'香气|体香|香水|气味|气息|余香|混杂'), '香气混杂'),
)


def normalize_trace_kind(kind, desc=''):
    """Normalize freeform trace kind into canonical vocabulary aligned with cleanup sets."""
    raw_k = str(kind or '').strip()[:24]
    if not raw_k:
        return ''
    if raw_k in _CANONICAL_TRACE_KINDS:
        return raw_k
    probe = raw_k
    for rx, canon in _TRACE_NORM_RULES:
        if rx.search(probe):
            return canon
    if desc:
        probe_d = str(desc or '').strip()[:80]
        for rx, canon in _TRACE_NORM_RULES:
            if rx.search(probe_d):
                return canon
    return raw_k

WARDROBE_SLOTS = (
    'head_face', 'neck', 'outer', 'bra', 'panties', 'waist_hand', 'legs', 'feet',
)
WARDROBE_SLOT_LABELS = {
    'head_face': '头面饰',
    'neck': '颈项',
    'outer': '外装',
    'bra': '上贴',
    'panties': '下贴',
    'waist_hand': '腰腕',
    'legs': '腿袜',
    'feet': '鞋履',
}
WARDROBE_LAYERS = ('outer', 'under', 'accessory')
WARDROBE_SLOT_STATES = ('intact', 'displaced', 'removed', 'torn')
WARDROBE_SLOT_STATE_LABELS = {
    'intact': '整洁',
    'displaced': '微乱',
    'removed': '已褪',
    'torn': '撕裂',
}
WARDROBE_TRAITS = (
    'sheer', 'open_crotch', 'tight_fit', 'blindfold',
    'hood_muffle', 'collar_leash', 'high_heel', 'garter', 'fragile',
)
WARDROBE_TRAIT_LABELS = {
    'sheer': '半透',
    'open_crotch': '开档',
    'tight_fit': '紧身',
    'blindfold': '盲视',
    'hood_muffle': '闷哑头套',
    'collar_leash': '项圈牵引',
    'high_heel': '高跟',
    'garter': '吊带',
    'fragile': '易撕',
}
WARDROBE_BOLDNESS_LABELS = {
    1: '日常端庄',
    2: '暧昧贴身',
    3: '情趣暴露',
    4: '支配拘束',
}
_WARDROBE_SLOT_DEFAULT_LAYER = {
    'head_face': 'accessory',
    'neck': 'accessory',
    'outer': 'outer',
    'bra': 'under',
    'panties': 'under',
    'waist_hand': 'accessory',
    'legs': 'under',
    'feet': 'accessory',
}
_WARDROBE_SLOT_DEFAULT_ZONE = {
    'head_face': 'oral',
    'neck': 'oral',
    'outer': 'chest',
    'bra': 'chest',
    'panties': 'core',
    'waist_hand': 'hand',
    'legs': 'foot',
    'feet': 'foot',
}


def default_wardrobe_heroine():
    return {
        'owned': [],
        'equipped': {slot: '' for slot in WARDROBE_SLOTS},
        'slot_state': {slot: 'intact' for slot in WARDROBE_SLOTS},
        'retired': [],
    }


def sync_attire_and_wardrobe(state, heroine, *, direction='from_attire', deep_or_heavy=False, explicit_restore=True):
    """Single-source bidirectional sync between `intimate.attire[heroine]` and 8-slot `intimate.wardrobe[heroine]`."""
    if not isinstance(state, dict) or heroine not in HEROINES:
        return
    intl = state.setdefault('intimate', default_intimate())
    att = intl.setdefault('attire', {}).setdefault(heroine, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
    wmap = intl.setdefault('wardrobe', {h: default_wardrobe_heroine() for h in HEROINES})
    wbox = wmap.setdefault(heroine, default_wardrobe_heroine())
    eq_map = wbox.setdefault('equipped', {s: '' for s in WARDROBE_SLOTS})
    st_map = wbox.setdefault('slot_state', {s: 'intact' for s in WARDROBE_SLOTS})

    if direction == 'from_attire':
        att_st = str(att.get('state') or 'neat')
        if att_st == 'neat':
            if explicit_restore:
                for s in WARDROBE_SLOTS:
                    if not eq_map.get(s):
                        continue
                    cur_s = st_map.get(s)
                    if cur_s == 'displaced' or (cur_s == 'removed' and s in ('outer', 'bra', 'panties')):
                        st_map[s] = 'intact'
        elif att_st == 'nude':
            for s in ('outer', 'bra', 'panties'):
                st_map[s] = 'removed'
        elif att_st == 'half_undressed':
            st_map['outer'] = 'removed'
            if deep_or_heavy:
                for s in ('bra', 'panties'):
                    if st_map.get(s) == 'intact':
                        st_map[s] = 'displaced'
        elif att_st == 'disheveled':
            if st_map.get('outer') == 'intact':
                st_map['outer'] = 'displaced'
        return

    # direction == 'from_wardrobe': reconcile coarse attire.state after equip/unequip
    att_st = str(att.get('state') or 'neat')
    outer_on = bool(eq_map.get('outer')) and st_map.get('outer') == 'intact'
    inner_on = any(bool(eq_map.get(s)) and st_map.get(s) == 'intact' for s in ('bra', 'panties'))
    if outer_on and att_st in ('nude', 'half_undressed', 'disheveled'):
        att['state'] = 'neat'
        if str(att.get('outfit') or '') in ('赤裸', '裸体', '未着寸缕'):
            att['outfit'] = 'default'
    elif inner_on and att_st == 'nude':
        att['state'] = 'half_undressed'
        if str(att.get('outfit') or '') in ('赤裸', '裸体', '未着寸缕'):
            att['outfit'] = 'default'


def default_wardrobe():
    return {name: default_wardrobe_heroine() for name in HEROINES}


def normalize_wardrobe_meta(raw):
    if not isinstance(raw, dict):
        return None
    slot = str(raw.get('slot') or '').strip().lower()
    if slot not in WARDROBE_SLOTS:
        return None
    raw_occ = raw.get('occupies')
    occupies = []
    if isinstance(raw_occ, (list, tuple)):
        for s in raw_occ:
            sv = str(s or '').strip().lower()
            if sv in WARDROBE_SLOTS and sv not in occupies:
                occupies.append(sv)
    if slot not in occupies:
        occupies.insert(0, slot)
    layer = str(raw.get('layer') or '').strip().lower()
    if layer not in WARDROBE_LAYERS:
        layer = _WARDROBE_SLOT_DEFAULT_LAYER.get(slot, 'outer')
    boldness = max(1, min(4, _parse_int(raw.get('boldness'), 2)))
    concealable_raw = raw.get('concealable')
    if type(concealable_raw) is bool:
        concealable = concealable_raw
    else:
        concealable = layer == 'under'
    linked_zone = str(raw.get('linked_zone') or '').strip().lower()
    if linked_zone not in BODY_ZONES:
        linked_zone = _WARDROBE_SLOT_DEFAULT_ZONE.get(slot, 'chest')
    raw_traits = raw.get('traits')
    traits = []
    if isinstance(raw_traits, (list, tuple)):
        for t in raw_traits:
            tv = str(t or '').strip().lower()
            if tv in WARDROBE_TRAITS and tv not in traits:
                traits.append(tv)
    traits = traits[:4]
    raw_tags = raw.get('sensory_tags')
    sensory_tags = []
    if isinstance(raw_tags, (list, tuple)):
        for tag in raw_tags:
            s_tag = re.sub(r'[\r\n]+', ' ', str(tag or '')).strip()[:16]
            if s_tag and s_tag not in sensory_tags:
                sensory_tags.append(s_tag)
    elif isinstance(raw_tags, str) and raw_tags.strip():
        for tag in re.split(r'[、,，/|｜]+', raw_tags):
            s_tag = tag.strip()[:16]
            if s_tag and s_tag not in sensory_tags:
                sensory_tags.append(s_tag)
    sensory_tags = sensory_tags[:4]
    public_raw = raw.get('public_ok')
    if type(public_raw) is bool:
        public_ok = public_raw
    else:
        public_ok = (boldness <= 1) or (layer == 'under' and concealable)
    wear_hint = re.sub(r'[\r\n]+', ' ', str(raw.get('wear_prompt_hint') or '')).strip()[:80]
    return {
        'slot': slot,
        'occupies': occupies,
        'layer': layer,
        'boldness': boldness,
        'concealable': concealable,
        'linked_zone': linked_zone,
        'traits': traits,
        'sensory_tags': sensory_tags,
        'public_ok': public_ok,
        'wear_prompt_hint': wear_hint,
    }


def infer_wardrobe_meta(item_or_name, desc=''):
    """Infer structured 8-slot wardrobe metadata from an item dict or name/desc; returns None if non-wearable."""
    if isinstance(item_or_name, dict):
        explicit = normalize_wardrobe_meta(item_or_name.get('wardrobe'))
        if explicit:
            return explicit
        if item_or_name.get('catalog_id'):
            return None
        name = str(item_or_name.get('name') or '').strip()
        desc_text = str(item_or_name.get('desc') or desc or '').strip()
    else:
        name = str(item_or_name or '').strip()
        desc_text = str(desc or '').strip()
    if not name:
        return None
    text = f'{name} {desc_text}'
    # Exclude clear non-clothing props unless explicitly carrying clothing nouns
    if re.search(r'(香氛|香薰|香水|口红|咖啡|手办|相机|监听|针孔|录音|药|补剂|饮料|红酒|茶|鲜花|捧花|零食|蛋糕|手账|钢笔|画笔|印章|傀儡)', name) and not re.search(r'(丝袜|睡裙|睡衣|内衣|内裤|高跟|项圈|眼罩|头套|套装|裙|袜|鞋|手套|束腰|颈环|颈链|颈带|项链|锁骨链|腕链|手链|手镯|脚链|踝链|耳环|耳坠|发簪|发夹)', name):
        return None
    slot = ''
    occupies = []
    layer = ''
    boldness = 1
    traits = []
    sensory = []
    linked_zone = ''
    if re.search(r'(头套|面罩|呼吸罩|拘束罩)', text):
        slot = 'head_face'
        layer = 'accessory'
        boldness = 4
        traits = ['blindfold', 'hood_muffle', 'collar_leash']
        sensory = ['软皮裹覆', '闷热潮气', '视线剥夺']
        linked_zone = 'oral'
    elif re.search(r'(眼罩|面纱|发饰|发箍|兔耳|发卡|发夹|发簪|发带|头花|耳环|耳坠|耳钉|耳饰|眼镜)', text):
        slot = 'head_face'
        layer = 'accessory'
        if re.search(r'(眼罩|盲感)', text):
            boldness = 3
            traits = ['blindfold']
            sensory = ['丝绒遮目', '听觉放大']
        else:
            boldness = 1
            sensory = ['细腻点缀', '垂落微晃']
        linked_zone = 'oral'
    elif re.search(r'(项圈|颈环|颈链|颈带|颈饰|锁骨链|脖链|choker|丝巾|围巾|领结|项链|吊坠)', text, re.IGNORECASE):
        slot = 'neck'
        layer = 'accessory'
        if re.search(r'(项圈|颈环|choker|狗环|锁扣)', text, re.IGNORECASE):
            boldness = 3 if re.search(r'(牵引|链|锁|支配|皮)', text) else 2
            traits = ['collar_leash']
            sensory = ['贴颈微勒', '锁骨凉意']
        else:
            boldness = 1
            sensory = ['贴肤微凉', '锁骨映衬']
        linked_zone = 'oral'
    elif re.search(r'(兔女郎|情趣套装|女仆装|连体情趣|连体衣|渔网连体|情趣制服|比基尼|死库水)', text):
        slot = 'outer'
        occupies = ['outer', 'bra', 'panties']
        layer = 'outer'
        boldness = 3
        traits = ['tight_fit']
        if re.search(r'(开档|开裆|镂空)', text):
            traits.append('open_crotch')
        if re.search(r'(半透|薄纱|蕾丝|渔网)', text):
            traits.append('sheer')
        sensory = ['贴肤紧绷', '勾勒曲线', '裸露反差']
        linked_zone = 'chest'
    elif re.search(r'(丝袜|黑丝|白丝|渔网袜|过膝袜|连裤袜|长筒袜|腿环)', text):
        slot = 'legs'
        layer = 'under'
        boldness = 2
        traits = ['sheer', 'tight_fit']
        if re.search(r'(吊带|袜带)', text):
            traits.append('garter')
        if re.search(r'(开档|开裆)', text):
            traits.append('open_crotch')
            boldness = 3
        sensory = ['微凉丝滑', '紧贴腿线', '触感放大']
        linked_zone = 'foot'
    elif re.search(r'(内裤|底裤|丁字裤|三角裤|蕾丝裤)', text):
        slot = 'panties'
        layer = 'under'
        boldness = 3 if re.search(r'(开档|开裆|丁字|情趣|透明|系带)', text) else 2
        traits = ['sheer']
        if re.search(r'(开档|开裆)', text):
            traits.append('open_crotch')
        sensory = ['轻薄贴肤', '蕾丝边缘', '私密暗涌']
        linked_zone = 'core'
    elif re.search(r'(文胸|胸罩|内衣|抹胸|吊带胸衣|bra)', text):
        slot = 'bra'
        layer = 'under'
        boldness = 3 if re.search(r'(半杯|镂空|情趣|透明|蕾丝开)', text) else 2
        traits = ['sheer', 'tight_fit']
        sensory = ['蕾丝贴胸', '承托勒感', '微露沟壑']
        linked_zone = 'chest'
    elif re.search(r'(高跟|红底鞋|漆皮鞋|凉鞋|玛丽珍|短靴|长靴|舞鞋|拖鞋|单鞋|平底鞋|脚链|脚环|踝链)', text):
        slot = 'feet'
        layer = 'accessory'
        boldness = 1
        if re.search(r'(高跟|细跟|红底|恨天高)', text):
            traits = ['high_heel']
            sensory = ['鞋跟脆响', '足弓高拱', '冷艳步态']
        elif re.search(r'(脚链|脚环|踝链)', text):
            sensory = ['贴踝细晃', '步履微响']
        else:
            sensory = ['贴合足踝', '步履轻盈']
        linked_zone = 'foot'
    elif re.search(r'(束腰|腰封|腰链|手套|臂环|手铐|腕带|腕链|手链|手镯|手环|吊袜带|戒指|指环|腕表)', text):
        slot = 'waist_hand'
        layer = 'accessory'
        if re.search(r'(手铐|拘束|皮带)', text):
            boldness = 4
            traits = ['collar_leash']
            sensory = ['腕部受限', '微凉扣紧']
        elif re.search(r'(束腰|腰封|吊袜带)', text):
            boldness = 2
            traits = ['tight_fit']
            sensory = ['收束腰线', '呼吸微浅']
        else:
            boldness = 1
            traits = ['sheer'] if re.search(r'(纱|蕾丝|透)', text) else []
            sensory = ['丝滑贴腕', '指尖细腻']
        linked_zone = 'hand' if re.search(r'(手套|腕|手铐|臂|手链|手镯|手环|戒|指环)', text) else 'chest'
    elif re.search(r'(睡裙|睡衣|真丝裙|吊带裙|连衣裙|旗袍|礼服|衬衫|风衣|外套|短裙|百褶裙|制服|OL装|套装)', text):
        slot = 'outer'
        layer = 'outer'
        if re.search(r'(情趣|透视|薄纱睡裙|真丝睡裙|露背|开叉)', text):
            boldness = 2
            traits = ['sheer'] if re.search(r'(透|纱|丝|蕾丝)', text) else []
            sensory = ['真丝垂坠', '贴身余温', '隐约勾勒']
        else:
            boldness = 1
            sensory = ['剪裁贴合', '面料垂顺']
        linked_zone = 'chest'
    if not slot:
        return None
    return normalize_wardrobe_meta({
        'slot': slot,
        'occupies': occupies or [slot],
        'layer': layer,
        'boldness': boldness,
        'concealable': layer == 'under',
        'linked_zone': linked_zone,
        'traits': traits,
        'sensory_tags': sensory,
        'public_ok': (boldness <= 1) or (layer == 'under'),
        'wear_prompt_hint': desc_text[:72],
    })


def normalize_wardrobe_followup(raw):
    """Normalize optional per-instance garment follow-up state (backward-compatible; returns None when empty)."""
    if not isinstance(raw, dict):
        return None
    out = {}
    pref = raw.get('preference')
    if isinstance(pref, dict) and str(pref.get('quote') or '').strip():
        out['preference'] = {
            'quote': str(pref.get('quote') or '').strip()[:80],
            'kind': str(pref.get('kind') or 'adjust').strip()[:20],
            'known_by': [str(x).strip() for x in (pref.get('known_by') or []) if str(x).strip()][:8],
            'day': max(0, _parse_int(pref.get('day'), 0)),
            'round': max(0, _parse_int(pref.get('round'), 0)),
            'location': str(pref.get('location') or '').strip()[:24],
            'anchor_id': str(pref.get('anchor_id') or '').strip()[:32],
            'resolved': bool(pref.get('resolved')),
            'self_adjusted': bool(pref.get('self_adjusted')),
        }
    arr = raw.get('arrangement')
    if isinstance(arr, dict) and str(arr.get('quote') or '').strip():
        out['arrangement'] = {
            'quote': str(arr.get('quote') or '').strip()[:80],
            'context': str(arr.get('context') or 'private').strip()[:20],
            'explicit_rewear': bool(arr.get('explicit_rewear')),
            'known_by': [str(x).strip() for x in (arr.get('known_by') or []) if str(x).strip()][:8],
            'day': max(0, _parse_int(arr.get('day'), 0)),
            'round': max(0, _parse_int(arr.get('round'), 0)),
            'location': str(arr.get('location') or '').strip()[:24],
            'anchor_id': str(arr.get('anchor_id') or '').strip()[:32],
            'interrupted': bool(arr.get('interrupted')),
        }
    rev = raw.get('reveal')
    if isinstance(rev, dict):
        pk = bool(rev.get('protagonist_knows_worn'))
        sr = bool(rev.get('source_revealed'))
        tc = bool(rev.get('touch_occurred'))
        dd = bool(rev.get('declined_discuss'))
        if pk or sr or tc or dd:
            out['reveal'] = {
                'protagonist_knows_worn': pk,
                'source_revealed': sr,
                'touch_occurred': tc,
                'declined_discuss': dd,
                'day': max(0, _parse_int(rev.get('day'), 0)),
                'round': max(0, _parse_int(rev.get('round'), 0)),
            }
    th = raw.get('temp_hold')
    if isinstance(th, dict) and str(th.get('part') or '').strip():
        out['temp_hold'] = {
            'holder': str(th.get('holder') or '徐志北').strip()[:16],
            'part': str(th.get('part') or '').strip()[:24],
            'location': str(th.get('location') or '').strip()[:24],
            'day': max(0, _parse_int(th.get('day'), 0)),
            'round': max(0, _parse_int(th.get('round'), 0)),
        }
    ov = raw.get('scene_overlay')
    if isinstance(ov, dict) and (ov.get('robe_cover') or ov.get('strap_adjust_open')):
        out['scene_overlay'] = {
            'robe_cover': bool(ov.get('robe_cover')),
            'strap_adjust_open': bool(ov.get('strap_adjust_open')),
            'location': str(ov.get('location') or '').strip()[:24],
            'day': max(0, _parse_int(ov.get('day'), 0)),
            'round': max(0, _parse_int(ov.get('round'), 0)),
        }
    return out or None


def normalize_wardrobe_owned_item(raw, fallback_id='WD-001'):
    if not isinstance(raw, dict):
        return None
    name = re.sub(r'[\r\n]+', ' ', str(raw.get('name') or '')).strip()[:32]
    if not name:
        return None
    meta = normalize_wardrobe_meta(raw.get('wardrobe')) or infer_wardrobe_meta(raw)
    if not meta:
        return None
    wid = re.sub(r'[\r\n\s]+', '', str(raw.get('id') or '')).strip()[:32] or fallback_id
    src_id = re.sub(r'[\r\n\s]+', '', str(raw.get('source_item_id') or '')).strip()[:32]
    grade = str(raw.get('grade') or '').strip().upper()
    if grade not in ('T1', 'T2', 'T3', 'T4'):
        grade = ''
    res = {
        'id': wid,
        'source_item_id': src_id,
        'catalog_id': str(raw.get('catalog_id') or '')[:32],
        'name': name,
        'desc': re.sub(r'[\r\n]+', ' ', str(raw.get('desc') or '')).strip()[:120],
        'system_effect': str(raw.get('system_effect') or '').strip()[:80],
        'grade': grade,
        'wardrobe': meta,
        'worn_count': max(0, _parse_int(raw.get('worn_count'), 0)),
        'acquired_round': max(0, _parse_int(raw.get('acquired_round'), 0)),
        'last_worn_round': max(0, _parse_int(raw.get('last_worn_round'), 0)),
        'pinned': bool(raw.get('pinned')),
    }
    fu = normalize_wardrobe_followup(raw.get('followup'))
    if fu:
        res['followup'] = fu
    return res


_DAILY_OUTFIT_POOL_CACHE = {'path': '', 'mtime': -1.0, 'data': None}


def default_daily_outfit():
    return {
        name: {
            'day': 0,
            'outer_id': '',
            'home_id': '',
            'recent_outer': [],
            'recent_home': [],
            'announced_key': '',
            'auto_gifted_id': '',
            'auto_gifted_name': '',
            'auto_gifted_announced': False,
            'applied_day': 0,
            'candidate_day': 0,
            'candidate_outer_id': '',
            'candidate_home_id': '',
            'pending_wear': None,
        }
        for name in HEROINES
    }


def load_daily_outfit_pool(root=None):
    """Load txt文件/女主常服衣橱池.json with mtime cache; returns empty dict if absent."""
    base = Path(root) if root else Path(__file__).resolve().parent
    path = base / 'txt文件' / '女主常服衣橱池.json'
    if not path.is_file():
        # Fallback to repo root next to save_store.py (e.g. isolated test workspaces)
        alt = Path(__file__).resolve().parent / 'txt文件' / '女主常服衣橱池.json'
        if alt.is_file():
            path = alt
        else:
            return {}
    try:
        mt = path.stat().st_mtime
    except OSError:
        return {}
    p_str = str(path)
    if _DAILY_OUTFIT_POOL_CACHE['path'] == p_str and _DAILY_OUTFIT_POOL_CACHE['mtime'] == mt and isinstance(_DAILY_OUTFIT_POOL_CACHE['data'], dict):
        return _DAILY_OUTFIT_POOL_CACHE['data']
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(raw, dict):
            return {}
    except Exception:
        return {}
    _DAILY_OUTFIT_POOL_CACHE.update({'path': p_str, 'mtime': mt, 'data': raw})
    return raw


def _parse_clock_hour(clock):
    if isinstance(clock, dict):
        tm = str(clock.get('time') or '').strip()
    else:
        tm = str(clock or '').strip()
    m = re.match(r'^(\d{1,2}):\d{2}', tm)
    return max(0, min(23, int(m.group(1)))) if m else 12


def determine_outfit_context_kind(heroine, location, clock=None, pool=None):
    """Determine whether heroine wears 'home' or 'outer' set at given location & hour."""
    h_cfg = ((pool or {}).get('heroines') or {}).get(heroine) or {}
    loc = str(location or '').strip()
    home_locs = list(h_cfg.get('home_locations') or [])
    if not home_locs:
        home_locs = {'沈知韫': ['徐家主宅'], '苏婉青': ['市中心顶层公寓'], '徐念薇': ['工作室', '徐家主宅']}.get(heroine, [])
    if loc not in home_locs:
        return 'outer'
    if heroine == '苏婉青':
        return 'home'
    if heroine == '徐念薇' and loc == '工作室':
        return 'home'
    hour = _parse_clock_hour(clock)
    home_start = _parse_int(h_cfg.get('home_hours_start'), 18)
    # Night / early morning or evening at home => home set; daytime weekend/morning at home => outer or home
    if hour >= home_start or hour < 8:
        return 'home'
    return 'outer'


_HOME_OUTFIT_RE = re.compile(r'睡袍|睡裙|睡衣|浴袍|居家|家居|吊带睡|软底|拖鞋')
OUTFIT_CTX_MIN_ELAPSED = 45


def classify_outfit_nature(text):
    """'home' for sleep/lounge wear, otherwise 'outer' (daytime/going-out wear)."""
    return 'home' if _HOME_OUTFIT_RE.search(str(text or '')) else 'outer'


def _clock_abs_minutes(clock):
    if not isinstance(clock, dict):
        return None
    day = _parse_int(clock.get('day'), 0)
    m = re.match(r'^(\d{1,2}):(\d{2})$', str(clock.get('time') or '').strip())
    if day < 1 or not m:
        return None
    return (day - 1) * 1440 + int(m.group(1)) * 60 + int(m.group(2))


def _normalize_outfit_ctx(raw):
    if not isinstance(raw, dict):
        return None
    nature = str(raw.get('nature') or '').strip()
    if nature not in ('home', 'outer'):
        return None
    return {
        'text': str(raw.get('text') or '').strip()[:64],
        'nature': nature,
        'day': max(1, _parse_int(raw.get('day'), 1)),
        'min': max(0, _parse_int(raw.get('min'), 0)),
        'loc': str(raw.get('loc') or '').strip()[:24],
    }


def attire_outfit_expired(att, ctx_kind, location, clock):
    """Whether a story-set `attire.outfit` string no longer fits the current context.

    Outer-nature outfits (work suits, going-out wear) lapse once the heroine is in a home context
    (home location in the evening/night) and 45+ game minutes have passed since it was set, or on a new day.
    Home-nature outfits lapse when she is back in an outer context at another location, or on a new day.
    Legacy outfits without a stamp are left untouched until the engine stamps them.
    """
    if not isinstance(att, dict) or str(att.get('outfit') or 'default') == 'default':
        return False
    oc = _normalize_outfit_ctx(att.get('outfit_ctx'))
    if not oc:
        return False
    now_abs = _clock_abs_minutes(clock)
    if now_abs is None:
        return False
    day_now = now_abs // 1440 + 1
    if day_now != oc['day']:
        return True
    elapsed = now_abs - oc['min']
    if oc['nature'] == 'outer' and ctx_kind == 'home' and elapsed >= OUTFIT_CTX_MIN_ELAPSED:
        return True
    if oc['nature'] == 'home' and ctx_kind == 'outer' and str(location or '') != oc['loc']:
        return True
    return False


def effective_attire_outfit(att, ctx_kind, location, clock):
    outfit = str((att or {}).get('outfit') or 'default')
    return 'default' if attire_outfit_expired(att, ctx_kind, location, clock) else outfit


def reconcile_attire_outfit_context(state, *, root=None, clock=None):
    """Stamp freshly set outfits and reset lapsed ones to 'default' (so the daily set for the context shows again).

    Returns list of heroine names whose outfit was reset.
    """
    if not isinstance(state, dict):
        return []
    intl = state.get('intimate') if isinstance(state.get('intimate'), dict) else None
    attire = (intl or {}).get('attire') if isinstance((intl or {}).get('attire'), dict) else None
    now_abs = _clock_abs_minutes(clock)
    if not attire or now_abs is None:
        return []
    pool = load_daily_outfit_pool(root)
    presence = state.get('presence') if isinstance(state.get('presence'), dict) else {}
    reset = []
    for name in HEROINES:
        att = attire.get(name)
        if not isinstance(att, dict):
            continue
        outfit = str(att.get('outfit') or 'default')
        if outfit == 'default':
            att.pop('outfit_ctx', None)
            continue
        loc = str((presence.get(name) or {}).get('location') or '')
        oc = _normalize_outfit_ctx(att.get('outfit_ctx'))
        if not oc or oc['text'] != outfit:
            att['outfit_ctx'] = {
                'text': outfit[:64], 'nature': classify_outfit_nature(outfit),
                'day': now_abs // 1440 + 1, 'min': now_abs, 'loc': loc[:24],
            }
            continue
        ctx_kind = determine_outfit_context_kind(name, loc, clock=clock, pool=pool)
        if attire_outfit_expired(att, ctx_kind, loc, clock):
            att['outfit'] = 'default'
            att.pop('outfit_ctx', None)
            reset.append(name)
    return reset


_WARDROBE_CHANNEL_TAG_RE = re.compile(r'[（(]\s*(?:深渊织物|隔空遥控触感|深渊秘库|私人买手|系统定制|系统)\s*[)）]')
_WEARER_ONLY_SENSORY_RE = re.compile(r'回温|记忆|共鸣|酥麻|暗涌|放感|剥离|微热|微颤|催情|敏感|失重|温差|勒痕|灼热|温热|微凉|闷热|轻勒|闷哑|回荡')


def strip_wardrobe_channel_tag(name):
    return _WARDROBE_CHANNEL_TAG_RE.sub('', str(name or '')).strip() or str(name or '').strip()


def split_wardrobe_sensory_tags(tags):
    visible, wearer_only = [], []
    for raw_tag in (tags or ()):
        t = str(raw_tag or '').strip()
        if not t:
            continue
        if _WEARER_ONLY_SENSORY_RE.search(t):
            wearer_only.append(t)
            visual = re.match(r'^(?:\d+D)?(?:哑光|暗纹|蕾丝|薄纱|软皮)+', t)
            if visual:
                visible.append(visual.group())
        else:
            visible.append(t)
    return visible, wearer_only


def resolve_heroine_active_outfit(state, heroine, *, root=None, location='', clock=None, daily_rotation_enabled=True):
    """Slot-level merge of today's base daily outfit and 8-slot equipped custom wardrobe items.

    Read-only: never mutates state, increments worn_count, or consumes first-sight keys.
    Projects management details, observable exterior, wearer-only sensation, and concealed items
    from the same resolved equipment map.
    """
    if heroine not in HEROINES:
        return None
    pool = load_daily_outfit_pool(root)
    h_pool = ((pool.get('heroines') or {}).get(heroine) or {}) if isinstance(pool, dict) else {}
    intl = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    if not location:
        pres = ((state or {}).get('presence') or {}).get(heroine) or {}
        location = str(pres.get('location') or '')
    if clock is None:
        clock = (
            ((state or {}).get('runtime') or {}).get('clock')
            or ((state or {}).get('lifecycle') or {}).get('clock')
            or {}
        )
    ctx_kind = determine_outfit_context_kind(heroine, location, clock=clock, pool=pool)
    candidates = list(h_pool.get(ctx_kind) or [])
    daily_map = intl.get('daily_outfit') if isinstance(intl.get('daily_outfit'), dict) else {}
    d_entry = daily_map.get(heroine) if isinstance(daily_map.get(heroine), dict) else {}
    chosen_id = str(d_entry.get(f'{ctx_kind}_id') or '').strip() if daily_rotation_enabled else ''
    base_set = next((x for x in candidates if isinstance(x, dict) and x.get('id') == chosen_id), None)
    if base_set is None and candidates:
        base_set = candidates[0]
    base_set = dict(base_set or {'id': '', 'name': '默认常服', 'outer': '', 'legs': '', 'feet': '', 'mood_hint': ''})
    if heroine == '徐念薇' and str(location or '').strip() != '工作室' and base_set.get('outer'):
        base_set['outer'] = re.sub(r'[（(]作画时[^）)]*[）)]', '', str(base_set['outer'])).strip()

    # Inspect equipped custom wardrobe items
    wd_box = (intl.get('wardrobe') or {}).get(heroine) if isinstance(intl.get('wardrobe'), dict) else {}
    owned_by_id = {
        str(it.get('id') or ''): it
        for it in (wd_box.get('owned') or [])
        if isinstance(it, dict) and it.get('id')
    } if isinstance(wd_box, dict) else {}
    eq_map = (wd_box.get('equipped') or {}) if isinstance(wd_box, dict) else {}
    st_map = (wd_box.get('slot_state') or {}) if isinstance(wd_box, dict) else {}

    seen_ids = set()
    custom_slots = set()
    custom_outer = []
    custom_legs = []
    custom_feet = []
    custom_under = []
    custom_acc = []
    obs_outer = []
    obs_legs = []
    obs_feet = []
    obs_acc = []
    admin_items = []
    wearer_sensory = []
    concealed_items = []

    removed_slots = set()
    for sl in WARDROBE_SLOTS:
        wid = str(eq_map.get(sl) or '').strip()
        if not wid or wid not in owned_by_id:
            continue
        sl_st = str(st_map.get(sl) or 'intact')
        if sl_st == 'removed':
            removed_slots.add(sl)
            continue
        it = owned_by_id[wid]
        wm = it.get('wardrobe') if isinstance(it.get('wardrobe'), dict) else {}
        occ = [s for s in (wm.get('occupies') or [wm.get('slot') or sl]) if s in WARDROBE_SLOTS]
        for s_occ in occ:
            custom_slots.add(s_occ)
        if wid in seen_ids:
            continue
        seen_ids.add(wid)
        st_tag = '' if sl_st == 'intact' else f"[{WARDROBE_SLOT_STATE_LABELS.get(sl_st, sl_st)}]"
        vis_tags, priv_tags = split_wardrobe_sensory_tags(wm.get('sensory_tags') or ())
        s_tags = '·'.join(vis_tags[:2])
        tag_str = f'({s_tags})' if s_tags else ''
        primary_sl = str(wm.get('slot') or sl)
        sl_lbl = WARDROBE_SLOT_LABELS.get(primary_sl, primary_sl)
        clean_name = strip_wardrobe_channel_tag(it['name'])
        chunk = f"{sl_lbl}·{it['name']}{st_tag}{tag_str}"
        obs_chunk = f"{sl_lbl}·{clean_name}{st_tag}{tag_str}"
        ly = str(wm.get('layer') or 'outer')
        has_hidden_eff = bool(str(it.get('system_effect') or '').strip()) or bool(priv_tags)
        admin_items.append({
            'id': wid,
            'source_item_id': str(it.get('source_item_id') or ''),
            'name': it['name'],
            'observable_name': clean_name,
            'slot': primary_sl,
            'slot_label': sl_lbl,
            'occupies': occ,
            'layer': ly,
            'state': sl_st,
            'boldness': int(wm.get('boldness') or 2),
            'concealable': bool(wm.get('concealable', ly == 'under')),
            'public_ok': bool(wm.get('public_ok', False)),
            'traits': list(wm.get('traits') or ()),
            'visible_tags': vis_tags,
            'wearer_sensory_tags': priv_tags,
            'has_hidden_effect': has_hidden_eff,
            'worn_count': int(it.get('worn_count') or 0),
            'pinned': bool(it.get('pinned')),
        })
        if priv_tags:
            wearer_sensory.append({
                'item_id': wid,
                'name': clean_name,
                'slot': primary_sl,
                'tags': priv_tags[:2],
            })
        if ly == 'under' or bool(wm.get('concealable', False)):
            concealed_items.append({
                'item_id': wid,
                'name': it['name'],
                'observable_name': clean_name,
                'slot': primary_sl,
                'boldness': int(wm.get('boldness') or 2),
                'has_hidden_effect': has_hidden_eff,
            })
        if primary_sl == 'outer' or (ly == 'outer' and primary_sl not in ('legs', 'feet', 'neck', 'head_face', 'waist_hand')):
            custom_outer.append(chunk)
            obs_outer.append(obs_chunk)
        elif primary_sl == 'legs':
            custom_legs.append(chunk)
            # Concealable legs with hidden effects look like ordinary stockings from outside unless revealed
            if has_hidden_eff and bool(wm.get('concealable', True)) and re.search(r'记忆|回温|共感|深渊', it['name']):
                obs_legs.append(f"{sl_lbl}·{vis_tags[0] if vis_tags else '腿袜'}{st_tag}")
            else:
                obs_legs.append(obs_chunk)
        elif primary_sl == 'feet':
            custom_feet.append(chunk)
            obs_feet.append(obs_chunk)
        elif ly == 'under':
            custom_under.append(chunk)
        else:
            custom_acc.append(chunk)
            obs_acc.append(obs_chunk)

    # Slot-level merge: custom equipped slots cleanly replace corresponding base slots.
    # If an active non-default attire.outfit (e.g. opening home outfit) is in effect and no custom outer
    # replaces it, preserve it instead of falling back to base_set outer/legs/feet.
    att_entry = (intl.get('attire') or {}).get(heroine) if isinstance(intl.get('attire'), dict) else {}
    att_state_now = str((att_entry or {}).get('state') or 'neat').strip()
    eff_att_outfit = effective_attire_outfit(att_entry, ctx_kind, location, clock)
    is_nude_now = att_state_now == 'nude'
    is_half_undressed_now = att_state_now == 'half_undressed'
    outer_removed_now = is_nude_now or (is_half_undressed_now and ('outer' in removed_slots or not custom_outer))
    use_attire_override = bool(eff_att_outfit and eff_att_outfit != 'default' and not custom_outer and not outer_removed_now)
    visible_parts = []
    observable_parts = []
    if is_nude_now:
        # Never dress a nude heroine back into business suits or base sets; keep only still-worn accents/hosiery if any
        if custom_legs:
            visible_parts.extend(custom_legs)
            observable_parts.extend(obs_legs)
        if custom_feet:
            visible_parts.extend(custom_feet)
            observable_parts.extend(obs_feet)
        if custom_acc:
            visible_parts.extend(custom_acc)
            observable_parts.extend(obs_acc)
        if not visible_parts:
            visible_parts.append('赤身未着外衣')
            observable_parts.append('赤身未着外衣')
    else:
        if custom_outer:
            visible_parts.extend(custom_outer)
            observable_parts.extend(obs_outer)
        elif outer_removed_now:
            visible_parts.append('衣衫半褪（外衣已褪）')
            observable_parts.append('衣衫半褪（外衣已褪）')
        elif use_attire_override:
            eff_att_display = eff_att_outfit
            if custom_feet:
                eff_att_display = re.sub(
                    r'(?:与|配|及|和)[^，、；。]{0,12}(?:拖鞋|高跟鞋?|凉拖|皮鞋|单鞋|凉鞋)$',
                    '',
                    eff_att_display,
                ).strip(' 、，与和') or eff_att_display
            visible_parts.append(eff_att_display)
            observable_parts.append(eff_att_display)
        elif base_set.get('outer'):
            visible_parts.append(str(base_set['outer']))
            observable_parts.append(str(base_set['outer']))

        if custom_legs:
            visible_parts.extend(custom_legs)
            observable_parts.extend(obs_legs)
        elif (not use_attire_override) and ('legs' not in removed_slots) and base_set.get('legs'):
            visible_parts.append(str(base_set['legs']))
            observable_parts.append(str(base_set['legs']))

        if custom_feet:
            visible_parts.extend(custom_feet)
            observable_parts.extend(obs_feet)
        elif (not use_attire_override) and ('feet' not in removed_slots) and base_set.get('feet'):
            visible_parts.append(str(base_set['feet']))
            observable_parts.append(str(base_set['feet']))

        if custom_acc:
            visible_parts.extend(custom_acc)
            observable_parts.extend(obs_acc)

    groups = []
    if visible_parts:
        groups.append('、'.join(visible_parts))
    if custom_under:
        groups.append('衣下暗藏(外人不可见)[' + '、'.join(custom_under) + ']')

    # Verify auto_gifted notice still points to an actually equipped item (read-only check)
    # Also suppress spoiler first-sight hint for concealable / hidden-effect garments protagonist has not learned about
    ag_id = str(d_entry.get('auto_gifted_id') or '').strip()
    ag_name = str(d_entry.get('auto_gifted_name') or '').strip()
    ag_item = owned_by_id.get(ag_id) if ag_id else None
    if ag_id:
        if ag_id not in seen_ids:
            ag_name = ''
    elif ag_name:
        ag_item = next((owned_by_id.get(wid) for wid in seen_ids if (owned_by_id.get(wid) or {}).get('name') == ag_name), None)
        if not ag_item:
            ag_name = ''
    if ag_name and isinstance(ag_item, dict):
        ag_wm = ag_item.get('wardrobe') if isinstance(ag_item.get('wardrobe'), dict) else {}
        ag_fu = ag_item.get('followup') if isinstance(ag_item.get('followup'), dict) else {}
        ag_rev = ag_fu.get('reveal') if isinstance(ag_fu.get('reveal'), dict) else {}
        is_concealed_secret = (
            (str(ag_wm.get('layer') or '') == 'under' or bool(ag_wm.get('concealable', False)))
            and int(ag_wm.get('boldness') or 1) >= 2
        )
        if is_concealed_secret and not bool(ag_rev.get('protagonist_knows_worn')):
            ag_name = ''
    if d_entry.get('auto_gifted_announced'):
        ag_name = ''

    day_num = max(1, _parse_int((clock or {}).get('day') if isinstance(clock, dict) else 1, 1))
    announced_key = f"d{day_num}:{ctx_kind}:{base_set.get('id') or 'default'}"
    return {
        'context_kind': ctx_kind,
        'base_set': base_set,
        'merged_outer_parts': visible_parts,
        'merged_under_parts': custom_under,
        'merged_acc_parts': custom_acc,
        'observable_parts': observable_parts,
        'observable_summary': '、'.join(observable_parts),
        'wearer_sensory': wearer_sensory,
        'concealed_items': concealed_items,
        'admin_items': admin_items,
        'equipped_ids': set(seen_ids),
        'summary_line': '；'.join(groups),
        'has_custom_equipped': bool(seen_ids),
        'custom_slots': custom_slots,
        'announced_key': announced_key,
        'is_first_sight': str(d_entry.get('announced_key') or '') != announced_key,
        'auto_gifted_name': ag_name,
    }


def default_host_phys():
    return {
        'desire': 0,
        'climax': 0,
        'refractory': 0,
        'vigor': 100,
        'release_count': 0,
        'session_releases': 0,
        'edging_streak': 0,
    }


def default_body_dev():
    return {
        name: {z: 0 for z in BODY_ZONES}
        for name in HEROINES
    }


def format_keepsake_display_name(owner, name):
    """Avoid duplicate owner prefix such as '沈知韫的沈知韫湿透的深色真丝内裤'."""
    own = str(owner or '').strip()
    nm = str(name or '').strip()
    if not own:
        return nm
    if nm.startswith(own):
        return nm
    return f'{own}的{nm}'


def normalize_keepsake_dict(raw, fallback_id='KS-001'):
    if not isinstance(raw, dict):
        return None
    owner = str(raw.get('owner') or '').strip()
    name = str(raw.get('name') or '').strip()[:32]
    if owner not in HEROINES or not name:
        return None
    ks_id = str(raw.get('id') or '').strip()
    if not re.fullmatch(r'KS-\d+', ks_id):
        ks_id = fallback_id
    kind = str(raw.get('kind') or 'panties').strip()
    if kind not in KEEPSAKE_KINDS:
        if re.search(r'丝袜|黑丝|肉丝|过膝袜|长袜|袜', name):
            kind = 'stockings'
        elif re.search(r'文胸|胸罩|内衣|抹胸', name):
            kind = 'bra'
        elif re.search(r'睡裙|睡衣|吊带', name):
            kind = 'nightwear'
        elif re.search(r'内裤|底裤|胖次|蕾丝裤', name):
            kind = 'panties'
        else:
            kind = 'accessory'
    method = str(raw.get('method') or 'stolen').strip()
    if method == 'kept_after':
        method = 'taken_intimate'
    if method not in KEEPSAKE_METHODS:
        method = 'stolen'
    cond = str(raw.get('condition') or 'fresh_warm').strip()
    if cond not in KEEPSAKE_CONDITIONS:
        cond = 'fresh_warm'
    out_ks = {
        'id': ks_id,
        'owner': owner,
        'name': name,
        'kind': kind,
        'method': method,
        'condition': cond,
        'location': str(raw.get('location') or '').strip()[:24],
        'clock': str(raw.get('clock') or '').strip()[:24],
        'owner_aware': bool(raw.get('owner_aware', method in ('taken_intimate', 'gifted'))),
        'sealed': bool(raw.get('sealed', False)),
        'desc': str(raw.get('desc') or '').strip()[:80],
        'interactions': max(0, _parse_int(raw.get('interactions'), 0)),
    }
    src_wd = raw.get('source_wardrobe_item')
    if isinstance(src_wd, dict) and str(src_wd.get('id') or '').strip() and str(src_wd.get('name') or '').strip():
        norm_wd = normalize_wardrobe_owned_item(src_wd, fallback_id=str(src_wd.get('id') or 'WD-001'))
        if norm_wd:
            out_ks['source_wardrobe_item'] = norm_wd
    return out_ks


ADRENALINE_SOURCE_LABELS = {
    'biz_clash': '商战暗涌与权力过招',
    'vigilance_close_call': '查岗与耳目惊险擦肩',
    'erotic_accident': '突发香艳意外',
    'stealth_thrill': '隔墙/同席潜行压迫',
    'imminent_door': '门外归返迫近与偷情惊悸',
    'phone_mute_flip': '查岗来电静音翻扣的背德心跳',
    'inter_heroine_spike': '同席撞破与修罗场暗流激荡',
}

DEFAULT_HEROINE_CONTROL = {
    '沈知韫': -60,
    '徐念薇': -35,
    '苏婉青': -15,
}


def control_tier_label(val):
    v = max(-100, min(100, int(val or 0)))
    if v <= -45:
        return '她稳占上位'
    if v <= -16:
        return '她略占主导'
    if v <= 15:
        return '势均力敌·危险拉锯'
    if v <= 44:
        return '你渐占上风'
    return '你主导节奏'


HEROINE_BODY_CUES = {
    '沈知韫': (
        {
            'id': 'shen_foot_echo',
            'name': '足尖轻叩·黑丝回响',
            'zones': ('foot',),
            'min_dev': 50,
            'keywords': ('高跟', '鞋尖', '脚踝', '足弓', '黑丝', '丝袜脚', '足尖'),
            'snippet': '（桌下鞋尖似无意地轻蹭过沈知韫的黑丝脚踝，视线却仍停留在手头文件上）',
            'cue_hint': '轻触她的脚踝或足弓，实际发生才可触发',
        },
        {
            'id': 'shen_ear_whisper',
            'name': '耳后低唤·卸甲颤栗',
            'zones': ('chest', 'core'),
            'min_dev': 50,
            'keywords': ('耳后', '后颈', '轻咬耳垂', '耳垂', '低唤知韫', '贴耳低语'),
            'snippet': '（借递茶之机俯身掠过沈知韫耳后，压低嗓音极轻地唤了声她的名字）',
            'cue_hint': '贴近她的耳后低语或轻触耳垂，实际发生才可触发',
        },
    ),
    '苏婉青': (
        {
            'id': 'su_collarbone_breath',
            'name': '锁骨吐息·肩带暗潮',
            'zones': ('chest',),
            'min_dev': 50,
            'keywords': ('锁骨', '肩带', '胸口', '领口', '滑落肩带'),
            'snippet': '（我轻触苏婉青的锁骨）',
            'cue_hint': '轻触她的锁骨，实际发生才可触发',
        },
        {
            'id': 'su_lip_finger',
            'name': '指腹摩唇·软语失声',
            'zones': ('oral', 'core'),
            'min_dev': 50,
            'keywords': ('唇瓣', '嘴角', '下巴', '摩挲嘴唇', '擦拭嘴角'),
            'snippet': '（指腹不轻不重地擦过苏婉青微润的嘴角与下巴，语调如常却不撤手）',
            'cue_hint': '用指腹轻抚她的唇角，实际发生才可触发',
        },
    ),
    '徐念薇': (
        {
            'id': 'xu_wrist_interlace',
            'name': '十指扣腕·冷白泛红',
            'zones': ('hand',),
            'min_dev': 50,
            'keywords': ('手腕', '腕骨', '指缝', '十指相扣', '扣住手腕', '捏住手腕'),
            'snippet': '（顺势扣住徐念薇冷白的腕骨，指腹缓慢摩挲她敏感的指缝却神色自若）',
            'cue_hint': '扣住她的手腕或与她十指相扣，实际发生才可触发',
        },
        {
            'id': 'xu_nape_press',
            'name': '后颈压近·倔强失守',
            'zones': ('chest', 'core'),
            'min_dev': 50,
            'keywords': ('后颈', '耳垂', '画架', '围裙系带', '脖颈'),
            'snippet': '（我轻按徐念薇的后颈）',
            'cue_hint': '轻按她的后颈或轻触耳垂，实际发生才可触发',
        },
    ),
}
HEROINE_BODY_CUE_INDEX = {
    cue['id']: {**cue, 'heroine': hname}
    for hname, cues in HEROINE_BODY_CUES.items()
    for cue in cues
}


def default_intimate():
    return {
        'scene_active': False,
        'session_beats': 0,
        'session_orgasms': {name: 0 for name in HEROINES},
        'session_intimate_aff': {name: 0 for name in HEROINES},
        'total_orgasms': {name: 0 for name in HEROINES},
        'session_participants': [],
        'session_charm_gained': False,
        'session_econ_climax_paid': False,
        'privacy': 'open_public',
        'sub_location': '',
        'present_actors': [],
        'room_confirmed': False,
        'noise_risk': 0,
        'attire': {
            name: {'outfit': 'default', 'state': 'neat', 'gifted_items': []}
            for name in HEROINES
        },
        'traces': {name: [] for name in HEROINES},
        'inter_heroine': {pair: 0 for pair in INTER_HEROINE_PAIRS},
        'host_phys': default_host_phys(),
        'wetness': {name: 0 for name in HEROINES},
        'body_dev': default_body_dev(),
        'just_leveled_body_dev': [],
        'body_feedback': {name: {} for name in HEROINES},
        'cue_sources': {name: {} for name in HEROINES},
        'body_cues': {name: [] for name in HEROINES},
        'body_cue_cooldown': {name: 0 for name in HEROINES},
        'wardrobe': default_wardrobe(),
        'just_equipped_wardrobe': [],
        'daily_outfit': default_daily_outfit(),
        'adrenaline_window': {name: {'turns': 0, 'source': ''} for name in HEROINES},
        'public_mask': {name: {'turns': 0, 'reason': ''} for name in HEROINES},
        'acute_shame': {name: 0 for name in HEROINES},
        'afterglow_window': {
            name: {'turns': 0, 'orgasm_count': 0, 'fluid_relief_grace': False, 'aftercare_extended': False}
            for name in HEROINES
        },
        'climax_held_targets': [],
        'last_ks_revealed': [],
        'synced_afterglow': {name: 0 for name in HEROINES},
        'tipsy_turns': {name: 0 for name in HEROINES},
        'retention_used': [],
        'withdrawal_tracker': {name: {'armed': False, 'turns': 0} for name in HEROINES},
        'control': dict(DEFAULT_HEROINE_CONTROL),
        'keepsakes': [],
        'next_keepsake_seq': 1,
    }


def _progress_key(value):
    return value if isinstance(value, str) and re.fullmatch(r'[\w.:-]{1,128}', value) else ''


# Only the latest accepted source for each route milestone, never prose or model patches.
VISIT_KEYS = {
    '徐念薇': ('hung','view','verified','gesture','public','led','corrected','bag','collected'),
    '沈知韫': ('included','excluded','adopted','aware','consult','tired','closer','lead','delegate'),
    '苏婉青': ('declined','invite','attended','missed','written','seen','care','own','next'),
}


def _visit_sources(raw):
    result = {h: {} for h in HEROINES}
    for h, keys in VISIT_KEYS.items():
        rows = raw.get(h) if isinstance(raw, dict) else None
        if not isinstance(rows, dict):
            continue
        for key in keys:
            row = rows.get(key)
            if not isinstance(row, dict):
                continue
            if all(type(row.get(k)) is int and row[k] >= low for k,low in
                   (('day',1),('round',1),('message_index',0))):
                detail = row.get('detail')
                choices = {'gesture': ('换支点','换个地方握','松手'), 'invite': ('中午','晚上','不限')}
                if key in choices and detail not in choices[key]:
                    continue
                result[h][key] = {k: row[k] for k in ('day','round','message_index')}
                if key in choices:
                    result[h][key]['detail'] = detail
    return result


def _normalize_progress(mech, raw):
    # A claim belongs to the saved timeline. Transport epochs rotate on restore.
    seen = set()
    records = raw.get('achievements')
    for row in records if isinstance(records, list) else ():
        if not isinstance(row, dict):
            continue
        actor, turn = row.get('actor'), row.get('round')
        if actor not in (*HEROINES, '系统宿主') or type(turn) is not int or turn < 1:
            continue
        code, goal = _progress_key(row.get('id')), _progress_key(row.get('goal'))
        key = (code, actor, goal)
        if code and goal and key not in seen:
            seen.add(key)
            mech['achievements'].append({'id': code, 'actor': actor, 'goal': goal, 'round': turn})
    spec = raw.get('specializations')
    if isinstance(spec, dict) and isinstance(spec.get('owned'), list):
        owned = list(dict.fromkeys(k for k in spec['owned'] if _progress_key(k)))
        active = spec.get('equipped')
        mech['specializations'] = {'owned': owned, 'equipped': active if active in owned else ''}
        progress = mech['specializations']
        trial = _progress_key(spec.get('trial'))
        if spec.get('tried') is True:
            progress['tried'] = True
            if trial and not progress['equipped'] and trial not in owned:
                progress['trial'] = trial
        if spec.get('locked') is True:
            progress['locked'] = True
        if spec.get('used') is True and (progress.get('trial') or progress.get('equipped')):
            progress['used'] = True
        if spec.get('trial_committed_turn') is True and progress.get('trial'):
            progress['trial_committed_turn'] = True



def sync_body_preferences(intl, memory):
    active = {a['id']:a for a in memory['anchors']}
    resolved_ids = {a['id']:a for a in (memory.get('resolved_anchors') or ()) if isinstance(a, dict) and a.get('id')}
    for h, zones in intl['body_feedback'].items():
        for z, slot in zones.items():
            aid = slot.get('anchor_id')
            if not aid:
                continue
            a = active.get(aid)
            if a and a['topic_key']==f'body.{h}.{z}' and a['text']==f"{h}曾说「{slot['preference']}」" and {h,'徐志北'} <= set(a['known_by']):
                continue
            res_a = resolved_ids.get(aid)
            if res_a and res_a.get('status') == 'superseded':
                # 自然演进/归并并非玩家或角色撤回，保留偏好但解除旧锚点绑定
                slot.pop('anchor_id', None)
                continue
            slot.pop('anchor_id',None)
            slot.pop('preference',None)
            slot['withdrawn'] = True


def _normalize_body_feedback(raw):
    out = {h:{} for h in HEROINES}
    for h in HEROINES:
        zones = raw.get(h) if isinstance(raw,dict) else None
        if not isinstance(zones,dict):
            continue
        for z,slot in zones.items():
            if z not in BODY_ZONES or not isinstance(slot,dict) or not isinstance(slot.get('history'),list):
                continue
            history = []
            for row in slot['history'][-2:]:
                if not isinstance(row,dict) or type(row.get('round')) is not int or row['round']<1 or type(row.get('message_index')) is not int or row['message_index']<0:
                    continue
                if isinstance(row.get('text'),str) and 0<len(row['text'])<=64:
                    history.append(dict(round=row['round'], message_index=row['message_index'], text=row['text']))
            if not history:
                continue
            dest = out[h][z] = dict(history=history)
            if slot.get('withdrawn') is True:
                dest['withdrawn'] = True
            elif re.fullmatch(r'A-\d+',str(slot.get('anchor_id'))) and isinstance(slot.get('preference'),str) and 0<len(slot['preference'])<=64:
                dest.update(anchor_id=slot['anchor_id'],preference=slot['preference'])
    return out


def _normalize_cue_sources(raw):
    out = {name: {} for name in HEROINES}
    for name in HEROINES:
        records = raw.get(name) if isinstance(raw, dict) else None
        if not isinstance(records, dict):
            continue
        for cue_id, record in records.items():
            if HEROINE_BODY_CUE_INDEX.get(cue_id, {}).get('heroine') != name or not isinstance(record, dict):
                continue
            turn, index, who = record.get('round'), record.get('message_index'), record.get('initiator')
            if type(turn) is not int or turn < 1 or type(index) is not int or index < 0 or who not in (name, '徐志北'):
                continue
            source = {'round': turn, 'message_index': index, 'initiator': who}
            if _progress_key(record.get('anchor_id')):
                source['anchor_id'] = record['anchor_id']
            out[name][cue_id] = source
    return out


PHYS_RESULT = re.compile('怀孕|受孕|有孕|验孕|妊娠|早孕|孕检|着床|孕期|孕吐|两道杠')
PHYS_VIEWERS = (*HEROINES, '徐志北', '徐承邺')


def _normalize_physiology(raw):
    # Only compact accepted facts. Prose, proposed operations and calculation notes stay out.
    result = {h: [] for h in HEROINES}
    for h in HEROINES:
        seen = set()
        rows = raw.get(h) if isinstance(raw, dict) else None
        for row in rows if isinstance(rows, list) else ():
            if not isinstance(row, dict):
                continue
            day, turn, seq = (_parse_int(row.get(k), 0) for k in ('day', 'round', 'seq'))
            kind, viewer = row.get('kind'), row.get('viewer')
            if not isinstance(kind, str) or min(day, turn) < 1 or seq < 0 or (turn, seq, kind) in seen:
                continue
            entry = dict(day=day, round=turn, seq=seq, kind=kind)
            if kind == 'event':
                chance, roll = row.get('chance'), row.get('roll')
                if chance not in (3, 10, 20) or type(roll) is not int or not 0 <= roll <= 100:
                    continue
                entry.update(chance=chance, roll=roll, protected=row.get('protected') is True,
                             count=max(1, _parse_int(row.get('count'), 1)))
            elif kind in ('observe', 'learn', 'tell') and viewer in PHYS_VIEWERS:
                entry['viewer'] = viewer
            elif kind not in ('ready', 'test', 'early', 'resolve'):
                continue
            result[h].append(entry)
            seen.add((turn, seq, kind))
    return result


def _active_physiology_rows(rows):
    """Return physiology history rows strictly after the latest 'resolve' event."""
    if not isinstance(rows, list) or not rows:
        return []
    last_resolve = -1
    for idx, row in enumerate(rows):
        if isinstance(row, dict) and row.get('kind') == 'resolve':
            last_resolve = idx
    return rows[last_resolve + 1:] if last_resolve >= 0 else rows


def physiology_status(state, who, viewer):
    rows = _active_physiology_rows(state['mechanics']['physiology_history'][who])
    known = {r['kind'] for r in rows if r.get('viewer') == viewer}
    if known & {'learn', 'tell'}:
        return 'confirmed'
    return 'observed' if 'observe' in known else 'none'


def is_fluid_lock(buff):
    return (isinstance(buff, dict) and buff.get('effect_id') == 'fluid_lock'
            and buff.get('domain', 'physiology') == 'physiology' and not buff.get('source_item_id')
            and _parse_int(buff.get('turns'), 0) > 0)


def _passive_events(raw):
    out = {h: {} for h in HEROINES}
    for h in HEROINES:
        row = raw.get(h) if isinstance(raw, dict) else None
        if not isinstance(row, dict):
            continue
        for key in ('misunderstanding', 'arrangement'):
            x = row.get(key)
            if not isinstance(x, dict) or type(x.get('round')) is not int or x['round'] < 1:
                continue
            if type(x.get('message_index')) is not int or x['message_index'] < 0:
                continue
            src = dict(round=x['round'], message_index=x['message_index'])
            if key == 'misunderstanding' and x.get('topic') in RELATION_TOPICS and x['topic'] not in ('接触','空间','玩家暂停') and x.get('loss') == 1:
                out[h][key] = dict(src, topic=x['topic'], loss=1)
            if key == 'arrangement' and x.get('lead') in ('host','partner'):
                out[h][key] = dict(src, lead=x['lead'], practiced=x.get('practiced') is True)
    return out


def _host_opportunities(raw):
    # Only bounded, attributed facts survive a reload. Never store free-form prose here.
    raw = raw if isinstance(raw,dict) else {}
    result = {}
    for who in (*HEROINES,'intel'):
        data = raw.get(who)
        keys = ('INTEL-001','INTEL-002','INTEL-003') if who=='intel' else (
            'day','retry','used','label','receipt','voucher','quote','agent','axis','template','fee','saved','cover',
            'plan_a','plan_b')
        result[who] = {k:data[k] for k in keys if isinstance(data,dict) and type(data.get(k)) is int and data[k]>0}
    return result


def default_abyss_temper():
    return {
        'focus_wager_ready': False,
        'zone_imprint': {},
        'spec_refreshed_day': 0,
        'count': 0,
    }


def normalize_abyss_temper(raw):
    out = default_abyss_temper()
    if not isinstance(raw, dict):
        return out
    out['focus_wager_ready'] = bool(raw.get('focus_wager_ready', False))
    out['spec_refreshed_day'] = max(0, _parse_int(raw.get('spec_refreshed_day'), 0))
    out['count'] = max(0, _parse_int(raw.get('count'), 0))
    raw_zi = raw.get('zone_imprint')
    if isinstance(raw_zi, dict):
        clean_zi = {}
        for h, rec in raw_zi.items():
            if h not in HEROINES or not isinstance(rec, dict):
                continue
            z = str(rec.get('zone') or '').strip()
            t = max(0, min(6, _parse_int(rec.get('turns'), 0)))
            if z in BODY_ZONES and t > 0:
                clean_zi[h] = {'zone': z, 'turns': t}
        out['zone_imprint'] = clean_zi
    return out


def default_daily_redeemed():
    return {'day': 0, 'counts': {}}


def normalize_daily_redeemed(raw):
    out = default_daily_redeemed()
    if not isinstance(raw, dict):
        return out
    out['day'] = max(0, _parse_int(raw.get('day'), 0))
    raw_c = raw.get('counts')
    if isinstance(raw_c, dict):
        out['counts'] = {
            str(k).strip(): _parse_int(v, 0)
            for k, v in raw_c.items()
            if str(k).strip() and _parse_int(v, 0) > 0
        }
    return out


def default_concierge_services():
    return {
        'day': 0,
        'used': {},
        'active_clear_room': {'day': 0, 'location': '', 'turns': 0},
        'pending_parcel': {},
    }


def normalize_concierge_services(raw):
    out = default_concierge_services()
    if not isinstance(raw, dict):
        return out
    out['day'] = max(0, _parse_int(raw.get('day'), 0))
    raw_u = raw.get('used')
    if isinstance(raw_u, dict):
        out['used'] = {
            str(k).strip(): _parse_int(v, 0)
            for k, v in raw_u.items()
            if str(k).strip() and _parse_int(v, 0) > 0
        }
    raw_cr = raw.get('active_clear_room')
    if isinstance(raw_cr, dict):
        turns_cr = max(0, min(6, _parse_int(raw_cr.get('turns'), 0)))
        loc_cr = str(raw_cr.get('location') or '').strip()[:32]
        day_cr = max(0, _parse_int(raw_cr.get('day'), 0))
        if turns_cr > 0 and loc_cr:
            out['active_clear_room'] = {'day': day_cr, 'location': loc_cr, 'turns': turns_cr}
    raw_pp = raw.get('pending_parcel')
    if isinstance(raw_pp, dict):
        clean_pp = {}
        for h, rec in raw_pp.items():
            if h not in HEROINES or not isinstance(rec, dict):
                continue
            iid = str(rec.get('item_id') or '').strip()
            iname = str(rec.get('item_name') or '').strip()[:32]
            pday = max(0, _parse_int(rec.get('day'), 0))
            if iid and iname:
                clean_pp[h] = {'item_id': iid, 'item_name': iname, 'day': pday}
        out['pending_parcel'] = clean_pp
    return out


def default_mechanics():
    return {
        'passive_events': _passive_events({}),
        'host_opportunities': _host_opportunities({}),
        'su_affection_85_unlocked': False,
        'settlement_policy': 'v2',
        'secrets_unlocked': [],
        'host_skills': [],
        'item_budget_level': 0,
        'abyss_temper': default_abyss_temper(),
        'nap_last_day': {name: 0 for name in HEROINES},
        'insomnia_applied': {name: False for name in HEROINES},
        'visits': _visit_sources({}),
        'achievements': [],
        'specializations': {'owned': [], 'equipped': ''},
        'first_triggers': {name: [] for name in HEROINES},
        'just_first_triggered': {},
        'c_streak': {name: {'tier': '', 'count': 0} for name in HEROINES},
        'depravity_unlocked_caps': {name: 30 for name in HEROINES},
        'just_unlocked_depravity_caps': {},
        'physiology_history': {name: [] for name in HEROINES},
        'physiology_seed': uuid.uuid4().hex,
        'pregnancy_latent_until': {name: 0 for name in HEROINES},
        'masturbation_trace': {name: 0 for name in HEROINES},
        'spycam_evidence': {},
        'spycam_clues': [],
        'shame19_last_action': {},
        'charm_scene_used': False,
        'host_law_vigor_day': 0,
    }


def default_buffs_state():
    return {
        'host': [],
        'actors': {name: [] for name in HEROINES},
        'zones': [],
    }


def _clean_clock_dict(raw):
    if not isinstance(raw, dict):
        return None
    day = max(1, _parse_int(raw.get('day'), 1))
    tm = str(raw.get('time') or '').strip()
    if not re.fullmatch(r'\d{1,2}:\d{2}', tm):
        tm = '08:00'
    else:
        hh, mm = tm.split(':', 1)
        tm = f'{max(0, min(23, int(hh))):02d}:{max(0, min(59, int(mm))):02d}'
    return {'day': day, 'time': tm}


# Effect families are mechanical keys. Different sources retain independent timers.
BUFF_EFFECTS = {
    ('sensual','actor'): 'sensory', ('sensual','zone'): 'sensory',
    ('medical','actor'): 'care',
    ('stealth','zone'): 'silence', ('stealth','actor'): 'blindspot',
    ('stealth','host'): 'blindspot', ('mental','actor'): 'rephrase',
    ('mental','host'): 'focus', ('proxy','host'): 'errand',
}


def buff_effect_id(raw, scope='actor'):
    domain = str(raw.get('domain') or '').strip().lower()
    key = str(raw.get('effect_id') or '').strip()
    if domain == 'physiology':
        return 'fluid_lock' if key=='fluid_lock' and scope=='actor' and not raw.get('source_item_id') else 'physiology'
    expected = BUFF_EFFECTS.get((domain,scope),'inactive')
    return expected if not key or key == expected else 'inactive'


def buff_source_key(row):
    ident = row.get('source_item_id') or row.get('name') or row.get('id')
    return (row.get('effect_id'), ident, row.get('tier'),
            row.get('location',''), row.get('sub_location',''))


def usable_item(row):
    return (row.get('remaining_turns') != 0 and int(row.get('quantity',1)) > 0
            and row.get('status','仓库中') == '仓库中')


def device_channel(row):
    if (row.get('status') != '已部署' or row.get('signal_live') is False
            or row.get('status') in ('已失效', '已没收')
            or not row.get('location') or row.get('remaining_turns') == 0
            or row.get('target') not in (None,'','未使用','徐志北','系统宿主','无')):
        return ''
    return {'deploy_device:camera':'video', 'deploy_device:camera_pro':'video',
            'deploy_device:audio':'audio','deploy_device:aroma':'status'}.get(row.get('system_effect'),'')


SENSORY_BUFF_MODIFIERS = (
    'blindfold', 'wine', 'remote_vibe', 'restraint',
    'aphrodisiac_potent', 'sensory_lock', 'micro_tease',
)
GLOBAL_BUFF_MODIFIERS = ('invisible_cocoon', 'scare_remedy', 'mist_rewind')
VALID_BUFF_MODIFIERS = SENSORY_BUFF_MODIFIERS + GLOBAL_BUFF_MODIFIERS
INHERITABLE_BUFF_MODIFIERS = (
    'blindfold', 'wine', 'remote_vibe', 'restraint',
    'aphrodisiac_potent', 'sensory_lock', 'micro_tease', 'mist_rewind',
)


def normalize_buff_entry(raw, *, scope='actor', fallback_id='BUFF-001'):
    if not isinstance(raw, dict):
        return None
    name = re.sub(r'[\r\n]+', ' ', str(raw.get('name') or '')).strip()[:24]
    turns = _parse_int(raw.get('turns'), 0)
    if not name or turns <= 0:
        return None
    sc = scope if scope in BUFF_SCOPES else 'actor'
    domain = str(raw.get('domain') or '').strip().lower()
    if domain not in BUFF_DOMAINS:
        return None
    tier = str(raw.get('tier') or '').strip().upper()
    if tier not in BUFF_TIERS:
        tier = 'L3' if domain == 'physiology' else 'L1'
    decay_mode = str(raw.get('decay_mode') or '').strip()
    if decay_mode not in BUFF_DECAY_MODES:
        decay_mode = 'presence_or_clock' if (sc == 'actor' and domain != 'physiology') else 'global_turn'
    bid = re.sub(r'[\r\n\s]+', '', str(raw.get('id') or '')).strip()[:32] or fallback_id
    effect = re.sub(r'[\r\n]+', ' ', str(raw.get('effect') or '')).strip()[:140]
    src_item = str(raw.get('source_item_id') or '').strip()[:24]
    created_clk = _clean_clock_dict(raw.get('created_clock'))
    last_tick_clk = _clean_clock_dict(raw.get('last_tick_clock')) or created_clk
    carry_minutes = max(0, min(44, _parse_int(raw.get('carry_minutes'), 0)))
    washable = sc == 'actor' and raw.get('washable') is True
    entry = {
        'effect_id': buff_effect_id(raw, sc),
        'id': bid,
        'name': name,
        'domain': domain,
        'tier': tier,
        'turns': max(1, min(99, turns)),
        'decay_mode': decay_mode,
        'source_item_id': src_item,
        'effect': effect,
    }
    raw_mod = str(raw.get('modifier') or '').strip()
    if (raw_mod in SENSORY_BUFF_MODIFIERS and entry['effect_id'] == 'sensory') or raw_mod in GLOBAL_BUFF_MODIFIERS:
        entry['modifier'] = raw_mod
    if sc == 'actor' and raw.get('covert_source') is True:
        entry['covert_source'] = True
    if entry['effect_id']=='errand' and raw.get('phase') in ('ordered','accepted','returned','verified'):
        entry['phase'] = raw['phase']
    if entry['effect_id']=='rephrase' and raw.get('spent') is True:
        entry['spent'] = True
    if carry_minutes > 0:
        entry['carry_minutes'] = carry_minutes
    if washable:
        entry['washable'] = True
    if created_clk is not None:
        entry['created_clock'] = created_clk
    if last_tick_clk is not None:
        entry['last_tick_clock'] = last_tick_clk
    if sc == 'zone':
        entry['location'] = re.sub(r'[\r\n]+', ' ', str(raw.get('location') or '')).strip()[:32]
        entry['sub_location'] = re.sub(r'[\r\n]+', ' ', str(raw.get('sub_location') or '')).strip()[:48]
    return entry


def normalize_buffs_state(raw):
    out = default_buffs_state()
    if not isinstance(raw, dict):
        return out

    def _clean_list(items, scope, prefix):
        dedup = {}
        order = []
        idx = 1
        for item in (items or ()):
            norm = normalize_buff_entry(item, scope=scope, fallback_id=f'{prefix}-{idx:03d}')
            if not norm:
                continue
            idx += 1
            key = buff_source_key(norm)
            if key not in dedup:
                order.append(key)
            dedup[key] = norm
        return [dedup[k] for k in order]

    if isinstance(raw.get('host'), list):
        out['host'] = _clean_list(raw['host'], 'host', 'BUFF-HOST')
    if isinstance(raw.get('zones'), list):
        out['zones'] = _clean_list(raw['zones'], 'zone', 'BUFF-ZONE')
    raw_actors = raw.get('actors') if isinstance(raw.get('actors'), dict) else {}
    for name in HEROINES:
        if isinstance(raw_actors.get(name), list):
            out['actors'][name] = _clean_list(raw_actors[name], 'actor', f'BUFF-ACT-{name[:1]}')
    return out


def normalize_expired_buff_entry(raw):
    if not isinstance(raw, dict):
        return None
    name = re.sub(r'[\r\n]+', ' ', str(raw.get('name') or '')).strip()[:24]
    if not name:
        return None
    sc = str(raw.get('scope') or 'actor').strip()
    if sc not in BUFF_SCOPES:
        sc = 'actor'
    domain = str(raw.get('domain') or 'sensual').strip().lower()
    if domain not in BUFF_DOMAINS:
        domain = 'sensual'
    target = re.sub(r'[\r\n]+', ' ', str(raw.get('target') or '')).strip()[:32]
    effect = re.sub(r'[\r\n]+', ' ', str(raw.get('effect') or '')).strip()[:120]
    tier_exp = str(raw.get('tier') or 'L1').strip().upper()
    if tier_exp not in BUFF_TIERS:
        tier_exp = 'L1'
    entry = {
        'scope': sc,
        'target': target,
        'name': name,
        'domain': domain,
        'tier': tier_exp,
        'effect': effect,
    }
    exp_mod = str(raw.get('modifier') or '').strip()
    if exp_mod in VALID_BUFF_MODIFIERS:
        entry['modifier'] = exp_mod
    exp_reason = str(raw.get('reason') or '').strip()
    if exp_reason in ('natural', 'washed', 'overnight'):
        entry['reason'] = exp_reason
    exp_clk = _clean_clock_dict(raw.get('expired_at'))
    if exp_clk is not None:
        entry['expired_at'] = exp_clk
    if sc == 'zone':
        entry['location'] = re.sub(r'[\r\n]+', ' ', str(raw.get('location') or '')).strip()[:32]
        entry['sub_location'] = re.sub(r'[\r\n]+', ' ', str(raw.get('sub_location') or '')).strip()[:48]
    return entry


def default_state():
    return {
        'version': SAVE_SCHEMA_VERSION,
        'panels': {
            '系统宿主': {'积分': 0, '经验值': 0, '体力': 100, '魅力': 70, '商业嗅觉': 0},
            '沈知韫': {'好感': 52, '堕落': 0, '欲望': 0, '羞耻': 100, '体力': 100, '高潮': 0, '内射': 0, '怀孕': False, '被动': 0},
            '徐念薇': {'好感': 30, '堕落': 0, '欲望': 0, '羞耻': 96, '体力': 100, '高潮': 0, '内射': 0, '怀孕': False, '被动': 0},
            '苏婉青': {'好感': 40, '堕落': 0, '欲望': 0, '羞耻': 92, '体力': 100, '高潮': 0, '内射': 0, '怀孕': False, '被动': 0},
        },
        'presence': {
            name: {'location': loc, 'reason': reason}
            for name, (loc, reason) in DEFAULT_PRESENCE.items()
        },
        'micro_states': {
            name: {k: False for k in MICRO_STATES}
            for name in HEROINES
        },
        'buffs': default_buffs_state(),
        'just_expired_buffs': [],
        'counters': {
            '破局_日常冗余': 0,
            '破局_模式重复': 0,
            '破局_社交淤积': 0,
            '破局_张力淤积': 0,
            '空耗_连续未纾解_沈知韫': 0,
            '空耗_连续未纾解_苏婉青': 0,
            '空耗_连续未纾解_徐念薇': 0,
            '连续守护回合': 0,
        },
        'mechanics': default_mechanics(),
        'intimate': default_intimate(),
        'arrivals': default_arrivals(),
        'vigilance': {
            '位置': '外地',
            '目标': {
                name: {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''}
                for name in VIGILANCE_TARGETS
            },
        },
        'tasks': {
            'current': None,
            'history': [],
            'pending_items': [],
        },
        'items': {
            'next_seq': 1,
            'active': [],
            'deployed': [],
            'delivered': [],
            'history': [],
        },
        'shop': {
            'redeemed': {},
            'daily_redeemed': default_daily_redeemed(),
            'concierge_services': default_concierge_services(),
            'recent': [],
            'echoes': [],
            'dynamic_catalog': [],
            'next_dyn_seq': 1,
        },
        'intel': {
            'held': [],
            'consumed': [],
            'su_ab_contacts': 0,
            'leverage_armed': '',
            'leverage_charges': 0,
            'su_defection_confirmed': False,
            'pr_suppress_day': 0,
            'leverage_refill_day': 0,
        },
        'director': default_director(),
        'npc_mind': default_npc_mind(),
        'lifecycle': {
            'version': 2,
            'round': 0,
            'micro': {},
            'ab_streak': 0,
            'scopes': {},
        },
        'runtime': {
            'clock': None,
            'weekday': '',
            'prologue': None,
            'memory_round': 1,
            'last_closed': 0,
            'phase': 'ready',
            'item_recovered': 0,
            'action_index': 0,
            'closed_by': '',
            'last_sequence': 0,
            'last_segment_id': '',
        },
        'rendered_sha256': {
            'memory_txt': '',
            'items_txt': '',
            'data_runtime': '',
        },
    }


_VALID_MEMORY_ACTORS = frozenset(ACTORS)
_STOP_BIGRAMS = frozenset({'继续', '今天', '怎么', '一下', '这里', '当前', '剧情', '自己', '安排', '然后', '那个', '这个', '什么', '没有', '已经', '一个', '一些', '刚刚', '此刻'})


def _clean_mem_line(text, limit=400):
    s = re.sub(r'[\r\n\x00]+', ' ', str(text or '')).strip()
    s = re.sub(r'\s{2,}', ' ', s)
    return s[:limit]


def _clean_known_by(raw, *, default_actors=None):
    if isinstance(raw, (list, tuple, set)):
        cleaned = list(dict.fromkeys(
            str(x).strip() for x in raw if isinstance(x, str) and str(x).strip() in _VALID_MEMORY_ACTORS
        ))
        if cleaned:
            if '徐志北' not in cleaned:
                cleaned.insert(0, '徐志北')
            return cleaned
    if isinstance(default_actors, (list, tuple, set)):
        cleaned = list(dict.fromkeys(
            str(x).strip() for x in default_actors if isinstance(x, str) and str(x).strip() in _VALID_MEMORY_ACTORS
        ))
        if cleaned:
            if '徐志北' not in cleaned:
                cleaned.insert(0, '徐志北')
            return cleaned
    return ['徐志北']


def _extract_entities_from_text(text, extra=()):
    found = []
    seen = set()
    for item in (extra or ()):
        name = str(item or '').strip()
        if name in _VALID_MEMORY_ACTORS and name not in seen:
            seen.add(name)
            found.append(name)
    blob = str(text or '')
    for canonical, aliases in _ENTITY_ALIAS_MAP.items():
        if canonical in seen:
            continue
        if any(alias in blob for alias in aliases):
            seen.add(canonical)
            found.append(canonical)
    return found


_KEY_SINGLE_NOUNS = frozenset('画药汤锁袜鞋钱车床裙门茶酒信账')


def _extract_tokens(text):
    raw = str(text or '')
    chunks = re.findall(r'[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}', raw)
    tokens = set()
    for ch in chunks:
        if ch.isascii():
            tokens.add(ch.lower())
        else:
            for i in range(len(ch) - 1):
                bg = ch[i:i + 2]
                if bg not in _STOP_BIGRAMS:
                    tokens.add(bg)
    for c in raw:
        if c in _KEY_SINGLE_NOUNS:
            tokens.add(c)
    return tokens


def _text_similar(a, b):
    ta = _extract_tokens(a)
    tb = _extract_tokens(b)
    if not ta or not tb:
        return False
    inter = len(ta & tb)
    union = len(ta | tb)
    return (inter / max(1, union)) >= 0.78


def _guard_k01_known_by(text, known_by, secrets_unlocked=()):
    if 'K01' in set(secrets_unlocked or ()):
        return list(known_by)
    if _K01_SECRET_RE.search(str(text or '')):
        kept = [w for w in known_by if w in ('徐志北', '沈知韫')]
        if '徐志北' not in kept:
            kept.insert(0, '徐志北')
        return kept
    return list(known_by)


def _default_pending_buffer():
    return {
        'day': 1,
        'location': '',
        'sub_location': '',
        'start_time': '',
        'last_time': '',
        'known_by': [],
        'entities': [],
        'tags': [],
        'turns': 0,
        'facts': [],
    }


def default_memory_store(prologue_text='周二上午，徐家主宅。新的一天刚刚开始。', *,
                         prologue_active=True, known_by=None, location='徐家主宅',
                         sub_location='', day=1, time_str='12:00'):
    clean = strip_prologue_marker(prologue_text)
    clean = _LABEL_RE.sub('', clean).strip()
    kb = _clean_known_by(known_by, default_actors=['徐志北'])
    episodes = []
    next_ep_seq = 1
    if clean:
        episodes.append({
            'id': 'EP-001',
            'day': max(1, _parse_int(day, 1)),
            'time_range': str(time_str or '12:00').strip()[:16],
            'location': str(location or '徐家主宅').strip()[:32],
            'sub_location': str(sub_location or '').strip()[:32],
            'entities': _extract_entities_from_text(clean, kb),
            'known_by': kb,
            'tags': ['开局序幕'] if prologue_active else [],
            'summary': _clean_mem_line(clean, 480),
            'is_prologue': bool(prologue_active),
        })
        next_ep_seq = 2
    return {
        'version': MEMORY_SCHEMA_VERSION,
        'prologue_active': bool(prologue_active and bool(clean)),
        'next_anchor_seq': 1,
        'next_episode_seq': next_ep_seq,
        'next_chronicle_seq': 1,
        'next_era_seq': 1,
        'anchors': [],
        'resolved_anchors': [],
        'episodes': episodes,
        'chronicle': [],
        'eras': [],
        'pending_buffer': _default_pending_buffer(),
    }


def default_layers(prologue_text='周二上午，徐家主宅。新的一天刚刚开始。', *,
                   prologue_active=True, known_by=None, location='徐家主宅',
                   sub_location='', day=1, time_str='12:00'):
    """Alias wrapper returning the Schema v3 three-track memory store."""
    return default_memory_store(
        prologue_text,
        prologue_active=prologue_active,
        known_by=known_by,
        location=location,
        sub_location=sub_location,
        day=day,
        time_str=time_str,
    )


def _clean_anchor_keywords(raw_keywords):
    if isinstance(raw_keywords, str):
        parts = [x.strip() for x in re.split(r'[、,，/|｜\s]+', raw_keywords) if x.strip()]
    elif isinstance(raw_keywords, (list, tuple, set)):
        parts = [str(x).strip() for x in raw_keywords if isinstance(x, str) and str(x).strip()]
    else:
        parts = []
    out = []
    seen = set()
    for p in parts:
        clean_k = _clean_mem_line(p, 16)
        if clean_k and clean_k not in seen:
            seen.add(clean_k)
            out.append(clean_k)
            if len(out) >= MAX_ANCHOR_KEYWORDS:
                break
    return out


def schema_label():
    return f'状态 v{SAVE_SCHEMA_VERSION}、记忆 v{MEMORY_SCHEMA_VERSION}'


def require_schema(raw, expected, label):
    version = raw.get('version') if isinstance(raw, dict) else None
    if type(version) is not int or version != expected:
        raise IncompatibleSaveVersionError(f'{label}版本不匹配，当前需要{schema_label()}。原文件已保留。')


def normalize_memory_store(raw):
    if not isinstance(raw, dict):
        return default_memory_store('', prologue_active=False)
    if 'layers' in raw and 'episodes' not in raw:
        raise IncompatibleSaveVersionError('检测到旧版记忆存档（v1 四层结构），与 Schema v3 不兼容，请通过「重开新档」初始化新存档')
    if 'version' in raw:
        require_schema(raw, MEMORY_SCHEMA_VERSION, '记忆')
    out = default_memory_store('', prologue_active=False)
    out['prologue_active'] = bool(raw.get('prologue_active', False))

    # Two-pass ID assignment for anchors/episodes/chronicle: never clobber existing valid IDs,
    # and never silently truncate oversized legacy saves on load (eviction only happens on append).
    reserved_a = set()
    max_a = 0
    for bucket in ('anchors', 'resolved_anchors'):
        for item in (raw.get(bucket) or []):
            if isinstance(item, dict):
                m = re.fullmatch(r'A-(\d+)', str(item.get('id') or '').strip())
                if m:
                    reserved_a.add(m.group(0))
                    max_a = max(max_a, int(m.group(1)))
    seen_a = set()
    for bucket, dst_key in (('anchors', 'anchors'), ('resolved_anchors', 'resolved_anchors')):
        cleaned = []
        for item in (raw.get(bucket) or []):
            if not isinstance(item, dict):
                continue
            txt = _clean_mem_line(item.get('text') or '', 120)
            if not txt:
                continue
            aid = str(item.get('id') or '').strip()
            m = re.fullmatch(r'A-(\d+)', aid)
            if not m or aid in seen_a:
                max_a += 1
                while f'A-{max_a:03d}' in reserved_a or f'A-{max_a:03d}' in seen_a:
                    max_a += 1
                aid = f'A-{max_a:03d}'
            seen_a.add(aid)
            kind = str(item.get('kind') or 'milestone').strip()
            if kind not in ANCHOR_KINDS:
                kind = 'milestone'
            kb = _clean_known_by(item.get('known_by'), default_actors=['徐志北'])
            raw_status = str(item.get('status') or '').strip().lower()
            if dst_key == 'resolved_anchors':
                status = 'superseded' if raw_status == 'superseded' else 'resolved'
            else:
                status = 'active'
            rec = {
                'id': aid,
                'kind': kind,
                'day': max(1, _parse_int(item.get('day'), 1)),
                'topic_key': _clean_mem_line(item.get('topic_key') or '', 40),
                'keywords': _clean_anchor_keywords(item.get('keywords')),
                'entities': _extract_entities_from_text(txt, item.get('entities') or kb),
                'known_by': kb,
                'status': status,
                'importance': max(1, min(5, _parse_int(item.get('importance'), 3))),
                'pinned': bool(item.get('pinned', False)),
                'last_recalled_round': max(0, _parse_int(item.get('last_recalled_round'), 0)),
                'text': txt,
            }
            if dst_key == 'resolved_anchors' and item.get('superseded_by'):
                sup_id = str(item.get('superseded_by') or '').strip()
                if re.fullmatch(r'A-\d+', sup_id):
                    rec['superseded_by'] = sup_id
            if item.get('note'):
                rec['note'] = _clean_mem_line(item.get('note'), 60)
            cleaned.append(rec)
        out[dst_key] = cleaned
    out['next_anchor_seq'] = max(_parse_int(raw.get('next_anchor_seq'), 1), max_a + 1)

    reserved_ep = set()
    max_ep = 0
    for item in (raw.get('episodes') or []):
        if isinstance(item, dict):
            m = re.fullmatch(r'EP-(\d+)', str(item.get('id') or '').strip())
            if m:
                reserved_ep.add(m.group(0))
                max_ep = max(max_ep, int(m.group(1)))
    seen_ep = set()
    clean_eps = []
    for item in (raw.get('episodes') or []):
        if not isinstance(item, dict):
            continue
        summary = _clean_mem_line(strip_prologue_marker(item.get('summary') or ''), 480)
        if not summary:
            continue
        eid = str(item.get('id') or '').strip()
        m = re.fullmatch(r'EP-(\d+)', eid)
        if not m or eid in seen_ep:
            max_ep += 1
            while f'EP-{max_ep:03d}' in reserved_ep or f'EP-{max_ep:03d}' in seen_ep:
                max_ep += 1
            eid = f'EP-{max_ep:03d}'
        seen_ep.add(eid)
        kb = _clean_known_by(item.get('known_by'), default_actors=['徐志北'])
        raw_tags = item.get('tags') if isinstance(item.get('tags'), list) else []
        clean_tags = list(dict.fromkeys(_clean_mem_line(t, 16) for t in raw_tags if _clean_mem_line(t, 16)))[:6]
        clean_eps.append({
            'id': eid,
            'day': max(1, _parse_int(item.get('day'), 1)),
            'time_range': _clean_mem_line(item.get('time_range') or '', 20),
            'location': _clean_mem_line(item.get('location') or '', 32),
            'sub_location': _clean_mem_line(item.get('sub_location') or '', 32),
            'entities': _extract_entities_from_text(summary, item.get('entities') or kb),
            'known_by': kb,
            'tags': clean_tags,
            'summary': summary,
            'is_prologue': bool(item.get('is_prologue', False)),
        })
    out['episodes'] = clean_eps
    out['next_episode_seq'] = max(_parse_int(raw.get('next_episode_seq'), 1), max_ep + 1)

    reserved_ch = set()
    max_ch = 0
    for item in (raw.get('chronicle') or []):
        if isinstance(item, dict):
            m = re.fullmatch(r'CH-(\d+)', str(item.get('id') or '').strip())
            if m:
                reserved_ch.add(m.group(0))
                max_ch = max(max_ch, int(m.group(1)))
    seen_ch = set()
    clean_ch = []
    for item in (raw.get('chronicle') or []):
        if not isinstance(item, dict):
            continue
        pub = _clean_mem_line(item.get('public') or '', 300)
        raw_views = item.get('views') if isinstance(item.get('views'), dict) else {}
        views = {}
        for wk, wv in raw_views.items():
            wname = str(wk or '').strip()
            wtxt = _clean_mem_line(wv, 160)
            if wname in _VALID_MEMORY_ACTORS and wtxt:
                views[wname] = wtxt
        if not pub and not views:
            continue
        cid = str(item.get('id') or '').strip()
        m = re.fullmatch(r'CH-(\d+)', cid)
        if not m or cid in seen_ch:
            max_ch += 1
            while f'CH-{max_ch:02d}' in reserved_ch or f'CH-{max_ch:02d}' in seen_ch:
                max_ch += 1
            cid = f'CH-{max_ch:02d}'
        seen_ch.add(cid)
        dr = item.get('day_range')
        if isinstance(dr, list) and len(dr) == 2:
            d0 = max(1, _parse_int(dr[0], 1))
            d1 = max(d0, _parse_int(dr[1], d0))
        else:
            d0, d1 = 1, 1
        er = item.get('episode_range')
        ep_rng = [str(er[0])[:16], str(er[1])[:16]] if isinstance(er, list) and len(er) == 2 else ['', '']
        clean_ch.append({
            'id': cid,
            'day_range': [d0, d1],
            'episode_range': ep_rng,
            'entities': _extract_entities_from_text(pub + ' ' + ' '.join(views.values()), item.get('entities') or ()),
            'public': pub,
            'views': views,
        })
    out['chronicle'] = clean_ch
    out['next_chronicle_seq'] = max(_parse_int(raw.get('next_chronicle_seq'), 1), max_ch + 1)

    reserved_era = set()
    max_era = 0
    raw_eras_list = raw.get('eras') if isinstance(raw.get('eras'), list) else []
    for item in raw_eras_list:
        if isinstance(item, dict):
            m = re.fullmatch(r'ERA-(\d+)', str(item.get('id') or '').strip())
            if m:
                reserved_era.add(m.group(0))
                max_era = max(max_era, int(m.group(1)))
    seen_era = set()
    clean_eras = []
    for item in raw_eras_list:
        if not isinstance(item, dict):
            continue
        pub = _clean_mem_line(item.get('public') or '', 320)
        raw_views = item.get('views') if isinstance(item.get('views'), dict) else {}
        views = {}
        for wk, wv in raw_views.items():
            wname = str(wk or '').strip()
            wtxt = _clean_mem_line(wv, 180)
            if wname in _VALID_MEMORY_ACTORS and wtxt:
                views[wname] = wtxt
        if not pub and not views:
            continue
        eid = str(item.get('id') or '').strip()
        m = re.fullmatch(r'ERA-(\d+)', eid)
        if not m or eid in seen_era:
            max_era += 1
            while f'ERA-{max_era:02d}' in reserved_era or f'ERA-{max_era:02d}' in seen_era:
                max_era += 1
            eid = f'ERA-{max_era:02d}'
        seen_era.add(eid)
        dr = item.get('day_range')
        if isinstance(dr, list) and len(dr) == 2:
            d0 = max(1, _parse_int(dr[0], 1))
            d1 = max(d0, _parse_int(dr[1], d0))
        else:
            d0, d1 = 1, 1
        cr = item.get('chapter_range')
        ch_rng = [str(cr[0])[:16], str(cr[1])[:16]] if isinstance(cr, list) and len(cr) == 2 else ['', '']
        clean_eras.append({
            'id': eid,
            'day_range': [d0, d1],
            'chapter_range': ch_rng,
            'entities': _extract_entities_from_text(pub + ' ' + ' '.join(views.values()), item.get('entities') or ()),
            'public': pub,
            'views': views,
        })
    out['eras'] = clean_eras
    out['next_era_seq'] = max(_parse_int(raw.get('next_era_seq'), 1), max_era + 1)

    pb = raw.get('pending_buffer') if isinstance(raw.get('pending_buffer'), dict) else {}
    clean_facts = [_clean_mem_line(f, 180) for f in (pb.get('facts') or []) if _clean_mem_line(f, 180)]
    if clean_facts:
        pb_kb = _clean_known_by(pb.get('known_by'), default_actors=['徐志北'])
        out['pending_buffer'] = {
            'day': max(1, _parse_int(pb.get('day'), 1)),
            'location': _clean_mem_line(pb.get('location') or '', 32),
            'sub_location': _clean_mem_line(pb.get('sub_location') or '', 32),
            'start_time': _clean_mem_line(pb.get('start_time') or '', 12),
            'last_time': _clean_mem_line(pb.get('last_time') or '', 12),
            'known_by': pb_kb,
            'entities': _extract_entities_from_text(' '.join(clean_facts), pb.get('entities') or pb_kb),
            'tags': list(dict.fromkeys(_clean_mem_line(t, 16) for t in (pb.get('tags') or []) if _clean_mem_line(t, 16)))[:6],
            'turns': max(len(clean_facts), _parse_int(pb.get('turns'), len(clean_facts))),
            'facts': clean_facts[-PENDING_FLUSH_MAX_FACTS:],
        }
    return out


def needs_chronicle_archive(mem_store):
    ms = normalize_memory_store(mem_store)
    non_prologue = [ep for ep in ms['episodes'] if not ep.get('is_prologue')]
    return len(non_prologue) >= MAX_HOT_EPISODES


def chronicle_archive_batch(mem_store):
    ms = normalize_memory_store(mem_store)
    non_prologue = [ep for ep in ms['episodes'] if not ep.get('is_prologue')]
    if len(non_prologue) < MAX_HOT_EPISODES:
        return []
    return copy.deepcopy(non_prologue[:ARCHIVE_BATCH_EPISODES])


def era_archive_batch(mem_store):
    """Return oldest ERA_ARCHIVE_BATCH (4) chronicle chapters when chronicle reaches MAX_CHRONICLE_CHAPTERS (16)."""
    ms = normalize_memory_store(mem_store)
    if len(ms['chronicle']) < MAX_CHRONICLE_CHAPTERS:
        return []
    return copy.deepcopy(ms['chronicle'][:ERA_ARCHIVE_BATCH])


def _append_era_summary(ms, batch, *, public_text='', views=None, secrets_unlocked=()):
    if not batch:
        return None
    d0 = min((c.get('day_range') or [1, 1])[0] for c in batch)
    d1 = max((c.get('day_range') or [1, 1])[1] for c in batch)
    ch_rng = [str(batch[0].get('id') or ''), str(batch[-1].get('id') or '')]
    all_ents = []
    for ch in batch:
        for e in ch.get('entities') or ():
            if e not in all_ents:
                all_ents.append(e)
    k01_open = 'K01' in set(secrets_unlocked or ())
    pub = _clean_mem_line(public_text or '', 300)
    if pub and not k01_open and _K01_SECRET_RE.search(pub):
        pub = ''
    clean_views = {}
    if isinstance(views, dict):
        for wk, wv in views.items():
            wname = str(wk or '').strip()
            wtxt = _clean_mem_line(wv, 160)
            if wname in _VALID_MEMORY_ACTORS and wtxt:
                if not k01_open and wname not in ('徐志北', '沈知韫') and _K01_SECRET_RE.search(wtxt):
                    continue
                clean_views[wname] = wtxt
    if not pub and not clean_views:
        pub_bits = []
        priv_bits = {}
        for ch in batch:
            cpub = _clean_mem_line(ch.get('public') or '', 72)
            if cpub:
                pub_bits.append(f"D{ch['day_range'][0]}-{ch['day_range'][1]}:{cpub}")
            for wk, wv in (ch.get('views') or {}).items():
                snip = _clean_mem_line(wv, 48)
                if snip:
                    priv_bits.setdefault(wk, []).append(snip)
        pub = ('；'.join(pub_bits))[:300]
        for wk, arr in priv_bits.items():
            clean_views[wk] = ('；'.join(arr))[:160]
    era_id = f"ERA-{ms['next_era_seq']:02d}"
    ms['next_era_seq'] += 1
    era = {
        'id': era_id,
        'day_range': [d0, d1],
        'chapter_range': ch_rng,
        'entities': all_ents,
        'public': pub,
        'views': clean_views,
    }
    ms['eras'].append(era)
    consumed_ids = {c['id'] for c in batch}
    ms['chronicle'] = [c for c in ms['chronicle'] if c['id'] not in consumed_ids]
    # Keep at most MAX_ERAS (8) rolling era volumes (compact oldest pair only if > 8 eras, ~300+ episodes)
    while len(ms['eras']) > MAX_ERAS:
        e0 = ms['eras'].pop(0)
        e1 = ms['eras'][0]
        e1['day_range'] = [min(e0['day_range'][0], e1['day_range'][0]), max(e0['day_range'][1], e1['day_range'][1])]
        e1['chapter_range'] = [e0['chapter_range'][0], e1['chapter_range'][1]]
        e1['entities'] = list(dict.fromkeys((e0.get('entities') or []) + (e1.get('entities') or [])))
        e1['public'] = _clean_mem_line('；'.join(x for x in (e0.get('public', '')[:145], e1.get('public', '')[:145]) if x), 300)
        merged_v = {}
        for wk in set((e0.get('views') or {}).keys()) | set((e1.get('views') or {}).keys()):
            merged_v[wk] = _clean_mem_line('；'.join(x for x in ((e0.get('views') or {}).get(wk, '')[:75], (e1.get('views') or {}).get(wk, '')[:75]) if x), 160)
        e1['views'] = merged_v
    return era


def _seal_pending_buffer(ms, secrets_unlocked=()):
    pb = ms.get('pending_buffer') or _default_pending_buffer()
    facts = [f for f in (pb.get('facts') or []) if f]
    if not facts:
        ms['pending_buffer'] = _default_pending_buffer()
        return None
    summary = '；'.join(facts)[:460]
    t0 = pb.get('start_time') or ''
    t1 = pb.get('last_time') or ''
    trange = t0 if (not t1 or t0 == t1) else f'{t0}-{t1}'
    kb = _guard_k01_known_by(summary, _clean_known_by(pb.get('known_by')), secrets_unlocked)
    ep_id = f"EP-{ms['next_episode_seq']:03d}"
    ms['next_episode_seq'] += 1
    ep = {
        'id': ep_id,
        'day': max(1, _parse_int(pb.get('day'), 1)),
        'time_range': trange,
        'location': pb.get('location') or '',
        'sub_location': pb.get('sub_location') or '',
        'entities': _extract_entities_from_text(summary, list(pb.get('entities') or ()) + kb),
        'known_by': kb,
        'tags': list(pb.get('tags') or ())[:6],
        'summary': summary,
        'is_prologue': False,
    }
    ms['episodes'].append(ep)
    ms['pending_buffer'] = _default_pending_buffer()
    return ep


def _append_chronicle_chapter(ms, batch, *, public_text='', views=None, secrets_unlocked=()):
    if not batch:
        return None
    days = [max(1, _parse_int(ep.get('day'), 1)) for ep in batch]
    d0, d1 = min(days), max(days)
    ep_rng = [batch[0]['id'], batch[-1]['id']]
    all_ents = []
    for ep in batch:
        for e in (ep.get('entities') or ()):
            if e not in all_ents:
                all_ents.append(e)
    pub = _clean_mem_line(public_text, 280)
    if 'K01' not in set(secrets_unlocked or ()) and _K01_SECRET_RE.search(pub):
        pub = _K01_SECRET_RE.sub('家族事务', pub)
    clean_views = {}
    if isinstance(views, dict):
        for wk, wv in views.items():
            wname = str(wk or '').strip()
            wtxt = _clean_mem_line(wv, 140)
            if wname not in _VALID_MEMORY_ACTORS or not wtxt:
                continue
            if 'K01' not in set(secrets_unlocked or ()) and wname not in ('徐志北', '沈知韫') and _K01_SECRET_RE.search(wtxt):
                continue
            clean_views[wname] = wtxt
    if not pub and not clean_views:
        # Deterministic fallback digest grouped by public vs private actor witnesses
        pub_bits = []
        priv_bits = {}
        for ep in batch:
            kb = ep.get('known_by') or ['徐志北']
            snippet = _clean_mem_line(ep.get('summary') or '', 52)
            if not snippet:
                continue
            others = [w for w in kb if w != '徐志北']
            # Any multi-character household/group scene (>=2 non-host actors) contributes to public chronicle,
            # avoiding empty boilerplate public lines when offstage 徐承邺 isn't in the room.
            if len(others) >= 2:
                pub_bits.append(f"D{ep['day']}:{snippet}")
            elif others:
                for w in others:
                    priv_bits.setdefault(w, []).append(f"D{ep['day']}:{snippet}")
            else:
                priv_bits.setdefault('徐志北', []).append(f"D{ep['day']}:{snippet}")
        pub = ('；'.join(pub_bits))[:260]
        if not pub:
            # Synthesize a non-empty concise public header from location/day/actors instead of meaningless boilerplate
            locs = list(dict.fromkeys(str(ep.get('location') or '') for ep in batch if ep.get('location')))[:3]
            loc_str = '、'.join(locs) or '宅内各处'
            pub = _clean_mem_line(f"第{d0}-{d1}天往返{loc_str}推进多条支线（共{len(batch)}幕，详见分线纪要）。", 260)
        for k, arr in priv_bits.items():
            clean_views[k] = ('；'.join(arr))[:140]

    ch_id = f"CH-{ms['next_chronicle_seq']:02d}"
    ms['next_chronicle_seq'] += 1
    chapter = {
        'id': ch_id,
        'day_range': [d0, d1],
        'episode_range': ep_rng,
        'entities': all_ents,
        'public': pub,
        'views': clean_views,
    }
    ms['chronicle'].append(chapter)
    consumed_ids = {ep['id'] for ep in batch}
    ms['episodes'] = [ep for ep in ms['episodes'] if ep['id'] not in consumed_ids]

    # Only run deterministic era folding if chronicle exceeds HARD_MAX_CHRONICLE (20) without Stage 2 era_digest
    while len(ms['chronicle']) > HARD_MAX_CHRONICLE:
        _append_era_summary(ms, ms['chronicle'][:ERA_ARCHIVE_BATCH], secrets_unlocked=secrets_unlocked)
    return chapter


_ANCHOR_COVERT_CUE_RE = re.compile(
    r'偷窥|暗中|窃听|截获|背地|隐去|未察觉|仍误认|仍深信|未觉|瞒着|私下派|密档|替身|傀儡|眼罩下'
)
_ANCHOR_KW_QUOTE_RE = re.compile(r'[「《『]([^」》』]{2,12})[」》』]')
_ANCHOR_KW_TERM_RE = re.compile(
    r'红签并购(?:案)?|并购(?:案|盲区|估值)?|对赌(?:线|条款)?|不可抗力|豁免期|7天|供应链|溢价回购|'
    r'青年画展|画展|构图草稿|手稿|终审|美院|工作室|赞助|'
    r'闭门风控会|风控(?:会)?|过桥(?:资金|口子)?|深圳(?:流水|账目|对账|复核|补录)?|封账|董事会|联名动议|九楼|假补录|卷宗|'
    r'林秘书|周老|世交长辈|票据案|母债|抵押|投名状|饭局|家宴|岩茶|礼单|礼盒|'
    r'遗嘱|继承权|千亿家产|危险期|受孕|内射|怀孕|绝顶|眼罩|薄茧|腰封|丝带|黑丝|暗香座|视界中枢|听扣|监听|替身|契偶'
)
_ANCHOR_KW_STOP = frozenset({
    '徐志北', '沈知韫', '苏婉青', '徐念薇', '徐承邺', '志北', '知韫', '婉青', '念薇', '承邺',
    '小叔子', '小叔', '母亲', '妈妈', '嫂子', '大哥', '二姐', '姐姐', '丈夫', '老公', '婆婆',
    '第1日', '第2日', '第3日', '第4日', '第5日', '今日', '明早', '今晚', '随后', '彻底', '主动',
    '防线', '失守', '依恋', '委屈', '卸防', '顺从', '继续', '已经', '自己', '对方', '彼此',
})


def _auto_extract_anchor_keywords(text, explicit=None):
    """Zero-dependency extractor producing 2..6 high-signal Chinese/ASCII keywords for anchor recall."""
    out = _clean_anchor_keywords(explicit)
    seen = set(out)
    blob = str(text or '')

    def _add(cand):
        c = _clean_mem_line(cand, 16)
        if not c or len(c) < 2 or c in seen or c in _ANCHOR_KW_STOP:
            return
        if c in _VALID_MEMORY_ACTORS:
            return
        seen.add(c)
        out.append(c)

    for m in _ANCHOR_KW_QUOTE_RE.finditer(blob):
        _add(m.group(1))
        if len(out) >= MAX_ANCHOR_KEYWORDS:
            return out[:MAX_ANCHOR_KEYWORDS]
    for m in _ANCHOR_KW_TERM_RE.finditer(blob):
        _add(m.group(0))
        if len(out) >= MAX_ANCHOR_KEYWORDS:
            return out[:MAX_ANCHOR_KEYWORDS]
    if len(out) < 3:
        for ch in re.findall(r'[A-Za-z0-9_-]{3,14}|[\u4e00-\u9fff]{2,5}', blob):
            if ch in _ANCHOR_KW_STOP or ch in _STOP_BIGRAMS:
                continue
            if any(act in ch for act in _VALID_MEMORY_ACTORS):
                continue
            _add(ch)
            if len(out) >= 4:
                break
    return out[:MAX_ANCHOR_KEYWORDS]


def _fourgram_overlap(text_a, text_b):
    """Compute character 4-gram overlap ratio relative to the shorter string (for EP/Anchor dedup)."""
    sa = re.sub(r'\s+', '', str(text_a or ''))
    sb = re.sub(r'\s+', '', str(text_b or ''))
    if len(sa) < 4 or len(sb) < 4:
        return 0.0
    ga = {sa[i:i + 4] for i in range(len(sa) - 3)}
    gb = {sb[i:i + 4] for i in range(len(sb) - 3)}
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / float(min(len(ga), len(gb)))


def _archive_anchor_item(ms, idx, *, status='resolved', superseded_by='', note=''):
    if idx is None or not (0 <= idx < len(ms['anchors'])):
        return None
    item = ms['anchors'].pop(idx)
    item['status'] = 'superseded' if status == 'superseded' else 'resolved'
    if superseded_by and re.fullmatch(r'A-\d+', str(superseded_by)):
        item['superseded_by'] = str(superseded_by)
    clean_note = _clean_mem_line(note or '', 60)
    if clean_note:
        item['note'] = clean_note
    ms['resolved_anchors'].append(item)
    ms['resolved_anchors'] = ms['resolved_anchors'][-MAX_RESOLVED_ANCHORS:]
    return item


def record_memory_turn(mem_store, *, fact='', anchor_ops=None, chronicle_digest=None,
                       era_digest=None, day=1, time_str='', location='', sub_location='',
                       known_by=None, entities=None, tags=None,
                       day_crossed=False, overnight=False, secrets_unlocked=(),
                       blinded_actors=(), remote_participants=(), max_anchor_ops=3,
                       current_round=0, fact_max_chars=180):
    """Atomically record one committed turn into the Schema v4 three-track+era memory store."""
    ms = normalize_memory_store(mem_store)
    cur_day = max(1, _parse_int(day, 1))
    cur_round = max(0, _parse_int(current_round, 0))
    cur_time = _clean_mem_line(time_str or '', 12)
    cur_loc = _clean_mem_line(location or '', 32)
    cur_sub = _clean_mem_line(sub_location or '', 32)
    cur_kb = _clean_known_by(known_by, default_actors=['徐志北'])
    blinded_set = {str(x).strip() for x in (blinded_actors or ()) if str(x).strip()}
    unblinded_kb = [w for w in cur_kb if w == '徐志北' or w not in blinded_set]
    remote_set = {str(x).strip() for x in (remote_participants or ()) if str(x).strip() in _VALID_MEMORY_ACTORS}
    clean_fact = _clean_mem_line(strip_prologue_marker(fact or ''), max(180, int(fact_max_chars or 180)))
    ops = [op for op in (anchor_ops or ()) if isinstance(op, dict)]
    ops_limit = max(3, int(max_anchor_ops or 3))

    # Clear literary prologue marker cleanly once the first real story memory arrives
    if ms.get('prologue_active') and (clean_fact or ops):
        ms['prologue_active'] = False
        ms['episodes'] = [ep for ep in ms['episodes'] if not ep.get('is_prologue')]

    # 1. Seal pending_buffer if scene/day/witness boundary changed or capacity reached
    pb = ms['pending_buffer']
    if pb.get('facts'):
        pb_kb_set = set(pb.get('known_by') or ())
        cur_kb_set = set(cur_kb)
        projected_chars = sum(len(f) for f in pb['facts']) + len(clean_fact)
        boundary_crossed = bool(
            day_crossed
            or overnight
            or (pb.get('day') and pb['day'] != cur_day)
            or (pb.get('location') and cur_loc and pb['location'] != cur_loc)
            or (pb_kb_set and cur_kb_set and pb_kb_set != cur_kb_set)
            or (clean_fact and (len(pb['facts']) >= PENDING_FLUSH_MAX_FACTS or projected_chars > PENDING_FLUSH_MAX_CHARS))
        )
        if boundary_crossed:
            _seal_pending_buffer(ms, secrets_unlocked=secrets_unlocked)
            pb = ms['pending_buffer']

    # 2. Append new turn fact into pending_buffer (deduped)
    if clean_fact:
        fact_kb = _guard_k01_known_by(clean_fact, unblinded_kb, secrets_unlocked)
        if pb.get('facts') and set(pb.get('known_by') or ()) != set(fact_kb):
            _seal_pending_buffer(ms, secrets_unlocked=secrets_unlocked)
            pb = ms['pending_buffer']
        norm_new = re.sub(r'\s+', '', clean_fact)
        if not any(norm_new in re.sub(r'\s+', '', old) for old in pb['facts']):
            if not pb['facts']:
                pb['day'] = cur_day
                pb['location'] = cur_loc
                pb['sub_location'] = cur_sub
                pb['start_time'] = cur_time
                pb['known_by'] = fact_kb
            elif cur_sub:
                pb['sub_location'] = cur_sub
            pb['last_time'] = cur_time or pb.get('last_time') or ''
            pb['facts'].append(clean_fact)
            pb['turns'] = int(pb.get('turns') or 0) + 1
            pb['entities'] = _extract_entities_from_text(
                clean_fact, list(pb.get('entities') or ()) + list(entities or ()) + fact_kb
            )
            pb['tags'] = list(dict.fromkeys(list(pb.get('tags') or ()) + [_clean_mem_line(t, 16) for t in (tags or ()) if _clean_mem_line(t, 16)]))[:6]
        if overnight or day_crossed:
            _seal_pending_buffer(ms, secrets_unlocked=secrets_unlocked)

    # 3. Apply atomic anchor_ops (ADD / SUPERSEDE / UPDATE / RESOLVE / SHARE)
    allowed_kb_all = set(unblinded_kb) | remote_set
    for op in ops[:ops_limit]:
        act = str(op.get('op') or '').strip().lower()
        if act in ('add', 'supersede'):
            atxt = _clean_mem_line(op.get('text') or '', 110)
            if not atxt:
                continue
            kind = str(op.get('kind') or 'milestone').strip()
            if kind not in ANCHOR_KINDS:
                kind = 'milestone'
            imp = max(1, min(5, _parse_int(op.get('importance'), 3)))
            is_pinned = bool(op.get('pinned', False))
            topic_key = _clean_mem_line(op.get('topic_key') or '', 40)
            keywords = _auto_extract_anchor_keywords(atxt, op.get('keywords'))
            is_covert_text = bool(_ANCHOR_COVERT_CUE_RE.search(atxt))
            # Deterministic epistemic known_by completion (fixes missing on-stage heroine witnesses & preserves remote phone participants)
            if op.get('private_host') is True or (kind == 'secret' and op.get('known_by') == ['徐志北']):
                akb = ['徐志北']
            elif op.get('trusted_known_by') is True and isinstance(op.get('known_by'), list) and op['known_by']:
                akb = _clean_known_by(op['known_by'])
            elif kind == 'secret':
                if isinstance(op.get('known_by'), list) and op['known_by']:
                    scoped = [w for w in op['known_by'] if w in allowed_kb_all]
                    akb = _clean_known_by(scoped or ['徐志北'])
                else:
                    akb = ['徐志北']
            else:
                # Non-secret anchor: default to all unblinded on-stage witnesses unless explicitly covert
                if isinstance(op.get('known_by'), list) and op['known_by']:
                    scoped = [w for w in op['known_by'] if w in allowed_kb_all]
                    akb = _clean_known_by(scoped or ['徐志北'])
                else:
                    akb = ['徐志北'] if is_covert_text else list(unblinded_kb)
            akb = _guard_k01_known_by(atxt, akb, secrets_unlocked)
            ents = _extract_entities_from_text(atxt, list(op.get('entities') or ()) + akb)
            replace_ids = {
                str(rid).strip()
                for rid in (op.get('replaces') or ([op.get('id')] if act == 'supersede' and op.get('id') else []))
                if isinstance(rid, str) and re.fullmatch(r'A-\d+', rid.strip())
            }
            # Semantic dedup (only if not explicitly superseding; distinct non-empty topic_keys are never merged by fuzzy text)
            dup = None
            if not replace_ids:
                dup = next(
                    (
                        a for a in ms['anchors']
                        if (topic_key and a.get('topic_key') == topic_key)
                        or (
                            not (topic_key and a.get('topic_key') and a.get('topic_key') != topic_key)
                            and not (a.get('pinned') and topic_key and a.get('topic_key') != topic_key)
                            and not topic_key.startswith('body.')
                            and not a.get('topic_key', '').startswith('body.')
                            and a['kind'] == kind
                            and _text_similar(a['text'], atxt)
                        )
                    ),
                    None,
                )
            if dup is not None:
                dup['text'] = atxt
                dup['day'] = cur_day
                dup['importance'] = max(dup['importance'], imp)
                dup['pinned'] = bool(dup.get('pinned') or is_pinned)
                if cur_round > 0:
                    dup['last_recalled_round'] = max(int(dup.get('last_recalled_round') or 0), cur_round)
                if topic_key:
                    dup['topic_key'] = topic_key
                dup['keywords'] = _auto_extract_anchor_keywords(atxt, keywords)
                # Preserve existing witnesses via union instead of overwriting and dropping absent knowers
                dup['known_by'] = _guard_k01_known_by(atxt, _clean_known_by(list(dup.get('known_by') or ['徐志北']) + akb), secrets_unlocked)
                dup['entities'] = list(dict.fromkeys(dup['entities'] + ents))
                new_aid = dup['id']
            else:
                new_aid = f"A-{ms['next_anchor_seq']:03d}"
                ms['next_anchor_seq'] += 1
                ms['anchors'].append({
                    'id': new_aid,
                    'kind': kind,
                    'day': cur_day,
                    'topic_key': topic_key,
                    'keywords': keywords,
                    'entities': ents,
                    'known_by': akb,
                    'status': 'active',
                    'importance': imp,
                    'pinned': is_pinned,
                    'last_recalled_round': cur_round,
                    'text': atxt,
                })
                # Supersede explicitly replaced IDs or matching topic_key predecessors
                sup_note = _clean_mem_line(op.get('note') or f'已由 {new_aid} 演进替代', 60)
                for idx_old in range(len(ms['anchors']) - 2, -1, -1):
                    cand = ms['anchors'][idx_old]
                    if cand['id'] in replace_ids or (topic_key and cand.get('topic_key') == topic_key):
                        _archive_anchor_item(ms, idx_old, status='superseded', superseded_by=new_aid, note=sup_note)
                # Anti-bloat safety valve: at most 3 active non-pinned milestones per (day, non-host cast)
                if kind == 'milestone':
                    hero_sig = frozenset(e for e in ents if e != '徐志北')
                    if hero_sig:
                        same_day_idxs = [
                            i for i, a in enumerate(ms['anchors'])
                            if a['id'] != new_aid and not a.get('pinned') and a['kind'] == 'milestone' and a['day'] == cur_day
                            and frozenset(e for e in a.get('entities', ()) if e != '徐志北') == hero_sig
                        ]
                        while len(same_day_idxs) >= 3:
                            victim_i = min(same_day_idxs, key=lambda i: (ms['anchors'][i]['importance'], i))
                            _archive_anchor_item(
                                ms, victim_i,
                                status='superseded',
                                superseded_by=new_aid,
                                note='同日同场景阶段里程碑自动归并',
                            )
                            same_day_idxs = [
                                i for i, a in enumerate(ms['anchors'])
                                if a['id'] != new_aid and not a.get('pinned') and a['kind'] == 'milestone' and a['day'] == cur_day
                                and frozenset(e for e in a.get('entities', ()) if e != '徐志北') == hero_sig
                            ]
        elif act == 'update':
            aid = str(op.get('id') or '').strip()
            target = next((a for a in ms['anchors'] if a['id'] == aid), None)
            if target is not None:
                atxt = _clean_mem_line(op.get('text') or '', 110)
                if atxt:
                    # Preserve existing offstage witnesses when updating anchor text; never strip absent knowers.
                    target['known_by'] = _clean_known_by(list(target.get('known_by') or ['徐志北']), default_actors=['徐志北'])
                    target['text'] = atxt
                    target['day'] = cur_day
                    if 'importance' in op:
                        target['importance'] = max(1, min(5, _parse_int(op.get('importance'), target['importance'])))
                    if op.get('topic_key'):
                        target['topic_key'] = _clean_mem_line(op['topic_key'], 40)
                    target['keywords'] = _auto_extract_anchor_keywords(
                        atxt, _clean_anchor_keywords(op.get('keywords'))
                    )
                    if isinstance(op.get('add_known_by'), list):
                        add_kb = [w for w in op['add_known_by'] if w in set(unblinded_kb)]
                        target['known_by'] = _clean_known_by(list(target['known_by']) + add_kb)
                    target['known_by'] = _guard_k01_known_by(target['text'], target['known_by'], secrets_unlocked)
                    target['entities'] = _extract_entities_from_text(target['text'], target['entities'])
        elif act == 'share':
            target_ids = set()
            if isinstance(op.get('id'), str) and re.fullmatch(r'A-\d+', op['id'].strip()):
                target_ids.add(op['id'].strip())
            if isinstance(op.get('ids'), list):
                for rid in op['ids']:
                    if isinstance(rid, str) and re.fullmatch(r'A-\d+', rid.strip()):
                        target_ids.add(rid.strip())
            add_kb = [w for w in (op.get('add_known_by') or ()) if isinstance(w, str) and w.strip() in set(unblinded_kb)]
            if target_ids and add_kb:
                for a in ms['anchors']:
                    if a['id'] in target_ids:
                        merged_kb = _clean_known_by(list(a.get('known_by') or ['徐志北']) + add_kb)
                        a['known_by'] = _guard_k01_known_by(a['text'], merged_kb, secrets_unlocked)
        elif act == 'resolve':
            aid = str(op.get('id') or '').strip()
            idx = next((i for i, a in enumerate(ms['anchors']) if a['id'] == aid), None)
            if idx is not None:
                _archive_anchor_item(ms, idx, status='resolved', note=op.get('note') or '')

    # Enforce MAX_ACTIVE_ANCHORS cap (pinned milestones immune; LRU last_recalled_round protects frequently referenced anchors)
    while len(ms['anchors']) > MAX_ACTIVE_ANCHORS:
        evictable = [i for i, a in enumerate(ms['anchors']) if not a.get('pinned')]
        pool_idxs = evictable if evictable else list(range(len(ms['anchors'])))
        victim_idx = min(
            pool_idxs,
            key=lambda i: (
                1 if ms['anchors'][i].get('pinned') else 0,
                ms['anchors'][i]['importance'] + (1 if ms['anchors'][i]['kind'] in ('clue', 'secret', 'promise') else 0),
                int(ms['anchors'][i].get('last_recalled_round') or 0),
                ms['anchors'][i]['day'],
                i,
            ),
        )
        _archive_anchor_item(ms, victim_idx, status='resolved', note='活跃池达上限自动归档')

    # 4. Low-frequency chronicle archival (require >= MAX_HOT_EPISODES for Stage 2 digest; safety valve > HARD_MAX_EPISODES)
    if isinstance(chronicle_digest, dict) and (chronicle_digest.get('public') or chronicle_digest.get('views')):
        non_pro = [ep for ep in ms['episodes'] if not ep.get('is_prologue')]
        if len(non_pro) >= MAX_HOT_EPISODES:
            batch = non_pro[:ARCHIVE_BATCH_EPISODES]
            _append_chronicle_chapter(
                ms, batch,
                public_text=chronicle_digest.get('public') or '',
                views=chronicle_digest.get('views'),
                secrets_unlocked=secrets_unlocked,
            )
    non_pro_after = [ep for ep in ms['episodes'] if not ep.get('is_prologue')]
    while len(non_pro_after) > HARD_MAX_EPISODES:
        batch = non_pro_after[:ARCHIVE_BATCH_EPISODES]
        _append_chronicle_chapter(ms, batch, secrets_unlocked=secrets_unlocked)
        non_pro_after = [ep for ep in ms['episodes'] if not ep.get('is_prologue')]

    # 5. Ultra-low-frequency Era volume compression (oldest 4 chapters -> 1 Era when chronicle >= MAX_CHRONICLE_CHAPTERS)
    if isinstance(era_digest, dict) and (era_digest.get('public') or era_digest.get('views')):
        if len(ms['chronicle']) >= MAX_CHRONICLE_CHAPTERS:
            _append_era_summary(
                ms,
                ms['chronicle'][:ERA_ARCHIVE_BATCH],
                public_text=era_digest.get('public') or '',
                views=era_digest.get('views'),
                secrets_unlocked=secrets_unlocked,
            )
    while len(ms['chronicle']) > HARD_MAX_CHRONICLE:
        _append_era_summary(ms, ms['chronicle'][:ERA_ARCHIVE_BATCH], secrets_unlocked=secrets_unlocked)

    return ms


def build_stage2_anchor_catalog_index(mem_store, excluded_ids=(), *, cast=(), body_context=True, max_items=40):
    """Compact ID+kind+14-char head catalog for active anchors ranked outside Stage 2's top detailed slice."""
    ms = normalize_memory_store(mem_store)
    excl = set(excluded_ids or ())
    cast_set = {c for c in (cast or ()) if c in _VALID_MEMORY_ACTORS and c != '徐志北'}
    out = []
    for a in ms['anchors']:
        if a['id'] in excl:
            continue
        if a['topic_key'].startswith('body.') and (not body_context or len(cast_set) != 1 or not cast_set.issubset(a['known_by'])):
            continue
        out.append({'id': a['id'], 'kind': a['kind'], 'head': str(a['text'])[:14]})
        if len(out) >= max(1, int(max_items or 40)):
            break
    return out


def select_stage2_anchors(mem_store, *, cast=(), query='', text='', max_count=24, body_context=True):
    """Project active anchors down to a high-signal subset (default <=24) for Stage 2 settlement.

    Prioritizes: (1) query/prose keyword hits, (2) on-stage cast relevance, (3) 5 newest anchors,
    (4) pinned & high-importance unresolved global clues/secrets.
    """
    ms = normalize_memory_store(mem_store)
    anchors = list(ms['anchors'])
    if not anchors:
        return []
    cap = max(4, int(max_count or 24))
    cast_set = {c for c in (cast or ()) if c in _VALID_MEMORY_ACTORS and c != '徐志北'}
    probe_raw = f"{query or ''} {text or ''}".strip()
    probe_tokens = _extract_tokens(probe_raw)
    newest_ids = {a['id'] for a in anchors[-5:]}

    scored = []
    for idx, a in enumerate(anchors):
        if a['topic_key'].startswith('body.') and (not body_context or len(cast_set) != 1 or not cast_set.issubset(a['known_by'])):
            continue
        kws = a.get('keywords') or []
        kw_hits = sum(1 for kw in kws if kw and kw in probe_raw)
        toks = _extract_tokens(a['text'] + ' ' + ' '.join(kws))
        lex_hits = len(probe_tokens & toks) if probe_tokens else 0
        in_cast = bool((set(a.get('entities') or ()) - {'徐志北'}) & cast_set)
        is_newest = a['id'] in newest_ids
        is_core = a['importance'] >= 4 and a['kind'] in ('clue', 'secret', 'promise')
        rank = (
            1 if kw_hits > 0 else 0,
            kw_hits * 2 + min(4, lex_hits),
            1 if is_newest else 0,
            1 if in_cast else 0,
            1 if is_core else 0,
            a['importance'],
            a['day'],
            idx,
        )
        scored.append((rank, a))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    picked = [a for _, a in scored[:cap]]
    return [
        {
            'id': a['id'],
            'kind': a['kind'],
            'day': a['day'],
            'importance': a['importance'],
            'topic_key': a.get('topic_key') or '',
            'keywords': list(a.get('keywords') or []),
            'text': a['text'],
            'known_by': list(a.get('known_by') or ['徐志北']),
        }
        for a in picked
    ]


def retrieve_memory_view(mem_store, *, query='', cast=(), present_actors=None,
                         location='', max_chars=2400, incremental=False,
                         exclude_fingerprints=None, stage2_anchor_limit=24, model_scope=False, body_context=False):
    """Schema v3 four-slot quota retriever with keyword recall guarantee, EP/Anchor 4-gram dedup,
    and deterministic epistemic partitioning by known_by.

    Slots (with unused-budget spillover):
      - Slot A (25%): Working memory tail (pending_buffer + latest 2 episodes)
      - Slot B (35%): On-stage character arc (cast anchors capped at <=3 per hero/day + cast chronicle_view)
      - Slot C (25%): Cross-thread / long-range query & keyword callback (immune to pinned crowding!)
      - Slot D (15%): Global backbone (latest public chronicle + high-importance unresolved threads + spillover)
    """
    ms = normalize_memory_store(mem_store)
    cast_list = [c for c in (cast or ()) if c in _VALID_MEMORY_ACTORS]
    room_actors = [a for a in (present_actors if present_actors is not None else cast_list) if a in _VALID_MEMORY_ACTORS and a != '徐志北']
    room_set = set(room_actors)
    # Decouple chronicle & era archive batches from model_scope so single_prefix_v2 never deadlocks archival.
    archive = chronicle_archive_batch(ms)
    era_archive = era_archive_batch(ms)
    if model_scope:
        # Three-bucket epistemic projection: keep all host-known memories (never pre-delete 1v1 or host-private),
        # while strictly gating body.* cues to locked 1v1 context and enforcing per-bucket hard budgets below.
        def _host_accessible(row):
            witnesses = set(row.get('known_by') or ())
            if '徐志北' not in witnesses:
                return False
            if str(row.get('topic_key') or '').startswith('body.'):
                return bool(body_context and len(room_set) == 1 and room_set.issubset(witnesses))
            return True
        ms['anchors'] = [a for a in ms['anchors'] if _host_accessible(a)]
        if ms['pending_buffer'].get('facts') and not _host_accessible(ms['pending_buffer']):
            ms['pending_buffer'] = _default_pending_buffer()
        ms['episodes'] = [ep for ep in ms['episodes'] if _host_accessible(ep)]
    query_raw = str(query or '').strip()
    query_ents = set(_extract_entities_from_text(query_raw, list(room_actors) + list(cast_list)))
    query_tokens = _extract_tokens(f"{query_raw} {location or ''}")
    pure_query_tokens = _extract_tokens(query_raw)
    max_day = max(
        [1]
        + [ep['day'] for ep in ms['episodes']]
        + [a['day'] for a in ms['anchors']]
        + [int((ms['pending_buffer'] or {}).get('day') or 1)]
    )

    def _score_detail(text, entities, tags, item_loc, item_day, importance=3, is_anchor=False, is_pending=False, keywords=()):
        if is_pending:
            return (100.0, 1.0, 1)
        ent_set = set(entities or ())
        ent_hits = len((ent_set - {'徐志北'}) & (query_ents - {'徐志北'}))
        room_hits = len((ent_set - {'徐志北'}) & room_set)
        ent_score = min(1.0, (room_hits * 0.65 + ent_hits * 0.45)) if (room_set or query_ents) else 0.2

        kw_list = [k for k in (keywords or ()) if k]
        kw_hits = sum(1 for k in kw_list if query_raw and k in query_raw)
        item_tokens = _extract_tokens(text + ' ' + ' '.join(tags or ()) + ' ' + ' '.join(kw_list))
        q_tok_basis = pure_query_tokens or query_tokens
        lex_hits = len(q_tok_basis & item_tokens) if q_tok_basis else 0
        pure_lex = min(1.0, (lex_hits / max(1.0, min(6.0, float(len(q_tok_basis))))) if q_tok_basis else 0.0)
        if kw_hits > 0:
            pure_lex = min(1.0, max(pure_lex, 0.45 + 0.20 * min(3, kw_hits)))
        lex_score = pure_lex
        if location and item_loc and location == item_loc:
            lex_score = min(1.0, lex_score + 0.25)

        imp_score = (max(1, min(5, int(importance))) / 5.0) * (1.15 if is_anchor else 0.85)
        age = max(0, max_day - max(1, int(item_day)))
        rec_score = 1.0 / (1.0 + 0.18 * age)
        total = round(0.35 * ent_score + 0.35 * lex_score + 0.20 * imp_score + 0.10 * rec_score, 4)
        return (total, round(pure_lex, 4), kw_hits)

    def _partition_bucket(known_by):
        kb_set = set(known_by or ('徐志北',))
        if not room_set:
            return ('host_private', '')
        if room_set.issubset(kb_set):
            return ('shared', '')
        present_knowers = [a for a in room_actors if a in kb_set]
        if present_knowers:
            return ('actor_private', '、'.join(present_knowers))
        return ('host_private', '')

    pending_cand = None
    pb = ms['pending_buffer']
    if pb.get('facts'):
        pb_txt = f"[第{pb['day']}天 {pb.get('start_time') or ''} {pb.get('location') or ''}] " + '；'.join(pb['facts'])
        pending_cand = {
            'source': 'pending', 'id': 'NOW', 'score': 100.0, 'lex_score': 1.0, 'kw_hits': 1,
            'day': pb['day'], 'importance': 5, 'entities': list(pb.get('entities') or ()),
            'known_by': pb.get('known_by') or ['徐志北'], 'raw_body': '；'.join(pb['facts']),
            'text': pb_txt.strip(),
        }

    anchor_cands = []
    for a in ms['anchors']:
        if a['topic_key'].startswith('body.') and (not room_set or not room_set.issubset(a['known_by'])):
            continue
        kws = a.get('keywords') or _auto_extract_anchor_keywords(a['text'])
        sc, lx, kwh = _score_detail(
            a['text'], a['entities'], [a['kind']], '', a['day'],
            importance=a['importance'], is_anchor=True, keywords=kws,
        )
        tag_lbl = {'promise': '约定', 'milestone': '节点', 'secret': '秘密', 'clue': '线索', 'relationship': '关系'}.get(a['kind'], '锚点')
        anchor_cands.append({
            'source': 'anchor', 'id': a['id'], 'kind': a['kind'], 'score': sc, 'lex_score': lx, 'kw_hits': kwh,
            'day': a['day'], 'importance': a['importance'], 'entities': list(a['entities']),
            'known_by': a['known_by'], 'raw_body': a['text'],
            'text': f"[{a['id']}·{tag_lbl}·D{a['day']}] {a['text']}",
        })

    episode_cands = []
    eps = ms['episodes']
    recent_ep_ids = {ep['id'] for ep in eps[-2:]}
    for ep in eps:
        sc, lx, kwh = _score_detail(
            ep['summary'], ep['entities'], ep.get('tags'), ep.get('location'), ep['day'],
            importance=3, is_anchor=False,
        )
        loc_part = f" {ep['location']}" if ep.get('location') else ''
        tm_part = f" {ep['time_range']}" if ep.get('time_range') else ''
        episode_cands.append({
            'source': 'episode', 'id': ep['id'], 'score': sc + (0.25 if ep['id'] in recent_ep_ids else 0.0),
            'lex_score': lx, 'kw_hits': kwh, 'day': ep['day'], 'importance': 3,
            'entities': list(ep['entities']), 'known_by': ep['known_by'], 'raw_body': ep['summary'],
            'is_recent': ep['id'] in recent_ep_ids,
            'text': f"[{ep['id']}·D{ep['day']}{tm_part}{loc_part}] {ep['summary']}",
        })

    chronicle_cands = []
    chronicle_view_cands = []
    for idx_ch, ch in enumerate(ms['chronicle']):
        dr = ch.get('day_range') or [1, 1]
        is_latest_ch = (idx_ch == len(ms['chronicle']) - 1)
        if ch.get('public'):
            sc, lx, kwh = _score_detail(ch['public'], ch.get('entities'), [], '', dr[1], importance=3, is_anchor=False)
            chronicle_cands.append({
                'source': 'chronicle', 'id': ch['id'], 'score': sc * 0.9, 'lex_score': lx, 'kw_hits': kwh,
                'day': dr[1], 'importance': 4 if is_latest_ch else 3, 'entities': list(ch.get('entities') or ()),
                'known_by': list(_VALID_MEMORY_ACTORS), 'raw_body': ch['public'], 'is_latest': is_latest_ch,
                'text': f"[{ch['id']}·D{dr[0]}-{dr[1]}编年] {ch['public']}",
            })
        for wname, wtxt in (ch.get('views') or {}).items():
            sc, lx, kwh = _score_detail(wtxt, [wname, '徐志北'], [], '', dr[1], importance=3, is_anchor=False)
            chronicle_view_cands.append({
                'source': 'chronicle_view', 'id': f"{ch['id']}:{wname}", 'score': sc * 0.95, 'lex_score': lx, 'kw_hits': kwh,
                'day': dr[1], 'importance': 3, 'entities': [wname, '徐志北'],
                'known_by': ['徐志北', wname] if wname != '徐志北' else ['徐志北'], 'raw_body': wtxt,
                'owner': wname,
                'text': f"[{ch['id']}·D{dr[0]}-{dr[1]}·{wname}线] {wtxt}",
            })
    for era in ms.get('eras') or ():
        dr = era.get('day_range') or [1, 1]
        if era.get('public'):
            sc, lx, kwh = _score_detail(era['public'], era.get('entities'), [], '', dr[1], importance=4, is_anchor=False)
            chronicle_cands.append({
                'source': 'chronicle', 'id': era['id'], 'score': sc * 0.88, 'lex_score': lx, 'kw_hits': kwh,
                'day': dr[1], 'importance': 4, 'entities': list(era.get('entities') or ()),
                'known_by': list(_VALID_MEMORY_ACTORS), 'raw_body': era['public'], 'is_latest': False,
                'text': f"[{era['id']}·D{dr[0]}-{dr[1]}卷纲] {era['public']}",
            })
        for wname, wtxt in (era.get('views') or {}).items():
            sc, lx, kwh = _score_detail(wtxt, [wname, '徐志北'], [], '', dr[1], importance=3, is_anchor=False)
            chronicle_view_cands.append({
                'source': 'chronicle_view', 'id': f"{era['id']}:{wname}", 'score': sc * 0.90, 'lex_score': lx, 'kw_hits': kwh,
                'day': dr[1], 'importance': 3, 'entities': [wname, '徐志北'],
                'known_by': ['徐志北', wname] if wname != '徐志北' else ['徐志北'], 'raw_body': wtxt,
                'owner': wname,
                'text': f"[{era['id']}·D{dr[0]}-{dr[1]}·{wname}卷] {wtxt}",
            })

    budget = max(400, int(max_chars or 2400))
    if incremental:
        budget = min(budget, 1400)

    excl_fps = {str(x) for x in exclude_fingerprints if isinstance(x, str) and x} if (incremental and exclude_fingerprints) else set()
    shared = []
    actor_private = {}
    host_private = []
    used = 0
    actor_private_used = 0
    host_private_used = 0
    host_private_count = 0
    actor_private_cap = 420 if incremental else 900
    host_private_cap = 350 if incremental else 700
    host_private_max_items = 3
    selected_ids = []
    selected_id_set = set()
    selected_fps = []
    selected_bodies = []
    ep_selected = 0
    ch_selected = 0
    callback_recalled = 0
    hero_day_anchor_counts = {}
    max_eps = 3 if incremental else 6
    max_ch = 2 if incremental else 4
    max_anchor_per_hero_day = 2 if incremental else 3

    def _host_private_query_hit(item):
        if not query_raw:
            return False
        if item.get('kw_hits', 0) >= 1 or item.get('lex_score', 0.0) >= 0.35:
            return True
        offstage_ents = set(item.get('entities') or ()) - {'徐志北'} - room_set
        if offstage_ents and any(e in query_raw for e in offstage_ents):
            return True
        return False

    def _hero_day_keys(item):
        if item['source'] != 'anchor':
            return []
        heroes = [e for e in item.get('entities') or () if e in HEROINES]
        if not heroes:
            return []
        return [(h, item['day']) for h in heroes]

    def _try_accept(item, slot_ceiling, *, allow_dedup_bypass=False, respect_hero_day_cap=True):
        nonlocal used, actor_private_used, host_private_used, host_private_count, ep_selected, ch_selected, callback_recalled
        if item is None or item['id'] in selected_id_set:
            return False
        src = item['source']
        bucket, owner_lbl = _partition_bucket(item['known_by'])
        cost = len(item['text']) + 8
        # Enforce strict private-bucket hard caps & Slot C on-demand gating under model_scope when NPCs are present
        if model_scope and room_set:
            if bucket == 'actor_private':
                if actor_private_used + cost > actor_private_cap:
                    return False
            elif bucket == 'host_private':
                if src == 'pending':
                    return False
                if not _host_private_query_hit(item):
                    return False
                if host_private_count >= host_private_max_items or host_private_used + cost > host_private_cap:
                    return False
        fp = ''
        if src != 'pending':
            fp = f"{item['id']}:{hashlib.sha1(item['text'].encode('utf-8')).hexdigest()[:8]}"
            if excl_fps and fp in excl_fps:
                if (item.get('lex_score', 0.0) >= 0.45 or item.get('kw_hits', 0) > 0) and callback_recalled < 2:
                    callback_recalled += 1
                else:
                    return False
        if src == 'episode' and ep_selected >= max_eps:
            return False
        if src in ('chronicle', 'chronicle_view') and ch_selected >= max_ch:
            return False
        if respect_hero_day_cap and src == 'anchor':
            for hdk in _hero_day_keys(item):
                if hero_day_anchor_counts.get(hdk, 0) >= max_anchor_per_hero_day:
                    return False
        # EP / Anchor 4-gram dedup (avoid paying twice for the same scene facts)
        if not allow_dedup_bypass and src in ('anchor', 'episode') and item.get('raw_body'):
            for prev_src, prev_body in selected_bodies:
                if prev_src != src and _fourgram_overlap(item['raw_body'], prev_body) > 0.50:
                    return False
        if used + cost > slot_ceiling and selected_ids:
            return False
        if bucket == 'shared':
            shared.append(item['text'])
        elif bucket == 'actor_private':
            actor_private.setdefault(owner_lbl, []).append(item['text'])
            actor_private_used += cost
        else:
            host_private.append(item['text'])
            host_private_used += cost
            host_private_count += 1
        used += cost
        selected_ids.append(item['id'])
        selected_id_set.add(item['id'])
        if fp:
            selected_fps.append(fp)
        if item.get('raw_body'):
            selected_bodies.append((src, item['raw_body']))
        if src == 'episode':
            ep_selected += 1
        elif src in ('chronicle', 'chronicle_view'):
            ch_selected += 1
        elif src == 'anchor':
            for hdk in _hero_day_keys(item):
                hero_day_anchor_counts[hdk] = hero_day_anchor_counts.get(hdk, 0) + 1
        return True

    # Four-slot cumulative ceilings (unused budget in earlier slots automatically spills forward!)
    # Incremental mode raises Slot A floor so pending_buffer + latest fresh episode fit together.
    ceil_a = max(int(budget * 0.25), int(budget * 0.42)) if incremental else int(budget * 0.25)
    ceil_b = max(ceil_a + 160, int(budget * 0.65)) if incremental else int(budget * 0.60)
    ceil_c = int(budget * 0.85)
    ceil_d = budget

    # Slot A: Working memory tail — pending_buffer + latest 2 episodes (guarantee >=1 fresh episode with pending_buffer)
    if pending_cand is not None:
        _try_accept(pending_cand, max(ceil_a, len(pending_cand['text']) + 16), allow_dedup_bypass=True, respect_hero_day_cap=False)
    for ep_idx, ep_c in enumerate(reversed(episode_cands[-2:])):
        if incremental and ep_selected >= 1 and ep_c['score'] < 0.35 and ep_c['lex_score'] < 0.25:
            continue
        _try_accept(ep_c, ceil_a, allow_dedup_bypass=True)

    # Slot C-PRE CHECK: reserve guaranteed Cross-Thread / Query Callback candidates first?
    # Because Slot B stops strictly at ceil_b (60%), Slot C ALWAYS has at least 25% guaranteed budget!

    # Slot B (35%, cumulative <=60%): On-stage character arc (capped <=3 per hero/day) + cast chronicle views
    onstage_anchors = [
        a for a in anchor_cands
        if bool((set(a['entities']) - {'徐志北'}) & room_set)
        and (not incremental or a['score'] >= 0.40 or a['lex_score'] >= 0.35)
    ]
    onstage_anchors.sort(key=lambda c: (c['importance'] >= 4 and c['kind'] in ('clue', 'promise', 'secret', 'relationship'), c['score'], c['importance'], c['day']), reverse=True)
    for a_c in onstage_anchors:
        _try_accept(a_c, ceil_b, respect_hero_day_cap=True)
    onstage_views = [cv for cv in chronicle_view_cands if cv.get('owner') in room_set]
    onstage_views.sort(key=lambda c: (c['day'], c['score']), reverse=True)
    for cv_c in onstage_views[:2]:
        _try_accept(cv_c, ceil_b)

    # Slot C (25%, cumulative <=85%): Cross-thread / long-range query & keyword callback guarantee
    callback_pool = [
        c for c in (anchor_cands + episode_cands + chronicle_cands + chronicle_view_cands)
        if c['id'] not in selected_id_set
        and (c.get('kw_hits', 0) > 0 or c.get('lex_score', 0.0) >= 0.25)
    ]
    callback_pool.sort(
        key=lambda c: (
            c.get('kw_hits', 0) > 0,
            c.get('kw_hits', 0),
            c.get('lex_score', 0.0),
            1 if c['source'] == 'anchor' else 0,
            c['importance'],
            c['score'],
        ),
        reverse=True,
    )
    for cb_c in callback_pool:
        # Explicit query/keyword callbacks bypass hero-day cap and EP dedup so requested clues ALWAYS surface!
        _try_accept(cb_c, ceil_c, allow_dedup_bypass=(cb_c.get('kw_hits', 0) > 0 or cb_c.get('lex_score', 0.0) >= 0.40), respect_hero_day_cap=False)

    # Slot D (15% + all unused spillover, cumulative <=100%): Global backbone
    latest_ch = [ch for ch in chronicle_cands if ch.get('is_latest')]
    for ch_c in latest_ch:
        _try_accept(ch_c, ceil_d)
    backbone_pool = [
        c for c in (anchor_cands + chronicle_cands + chronicle_view_cands + episode_cands)
        if c['id'] not in selected_id_set
        and (not incremental or c['score'] >= 0.42 or c.get('lex_score', 0.0) >= 0.35)
    ]
    backbone_pool.sort(
        key=lambda c: (
            1 if (c['source'] == 'anchor' and c['importance'] >= 4 and c.get('kind') in ('clue', 'secret', 'promise')) else 0,
            c['score'],
            c['importance'],
            c['day'],
        ),
        reverse=True,
    )
    for b_c in backbone_pool:
        _try_accept(b_c, ceil_d, respect_hero_day_cap=True)

    s2_cast = room_actors if present_actors is not None else (room_actors or cast_list)
    anchors_for_stage2 = select_stage2_anchors(
        ms, cast=s2_cast, query=query_raw, max_count=stage2_anchor_limit,
        body_context=bool(body_context),
    )
    return {
        'shared_scene_memory': shared,
        'actor_private_memory': actor_private,
        'host_private_memory': host_private,
        'selected_ids': selected_ids,
        'selected_fingerprints': selected_fps,
        'used_chars': used,
        'pending_facts': list(pb.get('facts') or []),
        'pending_known_by': list(pb.get('known_by') or []),
        'active_anchors_index': anchors_for_stage2,
        'active_anchors_catalog': build_stage2_anchor_catalog_index(
            ms, excluded_ids={a['id'] for a in anchors_for_stage2},
            cast=s2_cast, body_context=bool(body_context),
        ),
        'chronicle_archive_batch': archive,
        'era_archive_batch': era_archive,
        'stats': {
            'anchors': len(ms['anchors']),
            'resolved_anchors': len(ms['resolved_anchors']),
            'episodes': len(ms['episodes']),
            'chronicle': len(ms['chronicle']),
            'eras': len(ms.get('eras') or ()),
            'pending_facts': len(pb.get('facts') or []),
        },
    }


def default_recent():
    return {
        'version': 1,
        'playback': None,
        'segments': [],
    }


def strip_prologue_marker(text):
    if not text:
        return ''
    cleaned = _PROLOGUE_LINE_RE.sub('', str(text))
    cleaned = cleaned.replace(PROLOGUE_MARKER, '')
    return re.sub(r'\n{3,}', '\n\n', cleaned).strip()


def _parse_int(value, default=0):
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    m = re.search(r'-?\d+', str(value or ''))
    return int(m.group(0)) if m else default


def layer_strings(mem_store):
    """Project Schema v3 memory_store into L1-L4 display strings for one-way .txt export."""
    ms = normalize_memory_store(mem_store)
    l1, l2, l3, l4 = [], [], [], []
    eps = list(ms['episodes'])
    pb = ms['pending_buffer']
    # L1: latest up to 2 sealed episodes + current pending buffer (total <= 3, valid monotonic 【n】 headers)
    hot_eps = eps[-2:] if pb.get('facts') else eps[-3:]
    older_eps = eps[:-len(hot_eps)] if hot_eps else []
    for ch in ms['chronicle']:
        dr = ch.get('day_range') or [1, 1]
        views_txt = ' | '.join(f"{k}:{v}" for k, v in (ch.get('views') or {}).items())
        body = f"[{ch['id']}] {ch.get('public', '')}" + (f"（暗线：{views_txt}）" if views_txt else '')
        l4.append(f"【{dr[0]}-{dr[1]}】{body}")
    for a in ms['anchors']:
        tag_lbl = {'promise': '约定', 'milestone': '节点', 'secret': '秘密', 'clue': '线索', 'relationship': '关系'}.get(a['kind'], '锚点')
        kb_lbl = '、'.join(a.get('known_by') or ['徐志北'])
        kw_lbl = f" 词:{'/'.join(a['keywords'])}" if a.get('keywords') else ''
        l3.append(f"【{a['day']}】[{a['id']}·{tag_lbl}·知情:{kb_lbl}{kw_lbl}] {a['text']}")
    for ep in older_eps:
        l2.append(f"【{ep['day']}】{ep['summary']}")
    for ep in hot_eps:
        l1.append(f"【{ep['day']}】{ep['summary']}")
    if pb.get('facts'):
        kb_lbl = '、'.join(pb.get('known_by') or ['徐志北'])
        loc_lbl = f"{pb['location']} " if pb.get('location') else ''
        tm_lbl = f"{pb.get('start_time') or ''} " if pb.get('start_time') else ''
        l1.append(f"【{pb['day']}】[本幕暂存·{loc_lbl}{tm_lbl}知情:{kb_lbl}] " + '；'.join(pb['facts']))
    return {'L1': l1, 'L2': l2, 'L3': l3, 'L4': l4}


def set_layer_strings(mem_layers, str_layers, *, prologue_active=None):
    """Normalized v3 memory_store helper (legacy v1 string-layer reconstruction removed)."""
    out = normalize_memory_store(mem_layers)
    if prologue_active is not None:
        out['prologue_active'] = bool(prologue_active)
    return out


_ARRIVAL_PEOPLE = ('沈知韫', '徐念薇', '苏婉青', '徐承邺')
_ARRIVAL_LOCS = ('徐家主宅', '公司', '大学', '工作室', '市中心顶层公寓')


def default_arrivals():
    return {'pending': [], 'landed': []}


def _norm_arrival_clock(raw):
    if not isinstance(raw, dict):
        return None
    day = _parse_int(raw.get('day'), 0)
    t = str(raw.get('time') or '').strip()
    if day < 1 or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', t):
        return None
    return {'day': day, 'time': t}


def normalize_arrivals_state(raw):
    """Whitelist-normalize arrivals (pending ETA / landed this turn / temporary npc_move locks)."""
    base = default_arrivals()
    if not isinstance(raw, dict):
        return base
    pending = []
    raw_pending = raw.get('pending') if isinstance(raw.get('pending'), list) else []
    for entry in raw_pending:
        if not isinstance(entry, dict):
            continue
        who = str(entry.get('who') or '').strip()
        dest = str(entry.get('dest') or '').strip()
        eta = _norm_arrival_clock(entry.get('eta'))
        set_at = _norm_arrival_clock(entry.get('set_at'))
        if who not in _ARRIVAL_PEOPLE or dest not in _ARRIVAL_LOCS or not eta or not set_at:
            continue
        clean = {
            'who': who,
            'dest': dest,
            'eta': eta,
            'reason': str(entry.get('reason') or '赶赴约定').strip()[:40] or '赶赴约定',
            'source': str(entry.get('source') or 'story').strip()[:16] or 'story',
            'set_at': set_at,
        }
        pending = [p for p in pending if p['who'] != who]
        pending.append(clean)
    base['pending'] = pending[-3:]
    landed = []
    raw_landed = raw.get('landed') if isinstance(raw.get('landed'), list) else []
    for entry in raw_landed:
        if not isinstance(entry, dict):
            continue
        who = str(entry.get('who') or '').strip()
        dest = str(entry.get('dest') or '').strip()
        if who not in _ARRIVAL_PEOPLE or dest not in _ARRIVAL_LOCS:
            continue
        landed.append({
            'who': who,
            'from': str(entry.get('from') or '').strip()[:24],
            'dest': dest,
            'reason': str(entry.get('reason') or '赶赴约定').strip()[:40] or '赶赴约定',
            'source': str(entry.get('source') or 'story').strip()[:16] or 'story',
            'action_index': max(0, _parse_int(entry.get('action_index'), 0)),
        })
    base['landed'] = landed[:6]
    raw_locks = raw.get('move_locks') if isinstance(raw.get('move_locks'), dict) else {}
    clean_locks = {}
    for who, spec in raw_locks.items():
        if who not in HEROINES or not isinstance(spec, dict):
            continue
        loc_l = str(spec.get('location') or '').strip()
        until_m = _parse_int(spec.get('until_min'), 0)
        if loc_l not in _ARRIVAL_LOCS or until_m <= 0:
            continue
        clean_locks[who] = {
            'location': loc_l,
            'until_min': until_m,
            'reason': str(spec.get('reason') or '临时外出安排').strip()[:40] or '临时外出安排',
            'set_round': max(0, _parse_int(spec.get('set_round'), 0)),
        }
    if clean_locks:
        base['move_locks'] = clean_locks
    return base


def normalize_state(raw):
    base = default_state()
    if not isinstance(raw, dict):
        return base
    if 'version' in raw:
        require_schema(raw, SAVE_SCHEMA_VERSION, '状态')
    # Panels
    raw_panels = raw.get('panels') if isinstance(raw.get('panels'), dict) else {}
    for name, defaults in base['panels'].items():
        rp = raw_panels.get(name) if isinstance(raw_panels.get(name), dict) else {}
        for k, dv in defaults.items():
            if k in rp:
                if isinstance(dv, bool):
                    base['panels'][name][k] = bool(rp[k])
                else:
                    base['panels'][name][k] = _parse_int(rp[k], dv)
    # Presence
    raw_pres = raw.get('presence') if isinstance(raw.get('presence'), dict) else {}
    for name in PRESENCE_ORDER:
        rp = raw_pres.get(name)
        if isinstance(rp, dict) and rp.get('location'):
            base['presence'][name] = {
                'location': str(rp['location']).strip(),
                'reason': str(rp.get('reason') or DEFAULT_PRESENCE[name][1]).strip(),
            }
    # Micro states
    raw_micro = raw.get('micro_states') if isinstance(raw.get('micro_states'), dict) else {}
    for name in HEROINES:
        rm = raw_micro.get(name) if isinstance(raw_micro.get(name), dict) else {}
        for k in MICRO_STATES:
            if k in rm:
                base['micro_states'][name][k] = bool(rm[k])
    # Buffs (Schema v3: scoped host / actors / zones) & one-shot expiry notices
    base['buffs'] = normalize_buffs_state(raw.get('buffs'))
    raw_expired = raw.get('just_expired_buffs')
    if isinstance(raw_expired, list):
        clean_exp = []
        for item in raw_expired:
            norm_exp = normalize_expired_buff_entry(item)
            if norm_exp:
                clean_exp.append(norm_exp)
        base['just_expired_buffs'] = clean_exp[-MAX_EXPIRED_BUFF_NOTICES:]
    # Counters
    raw_counters = raw.get('counters') if isinstance(raw.get('counters'), dict) else {}
    if raw_counters:
        merged_counters = dict(base['counters'])
        for k, v in raw_counters.items():
            if isinstance(k, str) and k:
                merged_counters[k] = max(0, _parse_int(v, 0))
        # Drop deprecated global 空耗_连续未纾解 if zero
        if merged_counters.get('空耗_连续未纾解') == 0:
            merged_counters.pop('空耗_连续未纾解', None)
        base['counters'] = merged_counters
    # Mechanics
    raw_mech = raw.get('mechanics') if isinstance(raw.get('mechanics'), dict) else {}
    mech = base['mechanics']
    # 全引擎统一现代 v2 结算策略：旧档缺字段或残留 v1 一律无损自动升级为 v2。
    mech['settlement_policy'] = 'v2'
    mech['host_opportunities'] = _host_opportunities(raw_mech.get('host_opportunities'))
    mech['passive_events'] = _passive_events(raw_mech.get('passive_events'))
    su_open = raw_mech.get('su_affection_85_unlocked') is True
    mech['su_affection_85_unlocked'] = su_open
    su = base['panels']['苏婉青']
    su['好感'] = min(95 if su_open else 85, max(0, _parse_int(su.get('好感'), 40)))
    if isinstance(raw_mech.get('secrets_unlocked'), list):
        mech['secrets_unlocked'] = list(dict.fromkeys(
            str(x).strip() for x in raw_mech['secrets_unlocked'] if isinstance(x, str) and x.strip()
        ))
    if isinstance(raw_mech.get('host_skills'), list):
        mech['host_skills'] = normalize_host_skills(raw_mech['host_skills'])
    mech['item_budget_level'] = max(0, min(ITEM_BUDGET_MAX_LEVEL, _parse_int(raw_mech.get('item_budget_level'), 0)))
    mech['abyss_temper'] = normalize_abyss_temper(raw_mech.get('abyss_temper'))
    mech['host_law_vigor_day'] = max(0, _parse_int(raw_mech.get('host_law_vigor_day'), 0))
    raw_nap = raw_mech.get('nap_last_day') if isinstance(raw_mech.get('nap_last_day'), dict) else {}
    for name in HEROINES:
        mech['nap_last_day'][name] = max(0, _parse_int(raw_nap.get(name), 0))
    raw_ins = raw_mech.get('insomnia_applied') if isinstance(raw_mech.get('insomnia_applied'), dict) else {}
    for name in HEROINES:
        mech['insomnia_applied'][name] = bool(raw_ins.get(name, False))
    _normalize_progress(mech, raw_mech)
    mech['visits'] = _visit_sources(raw_mech.get('visits'))
    raw_first = raw_mech.get('first_triggers') if isinstance(raw_mech.get('first_triggers'), dict) else {}
    for name in HEROINES:
        vals = raw_first.get(name)
        if isinstance(vals, list):
            mech['first_triggers'][name] = list(dict.fromkeys(
                str(x).strip() for x in vals if isinstance(x, str) and x.strip()
            ))
    raw_just_ft = raw_mech.get('just_first_triggered')
    clean_just_ft = {}
    if isinstance(raw_just_ft, dict):
        for name, vals in raw_just_ft.items():
            if name not in HEROINES or not isinstance(vals, list):
                continue
            kept_ft = list(dict.fromkeys(
                str(x).strip() for x in vals
                if isinstance(x, str) and str(x).strip() in ('首次绝顶', '内射', 'C_深度', 'C_重度')
            ))
            if kept_ft:
                clean_just_ft[name] = kept_ft
    mech['just_first_triggered'] = clean_just_ft
    raw_streak = raw_mech.get('c_streak') if isinstance(raw_mech.get('c_streak'), dict) else {}
    for name in HEROINES:
        st = raw_streak.get(name)
        if isinstance(st, dict):
            mech['c_streak'][name] = {
                'tier': str(st.get('tier') or '').strip(),
                'count': max(0, _parse_int(st.get('count'), 0)),
            }
    raw_dep_caps = raw_mech.get('depravity_unlocked_caps') if isinstance(raw_mech.get('depravity_unlocked_caps'), dict) else {}
    for name in HEROINES:
        cur_dep_val = _parse_int((base.get('panels', {}).get(name) or {}).get('堕落'), 0)
        cap = raw_dep_caps.get(name)
        cap = cap if type(cap) is int and cap in (30, 60, 90, 100) else 30
        mech['depravity_unlocked_caps'][name] = cap
        base['panels'][name]['堕落'] = min(cap, max(0, cur_dep_val))
    raw_just_dep = raw_mech.get('just_unlocked_depravity_caps')
    clean_just_dep = {}
    if isinstance(raw_just_dep, dict):
        for name, rec in raw_just_dep.items():
            if name not in HEROINES or not isinstance(rec, dict):
                continue
            f_cap = _parse_int(rec.get('from'), 0)
            t_cap = _parse_int(rec.get('to'), 0)
            if (f_cap, t_cap) in ((30, 60), (60, 90), (90, 100)):
                clean_just_dep[name] = {'from': f_cap, 'to': t_cap}
    mech['just_unlocked_depravity_caps'] = clean_just_dep
    mech['physiology_history'] = _normalize_physiology(raw_mech.get('physiology_history'))
    seed = str(raw_mech.get('physiology_seed') or '')
    mech['physiology_seed'] = seed if re.fullmatch('[a-f0-9]{32}', seed) else '0' * 32
    raw_latent = raw_mech.get('pregnancy_latent_until') if isinstance(raw_mech.get('pregnancy_latent_until'), dict) else {}
    raw_mast = raw_mech.get('masturbation_trace') if isinstance(raw_mech.get('masturbation_trace'), dict) else {}
    for name in HEROINES:
        if base['panels'].get(name, {}).get('怀孕') is True:
            mech['pregnancy_latent_until'][name] = 0
        else:
            mech['pregnancy_latent_until'][name] = max(0, _parse_int(raw_latent.get(name), 0))
        mech['masturbation_trace'][name] = max(0, _parse_int(raw_mast.get(name), 0))
    raw_sh19 = raw_mech.get('shame19_last_action')
    clean_sh19 = {}
    if isinstance(raw_sh19, dict):
        for name, act_v in raw_sh19.items():
            if name in HEROINES:
                iv = _parse_int(act_v, -1)
                if iv >= 0:
                    clean_sh19[name] = iv
    mech['shame19_last_action'] = clean_sh19
    raw_spy_ev = raw_mech.get('spycam_evidence')
    clean_spy_ev = {}
    if isinstance(raw_spy_ev, dict):
        for name, rec in raw_spy_ev.items():
            if name in HEROINES and isinstance(rec, dict) and not rec.get('used'):
                clean_spy_ev[name] = {
                    'item_id': str(rec.get('item_id') or '').strip()[:32],
                    'location': str(rec.get('location') or '').strip()[:32],
                    'spot': str(rec.get('spot') or '').strip()[:32],
                    'channel': str(rec.get('channel') or 'video').strip()[:16],
                    'day': max(1, _parse_int(rec.get('day'), 1)),
                    'round': max(1, _parse_int(rec.get('round'), 1)),
                    'summary': str(rec.get('summary') or '暗镜录下私下失态把柄').strip()[:80],
                    'used': False,
                }
    mech['spycam_evidence'] = clean_spy_ev
    raw_spy_clues = raw_mech.get('spycam_clues')
    clean_spy_clues = []
    seen_clue_ids = set()
    if isinstance(raw_spy_clues, list):
        for rec in raw_spy_clues[-16:]:
            if not isinstance(rec, dict):
                continue
            cid = str(rec.get('id') or '').strip()[:40]
            ckind = str(rec.get('kind') or 'intel').strip()
            if ckind not in ('intel', 'vigilance'):
                ckind = 'intel'
            ctgt = str(rec.get('target') or '').strip()
            if ctgt not in (*HEROINES, '徐承邺'):
                continue
            csum = str(rec.get('summary') or '').strip()[:90]
            if not csum:
                continue
            cintel = str(rec.get('intel_id') or '').strip()[:16]
            if cintel and cintel not in ('INTEL-001', 'INTEL-002', 'INTEL-003'):
                cintel = ''
            if not cid:
                cid = f'clue-{cintel or ckind}-{ctgt}'
            if cid in seen_clue_ids:
                continue
            seen_clue_ids.add(cid)
            clean_spy_clues.append({
                'id': cid,
                'kind': ckind,
                'target': ctgt,
                'intel_id': cintel,
                'location': str(rec.get('location') or '').strip()[:32],
                'spot': str(rec.get('spot') or '').strip()[:32],
                'channel': str(rec.get('channel') or 'video').strip()[:16],
                'day': max(1, _parse_int(rec.get('day'), 1)),
                'round': max(1, _parse_int(rec.get('round'), 1)),
                'summary': csum,
                'claimed': bool(rec.get('claimed', False)),
            })
    mech['spycam_clues'] = clean_spy_clues[-12:]
    mech['charm_scene_used'] = bool(raw_mech.get('charm_scene_used', False))
    # Intimate / Privacy / Attire / Traces / Inter-Heroine
    raw_int = raw.get('intimate') if isinstance(raw.get('intimate'), dict) else {}
    intl = base['intimate']
    intl['scene_active'] = bool(raw_int.get('scene_active', False))
    intl['session_beats'] = max(0, _parse_int(raw_int.get('session_beats'), 0)) if intl['scene_active'] else 0
    intl['session_charm_gained'] = bool(raw_int.get('session_charm_gained', False)) if intl['scene_active'] else False
    intl['session_econ_climax_paid'] = bool(raw_int.get('session_econ_climax_paid', False)) if intl['scene_active'] else False
    totals = raw_int.get('total_orgasms')
    if isinstance(totals,dict):
        intl['total_orgasms'] = {h:max(0,_parse_int(totals.get(h),0)) for h in HEROINES}
    participants = raw_int.get('session_participants')
    if intl['scene_active'] and isinstance(participants,list):
        intl['session_participants'] = [h for h in HEROINES if h in participants]
    raw_sorg = raw_int.get('session_orgasms') if isinstance(raw_int.get('session_orgasms'), dict) else {}
    for name in HEROINES:
        intl['session_orgasms'][name] = max(0, _parse_int(raw_sorg.get(name), 0)) if intl['scene_active'] else 0
    raw_sia = raw_int.get('session_intimate_aff') if isinstance(raw_int.get('session_intimate_aff'), dict) else {}
    intl.setdefault('session_intimate_aff', {name: 0 for name in HEROINES})
    for name in HEROINES:
        intl['session_intimate_aff'][name] = max(0, min(3, _parse_int(raw_sia.get(name), 0))) if intl['scene_active'] else 0
    priv = str(raw_int.get('privacy') or 'open_public').strip()
    intl['privacy'] = priv if priv in PRIVACY_LEVELS else 'open_public'
    intl['sub_location'] = str(raw_int.get('sub_location') or '').strip()[:48]
    intl['room_confirmed'] = raw_int.get('room_confirmed') is True
    raw_actors = raw_int.get('present_actors')
    if isinstance(raw_actors, list):
        valid_actors = set(HEROINES) | {'徐承邺'}
        intl['present_actors'] = list(dict.fromkeys(
            str(a).strip() for a in raw_actors if isinstance(a, str) and str(a).strip() in valid_actors
        ))
    intl['noise_risk'] = max(0, min(100, _parse_int(raw_int.get('noise_risk'), 0)))
    raw_attire = raw_int.get('attire') if isinstance(raw_int.get('attire'), dict) else {}
    for name in HEROINES:
        ra = raw_attire.get(name) if isinstance(raw_attire.get(name), dict) else {}
        outfit = str(ra.get('outfit') or 'default').strip()[:64] or 'default'
        astate = str(ra.get('state') or 'neat').strip()
        if astate not in ATTIRE_STATES:
            astate = 'neat'
        gifted = ra.get('gifted_items')
        clean_gifted = list(dict.fromkeys(
            str(g).strip()[:64] for g in (gifted or []) if isinstance(g, str) and str(g).strip()
        ))[:12] if isinstance(gifted, list) else []
        att_clean = {'outfit': outfit, 'state': astate, 'gifted_items': clean_gifted}
        oc = _normalize_outfit_ctx(ra.get('outfit_ctx')) if outfit != 'default' else None
        if oc:
            att_clean['outfit_ctx'] = oc
        intl['attire'][name] = att_clean
    raw_traces = raw_int.get('traces') if isinstance(raw_int.get('traces'), dict) else {}
    for name in HEROINES:
        tlist = raw_traces.get(name)
        clean_traces = []
        if isinstance(tlist, list):
            for tr in tlist:
                if not isinstance(tr, dict):
                    continue
                kind = str(tr.get('kind') or '').strip()[:24]
                desc = str(tr.get('desc') or kind).strip()[:80]
                turns = _parse_int(tr.get('turns'), 0)
                if kind and turns > 0:
                    clean_traces.append({
                        'kind': kind,
                        'desc': desc,
                        'turns': min(24, turns),
                        'visible': bool(tr.get('visible', True)),
                    })
        intl['traces'][name] = clean_traces[-6:]
    raw_ih = raw_int.get('inter_heroine') if isinstance(raw_int.get('inter_heroine'), dict) else {}
    for pair in INTER_HEROINE_PAIRS:
        intl['inter_heroine'][pair] = max(0, min(3, _parse_int(raw_ih.get(pair), 0)))
    # Host Physiology (Desire / Climax / Vigor / Release)
    raw_hp = raw_int.get('host_phys') if isinstance(raw_int.get('host_phys'), dict) else {}
    hp = intl['host_phys']
    hp['desire'] = max(0, min(100, _parse_int(raw_hp.get('desire'), 0)))
    hp['climax'] = max(0, min(100, _parse_int(raw_hp.get('climax'), 0)))
    hp['refractory'] = max(0, min(2, _parse_int(raw_hp.get('refractory'), 0)))
    hp['vigor'] = max(0, min(100, _parse_int(raw_hp.get('vigor'), 100)))
    hp['release_count'] = max(0, _parse_int(raw_hp.get('release_count'), 0))
    hp['session_releases'] = max(0, _parse_int(raw_hp.get('session_releases'), 0))
    hp['edging_streak'] = max(0, min(20, _parse_int(raw_hp.get('edging_streak'), 0)))
    raw_wet = raw_int.get('wetness') if isinstance(raw_int.get('wetness'), dict) else {}
    intl.setdefault('wetness', {name: 0 for name in HEROINES})
    for name in HEROINES:
        intl['wetness'][name] = max(0, min(100, _parse_int(raw_wet.get(name), 0)))
    # Heroine Body Development (5 zones: oral / hand / chest / foot / core)
    raw_bd = raw_int.get('body_dev') if isinstance(raw_int.get('body_dev'), dict) else {}
    for name in HEROINES:
        rb = raw_bd.get(name) if isinstance(raw_bd.get(name), dict) else {}
        for z in BODY_ZONES:
            intl['body_dev'][name][z] = max(0, min(100, _parse_int(rb.get(z), 0)))
    raw_jl = raw_int.get('just_leveled_body_dev')
    clean_jl = []
    if isinstance(raw_jl, list):
        for it in raw_jl[:6]:
            if not isinstance(it, dict):
                continue
            h_jl = str(it.get('heroine') or '').strip()
            z_jl = str(it.get('zone') or '').strip()
            if h_jl not in HEROINES or z_jl not in BODY_ZONES:
                continue
            clean_jl.append({
                'heroine': h_jl,
                'zone': z_jl,
                'label': str(it.get('label') or BODY_ZONE_LABELS.get(z_jl, z_jl))[:12],
                'old_level': max(0, min(3, _parse_int(it.get('old_level'), 0))),
                'new_level': max(1, min(3, _parse_int(it.get('new_level'), 1))),
                'score': max(0, min(100, _parse_int(it.get('score'), 0))),
            })
    intl['just_leveled_body_dev'] = clean_jl
    # Intimate Keepsakes (Trophy / Panties / Stockings Collection)
    raw_ks = raw_int.get('keepsakes')
    max_ks_seq = 0
    clean_ks = []
    if isinstance(raw_ks, list):
        seen_ids = set()
        for idx_ks, item in enumerate(raw_ks):
            norm_k = normalize_keepsake_dict(item, fallback_id=f'KS-{idx_ks + 1:03d}')
            if not norm_k:
                continue
            while norm_k['id'] in seen_ids:
                max_ks_seq += 1
                norm_k['id'] = f'KS-{max_ks_seq:03d}'
            seen_ids.add(norm_k['id'])
            m_ks = re.fullmatch(r'KS-(\d+)', norm_k['id'])
            if m_ks:
                max_ks_seq = max(max_ks_seq, int(m_ks.group(1)))
            clean_ks.append(norm_k)
    # Preserve legacy saves over 24 keepsakes without silent truncation; active limit is enforced on new additions.
    intl['keepsakes'] = clean_ks
    intl['next_keepsake_seq'] = max(_parse_int(raw_int.get('next_keepsake_seq'), 1), max_ks_seq + 1)
    # 8-Slot Heroine Wardrobe (SSOT)
    raw_wd = raw_int.get('wardrobe') if isinstance(raw_int.get('wardrobe'), dict) else {}
    wd_map = default_wardrobe()
    for name in HEROINES:
        rw = raw_wd.get(name) if isinstance(raw_wd.get(name), dict) else {}
        clean_owned = []
        raw_owned = rw.get('owned') if isinstance(rw.get('owned'), list) else []
        reserved_wids = {
            str(e.get('id') or '').strip()
            for e in raw_owned if isinstance(e, dict) and str(e.get('id') or '').strip()
        }
        seen_wids = set()
        seen_src_ids = set()
        seen_legacy_names = set()
        next_fb_seq = 1
        for raw_entry in raw_owned:
            if not isinstance(raw_entry, dict):
                continue
            if not str(raw_entry.get('id') or '').strip():
                while f'WD-{next_fb_seq:03d}' in reserved_wids or f'WD-{next_fb_seq:03d}' in seen_wids:
                    next_fb_seq += 1
                fb_id = f'WD-{next_fb_seq:03d}'
                next_fb_seq += 1
            else:
                fb_id = str(raw_entry.get('id') or '').strip()
            norm_w = normalize_wardrobe_owned_item(raw_entry, fallback_id=fb_id)
            if not norm_w:
                continue
            wid_k = norm_w['id']
            src_k = str(norm_w.get('source_item_id') or '').strip()
            if wid_k in seen_wids:
                continue
            if src_k:
                if src_k in seen_src_ids:
                    continue
                seen_src_ids.add(src_k)
            elif not raw_entry.get('id'):
                # Only records without either identity need legacy name matching.
                if norm_w['name'] in seen_legacy_names:
                    continue
                seen_legacy_names.add(norm_w['name'])
            seen_wids.add(wid_k)
            clean_owned.append(norm_w)
        # Do NOT silently truncate existing saves over 48 items; capacity is enforced before adding new items
        valid_ids = {x['id'] for x in clean_owned}
        raw_eq = rw.get('equipped') if isinstance(rw.get('equipped'), dict) else {}
        clean_eq = {}
        for slot in WARDROBE_SLOTS:
            val = str(raw_eq.get(slot) or '').strip()
            clean_eq[slot] = val if val in valid_ids else ''
        raw_st = rw.get('slot_state') if isinstance(rw.get('slot_state'), dict) else {}
        clean_st = {}
        for slot in WARDROBE_SLOTS:
            st = str(raw_st.get(slot) or 'intact').strip().lower()
            clean_st[slot] = st if st in WARDROBE_SLOT_STATES else 'intact'
            if not clean_eq[slot]:
                clean_st[slot] = 'intact'
        raw_ret = rw.get('retired') if isinstance(rw.get('retired'), list) else []
        clean_ret = list(dict.fromkeys(str(x).strip()[:40] for x in raw_ret if isinstance(x, str) and str(x).strip()))
        wd_map[name] = {
            'owned': clean_owned,
            'equipped': clean_eq,
            'slot_state': clean_st,
            'retired': clean_ret,
        }
    intl['wardrobe'] = wd_map
    raw_je = raw_int.get('just_equipped_wardrobe')
    clean_je = []
    if isinstance(raw_je, list):
        for je in raw_je[:6]:
            if not isinstance(je, dict):
                continue
            h_je = str(je.get('heroine') or '').strip()
            s_je = str(je.get('slot') or '').strip().lower()
            nm_je = str(je.get('name') or '').strip()[:32]
            id_je = str(je.get('item_id') or '').strip()[:32]
            if h_je not in HEROINES or s_je not in WARDROBE_SLOTS or not nm_je:
                continue
            # Drop stale just-equipped notices for items no longer equipped on that heroine
            eq_h_je = (wd_map.get(h_je) or {}).get('equipped') or {}
            st_h_je = (wd_map.get(h_je) or {}).get('slot_state') or {}
            if id_je and not any(eq_h_je.get(sl) == id_je and st_h_je.get(sl) != 'removed' for sl in WARDROBE_SLOTS):
                continue
            clean_je.append({
                'heroine': h_je,
                'item_id': id_je,
                'name': nm_je,
                'slot': s_je,
                'boldness': max(1, min(4, _parse_int(je.get('boldness'), 2))),
                'sensory_tags': [str(t).strip()[:16] for t in (je.get('sensory_tags') or []) if str(t).strip()][:4],
                'traits': [str(t).strip().lower() for t in (je.get('traits') or []) if str(t).strip().lower() in WARDROBE_TRAITS][:4],
            })
    intl['just_equipped_wardrobe'] = clean_je
    raw_daily = raw_int.get('daily_outfit') if isinstance(raw_int.get('daily_outfit'), dict) else {}
    daily_clean = default_daily_outfit()
    for name in HEROINES:
        rd = raw_daily.get(name) if isinstance(raw_daily.get(name), dict) else {}
        eq_h_d = (wd_map.get(name) or {}).get('equipped') or {}
        owned_h_ids = {str(x.get('id') or '') for x in ((wd_map.get(name) or {}).get('owned') or []) if isinstance(x, dict)}
        ag_id_n = str(rd.get('auto_gifted_id') or '').strip()[:32]
        ag_name_n = str(rd.get('auto_gifted_name') or '').strip()[:32]
        ag_ann_n = bool(rd.get('auto_gifted_announced'))
        if ag_id_n and ag_id_n not in set(eq_h_d.values()):
            ag_id_n = ''
            ag_name_n = ''
            ag_ann_n = False
        raw_pw = rd.get('pending_wear')
        clean_pw = None
        if isinstance(raw_pw, dict):
            pw_id = str(raw_pw.get('item_id') or '').strip()[:32]
            if pw_id and pw_id in owned_h_ids:
                pw_ctx = str(raw_pw.get('context') or 'next_change').strip()[:24]
                if pw_ctx not in ('next_change', 'home', 'private', 'studio', 'outing'):
                    pw_ctx = 'next_change'
                clean_pw = {
                    'item_id': pw_id,
                    'item_name': str(raw_pw.get('item_name') or '').strip()[:32],
                    'context': pw_ctx,
                    'proposed_day': max(0, _parse_int(raw_pw.get('proposed_day'), 0)),
                    'proposed_round': max(0, _parse_int(raw_pw.get('proposed_round'), 0)),
                    'source': str(raw_pw.get('source') or 'panel').strip()[:24],
                    'note': str(raw_pw.get('note') or '').strip()[:64],
                }
        day_val = max(0, _parse_int(rd.get('day'), 0))
        daily_clean[name] = {
            'day': day_val,
            'outer_id': str(rd.get('outer_id') or '').strip()[:32],
            'home_id': str(rd.get('home_id') or '').strip()[:32],
            'recent_outer': [str(x).strip()[:32] for x in (rd.get('recent_outer') or []) if str(x).strip()][-3:],
            'recent_home': [str(x).strip()[:32] for x in (rd.get('recent_home') or []) if str(x).strip()][-3:],
            'announced_key': str(rd.get('announced_key') or '').strip()[:64],
            'auto_gifted_id': ag_id_n,
            'auto_gifted_name': ag_name_n,
            'auto_gifted_announced': ag_ann_n,
            'applied_day': max(0, _parse_int(rd.get('applied_day'), day_val)),
            'candidate_day': max(0, _parse_int(rd.get('candidate_day'), 0)),
            'candidate_outer_id': str(rd.get('candidate_outer_id') or '').strip()[:32],
            'candidate_home_id': str(rd.get('candidate_home_id') or '').strip()[:32],
            'pending_wear': clean_pw,
        }
    intl['daily_outfit'] = daily_clean
    raw_adr = raw_int.get('adrenaline_window') if isinstance(raw_int.get('adrenaline_window'), dict) else {}
    intl['adrenaline_window'] = {}
    for name in HEROINES:
        ra = raw_adr.get(name) if isinstance(raw_adr.get(name), dict) else {}
        at = max(0, min(4, _parse_int(ra.get('turns'), 0)))
        asrc = str(ra.get('source') or '').strip() if at > 0 else ''
        intl['adrenaline_window'][name] = {'turns': at, 'source': asrc if asrc in ADRENALINE_SOURCE_LABELS else ''}
    raw_pm = raw_int.get('public_mask') if isinstance(raw_int.get('public_mask'), dict) else {}
    intl['public_mask'] = {}
    for name in HEROINES:
        rp = raw_pm.get(name) if isinstance(raw_pm.get(name), dict) else {}
        pt = max(0, min(5, _parse_int(rp.get('turns'), 0)))
        preason = str(rp.get('reason') or '').strip()[:32] if pt > 0 else ''
        pm_entry = {'turns': pt, 'reason': preason}
        aft_ttl = max(0, min(2, _parse_int(rp.get('aftermath_ttl'), 0)))
        if aft_ttl > 0 and pt == 0:
            pm_entry['aftermath_ttl'] = aft_ttl
        intl['public_mask'][name] = pm_entry
    raw_ac = raw_int.get('acute_shame') if isinstance(raw_int.get('acute_shame'), dict) else {}
    intl['acute_shame'] = {
        name: max(0, min(100, _parse_int(raw_ac.get(name), 0)))
        for name in HEROINES
    }
    raw_ag = raw_int.get('afterglow_window') if isinstance(raw_int.get('afterglow_window'), dict) else {}
    intl['afterglow_window'] = {}
    for name in HEROINES:
        rag = raw_ag.get(name) if isinstance(raw_ag.get(name), dict) else {}
        agt = max(0, min(3, _parse_int(rag.get('turns'), 0)))
        ag_cnt = max(0, min(10, _parse_int(rag.get('orgasm_count'), 0))) if agt > 0 else 0
        intl['afterglow_window'][name] = {
            'turns': agt,
            'orgasm_count': ag_cnt,
            'fluid_relief_grace': bool(rag.get('fluid_relief_grace', False)) if agt > 0 else False,
            'aftercare_extended': bool(rag.get('aftercare_extended', False)) if agt > 0 else False,
        }
    raw_held = raw_int.get('climax_held_targets') if isinstance(raw_int.get('climax_held_targets'), list) else []
    intl['climax_held_targets'] = (
        list(dict.fromkeys(h for h in raw_held if h in HEROINES))
        if intl['scene_active'] else []
    )
    raw_lkr = raw_int.get('last_ks_revealed') if isinstance(raw_int.get('last_ks_revealed'), list) else []
    intl['last_ks_revealed'] = list(dict.fromkeys(h for h in raw_lkr if h in HEROINES))
    raw_sag = raw_int.get('synced_afterglow') if isinstance(raw_int.get('synced_afterglow'), dict) else {}
    intl['synced_afterglow'] = {
        name: max(0, min(2, _parse_int(raw_sag.get(name), 0)))
        for name in HEROINES
    }
    raw_tipsy = raw_int.get('tipsy_turns') if isinstance(raw_int.get('tipsy_turns'), dict) else {}
    intl['tipsy_turns'] = {
        name: max(0, min(3, _parse_int(raw_tipsy.get(name), 0)))
        for name in HEROINES
    }
    used = raw_int.get('retention_used')
    intl['retention_used'] = [h for h in HEROINES if isinstance(used,list) and h in used and h in intl['present_actors']]
    raw_wd_tr = raw_int.get('withdrawal_tracker') if isinstance(raw_int.get('withdrawal_tracker'), dict) else {}
    intl['withdrawal_tracker'] = {}
    for name in HEROINES:
        rw = raw_wd_tr.get(name) if isinstance(raw_wd_tr.get(name), dict) else {}
        wsrc = str(rw.get('source') or '').strip()
        raw_wt = _parse_int(rw.get('turns'), 0)
        in_present_calm = name in intl['present_actors'] and not intl['scene_active']
        if wsrc == 'call' and raw_wt >= 1 and in_present_calm:
            wt = 1
        elif wsrc == 'knock' and raw_wt >= 1 and in_present_calm:
            wt = min(2, raw_wt)
        else:
            wt = 0
            wsrc = ''
        intl['withdrawal_tracker'][name] = {
            'armed': False,
            'turns': wt, **({'source': wsrc} if wt and wsrc else {}),
        }
    raw_ctrl = raw_int.get('control') if isinstance(raw_int.get('control'), dict) else {}
    intl['control'] = {
        name: max(-100, min(100, _parse_int(raw_ctrl.get(name), DEFAULT_HEROINE_CONTROL[name])))
        for name in HEROINES
    }
    intl['body_feedback'] = _normalize_body_feedback(raw_int.get('body_feedback'))
    intl['cue_sources'] = _normalize_cue_sources(raw_int.get('cue_sources'))
    raw_cues = raw_int.get('body_cues') if isinstance(raw_int.get('body_cues'), dict) else {}
    intl['body_cues'] = {}
    for name in HEROINES:
        valid_ids = {c['id'] for c in HEROINE_BODY_CUES.get(name, ())}
        vals = raw_cues.get(name) if isinstance(raw_cues.get(name), list) else []
        intl['body_cues'][name] = list(dict.fromkeys(
            str(cid).strip() for cid in vals if isinstance(cid, str) and str(cid).strip() in valid_ids and cid in intl['cue_sources'][name]
        ))[:2]
    raw_cd = raw_int.get('body_cue_cooldown') if isinstance(raw_int.get('body_cue_cooldown'), dict) else {}
    intl['body_cue_cooldown'] = {
        name: max(0, min(2, _parse_int(raw_cd.get(name), 0)))
        for name in HEROINES
    }
    # Vigilance
    raw_vig = raw.get('vigilance') if isinstance(raw.get('vigilance'), dict) else {}
    if raw_vig.get('位置'):
        base['vigilance']['位置'] = str(raw_vig['位置']).strip()
    raw_vt = raw_vig.get('目标') if isinstance(raw_vig.get('目标'), dict) else {}
    for name in VIGILANCE_TARGETS:
        t = raw_vt.get(name)
        if isinstance(t, dict):
            v_val = max(0, min(100, _parse_int(t.get('警惕'), 0)))
            d_val = max(0, _parse_int(t.get('发现'), 0))
            raw_reason = str(t.get('动因') or t.get('reason') or '').replace('|', ' ').replace('\n', ' ').replace('\r', ' ').strip()[:48]
            if v_val == 0 and d_val == 0:
                raw_reason = ''
            base['vigilance']['目标'][name] = {
                '警惕': v_val,
                '发现': d_val,
                '发现几率': max(0, min(100, _parse_int(t.get('发现几率'), 0))),
                '动因': raw_reason,
            }
    # Tasks
    raw_tasks = raw.get('tasks') if isinstance(raw.get('tasks'), dict) else {}
    if isinstance(raw_tasks.get('current'), dict):
        rt = raw_tasks['current']
        tid = str(rt.get('id') or '').strip()
        if tid:
            clean_task = copy.deepcopy(rt)
            clean_task['id'] = tid
            clean_task['title'] = str(rt.get('title') or tid).strip()
            clean_task['target'] = str(rt.get('target') or '').strip()
            clean_task['attr'] = str(rt.get('attr') or '').strip()
            clean_task['value'] = rt.get('value', 0)
            clean_task['tier'] = str(rt.get('tier') or '').strip()
            clean_task['item_desc'] = str(rt.get('item_desc') or '').strip()
            clean_task['status'] = str(rt.get('status') or '进行中').strip()
            clean_task['issue_round'] = max(1, _parse_int(rt.get('issue_round'), 1))
            base['tasks']['current'] = clean_task
    if isinstance(raw_tasks.get('history'), list):
        base['tasks']['history'] = [str(x).strip() for x in raw_tasks['history'] if str(x).strip()][:3]
    pending = []
    if isinstance(raw_tasks.get('pending_items'), list):
        pending = [str(x).strip() for x in raw_tasks['pending_items'] if str(x).strip()]
    elif raw_tasks.get('pending_item'):
        pending = [str(raw_tasks['pending_item']).strip()]
    base['tasks']['pending_items'] = list(dict.fromkeys(pending))
    # Items
    raw_items = raw.get('items') if isinstance(raw.get('items'), dict) else {}
    max_seq = 0
    for bucket in ('active', 'deployed', 'delivered', 'history'):
        arr = raw_items.get(bucket)
        if isinstance(arr, list):
            clean_arr = []
            for it in arr:
                if not isinstance(it, dict) or not it.get('name'):
                    continue
                item = normalize_item_dict(it)
                m = re.fullmatch(r'ITEM-(\d+)', str(item.get('id') or ''))
                if m:
                    max_seq = max(max_seq, int(m.group(1)))
                clean_arr.append(item)
            if bucket == 'delivered':
                clean_arr = clean_arr[:MAX_DELIVERED_ITEMS]
            elif bucket == 'history':
                clean_arr = clean_arr[:MAX_HISTORY_ITEMS]
            base['items'][bucket] = clean_arr
    base['items']['next_seq'] = max(_parse_int(raw_items.get('next_seq'), 1), max_seq + 1)
    # Idempotent legacy migration: backfill delivered wearable items & attire.gifted_items into wardrobe[h].owned
    def _ensure_migrated_wardrobe_item(heroine_name, item_dict=None, fallback_name=''):
        if heroine_name not in HEROINES:
            return
        w_box = base['intimate']['wardrobe'][heroine_name]
        owned_list = w_box['owned']
        name_val = str((item_dict or {}).get('name') or fallback_name or '').strip()[:32]
        if not name_val:
            return
        src_id = str((item_dict or {}).get('id') or '').strip()
        retired_set = set(w_box.get('retired') or ())
        if (src_id and src_id in retired_set) or (not src_id and name_val in retired_set) or (f'name:{name_val}' in retired_set and not src_id):
            return
        for existing in owned_list:
            if src_id and existing.get('source_item_id') == src_id:
                if not existing.get('catalog_id') and item_dict.get('catalog_id'):
                    existing['catalog_id'] = item_dict['catalog_id']
                return
            if existing.get('name') == name_val and (not src_id or not existing.get('source_item_id')):
                if src_id:
                    existing['source_item_id'] = src_id
                    existing['catalog_id'] = item_dict.get('catalog_id', '')
                return
        meta = infer_wardrobe_meta(item_dict if isinstance(item_dict, dict) else name_val)
        if not meta:
            return
        used_ids = {x.get('id') for x in owned_list}
        seq = len(owned_list) + 1
        wid = f'WD-{src_id}' if src_id else f'WD-{seq:03d}'
        while wid in used_ids:
            seq += 1
            wid = f'WD-{seq:03d}'
        owned_list.append(normalize_wardrobe_owned_item({
            'id': wid,
            'source_item_id': src_id,
            'catalog_id': (item_dict or {}).get('catalog_id', ''),
            'name': name_val,
            'desc': str((item_dict or {}).get('desc') or '').strip(),
            'system_effect': str((item_dict or {}).get('system_effect') or '').strip(),
            'grade': str((item_dict or {}).get('grade') or '').strip(),
            'wardrobe': meta,
            'worn_count': 0,
            'acquired_round': _parse_int((item_dict or {}).get('obtain_round'), 0),
            'last_worn_round': 0,
        }, fallback_id=wid))

    delivered_non_wearable_names = set()
    for d_item in base['items'].get('delivered') or []:
        tgt = str(d_item.get('target') or '').strip()
        if tgt in HEROINES:
            if d_item.get('catalog_id') and not normalize_wardrobe_meta(d_item.get('wardrobe')):
                dnm = str(d_item.get('name') or '').strip()[:32]
                if dnm:
                    delivered_non_wearable_names.add((tgt, dnm))
                continue
            _ensure_migrated_wardrobe_item(tgt, item_dict=d_item)
    for h_name in HEROINES:
        att_h = base['intimate']['attire'].get(h_name) or {}
        for g_name in att_h.get('gifted_items') or []:
            gnm = str(g_name or '').strip()[:32]
            if (h_name, gnm) in delivered_non_wearable_names:
                continue
            _ensure_migrated_wardrobe_item(h_name, fallback_name=g_name)
    # Shop / Intel / Director / Lifecycle / Runtime
    if isinstance(raw.get('shop'), dict):
        rs = raw['shop']
        base['shop']['redeemed'] = {str(k): _parse_int(v, 0) for k, v in (rs.get('redeemed') or {}).items() if _parse_int(v, 0) > 0}
        base['shop']['daily_redeemed'] = normalize_daily_redeemed(rs.get('daily_redeemed'))
        base['shop']['concierge_services'] = normalize_concierge_services(rs.get('concierge_services'))
        base['shop']['recent'] = [str(x).strip() for x in (rs.get('recent') or []) if str(x).strip()][:8]
        clean_echoes = []
        for e in (rs.get('echoes') or []):
            if not isinstance(e, dict) or not e.get('id'):
                continue
            ec = copy.deepcopy(e)
            ec['kind'] = str(e.get('kind') or 'shop').strip()
            ec['ref'] = str(e.get('ref') or e.get('id') or '').strip()
            ec['summary'] = str(e.get('summary') or '').strip()
            clean_echoes.append(ec)
        base['shop']['echoes'] = clean_echoes[-4:]
        dyn_raw = rs.get('dynamic_catalog')
        dyn_clean = []
        max_dyn_seq = 0
        seen_dyn = set()
        if isinstance(dyn_raw, list):
            for entry in dyn_raw:
                norm_dyn = normalize_dynamic_shop_item(entry)
                if not norm_dyn:
                    continue
                did = norm_dyn['id']
                dm = re.fullmatch(r'DYN-(\d+)', did)
                if not dm or did in seen_dyn:
                    continue
                seen_dyn.add(did)
                max_dyn_seq = max(max_dyn_seq, int(dm.group(1)))
                dyn_clean.append(norm_dyn)
        # Preserve legacy overflow until the player confirms the exact replacements.
        base['shop']['dynamic_catalog'] = dyn_clean
        base['shop']['next_dyn_seq'] = max(_parse_int(rs.get('next_dyn_seq'), 1), max_dyn_seq + 1)
        raw_pend_shop = rs.get('pending_restock_proposals')
        if isinstance(raw_pend_shop, list) and raw_pend_shop:
            base['shop']['pending_restock_proposals'] = [
                copy.deepcopy(p) for p in raw_pend_shop if isinstance(p, dict) and p.get('name')
            ]
    if isinstance(raw.get('intel'), dict):
        ri = raw['intel']
        base['intel']['held'] = list(dict.fromkeys(str(x) for x in (ri.get('held') or []) if str(x)))
        base['intel']['consumed'] = list(dict.fromkeys(str(x) for x in (ri.get('consumed') or []) if str(x) and str(x) not in base['intel']['held']))
        _owned_intel_norm = set(base['intel']['held']) | set(base['intel']['consumed'])
        for _cl_n in mech.get('spycam_clues') or ():
            if isinstance(_cl_n, dict) and _cl_n.get('intel_id') and _cl_n['intel_id'] in _owned_intel_norm:
                _cl_n['claimed'] = True
        base['intel']['su_defection_confirmed'] = ri.get('su_defection_confirmed') is True and 'INTEL-002' in mech['secrets_unlocked']
        base['intel']['su_ab_contacts'] = max(0, _parse_int(ri.get('su_ab_contacts'), 0))
        armed = str(ri.get('leverage_armed') or '')
        base['intel']['leverage_armed'] = armed if armed in base['intel']['held'] else ''
        base['intel']['leverage_charges'] = max(0, min(4, _parse_int(ri.get('leverage_charges'), 0)))
        base['intel']['pr_suppress_day'] = max(0, _parse_int(ri.get('pr_suppress_day'), 0))
        base['intel']['leverage_refill_day'] = max(0, _parse_int(ri.get('leverage_refill_day'), 0))
    if isinstance(raw.get('director'), dict):
        rd = raw['director']
        d_out = base['director']
        for int_k, hi in (
            ('calm_streak', 99), ('global_cooldown', 30), ('turns_since_beat', 999),
            ('scene_turns', 999), ('clock_tick_acc', 999), ('sensual_drought', 999), ('heroine_cd', 30),
        ):
            if int_k in rd:
                d_out[int_k] = max(0, min(hi, _parse_int(rd.get(int_k), d_out[int_k])))
        if isinstance(rd.get('scene_location'), str):
            d_out['scene_location'] = rd['scene_location'].strip()[:32]
        if rd.get('last_time_slot') in ('', 'morning', 'afternoon', 'evening', 'night'):
            d_out['last_time_slot'] = rd['last_time_slot']
        if isinstance(rd.get('event_cooldowns'), dict):
            ev_cds = {}
            for ck, cv in list(rd['event_cooldowns'].items())[:64]:
                if isinstance(ck, str) and ck.strip():
                    v_i = _parse_int(cv, 0)
                    if v_i > 0:
                        ev_cds[ck.strip()[:64]] = min(99, v_i)
            d_out['event_cooldowns'] = ev_cds
        if isinstance(rd.get('consumed_once'), list):
            d_out['consumed_once'] = list(dict.fromkeys(
                str(x).strip()[:64] for x in rd['consumed_once'] if isinstance(x, str) and x.strip()
            ))[:128]
        if isinstance(rd.get('pending_seeds'), list):
            clean_seeds = []
            for s in rd['pending_seeds']:
                if isinstance(s, dict) and isinstance(s.get('seed_id'), str) and s['seed_id'].strip():
                    clean_seeds.append({
                        'seed_id': s['seed_id'].strip()[:64],
                        'summary': str(s.get('summary') or '').replace('\n', ' ').strip()[:120],
                        'age': max(0, min(999, _parse_int(s.get('age'), 0))),
                    })
            d_out['pending_seeds'] = clean_seeds[-6:]
        if isinstance(rd.get('keepsake_return_seeds'), dict):
            clean_krs = {}
            for hk, hv in list(rd['keepsake_return_seeds'].items())[:8]:
                if isinstance(hk, str) and hk.strip() and isinstance(hv, dict):
                    clean_krs[hk.strip()[:32]] = copy.deepcopy(hv)
            d_out['keepsake_return_seeds'] = clean_krs
        max_th_seq = 0
        if isinstance(rd.get('active_threads'), list):
            clean_th = []
            seen_th = set()
            for t in rd['active_threads']:
                if not isinstance(t, dict):
                    continue
                tid = str(t.get('id') or '').strip()[:24]
                topic = re.sub(r'[\r\n]+', ' ', str(t.get('topic') or '')).strip()[:60]
                if not tid or not topic or tid in seen_th:
                    continue
                seen_th.add(tid)
                raw_who = t.get('who') if isinstance(t.get('who'), list) else ()
                who_list = [str(w).strip() for w in raw_who if isinstance(w, str) and str(w).strip() in _VALID_MEMORY_ACTORS]
                clean_th.append({
                    'id': tid,
                    'who': list(dict.fromkeys(who_list)),
                    'topic': topic,
                    'tension': 'hard' if t.get('tension') == 'hard' else 'soft',
                    'age': max(0, min(999, _parse_int(t.get('age'), 0))),
                    'touches': max(0, min(999, _parse_int(t.get('touches'), 0))),
                })
                tm = re.fullmatch(r'TH-(\d+)', tid)
                if tm:
                    max_th_seq = max(max_th_seq, int(tm.group(1)))
            d_out['active_threads'] = clean_th[-8:]
        d_out['next_thread_seq'] = max(1, max_th_seq + 1, _parse_int(rd.get('next_thread_seq'), 1))
        if isinstance(rd.get('offstage_clocks'), dict):
            clean_clks = {}
            for cid, cst in list(rd['offstage_clocks'].items())[:32]:
                if isinstance(cid, str) and cid.strip() and isinstance(cst, dict):
                    clean_clks[cid.strip()[:48]] = {
                        'p': max(0, min(99, _parse_int(cst.get('p'), 0))),
                        'ph': max(0, min(99, _parse_int(cst.get('ph'), 0))),
                        'so': bool(cst.get('so')),
                        'cd': max(0, min(99, _parse_int(cst.get('cd'), 0))),
                    }
            d_out['offstage_clocks'] = clean_clks
        if isinstance(rd.get('recent_channels'), list):
            d_out['recent_channels'] = [str(c).strip()[:32] for c in rd['recent_channels'] if isinstance(c, str) and c.strip()][-8:]
        if isinstance(rd.get('recent_motifs'), list):
            d_out['recent_motifs'] = [str(m).strip()[:32] for m in rd['recent_motifs'] if isinstance(m, str) and m.strip()][-8:]
    raw_mind = raw.get('npc_mind') if isinstance(raw.get('npc_mind'), dict) else {}
    for name in NPC_MIND_TARGETS:
        rm = raw_mind.get(name)
        if not isinstance(rm, dict):
            continue
        mood_txt = re.sub(r'[\r\n|]+', ' ', str(rm.get('mood') or '')).strip()[:40]
        mood_ttl = max(0, min(4, _parse_int(rm.get('mood_ttl'), 0)))
        if not mood_txt or mood_ttl <= 0:
            mood_txt = ''
            mood_ttl = 0
        preocc = re.sub(r'[\r\n|]+', ' ', str(rm.get('preoccupation') or '')).strip()[:64]
        if not preocc and 'preoccupation' not in rm:
            preocc = base['npc_mind'][name]['preoccupation']
        clean_imps = []
        raw_imps = rm.get('impressions')
        if isinstance(raw_imps, list):
            for item in raw_imps:
                if isinstance(item, dict):
                    itxt = re.sub(r'[\r\n|]+', ' ', str(item.get('text') or '')).strip()[:48]
                    ittl = max(0, min(8, _parse_int(item.get('ttl'), 4)))
                    if itxt and ittl > 0:
                        clean_imps.append({'text': itxt, 'ttl': ittl})
                elif isinstance(item, str) and item.strip():
                    itxt = re.sub(r'[\r\n|]+', ' ', item).strip()[:48]
                    if itxt:
                        clean_imps.append({'text': itxt, 'ttl': 4})
        aff_delta = max(-20, min(20, _parse_int(rm.get('aff_delta_last'), 0)))
        resentment = max(0, min(100, _parse_int(rm.get('resentment'), 0)))
        shift_kind = str(rm.get('last_shift_kind') or '').strip()
        if shift_kind not in ('', 'coy_fluster', 'warm_gain', 'true_friction'):
            shift_kind = ''
        clean_hist = []
        raw_hist = rm.get('aff_hist')
        if isinstance(raw_hist, list):
            for item in raw_hist[-3:]:
                if not isinstance(item, dict):
                    continue
                h_round = _parse_int(item.get('round'), 0)
                h_delta = max(-20, min(20, _parse_int(item.get('delta'), 0)))
                h_tags = ([str(t)[:24] for t in item.get('tags') if isinstance(t, str) and t.strip()][:6]
                          if isinstance(item.get('tags'), list) else [])
                if h_round > 0:
                    clean_hist.append({'round': h_round, 'delta': h_delta, 'tags': h_tags})
        recover_left = max(0, min(2, _parse_int(rm.get('recover_left'), 0)))
        base['npc_mind'][name] = {
            'mood': mood_txt,
            'mood_ttl': mood_ttl,
            'preoccupation': preocc,
            'impressions': clean_imps[-4:],
            'aff_delta_last': aff_delta,
            'resentment': resentment,
            'last_shift_kind': shift_kind,
            'relations': normalize_relations(rm.get('relations')) if name in HEROINES else {},
            'aff_hist': clean_hist if name in HEROINES else [],
            'recover_left': recover_left if name in HEROINES else 0,
        }
    if isinstance(raw.get('lifecycle'), dict):
        rlc = copy.deepcopy(raw['lifecycle'])
        rlc.pop('legacy_counters', None)
        rlc['version'] = 2
        base['lifecycle'].update(rlc)
    if isinstance(raw.get('runtime'), dict):
        rrt = raw['runtime']
        for k in base['runtime']:
            if k in rrt:
                base['runtime'][k] = copy.deepcopy(rrt[k])
    if isinstance(raw.get('rendered_sha256'), dict):
        for k in base['rendered_sha256']:
            if isinstance(raw['rendered_sha256'].get(k), str):
                base['rendered_sha256'][k] = raw['rendered_sha256'][k]
    base['arrivals'] = normalize_arrivals_state(raw.get('arrivals'))
    return base


default_save_state = default_state
normalize_save_state = normalize_state


VALID_USAGE_MODES = ('gift', 'consumable_host', 'consumable_target', 'reusable_tool', 'deployable_device')

HOST_STAMINA_CAP_CEILING = 200
_HOST_CAP_RE = re.compile(r'^host_cap:stamina:([1-9]\d{0,2})(?::([^:\r\n|]{2,60}))?$')
_HOST_ENDURE_RE = re.compile(r'^host_endure:(L[1-3]):([^:\r\n|]{4,60})$')
_HOST_VITAL_RE = re.compile(r'^host_vital:([1-9]\d{0,2}):(L[1-3]):([^:\r\n|]{4,60})$')


def parse_host_cap_effect(eff):
    """Parse 'host_cap:stamina:<delta>[:<desc>]' -> (delta, desc) or None."""
    m = _HOST_CAP_RE.fullmatch(str(eff or '').strip())
    if not m:
        return None
    delta = max(1, min(50, int(m.group(1))))
    desc = str(m.group(2) or '').strip()
    return (delta, desc)


def parse_host_endure_effect(eff):
    """Parse 'host_endure:<L1|L2|L3>:<desc>' -> (level_str, level_int, desc) or None."""
    m = _HOST_ENDURE_RE.fullmatch(str(eff or '').strip())
    if not m:
        return None
    lv = m.group(1).strip()
    return (lv, int(lv[1]), m.group(2).strip())


def parse_host_vital_effect(eff):
    """Parse 'host_vital:<delta>:<L1|L2|L3>:<desc>' -> (delta, level_str, level_int, desc) or None."""
    m = _HOST_VITAL_RE.fullmatch(str(eff or '').strip())
    if not m:
        return None
    delta = max(1, min(50, int(m.group(1))))
    lv = m.group(2).strip()
    return (delta, lv, int(lv[1]), m.group(3).strip())


def is_host_law_effect(eff):
    s = str(eff or '').strip()
    return bool(
        parse_host_cap_effect(s)
        or parse_host_endure_effect(s)
        or parse_host_vital_effect(s)
    )


def compute_host_stamina_profile(state, *, base_max=100, cap_ceiling=HOST_STAMINA_CAP_CEILING):
    """Compute host dynamic stamina max and endurance tier from active carried items."""
    base = max(100, int(base_max or 100))
    ceiling = max(base, int(cap_ceiling or HOST_STAMINA_CAP_CEILING))
    raw_bonus = 0
    endure_lv = 0
    laws = []
    active_items = ((state or {}).get('items') or {}).get('active') or []
    for it in active_items:
        if not isinstance(it, dict):
            continue
        status = str(it.get('status') or '仓库中').strip()
        qty = _parse_int(it.get('quantity'), 1)
        if status != '仓库中' or qty < 1 or it.get('remaining_turns') == 0:
            continue
        eff = str(it.get('system_effect') or '').strip()
        if not eff:
            continue
        cap_p = parse_host_cap_effect(eff)
        if cap_p:
            delta, desc = cap_p
            raw_bonus += delta
            laws.append({
                'item_id': str(it.get('id') or ''),
                'item_name': str(it.get('name') or ''),
                'kind': 'host_cap',
                'cap_bonus': delta,
                'endure_level': 0,
                'desc': desc or f'宿主体力上限 +{delta}',
            })
            continue
        end_p = parse_host_endure_effect(eff)
        if end_p:
            lv_s, lv_i, desc = end_p
            endure_lv = max(endure_lv, lv_i)
            laws.append({
                'item_id': str(it.get('id') or ''),
                'item_name': str(it.get('name') or ''),
                'kind': 'host_endure',
                'cap_bonus': 0,
                'endure_level': lv_i,
                'endure_label': lv_s,
                'desc': desc,
            })
            continue
        vit_p = parse_host_vital_effect(eff)
        if vit_p:
            delta, lv_s, lv_i, desc = vit_p
            raw_bonus += delta
            endure_lv = max(endure_lv, lv_i)
            laws.append({
                'item_id': str(it.get('id') or ''),
                'item_name': str(it.get('name') or ''),
                'kind': 'host_vital',
                'cap_bonus': delta,
                'endure_level': lv_i,
                'endure_label': lv_s,
                'desc': desc,
            })
    effective_max = min(ceiling, base + raw_bonus)
    effective_bonus = max(0, effective_max - base)
    return {
        'base_max': base,
        'bonus_max': effective_bonus,
        'raw_bonus': raw_bonus,
        'stamina_max': effective_max,
        'ceiling': ceiling,
        'endure_level': endure_lv,
        'laws': laws,
    }


def infer_usage_mode(sys_eff='', giftable=True, explicit_mode=''):
    mode = str(explicit_mode or '').strip()
    if mode in VALID_USAGE_MODES:
        return mode
    eff = str(sys_eff or '').strip()
    if eff.startswith('host_stamina:'):
        return 'consumable_host'
    if eff.startswith(('host_cap:', 'host_endure:', 'host_vital:')):
        return 'reusable_tool'
    if eff.startswith('buff:'):
        return 'consumable_target'
    if eff.startswith('deploy_device:'):
        return 'deployable_device'
    return 'gift' if giftable else 'reusable_tool'


def normalize_item_dict(it):
    dur = str(it.get('duration') if it.get('duration') is not None else '无').strip() or '无'
    rem_turns = it.get('remaining_turns')
    if rem_turns is None:
        rem_str = str(it.get('remaining') or '').strip()
        m = re.match(r'^(\d+)\s*回合$', rem_str)
        if m:
            rem_turns = int(m.group(1))
        elif '临时' in str(it.get('type') or '') and re.fullmatch(r'\d+', dur):
            rem_turns = int(dur)
    if rem_turns is not None:
        rem_turns = max(0, _parse_int(rem_turns, 0))
    remaining_str = f'{rem_turns}回合' if rem_turns is not None else (str(it.get('remaining') or '无').strip() or '无')
    sys_eff = str(it.get('system_effect') or '').strip()
    giftable = it.get('giftable')
    if type(giftable) is not bool:
        if isinstance(giftable, str):
            giftable = giftable.strip() not in ('否', 'false', 'False', '0', '不可赠予')
        else:
            giftable = not bool(sys_eff)
    usage_mode = infer_usage_mode(sys_eff, giftable, it.get('usage_mode'))
    hidden_raw = it.get('hidden')
    if type(hidden_raw) is bool:
        hidden = hidden_raw
    elif isinstance(hidden_raw, str) and hidden_raw.strip():
        hidden = hidden_raw.strip() not in ('否', 'false', 'False', '0')
    else:
        hidden = True
    raw_pref = it.get('preferred_by')
    if isinstance(raw_pref, str):
        pref_list = [x.strip() for x in re.split(r'[、,，/\s]+', raw_pref) if x.strip() in HEROINES]
    elif isinstance(raw_pref, (list, tuple)):
        pref_list = [str(x).strip() for x in raw_pref if str(x).strip() in HEROINES]
    else:
        pref_list = []
    pref_list = list(dict.fromkeys(pref_list))
    raw_grade = str(it.get('grade') or '').strip().upper()
    grade = raw_grade if raw_grade in ('T1', 'T2', 'T3', 'T4') else ''
    raw_fused = it.get('fused_from')
    if isinstance(raw_fused, (list, tuple)):
        fused_from = [str(x).strip()[:24] for x in raw_fused if str(x).strip()][:4]
    elif isinstance(raw_fused, str) and raw_fused.strip():
        fused_from = [x.strip()[:24] for x in re.split(r'[+＋、,，|｜]+', raw_fused) if x.strip()][:4]
    else:
        fused_from = []
    out = {
        'id': str(it.get('id') or '').strip(),
        'name': str(it.get('name') or '未命名道具').strip(),
        'type': str(it.get('type') or '永久性').strip(),
        'category': str(it.get('category') or '').strip(),
        'grade': grade,
        'usage_mode': usage_mode,
        'desc': str(it.get('desc') or '未填写').strip(),
        'quantity': max(1, _parse_int(it.get('quantity'), 1)),
        'obtain_round': str(it.get('obtain_round') if it.get('obtain_round') is not None else '').strip(),
        'status': str(it.get('status') or '仓库中').strip(),
        'location': str(it.get('location') or '无').strip(),
        'spot': str(it.get('spot') or '').strip(),
        'hidden': hidden,
        'installed_clock': str(it.get('installed_clock') or '').strip(),
        'detected_risk': max(0, min(100, _parse_int(it.get('detected_risk'), 0))),
        'target': str(it.get('target') or '未使用').strip(),
        'duration': dur,
        'remaining': remaining_str,
        'remaining_turns': rem_turns,
        'expire_rule': str(it.get('expire_rule') or '无').strip(),
        'usage_record': str(it.get('usage_record') or '无').strip(),
        'remark': str(it.get('remark') or it.get('note') or '无').strip() or '无',
        'system_effect': sys_eff,
        'giftable': giftable,
        'preferred_by': pref_list,
    }
    if 'sub_location' in it and out['status']=='已部署':
        out['sub_location'] = str(it['sub_location'] or '')[:48]
    if 'signal_live' in it:
        out['signal_live'] = bool(it.get('signal_live', True))
    if it.get('seized_reason'):
        out['seized_reason'] = str(it.get('seized_reason') or '').strip()[:80]
    if it.get('seized_clock'):
        out['seized_clock'] = str(it.get('seized_clock') or '').strip()[:32]
    if isinstance(it.get('offline_alert'), dict) and out['status'] == '已部署':
        oa = it['offline_alert']
        lvl = str(oa.get('level') or 'idle').strip()
        if lvl not in ('hot', 'info', 'idle'):
            lvl = 'idle'
        oa_sum = str(oa.get('summary') or '').strip()[:80]
        if oa_sum:
            out['offline_alert'] = {
                'level': lvl,
                'kind': str(oa.get('kind') or '').strip()[:24],
                'summary': oa_sum,
                'clock': str(oa.get('clock') or '').strip()[:32],
                'round': max(0, _parse_int(oa.get('round'), 0)),
            }
    if re.fullmatch(r'(?:SHOP|DYN)-[0-9]+', str(it.get('catalog_id') or '')):
        out['catalog_id'] = it['catalog_id']
    paid_p = _parse_int(it.get('paid_price'), 0)
    if paid_p > 0:
        out['paid_price'] = paid_p
    if fused_from:
        out['fused_from'] = fused_from
    raw_bm = str(it.get('buff_modifier') or '').strip()
    if raw_bm in VALID_BUFF_MODIFIERS:
        out['buff_modifier'] = raw_bm
    if it.get('buff_washable') is True:
        out['buff_washable'] = True
    wd_meta = normalize_wardrobe_meta(it.get('wardrobe'))
    if wd_meta:
        out['wardrobe'] = wd_meta
    return out


_SHOP_GRADE_SHORT_MAP = {
    'T1': 'T1 初阶',
    'T2': 'T2 进阶',
    'T3': 'T3 稀缺',
    'T4': 'T4 终局',
}
_SHOP_GRADE_CAP_MAP = {'T1': 5, 'T2': 3, 'T3': 2, 'T4': 1}


def normalize_dynamic_shop_item(entry):
    """Normalize a single dynamic_catalog (DYN-*) entry to canonical schema so all callers see uniform fields."""
    if not isinstance(entry, dict):
        return None
    did = str(entry.get('id') or '').strip()
    if not re.fullmatch(r'DYN-\d+', did):
        return None
    name = re.sub(r'[\r\n|]+', ' ', str(entry.get('name') or '')).strip()[:32]
    if not name:
        return None
    price = max(1, _parse_int(entry.get('price'), 12))
    raw_grade = str(entry.get('grade') or '').strip().upper()
    if raw_grade not in _SHOP_GRADE_SHORT_MAP:
        raw_grade = 'T1' if price <= 20 else ('T2' if price <= 48 else ('T3' if price <= 95 else 'T4'))
    grade = raw_grade
    grade_label = str(entry.get('grade_label') or '').strip() or _SHOP_GRADE_SHORT_MAP[grade]
    tier = str(entry.get('tier') or '').strip().lower()
    if tier not in ('low', 'mid', 'high'):
        tier = 'low' if grade == 'T1' else ('mid' if grade == 'T2' else 'high')
    sys_eff = str(entry.get('system_effect') or '').strip()
    gift_raw = entry.get('giftable')
    if type(gift_raw) is bool:
        giftable = gift_raw
    else:
        giftable = str(entry.get('usage_mode') or '').strip() == 'gift'
    usage_mode = infer_usage_mode(sys_eff, giftable, entry.get('usage_mode'))
    category = str(entry.get('category') or '').strip().lower()
    if category not in ('sensual', 'covert', 'daily'):
        category = 'covert' if (usage_mode == 'deployable_device' or is_host_law_effect(sys_eff)) else ('sensual' if sys_eff.startswith(('buff:', 'aura:')) else 'daily')
    shelf = str(entry.get('shelf') or '').strip().lower()
    if shelf not in ('abyss', 'concierge'):
        shelf = 'concierge' if (category == 'daily' and not sys_eff) else 'abyss'
    is_cons = (usage_mode == 'consumable_target')
    pack_qty = max(1, min(3, _parse_int(entry.get('pack_qty'), 1))) if is_cons else 1
    cap_raw = entry.get('max_per_save')
    if cap_raw is None:
        max_per_save = _SHOP_GRADE_CAP_MAP[grade]
    else:
        max_per_save = max(1, min(_SHOP_GRADE_CAP_MAP[grade], _parse_int(cap_raw, _SHOP_GRADE_CAP_MAP[grade])))
    raw_pref = entry.get('preferred_by')
    if isinstance(raw_pref, str):
        pref_list = [x.strip() for x in re.split(r'[、,，/\s]+', raw_pref) if x.strip() in HEROINES]
    elif isinstance(raw_pref, (list, tuple)):
        pref_list = [str(x).strip() for x in raw_pref if str(x).strip() in HEROINES]
    else:
        pref_list = []
    pref_list = list(dict.fromkeys(pref_list))
    raw_ureq = entry.get('unlock_req')
    unlock_req = copy.deepcopy(raw_ureq) if isinstance(raw_ureq, dict) and raw_ureq else None
    out = {
        'id': did,
        'name': name,
        'shelf': shelf,
        'grade': grade,
        'grade_label': grade_label,
        'tier': tier,
        'category': category,
        'usage_mode': usage_mode,
        'pack_qty': pack_qty,
        'price': price,
        'type': str(entry.get('type') or ('临时性（消耗品）' if is_cons else '永久性')).strip(),
        'desc': re.sub(r'[\r\n|]+', ' ', str(entry.get('desc') or '')).strip()[:200],
        'duration': str(entry.get('duration') or '无').strip() or '无',
        'expire_rule': str(entry.get('expire_rule') or ('消耗归零后归档' if is_cons else '无')).strip(),
        'system_effect': sys_eff,
        'giftable': bool(giftable),
        'max_per_save': max_per_save,
        'unlock_req': unlock_req,
        'source': str(entry.get('source') or 'ai_restock').strip() or 'ai_restock',
        'query': re.sub(r'[\r\n|]+', ' ', str(entry.get('query') or '')).strip()[:80],
    }
    if pref_list:
        out['preferred_by'] = pref_list
    tip = re.sub(r'[\r\n|]+', ' ', str(entry.get('tactical_tip') or '')).strip()[:90]
    if tip:
        out['tactical_tip'] = tip
    raw_bm_d = str(entry.get('buff_modifier') or '').strip()
    if raw_bm_d in INHERITABLE_BUFF_MODIFIERS:
        out['buff_modifier'] = raw_bm_d
    if entry.get('buff_washable') is True:
        out['buff_washable'] = True
    wd_meta = normalize_wardrobe_meta(entry.get('wardrobe'))
    if wd_meta:
        out['wardrobe'] = wd_meta
    return out



def render_memory_txt(state, mem_layers):
    """Deterministically render 存档/全局记忆库.txt (read-only projection of JSON truth)."""
    state = normalize_state(state)
    panels = state['panels']
    host = panels['系统宿主']
    lines = [
        '===========================================',
        '               ⚠️ 板块三⚠️全局记忆库',
        '==========================================',
        '（只读视图：由 save_store 从 save_state.json + memory_store.json 单向自动渲染，正式互动以 JSON 为唯一真相）',
        '【实时面板快照】',
        '▶ 当前最新数值',
        f"[系统宿主] 积分 {host['积分']} | 经验值 {host['经验值']} | 体力 {host['体力']} | 魅力 {host['魅力']} | 商业嗅觉 {host['商业嗅觉']}",
    ]
    for name in ('沈知韫', '徐念薇', '苏婉青'):
        p = panels[name]
        lines.append(
            f"[{name}] 好感 {p['好感']} | 堕落 {p['堕落']} | 欲望 {p['欲望']} | 羞耻 {p['羞耻']} "
            f"| 体力 {p['体力']} | 高潮 {p['高潮']}% | 内射 {p['内射']}次 | 怀孕 {p['怀孕']} | 被动 Lv.{p['被动']}"
        )
    lines.append('')

    lines.append('【人物所在】')
    for name in PRESENCE_ORDER:
        info = state['presence'].get(name) or {'location': DEFAULT_PRESENCE[name][0], 'reason': DEFAULT_PRESENCE[name][1]}
        lines.append(f"{name}：{info['location']} | 事由：{info['reason']}")
    lines.append('')

    lines.append('【当前激活微状态】')
    for name in HEROINES:
        ms = state['micro_states'][name]
        row = ' | '.join(f"{k}: {str(bool(ms.get(k, False))).lower()}" for k in MICRO_STATES)
        lines.append(f'▶ {name}')
        lines.append(f'  {row}')
    lines.append('')
    lines.append('==================================================')

    lines.append('【当前持久化状态与BUFF】')
    buffs_v3 = state.get('buffs') or default_buffs_state()
    host_buffs = buffs_v3.get('host') or []
    lines.append('▶ 系统宿主（持续法则）')
    if not host_buffs:
        lines.append('  - 无')
    else:
        for b in host_buffs:
            dlbl = BUFF_DOMAIN_LABELS.get(b.get('domain', ''), b.get('domain', ''))
            lines.append(f"  - [{b['name']}] [{dlbl}/{b.get('tier', 'L1')}] 剩余时效: {b['turns']}回合 ({b['effect']})")
    zone_buffs = buffs_v3.get('zones') or []
    lines.append('▶ 房间环境法则')
    if not zone_buffs:
        lines.append('  - 无')
    else:
        for b in zone_buffs:
            dlbl = BUFF_DOMAIN_LABELS.get(b.get('domain', ''), b.get('domain', ''))
            loc_tag = b.get('location') or '当前场所'
            if b.get('sub_location'):
                loc_tag = f"{loc_tag}·{b['sub_location']}"
            lines.append(f"  - [{b['name']}] [{dlbl}/{b.get('tier', 'L1')}@{loc_tag}] 剩余时效: {b['turns']}回合 ({b['effect']})")
    actor_buffs = buffs_v3.get('actors') or {}
    for name in ('沈知韫', '苏婉青', '徐念薇'):
        lines.append(f'▶ {name}')
        blist = actor_buffs.get(name) or []
        if not blist:
            lines.append('  - 无')
        else:
            for b in blist:
                dlbl = BUFF_DOMAIN_LABELS.get(b.get('domain', ''), b.get('domain', ''))
                lines.append(f"  - [{b['name']}] [{dlbl}/{b.get('tier', 'L1')}] 剩余时效: {b['turns']}回合 ({b['effect']})")
    expired_notices = state.get('just_expired_buffs') or []
    if expired_notices:
        lines.append('▶ 本轮刚消退状态（只读提示）')
        for eb in expired_notices:
            who_tag = eb.get('target') or ('宿主' if eb.get('scope') == 'host' else '房间环境')
            lines.append(f"  - [{eb['name']}]（{who_tag} · 已消退）")
    lines.append('')
    lines.append('==================================================')

    lines.append('【回合计数器】')
    for k, v in state['counters'].items():
        lines.append(f'  {k}: {v}')
    lines.append('')

    vig = state['vigilance']
    lines.append('【监视状态】')
    lines.append(f"徐承邺位置：{vig['位置']}")
    for name in VIGILANCE_TARGETS:
        t = vig['目标'][name]
        reason = str(t.get('动因') or '').replace('|', ' ').replace('\n', ' ').strip()[:48]
        suffix = f" | 动因：{reason}" if reason and (t.get('警惕', 0) > 0 or t.get('发现', 0) > 0) else ''
        lines.append(f"徐承邺_{name}：警惕 {t['警惕']} | 发现 {t['发现']} | 发现几率 {t['发现几率']}{suffix}")
    lines.append('')

    tasks = state['tasks']
    lines.append('【任务状态】')
    cur = tasks.get('current')
    if cur:
        tline = (
            f"当前任务：{cur.get('id', '')} | {cur.get('title', '')} | {cur.get('target', '')}·{cur.get('attr', '')}·{cur.get('value', '')} "
            f"| {cur.get('tier', '')} | {cur.get('item_desc', '')} | {cur.get('status', '进行中')} |发布回合{cur.get('issue_round', 1)}"
        )
        if cur.get('complete_round'):
            tline += f" |完成回合{cur['complete_round']}"
        lines.append(tline)
    else:
        lines.append('当前任务：（无）')
    if tasks.get('history'):
        lines.append('最近完成：')
        for h in tasks['history']:
            lines.append(' ' + h)
    else:
        lines.append('最近完成：（空）')
    pending = tasks.get('pending_items') or []
    if not pending:
        lines.append('待发道具：（无）')
    elif len(pending) == 1:
        lines.append('待发道具：' + pending[0])
    else:
        lines.append('待发道具：')
        for pitem in pending:
            lines.append(' ' + pitem)
    lines.append('')

    lines.append('【道具倒计时】')
    timers = [
        it for it in state['items']['active']
        if it.get('remaining_turns') is not None
    ]
    if not timers:
        lines.append('（空）')
    else:
        for it in timers:
            lines.append(f"{it['id']}：{it['remaining_turns']}回合 | 名称：{it['name']} | 状态：进行中")
    lines.append('')

    shop = state['shop']
    lines.append('【商城与回响状态】')
    redeemed = shop.get('redeemed') or {}
    if redeemed:
        parts = [f'{k}×{int(v)}' for k, v in sorted(redeemed.items()) if int(v) > 0]
        lines.append('已兑统计：' + (' | '.join(parts) if parts else '（无）'))
    else:
        lines.append('已兑统计：（无）')
    if shop.get('recent'):
        lines.append('最近兑换：')
        for row in shop['recent']:
            lines.append(' ' + str(row).replace('\n', ' ').strip())
    else:
        lines.append('最近兑换：（无）')
    if shop.get('echoes'):
        lines.append('待播回响：')
        for e in shop['echoes']:
            lines.append(f" {e.get('kind', 'shop')} | {e.get('ref', e.get('id', ''))} | {e.get('summary', '')}")
    else:
        lines.append('待播回响：（无）')
    lines.append('')

    intel = state['intel']
    lines.append('【商业情报与杠杆状态】')
    lines.append('持有情报：' + (' | '.join(intel['held']) if intel['held'] else '（无）'))
    lines.append('已耗情报：' + (' | '.join(intel['consumed']) if intel['consumed'] else '（无）'))
    lines.append(f"苏婉青AB接触：{intel['su_ab_contacts']}")
    lines.append(f"商业杠杆预备：已预备({intel['leverage_armed']})" if intel['leverage_armed'] else '商业杠杆预备：未启用')
    if int(intel.get('leverage_charges', 0) or 0) > 0:
        lines.append(f"商业杠杆护盾：剩余 {int(intel['leverage_charges'])} 次")
    if int(intel.get('pr_suppress_day', 0) or 0) > 0:
        lines.append(f"资本公关压风声：第 {int(intel['pr_suppress_day'])} 天已动用")
    if int(intel.get('leverage_refill_day', 0) or 0) > 0:
        lines.append(f"再生暗牌充能：第 {int(intel['leverage_refill_day'])} 天已动用")
    lines.append('')

    intl = state.get('intimate') or default_intimate()
    hp = intl.get('host_phys') or default_host_phys()
    bd = intl.get('body_dev') or default_body_dev()
    ks_list = [k for k in (intl.get('keepsakes') or []) if isinstance(k, dict) and k.get('name')]
    has_host_phys = (
        int(hp.get('desire', 0) or 0) > 0
        or int(hp.get('vigor', 100) if hp.get('vigor') is not None else 100) < 100
        or int(hp.get('release_count', 0) or 0) > 0
    )
    has_body_dev = any(
        int((bd.get(h) or {}).get(z, 0) or 0) > 0
        for h in HEROINES for z in BODY_ZONES
    )
    has_intimate_notes = (
        intl.get('scene_active')
        or intl.get('privacy', 'open_public') != 'open_public'
        or bool(intl.get('sub_location'))
        or int(intl.get('noise_risk') or 0) > 0
        or has_host_phys
        or has_body_dev
        or bool(ks_list)
        or any(
            (intl.get('attire', {}).get(h) or {}).get('state', 'neat') != 'neat'
            or (intl.get('attire', {}).get(h) or {}).get('outfit', 'default') != 'default'
            or bool((intl.get('attire', {}).get(h) or {}).get('gifted_items'))
            or bool(intl.get('traces', {}).get(h))
            for h in HEROINES
        )
        or any(int(v or 0) > 0 for v in (intl.get('inter_heroine') or {}).values())
    )
    if has_intimate_notes:
        lines.append('【情欲与空间态势】')
        priv_lbl = PRIVACY_LABELS.get(intl.get('privacy', 'open_public'), '公共开放')
        sub_loc = intl.get('sub_location') or '主区'
        mode_lbl = f"亲密进行中(第{intl.get('session_beats', 0)}拍)" if intl.get('scene_active') else '常规态'
        actors_lbl = '、'.join(intl.get('present_actors') or []) or ('独处' if intl.get('room_confirmed') else '按地点常规在场')
        lines.append(f"场景：{sub_loc} | 隐私：{priv_lbl} | 状态：{mode_lbl} | 声响风险：{int(intl.get('noise_risk') or 0)} | 同室：{actors_lbl}")
        if has_host_phys:
            lines.append(
                f"  宿主生理：欲望 {int(hp.get('desire', 0) or 0)}/100 | 亲密耐力 {int(hp.get('vigor', 100) if hp.get('vigor') is not None else 100)}/100"
                f" | 累计释放 {int(hp.get('release_count', 0) or 0)}次"
            )
        cues_map = intl.get('body_cues') if isinstance(intl.get('body_cues'), dict) else {}
        for h in HEROINES:
            att = (intl.get('attire') or {}).get(h) or {}
            trs = (intl.get('traces') or {}).get(h) or []
            h_bd = bd.get(h) or {}
            sig_z = HEROINE_SIGNATURE_ZONES.get(h, '')
            dev_bits = [
                f"{BODY_ZONE_LABELS.get(z, z)}{'★' if z == sig_z else ''}{int(h_bd.get(z, 0) or 0)}"
                for z in BODY_ZONES if int(h_bd.get(z, 0) or 0) > 0
            ]
            bits = []
            if att.get('outfit', 'default') != 'default' or att.get('state', 'neat') != 'neat':
                bits.append(f"衣着={att.get('outfit', 'default')}({ATTIRE_LABELS.get(att.get('state', 'neat'), '整洁')})")
            if att.get('gifted_items'):
                bits.append('已获赠=' + '、'.join(att['gifted_items']))
            wd_h = ((intl.get('wardrobe') or {}).get(h) or {})
            wd_eq = wd_h.get('equipped') or {}
            wd_by_id = {x.get('id'): x for x in (wd_h.get('owned') or ()) if isinstance(x, dict) and x.get('id')}
            wd_st = wd_h.get('slot_state') or {}
            eq_bits = []
            for sl in WARDROBE_SLOTS:
                wid_s = wd_eq.get(sl)
                if wid_s and wid_s in wd_by_id:
                    sl_lbl = WARDROBE_SLOT_LABELS.get(sl, sl)
                    st_s = wd_st.get(sl, 'intact')
                    eq_bits.append(f"{sl_lbl}:{wd_by_id[wid_s].get('name', wid_s)}" + (f"({st_s})" if st_s != 'intact' else ''))
            if eq_bits:
                bits.append('8槽穿搭=' + '/'.join(eq_bits))
            if trs:
                bits.append('痕迹=' + '、'.join(f"{t['kind']}({t['turns']}轮)" for t in trs))
            if dev_bits:
                bits.append('身体开发=' + '/'.join(dev_bits))
            h_cue_names = [
                HEROINE_BODY_CUE_INDEX[cid]['name']
                for cid in (cues_map.get(h) or [])
                if cid in HEROINE_BODY_CUE_INDEX
            ]
            if h_cue_names:
                bits.append('身体记忆锚点=' + '、'.join(h_cue_names))
            if bits:
                lines.append(f"  {h}：" + '；'.join(bits))
        ih_active = [f"{k}:{INTER_HEROINE_LABELS.get(int(v), str(v))}" for k, v in (intl.get('inter_heroine') or {}).items() if int(v or 0) > 0]
        if ih_active:
            lines.append('  女主暗流：' + ' | '.join(ih_active))
        if ks_list:
            ks_rows = [
                f"{k['id']}·{format_keepsake_display_name(k.get('owner', ''), k.get('name', ''))}({KEEPSAKE_METHOD_LABELS.get(k.get('method', ''), '留存')}/{KEEPSAKE_CONDITION_LABELS.get(k.get('condition', ''), '余香')}/{'失主已知' if k.get('owner_aware') else '失主未觉'}{'/已封存' if k.get('sealed') else ''})"
                for k in ks_list[:24]
            ]
            lines.append('  私密贴身珍藏：' + '；'.join(ks_rows))
        lines.append('')

    lines.append('【世界导演状态】')
    lines.append(json.dumps(state['director'], ensure_ascii=False, sort_keys=True, separators=(',', ':')))
    lines.append('')

    lines.append('【回合生命周期】')
    lines.append(json.dumps(state['lifecycle'], ensure_ascii=False, sort_keys=True, separators=(',', ':')))
    lines.append('')

    str_layers = layer_strings(mem_layers)
    for key, header in MEMORY_LAYER_HEADERS:
        lines.append(header)
        entries = str_layers[key]
        if not entries:
            lines.append('（空）')
        else:
            lines.append('\n\n'.join(entries))
        lines.append('')

    return '\n'.join(lines).rstrip() + '\n'


def _format_item_record(it):
    it = normalize_item_dict(it)
    lines = [
        f"【道具名称】：{it['name']}",
        f"【道具ID】：{it['id']}",
        f"【类型】：{it['type']}",
    ]
    if it.get('category'):
        lines.append(f"【分类】：{it['category']}")
    if it.get('grade'):
        lines.append(f"【品级】：{it['grade']}")
    lines.extend([
        f"【使用模式】：{it['usage_mode']}",
        f"【描述】：{it['desc']}",
        f"【数量】：{it['quantity']}",
        f"【获得回合】：{it['obtain_round']}",
        f"【当前状态】：{it['status']}",
        f"【位置】：{it['location']}",
    ])
    if it.get('spot') or it.get('status') == '已部署':
        lines.append(f"【安装点位】：{it.get('spot') or '隐蔽角落'}")
        lines.append(f"【隐蔽部署】：{'是' if it.get('hidden', True) else '否'}")
        if it.get('installed_clock'):
            lines.append(f"【部署时间】：{it['installed_clock']}")
        if int(it.get('detected_risk') or 0) > 0:
            lines.append(f"【暴露风险】：{int(it['detected_risk'])}")
    lines.extend([
        f"【使用对象】：{it['target']}",
        f"【时效】：{it['duration']}",
        f"【剩余时效】：{it['remaining']}",
        f"【过期规则】：{it['expire_rule']}",
        f"【使用记录】：{it['usage_record']}",
        f"【备注】：{it['remark']}",
        f"【系统效果】：{it['system_effect']}",
        f"【可赠予】：{'是' if it['giftable'] else '否'}",
    ])
    if it.get('preferred_by'):
        lines.append(f"【偏好对象】：{'、'.join(it['preferred_by'])}")
    return '\n'.join(lines)


def render_items_txt(state):
    """Deterministically render 存档/徐志北道具图鉴.txt (active / deployed / delivered / history / template)."""
    state = normalize_state(state)
    items = state['items']

    def _section(arr, empty_label):
        if not arr:
            return empty_label
        return '\n\n'.join(_format_item_record(it) for it in arr)

    return (
        '===========================================\n'
        '          ⚠️ 板块五⚠️徐志北道具图鉴 V3.0\n'
        '===========================================\n\n'
        '【AI读取规则】\n'
        '1. 本文件由 save_store 从 存档/save_state.json 单向自动渲染，供人工与只读查阅；机器真相以 JSON 为准。\n'
        '2. 仅读取 ▼活跃道具区▼ 内的条目作为徐志北当前实际持有的有效道具。\n'
        '3. ▼已部署装置区▼ 记录已暗中安装于各场景的设备，可远程查看或回原址拆除回收。\n'
        '4. ▼已交付道具区▼ 记录已赠予/交付他人的道具，不计入徐志北当前库存，也不会被商城重购覆盖。\n'
        '5. 禁止把 ▼格式模板区▼ 和 ▼已过期/已消耗道具历史区▼ 里的内容当作可用道具。\n'
        '6. 临时道具剩余回合数由引擎统一维护在 save_state.json，归零自动移入历史区。\n\n'
        '==================================================\n'
        '▼ 活跃道具区 ▼（以下为当前实际持有的全部道具）\n'
        '==================================================\n\n'
        + _section(items['active'], '（新游戏初始仓库为空，兑换道具后由注入逻辑写入此区域）')
        + '\n\n==================================================\n'
        '▼ 已部署装置区 ▼（已暗中安装于各场景的设备记录，可远程查看或回原址拆除回收）\n'
        '==================================================\n\n'
        + _section(items.get('deployed', []), '（当前为空）')
        + '\n\n==================================================\n'
        '▼ 已交付道具区 ▼（已赠予或交付给其他角色的道具记录）\n'
        '==================================================\n\n'
        + _section(items['delivered'], '（当前为空）')
        + '\n\n==================================================\n'
        '▼ 已过期/已消耗道具历史区 ▼（仅供回溯，禁止当作可用道具）\n'
        '==================================================\n\n'
        + _section(items['history'], '（当前为空）')
        + '\n\n==================================================\n'
        '▼ 格式模板区 ▼（由 save_store 维护，只读说明）\n'
        '==================================================\n\n'
        '字段顺序：道具名称 / 道具ID / 类型 / 分类 / 品级 / 使用模式 / 描述 / 数量 / 获得回合 / 当前状态 / 位置 / 安装点位 / 隐蔽部署 / 部署时间 / 暴露风险 / 使用对象 / 时效 / 剩余时效 / 过期规则 / 使用记录 / 备注 / 系统效果 / 可赠予 / 偏好对象。\n'
        '使用模式：gift / consumable_host / consumable_target / reusable_tool / deployable_device。\n'
        '系统效果：host_stamina:正整数 / host_cap:stamina:增量:说明 / host_endure:L1-L3:说明 / host_vital:增量:L1-L2:说明 / buff:名称:回合:L1-L3:domain:scope:效果 / aura:名称:L1-L2:说明 / deploy_device:camera|camera_pro|audio|aroma。\n'
    )


def _runtime_sig(data_dict):
    if not isinstance(data_dict, dict):
        return ''
    subset = {
        'story_runtime': data_dict.get('story_runtime'),
        'prologue': data_dict.get('prologue'),
    }
    return _sha256_bytes(_json_bytes(subset))


def load_bundle(root, files=None):
    """Load (state, memory_store, recent) from independently versioned JSON files."""
    root = Path(root)

    def _read_bytes(rel):
        if files is not None and rel in files:
            return files[rel]
        p = root / rel
        return p.read_bytes() if p.is_file() else None

    raw_state = _read_bytes(SAVE_STATE_PATH)
    raw_mem_store = _read_bytes(MEMORY_STORE_PATH)
    raw_recent = _read_bytes(RECENT_PLAYBACK_PATH)

    if (raw_state is None) != (raw_mem_store is None):
        raise IncompatibleSaveVersionError('状态或记忆文件缺失，已停止读取该档案。')
    recent = default_recent()
    recent_corrupt = False
    if raw_recent:
        try:
            parsed_recent = json.loads(raw_recent.decode('utf-8'))
            if isinstance(parsed_recent, dict):
                recent['playback'] = copy.deepcopy(parsed_recent.get('playback'))
                segs = parsed_recent.get('segments')
                if isinstance(segs, list):
                    recent['segments'] = [copy.deepcopy(s) for s in segs if isinstance(s, dict)][-MAX_RECENT_SEGMENTS:]
            else:
                recent_corrupt = True
        except (ValueError, UnicodeDecodeError):
            recent_corrupt = True
    # P1-13: If 近期演播.json is corrupt, auto-rebuild from .round-runtime/interaction/*.json tail instead of returning empty!
    if recent_corrupt:
        inter_dir = root / '.round-runtime' / 'interaction'
        if inter_dir.is_dir():
            seg_files = sorted(
                (p for p in inter_dir.iterdir() if p.is_file() and re.fullmatch(r'\d{12}\.json', p.name)),
                key=lambda p: p.name,
            )[-MAX_RECENT_SEGMENTS:]
            rebuilt_segs = []
            for sp_f in seg_files:
                try:
                    row = json.loads(sp_f.read_text(encoding='utf-8'))
                    if isinstance(row, dict):
                        rebuilt_segs.append({k: v for k, v in row.items() if k not in ('audit', 'before_world', 'resolution')})
                except Exception:
                    continue
            if rebuilt_segs:
                recent['segments'] = rebuilt_segs
            pb_p = inter_dir / 'playback.json'
            if pb_p.is_file():
                try:
                    pb_obj = json.loads(pb_p.read_text(encoding='utf-8'))
                    if isinstance(pb_obj, dict):
                        recent['playback'] = pb_obj
                except Exception:
                    pass

    state = default_state()
    if raw_state is not None:
        try:
            obj = json.loads(raw_state.decode('utf-8'))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError(f'存档状态文件损坏（{SAVE_STATE_PATH}）：{exc}') from exc
        require_schema(obj, SAVE_SCHEMA_VERSION, '状态')
        state = normalize_state(obj)

    mem_store = default_memory_store('', prologue_active=False)
    if raw_mem_store is not None:
        try:
            obj = json.loads(raw_mem_store.decode('utf-8'))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError(f'记忆存档文件损坏（{MEMORY_STORE_PATH}）：{exc}') from exc
        require_schema(obj, MEMORY_SCHEMA_VERSION, '记忆')
        mem_store = normalize_memory_store(obj)

    sync_body_preferences(state['intimate'], mem_store)
    return state, mem_store, recent


def render_bundle_bytes(state, mem_store, recent=None, *, data_dict=None):
    """Build byte payloads for all 存档/ files so RoundStore can commit them atomically."""
    state = normalize_state(state)
    mem_store = normalize_memory_store(mem_store)
    mem_txt = render_memory_txt(state, mem_store).encode('utf-8')
    items_txt = render_items_txt(state).encode('utf-8')
    state['rendered_sha256'] = {
        'memory_txt': _sha256_bytes(mem_txt),
        'items_txt': _sha256_bytes(items_txt),
        'data_runtime': _runtime_sig(data_dict) if data_dict is not None else state['rendered_sha256'].get('data_runtime', ''),
    }
    out = {
        RENDERED_MEMORY_PATH: mem_txt,
        RENDERED_ITEMS_PATH: items_txt,
        SAVE_STATE_PATH: _json_bytes(state),
        MEMORY_STORE_PATH: _json_bytes(mem_store),
    }
    if recent is not None:
        clean_recent = {
            'version': 1,
            'playback': copy.deepcopy(recent.get('playback')),
            'segments': [copy.deepcopy(s) for s in (recent.get('segments') or []) if isinstance(s, dict)][-MAX_RECENT_SEGMENTS:],
        }
        out[RECENT_PLAYBACK_PATH] = _json_bytes(clean_recent)
    return out


def save_bundle(stage_root, state, mem_store, recent=None, *, data_dict=None):
    """Write structured JSON state + memory_store + one-way rendered .txt views atomically into stage_root."""
    stage_root = Path(stage_root)
    payloads = render_bundle_bytes(state, mem_store, recent, data_dict=data_dict)
    for rel, raw in payloads.items():
        _atomic_write(stage_root / rel, raw)
    return payloads


def append_recent_segment(recent, segment_row, playback_state=None):
    out = copy.deepcopy(recent) if isinstance(recent, dict) else default_recent()
    segs = [s for s in (out.get('segments') or []) if isinstance(s, dict) and s.get('id') != segment_row.get('id')]
    # Keep full segment payload needed for history, known_by, decision, playback & settlement recovery; strip heavy/unused blobs.
    compact = {k: copy.deepcopy(v) for k, v in segment_row.items() if k not in ('audit', 'before_world', 'resolution')}
    segs.append(compact)
    segs.sort(key=lambda s: _parse_int(s.get('sequence'), 0))
    out['segments'] = segs[-MAX_RECENT_SEGMENTS:]
    if playback_state is not None:
        out['playback'] = copy.deepcopy(playback_state)
    return out


def update_recent_playback(recent, playback_state):
    out = copy.deepcopy(recent) if isinstance(recent, dict) else default_recent()
    out['playback'] = copy.deepcopy(playback_state)
    return out

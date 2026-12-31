"""Deterministic source compiler, prefix freezer, stream parser, and zero-cost guardrails.

Reads canonical rule/lore/character/relationship/event sources without duplicating or mutating them,
producing cache-friendly frozen prefixes (Zone 0 + Zone 1), minimal per-turn deltas (Zone 2),
background settlement prompts, and deterministic red-line checks.
"""
import hashlib
import json
from pathlib import Path
import re
import threading

import injection_core as ic
import round_runtime as rr
import save_store
import story_progression as sp
import voice_director as vd
from relationship_query import RelationshipRegistry

_SC_CACHE_LOCK = threading.RLock()
_SC_CACHE = {}
_SC_CACHE_MAX = 96


def _stat_sig(path):
    p = Path(path).resolve()
    try:
        st = p.stat()
        return (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(p), 0, -1)


def _sc_cache_get(key):
    with _SC_CACHE_LOCK:
        return _SC_CACHE.get(key)


def _sc_cache_set(key, val):
    with _SC_CACHE_LOCK:
        if len(_SC_CACHE) >= _SC_CACHE_MAX:
            _SC_CACHE.pop(next(iter(_SC_CACHE)), None)
        _SC_CACHE[key] = val
    return val

PEOPLE = ('沈知韫', '苏婉青', '徐念薇')
OPTION_NAMES = {'A': '日常互动', 'B': '社交接触', 'C': '主动行为'}

_GEN_TABLE_RE = re.compile(r'【注册表生成表开始】.*?【注册表生成表结束】', re.S)
_LIVE_FOOTER_RE = re.compile(r'\n*【正式互动入口适用边界】[^\n]*')
_CHAR_LIVE_FOOTER_RE = re.compile(r'\n*【正式连续互动】[^\n]*')
_PARAM_HEADER_RE = re.compile(r'\n*【事件参数】[^\n]*')
_INDEX_KEY_RE = re.compile(r'\s*※索引key※\s*(?:char|lore|narrative|sys)\.\S+')
_CROSS_MODULE_PTR_RE = re.compile(r'\n*【跨模块指针】[^\n]*')
_KINSHIP_DEADLINE_RE = re.compile(r'\n*【亲属关系·身份死线】[^\n]*')
_LEGACY_ONLY_LABEL_RE = re.compile(r'\n*【唯一合法表述】[^\n]*')
_MULTI_NL_RE = re.compile(r'\n{3,}')

_LINE_TAG_RE = re.compile(
    r'^\s*(?:[-*•>]\s*)*(?:\*\*)?(?:(?:旁白|叙述|人物动作|动作|角色对白|对白|台词|内心独白|内心|心声|独白)\s*[:：]\s*)?'
    r'\[(N|A|D|T)(?:[:：]([^\]]+))?\](?:\*\*)?\s*(.*)$'
)
_BARE_NARRATION_RE = re.compile(
    r'^\s*(?:[-*•>]\s*)*(?:\*\*)?(?:(?:旁白|叙述)\s*[:：]|\[(?:旁白|叙述)\])(?:\*\*)?\s*(.+)$'
)
_INLINE_TAG_SPLIT_RE = re.compile(
    r'(?:\s+|(?<=[。！？!?；;”"」』）)]))\s*(?=(?:\*\*)?(?:(?:旁白|叙述|人物动作|动作|角色对白|对白|台词|内心独白|内心|心声|独白)\s*[:：]\s*)?\[(?:N|(?:A|D|T)[:：][^\]]+)\])'
)
_DECISION_SEP_RE = re.compile(
    r'^\s*(?:#{1,6}\s*)?(?:\*\*)?'
    r'(?:[-—–=]{2,}\s*(?:DECISION|段末抉择|抉择)\s*[-—–=]*'
    r'|(?:DECISION|段末抉择|抉择)\s*[-—–=]{2,}'
    r'|【\s*(?:DECISION|段末抉择|抉择)\s*】'
    r'|#{1,6}\s*(?:DECISION|段末抉择|抉择)'
    r'|(?:DECISION|段末抉择))'
    r'(?:\*\*)?(?:\s*[（(][^)\n）]{0,20}[)）])?\s*[:：]?\s*$',
    re.I,
)
_DECISION_BLOCK_SPLIT_RE = re.compile(
    r'(?:^|\r?\n)\s*(?:#{1,6}\s*)?(?:\*\*)?'
    r'(?:'
    r'[-—–=]{2,}\s*\r?\n(?:\s*\r?\n)?\s*(?:#{1,6}\s*)?(?:\*\*)?(?:DECISION|段末抉择|抉择)\s*[-—–=]*(?:\*\*)?(?:\s*\r?\n\s*[-—–=]{2,})?'
    r'|[-—–=]{2,}\s*(?:DECISION|段末抉择|抉择)\s*[-—–=]*(?:\*\*)?(?:\s*\r?\n\s*[-—–=]{2,})?'
    r'|(?:DECISION|段末抉择|抉择)\s*[-—–=]{2,}(?:\*\*)?'
    r'|【\s*(?:DECISION|段末抉择|抉择)\s*】(?:\*\*)?'
    r'|#{1,6}\s*(?:\*\*)?(?:DECISION|段末抉择|抉择)(?:\*\*)?'
    r'|(?:DECISION|段末抉择)(?:\*\*)?'
    r')'
    r'(?:\s*[（(][^)\n）]{0,20}[)）])?\s*[:：]?\s*(?=\r?\n|$)',
    re.I,
)
_INLINE_DECISION_SEP_RE = re.compile(
    r'\s*(?:\*\*)?(?:[-—–=]{3,}\s*DECISION\s*[-—–=]{3,}|[-—–=]{2,}\s*DECISION\s*[-—–=]{2,})(?:\*\*)?\s*',
    re.I,
)
_BARE_DIVIDER_RE = re.compile(r'^\s*[-—–=*_]{3,}\s*$')
_PROMPT_LINE_RE = re.compile(
    r'^\s*(?:[-*•>]\s*)*(?:#{1,6}\s*)?(?:\*\*)?'
    r'(?:PROMPT|提示|抉择提示|段末提示|当前局面|局面提示|抉择)'
    r'(?:\*\*)?\s*[:：]\s*(?:\*\*)?(.*)$',
    re.I,
)
_OPT_TIER_LABEL = r'(?:日常互动|社交接触|主动行为|日常|社交|主动|\d+\s*(?:体力|⚡))'
_OPT_LINE_RE = re.compile(
    r'^\s*(?:[-*•>]\s*)*(?:#{1,6}\s*)?(?:\*\*)?'
    r'(?:'
    r'(?:选项\s*)?([ABC])(?:\*\*)?(?:\s*\[(?i:MOVE)[:：]\s*([^\]]+?)\s*\])?(?:\*\*)?'
    r'(?:\s*(?:[·•\-—]\s*' + _OPT_TIER_LABEL + r'(?:\s*[（(][^）)\n]{1,16}[)）])?'
    r'|[（(\[]\s*' + _OPT_TIER_LABEL + r'[^）)\]\n]{0,16}[)）\]])(?:\s*\[(?i:MOVE)[:：]\s*([^\]]+?)\s*\])?(?:\*\*)?)?'
    r'\s*[:：.、)）]\s*'
    r'|[\[【(（]\s*([ABC])\s*[\]】)）](?:\*\*)?(?:\s*\[(?i:MOVE)[:：]\s*([^\]]+?)\s*\])?(?:\*\*)?'
    r'(?:\s*(?:[·•\-—]\s*' + _OPT_TIER_LABEL + r'(?:\s*[（(][^）)\n]{1,16}[)）])?'
    r'|[（(\[]\s*' + _OPT_TIER_LABEL + r'[^）)\]\n]{0,16}[)）\]])(?:\s*\[(?i:MOVE)[:：]\s*([^\]]+?)\s*\])?(?:\*\*)?)?'
    r'\s*(?:[:：.、)）]\s*|\s+(?=\S))'
    r')'
    r'(?:\*\*)?(.*)$',
    re.I,
)
_OPT_INLINE_MOVE_RE = re.compile(r'^\s*\[(?i:MOVE)[:：]\s*([^\]]+?)\s*\]\s*')
_OPT_TRAILING_MOVE_RE = re.compile(r'\s*\[(?i:MOVE)[:：]\s*([^\]]+?)\s*\]\s*[。.]?\s*$')
_OPT_ANY_MOVE_RE = re.compile(r'\s*\[(?i:MOVE)[:：]\s*([^\]]+?)\s*\]\s*')
_DEFAULT_DECISION_PROMPT = '此刻，你准备怎么回应？'
_PLAYER_BODY_SENSORY_RE = re.compile(
    r'感受[^\n。！？]{0,6}(?:身|胸|乳|奶|腰|臀|腿|温度|曲线|触感|软)|'
    r'(?:摸|揉|捏|抓|掐|托|捧|贴|搂|抱|压|吻|舔|吮|咬|蹭|操|肏|插|顶|捅|撸)[^\n。！？]{0,8}'
    r'(?:身|胸|乳|奶|腰|臀|屁股|腿|脚|足|手|颈|肩|背|锁骨|耳|唇|穴|逼|鸡巴|肉棒|龟头|丝袜|睡裙|内衣)'
)
_PLAYER_ACTION_EMBODIMENT_RE = re.compile(
    r'伸手|抬手|俯身|弯腰|走近|靠近|凑近|贴近|坐下|起身|转身|递|倒|接过|拉住|握住|扶|抱|搂|揽|摸|揉|捏|抓|贴|吻|亲|舔|压|推|按|抽|插|顶|操|肏|感受|脱|解开|撩起|掀开|放|拿|递给|塞进|扣住|捏住|托住'
)

# 5-Zone × 4-Tier concrete visual/somatic enactment bank (Zone 2 only; zero digits, zero game jargon)
_BODY_ZONE_PROSE_LABELS = {
    'oral': '唇瓣与耳侧',
    'hand': '指尖与腕骨',
    'chest': '锁骨与胸口',
    'foot': '足踝与足弓',
    'core': '腿心阴唇与小穴',
}
_BODY_DEV_TIER_PROSE = {
    'oral': {
        0: '唇瓣与耳侧尚显生涩，初遭逼近亲吻便颈项绷紧、偏头避让，耳根迅速发红',
        1: '唇瓣与耳侧一经含吻吮蹭便泛红发烫，舌尖微缩、话尾卡在喉间发紧',
        2: '唇瓣与耳侧已熟记纠缠湿热，嘴唇被吻得充血泛亮水光，顺着呼吸微张难彻底推开',
        3: '唇瓣与耳侧一被贴耳吐气或深吻便颈侧起颤、舌尖发软纠缠，吞咽水声藏不住',
    },
    'hand': {
        0: '指尖与腕骨尚存戒备，被扣住时指节绷直泛白、本能用力抽离',
        1: '指尖与腕骨贴上滚烫掌心便泛红发颤，腕下脉搏骤急、挣扎力道暗暗松泄',
        2: '修长十指与腕骨已熟记被钳制纠缠的滚烫触感，指腹摩挲指缝便掌心潮软、泛红发抖',
        3: '指尖与腕骨一被单手扣紧或慢揉指缝便眼尾烧红、十指失力发颤却反手攥紧不放',
    },
    'chest': {
        0: '锁骨与奶子尚极羞怯敏感，初遭揉按便胸口骤紧倒抽冷气、本能抬手死护',
        1: '饱满奶子与乳尖一经揉捏便充血发胀变硬，隔衣搓弄也能顶起凸点、雪白上胸迅速泛红',
        2: '乳房已熟记被掌心挤压揉弄的滚烫力道，乳头充血硬挺泛红、稍加捏弄便软喘挺胸',
        3: '敏感胸口与硬挺乳尖一触即溃，掌心陷进软肉揉搓挤变形便喉间发软失声、腿根发抖',
    },
    'foot': {
        0: '足踝与足弓尚极矜持，突遭托握便脚背绷直猛缩、脸色骤冷戒备',
        1: '足踝与足弓被掌心握紧慢揉时脚趾无意识蜷紧、白腻足背泛起薄红，呼吸暗乱',
        2: '足弓与脚背已熟记被贴肤摩挲掌控的刺激，指腹一刮足心便小腿肌肉发颤、腰腿发软',
        3: '脚踝与高足弓一经掌心揉按或唇舌贴蹭便脚趾死死绷蜷、连带腿根骤紧，压不住低哑喘息',
    },
    'core': {
        0: '腿心阴唇与小穴尚极窄紧生涩，指尖逼近探触便大腿死死夹紧、惊惶发抖抗拒',
        1: '阴唇充血泛粉发烫，指尖试探抵蹭穴口便渗出温热湿滑水意，腿根不自主微颤松开',
        2: '小穴已熟记被撑开揉弄顶入的滚烫摩擦，一经碰触便迅速充血肿软、淫水泛亮并主动裹紧',
        3: '阴蒂与湿热小穴一触即溃，指尖刚抵上肿胀发亮的穴口便淫水直冒、内壁高频痉挛绞紧',
    },
}
_SIG_ZONE_PROSE = {
    ('沈知韫', 'foot'): {
        0: '端庄克制下对纤细脚踝与白腻高足弓格外敏锐，突遭托握揉按便脚趾骤蜷、小腿绷紧，压着嗓子强端长辈威仪却暗自漏气发虚',
        1: '纤细脚踝与高足弓一经掌心贴肤慢揉或指腹轻压，便像过电般直冲小腿，原本想抽回的脚踝反倒发软使不出硬劲、语调微乱失了从容',
        2: '白腻高足弓与柔嫩足底已熟记被掌心反复推揉掌控的灼烫刺激，指腹一滑过足心趾缝便呼吸紊乱、双腿发软并拢却难再推开',
        3: '纤细脚踝与白腻高足弓早已极度敏感，掌心一握紧揉按足弓便脚趾绷蜷泛红、连带修长腿根发抖，彻底压不住熟女低哑失守喘息',
    },
    ('苏婉青', 'chest'): {
        0: '丰腴沉甸的胸口与锁骨极其怕痒怕碰，顾忌大嫂名分强撑镇定，可隔衣一贴近饱满弧线便骤然倒抽冷气、眼尾颧骨迅速烧起薄红',
        1: '饱满胸乳一经掌心托抚轻揉便很快充血发胀变硬，隔着衣料也能泛起清晰战栗，嗓音发黏发软、嘴上推拒却抬不起硬手阻拦',
        2: '沉甸柔软的双乳与娇嫩乳尖已熟记被掌心陷进揉弄的滚烫力道，一经推揉便胸口急促起伏、呼吸绵软，甚至会不自觉微微挺胸迎合',
        3: '沉甸饱满的大奶与娇嫩乳尖早已极度敏感，掌心一陷进雪白乳肉揉搓挤变形、乳头迅速充血硬挺，胸口剧烈起伏泛红、软喘求饶藏不住',
    },
    ('徐念薇', 'hand'): {
        0: '冷清疏离间对偏凉腕骨与薄茧指节最难设防，一旦被滚烫掌心扣住细腕便指尖骤僵、耳根与冷白眼尾飞快漫起压不住的薄粉',
        1: '修长冷白十指与偏凉腕骨一被指腹慢搓指缝与手背，腕下脉搏立刻骤急发烫，她越想用冷淡话语撇清、尾音越泄出细碎发颤',
        2: '纤细腕骨与掌心已熟记被单手钳制摩挲的滚烫压迫，指腹一划过指根与薄茧便冷白眼尾染红、十指发软失力却暗暗反勾不肯松脱',
        3: '修长冷白十指与偏凉腕骨早已是最致命的破防口，单手一钳紧细腕、指腹慢搓指缝与食指薄茧，薄红立刻烧上她冷白眼尾颧骨、浑身沿着腕脉发颤失力',
    },
}
_SIG_LV3_PROSE = {k: v[3] for k, v in _SIG_ZONE_PROSE.items()}
_BD_BREAKTHROUGH_PROSE = {
    1: '刚经开发充血泛红，碰触时防线开始松动发颤',
    2: '已熟记被反复揉弄刺激的肉体反应，一经触碰便迅速充血发软泛潮',
    3: '彻底沦为一碰即溃的极敏部位，稍加揉按顶弄便失声痉挛难以招架',
}
_HEROINE_RETAG = {'沈知韫': '[clenched teeth, husky, breathless]', '苏婉青': '[moaning softly, breathy, whimpering]', '徐念薇': '[tight, breathless, shaky breath]'}
_PLAYER_ZONE_TOUCH_PATTERNS = {
    'oral': re.compile(
        r'亲吻|深吻|热吻|轻吻|吻她|吻住|亲她|亲嘴|堵住[^\n。！？]{0,4}嘴|唇舌|舌尖|含住|舔|吮|口交|深喉|用嘴|贴耳低语|'
        r'(?:抚|碰|捏|摩挲|擦过|咬|吻|亲|吹)[^\n。！？]{0,5}(?:唇|嘴唇|嘴角|下唇|唇瓣|耳垂|耳后|后颈|颈侧)'
    ),
    'hand': re.compile(
        r'纤手|玉手|手腕|腕骨|腕内|指尖|指节|指缝|指根|掌心|手背|十指相扣|牵手|手交|套弄|撸|用手帮|'
        r'(?:握住|拉住|扣住|扣紧|捏住|牵住|吻|舔|揉|轻揉|揉按|推揉|摩挲|轻抚|滑过|滑抚|蹭)[^\n。！？]{0,5}(?:她的手|她手|那只手|手心|手指|小手|手背|腕骨|手腕|指缝|指节)'
    ),
    'chest': re.compile(
        r'双乳|乳房|奶子|大奶|乳头|奶头|乳尖|乳晕|乳沟|胸线|胸乳|酥胸|36D|乳交|胸推|揉胸|摸胸|捏奶|抓奶|'
        r'(?:揉|轻揉|揉按|推揉|捏|摸|抓|掐|托|捧|贴|覆上|滑过|滑抚|蹭|吻|舔|吮|咬|埋进|解开|撩开|拉开|滑落)[^\n。！？]{0,6}(?:胸|胸部|胸口|胸前|锁骨|领口|内衣|文胸|胸罩|肩带|腰窝)'
    ),
    'foot': re.compile(
        r'玉足|美足|赤足|右足|左足|双足|足弓|足心|足底|脚心|脚底|脚背|足背|脚面|足面|脚踝|足踝|脚趾|趾腹|趾缝|足尖|脚尖|脚后跟|后跟|袜尖|黑丝|白丝|丝袜|高跟鞋|足交|脱鞋|用脚|'
        r'(?:揉|轻揉|揉按|推揉|捏|轻捏|握|托起|托住|托进|覆上|吻|舔|吮|抚|滑过|滑抚|蹭|勾|踩|摩挲|按|轻压)[^\n。！？]{0,5}(?:脚|足|踝|小腿|鞋)'
    ),
    'core': re.compile(
        r'小穴|花穴|嫩逼|骚逼|穴口|穴肉|阴蒂|阴唇|腿心|腿根|大腿内侧|私处|股间|裙底|底裤|内裤|素股|指奸|抽插|顶进|插进|挺入|操|肏|'
        r'(?:探进|伸进|摸|揉|捏|抓|蹭|抵住|隔衣按|隔着布料)[^\n。！？]{0,6}(?:下身|腿间|腿根|裙下|深处|底裤|内裤|翘臀|臀瓣|臀肉)'
    ),
}


def _detect_targeted_body_zones(probe_text):
    """Identify body zones explicitly targeted by the player's action/choice text."""
    s = str(probe_text or '')
    if not s.strip():
        return []
    hits = []
    for z in save_store.BODY_ZONES:
        pat = _PLAYER_ZONE_TOUCH_PATTERNS.get(z)
        if pat and pat.search(s):
            hits.append(z)
    return hits

_WILL_SECRET_RE = re.compile(
    r'唯一法定继承人|唯一合法继承人|唯一继承人|亲生子继承|继承真相|千亿家产唯一|瑞士银行[^\n。！？]{0,12}(?:遗嘱|信托|继承|账户)|瑞士信托|21岁[^\n。！？]{0,8}终审|话事人资质终审'
    r'|遗嘱[^\n。！？]{0,12}(?:指定|写着|留给|归|给了|继承|家产|份额)'
    r'|(?:志北|亲生子|继承权)[^\n。！？]{0,10}遗嘱'
)
_SU_RESIDENCE_CONFLICT_RE = re.compile(
    r'苏婉青[^。\n]{0,16}(?:常住(?:在)?(?:徐家)?主宅|(?:一直|就)?住在(?:徐家)?主宅|回(?:到)?自己(?:在主宅)?的卧室)'
)
_LIVE_FORBIDDEN_HOST_IDS = frozenset({
    'HOST_07', 'HOST_12', 'HOST_13', 'HOST_14', 'HOST_15',
    'DS_11', 'SHAME_10', 'SHAME_15', 'SHAME_16', 'SHAME_17', 'SHAME_18',
})
_FG_MANUAL_PTR_RES = (
    re.compile(r'关系与知情唯一源为\s*txt文件/关系称谓库\.json。'),
    re.compile(r'位置以存档为准，驻地见\s*lore\.驻地。'),
    re.compile(r'（看望窗见\s*lore\.驻地）'),
)
_LEGACY_STAMINA_COMP_RE = re.compile(r'\n*【动态体力代偿※填入HOST_EVENTS※】[^\n]*')


def _digest_text(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _clean_text(text):
    return _MULTI_NL_RE.sub('\n\n', text).strip()


def _strip_kb_noise(content, keep_event_hint=False, mode='foreground',
                    protagonist_style='faithful', protocol_mode='dual_stream_v2'):
    text = _GEN_TABLE_RE.sub('', content)
    text = _LIVE_FOOTER_RE.sub('', text)
    text = _INDEX_KEY_RE.sub('', text)
    text = _CROSS_MODULE_PTR_RE.sub('', text)
    if not keep_event_hint:
        text = _PARAM_HEADER_RE.sub('', text)
    if mode == 'foreground':
        text = _KINSHIP_DEADLINE_RE.sub('', text)
        if protocol_mode == 'dual_stream_v2':
            text = _LEGACY_ONLY_LABEL_RE.sub('', text)
            for rx in _FG_MANUAL_PTR_RES:
                text = rx.sub('', text)
        if normalize_protagonist_style(protagonist_style) == 'silent':
            text = text.replace(
                '[D:晚辈] 行，我知道了，待会儿吃完饭我顺路下去停好，钥匙还是挂玄关第二个钩子吧？',
                '[A:晚辈] 你点点头应下，顺手把玄关钩子上的车钥匙摘下来揣进兜里。',
            )
    elif mode == 'settlement':
        text = _LEGACY_STAMINA_COMP_RE.sub('', text)
    return _clean_text(text)


def _load_kb_entries(root, name):
    path = Path(root) / 'txt文件/知识库' / (name + '.json')
    key = ('kb', _stat_sig(path))
    cached = _sc_cache_get(key)
    if cached is not None:
        return cached
    data = json.loads(path.read_text(encoding='utf-8'))
    entries = data.get('data', {}).get('entries', []) or data.get('entries', [])
    return _sc_cache_set(key, entries)


def _entry_key(entry):
    content = entry.get('content', '')
    match = re.search(r'※索引key※\s*((?:char|lore|narrative|sys)\.[\w]+)', content)
    if match:
        return match.group(1)
    return entry.get('name', '').split('（', 1)[0]


def compile_relationships(root, cast, references=(), *, unlocked_secrets=()):
    """Losslessly compile scoped relationship facts, secret boundaries, beliefs, and address forms."""
    root = Path(root)
    reg = RelationshipRegistry(root)
    rows = reg.verify_view()[1:]
    data = reg.data
    unlocked_set = {str(x).strip() for x in (unlocked_secrets or ()) if str(x).strip()}
    ref_names = [r['name'] if isinstance(r, dict) else str(r) for r in references]
    participants = sorted(set(cast) | {'徐志北'})
    participant_set = set(participants)
    related = participant_set | set(ref_names)

    shared = [
        fact['text'] for fact in data['facts'].values()
        if fact['known_by'] == '*'
        and (fact['subject'] in related or fact['object'] in related)
    ]

    known_by = {}
    secret_entries = [
        (fid, fact) for fid, fact in data['facts'].items()
        if isinstance(fact.get('known_by'), list)
    ]
    secret_per_entry = []
    k01_public = bool({'K01', 'K01_REVEALED', 'K01_PUBLIC'} & unlocked_set)
    k01_xcy = k01_public or ('K01_EXPOSED_XCY' in unlocked_set)
    for fid, fact in secret_entries:
        sec_text = str(fact.get('text') or '').strip()
        if not sec_text:
            continue
        k_set = set(fact.get('known_by') or ())
        if fid == 'K01' and k01_public:
            k_set |= related
        elif fid == 'K01' and k01_xcy:
            k_set.add('徐承邺')
        holders = [p for p in participants if p in k_set]
        if not holders:
            continue
        unk_here = [p for p in sorted(related) if p not in k_set]
        secret_per_entry.append({
            'text': sec_text,
            'known_only_by': holders,
            'unknown_by_related': unk_here,
        })
    for person in participants:
        secrets = []
        for fid, fact in secret_entries:
            k_set = set(fact.get('known_by') or ())
            if fid == 'K01' and k01_public:
                k_set |= related
            elif fid == 'K01' and k01_xcy:
                k_set.add('徐承邺')
            if person in k_set:
                secrets.append(fact['text'])
        if secrets:
            known_by[person] = secrets

    unknown_by_present = [
        p for p in participants
        if any(
            p not in (
                (set(fact.get('known_by') or ()) | (related if (fid == 'K01' and k01_public) else set()) | ({'徐承邺'} if (fid == 'K01' and k01_xcy) else set()))
            )
            for fid, fact in secret_entries
        )
    ] if secret_entries else []

    beliefs = {}
    for person in participants:
        if unlocked_set and person in data.get('entities', {}) and data['entities'][person].get('status') == 'active':
            items = [b['text'] for b in reg.knowledge(person, secrets_unlocked=unlocked_set).get('beliefs', ()) if b.get('text')]
        else:
            items = [b['text'] for b in data['beliefs'].values() if b['holder'] == person]
        if items:
            beliefs[person] = items

    forms = {}
    for row in rows:
        speaker, listener = row.get('speaker'), row.get('listener')
        if speaker not in participant_set or listener not in related:
            continue
        forms[f'{speaker}->{listener}'] = _compact_relationship_occasions(row)

    minor_npc_titles = {}
    for tr in (data.get('title_rules') or ()):
        if isinstance(tr, dict) and tr.get('speaker') == '次要NPC' and tr.get('listener') in related:
            tforms = tr.get('forms') if isinstance(tr.get('forms'), dict) else {}
            terms = list(dict.fromkeys(
                str(x)
                for occ_k in ('formal', 'relaxed', 'business')
                for x in (tforms.get(occ_k) or ())
                if str(x)
            ))
            if terms:
                minor_npc_titles[tr['listener']] = terms

    out_rel = {
        'shared': shared,
        'secret_boundaries': {
            'known_only_by': known_by,
            'unknown_by_present': unknown_by_present,
            'entries': secret_per_entry,
        },
        'beliefs': beliefs,
        'forms': forms,
        'rule': (
            '称谓为合法候选（f正式/r放松/b商务/i私密亲密，未单列沿用f或r；s自称/a称呼），亲属自称只对明确听话者成立，不把叙述称呼复制为自称；'
            '勿句句机械复读，但每幕亲属对白须按场合自然带出1～2声称呼或自称（妈/沈董、嫂子/小叔、姐/二姐、大哥/哥）避免通篇裸「你」；'
            '徐念薇系徐志北二姐/养姐禁误称妹妹；常规场对母/姐/嫂/兄禁直呼名，i私密称谓仅对独处失守对象单独生效且严禁扩散至同场旁观亲属；'
            '绝密仅限known_only_by禁向unknown_by_present泄露。'
        ),
    }
    if minor_npc_titles:
        out_rel['minor_npc_titles'] = minor_npc_titles
    return out_rel


def _render_relationships_for_zone1(rels):
    """Render compile_relationships() dict losslessly into compact, low-punctuation text for Zone 1."""
    if not isinstance(rels, dict):
        return str(rels or '')
    lines = []

    shared = [str(x).strip().rstrip('。') for x in (rels.get('shared') or ()) if str(x).strip()]
    if shared:
        lines.append('公共关系：' + '；'.join(shared) + '。')

    sb = rels.get('secret_boundaries') if isinstance(rels.get('secret_boundaries'), dict) else {}
    known_only = sb.get('known_only_by') if isinstance(sb.get('known_only_by'), dict) else {}
    unknown_present = [str(x) for x in (sb.get('unknown_by_present') or ()) if str(x)]
    sb_entries = [e for e in (sb.get('entries') or ()) if isinstance(e, dict)]
    if sb_entries:
        for entry in sb_entries:
            sec_s = str(entry.get('text') or '').strip().rstrip('。')
            holders = [str(x) for x in (entry.get('known_only_by') or ()) if str(x)]
            unk_list = [str(x) for x in (entry.get('unknown_by_related') or ()) if str(x)]
            if sec_s and holders:
                unk_note = f'，严禁向[{"/".join(unk_list)}]泄露' if unk_list else ''
                lines.append(f'绝密隔离：仅[{"/".join(holders)}]知晓{unk_note} — {sec_s}。')
    elif known_only:
        grouped = {}
        for person, items in known_only.items():
            for sec in (items or ()):
                sec_s = str(sec).strip().rstrip('。')
                if sec_s:
                    grouped.setdefault(sec_s, []).append(str(person))
        for sec_s, holders in grouped.items():
            unk_note = f'，严禁向[{"/".join(unknown_present)}]泄露' if unknown_present else ''
            lines.append(f'绝密隔离：仅[{"/".join(holders)}]知晓{unk_note} — {sec_s}。')

    beliefs = rels.get('beliefs') if isinstance(rels.get('beliefs'), dict) else {}
    if beliefs:
        b_parts = []
        for holder, items in beliefs.items():
            joined = '；'.join(str(x).strip().rstrip('。') for x in (items or ()) if str(x).strip())
            if joined:
                b_parts.append(f'{holder}={joined}')
        if b_parts:
            lines.append('内心认知：' + '；'.join(b_parts) + '。')

    forms = rels.get('forms') if isinstance(rels.get('forms'), dict) else {}
    if forms:
        lines.append('称谓候选(f正式/r放松/b商务/i独处失守私密禁扩散；自=自称/称=称呼，未列沿用f/r；徐念薇长志北三岁禁称妹妹，常规场禁直呼长辈名)：')
        for pair, occ_map in forms.items():
            if not isinstance(occ_map, dict):
                continue
            if 's' in occ_map or 'a' in occ_map:
                occ_items = [('f', occ_map)]
            else:
                occ_items = [(k, v) for k, v in occ_map.items() if isinstance(v, dict)]
            slots = []
            for ok, ov in occ_items:
                parts = []
                if ov.get('s'):
                    parts.append('自:' + ','.join(str(x) for x in ov['s']))
                if ov.get('a'):
                    parts.append('称:' + ','.join(str(x) for x in ov['a']))
                if parts:
                    slots.append(f'{ok}({"/".join(parts)})')
            if slots:
                lines.append(f'- {pair}：' + ' '.join(slots))

    minor_titles = rels.get('minor_npc_titles') if isinstance(rels.get('minor_npc_titles'), dict) else {}
    if minor_titles:
        m_parts = [f'{k}[{"/".join(str(x) for x in v)}]' for k, v in minor_titles.items() if v]
        if m_parts:
            lines.append('外人敬称：' + '；'.join(m_parts))

    return '\n'.join(lines)


def _compact_relationship_occasions(row):
    occasions = {}
    for occ, odata in row.get('occasions', {}).items():
        selfs = [c['text'] for c in odata.get('self_candidates', []) if c['text'] not in ('', '我')]
        addrs = [
            c['text']
            for target in odata.get('targets', [])
            for c in target.get('address_candidates', [])
            if c['text'] not in ('', '你')
        ]
        slot = {}
        if selfs:
            slot['s'] = selfs
        if addrs:
            slot['a'] = addrs
        occasions[occ[0]] = slot
    base_f = occasions.get('f', {})
    compact_occ = {'f': base_f}
    if 'r' in occasions and occasions['r'] and occasions['r'] != base_f:
        compact_occ['r'] = occasions['r']
    if 'b' in occasions and occasions['b'] and occasions['b'] != base_f and occasions['b'] != compact_occ.get('r'):
        compact_occ['b'] = occasions['b']
    i_slot = occasions.get('i')
    if i_slot and i_slot != base_f and i_slot != occasions.get('r') and i_slot != occasions.get('b'):
        compact_occ['i'] = i_slot
    return base_f if len(compact_occ) == 1 else compact_occ


def compile_relationships_delta(root, cast, new_refs, *, unlocked_secrets=()):
    """Losslessly compile directional address forms & public facts for newly mentioned offstage characters."""
    root = Path(root)
    ref_names = [r['name'] if isinstance(r, dict) else str(r) for r in (new_refs or ())]
    ref_set = {n for n in ref_names if n and n != '徐志北'} - set(cast or ())
    if not ref_set:
        return {'shared': [], 'forms': {}}
    reg = RelationshipRegistry(root)
    rows = reg.verify_view()[1:]
    data = reg.data
    participants = sorted(set(cast or ()) | {'徐志北'})
    participant_set = set(participants)
    unlocked_set = {str(x).strip() for x in (unlocked_secrets or ()) if str(x).strip()}

    shared_delta = [
        fact['text'] for fact in data['facts'].values()
        if fact['known_by'] == '*'
        and (fact['subject'] in ref_set or fact['object'] in ref_set)
        and not (fact['subject'] in participant_set or fact['object'] in participant_set)
    ]

    forms_delta = {}
    for row in rows:
        speaker, listener = row.get('speaker'), row.get('listener')
        if (speaker in participant_set and listener in ref_set) or (speaker in ref_set and listener in participant_set):
            forms_delta[f'{speaker}->{listener}'] = _compact_relationship_occasions(row)

    beliefs_delta = {}
    for person in sorted(ref_set):
        if unlocked_set and person in data.get('entities', {}) and data['entities'][person].get('status') == 'active':
            items = [b['text'] for b in reg.knowledge(person, secrets_unlocked=unlocked_set).get('beliefs', ()) if b.get('text')]
        else:
            items = [b['text'] for b in data['beliefs'].values() if b['holder'] == person]
        if items:
            beliefs_delta[person] = items

    res_delta = {
        'shared': shared_delta,
        'forms': forms_delta,
        'offstage_guard': (
            '以上场外人物仅背景提及或电话/消息转述(不在场)，严禁写成[D:...]台词或当场动作；'
            '双向称谓(含来电转述对方称呼)须严守上述候选(常规/公开场对母亲/姐姐/嫂子/大哥严禁直呼名字)；'
            '其私密知情与未解锁绝密严禁向在场不知情人物泄露。'
        ),
    }
    if beliefs_delta:
        res_delta['beliefs'] = beliefs_delta
    return res_delta


def compile_event_catalog(root, active_groups=None, live_mode=False, *, settlement_policy='v2'):
    """Strip internal numeric calculation parameters; emit only valid tag whitelist & patterns."""
    del settlement_policy  # 统一采用现代 v2 结算白名单（保留可选形参仅作外部兼容）
    reg_path = Path(root) / 'txt文件/事件注册表.json'
    key = ('event_catalog', _stat_sig(reg_path), tuple(active_groups) if active_groups is not None else None, bool(live_mode))
    cached = _sc_cache_get(key)
    if cached is not None:
        return cached
    raw = json.loads(reg_path.read_text(encoding='utf-8'))
    groups = raw.get('groups', {})
    selected = active_groups if active_groups is not None else tuple(groups.keys())
    catalog = {}
    for group in selected:
        items = groups.get(group, [])
        tags = []
        for item in items:
            if item.get('id') in ('AFFECTION_13', 'AFFECTION_07', 'DEPRAVITY_03', 'SHAME_07'):
                continue  # 引擎自动派生标签，不进模型白名单以防挤占预算
            if live_mode and item.get('id') in _LIVE_FORBIDDEN_HOST_IDS:
                continue
            tag = item.get('tag', '')
            pattern = item.get('pattern')
            tags.append(f'{tag} (正则:{pattern})' if pattern else tag)
        catalog[group] = tags
    return _sc_cache_set(key, catalog)


def _vigilance_stage_label_sc(v, d):
    if d >= 4:
        return '证据实锤'
    if d >= 3:
        return '目击锁定'
    if v >= 85:
        return '摊牌'
    if v >= 65:
        return '紧盯'
    if v >= 40:
        return '查岗'
    if v >= 20:
        return '起疑'
    return '无察'


def _parse_vigilance_state(memory_text, state=None):
    txt_pos_match = re.search(r'^徐承邺位置：([^\n]+)', memory_text or '', re.M)
    txt_position = txt_pos_match.group(1).strip() if txt_pos_match else '外地'
    txt_targets = {}
    for m in re.finditer(
        r'^徐承邺_([^\n：:]+)[：:]\s*警惕\s*(\d+)\s*\|\s*发现\s*(\d+)(?:\s*\|\s*发现几率\s*(\d+))?(?:\s*\|\s*动因[：:]\s*([^\n|]+))?',
        memory_text or '', re.M,
    ):
        who = m.group(1).strip()
        txt_targets[who] = {
            'vigilance': int(m.group(2)),
            'discovery': int(m.group(3)),
            'prob': int(m.group(4)) if m.group(4) is not None else 0,
            'reason': (m.group(5) or '').strip()[:48],
        }

    vig_src = (state or {}).get('vigilance') if isinstance((state or {}).get('vigilance'), dict) else None
    position = txt_position
    targets = {}
    if vig_src:
        raw_pos = str(vig_src.get('位置') or vig_src.get('position') or '').strip()
        if raw_pos:
            position = raw_pos
        raw_t_dict = vig_src.get('目标') if isinstance(vig_src.get('目标'), dict) else None
        raw_t_list = vig_src.get('targets') if isinstance(vig_src.get('targets'), list) else None
        raw_t_map = vig_src.get('targets') if isinstance(vig_src.get('targets'), dict) else None
        if raw_t_dict:
            for who, info in raw_t_dict.items():
                if not isinstance(info, dict):
                    continue
                v = _safe_int(info.get('警惕'), 0)
                d = _safe_int(info.get('发现'), 0)
                p = _safe_int(info.get('发现几率'), (txt_targets.get(who) or {}).get('prob', 0))
                reason = str(info.get('动因') or info.get('reason') or '').strip()[:48]
                targets[str(who).strip()] = {'vigilance': v, 'discovery': d, 'prob': p, 'reason': reason}
        elif raw_t_list:
            for info in raw_t_list:
                if not isinstance(info, dict):
                    continue
                who = str(info.get('name') or info.get('target') or '').strip()
                if not who:
                    continue
                v = _safe_int(info.get('vigilance', info.get('level')), 0)
                d = _safe_int(info.get('discovery'), 0)
                p = _safe_int(info.get('prob'), (txt_targets.get(who) or {}).get('prob', 0))
                reason = str(info.get('reason') or info.get('动因') or '').strip()[:48]
                targets[who] = {'vigilance': v, 'discovery': d, 'prob': p, 'reason': reason}
        elif raw_t_map:
            for who, info in raw_t_map.items():
                if not isinstance(info, dict):
                    continue
                v = _safe_int(info.get('vigilance', info.get('level', info.get('警惕'))), 0)
                d = _safe_int(info.get('discovery', info.get('发现')), 0)
                p = _safe_int(info.get('prob', info.get('发现几率')), (txt_targets.get(who) or {}).get('prob', 0))
                reason = str(info.get('reason') or info.get('动因') or '').strip()[:48]
                targets[str(who).strip()] = {'vigilance': v, 'discovery': d, 'prob': p, 'reason': reason}
    if not targets:
        targets = txt_targets

    max_vig = 0
    max_disc = 0
    max_prob = 0
    details = []
    details_qual = []
    high_risk = []
    for who, info in targets.items():
        v, d, p = int(info['vigilance']), int(info['discovery']), int(info['prob'])
        reason = str(info.get('reason') or '').strip()
        max_vig = max(max_vig, v)
        max_disc = max(max_disc, d)
        max_prob = max(max_prob, p)
        if v >= 20 or d > 0:
            r_part = f'/{reason}' if reason else ''
            details.append(f'{who}:{v}(发现{d}{r_part})')
            stage_lbl = _vigilance_stage_label_sc(v, d)
            details_qual.append(f'{who}({stage_lbl}{r_part})')
        if p >= 70:
            high_risk.append(f'{who}(发现几率高危)')
    return {
        'position': position,
        'max_vigilance': max_vig,
        'max_discovery': max_disc,
        'max_prob': max_prob,
        'hot': details,
        'hot_qual': details_qual,
        'high_risk': high_risk,
        'targets': targets,
    }


def _mentions_vigilance(extra_text=''):
    return any(k in (extra_text or '') for k in (
        '徐承邺', '大哥', '哥哥', '我哥', '你哥', '徐总', '大少爷', '老公', '丈夫',
        '查岗', '眼线', '监视', '被发现', '撞见', '撞破', '来电', '电话', '手机响',
        '视频', '微信', '发消息', '短信', '敲门', '门铃', '回家', '回来', '回宅', '查房',
        '怀疑', '起疑', '疑心', '藏起来', '躲起来', '被看到', '被听见', '监控', '摄像头',
        '管家', '保姆', '物业', '穿帮', '暴露', '偷听', '门外脚步',
    ))


def _needs_vigilance_rules(state, memory_text='', extra_text=''):
    """Stable persistent-state gating for Zone 1 (protects Gemini 4 implicit KV cache from minor 0->5 jitter)."""
    vig = _parse_vigilance_state(memory_text, state=state)
    if vig['position'] != '外地' or vig['max_vigilance'] >= 20 or vig['max_discovery'] > 0 or vig['max_prob'] >= 70:
        return True
    location = (state or {}).get('location', '')
    cast = (state or {}).get('cast', [])
    if location in ('徐家主宅', '市中心顶层公寓') and '徐承邺' in cast:
        return True
    if location in ('徐家主宅', '市中心顶层公寓') and '苏婉青' in cast:
        return True
    return False


def _needs_intimate_zone1(state, memory_text=''):
    # Only an ongoing scene warrants a persistent physical continuity reference.
    intl = (state or {}).get('intimate') or {}
    return bool(intl.get('scene_active') and not (state or {}).get('contact_stopped'))


def contact_stopped(text):
    s = str(text or '')
    if re.search(r'(?:松开|放开)(?:了)?(?:她)?(?:的)?(?:手腕|手臂|手|腰|肩膀)[^。！？\n]{0,8}(?:改|转而|顺势|改为|搂|揽|吻|抱|摸|按|贴|压)', s):
        return False
    return bool(re.search(
        r'叫停|说停|(?<!别)(?<!不要)(?<!别再)(?<!不)(?:停一下|停下来|停手|停止(?:抽插|顶撞|动作|继续|亲密)?)|(?<!改)(?<!顺势)松开(?!(?:手腕|手臂|手)?(?:去|改|转而|顺势|搂|揽|吻|抱|摸))|别碰|不要继续|有人进来|到此为止|(?:^|[，。！「“\s])(?<!别)(?<!不)停(?:$|[，。！」”\s])',
        s,
    ))


def _needs_intimate_turn(text='', selected=None, operation_context=None, state=None):
    """Transient per-turn check for loading narrative.intimate in Zone 2 delta without touching Zone 1."""
    current = str(text or '') + ' ' + str(selected.get('text','') if isinstance(selected,dict) else '')
    if contact_stopped(current) or (state or {}).get('contact_stopped'):
        return False
    if _needs_intimate_zone1(state):
        return True
    detail = (operation_context or {}).get('detail') if isinstance(operation_context,dict) else None
    if isinstance(detail,dict) and (detail.get('is_intimate_gift') or detail.get('kind') in ('keepsake_action', 'equip_wardrobe')):
        return True
    return bool(re.search(
        r'亲吻|拥吻|轻吻|接吻|爱抚|亲密接触|吻她|舌吻|性爱|做爱|射精|自慰|调情|挑逗|抚摸|抱紧她|'
        r'贴近|搂腰|揽腰|摩挲|解开|褪下|脱下|揉捏|轻揉|揉按|轻蹭|轻舔|吮吸|耳垂|锁骨|大腿|丝袜|内衣|内裤|胸口|臀|腰窝|足弓|腿心|唇瓣|'
        r'(?:托起|轻触|捏住|扣住|扣紧|按住|蹭过|碰了碰)[^\n。！？，,；;]{0,6}(?:脚踝|足踝|脚背|足尖|腕骨|手腕|耳后|后颈)',
        current,
    ))


def _load_intimate_body(root):
    for entry in _load_kb_entries(Path(root), '叙事判断'):
        if entry.get('enabled', True) is not True:
            continue
        if _entry_key(entry) == 'narrative.intimate':
            return _strip_kb_noise(entry['content'], mode='foreground')
    return ''


def _load_vigilance_body(root, *, protocol_mode='dual_stream_v2'):
    for entry in _load_kb_entries(Path(root), '叙事判断'):
        if entry.get('enabled', True) is not True:
            continue
        if _entry_key(entry) == 'narrative.vigilance':
            return _strip_kb_noise(entry['content'], mode='foreground', protocol_mode=protocol_mode)
    return ''


def _needs_pregnancy_rules(state, memory_text='', extra_text=''):
    panel_text = '\n'.join((state or {}).get('panels', []))
    phys = (state or {}).get('physiology') if isinstance((state or {}).get('physiology'), dict) else {}
    for pinfo in phys.values():
        if isinstance(pinfo, dict) and (
            pinfo.get('pregnancy_stage') in ('observed', 'confirmed')
            or int(pinfo.get('creampie_count') or 0) > 0
        ):
            return True
    if re.search(r'内射\s+[1-9]\d*次|持续_体液锁定', (memory_text or '') + '\n' + panel_text):
        return True
    if re.search(r'内射|外射|精液|怀孕|受孕|危险期|体液锁定|早孕|孕吐|验孕|试纸', extra_text or ''):
        return True
    return False


_INFO_GAP_TRIGGER_RE = re.compile(r'信息差|遗嘱|继承|承邺.*秘密|唯一知情人|继承权|唯一合法继承人|家业|集团|并购案|家产|遗产')
_INFO_GAP_LONG_PARA_RE = re.compile(r'\n*【表里定基】[^\n]*')


def _needs_info_gap_zone1(state):
    """Stable persistent-state gating for Zone 1 【表里定基】 (never regex-scans volatile rolling memory_text)."""
    st = state if isinstance(state, dict) else {}
    mech = st.get('mechanics') if isinstance(st.get('mechanics'), dict) else {}
    unlocked = {str(x).strip() for x in (mech.get('secrets_unlocked') or ()) if str(x).strip()}
    if {'K01', 'K01_PUBLIC', 'K01_EXPOSED_XCY'} & unlocked:
        return True
    return '徐承邺' in set(st.get('cast') or ())


def _needs_full_info_gap_rule(state, memory_text='', extra_text=''):
    if _needs_info_gap_zone1(state):
        return True
    probe = f'{memory_text or ""}\n{extra_text or ""}'
    return bool(probe.strip() and _INFO_GAP_TRIGGER_RE.search(probe))


def _load_info_gap_body(root, *, mode='dual_stream_v2'):
    """Load authoritative 【表里定基】 paragraph from 世界观类.json (single source for Zone 1 and Zone 2 delta)."""
    for entry in _load_kb_entries(root, '世界观类'):
        if entry.get('enabled', True) is True and _entry_key(entry) == 'lore.信息差':
            m_base = _INFO_GAP_LONG_PARA_RE.search(_strip_kb_noise(entry['content'], mode='foreground', protocol_mode=mode))
            if m_base and m_base.group(0).strip():
                return m_base.group(0).strip()
            break
    return ''


def compile_knowledge_rules(root, state, memory_text='', extra_text='', mode='foreground',
                            *, protagonist_style='faithful', protocol_mode='dual_stream_v2'):
    """Compile slimmed, state-gated knowledge rules from authoritative JSON sources."""
    root = Path(root)
    vig_active = _needs_vigilance_rules(state, memory_text)
    intimate_active = _needs_intimate_zone1(state, memory_text)
    preg_active = _needs_pregnancy_rules(state, memory_text, extra_text)
    full_info_gap = (mode == 'single') or _needs_full_info_gap_rule(state, memory_text, extra_text)
    blocks = []

    if mode in ('foreground', 'single'):
        for name in ('世界观类', '叙事判断'):
            for entry in _load_kb_entries(root, name):
                if entry.get('enabled', True) is not True:
                    continue
                key = _entry_key(entry)
                if key == 'narrative.vigilance' and not vig_active:
                    continue
                if key == 'narrative.intimate' and not intimate_active:
                    continue
                body_txt = _strip_kb_noise(
                    entry['content'],
                    mode='foreground',
                    protagonist_style=protagonist_style,
                    protocol_mode=protocol_mode,
                )
                if key == 'lore.信息差' and not full_info_gap:
                    body_txt = _MULTI_NL_RE.sub('\n\n', _INFO_GAP_LONG_PARA_RE.sub('', body_txt)).strip()
                blocks.append({'key': key, 'body': body_txt})

    if mode in ('settlement', 'single'):
        for entry in _load_kb_entries(root, '系统标签类'):
            if entry.get('enabled', True) is not True:
                continue
            key = _entry_key(entry)
            if key == 'sys.runtime_data':
                continue
            # In dual-stage settlement, keep sys.pregnancy & sys.vigilance always available so Stage 1
            # autonomous developments never hit a missing settlement rule and Stage 2 prompt cache stays stable.
            if mode == 'single':
                if key == 'sys.pregnancy' and not preg_active:
                    continue
                if key == 'sys.vigilance' and not vig_active:
                    continue
            blocks.append({
                'key': key,
                'body': _strip_kb_noise(entry['content'], mode='settlement', protocol_mode=protocol_mode),
            })

    return blocks


def compile_codex_runtime(root):
    """Deterministically slice Vol.0 runtime red-lines directly from single-source 全局执行法典.md."""
    codex_path = Path(root) / 'txt文件/全局执行法典.md'
    key = ('codex', _stat_sig(codex_path))
    cached = _sc_cache_get(key)
    if cached is not None:
        return cached
    raw = codex_path.read_text(encoding='utf-8')
    start = raw.find('# 【卷零：')
    body = raw[start:] if start >= 0 else raw
    cut_non_codex = body.find('# 【非本法典维护范围】')
    if cut_non_codex >= 0:
        body = body[:cut_non_codex].rstrip()
    return _sc_cache_set(key, _clean_text(body))


_SUBTEXT_PAIR_RE = re.compile(r'｛([^｜｝]*)｜[^｝]*｝')
_SECRET_BOUNDARY_LINE_RE = re.compile(r'【暗线边界:([A-Za-z0-9_-]+)】[^\n]*')
def load_secret_guard_registry(root):
    """Load canonical secret-isolation & voice-budget registry with mtime caching."""
    path = Path(root) / 'txt文件/隐秘守卫注册表.json'
    if not path.is_file():
        return {'version': 1, 'secrets': {}, 'voice_budgets': {}}
    key = ('secret_guard_reg', _stat_sig(path))
    cached = _sc_cache_get(key)
    if cached is not None:
        return cached
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        data = {'version': 1, 'secrets': {}, 'voice_budgets': {}}
    return _sc_cache_set(key, data)


def strip_dialogue_subtext(text):
    """Strip unspoken right-hand subtext from ｛表层｜潜台词｝ so listeners/history only see spoken surface."""
    if not isinstance(text, str) or '｛' not in text or '｜' not in text:
        return text
    return _SUBTEXT_PAIR_RE.sub(lambda m: m.group(1), text)


_VOICE_META_KEYS = frozenset({'voice_script', 'voice_scripts', 'voice_director_polished'})


def sanitize_history_for_context(history, *, keep_thought_turns=2):
    """Return a shallow-copied history list with unspoken ｜subtext & internal voice_script metadata removed and [T:] thoughts privacy-isolated."""
    if not isinstance(history, (list, tuple)):
        return history
    total = len(history)
    out = []
    for idx, item in enumerate(history):
        if not isinstance(item, dict):
            out.append(item)
            continue
        msgs = item.get('messages')
        if not isinstance(msgs, list):
            out.append(item)
            continue
        is_recent = (total - idx) <= max(0, int(keep_thought_turns))
        changed = False
        new_msgs = []
        for m in msgs:
            if isinstance(m, dict) and any(k in m for k in _VOICE_META_KEYS):
                m = {k: v for k, v in m.items() if k not in _VOICE_META_KEYS}
                changed = True
            if isinstance(m, dict) and m.get('kind') == 'thought':
                changed = True
                if not is_recent or m.get('speaker') in save_store.HEROINES:
                    continue
                who = str(m.get('speaker') or '').strip()
                raw_t = strip_dialogue_subtext(str(m.get('text') or '')).strip()
                if not raw_t:
                    continue
                prefix = f'[仅{who}本人内心·在场他人绝对不可听见] ' if who else '[仅本人内心·在场他人绝对不可听见] '
                nm = dict(m)
                nm['text'] = raw_t if raw_t.startswith('[仅') else (prefix + raw_t)
                new_msgs.append(nm)
                continue
            if isinstance(m, dict) and m.get('kind') in ('dialogue', 'action') and isinstance(m.get('text'), str) and '｜' in m['text']:
                cleaned = strip_dialogue_subtext(m['text'])
                if cleaned != m['text']:
                    nm = dict(m)
                    nm['text'] = cleaned
                    new_msgs.append(nm)
                    changed = True
                    continue
            new_msgs.append(m)
        if changed or 'decision' in item:
            ni = {k: v for k, v in item.items() if k != 'decision'}
            if changed:
                ni['messages'] = new_msgs
            out.append(ni)
        else:
            out.append(item)
    return out


def _classify_heroine_stage(name, stats, *, intl_active=False, wet=0, resentment=0):
    """Unified stage1/stage2/stage3 classifier shared by Zone 1 persona filter & Zone 2 taboo friction anchor."""
    stats = stats if isinstance(stats, dict) else {}
    shame = _safe_int(stats.get('羞耻', '100'), 100)
    dep = _safe_int(stats.get('堕落', '0'), 0)
    aff = _safe_int(stats.get('好感', '0'), 0)
    desire = _safe_int(stats.get('欲望', '0'), 0)
    coy_floor = max(20, ic.COY_AFF_FLOORS.get(name, 65))
    coy_unlock = (
        resentment < 30
        and aff >= coy_floor
        and (
            (shame < 90 and desire >= 30)
            or desire >= 55
            or (intl_active and desire >= 45)
            or (desire >= 45 and wet >= 40)
        )
    )
    if dep >= 30 or (dep >= 25 and shame < 45):
        return 'stage3'
    if (
        (shame >= 75 and dep < 15 and not coy_unlock)
        or (shame >= 70 and dep < 15 and resentment >= 30)
        or (shame >= 70 and dep < 15 and desire < 30 and aff < coy_floor)
    ):
        return 'stage1'
    return 'stage2'


def compute_zone1_persona_flags(state, memory_text=''):
    """Compute coarse session-freezable persona stage buckets and unlocked secret keys for Zone 1."""
    panel_map = _parse_panel_map((state or {}).get('panels', []))
    mind_map = (state or {}).get('npc_mind') if isinstance((state or {}).get('npc_mind'), dict) else {}
    intl = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    intl_active = bool(intl.get('scene_active'))
    wet_map = intl.get('wetness') if isinstance(intl.get('wetness'), dict) else {}
    char_stage = {}
    for name in PEOPLE:
        stats = panel_map.get(name, {})
        wet = int(wet_map.get(name, 0) or 0)
        resentment = int(((mind_map.get(name) or {}).get('resentment') or 0))
        char_stage[name] = _classify_heroine_stage(
            name, stats, intl_active=intl_active, wet=wet, resentment=resentment,
        )
    mech = (state or {}).get('mechanics') if isinstance((state or {}).get('mechanics'), dict) else {}
    raw_unlocked = list(mech.get('secrets_unlocked') or ())
    if not raw_unlocked and isinstance((state or {}).get('secrets_unlocked'), (list, tuple)):
        raw_unlocked = list(state.get('secrets_unlocked') or ())
    unlocked = sorted({str(x).strip() for x in raw_unlocked if str(x).strip()})
    return {'char_stage': char_stage, 'unlocked_secrets': unlocked}


_SPINE_STAGE_TAGS = ('[高墙]', '[撕扯]', '[深渊共犯]')


def _slice_character_spine_by_stage(text, stage_bucket):
    """Deterministically slice 【三阶伦理撕裂脊梁】 so early-game Zone 1 never leaks late-game [深渊共犯]."""
    if stage_bucket not in ('stage1', 'stage2'):
        return text
    allowed = {'[高墙]'} if stage_bucket == 'stage1' else {'[高墙]', '[撕扯]'}
    out_lines = []
    for ln in text.splitlines():
        stripped = ln.strip()
        matched_tag = next((tag for tag in _SPINE_STAGE_TAGS if stripped.startswith(tag)), None)
        if matched_tag is not None and matched_tag not in allowed:
            continue
        out_lines.append(ln)
    return '\n'.join(out_lines)


def _filter_character_body_for_scene(root, name, body, *, stage_bucket=None, unlocked_secrets=()):
    """Deterministically desensitize locked secret branches and slice character spine by stage bucket."""
    reg = load_secret_guard_registry(root)
    secrets_map = reg.get('secrets') or {}
    unlocked_set = {str(x).strip() for x in (unlocked_secrets or ()) if str(x).strip()}

    def _replace_secret(match):
        sid = match.group(1).strip()
        meta = secrets_map.get(sid)
        if not isinstance(meta, dict):
            return match.group(0)
        ukey = str(meta.get('unlock_key') or '').strip()
        if ukey and ukey in unlocked_set:
            branch = str(meta.get('unlocked_branch') or '').strip()
            return f'【已解锁暗线态势】{branch}' if branch else ''
        cover = str(meta.get('surface_cover') or '').strip()
        return f'【台面与回避边界】{cover}' if cover else ''

    text = _SECRET_BOUNDARY_LINE_RE.sub(_replace_secret, body)
    text = _slice_character_spine_by_stage(text, stage_bucket)

    return _clean_text(text)


def compile_characters(root, cast, references=(), *, include_host=True,
                       stage_filter=None, unlocked_secrets=None):
    """Compile character profiles; when stage_filter/unlocked_secrets are given, filter private facts."""
    entries = _load_kb_entries(root, '角色类')
    ref_names = [r['name'] if isinstance(r, dict) else str(r) for r in references]
    base = [*cast, *ref_names, '徐志北'] if include_host else [*cast, *ref_names]
    ordered = list(dict.fromkeys(base))
    cast_set = set(cast)
    apply_scene_filter = (stage_filter is not None) or (unlocked_secrets is not None)
    stage_map = stage_filter if isinstance(stage_filter, dict) else {}
    unlocked_tuple = tuple(unlocked_secrets or ())
    result = []
    for name in ordered:
        found = [e['content'] for e in entries if '※索引key※ char.' + name in e.get('content', '')]
        if len(found) != 1:
            raise rr.RoundError('角色原文缺失或不唯一: ' + name)
        cleaned = _CHAR_LIVE_FOOTER_RE.sub('', found[0])
        cleaned = _INDEX_KEY_RE.sub('', cleaned)
        cleaned = _KINSHIP_DEADLINE_RE.sub('', cleaned)
        cleaned = _CROSS_MODULE_PTR_RE.sub('', cleaned)
        if apply_scene_filter and name != '徐志北':
            bucket = stage_map.get(name, 'stage1') if name in PEOPLE else None
            cleaned = _filter_character_body_for_scene(
                root, name, cleaned, stage_bucket=bucket, unlocked_secrets=unlocked_tuple,
            )
        else:
            cleaned = _clean_text(cleaned)
        scope = 'present' if name in cast_set else ('host' if name == '徐志北' else 'referenced_background_offstage')
        result.append({'key': 'char.' + name, 'name': name, 'scope': scope, 'body': cleaned})
    return result


_TASK_WHITELIST_MAP = {
    '系统宿主': ('积分', '经验值', '商业嗅觉', '体力'),
    '沈知韫': ('好感', '堕落', '羞耻'),
    '徐念薇': ('好感', '堕落', '羞耻'),
    '苏婉青': ('好感', '堕落', '羞耻'),
}


def _safe_int(val, default=0):
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, (int, float)):
        return int(val)
    if isinstance(val, str):
        m = re.match(r'-?\d+', val.strip())
        if m:
            return int(m.group(0))
    return default


def _safe_slot_turns(container, name):
    if not isinstance(container, dict):
        return 0, {}
    slot = container.get(name)
    if isinstance(slot, dict):
        return max(0, _safe_int(slot.get('turns'), 0)), slot
    if isinstance(slot, (int, float, str)):
        return max(0, _safe_int(slot, 0)), {}
    return 0, {}


def _parse_panel_map(panels):
    panel_map = {}
    if isinstance(panels, dict):
        for who, raw_stats in panels.items():
            if not isinstance(raw_stats, dict):
                continue
            who_s = str(who).strip()
            if not who_s:
                continue
            stats = {}
            for k, v in raw_stats.items():
                ks = str(k).strip()
                if not ks:
                    continue
                if ks == '被动' and isinstance(v, (int, float)) and not isinstance(v, bool):
                    stats[ks] = f'Lv.{int(v)}'
                else:
                    stats[ks] = str(v).strip()
            panel_map[who_s] = stats
        return panel_map
    for line in panels or ():
        if not isinstance(line, str):
            continue
        m = re.match(r'^\[([^\]]+)\]\s*(.*)$', line.strip())
        if not m:
            continue
        who = m.group(1).strip()
        stats = {}
        for seg in m.group(2).split('|'):
            seg = seg.strip()
            sm = re.match(r'^(\S+)\s+(.+)$', seg)
            if sm:
                stats[sm.group(1)] = sm.group(2).strip()
        panel_map[who] = stats
    return panel_map


def _extract_task_whitelist_values(panels):
    """Extract authoritative current numeric values for task whitelist attributes."""
    panel_map = _parse_panel_map(panels)
    result = {}
    for who, attrs in _TASK_WHITELIST_MAP.items():
        stats = panel_map.get(who, {})
        row = {}
        for attr in attrs:
            raw = stats.get(attr, '')
            m = re.match(r'^-?\d+', raw)
            if m:
                row[attr] = int(m.group(0))
        if row:
            result[who] = row
    return result


def _strip_active_task_from_memory(memory_text):
    """Strip 【任务状态】, 【商城与回响状态】, and 【商业情报与杠杆状态】 from dual_stream_v2 foreground projection."""
    if not memory_text:
        return memory_text
    cleaned = re.sub(r'\n*【任务状态】[\s\S]*?(?=\n【|\n▲ 第一层：|\Z)', '', memory_text)
    cleaned = re.sub(r'\n*【商城与回响状态】[\s\S]*?(?=\n【|\n▲ 第一层：|\Z)', '', cleaned)
    cleaned = re.sub(r'\n*【商业情报与杠杆状态】[\s\S]*?(?=\n【|\n▲ 第一层：|\Z)', '', cleaned)
    return cleaned.strip()


def _biz_sense_desc(biz, has_leverage_plus=False):
    lev_min = 45 if has_leverage_plus else 60
    if biz >= 100:
        return '继承者视野(可独立研判战略级交易，信息仍受知情边界限制)'
    if biz >= lev_min:
        return '成为变量(可动用商业杠杆)'
    if biz >= 30:
        return '可参与非机密决策讨论'
    if biz >= 15:
        return '商业入门(初露观察力，偶可旁听外围风声但尚无核心决策席位)'
    return '商业外行(初阶观察阶段；未显商业实绩前，沈知韫与公司人士本能将其视作普通在校生，不主动征询公司决策、谈论核心并购或敞开密件，插嘴时礼貌岔回生活与学业)'


def _sanitize_milestone_echo_for_stage1(kind, summary):
    """Translate raw shop/system echo summaries into pure in-world atmospheric cues (zero RPG/system terms)."""
    k = str(kind or '').strip()
    raw = str(summary or '').strip()
    quotes = re.findall(r'「([^」]{1,40})」', raw)
    q0 = quotes[0] if quotes else ''
    if k == 'shop_redeemed':
        return f'方才暗中置办的「{q0}」已静置随身，尚未拆用' if q0 else '方才暗中置办的新物件已静置随身，尚未拆用'
    if k == 'shop_custom_listed':
        return f'先前留心托人搜罗的「{q0}」已有了着落，待时机合适再取用' if q0 else '先前留心托人搜罗的物件已有了着落'
    if k == 'task_reward_claimed':
        return f'先前费心促成之事终于落袋，所得「{q0}」已静置随身' if q0 else '先前费心促成之事的回报已静置随身'
    if k == 'task_completed':
        return f'暗中惦记的「{q0}」一桩事终于有了着落，心底微松' if q0 else '暗中谋划的一桩心事终于有了着落，心底微松'
    if k == 'item_combined':
        target_name = quotes[-1] if quotes else ''
        return f'暗中改制调和妥当的「{target_name}」已收入随身处，静候时机' if target_name else '暗中改制调和妥当的新物件已静置随身'
    if k == 'abyss_temper':
        return '方才独自调息蓄势过后，周身精力更沉稳、气场亦收放自如了几分'
    if k == 'concierge_service':
        who_m = re.search(r'(沈知韫|苏婉青|徐念薇)', raw)
        who_s = who_m.group(1) if who_m else ''
        if '清场掩护' in raw or '清场' in raw:
            loc_s = f'「{q0}」' if q0 else '眼下所在之处'
            return f'方才已暗中打点妥当{loc_s}的外围清场与遮蔽，闲杂人等一时不会轻易靠近打扰'
        if '遮瑕' in raw or '痕印' in raw or '替换礼盒' in raw:
            who_tag = f'为{who_s}' if who_s else ''
            return f'方才已暗中{who_tag}送去遮瑕与备换衣物，先前留下的凌乱与痕印皆已收拾妥帖'
        if '暗递' in raw or '丝绒礼盒' in raw or '预约下次换装' in raw:
            who_tag = f'至{who_s}处' if who_s else ''
            item_tag = f'「{q0}」' if q0 else '一件私密衣饰'
            return f'先前已托人悄然递送一只素面丝绒礼盒{who_tag}，里头盛着预约下次换装的{item_tag}'
        return '方才暗中打点安排的外围后勤与私密事宜已悄然妥当，眼下并无后顾之忧'
    if k == 'wardrobe_keepsake':
        who_m = re.search(r'(沈知韫|苏婉青|徐念薇)', raw)
        who_s = who_m.group(1) if who_m else '她'
        item_tag = f'「{q0}」' if q0 else '那件贴身衣物'
        return f'先前暗中收起留作私藏的{who_s}的{item_tag}已妥善放好'
    if k == 'wardrobe_equip_direct':
        who_m = re.search(r'(沈知韫|苏婉青|徐念薇)', raw)
        who_s = who_m.group(1) if who_m else '她'
        item_tag = f'「{q0}」' if q0 else '新换的衣饰'
        return f'{who_s}眼下已换上了那件{item_tag}，细微的布料贴合感仍留在心头'
    if k == 'passive_upgraded':
        who_m = re.search(r'(沈知韫|苏婉青|徐念薇)', raw)
        who_s = f'与{who_m.group(1)}之间' if who_m else '彼此之间'
        return f'经过近来暗中拉扯，{who_s}那层隐秘的节奏与分寸又松动了几分'
    if k == 'host_skill_unlocked':
        return '近来周旋于各方之间的体悟沉淀下来，举手投足间的拿捏与定力愈发从容'
    if k == 'item_budget_upgraded':
        return '连日调理周转之后，自身恢复气力的余地与耐力似乎比从前充裕了些'
    if k == 'intel_acquired':
        return f'先前暗中留意的「{q0}」已理出眉目，成了攥在心底的一张暗牌' if q0 else '先前暗中留意的商界动向已理出眉目，心里多了底气'
    if k == 'intel_pr_suppress':
        return '暗中托人疏通压下外围风声之后，周遭紧绷的探听视线暂时缓和了些'
    if k == 'intel_leverage_refill':
        return '借着商界人脉重新理顺了几张暗牌，进退周旋时心里更有把握'
    cleaned = re.sub(r'[（(][^）)]*(?:积分|经验|额度|SHOP-|DYN-|ITEM-|TASK-|INTEL-|Lv\.?\d|警惕)[^）)]*[）)]', '', raw)
    cleaned = re.sub(r'\b(?:SHOP|DYN|ITEM|TASK|INTEL)-\d+\b', '', cleaned)
    cleaned = re.sub(r'(?:商城定制工坊|商城定制直购|商城兑换|深渊淬炼|黑卡私享调度|委托|系统|积分|经验值?|额度上限?|全局专长|商业杠杆越界护盾|Lv\.?\d+)', '', cleaned)
    cleaned = re.sub(r'[+-]?\d+\s*(?:积分|经验|点|次)', '', cleaned)
    cleaned = re.sub(r'警惕[+-]?\d+', '外围风声渐缓', cleaned)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip(' ：:，,；;（）()')
    return cleaned or '方才暗中打点的一桩私事已妥当落定，心底多了一分底气'


_FIRST_TRIGGER_AFTERSHOCK = {
    '首次绝顶': {
        '沈知韫': '【生涯首次绝顶余震】端庄自持半生的母亲躯体首度在亲生儿子掌控下失控攀上绝顶，理智骤然空白又被强烈伦理自厌与滚烫余颤反复撕扯，眼尾潮红失神良久难回威严',
        '苏婉青': '【生涯首次绝顶余震】婚后从未体验过的失控战栗首度在禁忌怀抱里炸开，她浑身绵软潮红、眼尾含泪紧攥你衣角，愧疚与蚀骨欢愉同时刻进骨髓',
        '徐念薇': '【生涯首次绝顶余震】向来清醒孤傲的防线首度被滚烫绝顶彻底击穿，瓷白躯壳失控轻颤、红着眼尾死盯你却连句硬话都咬不稳，自此再难假装无事发生',
    },
    '内射': {
        '沈知韫': '【生涯首次承精余震】理性高墙首度被滚烫灌注击穿，腹底陌生灼烫与端庄体面剧烈撕扯，神思短暂失重却说不出赶人的话',
        '苏婉青': '【生涯首次承精余震】婚约背德感与体内实打实的温热填满同时涌来，眼尾泛红轻颤、既羞耻惶恐又本能攥紧你衣袖',
        '徐念薇': '【生涯首次承精余震】骄傲防线首度在最隐秘处失守，冷白耳根烧透、呼吸发抖咬唇僵住，嘴硬壳下藏着骤然翻涌的震撼失神',
    },
    'C_重度': {
        '沈知韫': '【生涯首次彻底越界余震】多年自持的母辈底线首次被实质突破，气息难平、目光躲闪间已再难退回从前冷淡距离',
        '苏婉青': '【生涯首次彻底越界余震】对哥哥名分的最后一层遮羞布骤然扯破，羞愧与骤然决堤的战栗交织、身子软得几乎撑不住',
        '徐念薇': '【生涯首次彻底越界余震】一向高傲清冷的身段首次被彻底攻陷，倔强眼底泛起水雾与失措震颤，再装不出游刃有余',
    },
    'C_深度': {
        '沈知韫': '【生涯首次深度破界余震】贴身防线首次被推至褪衣深触边缘，理智警铃大作却被灼热呼吸绊住脚步，端庄仪态出现明显裂口',
        '苏婉青': '【生涯首次深度破界余震】从未与外人至此深度的羞耻灼烧锁骨耳尖，呼吸细碎发颤、半推半就间防线已溃不成军',
        '徐念薇': '【生涯首次深度破界余震】敏感防线首次被直抵深处试探，冷白肩颈绷紧发抖、嘴上仍想呛声却连尾音都飘了',
    },
}


def compile_breakout_hint(memory_text, *, state=None):
    """Return a concise gated breakout hint ONLY when a counter hits threshold and is not cooling down."""
    counters = None
    if isinstance(state, dict) and isinstance(state.get('counters'), dict):
        counters = state['counters']
    elif memory_text:
        counters = rr._counters(memory_text)
    if not counters:
        return None
    if counters.get('冷却_破局全局', 0) > 0:
        return None
    reason_labels = {
        '破局_日常冗余': '连续多轮停留在低起伏日常寒暄',
        '破局_模式重复': '同场景同角色互动模式重复',
        '破局_社交淤积': '高羞耻阶段社交试探出现淤积',
        '破局_张力淤积': 'B级张力多次积压尚未自然落点',
    }
    triggered = []
    for key, limit in rr.BREAKOUT_LIMITS.items():
        val = int(counters.get(key, 0))
        if val >= limit and int(counters.get('冷却_' + key, 0)) <= 0:
            triggered.append(f'{key}({val}/{limit}：{reason_labels.get(key, "节奏滞涩")})')
    if not triggered:
        return None
    erotic_stall = any(
        k in ('破局_张力淤积', '破局_社交淤积')
        and int(counters.get(k, 0)) >= rr.BREAKOUT_LIMITS[k]
        and int(counters.get('冷却_' + k, 0)) <= 0
        for k in ('破局_张力淤积', '破局_社交淤积')
    )
    if erotic_stall:
        allowed_accidents = [
            '近距递物、侧身错位或衣领/袖口微乱引发的半尺贴近与气息破冰',
            '门外骤近的脚步声、敲门虚惊或未接通来电逼出短暂屏息共处',
            '灯光角度变化、室内温差或随身小物滑落暴露出的细微身段与呼吸破绽',
            '低语试探或话头意外擦过隐秘往事/称谓禁区带来的骤然沉默与心跳加速',
            '突发日常家务/送物切入打断僵局并制造独处缝隙',
        ]
        rule_txt = '当前暧昧/高羞耻张力已连续淤积：可在不违背玩家意图与宿主主权的前提下，引入1个克制但富有感官拉扯或暴露边缘张力的微意外打破僵局；严禁强行越界跳级或凭空制造无依据目击。'
    else:
        allowed_accidents = [
            '家人来电或工作消息切入',
            '突发日常家务/送物打断',
            '门铃或宅内动静带来的短暂停顿',
            '随身小物件移位/光线角度变化等轻量生活插曲',
            '天气/灯光/设备突发变化',
            '时间节点或行程提醒',
        ]
        rule_txt = '当前节奏已达到自然破局窗口：可在不违背玩家本轮意图与宿主主权的前提下，顺势引入1个克制的日常意外或外部切入打破停滞；严禁强行狗血、严禁擅自推进越界或凭空制造无依据目击。'
    return {
        'triggered_reasons': triggered,
        'allowed_accidents': allowed_accidents,
        'rule': rule_txt,
    }


def _extract_state_buffs_v3(state):
    """Read Schema v3 structured buffs directly from ir.view() or save_state dict (zero TXT regex).

    Returns (actor_buffs_map, host_buffs_list, zone_buffs_list, expired_buffs_list).
    """
    st = state if isinstance(state, dict) else {}
    raw_b = st.get('buffs') if isinstance(st.get('buffs'), dict) else {}
    if 'actors' in raw_b and isinstance(raw_b.get('actors'), dict):
        norm = save_store.normalize_buffs_state(raw_b)
        actors = norm['actors']
        host_b = list(st.get('host_buffs')) if isinstance(st.get('host_buffs'), list) else norm['host']
        zone_b = list(st.get('zone_buffs')) if isinstance(st.get('zone_buffs'), list) else norm['zones']
    else:
        actors = {
            h: [b for b in (raw_b.get(h) or []) if isinstance(b, dict) and b.get('name') and int(b.get('turns') or 0) > 0]
            for h in save_store.HEROINES
        }
        host_b = [b for b in (st.get('host_buffs') or []) if isinstance(b, dict) and b.get('name') and int(b.get('turns') or 0) > 0]
        zone_b = [b for b in (st.get('zone_buffs') or []) if isinstance(b, dict) and b.get('name') and int(b.get('turns') or 0) > 0]
    expired_b = [e for e in (st.get('just_expired_buffs') or []) if isinstance(e, dict) and e.get('name')]
    return actors, host_b, zone_b, expired_b


def _collect_view_passive_auras(state, cast_names, location='', sub_location=None):
    """Consume single-source passive auras from ir.view()['effective_auras'] or delegate to ic.collect_passive_aura_detail."""
    cast_set = {c for c in (cast_names or ()) if c in save_store.HEROINES}
    st = state if isinstance(state, dict) else {}
    w_sc = st.get('world') if isinstance(st.get('world'), dict) else st
    loc = str(location or st.get('location') or w_sc.get('location') or '')
    intl_sc = st.get('intimate') if isinstance(st.get('intimate'), dict) else (w_sc.get('intimate') if isinstance(w_sc.get('intimate'), dict) else {})
    sub_loc = str(sub_location if sub_location is not None else (intl_sc.get('sub_location') or ''))
    levels = {}
    cues = []
    per_char = {}

    def _bump(who, lv, tag):
        if who not in cast_set:
            return
        if lv > levels.get(who, 0):
            levels[who] = lv
        per_char.setdefault(who, [])
        if tag and tag not in per_char[who]:
            per_char[who].append(tag)

    eff_list = st.get('effective_auras') if isinstance(st.get('effective_auras'), list) else (
        w_sc.get('effective_auras') if isinstance(w_sc.get('effective_auras'), list) else None
    )
    if eff_list is None:
        synth_items = {
            'active': list(w_sc.get('items') or st.get('items') or []),
            'deployed': list(w_sc.get('deployed_items') or st.get('deployed_items') or []),
            'delivered': list(w_sc.get('delivered_items') or st.get('delivered_items') or []),
        }
        synth_state = {
            'items': synth_items,
            'intimate': intl_sc,
            'presence': st.get('presence') or w_sc.get('presence') or {},
        }
        detail = ic.collect_passive_aura_detail(
            synth_state, active_cast=list(cast_set), location=loc, sub_location=sub_loc,
        )
        eff_list = detail['items']

    for it in eff_list:
        if not isinstance(it, dict):
            continue
        kind = str(it.get('kind') or '')
        lv = max(1, min(2, int(it.get('level') or 1)))
        name = str(it.get('name') or it.get('aura_name') or '').strip()
        desc = str(it.get('desc') or '').strip()
        lbl = str(it.get('label') or name).strip()
        if kind == 'deployed_aroma':
            spot = str(it.get('spot') or '').strip()
            loc_tag = f'{loc}·{spot}' if (loc and spot) else (loc or spot)
            cues.append(f"本室常驻扩香「{name}」（安置于{loc_tag}，室内持续弥漫暗香，轻柔缓和戒备与感官拘谨）")
            for h in sorted(cast_set):
                _bump(h, lv, lbl)
        elif kind == 'wardrobe_aura':
            tgt = str(it.get('target') or '').strip()
            if tgt in cast_set:
                aname = str(it.get('aura_name') or name).strip()
                clean_nm = save_store.strip_wardrobe_channel_tag(name)
                cues.append(f"{tgt}贴身穿戴「{clean_nm}」（{aname}：{desc}）")
                _bump(tgt, lv, lbl)
        elif kind == 'delivered_aura':
            tgt = str(it.get('target') or '').strip()
            if tgt in cast_set:
                aname = str(it.get('aura_name') or name).strip()
                cues.append(f"{tgt}常置/随身「{name}」（{aname}：{desc}）")
                _bump(tgt, lv, lbl)
        elif kind == 'carried_aura':
            aname = str(it.get('aura_name') or name).strip()
            cues.append(f"宿主随身「{name}」（{aname}：{desc}）")
            for h in sorted(cast_set):
                _bump(h, lv, lbl)

    return levels, cues, per_char


def compile_state_qualitative_brief(state, memory_text='', include_tasks=False, include_points=False, intel_catalog=None, text='', *, root=None, daily_rotation_enabled=True, clock=None):
    """Translate raw panel stats into human psychological director guidance without RPG number leakage."""
    panels = (state or {}).get('panels', [])
    panel_map = _parse_panel_map(panels)
    buff_map, host_buffs, zone_buffs_raw, just_expired_buffs = _extract_state_buffs_v3(state)
    counters_map = (state or {}).get('counters') if isinstance((state or {}).get('counters'), dict) else (
        rr._counters(memory_text) if memory_text else {}
    )
    intel_state = (state or {}).get('intel') if isinstance((state or {}).get('intel'), dict) and 'held' in (state or {}).get('intel', {}) else sp.parse_intel_block(memory_text)
    intl = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    mech = (state or {}).get('mechanics') if isinstance((state or {}).get('mechanics'), dict) else {}
    mind_map = (state or {}).get('npc_mind') if isinstance((state or {}).get('npc_mind'), dict) else {}

    physical = _needs_intimate_turn(text,state=state)
    vig_pre_sc = _parse_vigilance_state(memory_text, state=state)
    vig_pos_norm_sc = '徐家主宅' if vig_pre_sc['position'] == '徐家住宅' else vig_pre_sc['position']
    notes = []
    biz = 0
    charm = 70
    host = panel_map.get('系统宿主', {})
    if host:
        st = int(re.match(r'-?\d+', host.get('体力', '100')).group(0)) if re.match(r'-?\d+', host.get('体力', '100')) else 100
        st_desc = '精力偏低(注意耗神)' if st < 20 else ('精力尚可' if st < 55 else '精力充沛')
        biz = int(re.match(r'-?\d+', host.get('商业嗅觉', '0')).group(0)) if re.match(r'-?\d+', host.get('商业嗅觉', '0')) else 0
        charm = int(re.match(r'-?\d+', host.get('魅力', '70')).group(0)) if re.match(r'-?\d+', host.get('魅力', '70')) else 70
        ctier = ic.charm_tier_info(charm)
        if charm >= 95:
            charm_part = f'，个人气场：{ctier["name"]}（举手投足皆带令人心悸的沉溺磁力，从容低语与深沉逼视便足以压得她耳热失神、半推半就）'
        elif charm >= 85:
            charm_part = f'，个人气场：{ctier["name"]}（姿态从容自带侵略性荷尔蒙张力，近距凝视与低哑语调极易撩乱她的呼吸与心防）'
        elif charm >= 75:
            charm_part = f'，个人气场：{ctier["name"]}（声线低稳、举止收放有度，贴近时已带着令她耳尖微热的压迫与吸引）'
        elif charm >= 68:
            charm_part = f'，个人气场：{ctier["name"]}（面容清俊、神态克制从容，举止间透出超越年龄的沉静定力）'
        else:
            charm_part = f'，个人气场：{ctier["name"]}（神态偏直率青涩，压迫与游刃有余的掌控感尚未成型）'
        h_skills_host_sc = set(mech.get('host_skills') or [])
        for sk_it in ((state or {}).get('host_skills') or []):
            if isinstance(sk_it, dict) and sk_it.get('unlocked') and sk_it.get('id'):
                h_skills_host_sc.add(str(sk_it['id']))
            elif isinstance(sk_it, str) and sk_it:
                h_skills_host_sc.add(sk_it)
        has_lev_plus_sc = bool({'biz_mastery', 'biz_leverage_plus'} & h_skills_host_sc)
        extra_skill_tags = []
        if has_lev_plus_sc:
            extra_skill_tags.append('商战统御(执掌集团要害与底牌，牌桌与私下皆透出上位沉稳威压)')
        if 'social_insight' in h_skills_host_sc:
            extra_skill_tags.append('局势斡旋(审时度势、长于不动声色圆场解围与替她自然造出二人空隙)')
        if 'stealth_cover' in h_skills_host_sc:
            extra_skill_tags.append('暗线风声掩护(极擅压低动静、控声敛迹与遮掩亲密痕迹)')
        if 'vitality_pacing' in h_skills_host_sc:
            extra_skill_tags.append('精力调息统筹(调息沉稳、连番纠缠仍气息充沛游刃有余)' if physical else '气息调息回神极快')
        skill_clause = f'（特质：{"；".join(extra_skill_tags)}）' if extra_skill_tags else ''
        hp = intl.get('host_phys') if isinstance(intl.get('host_phys'), dict) else {}
        h_des = int(hp.get('desire', 0) or 0)
        h_climax = int(hp.get('climax', 0) or 0)
        h_ref = int(hp.get('refractory', 0) or 0)
        h_vig = int(hp.get('vigor', 100) if hp.get('vigor') is not None else 100)
        h_edge = int(hp.get('edging_streak', 0) or 0)
        phys_parts = []
        if physical:
            if h_climax >= 100:
                phys_parts.append('下身肉棒滚烫胀硬、龟头胀满紧绷(射精临界已满，一触即发，后续释放方式由玩家决定，严禁代打释放)')
            elif h_climax >= 80:
                if h_edge >= 3:
                    phys_parts.append(f'宿主极限控场(肉棒青筋怒张、龟头滚烫胀痛已连蓄{h_edge}次逼近射精边缘，严禁代打擅自射精)')
                else:
                    edge_tag = f'，已连蓄{h_edge}次' if h_edge >= 2 else ''
                    phys_parts.append(f'肉棒滚烫胀硬、龟头紧绷逼近射精临界(小腹发紧克制控场{edge_tag}，严禁代打擅自射精)')
            elif h_climax >= 40:
                phys_parts.append('宿主快感明显攀升(下身肉棒彻底硬挺发烫、柱身充血敏感)')
            if h_climax >= 80 and h_ref == 0 and intl.get('scene_active'):
                _wet_m_host = intl.get('wetness') if isinstance(intl.get('wetness'), dict) else {}
                _room_h_host = [h for h in save_store.room_actors(intl, (state or {}).get('cast', [])) if h in save_store.HEROINES]
                _sess_p_host = [h for h in (intl.get('session_participants') or ()) if h in _room_h_host]
                _active_h_host = _sess_p_host or _room_h_host
                _wet_partners = [h for h in _active_h_host if _safe_int(_wet_m_host.get(h), 0) >= 80]
                if _wet_partners:
                    _wp_lbl = '/'.join(_wet_partners) if len(_wet_partners) > 1 else _wet_partners[0]
                    phys_parts.append(f'双向官能对冲：{_wp_lbl}湿透绞吸正狠狠拉扯龟头神经，须压住呼吸控欲（禁代打释放）')
        if h_des >= 85:
            if physical and h_climax >= 80:
                phys_parts.append('宿主欲火高炽·控欲边缘(推进或克制全由玩家定夺)')
            else:
                phys_parts.append('宿主欲火高炽·控欲边缘(小腹窜热难耐、下身硬胀抵着布料发紧，推进或克制全由玩家定夺)')
        elif h_des >= 70 or (physical and h_des >= 60):
            if not physical:
                phys_parts.append('喉结发紧、小腹燥热、裤裆明显发紧发胀(压着滚烫念头)')
            elif h_climax >= 40:
                phys_parts.append('欲火灼烫、呼吸沉烫')
            else:
                phys_parts.append('肉棒滚烫硬胀、呼吸沉烫')
        elif (not physical) and h_des >= 45:
            _host_room_sc = save_store.room_actors(intl, (state or {}).get('cast', []))
            if any(h in _host_room_sc for h in save_store.HEROINES):
                phys_parts.append('压着未散的燥热念头，近距对视时喉结微紧、目光易在她曲线处多停半拍')
            else:
                phys_parts.append('腹底压着未散的沉闷燥意，神色依旧克制平稳')
        elif (not physical) and h_des >= 20:
            phys_parts.append('腹底尚沉着一丝未散的微躁余温，表面克制从容')
        elif physical and h_des >= 30:
            phys_parts.append('下身充血发胀、体温升高')
        elif physical and h_des >= 20:
            phys_parts.append('方才余热未全退，腹底仍沉着低沉滚烫的蓄势余温')
        h_sess_rel = int(hp.get('session_releases', 0) or 0)
        if physical and h_ref > 0:
            if h_ref >= 2:
                phys_parts.append('方才连番释放后正处射后不应期，敏锐暂缓但贴身温存或口手挑逗仍可重新撩起滚烫火意')
            else:
                phys_parts.append('刚经历释放正处短不应期，气息未定、若她唇手继续撩拨很快便能重燃')
        if intl.get('scene_active') and h_sess_rel >= 2 and h_vig >= 25:
            phys_parts.append('本场已连续释放多次却依旧气息滚烫沉稳，惊人持久力令她愈发难以招架')
        if physical and (intl.get('scene_active') or h_vig < 80):
            if h_vig < 15:
                phys_parts.append('体能与耐力已近枯竭，气息发沉、动作略沉滞重，宜放缓节奏稍作温存缓冲')
            elif h_vig < 25:
                phys_parts.append('持续缠绵后耐力逼近临界，腰背与呼吸已显沉重消耗，再强推极易力竭')
            elif h_vig < 45:
                phys_parts.append('连番拉锯后体能消耗明显，但仍勉强稳着节奏')
            elif intl.get('scene_active') and h_vig >= 75:
                phys_parts.append('体魄耐力极度充沛，呼吸沉稳游刃有余，长久纠缠下仍保有压迫感十足的持久掌控底气')
            elif intl.get('scene_active'):
                phys_parts.append('亲密续航稳定从容')
        elif (not physical) and h_vig < 25:
            phys_parts.append('方才纵欲消耗尚未缓过，眉宇与肩背藏着一丝压下去的隐秘疲态')
        phys_clause = ('；' + '；'.join(phys_parts)) if phys_parts else ''
        extra = f'，积分{host.get("积分", "0")}，经验值{host.get("经验值", "0")}' if include_points else ''
        biz_base = _biz_sense_desc(biz, has_leverage_plus=has_lev_plus_sc)
        biz_note = f'{biz_base}·深局棋手' if biz >= 80 else biz_base
        biz_clause = '' if (intl.get('scene_active') and biz < 30) else f'，商战眼界[{biz_note}]'
        notes.append(f'宿主状态：{st_desc}{charm_part}{biz_clause}{skill_clause}{extra}{phys_clause}。')
        spec_sc = mech.get('specializations') if isinstance(mech.get('specializations'), dict) else {}
        act_spec_sc = str(spec_sc.get('equipped') or spec_sc.get('trial') or '').strip()
        if act_spec_sc and not spec_sc.get('used'):
            priv_host_sc = str(intl.get('privacy') or 'open_public')
            if act_spec_sc == 'hold' and (physical or intl.get('scene_active')):
                notes.append('本场蓄势【临界维持】：从容压稳贴合节奏与边缘停顿，放大她悬而未落的潮热战栗。')
            elif act_spec_sc == 'compare':
                notes.append('本场蓄势【反差拿捏】：敏锐捕捉她人前体面与人后失守的细微破绽或原件细节，步步紧逼令其无从遮掩。')
            elif act_spec_sc == 'swap' and (priv_host_sc == 'locked_private' or intl.get('scene_active')):
                notes.append('本场蓄势【攻守易形】：有意留白退半步诱她主动迈近、侍奉或短暂掌舵，激起强烈的主客倒错张力。')
        # 宿主随身常驻体能法则（host_vital / host_cap / host_endure）直出，消除主模型感知断层
        host_laws_sc = list(((state or {}).get('progression') or {}).get('host_laws') or [])
        if not host_laws_sc:
            for ait_h in ((state or {}).get('items') or []):
                if not isinstance(ait_h, dict):
                    continue
                eff_h = str(ait_h.get('system_effect') or (ait_h.get('fields') or {}).get('系统效果') or '').strip()
                if save_store.is_host_law_effect(eff_h):
                    host_laws_sc.append({
                        'item_name': str(ait_h.get('name') or ''),
                        'desc': humanize_item_effect(eff_h),
                    })
        if host_laws_sc:
            law_bits = [
                f"「{lw.get('item_name', '')}」（{_strip_buff_math_jargon(lw.get('desc', '')) or '随身恒息护持'}）"
                for lw in host_laws_sc[:4] if isinstance(lw, dict) and lw.get('item_name')
            ]
            if law_bits:
                notes.append('宿主随身常驻体能法则：' + '；'.join(law_bits) + '（已贴身自然护持，令你精力底盘与持久控场远超常人，严禁口播数值或机制词）。')
        if host_buffs:
            hb_bits = [
                f"{b['name']}[{save_store.BUFF_DOMAIN_LABELS.get(b.get('domain', ''), '法则')}]（{_strip_buff_math_jargon(b.get('effect', '')) or b.get('effect', '')}）"
                for b in host_buffs[:4]
            ]
            notes.append('宿主当前生效持续法则：' + '；'.join(hb_bits) + '（自然体现在行动底气与外线进展中，严禁口播回合数或机制词）。')
        if bool((intl or {}).get('scene_active')) and ic.has_active_cocoon_buff(state):
            notes.append('【无形薄茧·深渊种印】宿主当前生机已截留并化作无感深渊种印余温，纵情深处释放无后顾之忧，仅留滚烫满胀与催情余韵（自然融入底气与躯体感受，禁口播机制词）。')
        # 商业嗅觉高阶前台剧情权力特权（仅达标时动态入包，纯文学零数字，不占低阶与 Zone 0 预算）
        priv_host_sc = str((intl or {}).get('privacy') or 'open_public')
        cast_host_sc = list((state or {}).get('cast') or [])
        biz_priv_parts = []
        _h_sk_biz_sc = set(mech.get('host_skills') or ())
        for _sk_hb in ((state or {}).get('host_skills') or ()):
            if isinstance(_sk_hb, dict) and _sk_hb.get('unlocked') and _sk_hb.get('id'):
                _h_sk_biz_sc.add(str(_sk_hb['id']))
            elif isinstance(_sk_hb, str) and _sk_hb:
                _h_sk_biz_sc.add(_sk_hb)
        _biz_thr_sc = 45 if bool({'biz_mastery', 'biz_leverage_plus'} & _h_sk_biz_sc) else 60
        if biz >= _biz_thr_sc and priv_host_sc in ('open_public', 'semi_open', 'thin_wall'):
            biz_priv_parts.append('【清场调度权】可从容提出另约密谈或安排清场，实际在场与隐私状态依执行结果')
        if biz >= _biz_thr_sc and priv_host_sc == 'locked_private' and any(h in cast_host_sc for h in ('沈知韫', '苏婉青', '徐念薇')):
            biz_priv_parts.append('【权柄私密底气】手握资本线索与家族退路的上位底气自然延伸至锁门独处，靠近试探与索取更具不容退让的压迫感')
        if biz >= 80 and any(h in cast_host_sc for h in ('沈知韫', '苏婉青', '徐念薇')):
            biz_priv_parts.append('【深局谈判筹码】具备独立议价筹码与资本话语权，是否亮牌施压由玩家决定')
        if biz >= 100:
            biz_priv_parts.append('【继承者令箭】拥有与掌舵人平起平坐的资本实力。各方独立判断，结盟和披露仍需实际依据')
        if biz_priv_parts:
            notes.append('商业权力剧情特权：' + '；'.join(biz_priv_parts) + '（自然融于行动与气场，严禁口播数值或机制词）。')

    if intel_state['held'] or int(intel_state.get('leverage_charges', 0) or 0) > 0:
        item_map = {it['id']: it for it in (intel_catalog or {}).get('items', []) if isinstance(it, dict) and it.get('id')}
        name_map = {iid: it.get('name', iid) for iid, it in item_map.items()}
        held_labels = []
        for iid in intel_state['held']:
            it = item_map.get(iid)
            if it:
                tgts = '/'.join(sorted((it.get('effects') or {}).keys()))
                desc = str(it.get('desc') or '').strip()[:120]
                detail = f'可对{tgts}亮牌：{desc}' if tgts and desc else (desc or tgts)
                held_labels.append(f'{it.get("name", iid)}({detail})' if detail else it.get('name', iid))
            else:
                held_labels.append(iid)
        lev_parts = []
        if intel_state.get('leverage_armed'):
            lev_name = name_map.get(intel_state['leverage_armed'], intel_state['leverage_armed'])
            lev_parts.append(f'已暗中备妥筹码「{lev_name}」作商业牵制（仅自然落于压迫感或底气，禁直呼机制词）')
        if int(intel_state.get('leverage_charges', 0) or 0) > 0:
            lev_parts.append(f'已展开商业牵制底气（余{int(intel_state["leverage_charges"])}次压迫护航）')
        lev_note = ('；' + '；'.join(lev_parts)) if lev_parts else ''
        if held_labels:
            notes.append(f'宿主私下掌握的未动用商业线索：{"；".join(held_labels)}（仅宿主知晓，玩家未亮牌前NPC不可知晓；若玩家当面亮牌请让台词明指具体把柄细节{lev_note}）。')
        elif lev_parts:
            notes.append(f'宿主商业牵制态势：{"；".join(lev_parts)}（仅自然化入气场，禁直呼机制词）。')

    # 长期常置/随身/同室扩香器物氛围 + 当前房间生效环境法则 + 本轮刚消退状态一次性过渡提示
    cur_loc_brief = str(
        (state or {}).get('location')
        or (((state or {}).get('presence') or {}).get('徐志北') or {}).get('location')
        or ''
    )
    cur_sub_brief = str((intl or {}).get('sub_location') or '')
    passive_aura_lv_map, aura_cues, _ = _collect_view_passive_auras(
        state, (state or {}).get('cast') or (), cur_loc_brief, sub_location=cur_sub_brief,
    )
    if aura_cues:
        notes.append('长期常置/随身/室内器物氛围：' + '；'.join(aura_cues[:4]) + '（可自然轻带出其气息或感官余韵，严禁口播数值或机制词）。')
    active_zones_here = [
        z for z in zone_buffs_raw
        if ic.zone_matches_scene(z, cur_loc_brief, cur_sub_brief)
    ]
    if active_zones_here:
        _tier_zh_sc = {'L1': '轻度', 'L2': '进阶', 'L3': '强效'}
        zb_bits = []
        for z in active_zones_here[:3]:
            _zt_zh = _tier_zh_sc.get(str(z.get('tier') or 'L1').upper(), '')
            _z_fade = '·将散' if _safe_int(z.get('turns'), 0) == 1 else ''
            _z_eff = _strip_buff_math_jargon(z.get('effect', '')) or z.get('effect', '')
            _z_pfx = f'{_zt_zh}{_z_fade}·' if (_zt_zh or _z_fade) else ''
            zb_bits.append(f"{z['name']}[{save_store.BUFF_DOMAIN_LABELS.get(z.get('domain', ''), '环境')}]（{_z_pfx}{_z_eff}）")
        notes.append('当前房间生效环境法则：' + '；'.join(zb_bits) + '（仅笼罩当前房间，可自然体现空间隔绝/氛围变化，严禁口播回合数或机制词）。')
    cs_brief = save_store.normalize_concierge_services(((state or {}).get('shop') or {}).get('concierge_services'))
    cr_brief = cs_brief.get('active_clear_room') or {}
    if _safe_int(cr_brief.get('turns'), 0) > 0 and str(cr_brief.get('location') or '') == cur_loc_brief and cur_loc_brief:
        _cr_fade = '（掩护即将到期，门外随时可能恢复动静）' if _safe_int(cr_brief.get('turns'), 0) == 1 else ''
        notes.append(f'【黑卡清场掩护生效中】外围闲杂动静已被提前疏散压低，门外不易有人突兀靠近，私密试探的容错与隐蔽度显著提升{_cr_fade}（纯现实排场体现，严禁提系统、商城或积分）。')
    temper_brief = save_store.normalize_abyss_temper(mech.get('abyss_temper'))
    if temper_brief.get('focus_wager_ready'):
        notes.append('【心智锚点已武装】你此刻眼底藏着笃定沉稳的狩猎压迫气场，下一场高张力言语或动作博弈时更具精准洞悉破绽的从容底气（自然化入神色，禁提淬炼或数值）。')
    if just_expired_buffs:
        cast_set_exp = set((state or {}).get('cast') or ())
        rel_exp = [
            eb for eb in just_expired_buffs
            if eb.get('scope') in ('host', 'zone')
            or eb.get('target') in cast_set_exp
        ][:4]
        if rel_exp:
            midday_exp = [eb for eb in rel_exp if eb.get('reason') != 'overnight']
            overnight_exp = [eb for eb in rel_exp if eb.get('reason') == 'overnight']
            if midday_exp:
                exp_bits = [
                    f"{(eb.get('target') or '现场')}的「{eb['name']}」({_strip_buff_math_jargon(eb.get('effect', '')) or '效果'})"
                    for eb in midday_exp
                ]
                _device_exp_mods = {'remote_vibe', 'restraint', 'blindfold', 'sensory_lock', 'micro_tease'}
                _has_device_release = any(eb.get('modifier') in _device_exp_mods for eb in midday_exp)
                _has_washed_exp = any(eb.get('reason') == 'washed' for eb in midday_exp)
                _has_drug_withdrawal = any(
                    eb.get('modifier') not in _device_exp_mods
                    and (
                        eb.get('modifier') in ('aphrodisiac_potent', 'wine')
                        or (eb.get('domain') == 'sensual' and str(eb.get('tier') or '').upper() in ('L2', 'L3'))
                        or eb.get('domain') == 'mental'
                    )
                    for eb in midday_exp
                )
                _exp_tails = []
                if _has_drug_withdrawal:
                    _exp_tails.append('药劲/催情潮热骤然退散后理智猛然回笼，回想方才失守瞬间涌上羞愤与空虚退潮反差（沈知韫冷整理衣领压惊、苏婉青强稳呼吸掩腿软、徐念薇红耳偏头逃视）')
                if _has_device_release:
                    _exp_tails.append('贴身器物震颤停歇或丝带/遮目解除后骤然袭来失重空虚与余悸，皮肤仍留敏感余麻（按三女各自性格承接松绑/停震后的羞窘喘息）')
                if _has_washed_exp and not _has_drug_withdrawal:
                    _exp_tails.append('体表残留已被清水冲淡，残留着微凉松懈与方才越界后的淡淡余悸')
                exp_tail = f"（{'；'.join(_exp_tails)}）" if _exp_tails else ''
                notes.append('【本轮刚刚消退的状态（仅一次性过渡提示）】：' + '、'.join(exp_bits) + ' 已于上刻彻底散去，严禁继续按仍在生效状态书写，可自然承接余韵消退或声色/防线回归常态的转折' + exp_tail + '。')
            if overnight_exp:
                ov_bits = [
                    f"{(eb.get('target') or '现场')}的「{eb['name']}」"
                    for eb in overnight_exp
                ]
                notes.append('【昨夜残效已随整夜安眠散尽】：' + '、'.join(ov_bits) + ' 已经过整夜休息自然褪净，今晨回归常态，勿当作刚刚突发停药或骤冷退潮处理。')

    def _int_stat(raw_val, default=0):
        m = re.match(r'-?\d+', str(raw_val if raw_val is not None else ''))
        return int(m.group(0)) if m else default

    su_unlocked = bool(mech.get('su_affection_85_unlocked'))
    dep_caps = mech.get('depravity_unlocked_caps') if isinstance(mech.get('depravity_unlocked_caps'), dict) else {}
    attire_map = intl.get('attire') if isinstance(intl.get('attire'), dict) else {}
    traces_map = intl.get('traces') if isinstance(intl.get('traces'), dict) else {}
    sess_orgasms = intl.get('session_orgasms') if isinstance(intl.get('session_orgasms'), dict) else {}
    cast = (state or {}).get('cast', [])
    location = (state or {}).get('location', '')
    room_now = save_store.room_actors(intl, cast)
    priv_now = str(intl.get('privacy') or 'open_public')
    public_crowded = (priv_now == 'open_public') and (len(cast) >= 2 or '徐承邺' in cast)
    stealth_flags_sc = ic.collect_stealth_buff_flags(
        state, actor_buffs_map=buff_map, active_cast=cast,
        location=cur_loc_brief, sub_location=cur_sub_brief,
    )
    if stealth_flags_sc.get('zone_silence'):
        _sil_fading = any(
            save_store.buff_effect_id(z, 'zone') == 'silence' and _safe_int(z.get('turns'), 0) == 1
            for z in active_zones_here
        )
        _sil_urg = '，且隔音余效将散、随时可能漏声，此刻压迫与紧迫感陡增' if _sil_fading else ''
        notes.append(f'【房间静默隔音屏障生效中】室内细碎喘息、衣料摩擦与低声调情被无形吸音层吞没，门外难以听清声响{_sil_urg}（自然化作放胆贴近的暗涌氛围，禁提屏障或机制词）。')
    if stealth_flags_sc.get('host_blindspot') or stealth_flags_sc.get('blindspot_levels'):
        _bs_fading = any(
            save_store.buff_effect_id(b, 'host') == 'blindspot' and _safe_int(b.get('turns'), 0) == 1
            for b in host_buffs
        )
        _bs_urg = '（遮掩将散，需防随时回眸撞破）' if _bs_fading else ''
        if priv_now in ('open_public', 'semi_open', 'thin_wall') or len(cast) >= 2:
            notes.append(f'【视线死角暗流掩护】桌下、灯影与人群交错间天然替你遮住极隐秘的贴近与小动作，旁人视线易被错开而她却清晰感知每寸逾矩{_bs_urg}（自然描写刺激偷欢张力，禁提规则词）。')


    def _compile_heroine_line(name, *, remote=False):
        stats = panel_map.get(name, {})
        if not stats:
            return ''
        aff = _int_stat(stats.get('好感', '0'), 0)
        shame = _int_stat(stats.get('羞耻', '100'), 100)
        dep = _int_stat(stats.get('堕落', '0'), 0)
        desire = _int_stat(stats.get('欲望', '0'), 0)
        orgasm = _int_stat(stats.get('高潮', '0'), 0)
        npc_st = _int_stat(stats.get('体力', '100'), 100)
        passive = stats.get('被动', 'Lv.0')
        lv_m = re.search(r'Lv\.(\d+)', passive)
        lv_num = int(lv_m.group(1)) if lv_m else 0

        core_parts = ['体力不足' if npc_st < 35 else '体力尚可']
        mind_slot = mind_map.get(name) or {}
        aff_trend = int(mind_slot.get('aff_delta_last') or 0)
        resentment = int(mind_slot.get('resentment') or 0)
        shift_kind = str(mind_slot.get('last_shift_kind') or '').strip()
        if not remote and (shift_kind or aff_trend or resentment):
            _shift_zh_map = {
                'coy_fluster': '嘴硬动摇',
                'coy_fluctuation': '嘴硬动摇',
                'true_friction': '真实摩擦',
                'warm_gain': '温和转暖',
                'warm_shift': '温和转暖',
                'repair': '关系缓和',
            }
            _rel_qual = []
            if aff_trend >= 3:
                _rel_qual.append('近期关系明显升温')
            elif aff_trend > 0:
                _rel_qual.append('近期关系略有转暖')
            elif aff_trend <= -3:
                _rel_qual.append('近期关系明显受损')
            elif aff_trend < 0:
                _rel_qual.append('近期关系略生摩擦')
            if resentment >= 55:
                _rel_qual.append('积怨甚深难消')
            elif resentment >= 30:
                _rel_qual.append('积怨未消')
            elif resentment >= 10:
                _mild_res_map = {
                    '沈知韫': '略存芥蒂（微带上位审视与矜持别扭）',
                    '苏婉青': '略存芥蒂（客套间微露躲闪）',
                    '徐念薇': '略存芥蒂（眼底带着未散的清冷防备）',
                }
                _rel_qual.append(_mild_res_map.get(name, '略存芥蒂'))
            elif resentment > 0:
                _rel_qual.append('略存芥蒂')
            _sk_lbl = _shift_zh_map.get(shift_kind, '')
            if _sk_lbl:
                _rel_qual.append(f'互动基调偏{_sk_lbl}')
            if _rel_qual:
                core_parts.append('，'.join(_rel_qual))
        if not remote and (resentment >= 30 or (shift_kind == 'true_friction' and aff_trend < 0)):
            _in_intl_res_sc = bool(intl.get('scene_active'))
            _zlv_res_sc = ic.collect_sensual_zone_level(state, location=cur_loc_brief, sub_location=cur_sub_brief) if hasattr(ic, 'collect_sensual_zone_level') else 0
            _al_res_sc, _ = ic.collect_passive_aura_map(state, active_cast=[name], location=cur_loc_brief, sub_location=cur_sub_brief) if hasattr(ic, 'collect_passive_aura_map') else ({}, {})
            _sens_res_sc = ic._sensual_buff_level(buff_map.get(name, []), aroma_active=_al_res_sc.get(name, 0), zone_level=_zlv_res_sc) >= 2 if hasattr(ic, '_sensual_buff_level') else False
            _taboo_contrast_sc = bool(_in_intl_res_sc or _sens_res_sc or dep >= 45 or (dep >= 15 and priv_now != 'open_public'))
            if resentment >= 55:
                if _taboo_contrast_sc:
                    _deep_res_line = {
                        '沈知韫': '【羞愤抗拒×躯体失守】她心底积怨甚深、嘴上仍端着冷艳董事长与生母的刺骨寒意与责骂，但在私密贴近、催情余韵或把柄压迫下，发烫发软的熟美身躯与怕穿帮的顾虑却不断拖住她的理智，宜写出强烈屈辱拉扯与失控反差',
                        '苏婉青': '【羞愤抗拒×躯体失守】她心头委屈戒备极重、咬唇紧守大嫂分寸不肯松口示爱，可私密贴近与情潮催化下软绵身段与轻颤呼吸已先一步背叛理智，宜写出泪意推拒与无力承接的背德张力',
                        '徐念薇': '【羞愤抗拒×躯体失守】她黑眸冷刺满怀自厌与防备、言辞锋利疏离，却在逼近压迫或感官燥热中压不住冷白躯体的细密战栗与微红眼尾，宜写出清醒冷拒与生理失守的锋利反差',
                    }.get(name, '【羞愤抗拒×躯体失守】她心底积怨甚深、言语冷硬推拒，但在私密贴近与情潮压迫下躯体反应却难以自控，宜写出强烈背德反差')
                else:
                    _deep_res_line = {
                        '沈知韫': '先前摩擦令她积怨甚深，此刻以董事长与生母的冷峻威严筑起高墙、神色疏离审视；言辞带着压怒与防备，需凭强势博弈、把柄拿捏、催情试探或耐心周旋破局',
                        '苏婉青': '先前摩擦令她心存委屈与戒备，此刻紧守大嫂礼数刻意拉开距离、神色局促躲闪；若继续逼近易激出羞慌抗拒，顺着安抚或趁隙试探皆有不同张力',
                        '徐念薇': '先前摩擦令她拉回冰冷抽离的洁癖防线、字句带刺防备；表面冷静拒人千里，实则对你的举动高度警觉',
                    }.get(name, '先前摩擦令她防备较深、神色冷峻疏离，对突兀靠近会显出明显抵触与警觉')
                core_parts.append(_deep_res_line)
            elif resentment >= 30:
                if _taboo_contrast_sc:
                    _betray_line = {
                        '沈知韫': '【带怨沉沦·躯体叛变】她心底记仇冷硬绝不示爱讨好，却在私密贴近压迫或催情燥热下难以抑制高挑身躯先一步发烫泛潮，须写出冷艳上位者嘴硬压怒与躯体背叛的屈辱背德反差',
                        '苏婉青': '【带怨沉沦·躯体叛变】她心头委屈戒备绝不轻易交心，偏偏软糯身段一经近身试探便抢先发软泛潮，须写出咬唇记仇与止不住轻颤失守的羞耻反差',
                        '徐念薇': '【带怨沉沦·躯体叛变】她黑眸清醒冷刺满心自厌，然而冷白敏感躯体仍会背叛理智泛起灼红战栗，须写出嘴上冷斥与身下失控的锋利背德反差',
                    }.get(name, '【带怨沉沦·躯体叛变】她心底仍存裂痕绝不示爱讨好，私密贴近时躯体却先于理智发烫失守')
                    core_parts.append(_betray_line)
                else:
                    _rift_line = {
                        '沈知韫': '先前摩擦余波未散，她正以董事长与生母的冷峻姿态收紧分寸、言辞带着审视与防备',
                        '苏婉青': '先前摩擦令她心存委屈、下意识借婚戒与大嫂礼数拉远距离，眼神略带躲闪防备',
                        '徐念薇': '先前摩擦令她眼神清醒带刺、刻意把你挡在安全距离外，警惕着下一步试探',
                    }.get(name, '先前摩擦令她保持防备与距离感，对继续试探会有所抵触')
                    core_parts.append(_rift_line)
            else:
                core_parts.append('近期略有摩擦，她心防微紧、言行留着几分审视与克制')
        _ms_sc_slot = (((state or {}).get('micro_states') or {}).get(name) or {}) if isinstance((state or {}).get('micro_states'), dict) else {}
        _cd_sc_now = bool(_ms_sc_slot.get('confusion_debt')) or (shift_kind == 'coy_fluster')
        _rec_sc_now = max(0, _safe_int(mind_slot.get('recover_left'), 0))
        if not remote:
            if _cd_sc_now and resentment < 30:
                _cd_line = {
                    '沈知韫': '【认知失调余震】方才那点逾矩动摇让她正忙着在心里搜刮体面借口自圆其说，表面越端着镇定、被你趁势点破或贴近时越易耳根泛红失语',
                    '苏婉青': '【认知失调余震】方才半推半就的羞窘还烧在心口，她一边拿大嫂礼数搪塞自己、一边心虚发软，此刻步步紧逼极易令她呼吸紊乱松口',
                    '徐念薇': '【认知失调余震】方才那一瞬理智与躯体的背离令她心绪微乱，强撑清冷解释反倒显得欲盖弥彰，趁热试探最易击中她清醒防线的裂缝',
                }.get(name, '【认知失调余震】她正忙着替方才的失态找体面借口，此时顺势试探极易戳破嘴硬')
                core_parts.append(_cd_line)
            if _rec_sc_now > 0 and resentment < 55:
                _rec_line = {
                    '沈知韫': '【脆弱修复窗】先前摩擦刺痛了她的体面防线，冷硬外表下却暗暗留意你是否肯低头示软，真诚安抚与温和拉近此刻事半功倍',
                    '苏婉青': '【脆弱修复窗】眼底尚留被刺痛后的委屈软意，虽未主动靠近却在偷偷看你神色，放轻语气哄劝极易撬开她心头的委屈缝隙',
                    '徐念薇': '【脆弱修复窗】先前芥蒂令她更警惕被轻慢，但只要你退半步给足尊重与耐性，她冷硬的冰壳下便会先露出一线松动',
                }.get(name, '【脆弱修复窗】她刚经情绪受挫仍存一丝脆弱，真诚轻哄与体贴安抚此刻极易奏效')
                core_parts.append(_rec_line)

        char_buffs = buff_map.get(name, [])
        adr_turns, adr_slot = _safe_slot_turns(intl.get('adrenaline_window'), name)
        adr_src = str((adr_slot or {}).get('source') or '')
        pm_turns, _pm_slot = _safe_slot_turns(intl.get('public_mask'), name)
        ac_sh_map = intl.get('acute_shame') if isinstance(intl.get('acute_shame'), dict) else {}
        ac_sh_val = max(0, min(100, _safe_int(ac_sh_map.get(name), 0)))
        ag_turns_sc, ag_slot = _safe_slot_turns(intl.get('afterglow_window'), name)
        ag_satiated_sc = bool(ag_turns_sc > 0 and (ag_slot or {}).get('fluid_relief_grace'))
        tipsy_map_sc = intl.get('tipsy_turns') if isinstance(intl.get('tipsy_turns'), dict) else {}
        tipsy_t_sc = max(0, _safe_int(tipsy_map_sc.get(name), 0))
        heavy_drunk_sc = ic.is_heavy_drunk(
            {'intimate': intl, 'panels': {name: {'体力': npc_st}}, 'buffs': {'actors': {name: char_buffs}}},
            name,
            cur_sta=npc_st,
            actor_buffs=char_buffs,
            tipsy_turns=tipsy_t_sc,
        ) if tipsy_t_sc > 0 else False
        wd_turns_sc, _wd_slot_sc = _safe_slot_turns(intl.get('withdrawal_tracker'), name)
        mast_map_sc = mech.get('masturbation_trace') if isinstance(mech.get('masturbation_trace'), dict) else {}
        mast_t_sc = max(0, _safe_int(mast_map_sc.get(name), 0))
        ctrs_sc = (state or {}).get('counters') if isinstance((state or {}).get('counters'), dict) else {}
        unrelieved_sc = max(0, _safe_int(ctrs_sc.get(f'空耗_连续未纾解_{name}'), 0))

        # Full-lifecycle qualitative relationship × depravity flavor anchor (covers early glass wall, mid/late & intimate)
        glass_wall_suppressed = bool(
            remote or intl.get('scene_active') or ag_turns_sc > 0 or wd_turns_sc > 0 or ac_sh_val >= 45 or desire >= 50
        )
        host_biz_sc = _int_stat((panel_map.get('系统宿主') or {}).get('商业嗅觉', '0'), 0)
        if not remote:
            if not glass_wall_suppressed and is_in_early_glass_wall(name, stats):
                if name == '沈知韫':
                    if host_biz_sc >= 30:
                        core_parts.append('维持十二年习惯的客套体面与母子情感距离（善意冷落·玻璃墙），虽已开始正视其处事眼界，私下仍不轻易卸防吐露脆弱')
                    else:
                        core_parts.append('维持十二年习惯的客套体面与事务化关怀（善意冷落·玻璃墙），视志北为无需操心的后辈局外人，不主动吐露压力或平级谈公事')
                elif name == '苏婉青':
                    core_parts.append('谨守大嫂礼数与客套周到，骨子里仍存试探防备，不主动托付私事或交底')
                elif name == '徐念薇':
                    core_parts.append('保持干净清冷的疏离距离，视作同住屋檐下少交集的弟弟，绝不无铺垫脸红或交底')
            elif aff < 45 and (dep >= 20 or shame < 55):
                # Q2 低好感×高堕落：屈辱/怨恨沉沦（肉体背叛理智，但绝不交心）
                _q2_map = {
                    '沈知韫': '躯体在压迫下屡屡失守发软，心底却积着冰冷屈辱与戒心——绝不交心托权，事后迅速端回冷硬体面外壳',
                    '苏婉青': '身子背叛理智沉溺快感，眼底却藏着委屈自厌与防备，绝不肯交出真实退路与底牌',
                    '徐念薇': '冷白躯体躲不开滚烫反应，黑眸却愈发清醒冰冷带刺，自厌且防备着你的每一次靠近',
                }
                if name in _q2_map:
                    core_parts.append(_q2_map[name])
            elif aff >= 65 and (dep >= 20 or shame < 50):
                # Q4 高好感×高堕落：深渊共犯/偏执独占（终局背德风味分化）
                if name == '沈知韫':
                    tail = '；私下愿向你倾斜隐秘底牌与权柄，不再只把你当作需要庇护的晚辈' if aff >= 85 else ''
                    core_parts.append('母子高墙已碎为滚烫的病态母性独占与深层托付——人前依旧滴水不漏端庄威严，私下既沉溺你的掌控又不准你干干净净抽身' + tail)
                elif name == '苏婉青':
                    tail = '；已向你交底托付退路，人前戴戒敷衍承邺、私下甘愿反水掩护并主动贪欢迎合' if (su_unlocked and aff >= 85) else ''
                    core_parts.append('已彻底倒向小叔子成为背叛冷婚的亲密共犯，私下对你的掠夺与珍视既羞耻又上瘾' + tail)
                elif name == '徐念薇':
                    tail = '；越清醒越偏执独占，绝不容你把这份荒唐当随手消遣' if aff >= 85 else ''
                    core_parts.append('看透荒唐仍甘愿与你同坠泥潭——眼尾带红却依旧孤高带刺，清醒着将体温与隐秘依恋都押在你身上' + tail)
            elif aff >= 65:
                # Q3 高好感×低堕落：深情禁欲拉扯（伦理与偏心激烈对撞）
                _q3_map = {
                    '沈知韫': '对志北已生深沉隐秘的偏心与分量正视，偏偏越是在意，母子血缘伦理墙压得越窒息，越界时更易露出舍不得真推伤你的无措裂纹',
                    '苏婉青': '心底已悄悄向小叔子倾斜、贪恋你的体贴与注视，却被无名指婚戒与大嫂名分勒得发紧，嘴上越客套、偷情心虚与纵容越藏不住',
                    '徐念薇': '已将你视作老宅里唯一真正看懂自己的人，清冷外壳下藏着笨拙别扭的在意与偏心，唯独对姐弟名分的清醒自知仍死死绷着最后一线',
                }
                if name in _q3_map:
                    core_parts.append(_q3_map[name])
            elif not glass_wall_suppressed:
                # 过渡中段（已微松动但尚未进入深水区）
                _mid_map = {
                    '沈知韫': '客套外壳略有松动，偶有审视停顿但仍死守母职体面距离，不轻易卸防',
                    '苏婉青': '客套下微生松动与试探好感，但仍被婚戒与大房名分束缚',
                    '徐念薇': '察觉他并非表面那般顺从，维持克制观望与淡然分寸',
                }
                if name in _mid_map:
                    core_parts.append(_mid_map[name])
            elif aff < 45:
                core_parts.append('心底仍存疏离戒备，亲密逼近易激起冷拒或事后抽离')
            else:
                core_parts.append('对你的距离感已有所松动，但心防与身份顾忌仍在摇摆试探')
            # 兑现全局执行法典：高好感(≥75)且低芥蒂时对主角细微伪装/情绪紧绷极为敏锐
            if aff >= 75 and resentment < 30:
                core_parts.append('对你的细微停顿、声线异样与情绪伪装极为敏锐，私下独处时对贴近或轻声唤名纵容度显著提高')
        ctrl_map_sc = intl.get('control') if isinstance(intl.get('control'), dict) else {}
        ctrl_val = int(ctrl_map_sc.get(name, save_store.DEFAULT_HEROINE_CONTROL.get(name, -30)))
        phys_pre_sc = ((state or {}).get('physiology') or {}).get(name) or {}
        is_preg_sc = bool(phys_pre_sc.get('pregnancy_stage') == 'confirmed' or phys_pre_sc.get('cycle_phase') == '孕期停经')
        phys_masked_sc = bool(
            isinstance(phys_pre_sc, dict)
            and 'cycle_phase' in phys_pre_sc
            and not str(phys_pre_sc.get('cycle_phase') or '').strip()
        )
        cur_day_sc = int(((((state or {}).get('progression') or {}).get('runtime') or {}).get('clock') or {}).get('day') or (((state or {}).get('runtime') or {}).get('clock') or {}).get('day') or 1)
        h_phase_sc = ''
        if not is_preg_sc and not phys_masked_sc:
            h_phase_sc = str(phys_pre_sc.get('hormone_phase') or '')
            if not h_phase_sc and hasattr(ic, 'determine_cycle_detail'):
                h_phase_sc = str(ic.determine_cycle_detail(name, cur_day_sc).get('hormone_phase') or '')
        tension_prof = {}
        if not remote:
            tier_map_sc = {'L1': 1, 'L2': 2, 'L3': 3}
            sensual_zone_lv_sc = max(
                (
                    tier_map_sc.get(str(z.get('tier') or 'L1').strip().upper(), 1)
                    for z in active_zones_here
                    if save_store.buff_effect_id(z, 'zone') == 'sensory'
                ),
                default=0,
            )
            has_sens_sc = ic._sensual_buff_level(
                char_buffs,
                aroma_active=passive_aura_lv_map.get(name, 0),
                zone_level=sensual_zone_lv_sc,
            ) >= 1
            _h_skills_tp_sc = set(mech.get('host_skills') or [])
            for _sk_tp in ((state or {}).get('host_skills') or []):
                if isinstance(_sk_tp, dict) and _sk_tp.get('unlocked') and _sk_tp.get('id'):
                    _h_skills_tp_sc.add(str(_sk_tp['id']))
                elif isinstance(_sk_tp, str) and _sk_tp:
                    _h_skills_tp_sc.add(_sk_tp)
            tension_prof = ic.compute_tension_profile(
                name,
                cur_aff=aff,
                cur_shame=shame,
                cur_des=desire,
                cur_dep=dep,
                cur_passive=lv_num,
                cur_sta=npc_st,
                privacy=priv_now,
                has_buff=has_sens_sc,
                resentment=resentment,
                public_mask_active=(pm_turns > 0),
                adrenaline_active=(adr_turns > 0),
                control=ctrl_val,
                acute_shame=ac_sh_val,
                tipsy_active=(tipsy_t_sc > 0),
                heavy_drunk=heavy_drunk_sc,
                withdrawal_active=(wd_turns_sc > 0),
                hormone_phase=h_phase_sc,
                has_social_insight=('social_insight' in _h_skills_tp_sc),
            )
            # 激活 SES/SIS 双控制张力象限，直接转化为前台演播指引（不泄数值、不与 true_friction 重复）
            q_label = str(tension_prof.get('quadrant') or '')
            if q_label == 'coy_tension':
                core_parts.append('心口拉扯剧烈：嘴上与礼数仍在抵抗，呼吸与体温却已显松动（宜写出欲拒还迎的隐秘破绽）')
            elif q_label == 'yielding':
                core_parts.append('防御明显松弛、情意与感官同步敞开，对私密贴近试探易顺势承接或暗自迎合')
            elif q_label == 'true_reject' and not (shift_kind == 'true_friction' and (aff_trend < 0 or resentment >= 30)):
                core_parts.append('防线稳固且缺乏情动底座，突兀越界将招致明确划界或冷拒')
            if int(tension_prof.get('tension') or 0) >= 65 and q_label in ('coy_tension', 'yielding'):
                core_parts.append('【高张力临界拉锯】趋近渴望与体面压抑同时拉满，眼神交锋、吞咽声与半寸距离都带着随时失控的绷紧张力')
            # 关系主导格局五段三女主定性锚（仅进入动态 Zone 2，0 静态字数占用、零数字零后台词）
            eff_ctrl_sc = int(tension_prof.get('effective_control', ctrl_val))
            if eff_ctrl_sc <= -45:
                _ctrl_tier_line = {
                    '沈知韫': '主导格局：她稳居上位，以生母与董事长之威居高临下审视定调，话语与距离皆由她拿捏',
                    '苏婉青': '主导格局：她端庄持重稳守大嫂位阶，借主客礼数与分寸感牢牢画清界线',
                    '徐念薇': '主导格局：她以清冷疏离姿态居高俯视，语气与进退节奏完全握在自己手心',
                }.get(name, '主导格局：她稳占上位，言谈与节奏皆由她定调')
            elif eff_ctrl_sc <= -16:
                _ctrl_tier_line = {
                    '沈知韫': '主导格局：她仍略占上风试图以长辈和掌舵人姿态稳住话头，但面对你的紧逼已显出细微失势松口',
                    '苏婉青': '主导格局：她表面仍维持大嫂分寸试图控住节奏，眼底却已藏不住被你步步试探牵动的慌乱',
                    '徐念薇': '主导格局：她仍端着二姐的冷淡骄傲抢占话语权，却已开始被你的从容气势暗自牵制',
                }.get(name, '主导格局：她略占主导，仍在试图稳住对话与距离节奏')
            elif eff_ctrl_sc <= 15:
                _ctrl_tier_line = '主导格局：势均力敌的危险拉锯——双方眼神与呼吸针锋相对，谁都不肯先退半步，主导权在唇齿试探与贴近间随时可能易手'
            elif eff_ctrl_sc <= 44:
                _ctrl_tier_line = {
                    '沈知韫': '主导格局：你已渐占上风，昔日从容掌局的董事长生母正察觉节奏被你反客为主接管，强压惊悸却越来越难硬声打断你',
                    '苏婉青': '主导格局：你已渐占上风，她呼吸微乱、不自觉垂眸看你神色，进退间已本能顺从你的试探与安排',
                    '徐念薇': '主导格局：你已渐占上风，她咬唇想用冷脸夺回主动，肩线与视线却总在你逼近时先一步露怯退让',
                }.get(name, '主导格局：你渐占上风，她的呼吸与应对节奏正一步步被你接管')
            else:
                _ctrl_tier_line = {
                    '沈知韫': '主导格局：你已彻底主导节奏——昔日高高在上的冷艳董事长生母在你面前反客为主受制于人，强端威仪下藏着难以自抑的仰望与隐秘迎合',
                    '苏婉青': '主导格局：你已彻底主导节奏——她卸下端庄外壳显出柔顺依附的臣服感，呼吸与身姿皆随你俯身定调而颤动承接',
                    '徐念薇': '主导格局：你已彻底主导节奏——孤傲二姐的防线被完全拿捏，在清醒羞耻与被迫低眉顺从的剧烈反差中无处可逃',
                }.get(name, '主导格局：你已彻底主导节奏，她呈现出明显的失势与受控臣服姿态')
            if priv_now in ('open_public', 'semi_open') and ctrl_val >= 16 and eff_ctrl_sc < 16:
                _ctrl_tier_line += '（私下节奏早已偏向于你，此刻身处人前只得竭力端回体面上位面具，台面威仪与暗里受制形成强烈偷情反差）'
            core_parts.append(_ctrl_tier_line)
            # 长期羞耻五段三女主定性锚（仅进入动态 Zone 2，0 静态字数占用、零数字泄露）
            if shame >= 90:
                _shame_tier_line = {
                    '沈知韫': '长期羞耻防线：血缘母职体面高墙森严，越界试探立时骤冷惊悸',
                    '苏婉青': '长期羞耻防线：大嫂名分与婚戒防线紧绷，越界易耳热慌乱退避',
                    '徐念薇': '长期羞耻防线：精神洁癖与姐弟界线分明，冷眼审视绝不容冒犯',
                }.get(name, '长期羞耻防线：体面与伦理高墙森严，突兀越界立时骤冷退避')
            elif shame > 70:
                _shame_tier_line = '长期羞耻防线：端庄矜持尚在死撑，言语撩拨或近距试探已能激起耳尖泛红、呼吸微滞等细微破绽'
            elif shame >= 40:
                _shame_tier_line = '长期羞耻防线：伦理面皮已明显松动，面对私密试探虽仍嘴硬顾忌体面，却愈发难以彻底板起脸回绝'
            elif shame >= 16:
                if aff < 45:
                    _shame_tier_line = '长期羞耻防线：长期心防已十分薄弱，但缺乏真心托付，对亲密接触渐趋麻木冷硬、事后抽离自厌'
                else:
                    _shame_tier_line = '长期羞耻防线：长期心防已十分薄弱，私下独处对露骨要求与贴近已显自然纵容'
            else:
                _shame_tier_line = '长期羞耻防线：常规私密接触已几乎不生长期羞耻阻力，唯有公开视线、隔墙掩护或意外反差才会重新点燃灼热羞意'
            core_parts.append(_shame_tier_line)
            if adr_turns > 0:
                if adr_src in ('vigilance_close_call', 'stealth_thrill'):
                    core_parts.append('先前压力仍有余波：方才险险擦肩避过查岗或隔墙窥探，心跳仍擂鼓未平、掌心潮热，越怕被发现躯体反而越敏锐发软（激发转移余波）')
                elif adr_src == 'biz_clash':
                    _biz_adr_map = {
                        '沈知韫': '先前压力仍有余波（商战交锋）：方才权柄博弈激起的亢奋尚未平复，冷艳外壳下心跳偏快、面对近距试探极易把压迫错位成躁热悸动',
                        '苏婉青': '先前压力仍有余波（商战交锋）：紧绷神经刚松半寸，心跳仍快得发慌，面对沉稳逼近极易在紧张余波里发软依附',
                        '徐念薇': '先前压力仍有余波（商战交锋）：冷眼应对锋芒后的余悸未退，指尖微紧发烫，心跳错位成难按的敏锐躁意',
                    }
                    core_parts.append(_biz_adr_map.get(name, '先前压力仍有余波，来源为商战交锋'))
                elif adr_src == 'erotic_accident':
                    _ero_adr_map = {
                        '沈知韫': '先前压力仍有余波（突发香艳意外）：方才措手不及的贴身惊魂令她耳热心悸，越想迅速端回董事长仪态、呼吸破绽越显眼',
                        '苏婉青': '先前压力仍有余波（突发香艳意外）：突如其来的近距碰触烧热了耳根与颈侧，心口砰砰乱跳、防线在慌乱中松了半截',
                        '徐念薇': '先前压力仍有余波（突发香艳意外）：突袭般的肢体反差打乱了她的冷静节奏，锁骨发烫、视线越躲避越暴露慌乱',
                    }
                    core_parts.append(_ero_adr_map.get(name, '先前压力仍有余波，来源为突发香艳意外'))
                else:
                    core_parts.append('先前压力仍有余波，来源为'+save_store.ADRENALINE_SOURCE_LABELS.get(adr_src,'高压事件'))
            if ac_sh_val >= save_store.ACUTE_SHAME_ACTIVE:
                if dep >= 60 and aff >= 45:
                    core_parts.append('此刻瞬时羞耻潮涌，非但未逼退理智，反而在禁忌、体面与刺激的剧烈对冲里燃起滚烫的背德反差快感')
                elif dep >= 30 and aff >= 45:
                    core_parts.append('此刻羞耻与自厌感强烈翻涌，却在呼吸发烫间夹杂一丝压不住的隐秘背德躁热')
                else:
                    core_parts.append('此刻羞耻与自厌感强烈翻涌')
            if ag_turns_sc > 0:
                _ag_cnt_sc = max(1, _safe_int((ag_slot or {}).get('orgasm_count'), 1))
                if _ag_cnt_sc >= 2:
                    _ag_multi_map = {
                        '沈知韫': '方才连潮失守后的滚烫余温仍裹着全身，平日冷严的她眼尾湿红、指尖轻颤发软，温柔怀抱或轻声安抚极易融化最后一层硬壳',
                        '苏婉青': '接连绝顶后的酥软余韵令她浑身绵软发烫、呼吸甜哑细碎，本能想蜷进温热怀里缓气，又极怕再被一触即溃',
                        '徐念薇': '接连失守后的滚烫潮热仍未退散，清冷黑眸蒙着水雾微颤，强撑清醒却连肩颈都透出脆弱酥软',
                    }
                    core_parts.append(_ag_multi_map.get(name, '方才连潮失守余温未散，躯体酥软高敏、极易被温柔安抚融化或再度失守'))
                else:
                    core_parts.append('方才越界余温未散、呼吸尚轻，身体仍留着失控潮热与伦理回神余悸' + ('（刚经历绝顶释放，余韵酥软），温柔拥抱与细声安抚最易令她卸防依恋' if ag_satiated_sc else ''))
            if tipsy_t_sc > 0:
                if heavy_drunk_sc:
                    core_parts.append('此刻酒意过重、神志发沉微倦，只宜稳妥照料醒酒歇息，严禁借醉强迫或越界失格')
                else:
                    _tipsy_mild_map = {
                        '沈知韫': '轻度微醺带酒意：冷艳端庄的紧绷感悄然松懈，唇色泛润、嘴上仍硬撑礼数却在近距低语间明显慢了半拍防备',
                        '苏婉青': '轻度微醺带酒意：酒香熏红耳根与锁骨，声线变软变慢、大嫂礼数与分寸感在朦胧暖意里悄然软化',
                        '徐念薇': '轻度微醺带酒意：清冷理智蒙上薄薄热雾，话比平日更直白带刺却藏不住发烫的呼吸与卸防执拗',
                    }
                    core_parts.append(_tipsy_mild_map.get(name, '轻度微醺带酒意，克制力与判断防线有所松动'))
            if wd_turns_sc > 0:
                _wd_src_sc = str((_wd_slot_sc or {}).get('source') or '')
                _wd_by = '门外动静' if _wd_src_sc == 'knock' else '来电'
                core_parts.append(f'方才情动骤然被打断（{_wd_by}），表面强压仪态回神，心口与皮肤仍留着悬而未落的窘迫燥意，顺势低声接续极易引燃更烈的反差悸动')
            if pm_turns > 0 and priv_now != 'locked_private':
                _pm_flavor_map = {
                    '沈知韫': '身处公开视线内，越是下意识理平西装领口、握杯指节发白端出沈董仪态，暗地里越忌惮方才的越界破绽被旁人撞破，桌下或错身暗触最易击穿她表里割裂的神经',
                    '苏婉青': '身处公开视线内，越是摩挲婚戒强端端庄笑意应酬，暗地里越心虚发软、忌惮方才的私密破绽露馅，旁人视线盲区的一句低语或轻触便足以让她耳根骤烫',
                    '徐念薇': '身处公开视线内，越是垂眼装作冷淡清高与你划清距离，耳后与锁骨却暗藏未退热意，暗处轻碰最易激起表面无波、指尖暗颤的偷情反差',
                }
                core_parts.append(_pm_flavor_map.get(name, '身处公开视线内，越是竭力端出体面礼数，暗地里越忌惮方才的越界破绽被旁人撞破'))
            if mast_t_sc > 0:
                _mast_flavor_map = {
                    '沈知韫': '私下暗自纾解后的心虚余韵尚未散尽：强端董事长威仪却双腿微虚、目光偶有躲闪，极怕被人察觉失态（知情守卫：除非主角曾亲眼撞破或经监控目睹，否则志北不知情、不得凭空直破，仅自然呈现她自身的局促破绽与更易被试探击溃的羞意）',
                    '苏婉青': '私下暗自纾解后的羞热余韵未散：耳根发烫、落座时下意识并紧双腿，心虚中又藏着未曾真正餍足的隐秘空虚（知情守卫：未亲眼撞破或经监控目睹前主角不知情、不得凭空点破，仅呈现她易红脸失措的破绽）',
                    '徐念薇': '私下暗自纾解后的自厌与余韵仍在皮肤下发烫：清冷眼神微闪躲避对视、指尖发紧极度羞恼，面对若有似无的靠近防线极易动摇（知情守卫：未亲眼撞破或经监控目睹前主角不知情、不得凭空点破）',
                }
                core_parts.append(_mast_flavor_map.get(name, '私下纾解后的心虚余韵未散（未撞破前主角不知情，仅呈其自身局促破绽）'))
            if unrelieved_sc >= 1 and npc_st > 15 and not ag_satiated_sc and not intl.get('scene_active'):
                core_parts.append('先前积蓄的情潮悬而未决，呼吸微浅、皮肤底层残留隐秘燥动，稍加撩拨便易再度泛起热意')
            _dir_obj_sc = (state or {}).get('director') if isinstance((state or {}).get('director'), dict) else {}
            _dir_seeds_sc = _dir_obj_sc.get('pending_seeds') or ()
            _ks_ret_code = {'沈知韫': 'SEED_KS_RETURN_SHEN', '苏婉青': 'SEED_KS_RETURN_SU', '徐念薇': 'SEED_KS_RETURN_XU'}.get(name, '')
            _ks_ret_seed = ((_dir_obj_sc.get('keepsake_return_seeds') or {}).get(name) if isinstance(_dir_obj_sc.get('keepsake_return_seeds'), dict) else None) or next(
                (s for s in _dir_seeds_sc if isinstance(s, dict) and str(s.get('seed_id') or '') == _ks_ret_code),
                None,
            )
            if _ks_ret_seed:
                core_parts.append(f"【失物悄然归位悬念】{_ks_ret_seed.get('summary', '曾不见的贴身衣物悄然回到原处，令她心底惊惶心虚又无从质问')}（她暗自惊疑打量你的神色，除非你主动挑破否则只能强装无事）")
            _spy_ev_sc = (mech.get('spycam_evidence') or {}).get(name) if isinstance(mech.get('spycam_evidence'), dict) else None
            if isinstance(_spy_ev_sc, dict) and not _spy_ev_sc.get('used') and (name in room_now):
                _spy_med_sc = '私密录音' if str(_spy_ev_sc.get('channel') or '') == 'audio' else '私密画面'
                core_parts.append(f'【暗镜留证在握】你手机里暗存着此前暗镜录下她私下失态的{_spy_med_sc}实锤（她此刻毫不知情；除非你主动亮出播放，否则严禁她凭空察觉，一旦当面出示必将彻底击穿体面）')

        flags = []
        if not remote and lv_num >= 1:
            flags.append('心声仅玩家可见，志北不能据此问话，选项和共同记忆只引用可见事实')

        live_char_buffs = [b for b in (char_buffs or ()) if not b.get('spent')]
        if live_char_buffs:
            _tier_qual_sc = {'L1': '轻度', 'L2': '进阶', 'L3': '强效'}
            b_parts = []
            for b in live_char_buffs:
                is_fl_b = save_store.is_fluid_lock(b)
                b_turns_sc = _safe_int(b.get('turns'), 0)
                if is_fl_b:
                    fl_t_b = b_turns_sc
                    if ag_satiated_sc:
                        eff_txt = '绝顶余温暂缓中，体内温热满胀暂不迫燥'
                    elif fl_t_b >= 17:
                        eff_txt = '深处刚承接滚烫满胀余液，腿心湿暖微坠、步履间生怕渗漏，一触即燃'
                    elif fl_t_b >= 9:
                        eff_txt = '体内尚留湿热余液与隐秘潮意，稍加撩拨便极易再度失守'
                    else:
                        eff_txt = '深处仍残留淡薄湿腻余痕，提醒着先前的越界印记'
                    if (not ag_satiated_sc) and priv_now in ('open_public', 'semi_open', 'thin_wall'):
                        eff_txt += '（身处外人或半公开视线内，越发忌惮起身走动渗漏失态）'
                    b_parts.append(f"{b['name']}[{save_store.BUFF_DOMAIN_LABELS.get(b.get('domain', ''), '状态')}]（{eff_txt}）")
                else:
                    eff_txt = _strip_buff_math_jargon(b.get('effect', '')) or b.get('effect', '')
                    _tq = _tier_qual_sc.get(str(b.get('tier') or 'L1').upper(), '')
                    _fade_tag = '·将散' if b_turns_sc == 1 else ''
                    if b.get('covert_source'):
                        if b.get('domain') == 'sensual':
                            eff_txt += '；她尚不知情，突如其来的身软发烫令她暗生惊疑'
                        else:
                            eff_txt += '；她尚不知情，只觉气息与状态悄然生变'
                    if b_turns_sc == 1:
                        eff_txt += '（余效将散，宜趁此刻推高张力或承接退潮转折）'
                    _b_pfx = f'{_tq}{_fade_tag}·' if (_tq or _fade_tag) else ''
                    b_parts.append(f"{b['name']}[{save_store.BUFF_DOMAIN_LABELS.get(b.get('domain', ''), '状态')}]（{_b_pfx}{eff_txt}）")
            flags.append('生效持久化状态：' + '、'.join(b_parts))
        if remote:
            rem_obs = []
            if desire >= 60 or unrelieved_sc >= 1:
                rem_obs.append('独处中呼吸微沉、双腿似有躁热难安')
            if _safe_int((intl.get('wetness') or {}).get(name), 0) >= 55:
                rem_obs.append('腿心与私处显见湿热未退')
            if mast_t_sc > 0:
                rem_obs.append('刚经历私下纾解，耳根潮红且带着未散的心虚余韵')
            if any(isinstance(b, dict) and b.get('modifier') == 'remote_vibe' and _safe_int(b.get('turns'), 0) > 0 for b in live_char_buffs):
                rem_obs.append('贴身暗藏震颤正令她细微夹腿轻颤、强忍失声')
            if _safe_int((intl.get('tipsy_turns') or {}).get(name), 0) > 0:
                rem_obs.append('微醺泛红、举止比平日松弛懒散')
            if _safe_int(((intl.get('afterglow_window') or {}).get(name) or {}).get('turns'), 0) > 0:
                rem_obs.append('绝顶余韵未消、身姿微软')
            _intel_s_sc = (state or {}).get('intel') if isinstance((state or {}).get('intel'), dict) else {}
            _intel_done_sc = set(_intel_s_sc.get('held') or ()) | set(_intel_s_sc.get('consumed') or ())
            _intel_proof_sc = ((mech.get('host_opportunities') or {}).get('intel') or {}) if isinstance(mech.get('host_opportunities'), dict) else {}
            if name == '苏婉青' and 'INTEL-002' not in _intel_done_sc and 'INTEL-002' not in _intel_proof_sc:
                rem_obs.append('若她独自在通话或整理便签，可能暗中向承邺汇报主宅近况（仅在通道权限内如实呈现，禁硬写未发生台词）')
            elif name == '沈知韫' and 'INTEL-001' not in _intel_done_sc and 'INTEL-001' not in _intel_proof_sc:
                rem_obs.append('若她在翻核文件/通话，可能涉及深圳分部账目异动（未直曝数字，仅呈可辨线索迹象）')
            if rem_obs:
                flags.append('【暗镜远距可观测细节（女主毫不知情，严禁隔空对话或未出示前凭空点破；纯音频通道仅描声息禁画）】：' + '；'.join(rem_obs))
        if (not remote) and (name in room_now):
            _live_mods_h = {
                str(b.get('modifier') or '')
                for b in live_char_buffs
                if isinstance(b, dict) and _safe_int(b.get('turns'), 0) > 0 and b.get('modifier')
            }
            if 'remote_vibe' in _live_mods_h:
                _rv_h = {
                    '沈知韫': '她端着女总裁冷冽仪态指节悄然攥白，暗自屏息压住嗓音深处的细颤',
                    '苏婉青': '她强撑温和笑意掩饰膝弯发软，眼尾染上藏不住的湿润绯红',
                    '徐念薇': '她清冷眉梢微蹙、偏头咬住下唇掩饰骤然急促的呼吸',
                }.get(name, '她强忍双腿发软与呼吸失稳')
                if priv_now in ('open_public', 'semi_open', 'thin_wall'):
                    flags.append(f'【暗藏震颤共感】她贴身处正持续传来细密震颤暗流，身处外人视线或隔墙环境却无任何外显接触，{_rv_h}（禁直呼道具参数或数值）')
                else:
                    flags.append(f'【暗藏震颤共感】她贴身处正有细腻震颤持续撩拨敏点，{_rv_h}，随时牵动湿热潮意')
            if 'restraint' in _live_mods_h and priv_now == 'locked_private':
                _rs_h = {
                    '沈知韫': '平日掌控一切的手腕被轻缚受制，冷艳高傲与无力反抗的反差骤然刺眼',
                    '苏婉青': '柔顺垂眼间流露半推半就的委屈与依赖，愈发激起温软顺从感',
                    '徐念薇': '清冷倔强地暗暗试探拉扯丝带却挣不脱，羞恼与灼热在眼底交织',
                }.get(name, '挣动与迎合间羞耻反差骤增')
                flags.append(f'【轻缚受制状态】腕间丝带轻缠形成清晰的行动受限与上位支配张力，{_rs_h}（她若明确叫停须立刻松绑停手）')
            if 'aphrodisiac_potent' in _live_mods_h:
                _ap_h = {
                    '沈知韫': '嘴上仍冷声克制，小腹与腿心却违背理智滚烫发软，躯体背叛感令她羞恼难抑',
                    '苏婉青': '明明念着分寸规矩，温热躯体却先于理智发腻贴近、眼神湿迷',
                    '徐念薇': '越想守住冷淡清醒，耳尖与脖颈越烧得绯红，呼吸乱成不受控的细喘',
                }.get(name, '躯体背叛理智般持续泛起滚烫湿热，口是心非的反差极为鲜明')
                flags.append(f'【身理背叛催化中】{_ap_h}（自然落于生理与神态反差，禁提药名参数或数值）')
            if 'sensory_lock' in _live_mods_h:
                _sl_h = {
                    '沈知韫': '满身冷傲被持续锁温在滚烫亢奋线上，片刻停歇也难以冷却回神',
                    '苏婉青': '整个人像被暖潮裹住般持续软热湿润，连视线都带着柔顺沉溺',
                    '徐念薇': '敏锐神经被牢牢锁在高热微颤中，每寸呼吸与衣料摩擦都在放大酥麻',
                }.get(name, '滚烫感官被牢牢锁定难以自然冷却，每寸碰触都直击神经深处')
                flags.append(f'【深渊感官锁温】{_sl_h}（自然体现支配余热不退，禁提神器或数值）')
            if 'micro_tease' in _live_mods_h and priv_now in ('open_public', 'semi_open', 'thin_wall'):
                flags.append('【贴肤微震暗挑】隐秘小巧的微温轻震在衣下若即若离地搔刮耳际或敏肤，令她在旁人眼皮底下耳根暗烫、分神轻颤（禁提道具参数）')
            _raw_ea_sc = (state or {}).get('effective_auras')
            if isinstance(_raw_ea_sc, list):
                _has_wd_aura_sc = any(
                    isinstance(a, dict) and a.get('kind') == 'wardrobe_aura'
                    and (a.get('target') == name or name in (a.get('targets') or ()))
                    for a in _raw_ea_sc
                )
            elif isinstance(_raw_ea_sc, dict):
                _has_wd_aura_sc = any(
                    isinstance(a, dict) and a.get('kind') == 'wardrobe_aura'
                    for a in (_raw_ea_sc.get(name) or ())
                )
            else:
                _ea_det_sc = ic.collect_passive_aura_detail(
                    state, active_cast=cast, location=cur_loc_brief, sub_location=cur_sub_brief,
                )
                _has_wd_aura_sc = any(
                    isinstance(a, dict) and a.get('kind') == 'wardrobe_aura'
                    and (a.get('target') == name or name in (a.get('targets') or ()))
                    for a in (_ea_det_sc.get('items') or ())
                )
            _has_act_sens_sc = any(
                isinstance(b, dict) and b.get('domain') == 'sensual' and _safe_int(b.get('turns'), 0) > 0
                for b in live_char_buffs
            )
            if _has_wd_aura_sc and _has_act_sens_sc:
                flags.append('【织物贴肤 × 感官催化双轨协同】情趣衣料的贴身摩擦正不断放大她体内涌动的感官燥热，布料越贴身越勾出失守微颤')
            pp_rec = (cs_brief.get('pending_parcel') or {}).get(name)
            if isinstance(pp_rec, dict) and pp_rec.get('item_name'):
                flags.append(f"【私密匿名包裹已送抵】一件由暗线渠道悄然送至她手边的「{pp_rec['item_name']}」正待拆看或私下试穿，拆封瞬间自带隐秘试探与羞窘张力（现实黑卡渠道，禁提商城或系统）")
            _pw_sc = (((intl.get('daily_outfit') or {}).get(name) or {}).get('pending_wear'))
            if isinstance(_pw_sc, dict) and _pw_sc.get('item_name') and (priv_now == 'locked_private' or len(set(room_now) - {'徐志北'}) == 1):
                flags.append(f"【预约试穿期待】她心底记着你预约的「{_pw_sc['item_name']}」，私密独处或更衣空当里更容易被言语撩动顺势换上")
            zi_rec = (temper_brief.get('zone_imprint') or {}).get(name)
            if isinstance(zi_rec, dict) and _safe_int(zi_rec.get('turns'), 0) > 0 and zi_rec.get('zone'):
                _z_cn = save_store.BODY_ZONE_LABELS.get(str(zi_rec['zone']), str(zi_rec['zone']))
                _zi_h = {
                    '沈知韫': '向来冷硬的肩线会因一触即发的过电轻颤骤然绷紧',
                    '苏婉青': '稍一摩挲便容易溢出一声藏不住的甜软低哼、腰身微塌',
                    '徐念薇': '指尖刚掠过便会激起敏锐轻缩与骤急吸气，眼尾泛起克制不住的潮红',
                }.get(name, '再度轻触或摩挲该处极易激起剧烈轻颤与失神反应')
                flags.append(f'【敏区余颤未歇】先前深度开发在她{_z_cn}留下的隐秘热麻余颤仍未退散，{_zi_h}（自然落于感官描写，禁提淬炼或数值）')

        relevant = physical and not remote and name in room_now
        bd_all = intl.get('body_dev') if isinstance(intl.get('body_dev'), dict) else {}
        h_bd = bd_all.get(name) if isinstance(bd_all.get(name), dict) else {}
        sig_z = save_store.HEROINE_SIGNATURE_ZONES.get(name)

        somatic_lead = []
        somatic_bg = []
        wet_val = max(0, min(100, _safe_int((intl.get('wetness') or {}).get(name), 0)))
        in_room_here = (not remote) and (name in room_now)
        scene_on = bool(intl.get('scene_active'))
        has_live_fl = any(save_store.is_fluid_lock(b) for b in char_buffs) and not ag_satiated_sc
        climax_held_sc = set(intl.get('climax_held_targets') or ())
        synced_ag_sc = _safe_int((intl.get('synced_afterglow') or {}).get(name), 0)
        hp_sc_h = intl.get('host_phys') if isinstance(intl.get('host_phys'), dict) else {}
        host_clx_sc = _safe_int(hp_sc_h.get('climax'), 0)
        host_ref_sc = _safe_int(hp_sc_h.get('refractory'), 0)
        # Delta pulse detection: check whether last settlement crossed desire / wetness / orgasm thresholds
        _last_st_sc = (state or {}).get('last_settlement') if isinstance((state or {}).get('last_settlement'), dict) else {}
        _just_des_pulse = False
        _just_wet_cross = 0
        _just_org_cross = 0
        for _chg_sc in (_last_st_sc.get('changes') or ()):
            if not isinstance(_chg_sc, dict) or _chg_sc.get('target') != name:
                continue
            _c_attr = _chg_sc.get('attribute')
            _c_del = _safe_int(_chg_sc.get('delta'), 0)
            _c_bef = _safe_int(_chg_sc.get('before'), 0)
            _c_aft = _safe_int(_chg_sc.get('after'), 0)
            if _c_attr == '欲望' and _c_del > 0:
                if _c_aft == desire and any(_c_bef < thr <= _c_aft for thr in (20, 35, 50)):
                    _just_des_pulse = True
            elif _c_attr == '湿润' and _c_del > 0 and _c_aft == wet_val:
                for _wthr in (80, 50, 25):
                    if _c_bef < _wthr <= _c_aft:
                        _just_wet_cross = _wthr
                        break
            elif _c_attr == '高潮' and _c_del > 0 and _c_aft == orgasm:
                for _othr in (80, 40):
                    if _c_bef < _othr <= _c_aft:
                        _just_org_cross = _othr
                        break
        if relevant and scene_on:
            _org_cross_pfx = '刚被推过临界线，' if _just_org_cross >= 80 else ('刚被推入明显快感攀升段，' if _just_org_cross >= 40 else '')
            if name in climax_held_sc or orgasm >= 99:
                _edge_anchor = {
                    '沈知韫': '【寸止临界崩溃】被死死吊在高潮前最后一寸，小腹抽紧、腿根发抖、穴肉高频绞吸，嗓音压哑发颤、眼尾潮红却仍死咬端庄不肯轻易求饶',
                    '苏婉青': '【寸止临界崩溃】被死死悬在高潮临界线不得释放，雪白胸口急促起伏、圆润双腿死夹发抖、淫水直淌，眼尾泛泪几乎要哭喘哀求别再吊着她',
                    '徐念薇': '【寸止临界崩溃】冷白躯壳弓紧细颤、指节抓皱床单泛白、薄红烧透眼尾颧骨、穴口痉挛绞紧，咬肿淡粉下唇倔强瞪你却快压不住失声抽气',
                }.get(name, '【寸止临界崩溃】被死死悬在高潮最后一寸不得释放，小腹痉挛抽紧、腿根打颤、呼吸碎乱')
                somatic_lead.append(_edge_anchor)
            elif orgasm >= 80:
                _peak_anchor = {
                    '沈知韫': '逼近高潮顶点，胸口与丰满腰腹泛起大片熟红、腿根剧烈打颤、湿热穴肉一阵阵死命绞紧，平日冷硬声线碎成低哑急喘',
                    '苏婉青': '逼近高潮顶点，沉甸雪白奶子随急促呼吸剧烈晃动、浑身奶白皮肉透粉泛汗、阴唇肿胀湿滑紧夹，甜哑哭喘几乎压不住',
                    '徐念薇': '逼近高潮顶点，冷白脸颊颧骨炸开大片刺眼潮红、偏凉细腕与十指剧烈发抖、紧致穴肉高频抽搐绞紧，黑眸烧红仍倔强咬字发颤',
                }.get(name, '逼近高潮顶点，小腹抽紧、腿根剧烈发抖、穴肉高频绞吸，气息碎乱急促')
                somatic_lead.append(_org_cross_pfx + _peak_anchor)
            elif orgasm >= 70:
                _org70_anchor = {
                    '沈知韫': '高潮感迅速攀升，小腹抽紧微颤、饱满腰臀难以自控地紧绷迎合，冷艳声线开始发哑失稳',
                    '苏婉青': '高潮感迅速攀升，雪白胸乳充血发烫、湿热穴肉一阵阵软紧抽吸，柔糯呼吸彻底失衡带出细碎哭喘',
                    '徐念薇': '高潮感迅速攀升，冷白颧骨与耳尖烧红发烫、十指紧抓支点骨节泛白，极窄穴口开始不受控抽动',
                }.get(name, '高潮感迅速攀升，小腹发紧微颤、乳头充血硬挺、湿热穴肉收紧抽动，呼吸彻底失衡')
                somatic_lead.append(_org_cross_pfx + _org70_anchor)
            elif orgasm >= 40:
                _org40_anchor = {
                    '沈知韫': '肉体刺激持续叠加，端庄颈侧与胸口泛起熟红细汗、粉褐乳尖硬挺，大腿根绷颤却仍强压低喘',
                    '苏婉青': '肉体刺激持续叠加，奶白上胸与锁骨透粉发烫、腰窝软塌轻颤，湿软喘息从微张润唇溢出来',
                    '徐念薇': '肉体刺激持续叠加，瓷白肩背泛出薄红热意、偏凉细腕轻抖，淡粉薄唇咬紧却藏不住骤浅抽气',
                }.get(name, '肉体刺激持续叠加，胸口与颈侧泛红出汗、乳尖发硬、大腿根绷颤、压抑喘息藏不住')
                somatic_lead.append(_org_cross_pfx + _org40_anchor)
            elif orgasm >= 20:
                _org20_anchor = {
                    '沈知韫': '敏处初生隐秘麻意，呼吸微不可察地重了半拍，平日沉稳神色下腰腹悄然绷紧',
                    '苏婉青': '肌肤被触处浮起细微酥麻微澜，睫羽轻颤、呼吸渐热微浅，身子比嘴上更早松软',
                    '徐念薇': '冷白皮肤下泛起第一缕不受控的酥麻紧缩，她微蹙眉梢想稳住清醒却藏不住指尖轻颤',
                }.get(name, '敏处初起细微酥麻感，呼吸变浅、腰腹微绷，快感正在缓慢聚拢')
                somatic_lead.append(_org20_anchor)
            if orgasm >= 75 and host_clx_sc >= 75 and host_ref_sc == 0:
                somatic_lead.append('【双人同频窗口】她小穴高频绞紧抽搐与你临射临界高度重合，顺势顶弄极易共赴同频高潮（不代打释放）')
        _stopped_now_sc = bool((state or {}).get('contact_stopped')) or contact_stopped(text)
        _pending_topics_sc = set(((mind_slot.get('relations') or {}).get('pending') or {}).keys())
        _daily_des_ok_sc = (
            npc_st > 15 and (not heavy_drunk_sc) and resentment < 30
            and (not _stopped_now_sc) and ag_turns_sc == 0
            and not ({'玩家暂停', '接触', '空间'} & _pending_topics_sc)
        )
        _des_public_mask_sc = bool(public_crowded or priv_now == 'open_public' or ('徐承邺' in room_now))
        if in_room_here:
            if scene_on:
                _peak_covers_body = bool(relevant and (name in climax_held_sc or orgasm >= 80))
                _shame_contrast = '，理智越想端住体面与称谓，皮肉泛红充血、腿心湿滑下身体背叛的羞耻反差越刺眼' if shame >= 70 else ''
                _des_flavor = {
                    '沈知韫': {
                        100: '女总裁端庄外壳在肉体失控下彻底撕裂，胸腰泛红渗汗、丰臀主动迎合顶撞、穴肉死缠不放，沙哑低喘透着病态占有',
                        80: '情欲抵至临界，胸口剧烈起伏、腿根紧绷发抖、粉褐乳头充血硬挺，冷硬声线压不住滚烫乱喘',
                        60: '熟龄躯体滚烫充血、腰臀发软泛热、细汗浸湿冷白颈侧' + ('，眼底强撑冷硬屈辱' if aff < 45 else ('，暗藏隐秘贪恋' if aff >= 65 else '')) + _shame_contrast,
                    },
                    '苏婉青': {
                        100: '彻底忘却大嫂礼数与婚戒束缚，雪白奶子与丰软圆臀泛起大片粉红汗光、腿心淫水泛滥，眼尾含泪主动迎合揉弄顶撞',
                        80: '情欲蓄至临界，沉甸大奶起伏泛红、乳尖硬挺、腰窝塌软、腿心湿热难耐，羞窘哭喘里毫无招架之力',
                        60: '奶白身段滚烫发软、锁骨上胸透出浅粉红晕、呼吸湿热发颤' + ('，唇瓣咬紧难掩委屈自厌' if aff < 45 else ('，藏不住偷情般的软糯贪欢' if aff >= 65 else '')) + _shame_contrast,
                    },
                    '徐念薇': {
                        100: '瓷白躯体烧出大片刺眼红晕、细长冷白十指发白死攥着你、腿根发颤湿热难控，黑眸却烧红死死盯住你清醒沉沦',
                        80: '情欲抵至临界，冷白眼尾颧骨染透潮红、淡粉薄唇咬出湿亮水光、胸口急促起伏、十指腕骨细颤难停',
                        60: '瓷白皮肤迅速漫开薄红热意、偏凉腕骨脉搏狂跳、呼吸绷紧发烫' + ('，越动情眼神越冷刺防备' if aff < 45 else ('，红着眼尾放任偏执烧开' if aff >= 65 else '')) + _shame_contrast,
                    },
                }.get(name, {})
                if desire >= 100 and 100 in _des_flavor:
                    if _peak_covers_body:
                        somatic_lead.append('情欲破堤彻底失守，再难顾忌理智与体面')
                    else:
                        somatic_lead.append(_des_flavor[100])
                elif desire >= 80 and 80 in _des_flavor:
                    if _peak_covers_body:
                        somatic_lead.append('情欲抵至临界，理智难撑')
                    else:
                        somatic_lead.append(_des_flavor[80])
                elif desire >= 60 and 60 in _des_flavor:
                    somatic_lead.append(_des_flavor[60])
                elif desire >= 35:
                    somatic_lead.append('肌肤初起燥热泛红、胸口起伏略促、呼吸发烫，身体开始松动')
                if (
                    relevant and (not _stopped_now_sc)
                    and npc_st > 15 and (not heavy_drunk_sc)
                    and dep >= 45 and resentment < 30 and shame < 60 and aff >= 45
                    and (desire >= 80 or orgasm >= 75 or name in climax_held_sc)
                ):
                    _vocal_crack = {
                        '沈知韫': '【高堕落声轨裂口】开口台词仍保沙哑低沉熟女底色，临界失控一瞬可偶发1句失口直白语（如哑声承认里面被顶软了/不准拔出去），禁无脑飙脏话',
                        '苏婉青': '【高堕落声轨裂口】开口台词仍保湿软发颤偷情娇怯底色，崩溃临界可偶发1句直白哭喘求饶（如轻点操/要被弄坏了），禁崩成粗口木偶',
                        '徐念薇': '【高堕落声轨裂口】开口台词仍保红眼咬唇清醒带刺底色，失守临界可偶发1句锋利直白的堕落低语（如承认湿透/反扣不许停），禁媚俗粗口',
                    }.get(name)
                    if _vocal_crack:
                        somatic_lead.append(_vocal_crack)
            elif npc_st > 15 and (desire >= 50 or has_live_fl):
                if public_crowded or priv_now != 'locked_private':
                    somatic_lead.append('体内残欲暗涌未褪、腿心仍留温热潮意，身处外人视线或半公开场合只能暗并双腿强端体面藏住破绽')
                else:
                    somatic_lead.append('私下肌肤余热未散、敏感部位一触即烫')
            elif _daily_des_ok_sc and desire >= 35:
                if _des_public_mask_sc:
                    somatic_lead.append('人前依旧强端端庄体面与分寸，只眼尾与指尖暗藏一丝不露声色的薄热与紧绷')
                else:
                    _mid_daily_des = {
                        '沈知韫': '冷艳面具下隐有压不住的薄热，话尾微沉，指尖无意识摩挲杯沿或袖口',
                        '苏婉青': '耳尖与颈侧余热未退，举止仍守大嫂体面，目光却发软躲闪、呼吸略浅',
                        '徐念薇': '神情依旧冷淡疏离，偏凉指尖却微蜷发紧，被你逼近时呼吸不自觉变轻',
                    }.get(name, '表面维持克制分寸，眼波与呼吸间却藏着压不住的微妙余热')
                    somatic_lead.append(('刚被方才那一瞬勾得升温，' + _mid_daily_des) if _just_des_pulse else _mid_daily_des)
            elif _daily_des_ok_sc and desire >= 20:
                if _des_public_mask_sc:
                    somatic_lead.append('人前维持寻常礼数分寸，心底隐约掠过一丝极浅燥意却未露声色')
                else:
                    _early_daily_des = {
                        '沈知韫': '心头沉着一丝极浅燥意，面上愈发端冷持重',
                        '苏婉青': '眼尾与心口藏着一丝薄羞微热，待你多了几分软怯慌意',
                        '徐念薇': '眼底多了半分戒备下的微妙敏锐，刻意拉开半寸却藏不住耳后微烫',
                    }.get(name, '心头留着一丝极浅薄热，神色克制却隐约泛起微妙波澜')
                    somatic_lead.append(('刚被方才那一瞬勾得升温，' + _early_daily_des) if _just_des_pulse else _early_daily_des)
            _wd_tr_wet = ic.collect_equipped_wardrobe_traits(state, name) if isinstance(state, dict) else set()
            _att_st_wet = str((attire_map.get(name) or {}).get('state') or 'neat') if isinstance(attire_map.get(name), dict) else 'neat'
            _wet_cross_pfx = (
                '刚彻底决堤泛滥，' if _just_wet_cross >= 80
                else ('刚被挑逗出明显水光，' if _just_wet_cross >= 50
                      else ('刚由干涩化出第一缕湿润潮意，' if _just_wet_cross >= 25 else ''))
            )
            if wet_val >= 80:
                _wet_top = {
                    '沈知韫': '腿心阴唇充血肿胀泛亮、小穴深处淫水泛滥湿透滑腻，端庄熟女外壳下贴合抽动极易带出清晰黏腻水声',
                    '苏婉青': '丰沛体质下阴唇肿胀湿亮、小穴淫水泛滥近乎顺腿根淌出透明水光，稍一贴近揉顶便泛起黏腻水声与腿根轻颤',
                    '徐念薇': '瓷白清冷外壳下腿心阴唇充血深红湿亮、极窄小穴淫水泛滥滚烫滑腻，稍一触碰便带出刺眼水光与剧烈颤栗',
                }.get(name, '阴唇充血湿亮、小穴深处淫水泛滥滑腻，贴合抽动极易带出清晰黏腻水声')
                if aff < 45 and (dep >= 20 or shame < 55):
                    _wet_top += '；心底记恨自厌却拦不住身下诚实泛滥，越想冷硬抽离、腿心湿腻背叛感越刺痛屈辱'
                elif aff >= 65 and dep < 20:
                    _wet_top += '；隐秘偏心与伦理高墙激烈对撞，被彻底濡湿的慌乱羞窘几乎无处藏匿'
                elif aff >= 65 and dep >= 30:
                    _wet_top += '；深渊共犯默契下愈发纵情泛滥'
                if bool({'sheer', 'open_crotch'} & _wd_tr_wet):
                    if scene_on or _att_st_wet != 'neat':
                        _wet_top += '，贴身薄纱/开档布料被淫水浸得半透明黏贴皮肉，湿亮轮廓愈难遮掩'
                    else:
                        _wet_top += '，衣下贴身薄纱/开档布料被浸得湿黏发凉紧贴皮肉（仅当事人本人可感，外人不可见）'
                if priv_now in ('open_public', 'semi_open', 'thin_wall'):
                    _wet_top += '，身处半公开或隔墙环境只能暗并腿根藏住细微黏腻水声'
                somatic_lead.append(_wet_cross_pfx + _wet_top + '（外衣水痕须严格按实际接触与遮挡书写，禁凭空写外衣水痕）')
            elif wet_val >= 50:
                _wet_mid = {
                    '沈知韫': '腿心阴唇温热湿润、穴口已泛出明显滑腻透明水光，熟女端庄外壳下指探或进入湿滑顺畅且极难再装镇定',
                    '苏婉青': '腿心阴唇温热湿润、穴口已泛出明显滑腻透明水光，丰沛身段透出暖甜体香、指探贴磨顺滑敏感大增',
                    '徐念薇': '清冷外壳下腿心阴唇明显湿热泛亮、窄小穴口软化渗出透明水光，触碰时的滑腻反差令她耳尾绯红紧绷',
                }.get(name, '腿心阴唇温热湿润、穴口已泛出明显滑腻透明水光，指探或进入时湿滑顺畅且敏感度大增')
                somatic_lead.append(_wet_cross_pfx + _wet_mid + '（外衣水痕须严格按实际接触与遮挡书写）')
            elif (scene_on and wet_val >= 25) or wet_val >= 40:
                _wet_early = {
                    '沈知韫': '腿心阴唇初生温热潮意与细微湿滑水光，这位端庄生母的穴口在滚烫刺激下开始违背理智软化松动',
                    '苏婉青': '腿心阴唇已悄然渗出温热潮意与细亮水光，丰软身段在贴磨挑逗下迅速松软泛湿',
                    '徐念薇': '偏凉腿心初生一线温热湿滑水光，极窄穴口微微松动，理智察觉身下变软更添羞恼紧绷',
                }.get(name, '腿心阴唇初生温热潮意与细微湿滑水光，穴口在滚烫刺激下开始软化松动')
                somatic_lead.append(_wet_cross_pfx + _wet_early + '（外衣水痕须严格按实际接触与遮挡书写，禁凭空写水痕）')
            elif scene_on and relevant and wet_val < 25:
                _wet_dry = {
                    '沈知韫': '腿心穴口此刻尚显干涩紧绷、未及濡软，若贸然硬推深处会生明显阻滞与皱眉冷拒，宜先贴合敏点耐性前戏挑逗润泽（禁凭空写泛滥淫水或泥泞水声）',
                    '苏婉青': '身下此刻尚处干涩紧致、未及泛水，直接强闯深处易令她吃痛蹙眉退缩，先温热揉挑哄软润湿方能顺畅承接（禁凭空写泛滥淫水或泥泞水声）',
                    '徐念薇': '极窄穴口此刻尚显干涩紧绷、毫无湿滑余地，冒进硬探只会带来刺痛阻力与清醒冷拒，须先慢热撩拨逼出第一缕潮意（禁凭空写泛滥淫水或泥泞水声）',
                }.get(name, '穴口尚显干涩紧绷、未及濡润，贸然直入阻力明显，宜先轻挑前戏润泽（禁凭空写泛滥淫水或水声）')
                somatic_lead.append(_wet_dry)
            if npc_st > 15 and (not is_preg_sc) and (not phys_masked_sc) and h_phase_sc:
                if h_phase_sc == '排卵高欲期':
                    _cyc_line = {
                        '沈知韫': '生理节律（高敏躁动）：端庄衣冠下体温偏高、肌肤格外敏锐易泛潮意，公私周旋间越强端冷艳威仪，私下越难按住深处发烫的隐秘悸动',
                        '苏婉青': '生理节律（高敏躁动）：丰沛身段格外滚烫濡润、指尖轻擦便易心悸腿软，婚戒束缚与躯体诚实渴求剧烈对冲',
                        '徐念薇': '生理节律（高敏躁动）：清冷躯壳下潜藏燥热敏意，理智越想冷静旁观，肌肤与呼吸背叛得越快',
                    }.get(name, '生理节律（高敏躁动）：肌肤偏热敏锐、呼吸略浅，私下极易泛起难控潮意')
                    if ic.has_active_cocoon_buff(state, name) and (scene_on or desire >= 45):
                        _cyc_line += '；她自知此刻正处极易失守怀胎的高危时段，却不知你早已备下无形阻隔，面对步步深逼愈发交织惊惶与纵情颤栗'
                    somatic_lead.append(_cyc_line + '（自然融入神态与呼吸细节，禁提周期术语）')
                elif h_phase_sc == '黄体敏倦期':
                    _cyc_line = {
                        '沈知韫': '生理节律（细腻胀敏）：端严心防略带疲软情绪波动，胸口衣料摩擦亦显细微胀敏，面对笃定而克制的贴身安抚更易短暂松口依恋',
                        '苏婉青': '生理节律（细腻胀敏）：胸乳格外胀敏怕碰又暗渴温热揉按，心绪细腻脆弱易被低语与怀抱顺势攻心破防',
                        '徐念薇': '生理节律（细腻胀敏）：神情略显倦懒敏感、胸口贴身布料稍蹭便微绷避让，嘴上带刺却比平日更易在安静贴近中失神动摇',
                    }.get(name, '生理节律（细腻胀敏）：胸口微胀敏锐、心绪偏细腻黏人，更易被温柔贴近攻心松动')
                    somatic_lead.append(_cyc_line + '（自然融入微动作，禁提周期术语）')
                elif h_phase_sc == '温养休整期':
                    _has_rg_sc = ic.has_active_red_ginseng_buff(state, name)
                    if _has_rg_sc:
                        _cyc_line = {
                            '沈知韫': '生理节律（温养暖融）：刚饮下的温热参露暖流正沿着腰腹散开，冷硬董事长外壳彻底卸下锋芒，浑身发暖发软、连深处推进也柔顺承接',
                            '苏婉青': '生理节律（温养暖融）：温热参露暖意直抵腰腹，平日怯凉倦懒尽化作温软顺从，贴近时呼吸甜软、连深处推进也能乖顺承受',
                            '徐念薇': '生理节律（温养暖融）：温热参露驱散周身凉倦，清冷眉眼罕见染上柔暖松懈，即便深处相逼也少了几分冷拒锋芒',
                        }.get(name, '生理节律（温养暖融）：温热参露暖流护体卸防，浑身发暖柔顺、深处推进亦能从容承受')
                    else:
                        if scene_on and (orgasm >= 80 or name in climax_held_sc or int(sess_orgasms.get(name, 0) or 0) >= 2):
                            _cyc_line = '生理节律（温养倦软）：体能偏软、深推负荷较重，唇手胸足迂回亦极易牵动失守'
                        else:
                            _cyc_line = {
                                '沈知韫': '生理节律（温养倦软）：冷硬董事长外壳少见透出几分倦怠思暖，温和照料或唇手胸足等迂回轻柔侍奉极易令她卸防发软；若蛮横强推深处则易激起加倍抵触',
                                '苏婉青': '生理节律（温养倦软）：身子略显怯凉倦懒、格外贪恋掌心暖意与贴身哄劝，顺势转入唇舌或手胸等非核心侍奉极易乖顺耳热；强行粗暴深推则易委屈抗拒',
                                '徐念薇': '生理节律（温养倦软）：清冷眉眼添了几分倦意怕冷，嘴硬不肯示弱却极吃温热照料与指尖足踝间的迂回磨蹭；强行直入深处易遭冷拒',
                            }.get(name, '生理节律（温养倦软）：身子略显倦懒思暖，宜温和照料或口手胸足等迂回侍奉，蛮横深推易增抵触')
                    somatic_lead.append(_cyc_line + '（忌直写经期病状或周期术语）')
                elif h_phase_sc == '卵泡清醒期' and (scene_on or desire >= 45):
                    # 亲密临近高潮或已进入情欲软瘫时，跳过与之直接冲突的「体能与思绪充沛清醒」常驻句
                    if not (scene_on and (orgasm >= 70 or npc_st <= 45)):
                        somatic_bg.append((1, '生理节律（清朗充沛）：体能与思绪皆处充沛清醒状态，私下耐力稳健、越清醒越凸显被步步拿捏破防的反差质感（禁提周期术语）'))
            cp_cnt = _int_stat(stats.get('内射', '0'), 0)
            if npc_st > 15 and cp_cnt >= 1 and (scene_on or h_phase_sc == '排卵高欲期'):
                if cp_cnt >= 12:
                    _cp_anchor = {
                        '沈知韫': '深渊种印烙进骨血：端庄外壳下小穴深处与子宫口已彻底记住滚烫精液灌满的坠胀热意，临界时穴肉会本能死死绞紧柱身不肯放开',
                        '苏婉青': '深渊种印烙进骨血：丰腴小穴已养成渴求滚烫精液直灌深处的承欢本能，越顾忌大嫂名分穴肉越发烫发软贴紧',
                        '徐念薇': '深渊种印烙进骨血：极窄冷白小穴已记住被你滚烫精液彻底灌满的灼烫印记，越清醒自厌临界时穴肉越死死绞住不许抽身',
                    }.get(name, '深渊种印烙进骨血：小穴深处已彻底记住滚烫精液灌满的坠胀感，临界时穴肉本能绞紧承接')
                    somatic_lead.append(_cp_anchor)
                elif cp_cnt >= 6:
                    _cp_mid = {
                        '沈知韫': '小穴深处已熟悉被滚烫精液灌满的沉胀失控滋味，遇敏感燥动或清洗后反倒暗生空虚发痒潮热',
                        '苏婉青': '湿软小穴已熟记被滚烫精液射满深处的温热坠胀，敏期或净身后反而隐隐发空泛水',
                        '徐念薇': '窄紧小穴深处早已记住滚烫精液充盈的灼热烙印，理智越想撇清，净身后的空虚发烫越尖锐',
                    }.get(name, '小穴深处已熟悉精液灌满的坠胀感，燥动或清洗后反倒暗生空虚发痒渴求')
                    somatic_lead.append(_cp_mid)
                elif cp_cnt >= 3:
                    somatic_bg.append((2, '小穴深处已记住滚烫精液直灌的坠胀热意，再度顶入深处时穴肉软化贴合得比理智更快'))
                elif scene_on:
                    somatic_bg.append((1, '曾被肉棒撑开顶进深处灌注的灼烫异物感仍留心悸余威，面对深入顶弄更易交织羞怯与腿根发颤'))
        if relevant and (npc_st > 15 or (npc_st > 0 and ag_turns_sc > 0)):
            _targeted_bd = _detect_targeted_body_zones(text)
            if _targeted_bd:
                _show_bd_zones = _targeted_bd[:2]
            elif scene_on:
                _ranked_bd = sorted(
                    (z for z in save_store.BODY_ZONES if _safe_int(h_bd.get(z), 0) >= 20),
                    key=lambda z: (-_safe_int(h_bd.get(z), 0), 0 if z == sig_z else (1 if z == 'core' else 2)),
                )
                _show_bd_zones = _ranked_bd[:2]
            else:
                _show_bd_zones = []
            _bd_cues_out = []
            for _bz in _show_bd_zones:
                _b_lv = ic.body_dev_level(_safe_int(h_bd.get(_bz), 0))
                if _b_lv == 0 and _bz not in _targeted_bd:
                    continue
                _b_prose = (_SIG_ZONE_PROSE.get((name, _bz)) or {}).get(_b_lv) or (_BODY_DEV_TIER_PROSE.get(_bz) or {}).get(_b_lv)
                if _b_prose:
                    _bd_cues_out.append(_b_prose)
            if _bd_cues_out:
                somatic_lead.append('接触敏感反应：' + '；'.join(_bd_cues_out))
            _multi_res_cnt = sum(1 for _rz in save_store.BODY_ZONES if _safe_int(h_bd.get(_rz), 0) >= 50)
            _sig_core_res = bool(sig_z and _safe_int(h_bd.get(sig_z), 0) >= 80 and _safe_int(h_bd.get('core'), 0) >= 80)
            if scene_on and (_multi_res_cnt >= 3 or _sig_core_res):
                somatic_lead.append('全身多处敏点已连成一片，碰及一处便牵动呼吸发颤、腰肢发软，理智愈难维持体面')

        cues_for_h = [
            save_store.HEROINE_BODY_CUE_INDEX[cid]['name']
            for cid in ((intl.get('body_cues') or {}).get(name) or ())
            if cid in save_store.HEROINE_BODY_CUE_INDEX and cid in intl.get('cue_sources',{}).get(name,{})
            and ic._cue_allowed(intl,name,save_store.HEROINE_BODY_CUE_INDEX[cid])
        ]
        if relevant and cues_for_h:
            if set(room_now) - {'徐志北'} == {name} and priv_now == 'locked_private':
                somatic_lead.append('本人已有的身体记忆：' + '、'.join(cues_for_h))
            else:
                somatic_lead.append('本人已有的身体记忆：' + '、'.join(cues_for_h) + '（人前暗处若被真实触及对应部位，极易激起表面强端体面却暗自发软屏息的偷情反差）')

        h_skills_sc = set(mech.get('host_skills') or [])
        for sk_it in ((state or {}).get('host_skills') or []):
            if isinstance(sk_it, dict) and sk_it.get('unlocked') and sk_it.get('id'):
                h_skills_sc.add(str(sk_it['id']))
            elif isinstance(sk_it, str) and sk_it:
                h_skills_sc.add(sk_it)
        if not remote and name in room_now:
            _items_raw_sc = (state or {}).get('items')
            _active_items_sc = (
                _items_raw_sc.get('active') if isinstance(_items_raw_sc, dict)
                else (_items_raw_sc if isinstance(_items_raw_sc, list) else ())
            ) or ()
            _has_remedy_sc = any(
                isinstance(it, dict) and it.get('catalog_id') == 'SHOP-038' and _safe_int(it.get('quantity'), 1) > 0
                for it in _active_items_sc
            )
            _has_tonic_sc = any(
                isinstance(it, dict) and _safe_int(it.get('quantity'), 1) > 0 and (
                    it.get('catalog_id') == 'SHOP-042'
                    or (':medical:actor:' in str(it.get('system_effect') or '') and any(f':{t}:' in str(it.get('system_effect') or '') for t in ('L2', 'L3')))
                )
                for it in _active_items_sc
            )
            options = ic.relation_options(name, tension_prof, affection=aff, shame=shame, depravity=dep,
                passive=lv_num, energy=npc_st, privacy=priv_now, room=room_now, mind=mind_slot,
                mechanics=mech, intimate=intl, location=location, clock=clock, weekday=(state or {}).get('weekday', ''),
                host_energy=_int_stat(host.get('体力'),100), desire=desire, orgasm=orgasm,
                host_charm=charm, host_biz=biz,
                pregnancy_stage=str(phys_pre_sc.get('pregnancy_stage') or 'none'),
                hormone_phase=h_phase_sc, has_remedy_item=_has_remedy_sc, has_tonic_item=_has_tonic_sc,
                micro_states=(state or {}).get('micro_states'))
            if relevant and options.get('can_suggest'):
                for z,method in intl.get('agreed_methods',{}).get(name,{}).items():
                    if h_bd.get(z,0)==100:
                        flags.append(f"她先前私下默许过「{method}」，此刻是否重提或配合视现场情绪与防线而定")
            pending_topics = list(((mind_slot.get('relations') or {}).get('pending') or ())) if isinstance(mind_slot, dict) else []
            if '玩家暂停' in pending_topics:
                flags.append('此前玩家已主动暂停接触，当前维持常规相处，待玩家再次发起')
            elif '接触' in pending_topics:
                flags.append('先前亲密接触已暂停，当前保持克制分寸，日常往来照常')
            elif pending_topics:
                flags.append('尚有未了芥蒂与心结，提及旧事时她可回避或拒谈')
            if options['ready']:
                flags.append('私下已具备深层主导契机（可切入「私下安排 · 我带」或「私下安排 · 她带」，顺从还是反客为主由现场张力与她性格定夺）')
            if lv_num >= 4:
                _pas4_cue = {
                    '沈知韫': '深层掌控烙印已成：私下眼神锁死便暗生顺从与独占悸动，端庄威严下极易被你从容压得失神发软',
                    '苏婉青': '深层掌控烙印已成：私下本能依附你的节奏与轻唤，指尖微颤间既羞耻又贪恋被彻底引领',
                    '徐念薇': '深层掌控烙印已成：清醒对视间反客为主与臣服激烈拉锯，越强撑冷傲越难挣脱你的掌控节拍',
                }.get(name)
                if _pas4_cue:
                    flags.append(_pas4_cue)
            elif lv_num == 3:
                _pas3_cue = {
                    '沈知韫': '心防松动显著：私下威仪外壳渐薄，一经贴近轻触便易呼吸微乱、躯体抢先泛潮',
                    '苏婉青': '心防已显瓦解：私下贴近即软，对你的手势与轻重极易耳热顺从迎合',
                    '徐念薇': '心防暗裂：嘴上依旧清冷带刺却藏不住一触即燃的敏感战栗与失守潮热',
                }.get(name)
                if _pas3_cue:
                    flags.append(_pas3_cue)
            elif lv_num == 2:
                _pas2_cue = {
                    '沈知韫': '面皮下已生自我合理化裂纹：面对半推半就的试探常下意识替越界寻个体面借口',
                    '苏婉青': '心防被柔声与反差悄然软化：偷情羞怯里愈发藏不住顺从动摇',
                    '徐念薇': '被精准切中思绪时清冷外壳易现刹那失语，冷眼戒备暗生松动',
                }.get(name)
                if _pas2_cue:
                    flags.append(_pas2_cue)
            elif lv_num == 1:
                flags.append('细微神色停顿与呼吸异样极易落入你眼底（心声仅玩家可见，不直接点破）')
            _ach_list_sc = mech.get('achievements') if isinstance(mech.get('achievements'), list) else []
            _ach_prose_map = {
                'abyss_mastery': '彼此已跨入不可逆的私密深渊默契',
                'synced_peak': '身体仍隐约记得与你同频失守坠落的滚烫余韵',
                'thrill_escape': '曾共历近在咫尺的险境偷欢，禁忌刺激在眼底悄悄发酵',
                'triple_sensitive': '多处敏感弱点已被你悉数记牢，一触便易牵动浑身轻颤',
                'scare_accomplice': '曾私下共渡隐秘风波成为贴身共犯，信任与依附更深一层',
                'heart_unsealed': '那道曾死守的高墙已真正裂开，隐秘偏心再难彻底掩回',
                'remembered': '她记得你准确记住了她最隐秘的偏爱与敏感节拍',
                'resume': '曾被打断后又心照不宣接回先前的私密节奏，默契更深一层',
            }
            _own_ach = [
                r for r in reversed(_ach_list_sc)
                if isinstance(r, dict) and r.get('actor') == name and r.get('id') in _ach_prose_map
            ]
            if _own_ach:
                flags.append(_ach_prose_map[_own_ach[0]['id']])
            _pe_brief_h = ((mech.get('passive_events_brief') or {}).get(name) or {}) if isinstance(mech.get('passive_events_brief'), dict) else {}
            if any(o['id']=='clarify' for o in options['options']) or _pe_brief_h.get('misunderstanding_topic'):
                flags.append('存在待当面澄清的误会，须由本人核实具体原委')
            if _pe_brief_h.get('arrangement_lead'):
                _arr_who = '你主导带节奏' if _pe_brief_h['arrangement_lead'] == 'host' else '由她掌控节奏'
                flags.append(f'先前已私下约定由{_arr_who}，接续互动须自然延续这份默契')
            if '行程将尽' in str(options.get('hint') or ''):
                flags.append('行程将尽，临近离场时点')
            if location == '公司' and name == '沈知韫':
                flags.append('在公司公务场合，原有工作安排仍有效')
            if dep >= 60 or shame <= 25:
                dual_lock = _HIGH_DEPRAVITY_DUAL_MASK_LOCKS.get(name)
                if dual_lock:
                    flags.append(dual_lock)
            if dep >= 90:
                term_lock = _TERMINAL_DEPRAVITY_ANCHORS.get(name)
                if term_lock:
                    flags.append(term_lock)
            elif dep >= 60:
                deep_cue = _DEEP_DEPRAVITY_STAGE_CUES.get(name)
                if deep_cue:
                    flags.append(deep_cue)
            elif dep >= 30:
                mid_cue = _MID_DEPRAVITY_HABIT_CUES.get(name)
                if mid_cue:
                    flags.append(mid_cue)
            if dep >= 60 and aff < 45:
                flags.append('【低好感沉沦锁】躯体虽已深度习惯化驯服，因好感偏低心底仍存冰冷自厌与戒备，绝不交心示爱或甜腻顺从')
            just_dep_map = mech.get('just_unlocked_depravity_caps') if isinstance(mech.get('just_unlocked_depravity_caps'), dict) else {}
            just_dep_rec = just_dep_map.get(name) if isinstance(just_dep_map.get(name), dict) else None
            if just_dep_rec:
                res_cue = _DEPRAVITY_UNLOCK_RESONANCE.get(_safe_int(just_dep_rec.get('to'), 0))
                if res_cue:
                    flags.append(res_cue)
            just_first_map = mech.get('just_first_triggered') if isinstance(mech.get('just_first_triggered'), dict) else {}
            just_first_keys = just_first_map.get(name) if isinstance(just_first_map.get(name), (list, tuple)) else ()
            for _fk in ('首次绝顶', '内射', 'C_重度', 'C_深度'):
                if _fk in just_first_keys:
                    _fk_cue = (_FIRST_TRIGGER_AFTERSHOCK.get(_fk) or {}).get(name)
                    if _fk_cue:
                        somatic_lead.insert(0, _fk_cue)
                    break
        if (not remote) and ('stealth_cover' in h_skills_sc):
            stealth_priv = str(intl.get('privacy') or '')
            vig_targets_now = ((state or {}).get('vigilance') or {}).get('targets') or []
            high_vig_now = any(int(t.get('vigilance', 0) or 0) >= 35 for t in vig_targets_now if isinstance(t, dict))
            if stealth_priv in ('thin_wall', 'under_cover', 'semi_open', 'open_public') or high_vig_now:
                flags.append('具备掩护能力，隔墙、动静和知情范围依现场证据处理')

        s_org = int(sess_orgasms.get(name, 0) or 0)
        if relevant and s_org:
            if s_org >= 3:
                _chain3 = {
                    '沈知韫': '本场已连潮多次处于过载失神边缘，平日端稳的沈董双腿发软撑不住身子、穴肉一触即痉挛，沙哑余喘里再端不起半分威仪，宜温存收束或承受高耗体透支',
                    '苏婉青': '本场已连潮多次彻底软成一滩春水，眼尾泪光盈盈、敏感带一碰便哭喘失声，宜温柔抱紧收束或承受剧烈透支',
                    '徐念薇': '本场已连潮多次逼近清醒失神临界，冷白躯壳微颤汗湿、敏感带极度脆弱，咬肿下唇连反驳都发不出完整字音，宜缓气收束或承受高耗体透支',
                }.get(name, '本场已连潮多次处于过载失神边缘，双腿发软难以自持、敏感带极度脆弱，宜温存收束或承受高耗体透支')
                somatic_lead.append(_chain3)
            elif s_org == 2:
                _chain2 = {
                    '沈知韫': '本场已连潮两次，神经门槛骤降，原本最克制的女掌舵一经轻触便会腰颤失守、低哑压喘再难稳住',
                    '苏婉青': '本场已连潮两次，丰软身段敏感过载、神经一触即燃，哪怕极轻摩挲也能勾出甜软哭喘与新一轮潮涌',
                    '徐念薇': '本场已连潮两次，瓷白敏肤与神经门槛骤降，指尖刚擦过便激起剧烈弓颤与压不住的急促抽气',
                }.get(name, '本场已连潮两次，神经门槛骤降，原本轻柔的触碰便会激起过载战栗与失声潮涌')
                somatic_lead.append(_chain2)
            else:
                _chain1 = {
                    '沈知韫': '本场刚经初潮，冷艳眉眼尚留羞悸余颤，理智勉强回笼却拦不住敏锐躯体已被彻底点热',
                    '苏婉青': '本场刚经初潮，浑身软热潮红未褪、呼吸湿软微颤，敏感度已明显抬升极易再度软倒',
                    '徐念薇': '本场刚经初潮，冷白耳尾与颧骨烧红未散，黑眸虽强撑清醒但敏感神经已被彻底挑开',
                }.get(name, '本场刚经初潮，身躯仍留着羞悸余颤、理智勉强回笼但敏感度已明显抬升')
                somatic_lead.append(_chain1)
        tot_org_sc = _safe_int((intl.get('total_orgasms') or {}).get(name), 0)
        if relevant and scene_on and tot_org_sc >= 5:
            if tot_org_sc >= 25:
                _tot_org_cue = {
                    '沈知韫': '【易潮体质刻印】身体早已在无数次绝顶里彻底记住你的掌控节拍，私下稍一贴近撩拨便比从前更快泛潮发软、极易被推入连潮失守',
                    '苏婉青': '【易潮体质刻印】丰沛身段已被连番绝顶彻底调教成一触即潮的敏感体质，气息交缠间腿心便自然濡湿迎合、极易溃堤',
                    '徐念薇': '【易潮体质刻印】冷白躯壳早已把一次次失守绝顶刻进神经深处，理智越想清醒抗拒、身下越快违背意志泛潮轻颤',
                }.get(name, '【易潮体质刻印】躯体已在多次绝顶中养成极敏易潮惯性，轻挑便迅速泛水并更易连潮失守')
                somatic_bg.append((3, _tot_org_cue))
            elif tot_org_sc >= 12:
                somatic_bg.append((2, '【易潮体质刻印】多次绝顶记忆已深刻改写躯体敏感阈值，亲密挑逗下比初期更诚实、更快泛湿并迅速聚拢高潮感'))
            else:
                somatic_bg.append((1, '躯体已记住此前在你掌下失守绝顶的滋味，再度贴近深触时更易泛出潮意与熟悉颤栗'))
        if in_room_here and synced_ag_sc > 0:
            somatic_lead.append('方才与你同步共赴绝顶，身心仍沉浸在罕见的失神共鸣与滚烫依恋余韵里')

        in_languor_ctx = bool(in_room_here and (scene_on or ag_turns_sc > 0))
        if npc_st == 0:
            flags.append('体力已透支见底，只能静卧歇息与轻柔照料')
        elif npc_st <= 15:
            if ag_turns_sc > 0:
                somatic_lead.append('高潮余韵脱力：浑身发软汗湿、呼吸细碎打颤，已无力承受高负荷，仅宜轻柔温存摩挲与喂水照料')
            else:
                flags.append('体倦乏力，暂停深度互动，转入余韵喘息与低负荷照料')
        elif npc_st <= 45 and in_languor_ctx:
            _languor_prose = {
                '沈知韫': '情欲软瘫微颤：连番纠缠下体能渐虚，端庄仪态难以撑稳、靠着支点微颤喘息却仍咬紧齿关不肯示弱',
                '苏婉青': '情欲软瘫微颤：香汗浸湿锁骨、腰腿发软几乎撑不住身子，眼神迷蒙含水软声求你轻一点',
                '徐念薇': '情欲软瘫微颤：冷白肩背沁汗发抖、指尖失力发软，眼尾染红却依旧倔强咬唇死撑清醒',
            }.get(name, '情欲软瘫微颤：连番纠缠下体能渐虚、腰腿发软喘息微颤')
            somatic_lead.append(_languor_prose)
        elif npc_st < 35:
            flags.append('已有明显倦意，动作与语速趋缓')
        elif npc_st <= 74 and in_room_here and scene_on:
            somatic_lead.append('持续缠绵中气息渐促、额角锁骨微渗细汗，体能正肉眼可见地滑向柔软松弛')
        elif npc_st < 60 and lv_num >= 3:
            flags.append('精力已有消耗')
        _tr_st_chk = traces_map.get(name) if isinstance(traces_map.get(name), list) else []
        if (in_room_here and npc_st <= 50 and priv_now in ('open_public', 'semi_open', 'thin_wall')
                and (pm_turns > 0 or any(isinstance(t, dict) and t.get('kind') == '腿软潮红' for t in _tr_st_chk))):
            somatic_lead.append('纵欲后腰腿仍留细微发软，身处人前只能强撑仪态藏住步态与呼吸破绽')

        cap_val = int(dep_caps.get(name, 30) or 30)
        if (not remote) and (name in room_now) and dep >= cap_val - save_store.DEPRAVITY_NEAR_LOCK_MARGIN and cap_val < 100 and dep > 0:
            if relevant:
                flags.append('已逼近阶段上限，只差她本人清醒主动的越界动作或明确请求即可破锁（切忌代她强行越界或借酒/疲惫混过）')
            else:
                flags.append('克制防线已逼近阶段临界边缘，独处时暗藏隐秘躁动，只待契机成熟由她本人清醒跨出主动一步')
        c_streak_raw = (mech.get('c_streak') or {}).get(name) if isinstance(mech.get('c_streak'), dict) else None
        c_streak = int((c_streak_raw or {}).get('count', 0) or 0) if isinstance(c_streak_raw, dict) else int(c_streak_raw or 0)
        if relevant and c_streak >= 1:
            flags.append(f'近轮连续高压接触({c_streak}轮，重复同套路易钝化，宜换节奏/换区/言语心理变奏)')

        att = attire_map.get(name) if isinstance(attire_map.get(name), dict) else {}
        att_state = str(att.get('state') or 'neat')
        att_gifts = list(att.get('gifted_items') or [])
        eq_wd_list = ic.get_heroine_equipped_wardrobe_items(state, name) if (remote or name in room_now) else []
        _rem_loc_o = str(((state.get('presence') or {}).get(name) or {}).get('location') or location) if remote else location
        resolved_outfit = (
            save_store.resolve_heroine_active_outfit(
                state, name, root=root, location=_rem_loc_o, clock=clock,
                daily_rotation_enabled=daily_rotation_enabled,
            )
            if ((remote or name in room_now) and name in save_store.HEROINES) else None
        )
        # Story-set outfit strings are context-bound: a work suit must not stay glued on at home in the evening.
        att_outfit = (
            save_store.effective_attire_outfit(att, resolved_outfit['context_kind'], location, clock)
            if resolved_outfit else str(att.get('outfit') or 'default')
        )
        if att_state == 'nude':
            kept_acc = []
            for eq_e in eq_wd_list:
                if eq_e.get('state') == 'removed':
                    continue
                wi = eq_e['item']
                sl_lbl = save_store.WARDROBE_SLOT_LABELS.get(eq_e['slot'], eq_e['slot'])
                meta = wi.get('wardrobe') or {}
                visible = save_store.strip_wardrobe_channel_tag(wi['name'])
                if meta.get('concealable') and not ((wi.get('followup') or {}).get('reveal') or {}).get('protagonist_knows_worn'):
                    tags, _ = save_store.split_wardrobe_sensory_tags(meta.get('sensory_tags') or [])
                    visible = tags[0] if tags else '仍穿戴'
                kept_acc.append(f"{sl_lbl}·{visible}")
            kept_part = f"（仅留穿戴：{'、'.join(kept_acc)}）" if kept_acc else ''
            flags.append(f'【此刻真实穿着】：赤裸{kept_part}（严禁写回完整衣着）')
        elif eq_wd_list:
            active_tr = ic.collect_equipped_wardrobe_traits(state, name)
            tr_cues = []
            if 'blindfold' in active_tr or 'hood_muffle' in active_tr:
                tr_cues.append('盲视听触倍增')
            if 'open_crotch' in active_tr:
                tr_cues.append('隐秘开档无阻隔')
            if 'collar_leash' in active_tr:
                tr_cues.append('佩戴颈环(仅接上牵引时才受活动限制)')
            tr_suffix = f"（特性：{'/'.join(tr_cues)}）" if tr_cues else ''
            state_prefix = f"{save_store.ATTIRE_LABELS.get(att_state, att_state)}｜" if att_state != 'neat' else ''
            merged_line = (resolved_outfit or {}).get('observable_summary') or ''
            wearer_only = (resolved_outfit or {}).get('wearer_sensory') or []
            wearer_note = ''
            if wearer_only and relevant:
                w_tags = '、'.join(t for w in wearer_only for t in (w.get('tags') or ())[:1])
                if w_tags:
                    wearer_note = f"；仅当事人本人真实穿着/触碰可感：{w_tags}（旁人仅见外观，不知来源与内在体验）"
            if merged_line:
                flags.append('【此刻真实穿着（硬约束·覆盖旧默认）】' + state_prefix + merged_line + tr_suffix + wearer_note)
        else:
            if att_state != 'neat' or att_outfit != 'default':
                st_lbl = save_store.ATTIRE_LABELS.get(att_state, att_state)
                outfit_part = f'穿搭={att_outfit}，' if att_outfit != 'default' else ''
                flags.append(f'当前衣着：{outfit_part}{st_lbl}')
            elif resolved_outfit and resolved_outfit.get('summary_line'):
                flags.append(f"今日常服：{resolved_outfit['summary_line']}")
            if att_gifts:
                flags.append(f'已获赠私密穿戴礼盒：{"、".join(att_gifts)}（居家/私密情境可自然换穿或作为试探引子）')

        tr_list = traces_map.get(name) if isinstance(traces_map.get(name), list) else []
        if tr_list:
            tr_txt = '、'.join(
                f"{t.get('kind', '')}[{'显性' if t.get('visible') else '隐性'}]({t.get('desc', '')})"
                for t in tr_list[:4] if isinstance(t, dict) and t.get('kind')
            )
            if tr_txt:
                flags.append('身体留痕/余韵：' + tr_txt + '（隐性不外传，水痕须有观察路径）')

        if relevant and sig_z:
            somatic_bg.append((0, '个人敏感差异（仅相关接触时参考）：' + _BODY_ZONE_PROSE_LABELS.get(sig_z, sig_z)))
        if somatic_bg:
            # 高潮临界满槽（高潮>=80 或寸止悬停，且核心躯体锚点>=4 条）时仅保留最高权重背景项，防打卡过载；常规态完整保留
            if scene_on and (orgasm >= 80 or name in climax_held_sc) and len(somatic_lead) >= 4:
                _best_bg = max(somatic_bg, key=lambda x: x[0])
                if _best_bg[0] >= 2:
                    somatic_lead.append(_best_bg[1])
            else:
                for _, _bg_txt in sorted(somatic_bg, key=lambda x: -x[0]):
                    somatic_lead.append(_bg_txt)

        if name == '苏婉青':
            if not su_unlocked and aff >= 75:
                flags.append('心底仍对大房名分与徐承邺留着最后一层顾忌，尚未彻底交底')
            su_exposed = 'INTEL-002' in (mech.get('secrets_unlocked') or ())
            if su_exposed:
                flags.append('此前身份已经揭穿，她已明确决定替志北掩护' if save_store.su_cover_confirmed(intel_state) else '此前身份已经揭穿，尚无有效掩护承诺')
            elif not remote and location == '徐家主宅' and (aff < 70 or shame > 80):
                flags.append('顾及大房身份及主宅礼数')
        # 三女主面向监视高压与同栋偷情的差异化官能指引（纯定性零数字，仅动态 Zone 2）
        _loc_norm_h = '徐家主宅' if location == '徐家住宅' else location
        _xu_same_bldg_h = bool(vig_pos_norm_sc in ('徐家主宅', '市中心顶层公寓') and vig_pos_norm_sc == _loc_norm_h)
        _hv_info = (vig_pre_sc.get('targets') or {}).get(name) or {}
        _hv_v = int(_hv_info.get('vigilance') or 0)
        _hv_d = int(_hv_info.get('discovery') or 0)
        if not remote:
            if name == '苏婉青' and (_hv_v >= 40 or _xu_same_bldg_h or '徐承邺' in room_now):
                if save_store.su_cover_confirmed(intel_state):
                    flags.append('【双面共犯偷情张力】表面温婉端庄滴水不漏应付丈夫，关门或错身瞬间却被偷情背德感点燃、反而生出叛逆发烫的勾缠冲动')
                else:
                    flags.append('【婚戒查岗高压】丈夫疑云逼近令她反复摩挲无名指婚戒，既怕查岗撞破又在偷情紧张下呼吸发乱发软')
            elif name == '沈知韫' and (
                _hv_d >= 3 or _hv_v >= 45
                or (_xu_same_bldg_h and priv_now in ('thin_wall', 'under_cover', 'locked_private') and (scene_on or desire >= 40))
            ):
                flags.append('【母子盲区击穿·窒息反差】察觉养子审视已逼近母子底线，人前愈发冷峻滴水不漏，门内独处却因怕败露与愧疚在你的紧逼下呼吸发紧、更易在强撑威仪中失守发软')
            elif name == '徐念薇' and (_hv_v >= 40 or (_xu_same_bldg_h and priv_now in ('thin_wall', 'under_cover'))):
                flags.append('【清醒把风·暗处发烫】惯用二姐名分冷静掐表圆场替你遮掩，偏偏越清醒越被一墙之隔的禁忌刺激烫红耳后与指尖')
        phys = ((state or {}).get('physiology') or {}).get(name) or {}
        if not remote and name == '苏婉青' and priv_now != 'locked_private' and not ag_satiated_sc and ('徐承邺' in room_now or _xu_same_bldg_h or location == '徐家主宅'):
            if any(save_store.is_fluid_lock(b) and _safe_int(b.get('turns'), 0) >= 17 for b in char_buffs):
                flags.append('体内仍带着未散尽的滚烫满胀余液却须强端大嫂体面周旋，极致的偷情背德反差令指尖与耳根阵阵发烫')
        if not remote and phys.get('pregnancy_stage') == 'confirmed':
            _preg_conf_anchor = {
                '沈知韫': '【早孕隐秘危机】已私下确认异常孕兆，面对母子血缘底线失守的震荡与愧惧，知情人可私下商议善后或伴行，禁代外人知情',
                '苏婉青': '【早孕隐秘危机】已私下确认异常孕兆，大房身份与婚戒摇摇欲坠、惊惶无助又只能抓紧你，知情人可私下商议善后或伴行，禁代外人知情',
                '徐念薇': '【早孕隐秘危机】已私下确认异常孕兆，清醒眼底翻涌禁忌共毁的颤栗与恐慌，知情人可私下商议善后或伴行，禁代外人知情',
            }.get(name, '【早孕隐秘危机】已私下确认异常孕兆，知情人可私下商议善后或伴行，禁代外人知情')
            flags.append(_preg_conf_anchor)
        elif not remote and phys.get('pregnancy_stage') == 'observed':
            _preg_obs_flavor = {
                '沈知韫': '强端镇定却在独处时指尖发凉、心底暗沉',
                '苏婉青': '摩挲婚戒心慌意乱，生怕隐秘稍有风吹草动败露',
                '徐念薇': '对着日期眼神骤冷，强压清醒防线紧绷慌乱',
            }.get(name, '神色隐有紧绷试探，心底暗藏惊悸')
            flags.append('只知道周期有变化，尚未确认原因，不推断结果；' + _preg_obs_flavor)
        prefix = f'【远程监控对象态势】{name}' if remote else f'{name}当下心理与边界'
        # 后期重度场景去重：已挂双面锁时剪除 core_parts 中与之高度重复的 Q4 尾句，释放注意力焦点
        if not remote and (dep >= 60 or shame <= 25) and _HIGH_DEPRAVITY_DUAL_MASK_LOCKS.get(name) in flags:
            core_parts = [
                (cp.split('——')[0] if (cp.startswith('母子高墙已碎为滚烫的病态母性独占') and '——' in cp) else cp)
                for cp in core_parts
            ]
        core_txt = '；'.join(core_parts)
        all_flags = list(dict.fromkeys(somatic_lead + flags))
        # 高密度后期场焦点分层：把前 3 条最高优先级生理焦点前置标示，降低大模型“26 条机械打卡”稀释效应
        if (not remote) and scene_on and len(somatic_lead) >= 4 and len(all_flags) >= 8:
            _lead_top = all_flags[:3]
            _lead_rest = all_flags[3:]
            all_flags = ['【本拍生理焦点】' + '；'.join(_lead_top)] + _lead_rest
        if len(room_now) >= 3 and len(all_flags) > 5:
            _PINNED_FLAG_KEYS = (
                '本拍生理焦点', '此刻真实穿着', '早孕', '周期有变化', '身体留痕',
                '身份已经揭穿', '低好感沉沦锁', '寸止临界', '双人同频',
                '逼近高潮', '本场已连潮', '阴唇', '淫水', '干涩', '绝顶余韵', '易潮体质',
                '高潮余韵脱力', '逼近阶段上限', '逼近阶段临界', '连续高压接触',
                '情欲破堤', '情欲抵至临界', '情欲蓄至临界',
            )
            pinned_fl = []
            opt_fl = []
            for fl in all_flags:
                if fl.startswith('【') or any(k in fl for k in _PINNED_FLAG_KEYS):
                    pinned_fl.append(fl)
                else:
                    fl_s = re.sub(
                        r'（[^）]{18,}）',
                        lambda m: m.group(0) if ('【' in m.group(0) or '(' in m.group(0)) else (m.group(0)[:20] + '…）'),
                        fl,
                    )
                    opt_fl.append(fl_s)
            all_flags = pinned_fl + opt_fl[:max(0, 7 - len(pinned_fl))]
        if all_flags:
            return f'{prefix}：{core_txt}（{"；".join(all_flags)}）。'
        return f'{prefix}：{core_txt}。'

    vig_pub = (state or {}).get('vigilance') if isinstance((state or {}).get('vigilance'), dict) else {}
    vig_targets_raw = vig_pub.get('targets')
    if isinstance(vig_targets_raw, list):
        vig_targets_pairs = [
            (str(it.get('target') or it.get('name') or ''), it)
            for it in vig_targets_raw if isinstance(it, dict)
        ]
    elif isinstance(vig_targets_raw, dict):
        vig_targets_pairs = [
            (str(k), v) for k, v in vig_targets_raw.items() if isinstance(v, dict)
        ]
    else:
        vig_targets_pairs = []
    pres_map = (state or {}).get('presence') if isinstance((state or {}).get('presence'), dict) else {}
    onstage_reasons = []
    offstage_locs = []
    for pname, pinfo in pres_map.items():
        if pname == '徐志北' or not isinstance(pinfo, dict):
            continue
        ploc = str(pinfo.get('location') or '').strip()
        preason = str(pinfo.get('reason') or '').strip()
        if pname in room_now:
            if preason:
                onstage_reasons.append(f'{pname}({preason[:36]})')
        elif ploc:
            r_part = f'·{preason[:24]}' if preason else ''
            offstage_locs.append(f'{pname}在{ploc}{r_part}')
    if onstage_reasons:
        notes.append('在场角色此刻事由：' + '；'.join(onstage_reasons) + '。')
    if offstage_locs and any(w in (text or '') for w in pres_map if w not in room_now):
        notes.append('场外人物当前所在（背景事实，严禁写成在场对白）：' + '；'.join(offstage_locs) + '。')
    for name in room_now:
        if name == '徐承邺':
            place_label = location or '徐家主宅'
            top_v = 0
            top_stage_lbl = '无察'
            top_reason = ''
            top_target = ''
            for _tname, _tinfo in vig_targets_pairs:
                _tv = int(_tinfo.get('vigilance', 0) or 0)
                if _tv >= top_v:
                    top_v = _tv
                    top_stage_lbl = str(_tinfo.get('stage_label') or top_stage_lbl)
                    if _tinfo.get('reason'):
                        top_reason = str(_tinfo['reason'])
                        top_target = _tname
            if top_v >= 65:
                x_mood = f'审视紧绷({top_stage_lbl}期，礼貌掌控欲下暗藏逼问锋芒)'
            elif top_v >= 40:
                x_mood = f'旁敲侧击({top_stage_lbl}期，不动声色试探动向与口风)'
            elif top_v >= 20:
                x_mood = f'略起疑云({top_stage_lbl}期，偶有若无其事的追问)'
            else:
                x_mood = '情绪沉稳克制，维持长兄与掌权者礼貌掌控欲'
            if top_reason:
                tgt_prefix = f'指向{top_target}·' if top_target else ''
                x_mood += f'；近期心结：{tgt_prefix}{top_reason}'
            if biz >= 80:
                x_mood += '；宿主已具深局棋手/继承者资本底气，正面盘问可从容四两拨千斤反压气场'
            notes.append(f'徐承邺当轮态势：已抵达{place_label}且真实在场（{x_mood}；可合法对白与动作；按监视态势、礼貌掌控欲与信息差边界推演，严禁直呼数值）。')
            continue
        line = _compile_heroine_line(name, remote=False)
        if line:
            notes.append(line)

    # 空间隐私、房间级同席与女主间暗流态势
    priv = priv_now
    sub_loc = str(intl.get('sub_location') or '').strip()
    p_actors = room_now
    noise = int(intl.get('noise_risk') or 0)
    ih_map = intl.get('inter_heroine') if isinstance(intl.get('inter_heroine'), dict) else {}
    ih_hot = [
        f'{pair}={save_store.INTER_HEROINE_LABELS.get(int(lv), str(lv))}'
        for pair, lv in ih_map.items() if int(lv or 0) > 0 and pair.split('->')[0] in room_now
    ]
    if intl.get('scene_active') or priv != 'open_public' or sub_loc or noise > 0 or (set(p_actors) != set(cast)) or ih_hot:
        sp_parts = [f'隐私={save_store.PRIVACY_LABELS.get(priv, priv)}']
        if sub_loc:
            sp_parts.append(f'当前子区={sub_loc}')
        if set(p_actors) != set(cast):
            offroom = [c for c in cast if c not in p_actors]
            sp_parts.append(f'本房间在场={"、".join(p_actors) or "仅徐志北"}（同栋楼门外/另室：{"、".join(offroom)}，须守信息差与隔墙听觉张力）')
        if intl.get('scene_active'):
            sp_parts.append(f'亲密进行态(第{int(intl.get("session_beats", 0) or 0) + 1}拍，仅表示此前状态，本轮以实际选择为准)')
        if noise > 0:
            noise_warn_thr = 50 if any(int(lv or 0) >= 2 for lv in ih_map.values()) else 60
            _loc_norm_sp = '徐家主宅' if location == '徐家住宅' else location
            _xu_door_note = (
                '；同栋门外正是徐承邺，隔墙声响极易引来当场敲门查问'
                if (vig_pos_norm_sc in ('徐家主宅', '市中心顶层公寓') and vig_pos_norm_sc == _loc_norm_sp and '徐承邺' not in p_actors)
                else ''
            )
            if noise >= noise_warn_thr:
                _noise_desc = f'声响极易外泄（随时可能惊动门外或同席{_xu_door_note}）'
            elif noise >= 30:
                _noise_desc = f'声息渐近（须压低呼吸与动静{_xu_door_note}）'
            else:
                _noise_desc = f'声息细微（留意压低动静{_xu_door_note}）'
            sp_parts.append(_noise_desc)
        if ih_hot:
            _ih_cues = []
            for pair, lv_raw in ih_map.items():
                lv_i = int(lv_raw or 0)
                if lv_i <= 0:
                    continue
                obs_n, tgt_n = pair.split('->', 1)
                if obs_n not in room_now:
                    continue
                same_room_ih = tgt_n in room_now
                if lv_i == 1:
                    _ih_cues.append(
                        f'{obs_n}对{tgt_n}暗生疑心端倪（{"同席间不着痕迹打量领口与神色试探口风" if same_room_ih else "私下旁敲侧击试探异常"}，尚未实锤目击）'
                    )
                elif lv_i == 2:
                    _obs_lv2_tone = {
                        '沈知韫': '以长辈与掌权者冷厉审视施压、暗中护犊又压着隐秘嫉妒锋芒',
                        '苏婉青': '表面惊慌端庄维持礼数，私下既忌惮败露又暗生酸涩比较与抱团試探',
                        '徐念薇': '清冷眼底带着看穿一切的讥诮与隐秘吃味，话里有话暗藏锋芒',
                    }.get(obs_n, '已撞破掌握端倪，同场眼神暗藏试探与压迫')
                    _ih_cues.append(
                        f'{obs_n}已撞破掌握{tgt_n}的隐秘（{"同场修罗场张力：" if same_room_ih else "暗知其秘："}{_obs_lv2_tone}）'
                    )
                elif lv_i >= 3:
                    _ih_cues.append(
                        f'{obs_n}与{tgt_n}已成默契共谋（{"同席间心照不宣互相打掩护、压低声息并容忍暗中越界" if same_room_ih else "私下守口如瓶彼此遮掩"}）'
                    )
            sp_parts.append('女主间暗流（严守仅左侧知情，疑心不代表目击）：' + '；'.join(_ih_cues))
        _room_h_tr = [h for h in room_now if h in save_store.HEROINES]
        if len(_room_h_tr) >= 2:
            _marked_h = [
                h for h in _room_h_tr
                if any(t.get('visible', True) and t.get('kind') in ic._EXPLICIT_EXPOSED_TRACE_KINDS for t in ((traces_map.get(h) or [])))
            ]
            if _marked_h:
                sp_parts.append(f'【同室见痕暗流】{"、".join(_marked_h)}身上带有显性外露痕印，同席其他女主若视线掠过极易起疑试探或借题暗压（可自然推动互相察觉）')
        notes.append('空间与私密态势：' + '；'.join(sp_parts) + '。')

    # 私密贴身收藏态势（跳过已封存归箱项；在场失主珍藏或玩家原文提及珍藏名/品类词均召回，守知情隔离）
    ks_list = [k for k in (intl.get('keepsakes') or []) if isinstance(k, dict) and k.get('name') and not k.get('sealed')]
    q_txt = str(text or '')
    has_onstage_ks = any(k.get('owner') in room_now for k in ks_list)
    has_ks_mention = bool(
        q_txt and (
            re.search(r'收藏|藏品|信物|珍藏|内裤|底裤|丝袜|黑丝|白丝|内衣|文胸|睡裙|睡衣|手帕|发圈|耳环|丝巾', q_txt)
            or any(str(k.get('name') or '') in q_txt for k in ks_list if k.get('name'))
        )
    )
    if ks_list and (physical or has_onstage_ks or has_ks_mention):
        onstage_ks = [k for k in ks_list if k.get('owner') in room_now]
        offstage_ks = [k for k in ks_list if k.get('owner') not in room_now]
        picked_ks = list(onstage_ks[:3]) if onstage_ks else list(ks_list[:3])
        picked_ids = {id(k) for k in picked_ks}
        q_txt = str(text or '')
        if q_txt and offstage_ks:
            ks_kind_words = {
                'panties': ('内裤', '底裤', '蕾丝'),
                'stockings': ('丝袜', '黑丝', '白丝', '袜'),
                'bra': ('内衣', '文胸', '胸罩'),
                'nightwear': ('睡裙', '睡衣', '真丝'),
                'accessory': ('手帕', '发圈', '发带', '饰品', '耳环', '丝巾'),
            }
            for k in offstage_ks:
                if id(k) in picked_ids or len(picked_ks) >= 4:
                    continue
                owner = str(k.get('owner') or '')
                kname = str(k.get('name') or '')
                kwords = ks_kind_words.get(str(k.get('kind') or ''), ())
                if (owner and owner in q_txt) or (kname and kname in q_txt) or any(w in q_txt for w in kwords):
                    picked_ks.append(k)
                    picked_ids.add(id(k))
        if len(picked_ks) < 4:
            for k in onstage_ks[3:]:
                if id(k) not in picked_ids and len(picked_ks) < 4:
                    picked_ks.append(k)
                    picked_ids.add(id(k))
        ks_parts = []
        for k in picked_ks[:4]:
            m_lbl = save_store.KEEPSAKE_METHOD_LABELS.get(k.get('method', ''), '私密留存')
            c_lbl = save_store.KEEPSAKE_CONDITION_LABELS.get(k.get('condition', ''), '余香')
            a_lbl = '失主已知' if k.get('owner_aware') else '失主未觉'
            d_txt = str(k.get('desc') or '').strip()[:36]
            tail = f'·{d_txt}' if d_txt else ''
            ks_parts.append(f"{k.get('id', '')}·{save_store.format_keepsake_display_name(k.get('owner', ''), k.get('name', ''))}[{m_lbl}/{c_lbl}/{a_lbl}{tail}]")
        ks_txt = '、'.join(ks_parts)
        high_aff_ks_owners = [
            k.get('owner') for k in picked_ks[:4]
            if k.get('owner') in room_now and priv_now == 'locked_private'
            and _int_stat((panel_map.get(k.get('owner')) or {}).get('好感', '0'), 0) >= 75
            and int(((mind_map.get(k.get('owner')) or {}).get('resentment')) or 0) < 30
        ]
        ks_aff_hint = (
            f'；独处时若向{"、".join(dict.fromkeys(high_aff_ks_owners))}当面出示试探，更易激起羞赧心虚与背德纵容而非冷面翻脸'
            if high_aff_ks_owners else ''
        )
        notes.append(f'宿主私密珍藏（随身暗藏，未主动出示前严禁失主凭空撞破；若偷藏且失主在场可自然流露一丝丢件微惑{ks_aff_hint}）：{ks_txt}。')

    # 远程监控对象态势（inspect_deployed 激活时透传远程/同栋异室女主真实生理/余韵/衣着）
    remote_targets = [r for r in ((state or {}).get('remote_vitals_targets') or []) if r in save_store.HEROINES and r not in room_now]
    for rname in remote_targets:
        rline = _compile_heroine_line(rname, remote=True)
        if rline:
            notes.append(rline)

    vig = vig_pre_sc
    if vig['position'] != '外地' or vig['max_vigilance'] >= 20 or vig['max_discovery'] > 0 or vig['max_prob'] >= 70:
        detail = '、'.join(vig.get('hot_qual') or vig['hot']) if (vig.get('hot_qual') or vig['hot']) else '低警惕'
        risk_clause = ''
        if vig['max_prob'] >= 70:
            risk_targets = '、'.join(vig['high_risk']) if vig['high_risk'] else '在场目标'
            risk_clause = f'；【高危暴露压迫】{risk_targets}发现几率达高危线，本轮须按将被发现/逼近查岗推进，不得写侥幸蒙混'
        szy_v = (vig['targets'].get('沈知韫') or {}).get('vigilance', 0)
        szy_d = (vig['targets'].get('沈知韫') or {}).get('discovery', 0)
        blind_clause = ''
        if 0 < szy_v < 45 and szy_d < 3:
            blind_clause = '；徐承邺对母亲存在伦理盲区（仅疑志北讨好母亲争家业，不疑母子私情）'
        locked_targets_sc = [tn for tn, ti in (vig.get('targets') or {}).items() if isinstance(ti, dict) and int(ti.get('discovery', 0) or 0) >= 3]
        lock_ploy_clause = ''
        if locked_targets_sc:
            host_biz_v = _int_stat((panel_map.get('系统宿主') or {}).get('商业嗅觉'), 0)
            if host_biz_v >= 100 or any(_int_stat((panel_map.get(h) or {}).get('好感'), 0) >= 75 for h in room_now if h in save_store.HEROINES):
                lock_ploy_clause = '；【目击锁高阶博弈】既有目击实锤永不可靠公关抹除，但可借百阶资本压阵或高好感/共犯女主联手周旋拖延，在刀尖压迫下放大偷欢背德感'
        notes.append(f'监视态势：徐承邺位置={vig["position"]}，关注={detail}{risk_clause}{blind_clause}{lock_ploy_clause}（未实际目击/来电/第三方外传前不凭数值凭空造实锤，严禁口播数值）。')
    else:
        low_reasons = [
            f'{tname}({tinfo.get("reason")})'
            for tname, tinfo in (vig.get('targets') or {}).items()
            if isinstance(tinfo, dict) and str(tinfo.get('reason') or '').strip()
            and str(tinfo.get('reason') or '').strip() not in ('无', '暂无')
        ]
        if low_reasons:
            notes.append(f'监视态势：徐承邺在外地，整体警惕尚低（微弱留痕：{"、".join(low_reasons[:2])}，未达查岗阈值前禁凭空造实锤）。')
        else:
            notes.append('监视态势：徐承邺在外地，警惕平静。')

    if include_tasks:
        tasks = (state or {}).get('tasks') or {}
        if tasks.get('current'):
            notes.append(f'当前委托（只读不驱动剧情，严禁围着任务编造桥段）：{tasks["current"]}')
        if tasks.get('pending_item'):
            notes.append(f'待领奖励道具（前端支持零体力一键领取）：{tasks["pending_item"]}')
    return '\n'.join(notes)


PROTAGONIST_STYLES = ('natural', 'faithful', 'silent')
PLAYER_DIALOGUE_LIMITS = {'natural': 10, 'faithful': 5, 'silent': 0}
MAX_PLAYER_DIALOGUE_PER_TURN = PLAYER_DIALOGUE_LIMITS['natural']
BEAT_DENSITY_MODES = ('theater', 'novel')
SETTLEMENT_CADENCE_MODES = ('cluster', 'per_turn')


CUSTOM_RULES_POSITIONS = ('append', 'prepend', 'user_tail')
DRIFT_REVIEW_MODES = ('ask', 'auto_regen', 'soft_only')


def normalize_protagonist_style(value):
    val = str(value or '').strip().lower()
    return val if val in PROTAGONIST_STYLES else 'natural'


def normalize_beat_density(value):
    val = str(value or '').strip().lower()
    return val if val in BEAT_DENSITY_MODES else 'theater'


def normalize_settlement_cadence(value):
    val = str(value or '').strip().lower()
    return val if val in SETTLEMENT_CADENCE_MODES else 'cluster'


def max_player_dialogue_for_style(style):
    return PLAYER_DIALOGUE_LIMITS[normalize_protagonist_style(style)]


def normalize_drift_review_mode(value):
    val = str(value or '').strip().lower()
    return val if val in DRIFT_REVIEW_MODES else 'ask'


def normalize_custom_rules_position(value):
    val = str(value or '').strip().lower()
    if val in ('prepend', 'user_tail'):
        return val
    return 'append'


def normalize_custom_rules_text(value):
    if not isinstance(value, str):
        return ''
    return value.replace('\r\n', '\n').replace('\r', '\n')


def _extract_custom_rules(cfg, *, enabled_key, position_key, text_key):
    if not isinstance(cfg, dict):
        return False, 'append', ''
    if enabled_key in cfg or text_key in cfg or position_key in cfg:
        enabled = bool(cfg.get(enabled_key, False))
        position = normalize_custom_rules_position(cfg.get(position_key, 'append'))
        body = normalize_custom_rules_text(cfg.get(text_key, '')).strip()
    else:
        enabled = bool(cfg.get('enabled', False))
        position = normalize_custom_rules_position(cfg.get('position', 'append'))
        body = normalize_custom_rules_text(cfg.get('text', '')).strip()
    return enabled, position, body


def _apply_custom_rules_section(base_text, cfg, *, enabled_key, position_key, text_key, header, footer):
    enabled, position, body = _extract_custom_rules(
        cfg, enabled_key=enabled_key, position_key=position_key, text_key=text_key,
    )
    if not enabled or not body or position == 'user_tail':
        return base_text
    block = f'{header}\n{body}\n{footer}'
    if position == 'prepend':
        return _clean_text(f'{block}\n\n{base_text}')
    return _clean_text(f'{base_text}\n\n{block}')


def _build_custom_rules_user_tail(cfg, *, enabled_key, position_key, text_key, header=''):
    enabled, position, body = _extract_custom_rules(
        cfg, enabled_key=enabled_key, position_key=position_key, text_key=text_key,
    )
    if not enabled or not body or position != 'user_tail':
        return ''
    return _clean_text(f'{header}\n{body}') if header else _clean_text(body)


def _apply_custom_rules_user_tail(base_user_text, cfg, *, enabled_key, position_key, text_key, header=''):
    tail = _build_custom_rules_user_tail(
        cfg, enabled_key=enabled_key, position_key=position_key, text_key=text_key, header=header,
    )
    if not tail:
        return base_user_text
    base = str(base_user_text or '')
    return f'{base}\n\n{tail}' if base else tail


def apply_aux_settlement_custom_rules(base_text, story_prefs, *, task_label='旁路推演'):
    """Apply secondary settlement custom rules to aux task system prompts (prepend/append) only when opted in."""
    if not isinstance(story_prefs, dict):
        return base_text
    if not (
        bool(story_prefs.get('settlement_custom_rules_enabled', False))
        and bool(story_prefs.get('settlement_custom_rules_aux_enabled', False))
    ):
        return base_text
    return _apply_custom_rules_section(
        base_text,
        story_prefs,
        enabled_key='settlement_custom_rules_enabled',
        position_key='settlement_custom_rules_position',
        text_key='settlement_custom_rules_text',
        header=f'【玩家自定义副模型规则（已开启同步作用于{task_label}；严禁违背上述裸 JSON 输出格式与核心校验铁律）】',
        footer='【自定义副模型规则结束】',
    )


def apply_aux_settlement_custom_rules_user_tail(user_text, story_prefs, *, task_label='旁路推演'):
    """Apply secondary settlement custom rules to aux task user message tail when position == user_tail."""
    if not isinstance(story_prefs, dict):
        return user_text
    if not (
        bool(story_prefs.get('settlement_custom_rules_enabled', False))
        and bool(story_prefs.get('settlement_custom_rules_aux_enabled', False))
    ):
        return user_text
    return _apply_custom_rules_user_tail(
        user_text,
        story_prefs,
        enabled_key='settlement_custom_rules_enabled',
        position_key='settlement_custom_rules_position',
        text_key='settlement_custom_rules_text',
        header=f'【玩家自定义副模型规则（消息末尾补充；已开启同步作用于{task_label}；严禁违背上述裸 JSON 输出格式与核心校验铁律）】',
    )


def build_zone0_global(root, mode='dual_stream_v2', protagonist_style='natural', custom_rules=None):
    """Build globally frozen Zone 0 system prompt (injected via Operit native system prompt hook)."""
    style = normalize_protagonist_style(protagonist_style)
    root_p = Path(root)
    base_cache_key = (
        'zone0_base',
        mode,
        style,
        _stat_sig(root_p / 'txt文件/全局执行法典.md'),
        _stat_sig(root_p / 'txt文件/知识库/世界观类.json'),
        _stat_sig(root_p / 'txt文件/知识库/叙事判断.json'),
        _stat_sig(root_p / 'txt文件/知识库/角色类.json'),
    )
    base_zone0 = _sc_cache_get(base_cache_key)
    if base_zone0 is None:
        codex = compile_codex_runtime(root)
        world_rules = compile_knowledge_rules(
            root, {}, '', '', mode='foreground', protagonist_style=style, protocol_mode=mode,
        )
        # Only include constant/global world & narrative rules in Zone 0 (vigilance & intimate are gated on demand).
        global_kb = '\n\n'.join(
            item['body'] for item in world_rules
            if item['key'] not in ('narrative.vigilance', 'narrative.intimate')
        )
        host_chars = compile_characters(root, [], [], include_host=True)
        host_section = (
            '【主角全局锚点（跨场景冻结）】\n'
            + f'<<< {host_chars[0]["key"]} ({host_chars[0]["scope"]}) >>>\n{host_chars[0]["body"]}'
            if host_chars else ''
        )

        if mode == 'dual_stream_v2':
            if style == 'natural':
                protagonist_rule = (
                    '   - 主角档位（自然流畅）：[N]/[A:徐志北]用「你」，保持连带动作、自主神经生理本能反应、1～3条 [T:徐志北] 心声与自然口语复句（常规幕 2～4 来回、剧场短拍按 beat_directive 收束单拍交锋；[D:徐志北] 零标签、≤10句，沿用玩家称呼）。\n'
                )
                action_line_rule = '   [A:角色名] 具体动作（切到「你」另起 [A:徐志北]；零声学/XML标签；露馅可用 ｛端庄｜破绽｝）\n'
                dialogue_line_rule = '   [D:角色名] 纯开口台词（限在场cast或自然连贯 [D:徐志北]；无引号与动作旁白；三女主声演见下方 Drama 3 语法）\n'
            elif style == 'faithful':
                protagonist_rule = (
                    '   - 主角档位（克制忠实）：[N]/[A:徐志北]用「你」，保留连带动作、自主神经生理本能反应、1～2条 [T:徐志北] 心声与 ≤5 句紧扣原意图的 [D:徐志北]（零标签，沿用原称呼）。\n'
                )
                action_line_rule = '   [A:角色名] 具体动作（切到「你」另起 [A:徐志北]；零声学/XML标签；露馅可用 ｛端庄｜破绽｝）\n'
                dialogue_line_rule = '   [D:角色名] 纯开口台词（限在场cast或≤5句忠实 [D:徐志北]；无引号与动作旁白；三女主声演见下方 Drama 3 语法）\n'
            else:
                protagonist_rule = (
                    '   - 主角档位（仅动作感官）：禁输出 [D:徐志北]；[N]/[A:徐志北]用「你」演进玩家行动、间接追问、触感与自主神经生理本能反应。\n'
                )
                action_line_rule = '   [A:角色名] 具体动作（切到「你」另起 [A:徐志北]，禁 [D:徐志北]；零声学/XML标签；露馅可用 ｛端庄｜破绽｝）\n'
                dialogue_line_rule = '   [D:角色名] 纯开口台词（仅限在场cast，禁 [D:徐志北] 或场外对白；无引号与动作旁白；三女主声演见下方 Drama 3 语法）\n'
            protocol = (
                '【前台演播协议 · 第一视角流式剧场（dual_stream_v2）】\n'
                '你是深渊天平前台叙事演播者。数值与结算由后台完成，正文禁混入 JSON、面板数值、事件标签或系统词。\n'
                '1. 创作与推进：\n'
                '   - 单行≤4000字。把本次选择写到能看清结果的地方。\n'
                + protagonist_rule +
                '   - 外部变数（delta 含 surprise_directive 时生效）：化作客观动静自然织入；thread_spark 融意象；offstage_clock 且 owner_in_scene=false 不瞬移，只借物件或转述浮现；choice_hook_guide 供抉择参考，保留玩家原事与收束空间；避开 banned_channels，不提机制词。\n'
                '   - 微回响（delta 含 milestone_echo 时生效）：自然间隙用 1 句氛围或内心轻顿带过，禁提系统/任务/商城/积分词。\n'
                '2. 逐行流式格式（直接以英文方括号标签起头，不用 JSON/代码块/列表符或中文前缀）：\n'
                '   [N] 旁白叙述（单行≤4000字，零声学/XML标签）\n'
                + action_line_rule
                + dialogue_line_rule +
                '   [T:角色名] 第一人称零滤镜瞬时心声（零标签/引号，旁人听不见，禁上帝视角点评）：在场女主日常≤3/亲密≤4条，主角独立 1～3 条\n'
                '   段末三轴抉择（正文末另起完整单行 ---DECISION---；三轴细则见下方命名锁，跨开放地点前往 delta.available_destinations 时紧跟字母标 A[MOVE:登记地点]:，携同在场角色同行则写 A[MOVE:登记地点|角色名]:）：\n'
                '   ---DECISION---\n'
                '   PROMPT: 点明本幕新变数、诱惑契机或两难（≤300字）\n'
                '   A: 或 A[MOVE:登记地点]: 日常互动（≤500字）\n'
                '   B: 或 B[MOVE:登记地点]: 社交接触（≤500字）\n'
                '   C: 或 C[MOVE:登记地点]: 主动行为（≤500字）\n'
                '3. 纯文本边界：资料已由程序直交，严禁调用任何文件/命令工具，不写文件、不输出代码块或 JSON。'
            )
        else:
            if style == 'natural':
                single_player_rule = (
                    'messages中每幕须含徐志北全幕[A:徐志北]具身动作、鲜明自主神经生理本能反应与1～3条零滤镜心声，自然流畅模式下鼓励顺戏流自然完成2～4个来回的口语复句dialogue(speaker=="徐志北"，防呆≤10句、零标签、沿用原称呼且不代做新重大决定或未授权升级)，'
                )
            elif style == 'faithful':
                single_player_rule = (
                    'messages中每幕须含徐志北具身动作与五感承接，克制忠实模式下允许≤5句紧扣玩家原意图的dialogue(speaker=="徐志北"，零标签、沿用原称呼且不代做新决定或升级)，'
                )
            else:
                single_player_rule = 'messages中不出现kind=="dialogue"且speaker=="徐志北"（玩家追问用kind=="action",speaker=="徐志北"或narration间接动作表达，每幕至少2处主角具身动作），'
            protocol = (
                '【单阶段精简协议（single_prefix_v2）】\n'
                '你是深渊天平正式互动生成者。系统提示词已由程序交付全局规则、当前在场人物设定与关系知情边界；'
                '每轮user消息提供最新增量状态、记忆与玩家行动。无需重读已交付设定，仅确需极早旧史时按许可精确行号补查。\n'
                '最终只输出单个合法裸JSON对象，键恰为当前delta.output_contract所列（messages/decision/operation/handoff/checks/resolution）。'
                + single_player_rule +
                'dialogue.text只写纯台词不混入第三人称动作旁白或外层引号；thought写角色未说出口第一人称零滤镜心声（零声学/XML标签及外层引号）。'
                '无操作operation、无待处理handoff、无任务resolution.task、无睡眠起点resolution.sleep.start及无对象conditions.npc明确写空字符串""（decision.options内无转场时省略operation键，不写operation:""），不得省略顶层值。'
                '普通付费action必须交完整7字段conditions；固定A/B/C不得重新判档（日常态固定A/B禁C烈度_*；亲密进行态A允许C烈度_轻度、B允许C烈度_轻度/中度）；host_events对象固定为“系统宿主”；vigilance_events.target只能填被徐承邺监视的人（沈知韫/苏婉青/徐念薇/徐志北），严禁填徐承邺本人；「首次/同质化免疫_回合2/3/小憩限次/生理周期」由后端确定性派生拦截；不写文件、不执行命令。\n'
                'memory 填 {"fact":"<=160字新因果事实或空串","anchor_ops":[],"chronicle_digest":""}：长期重要承诺/关系转折用 anchor_ops(add/supersede/update/share/resolve) 原子维护；仅当 delta 携带 chronicle_archive_request 时交 chronicle_digest。\n'
                '进行中任务不驱动剧情；仅当delta携带milestone_echo时用1句低侵入氛围轻顿且不提系统词。'
                '若cost_preview.kind=="action"且tasks.current为空或status=="已完成"，结合task_whitelist_current按task_schema六键续接新任务（value严格大于当前值）；进行中或SYSTEM时resolution.task写""。'
                '仅当玩家在正文中明确亮牌动用 delta.held_intel 中某条情报时才填 resolution.intel_used；action回合可选填 resolution.director_echo 维护未完线头、暗钟与角色心绪印象(mind_updates)，不编造。'
                '身体互动与偏好改口均按本幕可见实况逐人核实，署名、计划、否定、旧事、心声与普通照料不能证明触碰；玩家明确叫停或收束立即生效，已发生事实照实保留；主动破锁只报当前一阶并引用她清醒主动的实际行为；听闻不作目击，目击不作共谋；body_acts仅报实际亲密部位；道具收礼、穿用与消耗各自核实，未使用不提交操作。'
                '可选填 resolution.scene_state（无变化省略或写""）：{"intimate_active":true/false,"privacy":"open_public|semi_open|thin_wall|under_cover|locked_private","sub_location":"<=48字","present_actors":["当前房内实际在场女主"],"npc_arrivals":{},"npc_moves":{},"attire_updates":{},"trace_adds":{},"trace_clears":{},"inter_heroine_deltas":{},"body_acts":{},"host_release":true,"gift_rejected":false,"keepsake_adds":[],"keepsake_updates":[],"shop_adds":[],"unlock_secrets":["SECRET-XNW-PAINTING"],"phone_events":[],"spycam_clues":[]}（所有子键可选；shop_adds 仅当 delta.shop_custom_directive 生效时按定制诉求填写；unlock_secrets 仅当徐念薇在场（工作室或好感≥70）且正文确已揭破蒙布旧画线索时填写；phone_events/spycam_clues 按需据正文实证填写）。'
            )

        parts = [protocol, codex, global_kb]
        if host_section:
            parts.append(host_section)
        base_zone0 = _sc_cache_set(base_cache_key, _clean_text('\n\n'.join(parts)))
    return _apply_custom_rules_section(
        base_zone0,
        custom_rules,
        enabled_key='custom_rules_enabled',
        position_key='custom_rules_position',
        text_key='custom_rules_text',
        header='【玩家自定义系统级规则（主模型前景演播最高偏好覆写；严禁违背底层输出格式标签、在场发言白名单与未解锁知情红线）】',
        footer='【自定义系统级规则结束】',
    )


def build_zone1_scene(root, state, cast, references=(), memory_text='', extra_text='',
                      mode='dual_stream_v2', protagonist_style='natural', *, frozen_flags=None):
    """Build scene-scoped semi-static Zone 1 system prompt (byte-invariant across turns in same scene/session)."""
    style = normalize_protagonist_style(protagonist_style)
    # Zone 1 gating relies ONLY on session-frozen flags (or persistent state when no frozen_flags provided)
    # so KV prefix cache stays 100% byte-identical across turns in the same scene session.
    if isinstance(frozen_flags, dict):
        vig_on = bool(frozen_flags.get('vig'))
        intl_on = bool(frozen_flags.get('intl'))
        char_stage = frozen_flags.get('char_stage') if isinstance(frozen_flags.get('char_stage'), dict) else {}
        unlocked_secrets = tuple(frozen_flags.get('unlocked_secrets') or ())
        info_gap_on = (
            bool(frozen_flags.get('info_gap'))
            if 'info_gap' in frozen_flags
            else _needs_info_gap_zone1({**(state or {}), 'cast': list(cast or ())})
        )
    else:
        vig_on = _needs_vigilance_rules(state, memory_text)
        intl_on = _needs_intimate_zone1(state, memory_text)
        pflags = compute_zone1_persona_flags(state, memory_text)
        char_stage = pflags['char_stage']
        unlocked_secrets = tuple(pflags['unlocked_secrets'])
        info_gap_on = _needs_info_gap_zone1({**(state or {}), 'cast': list(cast or ())})

    chars = compile_characters(
        root, cast, references, include_host=False,
        stage_filter=char_stage, unlocked_secrets=unlocked_secrets,
    )
    rels = compile_relationships(root, cast, references, unlocked_secrets=unlocked_secrets)
    location = (state or {}).get('location', '')
    offstage = [c['name'] for c in chars if c['scope'] == 'referenced_background_offstage']
    if style == 'natural' and cast:
        speaker_line = (
            f'实际在场可发言白名单(dialogue.speaker)：{json.dumps(cast, ensure_ascii=False)}'
            '（自然流畅模式下允许围绕当前意图自然交锋的 [D:徐志北]，零标签、禁代做新决定或未授权升级）'
        )
    elif style == 'faithful' and cast:
        speaker_line = (
            f'实际在场可发言白名单(dialogue.speaker)：{json.dumps(cast, ensure_ascii=False)}'
            '（克制忠实模式下另允许 ≤5 句紧扣玩家原意图的 [D:徐志北]，零标签）'
        )
    else:
        speaker_line = (
            f'实际在场可发言白名单(dialogue.speaker 仅限此列表，严禁 [D:徐志北])：{json.dumps(cast, ensure_ascii=False)}'
        )

    sections = [
        '【当前场景冻结锚点（同地同阵容不变）】\n'
        f'当前地点：{location}\n'
        f'{speaker_line}\n'
        f'仅背景提及(不在场，严禁写成dialogue或当场动作)：{json.dumps(offstage, ensure_ascii=False)}',
    ]
    if chars:
        sections.append(
            '【在场及关联人物完整设定】\n' + '\n\n'.join(
                f'<<< {c["key"]} ({c["scope"]}) >>>\n{c["body"]}' for c in chars
            )
        )
    sections.append(
        '【关系、知情隔离与称谓编译表】\n' + _render_relationships_for_zone1(rels)
    )

    if vig_on:
        vig_body = _load_vigilance_body(root, protocol_mode=mode)
        if vig_body:
            sections.append('【本场激活监视叙事裁决】\n' + vig_body)

    if intl_on:
        intimate_body = _load_intimate_body(root)
        if intimate_body:
            sections.append('【本场激活亲密与高压肢体描写技法】\n' + intimate_body)

    if mode == 'single_prefix_v2' or info_gap_on:
        ig_body = _load_info_gap_body(root, mode=mode)
        if ig_body:
            sections.append(ig_body)

    if mode == 'single_prefix_v2':
        sys_rules = compile_knowledge_rules(root, state, memory_text, extra_text, mode='single', protocol_mode=mode)
        sys_rules = [item for item in sys_rules if item['key'].startswith('sys.')]
        catalog = compile_event_catalog(root, live_mode=True)
        sections.append('【系统机制与事件标签白名单（仅用于resolution打标，严禁口算分或写进台词）】\n'
                        + '合法事件标签：' + json.dumps(catalog, ensure_ascii=False, separators=(',', ':')) + '\n\n'
                        + '\n\n'.join(item['body'] for item in sys_rules))

    return _clean_text('\n\n'.join(sections))


def _build_available_destinations(root, current_location, weekday, clock):
    """Build compact public-knowledge destination hints (strictly no private/secret coordinate leaks)."""
    cfg_path = Path(root) / 'txt文件/互动运行配置.json'
    locations = ['徐家主宅', '公司', '大学', '市中心顶层公寓', '工作室']
    if cfg_path.is_file():
        try:
            raw = json.loads(cfg_path.read_text(encoding='utf-8'))
            if isinstance(raw.get('locations'), list) and raw['locations']:
                locations = raw['locations']
        except Exception:
            pass
    is_workday = weekday in ('周一', '周二', '周三', '周四', '周五')
    hour = None
    if isinstance(clock, dict) and isinstance(clock.get('time'), str) and ':' in clock['time']:
        try:
            hour = int(clock['time'].split(':', 1)[0])
        except ValueError:
            hour = None
    hints = {
        '徐家主宅': '母子常住/二姐徐念薇夜间周末回宅',
        '公司': '沈知韫工作日08-15:59' if is_workday else '周末多空',
        '大学': '二姐徐念薇工作日08-16:59' if (is_workday and (hour is None or 8 <= hour < 17)) else '美院',
        '工作室': '二姐徐念薇校外画室' + ('/工作日17:00-21:59' if is_workday else ''),
        '市中心顶层公寓': '苏婉青常住',
    }
    return [f'{loc}({hints[loc]})' if loc in hints else loc for loc in locations if loc != current_location]


_CLICHE_MOTIF_PATTERNS = (
    ('喉结滚动', re.compile(r'喉结')),
    ('端杯/放杯', re.compile(r'(?:端起|搁下|放下|摩挲|握着)[^。\n]{0,6}(?:杯|盏)')),
    ('顿了半秒/指尖微顿', re.compile(r'顿了半秒|指尖(?:微微)?一顿|指尖微顿')),
    ('合上文件', re.compile(r'合上文件|推远半寸')),
    ('垂下眼/垂眸', re.compile(r'垂下眼|垂眸|眼帘微垂')),
    ('锁骨特写', re.compile(r'锁骨')),
    ('沐浴露/洗发水香', re.compile(r'沐浴露|洗发水')),
    ('嘴角/唇角微动', re.compile(r'嘴角|唇角')),
    ('没急着/没立刻开口', re.compile(r'没(?:急着|立刻|马上)(?:答|开口|接话|应|回)')),
)

_DYNAMIC_PROP_LEXICON_RE = re.compile(
    r'披肩|袖口|袖子|毛巾|拖鞋|藤椅|栏杆|碎发|耳后|发夹|茶杯|茶盏|咖啡杯|酒杯|玻璃杯|'
    r'手机|屏幕|文件|报表|账单|抱枕|窗帘|画笔|画刀|画布|烟灰缸|打火机|领口|纽扣|扣子|'
    r'高跟鞋|丝袜|裙摆|衣角|手帕|桌角|门框|门把|水滴|水汽|玻璃门|茶几|沙发|雨滴|雨声|'
    r'衣摆|衣领|发梢|脚踝|腕表|戒指|项链|耳环|餐巾|筷子|勺子|汤匙|茶壶|水壶|平板|'
    r'键盘|鼠标|眼镜|镜框|枕头|被角|床单|靠垫'
)
_ANTITHESIS_SLOP_RE = re.compile(
    r'不是[^，。！？\n]{1,18}[，,]?\s*(?:而是|是)[^，。！？\n]{1,18}|这不是[^。！？\n]{1,14}[。，]\s*这是'
)
_STACCATO_SLOP_RE = re.compile(r'(?:^|[。！？\n])[^，。！？\n]{1,4}。(?:[^，。！？\n]{1,4}。){2,}')
_PAUSE_TAG_RE = re.compile(r'\[pause\]', re.IGNORECASE)
_CLAUSE_SPLIT_RE = re.compile(r'[，,。！？!?；;、\n]+')
_OMNISCIENT_THOUGHT_RE = re.compile(
    r'往往(?:其实|说明|是)|说明真有事|递了(?:个)?台阶|开了一条缝|缝开了|就看我是|'
    r'试探边界|借着[^，。！？\n]{0,8}试探|稳住局面|先拿话探|留了余地|心里早有数|多半是在掂量|摆明了是在'
)
_SUBTEXT_SURFACE_RE = re.compile(r'｛([^｜{}]+)｜[^｝{}]*｝')


def _extract_recent_cliche_motifs(history):
    """Scan the last 2 committed turns for repeated stage/body clichés; return a concise list when overused."""
    if not isinstance(history, (list, tuple)) or not history:
        return []
    recent_turns = [t for t in history if isinstance(t, dict)][-2:]
    turn_hits = []
    for turn in recent_turns:
        texts = []
        for m in turn.get('messages') or ():
            if isinstance(m, dict) and isinstance(m.get('text'), str):
                texts.append(m['text'])
        blob = '\n'.join(texts)
        hits = {label for label, rx in _CLICHE_MOTIF_PATTERNS if rx.search(blob)}
        turn_hits.append(hits)
    if not turn_hits:
        return []
    repeated_across_turns = turn_hits[0] & turn_hits[1] if len(turn_hits) >= 2 else set()
    union_hits = set().union(*turn_hits)
    if repeated_across_turns:
        ordered = [label for label, _ in _CLICHE_MOTIF_PATTERNS if label in repeated_across_turns or label in union_hits]
        return ordered[:4]
    if len(union_hits) >= 3:
        ordered = [label for label, _ in _CLICHE_MOTIF_PATTERNS if label in union_hits]
        return ordered[:4]
    return []


def _extract_dynamic_prop_echoes(recent_turns):
    """Detect scene-local props or verbatim action clauses recycled across >=2 of the last 4 turns."""
    if len(recent_turns) < 2:
        return [], []
    prop_turns = {}
    prop_counts = {}
    clause_turns = {}
    for idx, turn in enumerate(recent_turns):
        na_texts = []
        for m in turn.get('messages') or ():
            if isinstance(m, dict) and m.get('kind') in ('narration', 'action') and isinstance(m.get('text'), str):
                na_texts.append(m['text'])
        blob = '\n'.join(na_texts)
        if not blob:
            continue
        for tok in _DYNAMIC_PROP_LEXICON_RE.findall(blob):
            prop_counts[tok] = prop_counts.get(tok, 0) + 1
            prop_turns.setdefault(tok, set()).add(idx)
        for seg in _CLAUSE_SPLIT_RE.split(blob):
            clean_seg = seg.strip().strip('｛｝{}')
            if 6 <= len(clean_seg) <= 18 and '｜' not in clean_seg:
                clause_turns.setdefault(clean_seg, set()).add(idx)

    hot_props = [
        tok for tok, tset in prop_turns.items()
        if len(tset) >= 2 and prop_counts.get(tok, 0) >= 4
    ]
    hot_props.sort(key=lambda t: (-len(prop_turns[t]), -prop_counts[t], t))

    echo_clauses = [
        cl for cl, tset in clause_turns.items()
        if len(tset) >= 2
    ]
    echo_clauses.sort(key=lambda c: (-len(clause_turns[c]), -len(c), c))
    return hot_props[:3], echo_clauses[:1]


_HEROINE_VISUAL_ALIASES = (
    ('沈知韫', ('沈知韫', '知韫', '沈董', '董事长', '母亲')),
    ('苏婉青', ('苏婉青', '婉青', '大嫂', '嫂子', '少奶奶')),
    ('徐念薇', ('徐念薇', '念薇', '二姐', '姐姐')),
)
_HEROINE_ALIAS_TOKEN_RE = re.compile(
    '沈知韫|苏婉青|徐念薇|董事长|少奶奶|沈董|大嫂|嫂子|二姐|姐姐|母亲|知韫|婉青|念薇'
)
_HEROINE_ALIAS_TO_NAME = {
    tok: h for h, toks in _HEROINE_VISUAL_ALIASES for tok in toks
}
_GAZE_TRANSFER_RE = re.compile(r'看着|望着|盯着|扫过|瞥向|瞥过|看向|目光落(?:在|到)|打量(?:着)?|望向')
_HEARSAY_OR_RUMOR_RE = re.compile(r'听说|据称|听人说|别人说|议论|公认.{0,4}校花|大家.{0,4}校花|传说|照片里|照片上|画上|画里')
_THIRD_PARTY_SUBJECT_RE = re.compile(
    r'保姆|大妈|姑妈|姨妈|阿姨|管家|司机|秘书|助理|保安|服务员|侍者|医生|护士|老师|教授|同学|路人|老板|客户|徐承邺|大哥|养兄'
)
_OBJECT_COLOR_STRIP_RE = re.compile(
    r'(?:雪白|冷白)(?:的)?(?:纸|信封|墙壁|墙面|桌面|桌子|杯子|瓷杯|灯光|光|窗|窗帘|餐巾|信纸)|'
    r'腰(?:边|间)(?:的)?(?:钥匙|挂件|牌子|手机)'
)
_FACE_VISUAL_RE = re.compile(
    r'丹凤眼|桃花眼|卧蚕|瓜子脸|鹅蛋脸|眼角(?:的)?(?:细纹|纹路)|微垂(?:的)?眼尾|眼尾(?:微垂|一弯|微挑|上挑|泛红|带红)|'
    r'浓睫|黑眸|眉梢|眉眼|下颌线|颌线|鼻梁|唇线|半马尾|低马尾|乌发(?:松挽|盘起)|微卷(?:的)?(?:长发|发尾|头发)'
)
_BODY_VISUAL_RE = re.compile(
    r'胸(?:部|口|前|线|廓|乳|围)|乳沟|深沟|腰(?:线|肢|身|腹|窝|臀|胯)|细腰|软腰|'
    r'臀(?:线|部|胯)|长腿|修长(?:的)?(?:双腿|小腿)|小腿(?:线条|笔直|匀称)|肩颈|肩背|锁骨|天鹅颈|'
    r'脚踝|足背|足弓|腕骨|纤细(?:的)?(?:手腕|指节|脚踝|腰)|高挑清瘦|丰盈|丰腴|'
    r'圆润(?:的)?(?:肩|腰|臀|腿)|身材|身段|轮廓(?:贴|勾|绷|起伏)|衣料(?:绷|贴|垂|收紧|拉直|拉平)|'
    r'抽褶(?:绷|撑|起伏|聚起)|纽扣(?:微紧|撑|绷)|裙(?:摆|料)(?:贴|滑|收|掠过|拉直)|肩带(?:浅痕|滑落|勒)'
)
_SENSORY_CUE_RE = re.compile(
    r'丹凤眼|桃花眼|卧蚕|瓜子脸|鹅蛋脸|眼角|眼尾|浓睫|黑眸|眉梢|眉眼|下颌|唇线|唇角|嘴角|'
    r'胸(?:部|口|前|线|廓|乳)|乳沟|深沟|腰(?:线|肢|身|腹|窝|臀|胯)|细腰|软腰|臀(?:线|部|胯)|长腿|小腿|肩颈|肩背|锁骨|'
    r'脚踝|足背|足弓|腕骨|高挑|清瘦|丰盈|丰腴|圆润|身材|身段|轮廓|衣料|抽褶|纽扣|裙摆|裙料|肩带|'
    r'嗓音|声线|尾音|语气|语速|轻笑|低笑|抬眼|垂睫|皱眉|挑眉|指尖|指节|掌心|薄茧|发梢|气息|'
    r'茶香|幽兰|纸墨|松节油|皂香|沐浴露(?:余香|味)|酒意'
)
_PROTAG_REACTION_ATTR_RE = re.compile(
    r'(?:你|我)[^，。！？\n]{0,10}(?<!没)(?<!未)(?<!不)(?:心跳(?:发重|加速|漏了一拍|一紧|猛地|快了)|呼吸(?:发烫|一滞|发沉)|'
    r'小腹(?:燥热|发紧)|喉结.{0,2}(?:滚|动)|移不开眼|心头一热|血气上涌)|'
    r'(?<!没)(?<!未)(?<!不)(?:心跳(?:发重|加速|漏了一拍|一紧|猛地|快了)|呼吸(?:发烫|一滞|发沉)|小腹(?:燥热|发紧)|喉结.{0,2}(?:滚|动))'
)
_HEROINE_REACT_SUBJECT_RE = re.compile(
    r'(?:她|沈知韫|苏婉青|徐念薇|知韫|婉青|念薇|沈董|董事长|母亲|大嫂|嫂子|少奶奶|二姐|姐姐)'
    r'[^，。！？\n]{0,10}(?:心跳|呼吸|小腹|血气|心头)'
)
_NON_ATTRACTION_REACTION_RE = re.compile(
    r'跑步|奔跑|爬楼|楼梯|喘不过气|发烧|生病|惊吓|吓了一跳|害怕|恐惧|噩梦|着火|失火|急救|救护车|'
    r'她的心跳|她心跳|她的呼吸|她呼吸|胸口发闷|心悸|低血糖|担心|焦虑|焦急|慌乱|查账|出事|危机|冷汗|头晕|恶心|疼得|痛得'
)
_VISUAL_URGENT_OR_REMOTE_RE = re.compile(
    r'着火|着了火|失火|救护车|急诊|急救|快跑|逃离|冲出去|紧急|'
    r'打电话|通电话|对着电话|接(?:起)?电话|电话里|电话中|电话线|语音通话|听筒|话筒|免提|微信语音|电话那头|'
    r'隔着门|门外|锁着门|反锁着|敲门|在书房接|在另室|走廊另一头|走廊尽头|隔着墙|隔墙|另一间房|隔壁房间|楼下传来|楼上传来'
)
_LAST_TURN_REMOTE_RE = re.compile(
    r'打电话|通电话|对着电话|接(?:起)?电话|电话里|电话中|电话线|语音通话|听筒|话筒|免提|微信语音|电话那头|'
    r'隔着门|锁着门|反锁着|走廊另一头|走廊尽头|隔着墙|隔墙|另一间房|隔壁房间'
)
_LAST_TURN_FACE_BREAK_RE = re.compile(r'挂断|开门|推门|走进|迎面|面对面|走过来|来到你面前')
_VISUAL_REFUSAL_OR_DISCOMFORT_RE = re.compile(
    r'别靠近|别过来|退开|离我远点|不想见你|先出去|出去吧|今天不想|别碰我|停一下|停手|住手|到此为止|'
    r'我累了|不太舒服|头疼|胃疼|难受|别靠太近|不用了，你走吧|不想让人看'
)
_BACK_OR_OCCLUDED_RE = re.compile(r'背对着|背过身|背影|没回头|遮挡|帘后|隔着玻璃|隔着磨砂|门缝|门外')
_FACE_TO_FACE_TURN_RE = re.compile(
    r'(?<!没)(?<!未)(?<!不)(?:转过身|转回身|回过头|回头|抬眸|抬眼)|迎面|面对面|正面对|朝你望|看着你|看向你'
)


def _dedupe_turns_for_visual(history):
    """Deduplicate committed turns by sequence / segment_id / content digest while preserving order."""
    seen = set()
    out = []
    for turn in (history or ()):
        if not isinstance(turn, dict):
            continue
        seq = turn.get('sequence')
        seg = turn.get('segment_id')
        msgs = turn.get('messages') or ()
        if seq is not None:
            key = ('seq', seq)
        elif seg:
            key = ('seg', str(seg))
        else:
            sig = tuple((m.get('kind', ''), m.get('speaker', ''), str(m.get('text') or '')[:80]) for m in msgs if isinstance(m, dict))
            key = ('sig', sig)
        if key in seen:
            continue
        seen.add(key)
        out.append(turn)
    return out


def _clause_visual_spans_for_heroine(clause, heroine, *, action_speaker='', single_turn_heroine=''):
    """Extract sub-spans of `clause` whose visual/sensory description is attributable to `heroine`."""
    if not clause or _HEARSAY_OR_RUMOR_RE.search(clause):
        return []
    cleaned = _OBJECT_COLOR_STRIP_RE.sub('', clause)
    mentions = [
        (m.start(), m.end(), _HEROINE_ALIAS_TO_NAME[m.group(0)])
        for m in _HEROINE_ALIAS_TOKEN_RE.finditer(cleaned)
        if m.group(0) in _HEROINE_ALIAS_TO_NAME
    ]
    if not mentions:
        if _THIRD_PARTY_SUBJECT_RE.search(cleaned):
            return []
        if action_speaker == heroine:
            return [cleaned]
        if single_turn_heroine == heroine and ('她' in cleaned or not re.search(r'你|我|他', cleaned)):
            return [cleaned]
        return []

    # Check gaze transfer: "A看着B的眼尾" / "A看着微垂眼尾的B" / "A看着她微垂的眼尾" -> post-gaze never belongs to A.
    gm = _GAZE_TRANSFER_RE.search(cleaned)
    if gm:
        before_m = [m for m in mentions if m[1] <= gm.start()]
        after_m = [m for m in mentions if m[0] >= gm.end()]
        if before_m and after_m:
            spans = []
            # Pre-gaze belongs to last subject before gaze; post-gaze belongs to object(s) after gaze
            if before_m[-1][2] == heroine:
                spans.append(cleaned[:gm.start()])
            post = cleaned[gm.end():]
            post_mentions = [(s - gm.end(), e - gm.end(), h) for s, e, h in after_m]
            for idx, (s, _e, h) in enumerate(post_mentions):
                nxt = post_mentions[idx + 1][0] if idx + 1 < len(post_mentions) else len(post)
                if h == heroine:
                    seg_start = 0 if idx == 0 else s
                    spans.append(post[seg_start:nxt])
            return spans
        if before_m and not after_m and '她' in cleaned[gm.end():]:
            if before_m[-1][2] == heroine:
                return [cleaned[:gm.start()]]
            if single_turn_heroine == heroine:
                return [cleaned[gm.end():]]
            return []

    # Segment clause by heroine mention positions so multi-heroine clauses don't bleed across people
    spans = []
    for idx, (s, _e, h) in enumerate(mentions):
        nxt = mentions[idx + 1][0] if idx + 1 < len(mentions) else len(cleaned)
        if h == heroine:
            # Include short attributive modifier immediately before name (e.g. "穿浅蓝居家裙的二姐")
            prev_end = mentions[idx - 1][1] if idx > 0 else 0
            seg_start = prev_end if (s - prev_end) <= 18 else s
            spans.append(cleaned[seg_start:nxt])
    return spans


def _heroine_visual_coverage(history, heroine, *, current_cast=()):
    """Check whether `heroine` has attributable face, body, or broader sensory details in recent visible prose."""
    has_face = False
    has_body = False
    has_sensory = False
    turns = _dedupe_turns_for_visual(history)
    cast_heroines = [h for h in (current_cast or ()) if h in save_store.HEROINES]
    for turn in turns:
        msgs = [m for m in (turn.get('messages') or ()) if isinstance(m, dict) and isinstance(m.get('text'), str)]
        # Identify heroines mentioned in this turn to decide whether bare "她" is unambiguous
        turn_h_set = set()
        for m in msgs:
            if m.get('speaker') in save_store.HEROINES:
                turn_h_set.add(m['speaker'])
            if m.get('kind') in ('narration', 'action'):
                for tok_m in _HEROINE_ALIAS_TOKEN_RE.finditer(m['text']):
                    h_tok = _HEROINE_ALIAS_TO_NAME.get(tok_m.group(0))
                    if h_tok:
                        turn_h_set.add(h_tok)
        single_h = next(iter(turn_h_set)) if len(turn_h_set) == 1 else (cast_heroines[0] if (not turn_h_set and len(cast_heroines) == 1) else '')
        for m in msgs:
            kind = m.get('kind')
            if kind not in ('narration', 'action'):
                continue
            spk = str(m.get('speaker') or '') if kind == 'action' else ''
            raw_txt = _SUBTEXT_SURFACE_RE.sub(r'\1', m['text'])
            # Strip quoted dialogue inside narration/action so third-party speech isn't treated as visual narration
            raw_txt = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"', ' ', raw_txt)
            for clause in _CLAUSE_SPLIT_RE.split(raw_txt):
                c = clause.strip()
                if not c:
                    continue
                for span in _clause_visual_spans_for_heroine(c, heroine, action_speaker=spk, single_turn_heroine=single_h):
                    if not has_face and _FACE_VISUAL_RE.search(span):
                        has_face = True
                    if not has_body and _BODY_VISUAL_RE.search(span):
                        has_body = True
                    if not has_sensory and _SENSORY_CUE_RE.search(span):
                        has_sensory = True
                    if has_face and has_body and has_sensory:
                        return {'has_face': True, 'has_body': True, 'has_sensory': True}
    return {'has_face': has_face, 'has_body': has_body, 'has_sensory': has_sensory}


def _last_turn_is_remote_phone(turn):
    """Return True if the immediately preceding turn is purely remote/phone/through-door without face-to-face break."""
    if not isinstance(turn, dict):
        return False
    na_blob = '\n'.join(
        str(m.get('text') or '')
        for m in (turn.get('messages') or ())
        if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
    )
    if not na_blob:
        return False
    return bool(_LAST_TURN_REMOTE_RE.search(na_blob) and not _LAST_TURN_FACE_BREAK_RE.search(na_blob))


def _turn_shows_back_or_refusal(turn, heroine, *, multi_heroine=False):
    """Return True if the immediately preceding turn shows heroine refusing, uncomfortable, or turned away/occluded."""
    if not isinstance(turn, dict):
        return False
    msgs = [m for m in (turn.get('messages') or ()) if isinstance(m, dict) and isinstance(m.get('text'), str)]
    h_aliases = dict(_HEROINE_VISUAL_ALIASES).get(heroine, (heroine,))
    other_aliases = [
        tok for other_h, toks in _HEROINE_VISUAL_ALIASES if other_h != heroine for tok in toks
    ]
    back_hit = False
    face_hit = False
    for m in msgs:
        txt = m['text']
        spk = str(m.get('speaker') or '')
        if m.get('kind') in ('dialogue', 'action') and spk == heroine:
            if _VISUAL_REFUSAL_OR_DISCOMFORT_RE.search(txt):
                return True
        if m.get('kind') not in ('narration', 'action'):
            continue
        for clause in _CLAUSE_SPLIT_RE.split(txt):
            c = clause.strip()
            if not c:
                continue
            mentions_h = (spk == heroine) or any(tok in c for tok in h_aliases)
            mentions_other = any(tok in c for tok in other_aliases)
            if not mentions_h:
                if multi_heroine or mentions_other:
                    continue
                if spk and spk != heroine:
                    continue
            if _VISUAL_REFUSAL_OR_DISCOMFORT_RE.search(c) and mentions_h:
                return True
            if _BACK_OR_OCCLUDED_RE.search(c):
                back_hit = True
            if _FACE_TO_FACE_TURN_RE.search(c):
                face_hit = True
    return bool(back_hit and not face_hit)


def _confirmed_visible_heroines(state, cast, text, selected, history, *, operation_context=None, resolved_op=None, landed_arrivals=()):
    """Strict read-only check for foreground heroines confirmed in the same room and face-to-face visible."""
    intl = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    if bool(intl.get('scene_active')):
        return []
    if bool((state or {}).get('contact_stopped')) or contact_stopped(text):
        return []
    if (state or {}).get('remote_vitals_targets'):
        return []
    op_code = ''
    if isinstance(resolved_op, dict):
        op_code = str(resolved_op.get('code') or '')
    elif isinstance(operation_context, dict) and isinstance(operation_context.get('detail'), dict):
        op_code = str(operation_context['detail'].get('kind') or '')
    if op_code == 'inspect_deployed':
        return []
    sel_txt = str((selected or {}).get('text') or '') if isinstance(selected, dict) else ''
    in_blob = f'{text or ""} {sel_txt}'.strip()
    if _VISUAL_URGENT_OR_REMOTE_RE.search(in_blob) or _VISUAL_REFUSAL_OR_DISCOMFORT_RE.search(in_blob):
        return []
    room_confirmed = bool(intl.get('room_confirmed'))
    if op_code == 'move_player' and not room_confirmed:
        return []

    cast_set = {h for h in (cast or ()) if h in save_store.HEROINES}
    present_raw = [h for h in (intl.get('present_actors') or ()) if h in save_store.HEROINES and h in cast_set]
    landed_set = {h for h in (landed_arrivals or ()) if h in cast_set}
    if room_confirmed:
        candidates = present_raw
    else:
        # Never fall back to full cast when present_actors is empty & unconfirmed
        if not present_raw:
            candidates = [h for h in cast if h in landed_set]
        else:
            prologue_on = bool((state or {}).get('prologue_active'))
            candidates = [h for h in present_raw if h in landed_set or prologue_on]
    if not candidates:
        return []

    turns = _dedupe_turns_for_visual(history)
    last_turn = turns[-1] if turns else None
    if last_turn and not landed_set and _last_turn_is_remote_phone(last_turn):
        return []
    multi_h = len(candidates) > 1
    visible = []
    for h in candidates:
        if h not in landed_set and last_turn and _turn_shows_back_or_refusal(last_turn, h, multi_heroine=multi_h):
            continue
        visible.append(h)
    return visible


def _build_visual_focus_cue(
    state, cast, text, selected, history, *,
    visible_heroines, landed_arrivals=(), include_full_anchor=True,
    scene_turns=1, blocked_heroines=(),
):
    """Emit at most one concise visual focus cue (<=42 chars for 3-char name) when a confirmed face-to-face
    heroine lacks recent attributable face/body description and this turn offers a fresh visual opportunity."""
    if not visible_heroines:
        return '', ''
    blocked = set(blocked_heroines or ())
    landed_set = set(landed_arrivals or ())
    turns = _dedupe_turns_for_visual(history)
    intl = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    room_confirmed = bool(intl.get('room_confirmed'))

    eligible = []
    for h in visible_heroines:
        if h in blocked:
            continue
        cov = _heroine_visual_coverage(turns, h, current_cast=cast)
        if cov['has_face'] and cov['has_body']:
            continue
        # Fresh visual opportunity:
        # 1) Heroine just arrived on this turn (`landed_arrivals`), OR
        # 2) Confirmed room meet on turn 1, OR turn 2 right after `move_player` (incremental delivery where
        #    turn 1 was unconfirmed / bare arrival without sensory prose yet).
        just_arrived = h in landed_set
        fresh_room_meet = bool(
            room_confirmed and (
                scene_turns == 1
                or (scene_turns == 2 and (include_full_anchor or not cov['has_sensory']))
            )
        )
        if not (just_arrived or fresh_room_meet):
            continue
        eligible.append(h)
    if not eligible:
        return '', ''

    sel_txt = str((selected or {}).get('text') or '') if isinstance(selected, dict) else ''
    in_blob = f'{text or ""} {sel_txt}'
    named_in_input = [
        h for h in eligible
        if any(tok in in_blob for tok in dict(_HEROINE_VISUAL_ALIASES).get(h, (h,)))
    ]
    focus_h = ''
    if len(named_in_input) == 1:
        focus_h = named_in_input[0]
    elif landed_set:
        landed_elig = [h for h in eligible if h in landed_set]
        if len(landed_elig) == 1:
            focus_h = landed_elig[0]
    elif len(visible_heroines) == 1 and len(eligible) == 1:
        focus_h = eligible[0]
    if not focus_h:
        return '', ''
    return focus_h, f'借{focus_h}眼下的动作带出可见的脸部特征、身形与衣料变化。写清过的只带新变化，别列清单。'


_BODY_LENS_KINETIC_RE = re.compile(
    r'俯身|弯腰|凑近|贴近|逼近|坐到|靠(?:近|过来)|揽(?:住|过|入|腰)|扶(?:住|起|着|她)|帮她|替她|'
    r'解(?:开|扣|带|衣)|披(?:上|衣|肩)|拢(?:起|住|发|衣)|擦(?:拭|掉|汗|脸|手)|转身|回头|逆光|灯光|递(?:给|过)|接过|蹲(?:下|身)'
)
_HOME_LOUNGE_OUTFIT_RE = re.compile(r'睡袍|睡裙|居家|吊带|浴袍|赤足|拖鞋|赤裸|半褪|长裤|西裤|阔腿裤|牛仔裤|运动裤')
_STOCKING_OUTFIT_RE = re.compile(r'丝袜|黑丝|肉丝|长筒袜|连裤袜')

_HEROINE_SENSORY_LENSES = {
    '沈知韫': (
        {
            'id': 'shen_legs_feet',
            'label': '黑丝长腿与高跟足弓',
            'channel': 'fabric_silhouette',
            'cliche_re': re.compile(r'脚踝|足弓|鞋尖|高跟|黑丝|小腿|长腿'),
            'forbid_nude': True,
            'forbid_outfit_re': _HOME_LOUNGE_OUTFIT_RE,
            'require_outfit_re': _STOCKING_OUTFIT_RE,
            'cue': '借她换姿交叠双腿的瞬间，直白写出超薄黑丝在大腿根拉薄透出的粉白皮肉、紧绷修长小腿线条，以及细高跟微悬露出的纤细脚踝与白腻高足弓',
        },
        {
            'id': 'shen_waist_hip',
            'label': '熟妇丰满腰臀与衣料绷褶',
            'channel': 'flesh_deform',
            'cliche_re': re.compile(r'腰臀|臀线|臀肉|腰身|包臀|收腰|裙腰'),
            'forbid_nude': True,
            'cue': '借她落座压椅或俯身取物，直白写出高腰衣料或系带箍死细腰后突然撑开的极丰满圆润熟妇臀线、受压绷出的利落横褶与厚实肉感',
        },
        {
            'id': 'shen_back_nape',
            'label': '盘发碎缕与冷白后颈肩背',
            'channel': 'flesh_deform',
            'cliche_re': re.compile(r'后颈|碎发|耳后|肩背|脊背'),
            'cue': '借她侧身或卸防靠坐的间隙，直白写出松挽乌发碎缕黏在冷白后颈与耳后细嫩皮肉上的熟女微汗与端庄外壳下略显松弛的肩背',
        },
        {
            'id': 'shen_upper',
            'label': '领口锁骨与熟龄上胸',
            'channel': 'fabric_silhouette',
            'cliche_re': re.compile(r'锁骨|领口|胸口|胸线|上胸|肩颈'),
            'forbid_nude': True,
            'cue': '借她抬臂或低头签字的瞬间，直白写出领口微敞显出的瓷白锁骨、熟龄微润上胸皮肉与修身衣料在肩颈处拉出的紧绷走势',
        },
        {
            'id': 'shen_scent_heat',
            'label': '幽兰冷香与熟女温热体息',
            'channel': 'proximity_somatic',
            'cliche_re': re.compile(r'幽兰|纸墨|冷香|体温|热意|微汗'),
            'cue': '用非视觉近距细节破局：幽兰纸墨冷香里漫出熟女颈侧温热体息与细腻微汗，逼近瞬间呼吸热流擦过皮肤带来的压迫实感',
        },
    ),
    '苏婉青': (
        {
            'id': 'su_upper',
            'label': '饱满双乳与领口深沟',
            'channel': 'fabric_silhouette',
            'cliche_re': re.compile(r'胸乳|乳肉|奶子|双乳|胸口|36D|领口|深沟|乳沟|乳尖'),
            'forbid_nude': True,
            'cue': '借她倾身递物或轻喘停顿，直白写出沉甸饱满的雪白奶子在衣料兜裹下挤出的深邃乳沟、领口塌空显露的大片厚实胸肉与薄衣隐约顶出的乳尖轮廓',
        },
        {
            'id': 'su_waist_hip',
            'label': '细软腰窝与奶白圆润臀腿',
            'channel': 'flesh_deform',
            'cliche_re': re.compile(r'腰窝|臀腿|臀肉|腰身|裙摆|大腿|坐姿'),
            'forbid_nude': True,
            'cue': '借她落座或挪步的力学挤压，直白写出细软塌陷的腰窝、紧挨挤压在一起的奶白丰腴大腿软肉与贴身布料绷出的圆润少妇臀线',
        },
        {
            'id': 'su_face_lip',
            'label': '桃花眼水光与润唇香肩',
            'channel': 'flesh_deform',
            'cliche_re': re.compile(r'桃花眼|水光|唇瓣|耳尖|香肩|低马尾'),
            'cue': '聚焦近距神态与肉感：低马尾扫过奶白圆润香肩，含春桃花眼尾泛起湿软水光，微张润唇里压着半声细喘',
        },
        {
            'id': 'su_scent_ring',
            'label': '暖甜浴香与冰凉婚戒反差',
            'channel': 'proximity_somatic',
            'cliche_re': re.compile(r'浴香|暖甜|婚戒|无名指|乳香|指腹'),
            'cue': '用偷情反差感官偷袭：暖甜浴香贴面漫开，无名指那枚冰凉婚戒死死抵在奶白皮肉或你滚烫指背上刺眼又亵渎',
        },
        {
            'id': 'su_legs_feet',
            'label': '柔白小腿与足背弧度',
            'channel': 'fabric_silhouette',
            'cliche_re': re.compile(r'小腿|膝头|脚背|足尖|脚踝|赤足'),
            'cue': '借她偏腿坐定或起身瞬间，直白写出圆润白皙膝头、丰腴匀称的奶白小腿与脚背微绷时细嫩皮肉线条',
        },
    ),
    '徐念薇': (
        {
            'id': 'wei_face_eyes',
            'label': '绝世清冷神颜与浓睫薄唇',
            'channel': 'flesh_deform',
            'cliche_re': re.compile(r'瓜子脸|眉骨|眼尾|浓睫|黑眸|薄唇|唇瓣|神颜'),
            'cue': '直怼绝美神颜特写：近乎透明的冷白瓜子脸、精致清冷眉骨与微垂浓睫黑眸安静逼视过来，微抿的淡粉薄唇在光下清艳得极具冲击力',
        },
        {
            'id': 'wei_hand_wrist',
            'label': '冷白修长美手、偏凉腕骨与薄茧',
            'channel': 'flesh_deform',
            'cliche_re': re.compile(r'腕骨|细腕|指节|十指|手指|淡青血管|薄茧'),
            'cue': '聚焦画家美手与腕骨微距：骨节修长匀称的冷白十指隐约透出淡青色血管，右手食指侧带一点浅白薄茧，单手即可全圈的偏凉纤细腕骨在近距停顿微颤',
        },
        {
            'id': 'wei_blush_neck',
            'label': '冷白宣纸肌染红与倔强颜控破防',
            'channel': 'flesh_deform',
            'cliche_re': re.compile(r'耳尖|耳垂|薄红|染红|颧骨|下唇|下颌'),
            'cue': '抓紧冷白神颜染红的刺眼色差：一抹薄红从冷白耳垂迅速烧上眼尾与颧骨，淡粉下唇被牙齿轻咬泛白，清冷黑眸却偏不肯移开视线',
        },
        {
            'id': 'wei_collar_sleeve',
            'label': '素雅领口袖口衬冷白锁骨细腕',
            'channel': 'fabric_silhouette',
            'cliche_re': re.compile(r'锁骨|领口|袖口|蝴蝶骨|背脊|脖颈'),
            'forbid_nude': True,
            'cue': '借她抬手拢发或微倾身体，直白写出素雅衣领与袖口如何把冷白瓷质下颌、深凹锁骨、弯腰微显的尖削蝴蝶骨与纤细腕线衬得冷艳刺眼',
        },
        {
            'id': 'wei_scent_touch',
            'label': '清冽皂香与微凉指尖近距触感',
            'channel': 'proximity_somatic',
            'cliche_re': re.compile(r'皂香|体温|吐息|微凉|擦碰|指尖'),
            'cue': '用非视觉近距细节切入：干净清冽的皂香混着温热轻吐息掠过，她偏凉的冷白修长指尖无意擦过你滚烫手背带来的温差悸动',
        },
    ),
}

_HEEL_OUTFIT_RE = re.compile(r'高跟|细跟|粗跟|单鞋|凉高跟|玛丽珍|漆皮')
_INTIMATE_RELEASE_REQ_RE = re.compile(r'内射|外射|射精|射在|射进|射出来|射给她|射到|颜射|口爆|灌精|缴械')
_INTIMATE_STAGE_S4_RE = re.compile(
    r'抽插|深顶|猛顶|重重撞|猛操|狠操|高潮|绝顶|内射|外射|射精|射在|射进|颜射|口爆|'
    r'顶撞(?:她|着她|花穴|小穴|深处|臀|腿心)|加速(?:抽插|顶弄|撞击|挺动|耸动|套弄)'
)
_INTIMATE_STAGE_S3_RE = re.compile(
    r'挺入|顶进|插进|指探|指奸|阴唇|阴蒂|小穴|穴口|花穴|嫩穴|骚逼|口交|深喉|足交|乳交|套弄|肉棒|龟头|'
    r'插入(?:小穴|穴口|花穴|嫩穴|深处|进去|体内)|掰开(?:臀|腿|双腿|大腿|阴唇|穴口|小穴)|'
    r'(?:舔|吮)(?:舐|弄|吸)?(?:乳头|奶头|阴蒂|小穴|穴口|阴唇|脚背|足弓|肉棒|龟头)'
)
_INTIMATE_STAGE_S2_RE = re.compile(
    r'脱衣|脱掉|褪下|褪去|赤裸|全裸|'
    r'解开(?:衣扣|扣子|纽扣|衬衫|内衣|文胸|胸罩|裙|上衣|裤|腰带)|'
    r'掀开(?:裙摆|衣摆|衬衫|睡裙|上衣|裙子|衣襟)|'
    r'扯开(?:衣领|衬衫|丝袜|黑丝|内裤|底裤|裙|衣)|'
    r'拉下(?:肩带|拉链|内裤|底裤|丝袜|裙|裤)|'
    r'扒开(?:内裤|底裤|衣领|裙|丝袜)|'
    r'露出(?:奶子|乳房|乳肉|乳头|胸|臀|屁股|阴唇|小穴|腿心)'
)

_INTIMATE_MICRO_LENSES = {
    '沈知韫': {
        'S1': (
            {
                'id': 'shen_i1_stocking',
                'cliche_re': re.compile(r'黑丝|丝袜|勒痕|大腿根'),
                'forbid_nude': True,
                'forbid_outfit_re': _HOME_LOUNGE_OUTFIT_RE,
                'require_outfit_re': _STOCKING_OUTFIT_RE,
                'cue': '隔着超薄黑丝掌心死死攥住大腿根丰腴软肉，丝网绷到极限透出大片泛红粉白皮肉，修长腿线发颤',
            },
            {
                'id': 'shen_i1_hip_cloth',
                'cliche_re': re.compile(r'臀瓣|臀肉|腰臀|裙摆|裙腰|布料'),
                'forbid_nude': True,
                'cue': '隔着当下贴身下装一把掐陷进极丰满圆润的熟妇臀肉，五指压出深凹陷与布料紧绷褶皱',
            },
            {
                'id': 'shen_i1_foot_heel',
                'cliche_re': re.compile(r'足弓|脚踝|脚背|脚趾|高跟'),
                'forbid_nude': True,
                'forbid_outfit_re': _HOME_LOUNGE_OUTFIT_RE,
                'require_outfit_re': _HEEL_OUTFIT_RE,
                'cue': '单手托扣住白腻纤细脚踝褪下半只细高跟，拇指用力刮压滚烫发颤的高足弓，激得她圆润脚趾死死绷蜷',
            },
            {
                'id': 'shen_i1_bare_arch',
                'cliche_re': re.compile(r'足弓|脚踝|脚背|脚趾|后颈'),
                'cue': '单手扣住她白腻纤细的脚踝贴肤刮揉滚烫发颤的高足弓，或捏住熟女泛汗后颈感受她强端威仪下的肩背轻颤',
            },
        ),
        'S2': (
            {
                'id': 'shen_i2_strip_stocking',
                'cliche_re': re.compile(r'臀瓣|屁股|黑丝|内裤|腿心'),
                'forbid_nude': True,
                'forbid_outfit_re': _HOME_LOUNGE_OUTFIT_RE,
                'require_outfit_re': _STOCKING_OUTFIT_RE,
                'cue': '褪下或扯开紧绷裙裤露出圆润厚实的白腻熟妇臀瓣，黑丝勒在大腿根压出一圈微鼓软肉，底裤裆部洇出大片深色湿痕',
            },
            {
                'id': 'shen_i2_strip_chest',
                'cliche_re': re.compile(r'奶子|乳房|乳头|粉褐|乳晕'),
                'forbid_nude': True,
                'cue': '敞开衣襟褪去束缚，浑圆紧实带自然坠感的熟龄奶子彻底露在光下，粉褐乳头充血硬挺，掌心攥捏陷出清晰红指印',
            },
            {
                'id': 'shen_i2_nude_hip',
                'cliche_re': re.compile(r'臀瓣|屁股|指印|腰胯|腿心'),
                'cue': '双掌死死掐陷进赤裸圆厚的白腻熟妇臀瓣，五指按过处迅速炸开清晰红指印，饱满熟龄奶子与粉褐硬挺乳头随呼吸剧烈起伏',
            },
            {
                'id': 'shen_i2_hair_neck',
                'cliche_re': re.compile(r'乌发|散落|后颈|冷汗|耳后'),
                'cue': '平日一丝不苟的乌发松散垂落黏在泛红出汗的冷白后颈，端庄女掌舵在赤裸暴露中紧绷肩背微颤、大腿根泛出湿亮热意',
            },
        ),
        'S3': (
            {
                'id': 'shen_i3_core_entry',
                'cliche_re': re.compile(r'穴口|阴唇|龟头|撑开|淫水'),
                'cue': '掰开圆厚臀瓣露出肿胀泛红湿亮的阴唇与嫩红穴口，滚烫紫红龟头抵磨蹭开透明淫水，一寸寸撑开熟女紧致湿热穴肉缓慢没入',
            },
            {
                'id': 'shen_i3_foot_stocking',
                'cliche_re': re.compile(r'足弓|足交|黑丝|脚背'),
                'forbid_outfit_re': _HOME_LOUNGE_OUTFIT_RE,
                'require_outfit_re': _STOCKING_OUTFIT_RE,
                'cue': '白腻高足弓与绷紧的黑丝脚背夹住滚烫粗硬肉棒缓慢上下搓磨，薄纱蹭过湿亮龟头激出压抑闷哼',
            },
            {
                'id': 'shen_i3_foot_oral_bare',
                'cliche_re': re.compile(r'足弓|足交|脚心|唇舌|含住'),
                'cue': '白腻赤足的高足弓夹着滚烫肉棒缓慢搓磨，或熟女红唇微张含住湿亮龟头吞咽发出清晰水声',
            },
            {
                'id': 'shen_i3_finger_core',
                'cliche_re': re.compile(r'指探|手指|穴肉|绞紧|水声'),
                'cue': '手指直接探进泥泞湿热的熟女小穴扣弄搅动，层层紧致软肉立刻像活物般绞紧指节并带出清晰黏腻水声',
            },
        ),
        'S4': (
            {
                'id': 'shen_i4_thrust_hip',
                'cliche_re': re.compile(r'抽插|拍打|肉浪|臀肉|啪啪'),
                'cue': '掐紧她白腻丰满的熟妇腰臀大开大合重重抽插，囊袋狠狠拍在圆厚臀瓣上激起阵阵肉浪与清脆啪啪闷响，穴口被捣出白沫黏腻水声',
            },
            {
                'id': 'shen_i4_deep_grip',
                'cliche_re': re.compile(r'深顶|绞紧|子宫口|痉挛|小腹'),
                'cue': '每次沉腰重重顶到底抵住深处软肉，她小腹剧烈抽紧、湿热穴肉高频痉挛绞吸柱身，白腻脚趾在床单上无力刮颤',
            },
            {
                'id': 'shen_i4_sweat_climax',
                'cliche_re': re.compile(r'汗湿|潮红|发抖|腰腹|高潮'),
                'cue': '熟女胸口与腰腹烧出大片潮红汗光，浑圆奶子随剧烈撞击沉甸晃动、腿根失控发抖，高潮痉挛里死死扣住你腰背不肯放开',
            },
            {
                'id': 'shen_i4_fluid_contrast',
                'cliche_re': re.compile(r'精液|白浊|灌满|挂在|反差'),
                'require_release': True,
                'cue': '滚烫白浊精液灌满紧致深处或顺着红肿穴口挂在白腻大腿根上形成刺眼色差，端庄熟女浑身泛红汗湿仍沙哑扣住你不肯松手',
            },
        ),
    },
    '苏婉青': {
        'S1': (
            {
                'id': 'su_i1_chest_cloth',
                'cliche_re': re.compile(r'奶子|乳肉|深沟|乳尖|顶出'),
                'forbid_nude': True,
                'cue': '隔着轻薄衣料狠狠揉捏那对沉甸饱满的大奶，雪白厚实乳肉被挤得从领口溢出大半，硬挺乳尖隔布顶在掌心发烫',
            },
            {
                'id': 'su_i1_ring_waist',
                'cliche_re': re.compile(r'婚戒|无名指|腰窝|裙底'),
                'cue': '一手掐进她软得惊人的细嫩腰窝把丰腴身段按进怀里，她无名指冰凉婚戒死死抵在你滚烫手背或胸口刺眼亵渎',
            },
            {
                'id': 'su_i1_thigh_wet',
                'cliche_re': re.compile(r'大腿|腿心|内裤|湿痕|顶蹭'),
                'forbid_nude': True,
                'cue': '膝盖硬顶进她丰腴奶白的大腿内侧隔衣重重磨蹭腿心，底裤裆部迅速洇开滚烫湿热濡意，激得圆润膝头紧夹发抖',
            },
            {
                'id': 'su_i1_bare_plush',
                'cliche_re': re.compile(r'奶子|腰窝|乳肉|腿根|发烫'),
                'cue': '掌心直接托揉沉甸白软的大奶与细软腰窝，饱满软肉从指缝溢满，她桃花眼尾水光乱晃却贴得更紧',
            },
        ),
        'S2': (
            {
                'id': 'su_i2_strip_bust',
                'cliche_re': re.compile(r'奶子|大奶|乳浪|乳晕|浅粉'),
                'forbid_nude': True,
                'cue': '褪去薄衣与内衣，一对沉甸甸丰满大奶弹跳着晃出厚重白浪，五指抓揉时白软乳肉从指缝大片溢出，浅粉娇嫩乳晕与乳头充血硬挺',
            },
            {
                'id': 'su_i2_hip_slap',
                'cliche_re': re.compile(r'臀瓣|圆臀|红印|拍红|奶白'),
                'cue': '掌心用力掐揉拍打肉厚弹手的奶白圆润臀瓣，瞬间炸出清晰鲜红掌印与晃动肉波，沉甸大奶跟着剧烈轻晃',
            },
            {
                'id': 'su_i2_wet_labia',
                'cliche_re': re.compile(r'阴阜|阴唇|淫水|腿根|水光'),
                'cue': '丰满白嫩的阴阜与肿胀发亮的阴唇彻底展露，丰沛透明淫水顺着圆润大腿根内侧滑出反光水痕',
            },
        ),
        'S3': (
            {
                'id': 'su_i3_core_entry',
                'cliche_re': re.compile(r'穴口|龟头|淫水|进入|湿滑'),
                'cue': '滚烫胀硬的龟头抵在泛滥滑腻的湿亮穴口上下重磨，激出大片黏腻淫水后沉腰撑开软嫩充血阴唇整根顶入湿热花穴',
            },
            {
                'id': 'su_i3_paizuri_oral',
                'cliche_re': re.compile(r'乳交|奶子|乳沟|含住|唇瓣'),
                'cue': '用那对沉甸柔软的白腻大奶死死夹住滚烫肉棒沾满滑腻水光上下套弄，紫红龟头在雪白深沟顶端反复顶出蹭过润唇',
            },
            {
                'id': 'su_i3_finger_flood',
                'cliche_re': re.compile(r'手指|阴蒂|穴口|水声|流下'),
                'cue': '指腹重重搓揉充血肿硬的阴蒂并探入泥泞小穴快速抠挖，泛滥淫水顺指缝咕啾直淌、彻底濡湿身下床单',
            },
        ),
        'S4': (
            {
                'id': 'su_i4_bust_bounce',
                'cliche_re': re.compile(r'奶子|晃动|肉浪|抽插|拍打'),
                'cue': '大开大合重重抽插顶撞间，她胸前一对沉甸雪白大奶甩出剧烈肉浪、乳肉在掌心粗暴揉掐下变了形，浑身奶白皮肤烧成诱人粉红',
            },
            {
                'id': 'su_i4_wet_sound',
                'cliche_re': re.compile(r'水声|黏腻|淫水|痉挛|啪啪'),
                'cue': '丰沛淫水被粗硬柱身捣成大片白沫，每记深顶都炸出清晰黏腻水声与臀肉拍打闷响，小穴死命绞紧痉挛潮涌',
            },
            {
                'id': 'su_i4_ring_tremor',
                'cliche_re': re.compile(r'婚戒|桃花眼|泪光|腿根|发抖'),
                'cue': '她戴着冰凉婚戒的手死死抓皱床单或抵在你汗湿胸膛上，桃花眼尾挂满潮红泪光，圆润臀腿在连续深顶里剧烈痉挛发抖',
            },
            {
                'id': 'su_i4_ring_cum',
                'cliche_re': re.compile(r'婚戒|精液|白浊|奶子|腿心'),
                'require_release': True,
                'cue': '滚烫白浊精液灌满湿软深处或泼洒在雪白丰满大奶与戴着婚戒的手背上，她桃花眼尾挂泪湿软发抖彻底沉沦',
            },
        ),
    },
    '徐念薇': {
        'S1': (
            {
                'id': 'wei_i1_wrist_face',
                'cliche_re': re.compile(r'腕骨|手腕|十指|眼尾|黑眸'),
                'cue': '单手彻底钳住她偏凉纤细的冷白腕骨按在墙面或床头，淡青血管微凸；近距直视她迅速烧红眼尾颧骨、死死瞪着你的绝美清冷神颜',
            },
            {
                'id': 'wei_i1_lip_bite',
                'cliche_re': re.compile(r'唇瓣|薄唇|咬肿|水光|齿痕'),
                'cue': '捏住冷白下颌强行吻上她微抿的淡粉薄唇，齿关碾磨含吮直到唇瓣充血吻肿渗出湿亮水光，冷白耳垂烧得通红',
            },
            {
                'id': 'wei_i1_canvas_mark',
                'cliche_re': re.compile(r'锁骨|红痕|红印|冷白|指印'),
                'cue': '指腹按揉瓷白锁骨与紧绷肩背，近乎透明的冷白宣纸肌瞬间炸开刺眼鲜红指印，她咬紧下唇肩背弓颤',
            },
        ),
        'S2': (
            {
                'id': 'wei_i2_strip_canvas',
                'cliche_re': re.compile(r'冷白|淡青血管|淡粉乳头|蝴蝶骨|红痕'),
                'forbid_nude': True,
                'cue': '掀褪素雅衣衫露出近乎透明的冷白躯壳，小巧挺翘乳房隐现淡青血管与淡粉硬挺乳头，掌心一握揉掐立刻在瓷白皮肉上炸开鲜红指印',
            },
            {
                'id': 'wei_i2_nude_canvas',
                'cliche_re': re.compile(r'冷白|淡青血管|淡粉乳头|蝴蝶骨|红印'),
                'cue': '赤裸瓷白躯壳在光下白得近乎透明、皮下隐现淡青血管，一手全握揉掐娇挺乳房与淡粉硬挺乳头，指印落处立刻炸开刺眼鲜红',
            },
            {
                'id': 'wei_i2_hand_grip',
                'cliche_re': re.compile(r'十指|手指|薄茧|腕骨|床单'),
                'cue': '她修长冷白的十指死死抓皱床单到骨节泛白，偏凉细腕被你牢牢压制，右手食指那点握笔薄茧擦过皮肤带来奇异微硬触感',
            },
            {
                'id': 'wei_i2_face_tears',
                'cliche_re': re.compile(r'眼尾|浓睫|颧骨|湿发|神颜'),
                'cue': '凌乱黑发黏在烧红出汗的冷白瓜子脸上，浓密黑睫沾着细碎湿光却倔强睁眼直视你，清冷神颜被情欲玷污的反差触目惊心',
            },
        ),
        'S3': (
            {
                'id': 'wei_i3_handjob',
                'cliche_re': re.compile(r'手指|十指|薄茧|套弄|握住|肉棒'),
                'cue': '扣着她修长冰凉的冷白美手握住滚烫紫红粗大肉棒缓慢套弄，食指侧那点微硬薄茧刮过敏感龟头冠沟，极致冷白细指与暗红粗硬形成强烈视觉冲击',
            },
            {
                'id': 'wei_i3_tight_entry',
                'cliche_re': re.compile(r'窄紧|穴口|龟头|撑开|腿根'),
                'cue': '掰开瓷白修长双腿露出鲜红指印密布的腿根与湿亮窄小穴口，滚烫龟头艰难顶磨、一寸寸撑开极窄极紧的滚烫嫩肉缓慢挤入',
            },
            {
                'id': 'wei_i3_lip_silk',
                'cliche_re': re.compile(r'唇瓣|舌尖|银丝|水光|含住'),
                'cue': '她被按着后颈用那张绝美清冷脸庞贴近，吻肿泛亮的淡粉薄唇微张被迫含吮或唇齿纠缠拉出细亮银丝，眼尾红得慑人',
            },
        ),
        'S4': (
            {
                'id': 'wei_i4_face_breakdown',
                'cliche_re': re.compile(r'神颜|眼尾|颧骨|浓睫|薄唇|沾污'),
                'cue': '每次沉腰深顶都撞得她冷白瓜子脸失神仰起，浓睫湿乱、潮红烧透眼尾颧骨与脖颈，微张红肿薄唇压不住破碎抽气却仍死盯着你',
            },
            {
                'id': 'wei_i4_hand_clench',
                'cliche_re': re.compile(r'十指|腕骨|抠进|肩背|泛白'),
                'cue': '剧烈抽插失控瞬间，她修长冷白的十指骨节泛白死死抠进你肩背皮肉或反扣你手腕不许抽离，窄紧穴肉死命痉挛绞吸柱身',
            },
            {
                'id': 'wei_i4_canvas_spasm',
                'cliche_re': re.compile(r'瓷白|蝴蝶骨|红痕|小腹|痉挛'),
                'cue': '平坦冷白小腹在连续重顶下剧烈抽紧发抖，尖削蝴蝶骨与瓷白腰胯炸满鲜红指印，窄紧湿热的穴道高频绞缩几乎把柱身死死咬住',
            },
            {
                'id': 'wei_i4_canvas_cum',
                'cliche_re': re.compile(r'精液|白浊|冷白|脸颊|手指|色差'),
                'require_release': True,
                'cue': '滚烫白浊精液灌满极窄深处或挂在冷白修长手指、锁骨与绝美泛红脸颊上，像把高岭艺术品彻底拉入泥潭般色差刺眼',
            },
        ),
    },
}


def _turn_has_visual_lens_coverage(turn, heroines, current_cast=()):
    """Check whether a single turn already delivered rich visual/face/body/proximity lens prose for any target heroine."""
    if not isinstance(turn, dict) or not heroines:
        return False
    na_blob = '\n'.join(
        str(m.get('text') or '')
        for m in (turn.get('messages') or ())
        if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
    )
    if not na_blob:
        return False
    for h in heroines:
        cov = _heroine_visual_coverage([turn], h, current_cast=current_cast)
        if (cov.get('has_body') or cov.get('has_face')) and cov.get('has_sensory'):
            return True
        for ln in _HEROINE_SENSORY_LENSES.get(h) or ():
            if len(set(ln['cliche_re'].findall(na_blob))) >= 2:
                return True
    return False


def _has_daily_undertow_window(state, focus_h, turns, *, current_cast=()):
    """Detect natural high-tension state undertow for sparse non-checklist daily visual triggers."""
    if not isinstance(state, dict) or not focus_h:
        return False
    intl = state.get('intimate') if isinstance(state.get('intimate'), dict) else {}
    panel_map = _parse_panel_map(state.get('panels') or [])
    st_row = panel_map.get(focus_h) or {}
    desire = _parse_panel_int(st_row.get('欲望', '0'), 0)
    tipsy_map = intl.get('tipsy_turns') if isinstance(intl.get('tipsy_turns'), dict) else {}
    tipsy = _safe_int(tipsy_map.get(focus_h), 0)
    ms_all = state.get('micro_states') if isinstance(state.get('micro_states'), dict) else {}
    ms_slot = ms_all.get(focus_h) if isinstance(ms_all.get(focus_h), dict) else {}
    has_confusion = bool(ms_slot.get('confusion_debt'))
    eq_items = ic.get_heroine_equipped_wardrobe_items(state, focus_h)
    has_concealed_bold = False
    for e in eq_items:
        if not isinstance(e, dict) or e.get('state') == 'removed':
            continue
        it = e.get('item') if isinstance(e.get('item'), dict) else {}
        wm = it.get('wardrobe') if isinstance(it.get('wardrobe'), dict) else {}
        fu = it.get('followup') if isinstance(it.get('followup'), dict) else {}
        rev = fu.get('reveal') if isinstance(fu.get('reveal'), dict) else {}
        # Never leak concealed/under items into protagonist-gaze triggers until protagonist actually knows worn
        if (
            (wm.get('layer') == 'under' or wm.get('concealable'))
            and _safe_int(wm.get('boldness'), 1) >= 2
            and bool(rev.get('protagonist_knows_worn'))
        ):
            has_concealed_bold = True
            break
    if not (desire >= 45 or tipsy > 0 or has_confusion or has_concealed_bold):
        return False
    # Require the last 2 turns to be visually quiet so undertow never spams back-to-back
    cast_for_cov = current_cast or (focus_h,)
    for t in (turns[-2:] if turns else ()):
        if _turn_has_visual_lens_coverage(t, (focus_h,), current_cast=cast_for_cov):
            return False
    return True


def _build_body_lens_cue(
    root, state, cast, text, selected, history, *,
    visible_heroines, scene_turns=1, blocked_heroines=(),
    intimate_active=False, contact_stopped_now=False, clock=None,
):
    """Sparse opportunity-gated Zone 2 sensory lens director with fatigue cooldown, channel rotation & wardrobe physics."""
    if intimate_active or contact_stopped_now or not visible_heroines:
        return ''
    blocked = set(blocked_heroines or ())
    eligible = [h for h in visible_heroines if h in _HEROINE_SENSORY_LENSES and h not in blocked]
    if not eligible:
        return ''

    scene_turns = max(1, _safe_int(scene_turns, 1))
    sel_txt = str((selected or {}).get('text') or '') if isinstance(selected, dict) else ''
    in_blob = f'{text or ""} {sel_txt}'.strip()
    is_rhythm_turn = (scene_turns >= 4 and (scene_turns - 1) % 3 == 0)
    is_kinetic_turn = (scene_turns >= 3 and _has_affirmative_match(_BODY_LENS_KINETIC_RE, in_blob))

    named_in_input = [
        h for h in eligible
        if any(tok in in_blob for tok in dict(_HEROINE_VISUAL_ALIASES).get(h, (h,)))
    ]
    day_now = max(1, _safe_int((clock or {}).get('day') if isinstance(clock, dict) else 1, 1))
    if len(named_in_input) == 1:
        focus_h = named_in_input[0]
    elif len(eligible) == 1:
        focus_h = eligible[0]
    else:
        focus_h = eligible[(day_now + scene_turns) % len(eligible)]

    turns = _dedupe_turns_for_visual(history)
    is_undertow_turn = (scene_turns >= 3 and _has_daily_undertow_window(state, focus_h, turns, current_cast=cast))
    if not (is_rhythm_turn or is_kinetic_turn or is_undertow_turn):
        return ''

    last_turn = turns[-1] if turns else None
    if last_turn and _turn_has_visual_lens_coverage(last_turn, eligible, current_cast=cast):
        return ''

    # Resolve observable outfit & wardrobe visual_physics (avoid matching concealed underwear in summary_line)
    outfit_blob = ''
    att_state = 'neat'
    att_row = {}
    loc_now = str((state or {}).get('location') or '') if isinstance(state, dict) else ''
    res_out = None
    try:
        intl_bl = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
        att_map_bl = intl_bl.get('attire') if isinstance(intl_bl.get('attire'), dict) else {}
        att_row = att_map_bl.get(focus_h) if isinstance(att_map_bl.get(focus_h), dict) else {}
        att_state = str(att_row.get('state') or 'neat')
        res_out = save_store.resolve_heroine_active_outfit(
            state or {}, focus_h, root=root, location=loc_now, clock=clock,
        )
        outfit_blob = f"{att_row.get('outfit') or ''} {(res_out or {}).get('observable_summary') or ''}"
    except Exception:
        outfit_blob = ''
        res_out = None

    lenses = list(_HEROINE_SENSORY_LENSES[focus_h])
    compat = []
    for ln in lenses:
        if att_state == 'nude' and ln.get('forbid_nude'):
            continue
        forb = ln.get('forbid_outfit_re')
        if forb and (att_state in ('nude', 'half_undressed') or (outfit_blob and forb.search(outfit_blob))):
            continue
        req = ln.get('require_outfit_re')
        if req and not (outfit_blob and req.search(outfit_blob)):
            continue
        compat.append(ln)
    if not compat:
        compat = [ln for ln in lenses if not (att_state == 'nude' and ln.get('forbid_nude'))] or lenses

    recent_blob = '\n'.join(
        str(m.get('text') or '')
        for t in turns[-3:]
        for m in (t.get('messages') or ())
        if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
    )
    prev_blob = '\n'.join(
        str(m.get('text') or '')
        for t in turns[-2:]
        for m in (t.get('messages') or ())
        if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
    )
    used_prev_channels = {
        ln.get('channel')
        for ln in lenses
        if prev_blob and ln.get('channel') and ln['cliche_re'].search(prev_blob)
    }
    hit_counts = {}
    for ln in compat:
        hit_counts[ln['id']] = len(ln['cliche_re'].findall(recent_blob)) if recent_blob else 0
    min_hits = min(hit_counts.values())
    fresh_pool = [ln for ln in compat if hit_counts[ln['id']] == min_hits]
    diff_chan_pool = [ln for ln in fresh_pool if ln.get('channel') not in used_prev_channels]
    pick_pool = diff_chan_pool or fresh_pool
    picked = pick_pool[(day_now * 7 + scene_turns) % len(pick_pool)]

    cue_body = picked['cue']
    if (
        picked.get('channel') == 'fabric_silhouette'
        and att_state == 'neat'
        and isinstance(res_out, dict)
        and not res_out.get('has_custom_equipped')
    ):
        eff_att = save_store.effective_attire_outfit(att_row, res_out.get('context_kind'), loc_now, clock)
        if eff_att == 'default':
            vp = str(((res_out.get('base_set') or {}).get('visual_physics')) or '').strip()
            if vp:
                cue_body = f"{cue_body}（贴合当前着装物理：{vp}）"

    overused = [ln['label'] for ln in lenses if recent_blob and len(ln['cliche_re'].findall(recent_blob)) >= 2 and ln['id'] != picked['id']]
    avoid_note = f"（近幕已多次写{'/'.join(overused[:2])}，本拍换切面勿复读）" if overused else ''
    return (
        f"【镜头切面·{focus_h}】{cue_body}；"
        f"若本拍动作顺势带到则一笔直白写透形态受力或色差不打码，并顺势写出你视线定住后的生理本能反应与她的微反应；"
        f"无自然空当直接跳过推进对话，勿硬凑、勿列清单{avoid_note}。"
    )


def _build_intimate_lens_cue(
    root, state, cast, text, selected, history, *,
    heroines_here, scene_turns=1, intimate_active=False,
    contact_stopped_now=False, clock=None, is_single=False,
    operation_context=None, resolved_op=None, landed_arrivals=(),
):
    """4-stage attire-aware explicit micro-lens director for active intimate scenes (Zone 2 `intimate_lens_cue`)."""
    if not intimate_active or contact_stopped_now or not heroines_here:
        return ''
    st = state if isinstance(state, dict) else {}
    intl = st.get('intimate') if isinstance(st.get('intimate'), dict) else {}
    op_code = ''
    if isinstance(resolved_op, dict):
        op_code = str(resolved_op.get('code') or '')
    elif isinstance(operation_context, dict) and isinstance(operation_context.get('detail'), dict):
        op_code = str(operation_context['detail'].get('kind') or '')
    if op_code == 'inspect_deployed':
        return ''
    room_confirmed = bool(intl.get('room_confirmed'))
    if op_code == 'move_player' and not room_confirmed:
        return ''

    sel_txt = str((selected or {}).get('text') or '') if isinstance(selected, dict) else ''
    in_blob = f'{text or ""} {sel_txt}'.strip()
    if _VISUAL_URGENT_OR_REMOTE_RE.search(in_blob) or _VISUAL_REFUSAL_OR_DISCOMFORT_RE.search(in_blob):
        return ''

    remote_set = set(st.get('remote_vitals_targets') or ()) if isinstance(st.get('remote_vitals_targets'), (list, tuple, set)) else set()
    present_raw = [h for h in (intl.get('present_actors') or ()) if h in save_store.HEROINES]
    landed_set = set(landed_arrivals or ())
    if not room_confirmed and not present_raw and not landed_set and not bool(st.get('prologue_active')):
        return ''

    turns = _dedupe_turns_for_visual(history)
    last_turn = turns[-1] if turns else None
    if last_turn and not landed_set and _last_turn_is_remote_phone(last_turn):
        return ''

    eligible = [h for h in heroines_here if h in _INTIMATE_MICRO_LENSES and h not in remote_set]
    if not eligible:
        return ''

    day_now = max(1, _safe_int((clock or {}).get('day') if isinstance(clock, dict) else 1, 1))
    scene_turns = max(1, _safe_int(scene_turns, 1))
    named_in_input = [
        h for h in eligible
        if any(tok in in_blob for tok in dict(_HEROINE_VISUAL_ALIASES).get(h, (h,)))
    ]
    if len(named_in_input) == 1:
        focus_h = named_in_input[0]
    elif len(eligible) == 1:
        focus_h = eligible[0]
    else:
        focus_h = eligible[(day_now + scene_turns) % len(eligible)]

    panel_map = _parse_panel_map(st.get('panels') or [])
    p_row = panel_map.get(focus_h) or {}
    orgasm = _parse_panel_int(p_row.get('高潮', '0'), 0)
    npc_st = _parse_panel_int(p_row.get('体力', '100'), 100)
    if npc_st <= 15:
        return ''
    tipsy_map = intl.get('tipsy_turns') if isinstance(intl.get('tipsy_turns'), dict) else {}
    tipsy_t = max(0, _safe_int(tipsy_map.get(focus_h), 0))
    if tipsy_t > 0:
        buffs_all = st.get('buffs') if isinstance(st.get('buffs'), dict) else {}
        actor_b = (buffs_all.get('actors') or {}).get(focus_h) if isinstance(buffs_all.get('actors'), dict) else []
        if ic.is_heavy_drunk(st, focus_h, cur_sta=npc_st, actor_buffs=actor_b or [], tipsy_turns=tipsy_t):
            return ''

    att_map = intl.get('attire') if isinstance(intl.get('attire'), dict) else {}
    att_row = att_map.get(focus_h) if isinstance(att_map.get(focus_h), dict) else {}
    att_state = str(att_row.get('state') or 'neat')
    wet_map = intl.get('wetness') if isinstance(intl.get('wetness'), dict) else {}
    wet_val = _safe_int(wet_map.get(focus_h), 0)
    raw_held = intl.get('climax_held_targets')
    climax_held = set(raw_held) if isinstance(raw_held, (list, tuple, set)) else set()
    hp = intl.get('host_phys') if isinstance(intl.get('host_phys'), dict) else {}
    h_ref = _safe_int(hp.get('refractory'), 0)
    sess_rel = _safe_int(hp.get('session_releases'), 0)

    want_release_now = _has_affirmative_match(_INTIMATE_RELEASE_REQ_RE, in_blob) and (focus_h not in climax_held)
    aff_s4 = _has_affirmative_match(_INTIMATE_STAGE_S4_RE, in_blob)
    aff_s3 = _has_affirmative_match(_INTIMATE_STAGE_S3_RE, in_blob)
    aff_s2 = _has_affirmative_match(_INTIMATE_STAGE_S2_RE, in_blob)

    # Suppress explicit climax/thrust lenses during post-release refractory/tidied aftercare unless affirmatively re-initiating
    if (h_ref > 0 or (sess_rel >= 1 and att_state == 'neat')) and not (aff_s4 or aff_s3 or aff_s2):
        return ''

    if orgasm >= 70 or focus_h in climax_held or aff_s4:
        stage_key, stage_label = 'S4', '深度抽插与高潮释放'
    elif aff_s3 or (wet_val >= 50 and att_state in ('half_undressed', 'nude')):
        stage_key, stage_label = 'S3', '器官直触与进入磨合'
    elif att_state in ('half_undressed', 'nude') or aff_s2:
        stage_key, stage_label = 'S2', '剥衣露肉与躯体显影'
    else:
        stage_key, stage_label = 'S1', '隔衣挑逗与边界撕裂'

    outfit_blob = ''
    try:
        loc_now = str(st.get('location') or '')
        res_out = save_store.resolve_heroine_active_outfit(
            st, focus_h, root=root, location=loc_now, clock=clock,
        )
        outfit_blob = f"{att_row.get('outfit') or ''} {(res_out or {}).get('observable_summary') or ''}"
    except Exception:
        outfit_blob = str(att_row.get('outfit') or '')

    _DRY_SKIP_S12_IDS = {'su_i1_thigh_wet', 'shen_i2_strip_stocking', 'shen_i2_hair_neck', 'su_i2_wet_labia'}
    _DRY_CORE_REPLACE_IDS = {
        'shen_i3_core_entry', 'shen_i3_finger_core',
        'su_i3_core_entry', 'su_i3_finger_flood',
        'wei_i3_tight_entry',
        'shen_i4_thrust_hip', 'su_i4_wet_sound',
    }
    stage_pool = list(_INTIMATE_MICRO_LENSES[focus_h][stage_key])
    compat = []
    for item in stage_pool:
        if item.get('require_release') and not want_release_now:
            continue
        if wet_val < 25 and stage_key in ('S1', 'S2') and item.get('id') in _DRY_SKIP_S12_IDS:
            continue
        if att_state == 'nude' and item.get('forbid_nude'):
            continue
        forb = item.get('forbid_outfit_re')
        if forb and (att_state in ('nude', 'half_undressed') or (outfit_blob and forb.search(outfit_blob))):
            continue
        req = item.get('require_outfit_re')
        if req and not (outfit_blob and req.search(outfit_blob)):
            continue
        compat.append(item)
    if not compat:
        compat = [
            item for item in stage_pool
            if (not item.get('require_release') or want_release_now)
            and not (att_state == 'nude' and item.get('forbid_nude'))
            and not (wet_val < 25 and stage_key in ('S1', 'S2') and item.get('id') in _DRY_SKIP_S12_IDS)
        ] or [item for item in stage_pool if not item.get('require_release')] or stage_pool

    recent_blob = '\n'.join(
        str(m.get('text') or '')
        for t in turns[-3:]
        for m in (t.get('messages') or ())
        if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
    )
    if want_release_now:
        rel_items = [item for item in compat if item.get('require_release')]
        if rel_items:
            compat = rel_items
    counts = {item['id']: (len(item['cliche_re'].findall(recent_blob)) if recent_blob else 0) for item in compat}
    min_c = min(counts.values())
    fresh = [item for item in compat if counts[item['id']] == min_c]
    picked = fresh[(day_now * 5 + scene_turns) % len(fresh)]
    picked_cue = picked['cue']
    # 干涩守卫：当生理湿润 < 25 且命中下身湿热/进入镜头（S3/S4）时切换为干涩磨合文案（不误伤口/足交）
    dry_replaced = bool(wet_val < 25 and picked.get('id') in _DRY_CORE_REPLACE_IDS)
    if dry_replaced:
        _dry_s3_map = {
            '沈知韫': '褪开束缚贴近腿心，她熟龄嫩红穴口此刻尚显干涩紧致、未及彻底泛水；指腹或紫红龟头抵上磨蹭时阻力清晰可见，须放慢力道耐性揉按敏处逗弄，逼出第一缕温热潮意（严禁凭空写泛滥淫水或黏腻水声）',
            '苏婉青': '分开丰软腿根贴上紧致穴口，她身下此刻尚显干涩未润、几乎难容直入；指腹或龟头浅浅抵磨时她吃痛蹙眉轻缩，须先温柔揉挑敏感边缘哄出第一缕湿润水光（严禁凭空写泛滥淫水或咕啾水声）',
            '徐念薇': '掰开瓷白修长双腿抵上极窄穴口，嫩肉此刻尚显干涩紧绷、寸步难行；稍一压入便带出清晰阻力与她痛蹙眉梢的清醒紧缩，须先放缓节奏细碎挑逗磨出微潮（严禁凭空写泛滥淫水或黏腻水声）',
        }
        picked_cue = _dry_s3_map.get(
            focus_h,
            '穴口此刻尚显干涩紧致、阻力明显，须放慢力道在边缘耐性磨蹭挑逗逼出初潮（严禁凭空写泛滥淫水或泥泞水声）',
        )
    avoid_note = '（避开近幕已写切面，换新解剖与物理角度）' if recent_blob and any(v >= 2 for k, v in counts.items() if k != picked['id']) else ''
    vis_tag = 'narration/action' if is_single else '[N]/[A]'
    dlg_tag = 'dialogue' if is_single else '[D:]'
    if dry_replaced:
        _lens_tail = f"{vis_tag}直白写透干涩阻力、紧致受力形变与微疼微颤，{dlg_tag}守住{focus_h}当下压抑失控骨相{avoid_note}。"
    elif wet_val < 25:
        _lens_tail = f"{vis_tag}直白写透部位形态、受力形变与色差，{dlg_tag}守住{focus_h}当下压抑失控骨相{avoid_note}。"
    else:
        _lens_tail = f"{vis_tag}直白写透部位形态、受力形变、色差与水声，{dlg_tag}守住{focus_h}当下压抑失控骨相{avoid_note}。"
    return (
        f"【亲密微距镜头·{focus_h}·{stage_label}】{picked_cue}；"
        + _lens_tail
    )


def analyze_recent_prose_rhythm(
    history, *, current_cast=(), intimate_active=False,
    visible_heroines=None, contact_stopped=False, has_specific_visual_cue=False,
    is_single=False,
):
    """Zero-latency Python stylometry radar across recent committed turns (placed in Zone 2 delta)."""
    if not isinstance(history, (list, tuple)) or not history:
        return ''
    recent_turns = [t for t in history if isinstance(t, dict)][-4:]
    if not recent_turns:
        return ''

    parts = []
    # 1. Classic stage clichés + dynamic local prop/clause echoes
    classic_cliches = _extract_recent_cliche_motifs(recent_turns[-2:])
    hot_props, echo_clauses = _extract_dynamic_prop_echoes(recent_turns)
    avoid_items = []
    for item in (*classic_cliches, *hot_props, *echo_clauses):
        if item not in avoid_items:
            avoid_items.append(item)
    if avoid_items:
        parts.append(
            f'近几幕反复用过[{" / ".join(avoid_items[:4])}]，本幕请切离这些小动作或物件，改写全新细节或直接推进对话。'
        )

    last2 = recent_turns[-2:]
    struct_cues = []

    # 2. Broadcaster [pause] overload in heroine dialogue
    if not intimate_active:
        heroine_d_total = 0
        heroine_d_pause = 0
        for turn in last2:
            for m in turn.get('messages') or ():
                if (
                    isinstance(m, dict)
                    and m.get('kind') == 'dialogue'
                    and m.get('speaker') in ('沈知韫', '苏婉青', '徐念薇')
                    and isinstance(m.get('text'), str)
                ):
                    heroine_d_total += 1
                    if _PAUSE_TAG_RE.search(m['text']):
                        heroine_d_pause += 1
        if heroine_d_total >= 4 and (heroine_d_pause / heroine_d_total) >= 0.65:
            struct_cues.append('近两幕多数台词机械插[pause]，本幕短句请单标签一气说完，仅在真语锋拐弯处用1次停顿。')

    # 3. Rigid 1-action-1-dialogue stage-script cadence (zero dialogue->dialogue pairs)
    total_d = 0
    consec_d = 0
    for turn in last2:
        msgs = [m for m in (turn.get('messages') or ()) if isinstance(m, dict)]
        prev_kind = ''
        for m in msgs:
            k = m.get('kind')
            if k == 'dialogue':
                total_d += 1
                if prev_kind == 'dialogue':
                    consec_d += 1
            prev_kind = k
    if total_d >= 6 and consec_d == 0:
        struct_cues.append('近两幕全为1动1说交替，本幕可在自然接话或交锋处连发2句[D]，不必每句前后都垫动作。')

    # 4. Monotonous opening structure & rhetorical test-question ending streak
    if len(last2) == 2:
        openings = []
        end_questions = 0
        for turn in last2:
            msgs = [m for m in (turn.get('messages') or ()) if isinstance(m, dict) and isinstance(m.get('text'), str)]
            if msgs:
                openings.append((msgs[0].get('kind'), msgs[0].get('speaker', '')))
                last_d = next((m for m in reversed(msgs) if m.get('kind') == 'dialogue'), None)
                if last_d:
                    plain_d = _ANY_XML_TAG_RE.sub('', _ANY_VOICE_BRACKET_RE.sub('', last_d['text'])).strip()
                    if plain_d.endswith(('？', '?')):
                        end_questions += 1
        if len(openings) == 2 and openings[0] == openings[1] and openings[0][0] in ('action', 'narration'):
            struct_cues.append('近两幕起手结构相同，本幕请换从对方先开口、物件声响或直入对白切入。')
        if end_questions == 2:
            struct_cues.append('近两幕皆以追问句收尾，本幕请改落在动作、转身忙手头事或自然留白。')

    # 5. Chinese "鱼八股" density (不是…而是/是… & ultra-short staccato triplets)
    slop_hits = 0
    for turn in last2:
        blob = '\n'.join(
            str(m.get('text') or '')
            for m in (turn.get('messages') or ())
            if isinstance(m, dict)
        )
        slop_hits += len(_ANTITHESIS_SLOP_RE.findall(blob)) + len(_STACCATO_SLOP_RE.findall(blob))
    if slop_hits >= 2:
        struct_cues.append('近两幕「不是…是…」或极短句连发偏多，本幕请改用自然长短错落直陈句。')

    # Keep existing rhythm hints intact (at most 2-3), then append high-priority POV / agency guardrails.
    max_struct = 2 if parts else 3
    parts.extend(struct_cues[:max_struct])

    # 6. 3rd-person protagonist pronoun drift detector ("他/徐志北" in [A:徐志北] or protagonist-referent [N])
    last_turn = recent_turns[-1]
    last_msgs = [m for m in (last_turn.get('messages') or ()) if isinstance(m, dict) and isinstance(m.get('text'), str)]
    protag_3p_hits = 0
    protag_2p_hits = 0
    xu_cy_present = '徐承邺' in set(current_cast or ())
    _protag_n_3p_re = re.compile(r'徐志北|在他掌心|在他手|在他肩|在他颈|在他耳|朝他这边|落到他脸上|落在他脸上|他蹲|他站着|他抬手|他没放')
    for m in last_msgs:
        k = m.get('kind')
        sp_name = str(m.get('speaker') or '')
        txt = m['text']
        if k == 'action' and sp_name == '徐志北':
            protag_3p_hits += len(re.findall(r'他|徐志北', txt))
            protag_2p_hits += txt.count('你')
        elif k == 'narration':
            protag_2p_hits += txt.count('你')
            if not xu_cy_present:
                protag_3p_hits += len(_protag_n_3p_re.findall(txt))
    if protag_3p_hits >= 2 and protag_2p_hits < protag_3p_hits:
        parts.append('上幕将主角写成第三人称「他/徐志北」，本幕[N]与[A:徐志北]务必切回第二人称「你」随身主观视距（你的视线/你伸手/你掌心），彻底消除上帝视角摄像机感。')

    # 8. Telegraphic choppy dialogue detector (sentence-level; daily scenes only, intimate gasps are intentionally short)
    if not intimate_active:
        d_lens = []
        for turn in last2:
            for m in (turn.get('messages') or ()):
                if isinstance(m, dict) and m.get('kind') == 'dialogue' and isinstance(m.get('text'), str):
                    plain_d = _SUBTEXT_SURFACE_RE.sub(r'\1', m['text'])
                    plain_d = _ANY_XML_TAG_RE.sub('', _ANY_VOICE_BRACKET_RE.sub('', plain_d))
                    for sent in re.split(r'[。！？!?]+', plain_d):
                        s = re.sub(r'[\s，、；：,;:「」『』“”"\'（）()]', '', sent)
                        if s:
                            d_lens.append(len(s))
        if len(d_lens) >= 6:
            avg_d_len = sum(d_lens) / len(d_lens)
            short_d_ratio = sum(1 for n in d_lens if n <= 8) / len(d_lens)
            if avg_d_len <= 9.5 or short_d_ratio >= 0.50:
                parts.append('近两幕短句较多，可按说话人的目的调整停顿与接话。')

    # 9. Protagonist under-presence / missing [A:徐志北] detector (gated on real turn length >= 600 chars)
    last2_total_chars = 0
    protag_explicit_chars = 0
    protag_a_count = 0
    _thought_prefix_strip_re = re.compile(r'^\[仅[^\]]*内心[^\]]*\]\s*')
    for turn in last2:
        for m in (turn.get('messages') or ()):
            if isinstance(m, dict) and isinstance(m.get('text'), str):
                raw_m_txt = m['text'].strip()
                if m.get('kind') == 'thought':
                    raw_m_txt = _thought_prefix_strip_re.sub('', raw_m_txt)
                tlen = len(raw_m_txt)
                last2_total_chars += tlen
                if m.get('speaker') == '徐志北' and m.get('kind') in ('action', 'dialogue', 'thought'):
                    protag_explicit_chars += tlen
                    if m.get('kind') == 'action':
                        protag_a_count += 1
    if last2_total_chars >= 600 and (protag_a_count == 0 or (protag_explicit_chars / last2_total_chars) < 0.11):
        parts.append('近两幕主角参与较少。按当前主角档位呈现输入带来的动作和感受，遵守发言权限。')

    # 10. Omniscient / guidebook-commentary [T:] thought detector
    omni_t_hits = 0
    for turn in last2:
        for m in (turn.get('messages') or ()):
            if isinstance(m, dict) and m.get('kind') == 'thought' and isinstance(m.get('text'), str):
                if _OMNISCIENT_THOUGHT_RE.search(m['text']):
                    omni_t_hits += 1
    if omni_t_hits >= 1:
        parts.append('近幕[T:]心声偏像旁观者点评局势，本幕[T:]请写当下最直白、零滤镜的个人直觉、私心悸动或鲜活吐槽，像人脑子里刚闪过的真念头。')

    # 12. Sensual visual motif / simile near-duplicate repetition detector across recent 3 turns
    if len(recent_turns) >= 2:
        _sensual_motif_clusters = (
            ('黑丝透肤/粉白光', re.compile(r'黑丝|丝网|丝袜'), re.compile(r'雪白|粉白|温润的粉|透出|透成')),
            ('高跟鞋半脱/悬晃', re.compile(r'高跟鞋|细跟|鞋尖|鞋腔|鞋后跟'), re.compile(r'半脱|半褪|悬着|挂在|晃|脱离足尖|悬空')),
            ('衬衫扣/领口绷褶', re.compile(r'衬衫|衣襟|扣子'), re.compile(r'绷|褶|阴影|深沟|沟壑')),
            ('吊带滑肩/36D深沟', re.compile(r'吊带|肩带'), re.compile(r'滑|36D|深沟|抽褶')),
            ('碎发贴颈/腕骨颜料', re.compile(r'碎发|后颈|腕骨'), re.compile(r'贴|颜料|炭灰')),
            ('耳根/耳垂泛红', re.compile(r'耳根|耳尖|耳垂'), re.compile(r'红|粉|烫')),
            ('发夹/乌发勾进袖扣', re.compile(r'发夹|银发夹|鬓发|发簪'), re.compile(r'袖扣|衣扣|勾住|勾进|勾死|缠死')),
        )
        repeated_motifs = []
        for label, rx_a, rx_b in _sensual_motif_clusters:
            hit_turns = 0
            for turn in recent_turns[-4:]:
                na_blob = '\n'.join(
                    str(m.get('text') or '')
                    for m in (turn.get('messages') or ())
                    if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
                )
                if na_blob and rx_a.search(na_blob) and rx_b.search(na_blob):
                    hit_turns += 1
            if hit_turns >= 2:
                repeated_motifs.append(label)
        if repeated_motifs:
            parts.append(
                f'近几幕反复写了[{" / ".join(repeated_motifs[:2])}]，换未写过的受力形变、衣料张力、近距温湿细节，或无自然契机时直接推进对话动作。'
            )
        elif (
            not intimate_active
            and not contact_stopped
            and not has_specific_visual_cue
            and len(last2) == 2
        ):
            focus_pool = [
                h for h in (visible_heroines if visible_heroines is not None else current_cast)
                if h in save_store.HEROINES
            ]
            if focus_pool:
                loc0 = str((last2[0].get('location') or '')).strip()
                loc1 = str((last2[1].get('location') or '')).strip()
                same_loc_last2 = not (loc0 and loc1 and loc0 != loc1)
                both_protag_react = same_loc_last2
                if both_protag_react:
                    for turn in last2:
                        t_na = '\n'.join(
                            str(m.get('text') or '')
                            for m in (turn.get('messages') or ())
                            if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
                        )
                        if not t_na or _NON_ATTRACTION_REACTION_RE.search(t_na):
                            both_protag_react = False
                            break
                        protag_clause_hit = False
                        for _rc in _CLAUSE_SPLIT_RE.split(t_na):
                            _rcs = _rc.strip()
                            if not _rcs or _NON_ATTRACTION_REACTION_RE.search(_rcs) or _HEROINE_REACT_SUBJECT_RE.search(_rcs):
                                continue
                            if _PROTAG_REACTION_ATTR_RE.search(_rcs):
                                protag_clause_hit = True
                                break
                        if not protag_clause_hit:
                            both_protag_react = False
                            break
                if both_protag_react:
                    # If any visible heroine in the room already has attributable sensory prose in last2, don't nudge
                    if not any(_heroine_visual_coverage(last2, fh, current_cast=focus_pool)['has_sensory'] for fh in focus_pool):
                        alias_map = dict(_HEROINE_VISUAL_ALIASES)
                        single_focus = len(focus_pool) == 1
                        for fh in focus_pool:
                            fh_toks = alias_map.get(fh, (fh,))
                            other_toks = [t for oh, ts in _HEROINE_VISUAL_ALIASES if oh != fh for t in ts]
                            def _turn_refs_fh(t):
                                msgs_t = [m for m in (t.get('messages') or ()) if isinstance(m, dict)]
                                if any(str(m.get('speaker') or '') == fh for m in msgs_t):
                                    return True
                                blob_t = '\n'.join(str(m.get('text') or '') for m in msgs_t)
                                if any(tok in blob_t for tok in fh_toks):
                                    return True
                                return bool(single_focus and '她' in blob_t and not any(ot in blob_t for ot in other_toks))
                            if all(_turn_refs_fh(t) for t in last2):
                                parts.append('若眼前有具体诱因，写出她此刻的神态、身形衣料或语气变化。')
                                break

    # 13. Game-mechanics counter/turn jargon leak detector (e.g. "憋了整整十二轮" / "第几回合")
    _meta_turn_re = re.compile(r'(?:整整|连续|憋了|忍了|已经|足足|第)\s*[一二三四五六七八九十两几\d]+\s*(?:轮|回合)|[一二三四五六七八九十\d]+轮(?:硬生生|下来|以来)')
    meta_leaks = []
    for turn in last2:
        for m in (turn.get('messages') or ()):
            if isinstance(m, dict) and isinstance(m.get('text'), str):
                for mh in _meta_turn_re.findall(m['text']):
                    if mh not in meta_leaks:
                        meta_leaks.append(mh)
    if meta_leaks:
        parts.append(
            f'近幕正文漏出机制轮次词[{"/".join(meta_leaks[:2])}]，本幕[N]/[A]/[T]/[D]一律改用自然时间体感（如「大半个上午/这么久/接连几次」），严禁把回合/轮次写进正文或心声。'
        )

    # 13. Protagonist-wound anti-checklist cooldown radar (generalized across all 3 heroines; prevents robotic mantra spam while preserving earned inner dark pulls)
    if (set(current_cast or ()) & {'沈知韫', '苏婉青', '徐念薇'}) and len(last2) >= 2:
        obs_hit_turns = _count_recent_wound_hits(last2)
        if obs_hit_turns >= 2:
            parts.append(
                '近两幕[N]/[T:徐志北]连续出现十二年错配/独占/掠夺/共坠等执念内白，本幕请留白收敛、专注眼前真实对话与官能细感，严禁每幕打卡式复读旧怨口号。'
            )

    # 14. Intimate generic-cliché homogenization radar (catches bland copy-paste bed tropes across 2 consecutive turns)
    if intimate_active and len(last2) >= 2:
        _intimate_cliche_clusters = (
            ('腿根发软/发颤', re.compile(r'腿根(?:发软|一软|发颤|微颤)|双腿发软')),
            ('脚趾蜷紧', re.compile(r'脚趾(?:无意识)?(?:蜷紧|猛蜷|蜷缩|死死蜷)')),
            ('咬紧下唇', re.compile(r'咬(?:紧|住)(?:了)?下唇|死咬下唇')),
            ('指尖微颤', re.compile(r'指尖(?:微颤|发颤|轻颤|一颤)')),
            ('喉间溢出一声', re.compile(r'喉间(?:溢出|漏出|挤出)一声')),
            ('理智崩塌/断弦', re.compile(r'理智(?:崩塌|碎裂|断弦|彻底溃散)')),
            ('呼吸一滞/骤停', re.compile(r'呼吸(?:猛地)?(?:一滞|骤停|一紧)')),
            ('潮红蔓延', re.compile(r'潮红(?:迅速)?蔓延|泛起一片潮红')),
            ('软成一滩', re.compile(r'软成一滩|浑身无力瘫软')),
        )
        repeated_bed_cliches = []
        for label, rx in _intimate_cliche_clusters:
            if all(
                rx.search('\n'.join(
                    str(m.get('text') or '')
                    for m in (turn.get('messages') or ())
                    if isinstance(m, dict) and m.get('kind') in ('narration', 'action', 'thought')
                ))
                for turn in last2
            ):
                repeated_bed_cliches.append(label)
        if len(repeated_bed_cliches) >= 2:
            parts.append(
                '近两幕重复了' + '、'.join(repeated_bed_cliches[:3]) +
                '，本幕请切换至具体身体部位形态、受力挤压形变、皮肤红印色差或水声触感。'
            )

    # 15. AI literary-euphemism / masking radar (pulls prose back to concrete visceral physicality)
    if not contact_stopped:
        _euphemism_pat = (
            r'曼妙(?:的)?(?:身姿|曲线|身材|胴体)|身姿曼妙|傲人(?:的)?(?:双峰|曲线|上围)|'
            r'滚烫(?:的)?浪潮|欲海|灵魂交融|春光乍泄|不可言说(?:之处|的地方)|'
            r'理智(?:的)?(?:彻底)?(?:崩塌|断弦|溃散|防线瓦解)|极致(?:的)?(?:欢愉|快感)'
            + (r'|水乳交融' if intimate_active else '')
        )
        _euphemism_slop_re = re.compile(_euphemism_pat)
        euph_hits = []
        euph_total = 0
        for turn in last2:
            na_blob_e = '\n'.join(
                str(m.get('text') or '')
                for m in (turn.get('messages') or ())
                if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
            )
            for em in _euphemism_slop_re.findall(na_blob_e):
                euph_total += 1
                if em not in euph_hits:
                    euph_hits.append(em)
        if (intimate_active and euph_total >= 1) or (not intimate_active and euph_total >= 2):
            vis_tag_r = '旁白与动作' if is_single else '[N]/[A]'
            if intimate_active:
                parts.append(
                    f'近幕出现抽象文艺打码词[{"/".join(euph_hits[:3])}]，本幕{vis_tag_r}严禁比喻概括，直接写出具体身体部位、受力形变、皮肤色泽变化与真实物理动作触感。'
                )
            else:
                parts.append(
                    f'近幕出现抽象文艺打码词[{"/".join(euph_hits[:3])}]，本幕{vis_tag_r}严禁比喻概括，遇动作或近身契机时直接写出具体部位、受力形变或色泽实感，无契机干脆推进对话。'
                )

    return ' '.join(parts)


_PROTAGONIST_WOUND_MOTIF_RE = re.compile(
    r'十二年.*?(?:冷落|疏离|欠|委屈|错配|透明|隐形|寄人篱下|孤寂|空洞)|'
    r'(?:寄人篱下|借住客|静默空洞|静默孤寂|玻璃墙|疏离墙|冷清感|偏执暗流|占有躁动)|'
    r'(?:撕碎|扯下|剥开|撕开|撕破).*?(?:面具|冷壳|外壳|伪装|神像|体面|玻璃墙|疏离墙)|'
    r'(?:病态|扭曲|阴暗|偏执).*?(?:占有|独占|执念|贪念|快感|拉扯|暗流)|'
    r'(?:只属于我|眼里只有我|独属于我|归我一人|分走她的目光|欠我的母爱|独占欲|占有欲)|'
    r'(?:掠夺|抢走|夺走).*?(?:养兄|大哥|承邺|领地|所有物)|'
    r'(?:拉|拖).{0,10}(?:清醒者|她).{0,6}(?:一同坠落|共坠|泥潭|下水|堕落|深渊)|'
    r'(?:拉她|拖她|拖入).*?(?:泥潭|下水|共坠|堕落|深渊)|'
    r'为你好.*?(?:面具|借口|冷漠|壳)'
)
_MOTHER_OBSESSION_MOTIF_RE = _PROTAGONIST_WOUND_MOTIF_RE

_WOUND_SELF_DISMISS_RE = re.compile(r'(?:早就)?不在乎|早已放下|放下|不再执着|算了|何必再提')
_TRIGGER_NEGATION_PREFIX_RE = re.compile(r'(?:别提|少提|没提|不用|不必|不要|别再|先别|停止|还没|尚未|不可|切忌|别|不是|不再|没有|没|未|无须)\s*[^，。！？；\n]{0,4}$')

_HIGH_DEPRAVITY_DUAL_MASK_LOCKS = {
    '沈知韫': (
        '【深渊共犯双面锁】台面与外人前依旧是威严端庄的徐氏董事长与体面生母，绝不崩成廉价发情木偶；'
        '唯有独处门锁后，二十年压抑反噬为极私密的熟女掌控与病态母性独占——沙哑低沉、既绝望又偏执地不准你干干净净抽身。'
    ),
    '苏婉青': (
        '【深渊共犯双面锁】人前主宅请安依旧戴着婚戒端庄周到、滴水不漏敷衍徐承邺，绝不崩成无脑顺从工具人；'
        '私下彻底化作与小叔子共享背叛秘密的偷情共犯，在羞耻、刺激与被珍视的掠夺感里主动迎合。'
    ),
    '徐念薇': (
        '【深渊共犯双面锁】纵使防线已被击穿，绝不退化为乖巧谄媚的甜妹；'
        '她始终清醒看着两人同坠无法见光的泥潭，眼尾带红却依旧孤高带刺，化作清醒共毁的偏执共犯，绝不容你把这份荒唐当随手消遣。'
    ),
}
_MID_DEPRAVITY_HABIT_CUES = {
    '沈知韫': '【破一锁·壳裂习性】已亲手跨过第一道母职禁线，私下独处不再只被动招架，偶尔会借端庄体面作掩护反客为主试探你的分寸与反应。',
    '苏婉青': '【破一锁·偷情成瘾】已亲手跨过第一道大嫂禁线，无名指婚戒反倒像背德倒计时，独处时更容易红着耳根主动贴近或替你遮掩痕迹。',
    '徐念薇': '【破一锁·清醒入局】已亲手跨过第一道姐弟禁线，不再用冷嘲隔绝一切，而是带着危险而清醒的试探主动逼近观察你如何接招。',
}
_DEEP_DEPRAVITY_STAGE_CUES = {
    '沈知韫': '【破二锁·深渊成瘾】躯体与神经已深度记住你的掌控与体温，隔墙或人前越要端紧女总裁的克制威仪，反锁门后反噬的渴求与独占便越灼烫失控。',
    '苏婉青': '【破二锁·深渊成瘾】人前应付承邺的体面与私下偷欢的潮热形成剧烈反差，越是禁忌隔墙或险些撞破，越容易激起她羞耻又发软的隐秘兴奋。',
    '徐念薇': '【破二锁·深渊成瘾】已彻底习惯与你共享见不得光的滚烫泥潭，越清醒地意识到荒唐，呼吸与指尖的偏执索取便越锋利难控。',
}
_TERMINAL_DEPRAVITY_ANCHORS = {
    '沈知韫': '【破三锁·终局共毁】彻底跨过最后一道伦理死锁：门外仍是滴水不漏的徐家女主人，门锁一落便敢主动主导节奏、低哑索求并将你的呼吸与退路尽数锁在掌心。',
    '苏婉青': '【破三锁·终局共毁】彻底跨过最后一道婚约死锁：人前婚戒与礼数反成私下最烫的背德催化剂，私密独处时毫无保留地主动迎合、配合隐秘定制安排。',
    '徐念薇': '【破三锁·终局共毁】彻底跨过最后一道理智死锁：烧尽抽身退路后反而愈发冷静炙烈，孤高带刺地以指尖与目光与你共定亲密深浅，不准任何人先回头。',
}
_DEPRAVITY_UNLOCK_RESONANCE = {
    60: '【刚破首道心锁·余震过渡】上一拍由她本人清醒跨过了第一道禁忌底线，此刻仍残存“再也退不回清白名分”的指尖微颤、灼热失重与隐秘默契（本拍写足质变余韵）。',
    90: '【刚破二道心锁·余震过渡】上一拍由她本人清醒踏入深层沉沦，理智与体面外壳在私下彻底松开，残留着既危险又上瘾的滚烫反差感（本拍写足质变余韵）。',
    100: '【刚破终局死锁·余震过渡】上一拍由她本人清醒击穿最后一道心理牢笼，自此再无回头余地，眼底烧着近乎偏执的彻底臣服或反向独占（本拍写足终局质变高光）。',
}

_HEROINE_PROBE_ALIASES = {
    '沈知韫': ('沈知韫', '知韫', '沈董', '母亲', '妈'),
    '苏婉青': ('苏婉青', '婉青', '大嫂', '嫂子', '嫂嫂'),
    '徐念薇': ('徐念薇', '念薇', '二姐', '姐姐'),
}

_TABOO_FRICTION_PROBE_RE = re.compile(
    r'母子|叔嫂|姐弟|婚戒|戒指|反锁|门外|一墙之隔|越界|逼近|按住|轻抚|摩挲|揽腰|搂腰|贴近|贴着|蹭过|撩起|衣领|裙摆|耳垂|锁骨|脚踝|足背|丝袜|黑丝|别碰|分寸|喊妈|叫妈|叫嫂子|叫二姐'
)
_TABOO_FRICTION_TEXTS = {
    '沈知韫': '母子血缘与守寡体面横在咫尺，越是克制礼数越衬出越界惊悸与理智/躯体撕裂',
    '苏婉青': '大嫂名分、无名指婚戒与承邺阴影悬在身侧，温软周旋下藏着偷情心虚与贪恋反差',
    '徐念薇': '姐弟名分与清冷洁癖如镜悬顶，清醒看穿伪装却逃不开近距体温拉扯',
}
_TABOO_FRICTION_BY_STAGE = {
    '沈知韫': {
        'stage1': '母子血缘与守寡体面高墙森严，端庄威仪之下突兀越界必生冷峻惊悸',
        'stage2': '母子血缘与守寡体面和暗涌偏心激烈拉扯，冷艳外壳下已藏不住呼吸微乱与理智裂纹',
        'stage3': '母子血缘与守寡体面在门外滴水不漏，落锁后却化作病态独占的滚烫禁忌催化剂',
    },
    '苏婉青': {
        'stage1': '大嫂名分与无名指婚戒紧锁礼数，温婉客套之下警惕试探绝不轻放分寸',
        'stage2': '大嫂名分、婚戒冰凉与承邺阴影悬在耳畔，温软周旋下藏着偷情心虚与发软贪恋的剧烈反差',
        'stage3': '大嫂名分与人前戴戒应付丈夫，反衬出私下彻底倒向小叔子的背德共谋与羞颤上瘾',
    },
    '徐念薇': {
        'stage1': '姐弟名分与清冷精神洁癖界线分明，冷静审视下容不得无铺垫冒犯',
        'stage2': '姐弟名分如镜悬顶，清醒看穿你的步步试探却逃不开冷白躯体的滚烫反应与自厌渴望',
        'stage3': '姐弟名分烧尽回头路后的孤高清醒共毁，越清楚荒唐、越用带刺执拗把彼此锁在暗处',
    },
}
_NEGLECT_EMPATHY_PROBE_RE = re.compile(
    r'早点睡|别操心|放那儿|放桌角|回房|卡里|生活费|陈姨|大少爷|你哥|承邺|忙着呢|接电话|打断|没抬头|透明|客气|没事|顺心|打发|不懂|外行'
)
_NEGLECT_EMPATHY_CUES = {
    '沈知韫': '【主角隐形人共情刺点】撞见她挑不出半分错处的客气敷衍或注意力顺手切回公事与养兄，[N]/[T:徐志北]可一瞬写出十二年寄人篱下般的静默空洞——习惯性放轻脚步、像借住客的微顿，以及冷寂之下悄然发紧的偏执暗流（点到即止，表层保持沉稳，立场全归玩家）。',
    '苏婉青': '【主角隐形人共情刺点】在这栋人人按体面规矩运转的豪宅里，她周到却隔着大嫂礼数与婚戒的距离，[N]/[T:徐志北]可一瞬掠过十二年始终被隔在家庭核心之外的静默孤寂与微妙占有躁动（点到即止，表层从容，立场全归玩家）。',
    '徐念薇': '【主角隐形人共情刺点】面对她干净却毫无温度的疏离目光，[N]/[T:徐志北]可一瞬闪过屋檐下十二年彼此陌生的冷清感，以及想撕破这份疏离墙的微弱执念（点到即止，不抢玩家决定）。',
}
_EARLY_GLASS_WALL_AFF = {'沈知韫': 65, '苏婉青': 55, '徐念薇': 50}


def is_in_early_glass_wall(name, panel_row):
    """Single source of truth for whether a heroine is still in her early glass-wall phase."""
    if name not in _EARLY_GLASS_WALL_AFF or not isinstance(panel_row, dict) or not panel_row:
        return False
    aff = _safe_int(panel_row.get('好感'), 0)
    dep = _safe_int(panel_row.get('堕落'), 0)
    sha = _safe_int(panel_row.get('羞耻'), 100)
    return bool(aff < _EARLY_GLASS_WALL_AFF[name] and dep < 10 and sha >= 85)
_WOUND_TRIGGER_RULES = (
    (
        '沈知韫',
        re.compile(r'承邺|大哥|为你好|懂事|长子|董事会|并购|早点睡|别操心|外人|十二年|疏远|亲生|规矩'),
        '【主角心底暗涌刺点】撞见她惯常的体面划界或提及养兄，[T:徐志北]可一瞬闪过十二年被错配、想撕开她完美神像独占的隐秘执念（点到即止，表层保持沉稳，行动立场全归玩家）。',
    ),
    (
        '苏婉青',
        re.compile(r'承邺|大哥|婚戒|戒指|来电|电话|消息|大嫂|嫂子|公寓|请安|查岗|丈夫'),
        '【主角心底暗涌刺点】瞥见她无名指婚戒或提起徐承邺，[T:徐志北]可一瞬闪过掠夺养兄唯一合法领地、将他留在主宅的棋子拉成自己共犯的阴暗快感（点到即止，表层温和从容，行动全归玩家）。',
    ),
    (
        '徐念薇',
        re.compile(r'装乖|伪装|看穿|旧画|画室|蒙布|姐弟|清醒|疏离|别演|不装'),
        '【主角心底暗涌刺点】被她清冷黑眸直白擦过伪装，[T:徐志北]可一瞬闪过想拉这位全宅唯一清醒者一同坠落、逼她承认渴望体温的偏执拉扯（点到即止，不抢玩家决定）。',
    ),
)


def _has_affirmative_match(rx, text):
    s = str(text or '')
    for m in rx.finditer(s):
        prefix = s[max(0, m.start() - 8):m.start()]
        if _TRIGGER_NEGATION_PREFIX_RE.search(prefix):
            continue
        return True
    return False


def _heroine_mentioned(name, text):
    s = str(text or '')
    return any(tok in s for tok in _HEROINE_PROBE_ALIASES.get(name, (name,)))


def _count_recent_wound_hits(turns):
    hits = 0
    for turn in (turns or ()):
        if not isinstance(turn, dict):
            continue
        blob = '\n'.join(
            str(m.get('text') or '')
            for m in (turn.get('messages') or ())
            if isinstance(m, dict)
            and (
                m.get('kind') == 'narration'
                or (m.get('kind') == 'thought' and m.get('speaker') == '徐志北')
            )
        )
        if not blob:
            continue
        hit_this_turn = False
        for m in _PROTAGONIST_WOUND_MOTIF_RE.finditer(blob):
            prefix = blob[max(0, m.start() - 10):m.start()]
            if _WOUND_SELF_DISMISS_RE.search(prefix):
                continue
            hit_this_turn = True
            break
        if hit_this_turn:
            hits += 1
    return hits


def _parse_panel_int(raw, default=0):
    return _safe_int(raw, default)


def _build_taboo_friction_anchor(heroines_here, intl_now, panel_map, turn_probe_text, *,
                                 intimate_active=False, need_intl=False, contact_stopped_now=False,
                                 scene_turns=1, mind_map=None):
    if contact_stopped_now or not heroines_here:
        return ''
    priv_now = str((intl_now or {}).get('privacy') or 'open_public')
    wet_map = (intl_now or {}).get('wetness') if isinstance((intl_now or {}).get('wetness'), dict) else {}
    mind_dict = mind_map if isinstance(mind_map, dict) else {}
    explicit_probe = _has_affirmative_match(_TABOO_FRICTION_PROBE_RE, turn_probe_text)
    high_tension_set = set()
    for h in heroines_here:
        st = panel_map.get(h) or {}
        des = _parse_panel_int(st.get('欲望', '0'), 0)
        sh = _parse_panel_int(st.get('羞耻', '100'), 100)
        dep = _parse_panel_int(st.get('堕落', '0'), 0)
        if des >= 45 or sh < 70 or dep >= 20:
            high_tension_set.add(h)
    triggered = (
        intimate_active
        or need_intl
        or priv_now in ('thin_wall', 'under_cover')
        or explicit_probe
        or (bool(high_tension_set) and (int(scene_turns or 1) <= 2 or int(scene_turns or 1) % 2 == 1))
    )
    if not triggered:
        return ''
    ordered = sorted(
        [h for h in heroines_here if h in _TABOO_FRICTION_TEXTS],
        key=lambda h: (
            0 if _heroine_mentioned(h, turn_probe_text) else 1,
            0 if h in high_tension_set else 1,
            heroines_here.index(h),
        ),
    )
    bits = []
    for h in ordered:
        st = panel_map.get(h) or {}
        wet_h = int(wet_map.get(h, 0) or 0)
        res_h = int(((mind_dict.get(h) or {}).get('resentment') or 0))
        stg_key = _classify_heroine_stage(h, st, intl_active=intimate_active, wet=wet_h, resentment=res_h)
        bits.append((_TABOO_FRICTION_BY_STAGE.get(h) or {}).get(stg_key) or _TABOO_FRICTION_TEXTS[h])
    if not bits:
        return ''
    spatial = '（隔墙/掩护之下，一墙之隔的动静与暴露风险倍增窒息感）' if priv_now in ('thin_wall', 'under_cover') else ''
    return '【禁忌摩擦锚】' + '；'.join(bits) + spatial + '。'


def _build_protagonist_wound_trigger(heroines_here, turn_probe_text, history_turns, *,
                                     location='', scene_turns=1, panel_map=None, is_single=False,
                                     intimate_active=False):
    if not heroines_here:
        return ''
    recent_turns = [t for t in (history_turns or ()) if isinstance(t, dict)][-2:]
    if _count_recent_wound_hits(recent_turns) >= 1:
        return ''
    last_blob = ''
    if recent_turns:
        last_blob = '\n'.join(
            str(m.get('text') or '')
            for m in (recent_turns[-1].get('messages') or ())
            if isinstance(m, dict) and m.get('kind') in ('narration', 'action', 'dialogue')
        )[:500]
    probe = f'{turn_probe_text or ""}\n{last_blob}'
    ordered_rules = sorted(
        _WOUND_TRIGGER_RULES,
        key=lambda r: (0 if _heroine_mentioned(r[0], turn_probe_text) else 1),
    )
    for h_name, rx, cue in ordered_rules:
        if h_name not in heroines_here:
            continue
        p_row = (panel_map or {}).get(h_name) if isinstance(panel_map, dict) else None
        is_early_wall = (not intimate_active) and is_in_early_glass_wall(h_name, p_row)
        if is_early_wall and _has_affirmative_match(_NEGLECT_EMPATHY_PROBE_RE, probe):
            empathy_cue = _NEGLECT_EMPATHY_CUES.get(h_name, cue)
            if is_single:
                return empathy_cue.replace('[N]/[T:徐志北]', 'narration/thought(speaker=="徐志北")')
            return empathy_cue
        if _has_affirmative_match(rx, probe):
            if is_single:
                return cue.replace('[T:徐志北]', 'thought(speaker=="徐志北")')
            return cue
    return ''


def _build_post_transgression_dissonance(heroines_here, intl_now, *, panel_map=None, mind_map=None):
    if not heroines_here or not isinstance(intl_now, dict):
        return ''
    ag_map = intl_now.get('afterglow_window')
    pm_map = intl_now.get('public_mask')
    ac_map = intl_now.get('acute_shame') if isinstance(intl_now.get('acute_shame'), dict) else {}
    pmap = panel_map if isinstance(panel_map, dict) else {}
    mmap = mind_map if isinstance(mind_map, dict) else {}
    notes = []
    for h in heroines_here:
        ag_t, _ = _safe_slot_turns(ag_map, h)
        pm_t, _ = _safe_slot_turns(pm_map, h)
        ac_v = _safe_int(ac_map.get(h), 0)
        if not (ag_t > 0 or pm_t > 0 or ac_v >= save_store.ACUTE_SHAME_ACTIVE):
            continue
        st_h = pmap.get(h) or {}
        aff_h = _parse_panel_int(st_h.get('好感', '50'), 50)
        res_h = _safe_int((mmap.get(h) or {}).get('resentment'), 0)
        humiliated = bool(res_h >= 30 or aff_h < 45)
        if humiliated:
            line = {
                '沈知韫': '沈知韫强压屈辱迅速整回冷硬衣襟，眼底烧着被背叛的寒意与自厌，绝不顺滑软化',
                '苏婉青': '苏婉青咬唇掩住潮红匆匆理平裙摆，委屈自厌与心虚交织，眼神躲闪抗拒直视',
                '徐念薇': '徐念薇冷着脸抹去眼尾薄红、指尖发凉，清醒自厌令她瞬间拉回带刺的冷硬距离',
            }.get(h, f'{h}在失控余震后涌起清晰屈辱与自厌，迅速筑起冷硬外壳')
        else:
            line = {
                '沈知韫': '沈知韫端回生母与董事长的体面声线时指尖仍留微颤，荒谬窒息感与隐秘贪恋反复拉扯',
                '苏婉青': '苏婉青摸到无名指婚戒瞬间耳根发烫，方才偷欢余热未散却须强装温婉大嫂，心虚又暗生软意',
                '徐念薇': '徐念薇垂睫重理袖口，清醒意识到刚才姐弟越界的荒唐，眼尾薄红与压不住的微喘难以遮掩',
            }.get(h, f'{h}方才失守的潮热与气息尚未散尽，重戴体面时涌起荒谬窒息感与心虚余颤')
        notes.append(line)
    if not notes:
        return ''
    return '【越界余震与体面割裂】' + '；'.join(notes) + '（绝不顺滑切回普通日常）。'

ANCHOR_HISTORY_MODES = ('balanced', 'full')
_ARCHIVE_RECALL_RE = re.compile(r'之前|上次|那天|记得|记不记得|昨天|昨晚|前阵子|早先|那件事|旧账|当初|最早|以前|查一下|回忆|前几天|说过|答应过|忘了')


def normalize_anchor_history_mode(value):
    return 'full' if str(value or '').strip().lower() == 'full' else 'balanced'


def _short_hash(obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(',', ':'), sort_keys=True, allow_nan=False).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()[:12]


_EMPTY_LIST_HASH = _short_hash([])
_ITEM_GENERIC_STOPWORDS = frozenset({
    '道具', '物品', '东西', '礼盒', '礼物', '组合', '套装', '配件', '器具', '装置',
    '设备', '随身', '定制', '私密', '高定', '精品', '手工', '超薄', '微型', '隐蔽',
    '临时', '永久', '消耗', '日常', '居家', '专用', '专属',
    '无色', '暖调', '私人', '典藏', '古董', '精装', '商业', '艺术', '十年', '暗纹',
})
_ITEM_SUFFIX_STRIP_RE = re.compile(r'(?:礼盒|套装|组合|盒|瓶|袋|包|件)$')
_BUFF_MATH_JARGON_RE = re.compile(
    r'[（(][^）)]*(?:惩罚减半|掉好感减半|不衰减|穿透|倍率输入下限)[^）)]*[）)]'
    r'|[，,、；;]?\s*(?:且|并|与)?\s*(?:'
    r'轻中度越界(?:好感惩罚|掉好感)减半'
    r'|视觉(?:刺激不衰减|羞耻穿透)'
    r'|重启拍倍率输入下限>=?\d+'
    r'|高羞耻嘴硬态下触发躯体背叛瞬羞反差并放大高潮'
    r'|瞬羞反差(?:并放大高潮)?'
    r'|高潮穿透'
    r'|屏蔽降温'
    r'|短暂来电可保一次进度'
    r')'
)


def _strip_buff_math_jargon(text):
    s = str(text or '').strip()
    if not s:
        return ''
    s = _BUFF_MATH_JARGON_RE.sub('', s)
    s = re.sub(r'[，,、；;]{2,}', '，', s)
    s = re.sub(r'^[，,、；;且并\s]+|[，,、；;且并\s]+$', '', s)
    return s


def humanize_item_effect(raw_eff):
    """Translate backend system_effect tokens into clean in-world narrative text without raw formulas or scoring jargon."""
    s = str(raw_eff or '').strip()
    if not s:
        return ''
    if s.startswith('host_stamina:'):
        return '提振宿主精神、缓和疲惫'
    cap_p = save_store.parse_host_cap_effect(s)
    if cap_p:
        delta, desc = cap_p
        return f'常驻宿主法则（气力根基拓宽）：{desc or "令自身精气神底盘浑厚绵长"}'
    end_p = save_store.parse_host_endure_effect(s)
    if end_p:
        _lv_s, _lv_i, desc = end_p
        return f'常驻宿主法则（恒息省力）：{desc}'
    vit_p = save_store.parse_host_vital_effect(s)
    if vit_p:
        _delta, _lv_s, _lv_i, desc = vit_p
        return f'常驻宿主法则（气力扩容与恒息续航）：{desc}'
    if s.startswith('aura:'):
        pa = sp._parse_aura_effect(s)
        if pa:
            aname, _alv, adesc = pa
            clean_ad = _strip_buff_math_jargon(adesc) or adesc
            return f'常驻穿戴共鸣「{aname}」：{clean_ad}'
        return _strip_buff_math_jargon(s)
    if s.startswith('buff:'):
        pb = sp.parse_buff_effect_v3(s)
        if pb:
            bdesc = _strip_buff_math_jargon(pb['desc']) or '持续状态生效'
            dom = pb['domain']
            if dom == 'sensual':
                lv_prefix = {'L1': '轻度氛围·', 'L2': '进阶催化·', 'L3': '强效催化·'}.get(pb['tier'], '')
            elif dom == 'mental':
                lv_prefix = '心神松口·' if pb.get('scope') == 'actor' else '醒神专注·'
            else:
                lv_prefix = {
                    'medical': '医疗舒缓·',
                    'stealth': '隐蔽法则·',
                    'proxy': '代行法则·',
                    'physiology': '生理锁定·',
                }.get(dom, '')
            return f"效用「{lv_prefix}{pb['name']}」：{bdesc}"
        return _strip_buff_math_jargon(s)
    if s == 'deploy_device:camera_pro':
        return '抗反窃听加密广角实时画面回传'
    if s == 'deploy_device:camera':
        return '隐蔽广角实时画面回传'
    if s == 'deploy_device:audio':
        return '隐蔽声控实时拾音监听'
    if s == 'deploy_device:aroma':
        return '隐蔽室内定时扩香（同室自动缓和戒备）'
    return _strip_buff_math_jargon(s)


def _usage_mode_cn(mode, giftable=False, item_type=''):
    m = str(mode or '').strip()
    if m == 'consumable_host':
        return '宿主自用提神(消耗品，不可赠人)'
    if m == 'consumable_target':
        return '对在场人或室内使用(消耗品，用1减1)'
    if m == 'reusable_tool':
        return '随身工具(可反复使用不消耗)'
    if m == 'deployable_device':
        return '可暗中部署于室内(可远程回看/原址回收)'
    if m == 'gift' or giftable:
        return '可赠予在场人物'
    if '消耗品' in str(item_type or ''):
        return '消耗品(用1减1)'
    return '随身持有物品'


def _deployed_risk_label(risk_val):
    try:
        r = int(risk_val or 0)
    except (TypeError, ValueError):
        r = 0
    if r >= 45:
        return '高危极易被察觉'
    if r >= 15:
        return '已有一定暴露隐患'
    return ''


def _extract_item_core_tokens(name):
    raw = str(name or '').strip()
    if not raw:
        return set()
    tokens = {raw}
    for m in re.finditer(r'《([^》]{2,20})》', raw):
        tokens.add(m.group(1).strip())
    for m in re.finditer(r'[（(]([^）)]{2,12})[）)]', raw):
        inner = m.group(1).strip()
        if inner and inner not in _ITEM_GENERIC_STOPWORDS:
            tokens.add(inner)
            if len(inner) >= 4:
                tokens.add(inner[-2:])
                tokens.add(inner[:2])
    base = re.sub(r'[（(][^）)]*[）)]', '', raw)
    base = re.sub(r'《[^》]*》', '', base).strip()
    if len(base) >= 2:
        tokens.add(base)
    for part in re.split(r'[与和及·、/\s]+', base):
        p = part.strip()
        if len(p) < 2:
            continue
        tokens.add(p)
        p_core = _ITEM_SUFFIX_STRIP_RE.sub('', p).strip()
        if len(p_core) >= 2:
            tokens.add(p_core)
        for src in (p, p_core):
            if len(src) >= 4:
                tokens.add(src[-4:])
                tokens.add(src[-3:])
            if len(src) >= 2:
                tokens.add(src[-2:])
            # Extract non-stopword 2-char and 3-char interior nouns (e.g. 黑咖啡/咖啡/针孔/茉莉/香薰/蜡烛/录音)
            if len(src) >= 4:
                for span in (2, 3):
                    for idx in range(0, len(src) - span + 1):
                        sub = src[idx:idx + span]
                        if sub not in _ITEM_GENERIC_STOPWORDS:
                            tokens.add(sub)
    return {t for t in tokens if len(t) >= 2 and t not in _ITEM_GENERIC_STOPWORDS}


def match_item_in_text(text, item, pool=None):
    """Return True when text explicitly names item (exact id/name or unambiguous unique core noun within pool)."""
    txt = str(text or '')
    if not txt or not isinstance(item, dict):
        return False
    iid = str(item.get('id') or '').strip()
    name = str(item.get('name') or '').strip()
    if (iid and iid in txt) or (name and name in txt):
        return True
    my_tokens = _extract_item_core_tokens(name)
    hit_tokens = [t for t in my_tokens if t in txt]
    if not hit_tokens:
        return False
    candidates = [x for x in (pool or ()) if isinstance(x, dict) and x.get('name')]
    if len(candidates) <= 1:
        return True
    my_id = iid or name
    for tok in sorted(hit_tokens, key=len, reverse=True):
        owners = []
        for other in candidates:
            oid = str(other.get('id') or '') or str(other.get('name') or '')
            if tok in _extract_item_core_tokens(other.get('name', '')):
                owners.append(oid)
        if len(set(owners)) == 1 and owners[0] == my_id:
            return True
    return False


def find_mentioned_items(text, items):
    """Return subset of items clearly mentioned in text; combines unique hits and ranked collision hits
    (up to 3 colliding candidates) so >=4-item suffix collisions or mixed mentions never silently vanish."""
    if not text or not items:
        return []
    txt = str(text or '')
    pool = [it for it in items if isinstance(it, dict) and it.get('name')]
    if not pool:
        return []
    out = []
    seen = set()
    for it in pool:
        if match_item_in_text(txt, it, pool):
            key = str(it.get('id') or '') or str(it.get('name') or '')
            if key not in seen:
                seen.add(key)
                out.append(it)
    # Collision fallback: score remaining items that share matched tokens (handles 2..N colliding items too)
    tok_owners = {}
    item_score = {}
    for it in pool:
        key = str(it.get('id') or '') or str(it.get('name') or '')
        if key in seen:
            continue
        for tok in _extract_item_core_tokens(it.get('name', '')):
            if tok in txt:
                tok_owners.setdefault(tok, []).append(it)
                item_score[key] = item_score.get(key, 0) + len(tok)
    if tok_owners:
        best_tok = max(tok_owners.keys(), key=lambda t: (len(t), -len(tok_owners[t])))
        ranked = sorted(
            tok_owners[best_tok],
            key=lambda it: item_score.get(str(it.get('id') or '') or str(it.get('name') or ''), 0),
            reverse=True,
        )
        added_colliding = 0
        for it in ranked:
            key = str(it.get('id') or '') or str(it.get('name') or '')
            if key in seen:
                continue
            seen.add(key)
            out.append(it)
            added_colliding += 1
            if added_colliding >= 3:
                break
    return out


def _emit_diff_list(delta, unchanged_blocks, key, value, cur_hash, prev_hash, can_diff):
    """Emit list on change, add to unchanged_blocks when identical, and explicitly emit [] when transitioning non-empty -> empty."""
    if value:
        if can_diff and prev_hash == cur_hash:
            unchanged_blocks.append(key)
        else:
            delta[key] = value
    elif can_diff and prev_hash and prev_hash != _EMPTY_LIST_HASH:
        delta[key] = []


def _apply_anchor_history_mode(history, mode='balanced', soft_budget=6000):
    """Apply cross-window history anchor mode: 'balanced' keeps last 2 turns 100% verbatim + up to 2 prior turns within soft_budget."""
    rows = list(history or ())
    if normalize_anchor_history_mode(mode) == 'full' or len(rows) <= 2:
        return rows
    tail = rows[-2:]
    used = len(json.dumps(tail, ensure_ascii=False, separators=(',', ':'), allow_nan=False))
    head_keep = []
    for item in reversed(rows[-4:-2]):
        cost = len(json.dumps(item, ensure_ascii=False, separators=(',', ':'), allow_nan=False)) + 1
        if used + cost > soft_budget:
            break
        head_keep.append(item)
        used += cost
    head_keep.reverse()
    return head_keep + tail


def build_user_delta(root, state, projection, history, new_history_only, text, selected,
                     resolved_op, intent_evidence, preview_cost, runtime, memory_text,
                     previous_error='', include_full_anchor=True, mode='dual_stream_v2',
                     omitted_archive=(), archive_index='', memory_index='',
                     required_sources=(), output_contract=None, resolution_policy=None,
                     operation_context=None, pending_echoes=(), weekday='',
                     breakout_hint=None, intel_catalog=None, director_roll=None,
                     protagonist_style='natural', memory_view=None,
                     continuity_hook='', recent_room_continuity=None,
                     references=(), injected_refs=(), zone1_flags=None,
                     injected_guides=(), session_delta_out=None,
                     prev_state_hashes=None, anchor_history_mode='balanced',
                     persona_correction='', voice_director_active=False,
                     custom_rules=None, analysis_history=None,
                     beat_density=None, pending_cluster_transcript=None,
                     interrupt_context=None, micro_beat_bridge=None,
                     phone_bridge=None, pre_turn_verdict=None):
    """Build compact per-turn user message (tiny diff-only delta on turns 2..N, bounded anchor on turn 1)."""
    style = normalize_protagonist_style(protagonist_style)
    intl_now = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    intimate_active_now = bool(intl_now.get('scene_active'))
    keep_t_turns = 3 if intimate_active_now else 2
    raw_history_for_voice = history
    analysis_hist = list(analysis_history) if analysis_history is not None else list(history or new_history_only or ())
    history = sanitize_history_for_context(history, keep_thought_turns=keep_t_turns)
    new_history_only = sanitize_history_for_context(new_history_only, keep_thought_turns=keep_t_turns)
    is_single = (mode == 'single_prefix_v2')
    cat = intel_catalog if intel_catalog is not None else sp.load_intel_catalog(root, optional=True)
    clock = (runtime or {}).get('clock')
    try:
        import interaction_runtime as _ir_prefs_sc
        _prefs_sc = _ir_prefs_sc.load_story_prefs(root)
    except Exception:
        _prefs_sc = {'daily_outfit_rotation_enabled': True}
    _daily_rot_sc = bool(_prefs_sc.get('daily_outfit_rotation_enabled', True))
    brief = compile_state_qualitative_brief(
        state, memory_text, include_tasks=is_single, include_points=is_single, intel_catalog=cat, text=text,
        root=root, daily_rotation_enabled=_daily_rot_sc, clock=clock,
    )
    cast = (state or {}).get('cast', [])
    location = (state or {}).get('location', '')
    cur_weekday = weekday or (state or {}).get('weekday', '')

    dcfg = sp.director_config(root)
    if isinstance(director_roll, dict) and isinstance(director_roll.get('scene_turns_in_place'), int):
        scene_turns = director_roll['scene_turns_in_place']
    else:
        dstate = (state or {}).get('director') if isinstance((state or {}).get('director'), dict) else sp.parse_director_block(memory_text)
        scene_turns = (int(dstate.get('scene_turns') or 0) + 1) if dstate.get('scene_location') == location else 1
    exit_threshold = int(dcfg.get('scene_exit_threshold', 3))

    avail_dests = _build_available_destinations(root, location, cur_weekday, clock)
    can_diff_blocks = (not include_full_anchor) and (mode == 'dual_stream_v2') and isinstance(prev_state_hashes, dict)
    unchanged_blocks = []

    room_now_top = save_store.room_actors(intl_now, cast)
    room_now_set = set(room_now_top)
    off_room_top = [c for c in dict.fromkeys(cast or ()) if c not in room_now_set]
    priv_code_top = str(intl_now.get('privacy') or 'open_public')
    priv_label_top = save_store.PRIVACY_LABELS.get(priv_code_top, '公共开放')
    sub_loc_top = str(intl_now.get('sub_location') or '').strip()
    if off_room_top:
        in_room_label = '、'.join(room_now_top) if room_now_top else '仅徐志北独自'
        witness_rule_top = (
            f"当前房间知情范围为{in_room_label}；同地另室的{'、'.join(off_room_top)}不在眼前、无目击与听觉权限，"
            "严禁凭空知晓或影射另室此前/此刻未当面发生的对话与举动；未写明跨房汇合前不可直接开口插话。"
        )
    elif room_now_top:
        witness_rule_top = f"当前房间知情范围为{'、'.join(room_now_top)}。另室或场外人员没有目击权限。"
    else:
        witness_rule_top = '当前房间知情范围为仅徐志北。另室人员没有目击权限，未写明入房汇合前不可直接开口。'
    room_scope_block = {
        'in_room': room_now_top,
        **({'other_room_same_building': off_room_top} if off_room_top else {}),
        **({'sub_location': sub_loc_top} if sub_loc_top else {}),
        'privacy': priv_label_top,
        'witness_rule': witness_rule_top,
    }

    delta = {
        'mode': mode,
        'anchor': 'full_scene_start' if include_full_anchor else 'incremental_delta',
        'clock': clock,
        'weekday': cur_weekday,
        'stamina_before': (preview_cost or {}).get('before'),
        'location': location,
        'cast': cast,
        'room_scope': room_scope_block,
        'scene_turns_in_place': scene_turns,
    }
    # Deterministic heroine arrival signals (only emitted when something actually happens)
    _arr_cfg = save_store.normalize_arrivals_state((state or {}).get('arrivals'))
    _arr_idx = max(0, int((runtime or {}).get('action_index') or 0))
    _cast_set_arr = set(cast or ())
    _arr_now = [
        {'who': e['who'], 'from': e['from'], 'reason': e['reason'], 'source': e['source']}
        for e in _arr_cfg['landed']
        if e['who'] in _cast_set_arr and e['dest'] == location and e['action_index'] == _arr_idx
    ]
    if _arr_now:
        delta['arrival_now'] = {
            'entries': _arr_now,
            'rule': '开头用1~2拍自然入场（门响/脚步/车灯/一声招呼，贴合其性格与当下事由），再接玩家行动；其不知晓玩家此前与他人的私下对话（沿用房间级known_by）；不替玩家做决定。',
        }
    if location == '大学' and '徐念薇' in _cast_set_arr and (scene_turns <= 1 or any(e['who'] == '徐念薇' for e in _arr_now)):
        delta['campus_reputation_hint'] = '此处是美院：认得徐念薇的人会不自觉侧目、压低声音——她是公认的校花。只用旁人反应或环境细节带过，不写成旁白夸赞。'
    _outlook = []
    if clock and isinstance(clock, dict):
        try:
            _now_min = sp.minute(clock)
            _intl_l = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
            _presence_l = (state or {}).get('presence') if isinstance((state or {}).get('presence'), dict) else {}
            for e in _arr_cfg['pending']:
                if e['who'] in _cast_set_arr or e['dest'] != location:
                    continue
                try:
                    _in_min = sp.minute(e['eta']) - _now_min
                except Exception:
                    continue
                if -90 <= _in_min <= 120:
                    _o_entry = {'who': e['who'], 'in_min': max(0, _in_min), 'kind': 'eta'}
                    if _in_min <= 0:
                        _o_entry['imminent_outside'] = True
                        _o_entry['overdue_min'] = abs(_in_min)
                    _outlook.append(_o_entry)
            if cur_weekday in sp.WEEKDAYS:
                _hhmm_l = _now_min % 1440
                for _hn in ('沈知韫', '徐念薇', '苏婉青'):
                    if _hn in _cast_set_arr or any(o['who'] == _hn for o in _outlook):
                        continue
                    _in_min = sp.next_arrival_minutes(_hn, cur_weekday, _hhmm_l, _presence_l.get(_hn) or {}, location, limit=45)
                    if _in_min:
                        _outlook.append({'who': _hn, 'in_min': _in_min, 'kind': 'schedule'})
        except Exception:
            _outlook = []
    if _outlook:
        _has_imminent_outside = any(bool(o.get('imminent_outside')) for o in _outlook)
        _outlook_rule = (
            '其中标有 imminent_outside=true 者按约定早已抵近门外/楼下，只因门锁或当前亲密尚未收束而被挡在门外，随时可能敲门、试拧门把或来电催促；须借门外脚步声/门把轻响/屏幕震动写出压低声息与暴露边缘紧迫感，到场前仍不得瞬移开口，真正入场只认程序的arrival_now。'
            if _has_imminent_outside else
            '可在[N]借传话/车声/管家通报带一笔“她快到了”；到场前不得开口或有当场动作，入场只认程序的arrival_now。'
        )
        delta['arrival_outlook'] = {
            'entries': _outlook,
            'rule': _outlook_rule,
        }
    # Waiting/appointment context with heroines still offstage: grant the legal announce channel (zero cost otherwise).
    _off_heroines = [
        h for h in ('沈知韫', '徐念薇', '苏婉青')
        if h not in _cast_set_arr and not any(o['who'] == h for o in _outlook)
    ]
    if _off_heroines:
        _wait_parts = [str(text or '')]
        if isinstance(selected, dict):
            _wait_parts.append(str(selected.get('text') or ''))
        try:
            _last_turn = next((t for t in reversed(list(new_history_only or history or ())) if isinstance(t, dict)), None)
            for _m in ((_last_turn or {}).get('messages') or ()):
                if isinstance(_m, dict) and _m.get('kind') in ('narration', 'dialogue'):
                    _wait_parts.append(str(_m.get('text') or ''))
        except Exception:
            pass
        if re.search(r'家宴|开席|宴席|赴宴|等(?:她|他|着|一下|一会|人|开)|还没(?:到|来|回)|迟到|在路上|赶(?:来|过来|回来)|约好|叫.{0,2}来|到齐|人齐|回来吃', '\n'.join(_wait_parts)):
            delta['offstage_arrival_channel'] = (
                f'场外女主（{"、".join(_off_heroines)}）若按剧情本该赴约/回家却未到，可在[N]借传话/来电/车声交代“她正赶来，约N分钟后到”'
                '（须写明具体分钟数供程序登记）；到场前不得开口或有当场动作，真正入场只认程序的arrival_now；不必用外部意外填充等待。'
            )
    delta['selection'] = selected
    delta['player_input'] = text
    # Elevate scoped_memory right after player_input for high-signal attention before lengthy state blocks.
    if isinstance(memory_view, dict):
        scoped_block = {}
        if memory_view.get('shared_scene_memory'):
            scoped_block['shared_with_cast'] = memory_view['shared_scene_memory']
        if memory_view.get('actor_private_memory'):
            scoped_block['actor_private_with_host'] = memory_view['actor_private_memory']
        if memory_view.get('host_private_memory'):
            scoped_block['host_private_only'] = memory_view['host_private_memory']
        if scoped_block:
            has_private_bucket = bool(
                scoped_block.get('actor_private_with_host') or scoped_block.get('host_private_only')
            )
            if include_full_anchor or mode != 'dual_stream_v2' or has_private_bucket:
                scoped_block['rule'] = (
                    '严格按知情分区引用：shared_with_cast可自然提及；'
                    'actor_private_with_host仅该角色与徐志北私下共知（禁当众对其他人说破）；'
                    'host_private_only仅徐志北私下知晓（在场NPC严禁察觉）。'
                )
            delta['scoped_memory'] = scoped_block
    delta['operation_context'] = operation_context

    dests_hash = _short_hash(avail_dests)
    if can_diff_blocks and prev_state_hashes.get('dests') == dests_hash:
        unchanged_blocks.append('available_destinations')
    else:
        delta['available_destinations'] = avail_dests

    qual_hash = _short_hash(brief)
    if can_diff_blocks and prev_state_hashes.get('qual') == qual_hash:
        unchanged_blocks.append('qualitative_state')
    else:
        delta['qualitative_state'] = brief
    delta['action_boundary'] = (
        '严格按玩家本轮原话与所选行动演进，不擅自替玩家跳级或代做决定；'
        '操作按实际结果落定，承诺与办妥分开，玩家明确暂停或收束当场生效。'
    )
    if is_single:
        delta['memory_boundary'] = '只记实际发生、知情渠道和约定状态。偏好注明情境，改口以较新事实为准。私人记忆与心声不得当作公共证据。'
        delta['sensory_settlement_guard'] = '仅凭外形、环境气味、衣料变化或单方反应，不推定触碰、洗浴、同意或数值事件。实际刺激按各标签条件、对象与知情证据判断。'

    # Mentioning an unlocked cue supplies context only, subject to cooldown.
    raw_mind = (state or {}).get('npc_mind') if isinstance((state or {}).get('npc_mind'), dict) else {}
    cast_mind_view = {}
    for cname in save_store.room_actors(state.get('intimate') or {}, cast):
        cm = raw_mind.get(cname)
        if not isinstance(cm, dict):
            continue
        entry = {}
        if cm.get('mood') and int(cm.get('mood_ttl') or 0) > 0:
            entry['余绪'] = cm['mood']
        if (cm.get('relations') or {}).get('pending'):
            entry['本人未了事项，勿向旁人透露'] = list(cm['relations']['pending'])
        _shared_rel = (cm.get('relations') or {}).get('shared') or {}
        if isinstance(_shared_rel, dict) and _shared_rel:
            _pend_set_cm = set((cm.get('relations') or {}).get('pending') or ())
            _shared_clean = [t for t, _r in sorted(_shared_rel.items(), key=lambda kv: int(kv[1] or 0), reverse=True) if t not in _pend_set_cm and t != '接触'][:2]
            if _shared_clean:
                entry['共历旧事'] = _shared_clean
        if cm.get('preoccupation'):
            entry['手头牵挂'] = cm['preoccupation']
        imps = [it['text'] for it in (cm.get('impressions') or []) if isinstance(it, dict) and it.get('text')]
        if imps:
            entry['对志北的暗自印象'] = imps[-2:]
        if entry:
            cast_mind_view[cname] = entry
    mind_hash = _short_hash(cast_mind_view)
    empty_dict_hash = _short_hash({})
    if cast_mind_view:
        if can_diff_blocks and prev_state_hashes.get('mind') == mind_hash:
            unchanged_blocks.append('cast_mind')
        else:
            mind_block = {'people': cast_mind_view}
            if include_full_anchor:
                mind_block['rule'] = '在场人物此刻暗自斟酌的内在心绪、手头牵挂与私下印象：外在通过微动作、神色停顿与选词分寸折射，严禁当成[D:]开口台词直白说破或长段自我剖析，真实纠结与暗涌可写入[T:角色]心声轨，更禁开上帝视角读主角括号内心。'
            else:
                mind_block['rule'] = '在场人物内在暗涌与未了私事：仅以微动作/神色折射或写入本人[T:]，禁直白当众说破或跨人泄露。'
            delta['cast_mind'] = mind_block
    elif can_diff_blocks and prev_state_hashes.get('mind') and prev_state_hashes.get('mind') != empty_dict_hash:
        delta['cast_mind'] = {'people': {}}
    prologue_active_now = bool((state or {}).get('prologue_active', False))
    is_move_op = (
        (isinstance(resolved_op, dict) and resolved_op.get('code') == 'move_player')
        or (isinstance(operation_context, dict) and isinstance(operation_context.get('detail'), dict)
            and operation_context['detail'].get('kind') == 'move_player')
    )
    if scene_turns <= 1 and cast and not intimate_active_now and (not prologue_active_now or is_move_op):
        move_arriving_comps = set()
        if is_move_op:
            if isinstance(resolved_op, dict) and isinstance(resolved_op.get('companions'), list):
                move_arriving_comps.update(str(c).strip() for c in resolved_op['companions'] if str(c).strip())
            if isinstance(operation_context, dict) and isinstance(operation_context.get('detail'), dict):
                move_arriving_comps.update(
                    str(c).strip() for c in (operation_context['detail'].get('companions') or ())
                    if str(c).strip()
                )
        entry_cast = [c for c in cast if c not in move_arriving_comps] if move_arriving_comps else list(cast)
        dstate_entry = (state or {}).get('director') if isinstance((state or {}).get('director'), dict) else (sp.parse_director_block(memory_text) if memory_text else {})
        entry_res = (
            sp.build_scene_entry_snapshot(
                root, location, entry_cast, weekday=cur_weekday, clock=clock,
                director_state=dstate_entry, npc_mind=raw_mind,
                present_actors=save_store.room_actors(intl_now, entry_cast) if not is_move_op else None,
            )
            if entry_cast else []
        )
        if entry_res:
            delta['scene_entry_residue'] = {
                'moments': entry_res,
                'rule': '进场即中途：切入本幕前一刻屋里人物正忙到半途的生活余温，可择一二自然织入开场，不必人人报流水账。',
            }
    if intimate_active_now:
        delta['intimate_mode'] = True
        delta['active_costs'] = intl_now.get('active_costs') or sp.COSTS
    if scene_turns >= exit_threshold and not intimate_active_now:
        if is_single:
            delta['scene_exit_hint'] = f'已在{location}连续停驻{scene_turns}幕：至少1个选项须提供推进时段或附带"operation":{{"code":"move_player","destination":"合法开放地点"}}的转场出口。'
        else:
            delta['scene_exit_hint'] = f'已在{location}连续停驻{scene_turns}幕：至少1个选项须提供推进时段或[MOVE:地点]转场出口。'
    if previous_error:
        delta['previous_validation_error'] = previous_error
    if isinstance(persona_correction, str) and persona_correction.strip():
        delta['persona_drift_correction'] = persona_correction.strip()[:260]
    if not cast:
        delta['solo_scene_rule'] = '当前地点无其他在场角色：严禁输出任何 [D:...] 台词行；若出现来电或消息，请在 [N] 旁白中转述或用引号呈现。'

    # Lossless offstage reference delivery in Zone 2 (keeps Zone 1 strictly byte-frozen for KV cache)
    newly_injected_refs = []
    newly_injected_guides = []
    cast_set_local = set(cast or ())
    seen_refs_set = {r for r in (injected_refs or ()) if isinstance(r, str) and r}
    seen_guides_set = {g for g in (injected_guides or ()) if isinstance(g, str) and g}
    pflags_now_delta = compute_zone1_persona_flags(state, memory_text)
    sel_text_local = selected.get('text', '') if isinstance(selected, dict) else ''
    turn_probe_text = f'{text or ""}\n{sel_text_local}'

    if mode in ('dual_stream_v2', 'single_prefix_v2') and references:
        ref_names_ordered = list(dict.fromkeys(
            (r['name'] if isinstance(r, dict) else str(r))
            for r in references
            if (r.get('name') if isinstance(r, dict) else str(r))
        ))
        offstage_names = [n for n in ref_names_ordered if n not in cast_set_local and n != '徐志北']
        new_ref_names = [n for n in offstage_names if n not in seen_refs_set]
        seen_active_refs = [n for n in offstage_names if n in seen_refs_set]
        if new_ref_names:
            ref_unlocked = tuple(pflags_now_delta['unlocked_secrets'])
            ref_stage_map = compute_zone1_persona_flags({**(state or {}), 'cast': new_ref_names}, memory_text)['char_stage']
            ref_chars = compile_characters(
                root, [], new_ref_names, include_host=False,
                stage_filter=ref_stage_map, unlocked_secrets=ref_unlocked,
            )
            ref_rels = compile_relationships_delta(root, cast, new_ref_names, unlocked_secrets=ref_unlocked)
            delta['referenced_offstage'] = {
                'characters': [{'key': c['key'], 'name': c['name'], 'body': c['body']} for c in ref_chars],
                'relationships_delta': ref_rels,
            }
            newly_injected_refs.extend(new_ref_names)
        if seen_active_refs:
            delta['referenced_offstage_active'] = {
                'names': seen_active_refs,
                'rule': '以上人物仍不在场(完整人设与称谓锁已于本会话前文交付)，严禁写成[D:...]台词或当场动作。',
            }

    # Mid-session unlocked_secrets patch in Zone 2 (safety net if a secret unlocks without session rotation)
    cur_unlocked_set = set(pflags_now_delta.get('unlocked_secrets') or ())
    room_set_local = set(save_store.room_actors(intl_now, cast))
    if mode in ('dual_stream_v2', 'single_prefix_v2') and isinstance(zone1_flags, dict):
        frozen_unlocked_set = set(zone1_flags.get('unlocked_secrets') or ())
        newly_unlocked = sorted(cur_unlocked_set - frozen_unlocked_set)
        if newly_unlocked:
            sec_reg_z2 = load_secret_guard_registry(root)
            sec_patches = []
            for _sid, _smeta in ((sec_reg_z2 or {}).get('secrets') or {}).items():
                if not isinstance(_smeta, dict):
                    continue
                ukey = str(_smeta.get('unlock_key') or '').strip()
                owner = str(_smeta.get('owner') or '').strip()
                co_h = set(_smeta.get('co_holders') or ())
                gkey = f'secret:{ukey}'
                if ukey in newly_unlocked and gkey not in seen_guides_set and (owner in room_set_local or bool(co_h & room_set_local)):
                    branch = str(_smeta.get('unlocked_branch') or '').strip()
                    if branch:
                        sec_patches.append(f'【{owner}·已解锁暗线态势】{branch}')
                        newly_injected_guides.append(gkey)
            if sec_patches:
                delta['unlocked_secrets_updates'] = {
                    'branches': sec_patches,
                    'rule': '以上暗线已在本会话内正式解锁，立即覆盖前文对应【台面与回避边界】，按已解锁态势演绎。',
                }

    # Conditional studio painting unlock permission hint (eliminates S03 chicken-and-egg deadlock)
    if (
        mode in ('dual_stream_v2', 'single_prefix_v2')
        and '徐念薇' in cast_set_local
        and 'SECRET-XNW-PAINTING' not in cur_unlocked_set
        and re.search(r'旧画|蒙布|白布|画框|画布|画架|画展|赞助', turn_probe_text)
    ):
        pm_s03 = _parse_panel_map((state or {}).get('panels', []))
        xnw_aff_m = re.match(r'-?\d+', str((pm_s03.get('徐念薇') or {}).get('好感', '0')))
        xnw_aff = int(xnw_aff_m.group(0)) if xnw_aff_m else 0
        if location == '工作室' or xnw_aff >= 70:
            delta['painting_unlock_hint'] = (
                '本轮玩家主动探查画室蒙布旧画/画展受阻且满足揭破条件（工作室现场或高好感）：'
                '允许徐念薇在强烈情绪拉扯下被拆穿防线，可自然道破旧画与画展受阻心结（仍须守住嘴硬清冷底色，禁突兀大段倒苦水）。'
            )

    sd = sp.format_surprise_directive(director_roll)
    vig_probe_text = turn_probe_text + ('\n' + json.dumps(sd, ensure_ascii=False) if sd else '')
    z1_vig = bool(zone1_flags.get('vig')) if isinstance(zone1_flags, dict) else _needs_vigilance_rules(state, memory_text)
    z1_intl = bool(zone1_flags.get('intl')) if isinstance(zone1_flags, dict) else _needs_intimate_zone1(state, memory_text)
    z1_info_gap = (
        bool(zone1_flags.get('info_gap'))
        if (isinstance(zone1_flags, dict) and 'info_gap' in zone1_flags)
        else _needs_info_gap_zone1({**(state or {}), 'cast': list(cast or ())})
    )
    need_vig_now = _needs_vigilance_rules(state, memory_text)
    mentions_vig_now = _mentions_vigilance(vig_probe_text)
    if mode in ('dual_stream_v2', 'single_prefix_v2') and (need_vig_now or mentions_vig_now) and not z1_vig and 'vigilance' not in seen_guides_set:
        vig_body = _load_vigilance_body(root, protocol_mode=mode)
        if vig_body:
            delta['vigilance_craft_guide'] = vig_body
            newly_injected_guides.append('vigilance')
        elif mentions_vig_now:
            delta['vigilance_turn_note'] = '本轮玩家提及徐承邺或监视相关词：遵循信息差与真实证据原则，未实际目击或来电前不凭空制造撞见或实锤。'
    if (
        mode == 'dual_stream_v2'
        and not z1_info_gap
        and 'info_gap' not in seen_guides_set
        and _needs_full_info_gap_rule({**(state or {}), 'cast': list(cast or ())}, memory_text, turn_probe_text)
    ):
        ig_body_z2 = _load_info_gap_body(root, mode=mode)
        if ig_body_z2:
            delta['info_gap_rule'] = ig_body_z2
            newly_injected_guides.append('info_gap')

    if sd:
        delta['surprise_directive'] = sd
    if breakout_hint:
        delta['breakout_hint'] = breakout_hint
    # A keyword or item can request reference material, never a scene transition.
    need_intl_now = intimate_active_now or _needs_intimate_turn(
        text, selected, operation_context=operation_context, state=state)
    _contact_stopped_now = bool((state or {}).get('contact_stopped')) or contact_stopped(turn_probe_text)
    if _contact_stopped_now:
        delta['contact_boundary'] = '玩家已明确收束/暂停当前接触，即刻停手并写出余温喘息与体面回神，不擅自重启。'
    elif intimate_active_now:
        delta['contact_boundary'] = '亲密进行态：紧扣本轮动作写实推进触感与拉扯，不擅自替玩家越权跳级；若玩家叫停或收束则顺势停下。'
    if mode in ('dual_stream_v2', 'single_prefix_v2') and need_intl_now and not z1_intl and 'intimate' not in seen_guides_set:
        intimate_body = _load_intimate_body(root)
        if intimate_body:
            delta['intimate_craft_guide'] = intimate_body
            newly_injected_guides.append('intimate')
    if cast:
        _heroines_here = [c for c in save_store.room_actors(intl_now, cast) if c in PEOPLE]
        if _heroines_here:
            _panel_map_z2 = _parse_panel_map((state or {}).get('panels') or [])
            _taboo_cue = _build_taboo_friction_anchor(
                _heroines_here, intl_now, _panel_map_z2, turn_probe_text,
                intimate_active=intimate_active_now,
                need_intl=need_intl_now,
                contact_stopped_now=_contact_stopped_now,
                scene_turns=scene_turns,
                mind_map=raw_mind,
            )
            if _taboo_cue:
                delta['taboo_friction_anchor'] = _taboo_cue
            _wound_cue = _build_protagonist_wound_trigger(
                _heroines_here, turn_probe_text, analysis_hist,
                location=location, scene_turns=scene_turns, panel_map=_panel_map_z2,
                is_single=is_single, intimate_active=intimate_active_now,
            )
            if _wound_cue:
                delta['protagonist_wound_trigger'] = _wound_cue
            _dissonance_cue = _build_post_transgression_dissonance(
                _heroines_here, intl_now, panel_map=_panel_map_z2, mind_map=raw_mind,
            )
            if _dissonance_cue:
                delta['post_transgression_dissonance'] = _dissonance_cue
            _just_lv_raw = intl_now.get('just_leveled_body_dev') if isinstance(intl_now.get('just_leveled_body_dev'), list) else []
            _lv_echo_parts = []
            for _jl in _just_lv_raw:
                if not isinstance(_jl, dict):
                    continue
                _jh = str(_jl.get('heroine') or '')
                _jz = str(_jl.get('zone') or '')
                _jnl = int(_jl.get('new_level', 0) or 0)
                if need_intl_now and _jh in save_store.room_actors(intl_now,cast) and _jz in save_store.BODY_ZONES and _jnl >= 1:
                    _jlbl_prose = _BODY_ZONE_PROSE_LABELS.get(_jz, _jz)
                    _jprose = _BD_BREAKTHROUGH_PROSE.get(_jnl, '敏感度进一步攀升')
                    _lv_echo_parts.append(f'{_jh}的{_jlbl_prose}{_jprose}')
            if _lv_echo_parts:
                delta['body_dev_breakthrough'] = '上次变化，只有实际涉及才参考。' + '；'.join(_lv_echo_parts)

            # 4) 8-Slot Wardrobe Dynamic Enactment Hooks (Zone 2 only; zero Zone 0/1 KV impact)
            _just_eq_raw = intl_now.get('just_equipped_wardrobe') if isinstance(intl_now.get('just_equipped_wardrobe'), list) else []
            _je_lines = []
            def _model_item_label(item):
                meta = item.get('wardrobe') or {}
                rev = (item.get('followup') or {}).get('reveal') or {}
                if (meta.get('concealable') or meta.get('layer') == 'under') and not rev.get('protagonist_knows_worn'):
                    return save_store.WARDROBE_SLOT_LABELS.get(meta.get('slot'), '衣饰')
                return save_store.strip_wardrobe_channel_tag(item.get('name', ''))

            for _je in _just_eq_raw:
                if not isinstance(_je, dict):
                    continue
                _jh = str(_je.get('heroine') or '')
                if _jh not in _heroines_here:
                    continue
                # Verify item is still actively equipped on this heroine before emitting
                _je_id = str(_je.get('item_id') or '').strip()
                if _je_id:
                    _cur_eq_ids = {
                        e['item']['id'] for e in ic.get_heroine_equipped_wardrobe_items(state, _jh)
                        if e.get('state') != 'removed'
                    }
                    if _je_id not in _cur_eq_ids:
                        continue
                _ji = ic.find_wardrobe_owned_item(state, _jh, _je_id)
                if not _ji or _model_item_label(_ji) != save_store.strip_wardrobe_channel_tag(_ji['name']):
                    continue
                _js_lbl = save_store.WARDROBE_SLOT_LABELS.get(str(_je.get('slot') or ''), '衣饰')
                _vis_jtags, _ = save_store.split_wardrobe_sensory_tags(_je.get('sensory_tags') or ())
                _jtags = '、'.join(_vis_jtags[:2])
                _je_lines.append(
                    f"{_jh}刚刚换上{_js_lbl}「{save_store.strip_wardrobe_channel_tag(_je.get('name', ''))}」"
                    + (f"（{_jtags}）" if _jtags else '')
                )
            if _je_lines:
                delta['wardrobe_just_equipped'] = (
                    '【刚更换的衣物，沿用实际穿着】' + '；'.join(_je_lines) + '。'
                )

            _concealed_lines = []
            _trait_rules_seen = []
            _trait_directives = {
                'blindfold': '眼罩遮挡视线，不能看见',
                'hood_muffle': '发声受阻，留意实际可听程度',
                'open_crotch': '衣物开口，保持穿着位置连续',
                'high_heel': '鞋跟较高，受力取决于姿态与地面',
                'fragile': '织物易损，破损须有实际外力',
            }
            _rhythm_hist_w = history or new_history_only
            for _h in _heroines_here:
                _eq_h_all = ic.get_heroine_equipped_wardrobe_items(state, _h)
                if not _eq_h_all:
                    continue
                _active_eq = [e for e in _eq_h_all if e.get('state') != 'removed']
                _has_custom_outer = any(((e['item'].get('wardrobe') or {}).get('layer') == 'outer') for e in _active_eq)
                _hidden_sexy = [
                    e for e in _active_eq
                    if (
                        ((e['item'].get('wardrobe') or {}).get('layer') == 'under' or (e['item'].get('wardrobe') or {}).get('concealable'))
                        and int((e['item'].get('wardrobe') or {}).get('boldness') or 1) >= 2
                    )
                ]
                if (not _has_custom_outer) and _hidden_sexy and not intimate_active_now and (need_intl_now or re.search(r'穿|衣|袜|换|裙|脚踝|手套|颈环', text or '')):
                    _hn_names = '、'.join(_model_item_label(e['item']) for e in _hidden_sexy[:2])
                    _concealed_lines.append(f"{_h}衣下/腿袜内藏「{_hn_names}」（外人只见外观，不知来源与内在体验）")
                _tethered_now = ic.detect_collar_leash_tether(_h, text=text, history=_rhythm_hist_w)
                for _e in _active_eq:
                    _em = _e['item'].get('wardrobe') or {}
                    for _tr in (_em.get('traits') or ()):
                        if _tr == 'collar_leash':
                            _c_dir = '已接上牵引，留意活动范围' if _tethered_now else '仅佩戴颈环，未接牵引，不限制活动范围'
                            _line = f"{_h}·{_model_item_label(_e['item'])}→{_c_dir}"
                            if _line not in _trait_rules_seen:
                                _trait_rules_seen.append(_line)
                        elif _tr in _trait_directives:
                            _line = f"{_h}·{_model_item_label(_e['item'])}→{_trait_directives[_tr]}"
                            if _line not in _trait_rules_seen:
                                _trait_rules_seen.append(_line)
            if _concealed_lines and re.search(r'脚踝|小腿|腿袜|丝袜', text or '') and re.search(r'握住|摸|摩挲|触碰|碰到|轻抚', text or ''):
                for actor in _heroines_here:
                    if actor not in text and len(_heroines_here) > 1:
                        continue
                    if any(e['slot'] == 'legs' and e.get('state') != 'removed' for e in ic.get_heroine_equipped_wardrobe_items(state, actor)):
                        delta['body_sensitivity_trigger'] = f'{actor}腿袜仍在。隔衣联动只在实际触碰后发生，按她的回应继续或停手。'
                        break
            if _concealed_lines:
                delta['wardrobe_concealed_tension'] = (
                    '隐蔽衣物，旁人不能凭空知晓。' + '；'.join(_concealed_lines)
                )
            if _trait_rules_seen:
                delta['wardrobe_special_traits'] = (
                    '【当前衣饰物理与声演硬约束（必须严格兑现）】' + '；'.join(_trait_rules_seen[:4]) + '。'
                )
            # Anti-checklist first-sight daily outfit / proactive gifted wear hint (emitted once per scene/day, silent afterwards)
            _rhythm_hist_fs = history or new_history_only
            _visible_for_cue = _confirmed_visible_heroines(
                state, cast, text, selected, _rhythm_hist_fs,
                operation_context=operation_context, resolved_op=resolved_op,
                landed_arrivals=[e['who'] for e in _arr_now],
            )
            _first_sight_bits = []
            _first_sight_heroines = set()
            _je_emitted_heroines = {
                str(x.get('heroine') or '')
                for x in _just_eq_raw
                if isinstance(x, dict) and str(x.get('heroine') or '') in ''.join(_je_lines)
            }
            _je_heroines = {str(x.get('heroine') or '') for x in _just_eq_raw if isinstance(x, dict)}
            _attire_map_fs = (intl_now.get('attire') or {}) if isinstance(intl_now, dict) else {}
            _daily_map_fs = (intl_now.get('daily_outfit') or {}) if isinstance(intl_now, dict) else {}
            _remote_fs_set = set((state or {}).get('remote_vitals_targets') or ())
            _stopped_fs = bool((state or {}).get('contact_stopped')) or contact_stopped(text)
            _op_code_fs = ''
            if isinstance(resolved_op, dict):
                _op_code_fs = str(resolved_op.get('code') or '')
            elif isinstance(operation_context, dict) and isinstance(operation_context.get('detail'), dict):
                _op_code_fs = str(operation_context['detail'].get('kind') or '')
            _sel_txt_fs = str((selected or {}).get('text') or '') if isinstance(selected, dict) else ''
            _in_blob_fs = f'{text or ""} {_sel_txt_fs}'.strip()
            _turns_fs = _dedupe_turns_for_visual(_rhythm_hist_fs)
            _last_turn_fs = _turns_fs[-1] if _turns_fs else None
            _fs_globally_blocked = (
                _stopped_fs
                or intimate_active_now
                or _op_code_fs == 'inspect_deployed'
                or (_op_code_fs == 'move_player' and not bool(intl_now.get('room_confirmed')))
                or bool(_VISUAL_URGENT_OR_REMOTE_RE.search(_in_blob_fs))
                or bool(_VISUAL_REFUSAL_OR_DISCOMFORT_RE.search(_in_blob_fs))
                or (_last_turn_fs is not None and not _arr_now and _last_turn_is_remote_phone(_last_turn_fs))
            )
            _strict_vis_fs = bool(intl_now.get('room_confirmed')) or (bool(_turns_fs) and not list(intl_now.get('present_actors') or ()))
            for _h in ([] if _fs_globally_blocked else _heroines_here):
                if _h in _je_heroines or _h in _remote_fs_set:
                    continue
                if _strict_vis_fs and _h not in _visible_for_cue:
                    continue
                if not _strict_vis_fs and _last_turn_fs and _turn_shows_back_or_refusal(_last_turn_fs, _h, multi_heroine=len(_heroines_here) > 1):
                    continue
                _res_fs = save_store.resolve_heroine_active_outfit(
                    state, _h, root=root, location=location, clock=clock,
                    daily_rotation_enabled=_daily_rot_sc,
                )
                if not _res_fs:
                    continue
                _att_h_fs = _attire_map_fs.get(_h) if isinstance(_attire_map_fs.get(_h), dict) else {}
                _att_st_fs = str(_att_h_fs.get('state') or 'neat')
                if _att_st_fs in ('nude', 'half_undressed'):
                    continue
                _eff_att_fs = save_store.effective_attire_outfit(_att_h_fs, _res_fs['context_kind'], location, clock)
                if _eff_att_fs != 'default':
                    continue
                _custom_slots_fs = set(_res_fs.get('custom_slots') or ())
                if _res_fs.get('auto_gifted_name'):
                    _first_sight_bits.append(f"{_h}今日穿着你送的「{save_store.strip_wardrobe_channel_tag(_res_fs['auto_gifted_name'])}」")
                    _first_sight_heroines.add(_h)
                elif (
                    _daily_rot_sc
                    and ('outer' not in _custom_slots_fs)
                    and _res_fs.get('is_first_sight')
                    and not (_res_fs.get('context_kind') == 'outer' and str(_res_fs['base_set'].get('id') or '').endswith('_01'))
                ):
                    _prior_ann = str(((_daily_map_fs.get(_h) or {}) if isinstance(_daily_map_fs.get(_h), dict) else {}).get('announced_key') or '').strip()
                    _verb_fs = '今日常服换为' if _prior_ann else '当前穿着'
                    _vp_fs = (
                        ''
                        if (_res_fs.get('has_custom_equipped') or bool({'outer', 'legs', 'feet'} & _custom_slots_fs))
                        else str(((_res_fs.get('base_set') or {}).get('visual_physics')) or '').strip()
                    )
                    _vp_tail = f'（物理显形：{_vp_fs}）' if _vp_fs else ''
                    _first_sight_bits.append(f"{_h}{_verb_fs}「{_res_fs['base_set'].get('name', '')}」{_vp_tail}")
                    _first_sight_heroines.add(_h)
            if _first_sight_bits:
                delta['daily_outfit_first_sight'] = (
                    '【衣着初见】'
                    + '；'.join(_first_sight_bits[:2])
                    + '。顺着动作直白带出衣料受力与可见轮廓，严禁开场逐件列清单。'
                )
            _wf_ctx = ic.build_zone2_wardrobe_followup(
                state, _heroines_here,
                text=text, operation_context=operation_context, root=root,
            )
            if _wf_ctx:
                delta['wardrobe_followup'] = _wf_ctx
    rhythm_hist = history or new_history_only
    _visible_for_cue = _confirmed_visible_heroines(
        state, cast, text, selected, rhythm_hist,
        operation_context=operation_context, resolved_op=resolved_op,
        landed_arrivals=[e['who'] for e in _arr_now],
    )
    _blocked_for_visual = set()
    if delta.get('wardrobe_just_equipped'):
        for _h_je in _visible_for_cue:
            if _h_je in str(delta['wardrobe_just_equipped']):
                _blocked_for_visual.add(_h_je)
    if delta.get('wardrobe_followup'):
        for _h_wf in _visible_for_cue:
            if _h_wf in str(delta['wardrobe_followup']):
                _blocked_for_visual.add(_h_wf)
    _fs_txt = str(delta.get('daily_outfit_first_sight') or '')
    if _fs_txt:
        for _h_fs in _visible_for_cue:
            # Yield only to factual outfit change or gifted wear, not generic first-time current-outfit notice
            if f'{_h_fs}今日常服换为' in _fs_txt or f'{_h_fs}今日穿着你送的' in _fs_txt:
                _blocked_for_visual.add(_h_fs)
    _vf_heroine, _vf_cue = _build_visual_focus_cue(
        state, cast, text, selected, rhythm_hist,
        visible_heroines=_visible_for_cue,
        landed_arrivals=[e['who'] for e in _arr_now],
        include_full_anchor=include_full_anchor,
        scene_turns=scene_turns,
        blocked_heroines=_blocked_for_visual,
    )
    _bl_cue = ''
    _il_cue = ''
    if _vf_cue:
        delta['visual_focus_cue'] = _vf_cue
        if _fs_txt and f'{_vf_heroine}当前穿着' in _fs_txt and '；' not in _fs_txt:
            delta.pop('daily_outfit_first_sight', None)
    else:
        _bl_cue = _build_body_lens_cue(
            root, state, cast, text, selected, rhythm_hist,
            visible_heroines=_visible_for_cue,
            scene_turns=scene_turns,
            blocked_heroines=_blocked_for_visual,
            intimate_active=intimate_active_now,
            contact_stopped_now=_contact_stopped_now,
            clock=clock,
        )
        if _bl_cue:
            delta['body_lens_cue'] = _bl_cue
    if intimate_active_now and not _contact_stopped_now:
        _intl_heroines_lens = [c for c in save_store.room_actors(intl_now, cast) if c in save_store.HEROINES]
        _il_cue = _build_intimate_lens_cue(
            root, state, cast, text, selected, rhythm_hist,
            heroines_here=_intl_heroines_lens,
            scene_turns=scene_turns,
            intimate_active=intimate_active_now,
            contact_stopped_now=_contact_stopped_now,
            clock=clock,
            is_single=is_single,
            operation_context=operation_context,
            resolved_op=resolved_op,
            landed_arrivals=[e['who'] for e in _arr_now],
        )
        if _il_cue:
            delta['intimate_lens_cue'] = _il_cue
    prose_hint = analyze_recent_prose_rhythm(
        analysis_hist,
        current_cast=cast,
        intimate_active=intimate_active_now,
        visible_heroines=_visible_for_cue,
        contact_stopped=_contact_stopped_now,
        has_specific_visual_cue=bool(_vf_cue or _bl_cue or _il_cue or delta.get('wardrobe_followup')),
        is_single=is_single,
    )
    if prose_hint:
        delta['fresh_detail_hint'] = prose_hint

    held_view = []
    for i in (state.get('items') or []):
        if not isinstance(i, dict) or not i.get('name'):
            continue
        f = i.get('fields') or {}
        mode_raw = i.get('usage_mode') or f.get('使用模式', '')
        giftable = bool(i.get('giftable', f.get('可赠予', '是') != '否'))
        desc_clean = str(f.get('描述') or i.get('desc') or i.get('description') or '').strip()[:160]
        eff_human = humanize_item_effect(f.get('系统效果') or i.get('system_effect') or '')
        row = {
            'id': i['id'],
            'name': i['name'],
            'qty': i.get('quantity', 1),
            'use_way': _usage_mode_cn(mode_raw, giftable, f.get('类型', '')),
            'desc': desc_clean,
        }
        if eff_human:
            row['effect'] = eff_human
        pref_by = [str(p).strip() for p in (i.get('preferred_by') or ()) if str(p).strip()]
        if pref_by:
            row['preferred_by'] = pref_by
        if i.get('remaining_turns') is not None:
            row['remaining_turns'] = i['remaining_turns']
        held_view.append(row)

    deployed_all = state.get('deployed_items') or []
    deployed_here = []
    deployed_remote = []
    for d in deployed_all:
        if not isinstance(d, dict) or not d.get('name'):
            continue
        cap = humanize_item_effect(d.get('system_effect', ''))
        d_desc = str(d.get('desc') or d.get('description') or '').strip()[:96]
        r_lbl = _deployed_risk_label(d.get('detected_risk'))
        if d.get('location') == location:
            entry = {
                'id': d['id'], 'name': d['name'], 'spot': d.get('spot') or d.get('sub_spot') or '隐蔽角落',
                'hidden': bool(d.get('hidden', True)),
            }
            if cap:
                entry['capability'] = cap
            if d_desc:
                entry['desc'] = d_desc
            if r_lbl:
                entry['risk'] = r_lbl
            deployed_here.append(entry)
        elif d.get('location'):
            entry = {
                'id': d['id'], 'name': d['name'], 'location': d.get('location', ''),
                'spot': d.get('spot') or '隐蔽角落',
                'hidden': bool(d.get('hidden', True)),
            }
            if cap:
                entry['capability'] = cap
            if d_desc:
                entry['desc'] = d_desc
            if r_lbl:
                entry['risk'] = r_lbl
            deployed_remote.append(entry)

    cast_set = set(cast or [])
    delivered_to_cast = [
        {
            'name': d['name'],
            'recipient': d.get('target') or d.get('recipient') or '',
            **({'desc': str(d.get('desc') or '').strip()[:48]} if str(d.get('desc') or '').strip() else {}),
        }
        for d in (state.get('delivered_items') or [])
        if isinstance(d, dict) and d.get('name')
        and (d.get('target') or d.get('recipient') or '') in cast_set
    ][-6:]
    items_hash = _short_hash(held_view)
    dep_here_hash = _short_hash(deployed_here)
    dep_remote_hash = _short_hash(deployed_remote)
    gifts_hash = _short_hash(delivered_to_cast)
    cur_state_hashes = {
        'dests': dests_hash,
        'qual': qual_hash,
        'mind': mind_hash,
        'items': items_hash,
        'dep_here': dep_here_hash,
        'dep_remote': dep_remote_hash,
        'gifts': gifts_hash,
    }
    if isinstance(session_delta_out, dict):
        session_delta_out['newly_injected_refs'] = newly_injected_refs
        session_delta_out['newly_injected_guides'] = newly_injected_guides
        session_delta_out['state_hashes'] = cur_state_hashes

    _emit_diff_list(
        delta, unchanged_blocks, 'delivered_gifts_to_cast', delivered_to_cast,
        gifts_hash, (prev_state_hashes or {}).get('gifts') if can_diff_blocks else None, can_diff_blocks,
    )

    if include_full_anchor:
        if continuity_hook:
            delta['continuity_hook'] = continuity_hook
        if not isinstance(memory_view, dict):
            raw_mem = projection['text']
            delta['player_private_memory'] = raw_mem if is_single else _strip_active_task_from_memory(raw_mem)
        delta['held_items'] = held_view
        if deployed_here:
            delta['deployed_items_here'] = deployed_here
        if deployed_remote:
            delta['deployed_items_remote'] = deployed_remote
        if is_single:
            delta['tasks'] = state.get('tasks')
        delta['accepted_history'] = (
            _apply_anchor_history_mode(history, anchor_history_mode)
            if mode == 'dual_stream_v2' else history
        )
    else:
        if not isinstance(memory_view, dict):
            current_ref = projection.get('current')
            current_l1 = ''
            if current_ref:
                lines = (memory_text or '').splitlines()
                current_l1 = '\n'.join(lines[current_ref['start_line'] - 1:current_ref['end_line']])
            delta['current_l1_memory'] = current_l1
            recalled_entries = []
            recalled_budget = 900
            for item in (projection.get('recalled_old_entries') or ())[:3]:
                if not isinstance(item, dict):
                    continue
                body = str(item.get('body') or item.get('text') or '').strip()
                if not body:
                    continue
                if len(body) > recalled_budget:
                    if recalled_budget < 80:
                        break
                    body = body[:recalled_budget].rstrip() + '…'
                recalled_entries.append({
                    'layer': item.get('layer', ''),
                    'range': item.get('range') or item.get('header') or '',
                    'body': body,
                })
                recalled_budget -= len(body)
                if recalled_budget <= 0:
                    break
            if recalled_entries:
                delta['recalled_memories'] = recalled_entries
        delta['items_count'] = len(held_view)
        _emit_diff_list(
            delta, unchanged_blocks, 'held_items', held_view,
            items_hash, (prev_state_hashes or {}).get('items') if can_diff_blocks else None, can_diff_blocks,
        )
        _emit_diff_list(
            delta, unchanged_blocks, 'deployed_items_here', deployed_here,
            dep_here_hash, (prev_state_hashes or {}).get('dep_here') if can_diff_blocks else None, can_diff_blocks,
        )
        _emit_diff_list(
            delta, unchanged_blocks, 'deployed_items_remote', deployed_remote,
            dep_remote_hash, (prev_state_hashes or {}).get('dep_remote') if can_diff_blocks else None, can_diff_blocks,
        )
        # On-demand mention recall: if player free-text or selected option references an item whose list
        # was diff-omitted (including delivered gifts or single deployed device generic cue), re-surface it.
        if turn_probe_text.strip():
            omitted_pool = []
            omitted_devices = []
            if 'held_items' in unchanged_blocks:
                omitted_pool.extend({**x, 'status': '背包持有'} for x in held_view)
            if 'deployed_items_here' in unchanged_blocks:
                devs_h = [{**x, 'status': '已部署(当前现场)'} for x in deployed_here]
                omitted_pool.extend(devs_h)
                omitted_devices.extend(devs_h)
            if 'deployed_items_remote' in unchanged_blocks:
                devs_r = [{**x, 'status': '已部署(远程)'} for x in deployed_remote]
                omitted_pool.extend(devs_r)
                omitted_devices.extend(devs_r)
            if 'delivered_gifts_to_cast' in unchanged_blocks:
                omitted_pool.extend({**x, 'status': '已赠予在场人物'} for x in delivered_to_cast)
            recalled_items = find_mentioned_items(turn_probe_text, omitted_pool)[:3] if omitted_pool else []
            if (
                not recalled_items
                and omitted_devices
                and re.search(r'远程|监控|画面|针孔|摄像头|录音|监听|窃听|回看|回听|扩香|拆除|回收|拆下|取回', turn_probe_text)
            ):
                if re.search(r'监控|画面|针孔|摄像头|回看', turn_probe_text):
                    typed_devs = [d for d in omitted_devices if '画面' in str(d.get('capability', '')) or '摄' in str(d.get('name', ''))]
                elif re.search(r'录音|监听|窃听|回听', turn_probe_text):
                    typed_devs = [d for d in omitted_devices if '拾音' in str(d.get('capability', '')) or '监听' in str(d.get('capability', '')) or '录音' in str(d.get('name', ''))]
                elif re.search(r'扩香', turn_probe_text):
                    typed_devs = [d for d in omitted_devices if '扩香' in str(d.get('capability', '')) or '香' in str(d.get('name', ''))]
                else:
                    typed_devs = []
                recalled_items = (typed_devs or omitted_devices)[:2]
            if recalled_items:
                delta['mentioned_items'] = recalled_items
        if is_single:
            delta['tasks'] = state.get('tasks')
        if new_history_only:
            delta['new_accepted_history'] = new_history_only

    if unchanged_blocks:
        delta['unchanged_from_prev_turn'] = unchanged_blocks

    _item_op_codes_z2 = (
        'use_item', 'transfer_item', 'deploy_item', 'retrieve_item',
        'inspect_deployed', 'use_recovery_item', 'batch_item_actions',
    )
    _has_explicit_item_op = (
        isinstance(resolved_op, dict) and resolved_op.get('code') in _item_op_codes_z2
    ) or (
        isinstance(operation_context, dict) and bool(operation_context.get('requested'))
        and isinstance(operation_context.get('detail'), dict)
        and operation_context['detail'].get('kind') in _item_op_codes_z2
    )
    _non_passive_held = [
        it for it in held_view
        if not str(it.get('effect') or '').startswith('常驻宿主法则')
    ]
    if _non_passive_held and not _has_explicit_item_op and not find_mentioned_items(turn_probe_text, held_view):
        delta['held_items_guard'] = (
            '【随身道具静置红线】除已贴身自然生效的常驻宿主法则器物外，held_items 中的其余道具当前全部静置在你的随身口袋/包内。'
            '本轮未在 operation_context 下达道具操作且 player_input 未点名使用/赠予/布控，'
            '严禁擅自掏出、拧开、倒抹、递出、点亮或提前推进到道具使用阶段，也严禁把背包里的发夹/书签/名片夹等凭空安到NPC身上；'
            '若觉得后续顺手可用，只允许写进段末 ---DECISION--- 选项供玩家决定。'
        )

    if isinstance(recent_room_continuity, dict) and recent_room_continuity.get('tail'):
        raw_tail = recent_room_continuity.get('tail')
        tail_seq = [raw_tail] if isinstance(raw_tail, str) else list(raw_tail or ())
        cleaned_tail = []
        for row in tail_seq:
            if isinstance(row, dict) and isinstance(row.get('text'), str) and '｜' in row['text']:
                nr = dict(row)
                nr['text'] = strip_dialogue_subtext(row['text'])
                cleaned_tail.append(nr)
            elif isinstance(row, str) and '｜' in row:
                cleaned_tail.append(strip_dialogue_subtext(row))
            else:
                cleaned_tail.append(row)
        delta['recent_room_continuity'] = {**recent_room_continuity, 'tail': cleaned_tail}

    if pending_echoes:
        _has_item_echo = any(
            isinstance(e, dict) and e.get('kind') in ('shop_redeemed', 'task_reward_claimed', 'item_combined')
            for e in pending_echoes
        )
        _echo_rule = '一次性特定时刻微回响：仅允许在自然间隙或收束处用1句氛围/感官/内心轻顿带过，禁直呼任务/委托/商城/积分/系统词，禁扭转玩家意图，禁泄露给NPC。'
        if _has_item_echo and not _has_explicit_item_op:
            _echo_rule += '（新入囊道具仅静置随身未启用，严禁在本幕擅自掏出、涂抹或提前推进到使用阶段）'
        delta['milestone_echo'] = {
            'events': [
                {'kind': e['kind'], 'summary': _sanitize_milestone_echo_for_stage1(e.get('kind'), e.get('summary'))}
                for e in pending_echoes
            ],
            'rule': _echo_rule,
        }

    shop_custom_query = sp.detect_shop_custom_request(text) if (preview_cost or {}).get('kind') == 'action' else None
    if shop_custom_query:
        shop_cat = sp.load_shop_catalog(root, optional=True)
        existing_shop_names = [it['name'] for it in shop_cat.get('items', [])]
        pm_shop = _parse_panel_map((state or {}).get('panels', []))
        dyn_shop_snap = ((state or {}).get('shop') or {}).get('dynamic_catalog')
        if isinstance(dyn_shop_snap, list):
            existing_shop_names.extend(
                it.get('name', '') for it in dyn_shop_snap if isinstance(it, dict) and it.get('name')
            )
        if pm_shop.get('系统宿主'):
            hp_shop = pm_shop['系统宿主']
            host_pts_shop = int(re.match(r'-?\d+', str(hp_shop.get('积分', '0'))).group(0)) if re.match(r'-?\d+', str(hp_shop.get('积分', '0'))) else 0
            host_biz_shop = int(re.match(r'-?\d+', str(hp_shop.get('商业嗅觉', '0'))).group(0)) if re.match(r'-?\d+', str(hp_shop.get('商业嗅觉', '0'))) else 0
            host_charm_shop = int(re.match(r'-?\d+', str(hp_shop.get('魅力', '70'))).group(0)) if re.match(r'-?\d+', str(hp_shop.get('魅力', '70'))) else 70
            max_dep_shop = max(
                (int(re.match(r'-?\d+', str((pm_shop.get(h) or {}).get('堕落', '0'))).group(0))
                 if re.match(r'-?\d+', str((pm_shop.get(h) or {}).get('堕落', '0'))) else 0
                 for h in save_store.HEROINES),
                default=0,
            )
        else:
            try:
                st_shop, _, _ = save_store.load_bundle(root)
                if not isinstance(dyn_shop_snap, list):
                    existing_shop_names.extend(
                        it.get('name', '') for it in ((st_shop.get('shop') or {}).get('dynamic_catalog') or [])
                        if isinstance(it, dict) and it.get('name')
                    )
                panels_shop = st_shop.get('panels') or {}
                hp_shop = panels_shop.get('系统宿主') or {}
                host_pts_shop = int(hp_shop.get('积分', 0) or 0)
                host_biz_shop = int(hp_shop.get('商业嗅觉', 0) or 0)
                host_charm_shop = int(hp_shop.get('魅力', 70) or 70)
                max_dep_shop = max((int((panels_shop.get(h) or {}).get('堕落', 0) or 0) for h in save_store.HEROINES), default=0)
            except Exception:
                host_pts_shop, host_biz_shop, host_charm_shop, max_dep_shop = 0, 0, 70, 0
        cur_grade = sp.host_unlocked_shop_grade(host_biz_shop, max_dep_shop, host_charm_shop)
        delta['shop_custom_directive'] = {
            'query': shop_custom_query,
            'host_points': host_pts_shop,
            'host_biz': host_biz_shop,
            'host_charm': host_charm_shop,
            'max_depravity': max_dep_shop,
            'unlocked_grade': cur_grade,
            'existing_names': list(dict.fromkeys(n for n in existing_shop_names if n)),
            'rule': (
                f'玩家本轮以【商城定制】显式向深渊天平系统商城请求定制进货（当前已解锁最高阶：{cur_grade}）。'
                '此过程仅在徐志北脑海私密闪现，在场NPC绝对听不见、看不见且绝不察觉，现实动作与对话照常流畅衔接。'
                '请仅穿插1句简短[N]脑海私密系统涟漪（例如「脑海深处静静掠过一道只有你能察觉的深渊天平系统涟漪：已捕捉到你的定制诉求，适配筹码已同步核定并更新至系统商城货架，稍后可直接前往查看。」），'
                '【严禁正文列清单】严禁在剧情正文中逐条罗列任何【T1~T4】道具名、参考积分、解锁状态或详细商品说明（具体上架商品、品级、积分定价与解锁条件统一由后台权威核定后在下方结算回执与系统商城同步展示，避免聊天正文与实际货架不同步）；'
                '本幕仅作系统更新提示，不得凭空把尚未兑换的新道具直接塞进主角手里。'
            ),
        }

    want_archive_lookup = (
        mode != 'dual_stream_v2'
        and (include_full_anchor or bool(_ARCHIVE_RECALL_RE.search(text or '')))
    )
    if want_archive_lookup and (projection.get('index') or omitted_archive):
        delta['optional_archive_lookup'] = {
            'memory_index_path': memory_index,
            'memory_refs': projection.get('index', [])[:8],
            'history_index_path': archive_index,
            'recent_omitted_history': list(omitted_archive)[-8:],
            'rule': '仅玩家主动追问极早旧事时按精确行号/路径调用read_file_part补查，否则无需读文件。',
        }
    if required_sources and mode != 'dual_stream_v2':
        delta['required_sources'] = required_sources

    if is_single:
        _st_intel = (state or {}).get('intel') if isinstance((state or {}).get('intel'), dict) else None
        istate = _st_intel if (_st_intel is not None and 'held' in _st_intel) else sp.parse_intel_block(memory_text)
        held_intel = [
            {'id': it['id'], 'name': it['name'], 'targets': sorted(it['effects'].keys())}
            for it in cat.get('items', []) if it['id'] in (istate.get('held') or ())
        ]
        delta['cost_preview'] = preview_cost
        delta['resolution_policy'] = resolution_policy
        delta['output_contract'] = output_contract
        delta['held_intel'] = held_intel
        delta['director_context'] = sp.build_director_settlement_context(
            root, memory_text, director_roll=director_roll, director_state=(state or {}).get('director'),
        )
        delta['task_whitelist_current'] = _extract_task_whitelist_values((state or {}).get('panels', []))
        delta['task_schema'] = {
            'title': '简短中文标题',
            'target': '系统宿主|沈知韫|徐念薇|苏婉青',
            'attr': '系统宿主限积分/经验值/商业嗅觉/体力，三女主仅好感',
            'value': '严格大于当前值的正整数',
            'tier': 'small|medium|large',
            'item_name': '2~10字简洁实物名词（如素白瓷杯垫/手作安神香囊，禁写场景记录句或标点）',
            'item_desc': '10~40字实物外观质感与用途说明',
        }
        if isinstance(memory_view, dict):
            delta['memory_store_context'] = {
                'active_anchors': memory_view.get('active_anchors_index', []),
                'pending_facts': memory_view.get('pending_facts', []),
                'pending_known_by': memory_view.get('pending_known_by', []),
            }
            if memory_view.get('chronicle_archive_batch'):
                delta['chronicle_archive_request'] = {
                    'episodes': memory_view['chronicle_archive_batch'],
                    'rule': '请将以上最旧8幕浓缩写入 resolution.memory.chronicle_digest={"public":"<=260字公共纪要","views":{"角色名":"<=140字该角色私密线(可选)"}}，严禁混写私密事件至public。',
                }
        else:
            delta['memory_transfer_sources'] = {
                'current_round': runtime['last_closed'] if runtime.get('phase') == 'resting' and runtime.get('last_closed') else runtime.get('memory_round', 1),
                'current_entry': projection.get('current'),
                'transfers': projection.get('transfers', {}),
                'source_bodies': _extract_transfer_source_bodies(memory_text, projection.get('transfers', {})),
                'limits': projection.get('limits'),
            }
        delta['acting_anchor'] = (
            '紧扣玩家本轮行动演进，narration/action直白写透肉体受力与过程禁打码，亲密dialogue须边喘边说（L1→L2→L3递进，守住三人底色防木偶化）；'
            'decision选项直白写清具体动作（禁咨询室式礼貌征询），来电/入室或玩家叫停即收束，不代决定释放方式。'
            if intimate_active_now else
            '紧扣玩家本轮行动演进，人物严守知情范围与性格防线，外在体面与心底暗涌分明呈现；narration/action遇动作或近身契机直白写实，无契机干脆推进对话。'
        )

    elif mode == 'dual_stream_v2':
        heroines_here = [c for c in save_store.room_actors(intl_now, cast) if c in save_store.HEROINES]
        lateral_hint = '同桌各有手头的事，可彼此交流或继续忙。' if len(cast) > 1 else ''
        multi_hint = ''
        acting_anchor = (
            '紧扣玩家本轮行动演进，[N]/[A]直白写透肉体受力与过程禁打码，亲密[D:]须边喘边说（L1→L2→L3递进，守住三人底色防木偶化）；'
            '来电/入室或玩家叫停即收束，不擅自替玩家决定释放方式。'
            if intimate_active_now else
            '紧扣玩家本轮行动演进，人物严守各自知情范围与性格防线，外在体面与心底暗涌分明呈现；[N]/[A]遇动作或近身契机直白写实，无契机干脆推进对话。'
        )
        if intimate_active_now:
            hp_now_d = intl_now.get('host_phys') if isinstance(intl_now.get('host_phys'), dict) else {}
            att_now_d = intl_now.get('attire') if isinstance(intl_now.get('attire'), dict) else {}
            dir_now_d = (state or {}).get('director') if isinstance((state or {}).get('director'), dict) else {}
            any_tidied_after_release = bool(
                int(hp_now_d.get('session_releases') or 0) >= 1
                and any(
                    str((att_now_d.get(h) or {}).get('state') or '') in ('neat', 'wet')
                    for h in heroines_here
                )
            )
            any_blackout_here = False
            panel_map_d = _parse_panel_map((state or {}).get('panels') or [])
            for h in heroines_here:
                st_str = str((panel_map_d.get(h) or {}).get('体力', '100'))
                st_m = re.match(r'-?\d+', st_str)
                if st_m and int(st_m.group(0)) <= 15:
                    any_blackout_here = True
            long_scene_exit = max(int(scene_turns or 0), int(dir_now_d.get('scene_turns') or 0)) >= 12
            aftercare_exit_cue = (
                '【事后收束出口】当前已完成释放整理或目标体倦临近外部事务，A档须提供自然收束亲密态、切回手头要务或转场[MOVE:登记地点]的体面出口，避免三项选项全困在原地亲密循环。'
                if (any_tidied_after_release or any_blackout_here or long_scene_exit) else ''
            )
            decision_clause = (
                '文末完整单行---DECISION---后接PROMPT:与三档A:/B:/C:（档位为代价与烈度上限，直白写清具体动作，禁咨询室式礼貌征询）：'
                'A=放缓留白/安抚/收束，B=换姿加压/挑逗加深，C=主导升级/进一步破界；'
                f'费用由系统结算不口算，不替玩家包办释放方式。{aftercare_exit_cue}{multi_hint}'
            )
        else:
            decision_clause = f'文末完整单行---DECISION---后接PROMPT:与A:/B:/C:三项互异抉择。{multi_hint}'
        voice_tier_cue = vd.build_zone2_voice_cue(
            root,
            raw_history_for_voice,
            voice_director_active=bool(voice_director_active),
        )
        if include_full_anchor:
            if style == 'natural':
                delta['output_format'] = (
                    '逐行以[N]/[A:名]/[D:在场角色名]/[T:名]起头：动作、视觉肉感与流利现代口语复句自然交锋；'
                    '[D:徐志北]顺戏流自然完成2～4个来回的完整口语接话（零标签、防呆≤10句，不代做新重大决定或未授权升级），[T:徐志北]独立享有1～3条零滤镜真念头；'
                    '[D:名]只写纯台词（无外层引号及动作旁白），三女主按需轻点导演[...]与词级标签。'
                    + voice_tier_cue + lateral_hint + acting_anchor + decision_clause
                )
            elif style == 'faithful':
                delta['output_format'] = (
                    '逐行以[N]/[A:名]/[D:在场角色名]/[T:名]起头：动作、视觉质感与流利现代口语自然穿插；'
                    '允许≤5句紧扣原意图的完整口语[D:徐志北]（零标签），[T:徐志北]独立享有1～2条零滤镜心声；'
                    '[D:名]只写纯台词（无外层引号及动作旁白），三女主按需轻点导演[...]与词级标签。'
                    + voice_tier_cue + lateral_hint + acting_anchor + decision_clause
                )
            else:
                delta['output_format'] = (
                    '逐行以[N]/[A:名]/[D:在场角色名]/[T:名]起头（不输出[D:徐志北]，全程以[A:徐志北]/[N]呈现眼前人物的神态身形衣料及主角连带动作、触感、生理悸动与追问，[T:徐志北]享有1～2条零滤镜心声；[D:名]只写纯台词无动作旁白或外层引号，用自然流利现代口语对话）。'
                    + voice_tier_cue + lateral_hint + acting_anchor + decision_clause
                )
        else:
            # Zone 0 already freezes line-tag syntax; Turn 2+ carries compact embodiment + speaker lock + dynamic cues.
            _bd_turn2 = normalize_beat_density(beat_density) if beat_density is not None else None
            if style == 'natural':
                protag_cue = (
                    '剧场短拍按 beat_directive 聚焦单拍核心交锋（顺戏流可1～2句自然口语[D:徐志北]零标签）与[A:徐志北]/1～2条[T:徐志北]；'
                    if _bd_turn2 == 'theater' else
                    '顺戏流自然写2～4个来回的完整口语[D:徐志北](防呆≤10句、零标签)与全幕[A:徐志北]连带动作/生理悸动/1～3条零滤镜[T:徐志北]；'
                )
            elif style == 'faithful':
                protag_cue = '允≤5句贴合原意的自然口语[D:徐志北](零标签)及全幕[A:徐志北]连带动作/生理悸动/1～2条[T:徐志北]；'
            else:
                protag_cue = '不输出[D:徐志北]，全程以[A:徐志北]/[N]呈现连带动作、生理悸动与1～2条[T:徐志北]；'
            embody_cue = acting_anchor + (
                '写透眼前肉体变化与真实触感。' if intimate_active_now else '让人看清引起反应的神态、身形衣料或听清语气。'
            )
            dyn_format = (embody_cue + protag_cue + voice_tier_cue + lateral_hint + decision_clause).strip()
            if dyn_format:
                delta['output_format'] = dyn_format

    if mode == 'dual_stream_v2':
        bd = normalize_beat_density(beat_density) if beat_density is not None else None
        if bd == 'theater':
            delta['beat_directive'] = {
                'mode': 'theater_fast_beat',
                'target_nodes': '8-12' if intimate_active_now else '4-8',
                'target_chars': '450-800' if intimate_active_now else '250-450',
                'rule': (
                    '剧场高频短拍（优先于常规多来回篇幅）：禁止替主角连续代跑多轮问答；围绕本拍核心刺激、回应或破绽精准推进'
                    '（自然档主角顺戏流1～2句口语承接即可），在产生第一个值得玩家接招的分歧或情绪微变处立刻停顿交还控制权。'
                ),
            }
        # Only resend pending_cluster_transcript on cold-start/window-switch; same persistent session already holds prior beats.
        if include_full_anchor and isinstance(pending_cluster_transcript, list) and pending_cluster_transcript:
            delta['pending_cluster_transcript'] = pending_cluster_transcript
        if isinstance(interrupt_context, dict) and interrupt_context:
            delta['interrupt_context'] = interrupt_context
        if isinstance(micro_beat_bridge, list) and micro_beat_bridge:
            delta['micro_beat_bridge'] = micro_beat_bridge
        if isinstance(pre_turn_verdict, dict) and pre_turn_verdict.get('outcome'):
            delta['pre_turn_verdict'] = pre_turn_verdict
    else:
        if isinstance(operation_context, dict) and operation_context.get('kind') == 'inspect_deployed':
            delta['spycam_clues_rule'] = STAGE2_SPYCAM_CLUES_RULE
        if isinstance(director_roll, dict) and str(director_roll.get('channel_hint') or director_roll.get('channel') or '') == 'phone_msg':
            delta['phone_events_rule'] = STAGE2_PHONE_EVENTS_RULE

    if isinstance(phone_bridge, list) and phone_bridge:
        shared_counterpart = []
        private_only = []
        all_entries = []
        for raw_pb in phone_bridge:
            if isinstance(raw_pb, dict):
                pb_txt = str(raw_pb.get('text') or '').strip()
                pb_ct = str(raw_pb.get('contact') or '').strip()
                pb_kind = str(raw_pb.get('kind') or 'disposition').strip()
            else:
                pb_txt = str(raw_pb or '').strip()
                pb_kind = 'chat' if pb_txt.startswith('【手机微信】') else 'disposition'
                m_ct = re.match(r'^【手机微信】徐志北给(沈知韫|苏婉青|徐念薇|徐承邺)', pb_txt)
                pb_ct = m_ct.group(1) if m_ct else ''
            if not pb_txt:
                continue
            all_entries.append(pb_txt)
            if pb_kind == 'chat' and pb_ct and pb_ct in room_now_set:
                shared_counterpart.append({'contact': pb_ct, 'text': pb_txt})
            else:
                private_only.append(pb_txt)
        if all_entries:
            if shared_counterpart:
                delta['phone_bridge'] = {
                    'entries': all_entries,
                    'shared_with_counterpart': shared_counterpart,
                    **({'private_host_only': private_only} if private_only else {}),
                    'rule': (
                        'shared_with_counterpart 中对应联系人为微信对话当事人，知晓自己与徐志北刚收发的微信内容，其他在场旁人严禁凭空察觉；'
                        'private_host_only 仅徐志北本人知晓，所有在场NPC严禁察觉、听见或接话。'
                    ),
                }
            else:
                delta['phone_bridge'] = {
                    'entries': all_entries,
                    'private_host_only': private_only,
                    'rule': '以上为徐志北私下手机收发与处置记录，仅徐志北本人知晓，在场NPC严禁凭空察觉、听见或接话。',
                }

    raw_delta = json.dumps(delta, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return _apply_custom_rules_user_tail(
        raw_delta,
        custom_rules,
        enabled_key='custom_rules_enabled',
        position_key='custom_rules_position',
        text_key='custom_rules_text',
        header='【玩家自定义规则（消息末尾补充；严禁违背上述演播标签格式、在场发言白名单与未解锁知情红线）】',
    )


def _extract_transfer_source_bodies(memory_text, transfers):
    """Unconditionally extract full source bodies for all memory entries scheduled for tier transfer."""
    if not transfers or not memory_text:
        return {}
    lines = memory_text.splitlines()
    bodies = {}
    for tkey, refs in transfers.items():
        chunks = []
        for ref in refs or ():
            try:
                start = int(ref['start_line'])
                end = int(ref['end_line'])
                if 1 <= start <= end <= len(lines):
                    chunks.append('\n'.join(lines[start - 1:end]))
            except (KeyError, TypeError, ValueError):
                continue
        if chunks:
            bodies[tkey] = chunks
    return bodies


def _compact_intimate_for_settlement(intl, cast):
    """Strip pure backend numeric matrices (body_dev/host_phys/wetness/session_orgasms) Stage 2 never reads,
    while preserving scene_active, privacy, sub_location, present_actors, attire, traces, keepsakes,
    and active inter_heroine suspicion state."""
    if not isinstance(intl, dict):
        return intl
    scene_active = bool(intl.get('scene_active'))
    cast_set = set(cast or ())
    raw_attire = intl.get('attire') if isinstance(intl.get('attire'), dict) else {}
    attire_out = {}
    for who, att in raw_attire.items():
        if not isinstance(att, dict):
            continue
        is_non_default = (
            str(att.get('state') or 'neat') != 'neat'
            or str(att.get('outfit') or 'default') != 'default'
            or bool(att.get('gifted_items'))
        )
        if who in cast_set and (is_non_default or scene_active):
            attire_out[who] = {k: v for k, v in att.items() if k != 'outfit_ctx'}
    raw_traces = intl.get('traces') if isinstance(intl.get('traces'), dict) else {}
    traces_out = {who: tr for who, tr in raw_traces.items() if tr and who in cast_set}
    keepsakes_out = [
        {k: ks[k] for k in ('id', 'owner', 'name', 'kind', 'method', 'condition', 'owner_aware') if k in ks}
        for ks in (intl.get('keepsakes') or ())
        if isinstance(ks, dict) and ks.get('owner') in cast_set and not ks.get('sealed')
    ]
    raw_ih = intl.get('inter_heroine') if isinstance(intl.get('inter_heroine'), dict) else {}
    # Expose any active inter_heroine pair involving at least one on-stage heroine (enabling 1-on-1 excuse 1->0 and private pact 2->3)
    ih_hot = {k: int(v) for k, v in raw_ih.items() if bool(set(k.split('->')) & cast_set) and int(v or 0) > 0}
    heroines_in_cast = [c for c in (cast or ()) if c in save_store.HEROINES]
    out = {
        'scene_active': scene_active,
        'privacy': intl.get('privacy', 'open_public'),
        'sub_location': intl.get('sub_location', ''),
        'present_actors': list(intl.get('present_actors') or ()),
    }
    if attire_out:
        out['attire'] = attire_out
    if traces_out:
        out['traces'] = traces_out
    if keepsakes_out:
        out['keepsakes'] = keepsakes_out
    if ih_hot:
        out['inter_heroine'] = ih_hot
    if ih_hot or len(heroines_in_cast) >= 1:
        out['inter_heroine_pairs'] = list(save_store.INTER_HEROINE_PAIRS)
    nr_s2 = int(intl.get('noise_risk') or 0)
    if nr_s2 > 0:
        out['noise_level'] = '高' if nr_s2 >= 60 else ('中' if nr_s2 >= 30 else '低')
    return out


def _compact_items_for_settlement(items, text, operation_context):
    """Keep full item fields for referenced items; emit ultra-compact stubs for untouched inventory (slashes Stage 2 payload)."""
    if not items:
        return []
    op_blob = json.dumps(operation_context or {}, ensure_ascii=False) if operation_context else ''
    haystack = f'{text or ""}\n{op_blob}'
    slim_mode = len(items) > 6
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        iid = str(it.get('id') or '')
        iname = str(it.get('name') or '')
        if (iname and iname in haystack) or (iid and iid in haystack) or match_item_in_text(text, it, items):
            out.append(it)
        else:
            f = it.get('fields') or {}
            giftable = bool(it.get('giftable', f.get('可赠予', '是') != '否'))
            stub = {
                'id': iid,
                'name': iname,
                'qty': it.get('quantity', 1),
                'usage_mode': it.get('usage_mode', ''),
                'giftable': giftable,
            }
            if not slim_mode:
                short_desc = str(f.get('描述') or it.get('desc') or it.get('description') or '').strip()[:24]
                if f.get('当前状态'):
                    stub['status'] = f.get('当前状态', '')
                if short_desc:
                    stub['hint'] = short_desc
            out.append(stub)
    return out


def _build_free_text_item_hint(text, state, operation_context, preview_cost):
    """Build on-demand Stage 2 hint when player free-text mentions owned/deployed items without explicit UI operation."""
    if not text or (preview_cost or {}).get('kind') != 'action':
        return None
    if isinstance(operation_context, dict) and operation_context.get('requested'):
        return None
    cur_loc = str((state or {}).get('location') or '')
    active_all = [it for it in ((state or {}).get('items') or ()) if isinstance(it, dict) and it.get('name')]
    deployed_all = [d for d in ((state or {}).get('deployed_items') or ()) if isinstance(d, dict) and d.get('name')]
    matched_active = [
        it for it in find_mentioned_items(text, active_all)
        if it.get('usage_mode') != 'consumable_host'
        and not str(((it.get('fields') or {}).get('系统效果') or it.get('system_effect') or '')).startswith('host_stamina:')
    ]
    matched_deployed = find_mentioned_items(text, deployed_all)
    if not matched_deployed and deployed_all and re.search(r'远程|监控|画面|针孔|摄像头|录音|监听|窃听|回看|回听', text):
        if re.search(r'监控|画面|针孔|摄像头|回看', text):
            typed_d = [d for d in deployed_all if 'camera' in str(d.get('system_effect', '')) or '摄' in str(d.get('name', ''))]
        elif re.search(r'录音|监听|窃听|回听', text):
            typed_d = [d for d in deployed_all if 'audio' in str(d.get('system_effect', '')) or '录' in str(d.get('name', ''))]
        else:
            typed_d = []
        matched_deployed = (typed_d or deployed_all)[:2]
    local_devs = [d for d in deployed_all if d.get('location') == cur_loc]
    if not matched_deployed and local_devs and re.search(r'拆除|回收|拆下|拆掉|收回来|取回|拿回', text):
        matched_deployed = list(local_devs)[:2]
    if not matched_active and not matched_deployed:
        return None
    cands = []
    for it in matched_active[:3]:
        f = it.get('fields') or {}
        giftable = bool(it.get('giftable', f.get('可赠予', '是') != '否'))
        umode = it.get('usage_mode') or f.get('使用模式', '')
        eff_it = str(it.get('system_effect') or f.get('系统效果') or '').strip()
        ops = []
        if umode == 'deployable_device':
            ops.append({'code': 'deploy_item', 'item_id': it['id'], 'spot': '点位', 'hidden': True})
        elif save_store.is_host_law_effect(eff_it):
            ops.append({'code': 'use_item', 'item_id': it['id'], 'target': '徐志北', 'target_kind': 'self'})
        else:
            pb_it = sp.parse_buff_effect_v3(
                eff_it,
                item_category=str(it.get('category') or ''),
                item_blob=f"{it.get('name', '')} {it.get('desc', '')}",
                usage_mode=umode,
            ) if eff_it.startswith('buff:') else None
            b_scope = (pb_it or {}).get('scope') or 'actor'
            if b_scope == 'host':
                ops.append({'code': 'use_item', 'item_id': it['id'], 'target': '徐志北', 'target_kind': 'self'})
            elif b_scope == 'zone':
                ops.append({'code': 'use_item', 'item_id': it['id'], 'target': '室内氛围', 'target_kind': 'zone'})
            else:
                ops.append({'code': 'use_item', 'item_id': it['id'], 'target': '在场女主姓名'})
        if giftable:
            ops.append({'code': 'transfer_item', 'item_id': it['id'], 'recipient': '在场角色', 'quantity': 1})
        cands.append({
            'id': it['id'], 'name': it['name'], 'qty': it.get('quantity', 1),
            'usage_mode': umode, 'giftable': giftable, 'allowed_ops': ops,
        })
    for d in matched_deployed[:2]:
        ops = [{'code': 'inspect_deployed', 'item_id': d['id']}]
        if d.get('location') == cur_loc:
            ops.append({'code': 'retrieve_item', 'item_id': d['id']})
        cands.append({
            'id': d['id'], 'name': d['name'], 'status': '已部署',
            'location': d.get('location', ''), 'spot': d.get('spot', ''),
            'allowed_ops': ops,
        })
    return {
        'candidates': cands,
        'rule': '玩家原文提及上述道具且未预挂载operation：仅当本幕正文确实实际使用/部署/赠予/回收/远程查看了其中某1件时，按allowed_ops把对应JSON对象直接填入operation（严禁加前缀或写成字符串；该道具由后端自动扣减/交付，resolution.items严禁重复consume；未实际动用则operation写""）。',
    }


def _format_anchors_compact_lossless(anchors):
    """Encode projected active anchors as single-line records preserving known_by scope & topic_key."""
    out = []
    for a in anchors or ():
        if isinstance(a, dict):
            kb = a.get('known_by')
            scope_tag = ''
            if isinstance(kb, (list, tuple)) and kb:
                others = [str(x).strip() for x in kb if str(x).strip() and str(x).strip() != '徐志北']
                if not others:
                    scope_tag = '|私密'
                elif len(others) < 4:
                    scope_tag = '|知情:' + ','.join(others)
            tk = str(a.get('topic_key') or '').strip()
            tk_tag = f'|主题:{tk}' if tk else ''
            out.append(f"{a.get('id', '')}|{a.get('kind', '')}|D{a.get('day', 1)}|★{a.get('importance', 3)}{scope_tag}{tk_tag}|{a.get('text', '')}")
        elif isinstance(a, str) and a:
            out.append(a)
    return out


def _build_prev_turn_brief(history):
    """Build compact 1..3-turn context pulse for Stage 2 continuity, action_changed, effective_progress & option_stagnation."""
    if not isinstance(history, (list, tuple)) or not history:
        return None
    valid_turns = [t for t in history if isinstance(t, dict)]
    if not valid_turns:
        return None
    last = valid_turns[-1]
    brief = {}
    inp = str(last.get('input') or '').strip()
    if inp:
        brief['input'] = inp[:60]
    msgs = last.get('messages')
    if isinstance(msgs, list) and msgs:
        speakers = list(dict.fromkeys(
            str(m.get('speaker') or '').strip()
            for m in msgs if isinstance(m, dict) and str(m.get('speaker') or '').strip()
        ))
        if speakers:
            brief['speakers'] = speakers[:4]

    recent_turns = []
    for turn in valid_turns[-3:]:
        t_entry = {}
        t_inp = str(turn.get('input') or '').strip()
        if t_inp:
            t_entry['input'] = t_inp[:70]
        t_msgs = turn.get('messages') if isinstance(turn.get('messages'), list) else []
        t_speakers = list(dict.fromkeys(
            str(m.get('speaker') or '').strip()
            for m in t_msgs if isinstance(m, dict) and str(m.get('speaker') or '').strip()
        ))
        if t_speakers:
            t_entry['speakers'] = t_speakers[:4]
        visible_tail = [
            m for m in t_msgs
            if isinstance(m, dict)
            and str(m.get('kind') or '') in ('dialogue', 'action', 'narration')
            and str(m.get('text') or '').strip()
        ][-2:]
        if visible_tail:
            snippets = []
            for m in visible_tail:
                sp_nm = str(m.get('speaker') or '').strip()
                raw_txt = re.sub(r'\s+', ' ', str(m.get('text') or '').strip())
                raw_txt = re.sub(r'\[[^\[\]]{1,40}\]\s*', '', raw_txt).strip()
                if not raw_txt:
                    continue
                prefix = f'{sp_nm}:' if sp_nm else ''
                snippets.append(f'{prefix}{raw_txt[:52]}')
            beat_txt = ' / '.join(snippets)[:115].strip()
            if beat_txt:
                t_entry['beat'] = beat_txt
        t_dec = turn.get('decision')
        if isinstance(t_dec, dict) and str(t_dec.get('prompt') or '').strip():
            t_entry['hook'] = re.sub(r'\s+', ' ', str(t_dec['prompt']).strip())[:48]
        if t_entry:
            recent_turns.append(t_entry)
    if recent_turns:
        brief['recent_turns'] = recent_turns
    last_dec = last.get('decision') if isinstance(last.get('decision'), dict) else None
    if last_dec and isinstance(last_dec.get('options'), list):
        prev_opts = []
        for opt in last_dec['options'][:3]:
            if isinstance(opt, dict) and str(opt.get('text') or '').strip():
                prev_opts.append({
                    'id': str(opt.get('id') or '').strip()[:4],
                    'text': re.sub(r'\s+', ' ', str(opt['text']).strip())[:60],
                })
        if prev_opts:
            brief['prev_options'] = prev_opts
    return brief or None


GATE_HINT_MODES = ('off', 'ab', 'on')


def normalize_gate_hint_mode(value):
    """P2-5/P1-4 gate_hint 开关：on（默认）/ ab（按回合奇偶交替）/ off。"""
    v = str(value if value is not None else 'on').strip().lower()
    return v if v in GATE_HINT_MODES else 'on'


def build_gate_hint(state, names, *, runtime=None):
    """按“段”给副模型最小闸门提示（不给精确数值、不给上轮标签）。

    分段取值与后端一致：好感段 低<30 / 中30–59 / 高≥60；羞耻段 高>70 / 中40–70 / 低<40；
    破冰 可用(羞耻>70且未冷却) / 冷却 / 超窗(羞耻≤70)；瞬羞 涌动(acute_shame≥45) / 平稳；
    欲望段 低<30 / 中30–59 / 平台60–79 / 临界≥80；高潮段 低<40 / 中40–79 / 临界≥80；
    堕落段 初裂<30 / 松动30–59 / 沉沦60–89 / 深渊≥90；
    阶梯锁 一阶/二阶/三阶(正常|临锁待破) / 满顶（临锁窗：dep ≥ cap - 5 且 cap < 100，纯中文零数字）；
    防线 高墙=(羞耻≥90且堕落<10) / 松动；欲拒还迎 锁定=芥蒂≥30；
    合意沉沦 达标=（好感≥65且堕落≥20）或（好感≥75且堕落≥15）。
    仅提示“当前状态段与哪道闸不可用”，不改任何结算规则。
    """
    panel_map = _parse_panel_map((state or {}).get('panels'))
    mind = (state or {}).get('npc_mind') or {}
    mech_gh = (state or {}).get('mechanics') or {}
    dep_caps = mech_gh.get('depravity_unlocked_caps') or {}
    sh19_last = mech_gh.get('shame19_last_action') if isinstance(mech_gh.get('shame19_last_action'), dict) else {}
    cur_act_gh = -1
    cur_day_gh = 0
    for _rt_src in (
        (state or {}).get('runtime') if isinstance(state, dict) else None,
        runtime if isinstance(runtime, dict) else None,
        ((state or {}).get('progression') or {}).get('runtime') if isinstance(state, dict) else None,
    ):
        if isinstance(_rt_src, dict):
            if cur_act_gh < 0 and _rt_src.get('action_index') is not None:
                cur_act_gh = _safe_int(_rt_src.get('action_index'), -1)
            if cur_day_gh <= 0 and isinstance(_rt_src.get('clock'), dict) and _rt_src['clock'].get('day') is not None:
                cur_day_gh = _safe_int(_rt_src['clock'].get('day'), 0)
    phys_map_gh = (state or {}).get('physiology') if isinstance((state or {}).get('physiology'), dict) else {}
    _cyc_seg_labels = {
        '温养休整期': '温养休整',
        '卵泡清醒期': '卵泡清醒',
        '排卵高欲期': '排卵高欲',
        '黄体敏倦期': '黄体敏倦',
        '孕期停经': '孕期停经',
    }
    intl_gh = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    ac_map_gh = intl_gh.get('acute_shame') or {}
    ag_map_gh = intl_gh.get('afterglow_window') or {}
    wet_map_gh = intl_gh.get('wetness') or {}
    bd_map_gh = intl_gh.get('body_dev') if isinstance(intl_gh.get('body_dev'), dict) else {}
    ctrl_map_gh = intl_gh.get('control') if isinstance(intl_gh.get('control'), dict) else {}
    priv_gh = str(intl_gh.get('privacy') or 'open_public')
    held_set_gh = set(intl_gh.get('climax_held_targets') or ())
    buff_map_gh, _, _, _ = _extract_state_buffs_v3(state)
    ft_gh = mech_gh.get('first_triggers') if isinstance(mech_gh.get('first_triggers'), dict) else {}
    host_charm_gh = _safe_int((panel_map.get('系统宿主') or {}).get('魅力'), 70)
    out = {}
    for name in names or ():
        row = panel_map.get(name)
        if not isinstance(row, dict):
            continue
        aff = _safe_int(row.get('好感'), 0)
        dep = _safe_int(row.get('堕落'), 0)
        shame = _safe_int(row.get('羞耻'), 100)
        des = _safe_int(row.get('欲望'), 0)
        org = _safe_int(row.get('高潮'), 0)
        sta_gh = _safe_int(row.get('体力'), 100)
        cp_gh = _safe_int(row.get('内射'), 0)
        _pas_raw_gh = row.get('被动', 0)
        _pas_m_gh = re.search(r'(\d+)', str(_pas_raw_gh)) if not isinstance(_pas_raw_gh, int) else None
        pas_gh = max(0, min(4, int(_pas_raw_gh) if isinstance(_pas_raw_gh, int) else (int(_pas_m_gh.group(1)) if _pas_m_gh else 0)))
        res = _safe_int((mind.get(name) or {}).get('resentment'), 0)
        cap = _safe_int(dep_caps.get(name), 30)
        if cap not in (30, 60, 90, 100):
            cap = 30
        seg = '低' if aff < 30 else ('中' if aff < 60 else ('高' if aff < 80 else '极高'))
        pas_seg = ('凡人', '洞察', '滤镜', '瓦解', '深渊支配')[pas_gh]
        sta_seg = '透支见底' if sta_gh <= 0 else ('断电' if sta_gh <= 15 else ('倦怠' if sta_gh < 35 else ('消耗' if sta_gh < 60 else '充沛')))
        shame_seg = '高' if shame > 70 else ('中' if shame >= 40 else '低')
        sh19_cut = 55 if pas_gh >= 2 else 70
        if shame <= sh19_cut:
            sh19_seg = '超窗'
        else:
            last_a = _safe_int(sh19_last.get(name), -1) if name in sh19_last else -1
            # 下一拍行动编号为 cur_act_gh + 1；若 last_a >= 0 且 (cur_act_gh + 1) - last_a <= 1 即 cur_act_gh <= last_a 处于冷却
            sh19_seg = '冷却' if (cur_act_gh >= 0 and last_a >= 0 and (cur_act_gh - last_a) < 1) else '可用'
        ac_seg = '涌动' if _safe_int(ac_map_gh.get(name), 0) >= save_store.ACUTE_SHAME_ACTIVE else '平稳'
        ag_turns_gh = _safe_int((ag_map_gh.get(name) or {}).get('turns'), 0) if isinstance(ag_map_gh.get(name), dict) else 0
        ag_seg = '余温中' if ag_turns_gh > 0 else '无'
        wet_gh = _safe_int(wet_map_gh.get(name), 0)
        wet_seg = '泛滥' if wet_gh >= 80 else ('濡湿' if wet_gh >= 40 else '干爽')
        fl_t_gh = max((_safe_int(b.get('turns'), 0) for b in (buff_map_gh.get(name) or ()) if save_store.is_fluid_lock(b)), default=0)
        fl_seg = '满胀' if fl_t_gh >= 17 else ('余韵' if fl_t_gh >= 1 else '无')
        first_cp_seg = '已破' if (cp_gh >= 1 or any('内射' in str(k) for k in (ft_gh.get(name) or ()))) else '未破'
        des_seg = '低' if des < 30 else ('中' if des < 60 else ('平台' if des < 80 else '临界'))
        org_seg = '临界悬停' if name in held_set_gh else ('低' if org < 40 else ('中' if org < 80 else '临界'))
        dep_seg = '初裂' if dep < 30 else ('松动' if dep < 60 else ('沉沦' if dep < 90 else '深渊'))
        if cap >= 100:
            lock_seg = '满顶'
        else:
            tier_lbl = {30: '一阶', 60: '二阶', 90: '三阶'}.get(cap, '一阶')
            lock_seg = f'{tier_lbl}临锁待破' if dep >= cap - save_store.DEPRAVITY_NEAR_LOCK_MARGIN else f'{tier_lbl}正常'
        wall_seg = '高墙' if (shame >= 90 and dep < 10) else '松动'
        coy = '锁定' if res >= 30 else '可过'
        cons = '达标' if ((aff >= 65 and dep >= 20) or (aff >= 75 and dep >= 15)) else '未达'
        h_bd_gh = bd_map_gh.get(name) if isinstance(bd_map_gh.get(name), dict) else {}
        max_bd_lv_gh = max((ic.body_dev_level(_safe_int(h_bd_gh.get(_z), 0)) for _z in save_store.BODY_ZONES), default=0)
        bd_seg = '极敏' if max_bd_lv_gh >= 3 else ('开敏' if max_bd_lv_gh >= 1 else '生涩')
        raw_ctrl_gh = _safe_int(ctrl_map_gh.get(name), save_store.DEFAULT_HEROINE_CONTROL.get(name, -30))
        _pub_pen_gh = 18 if 'social_insight' in set((mech_gh.get('host_skills') or ())) else 25
        eff_ctrl_gh = max(-100, raw_ctrl_gh - _pub_pen_gh) if priv_gh in ('open_public', 'semi_open') else raw_ctrl_gh
        ctrl_seg = (
            '她稳占上位' if eff_ctrl_gh <= -45 else (
                '她略占主导' if eff_ctrl_gh <= -16 else (
                    '势均力敌' if eff_ctrl_gh <= 15 else (
                        '你渐占上风' if eff_ctrl_gh <= 44 else '你主导节奏'
                    )
                )
            )
        )
        entry = {
            '好感段': seg,
            '被动段': pas_seg,
            '体力段': sta_seg,
            '羞耻段': shame_seg,
            '破冰': sh19_seg,
            '瞬羞': ac_seg,
            '余温': ag_seg,
            '湿润段': wet_seg,
            '体液锁': fl_seg,
            '首射': first_cp_seg,
            '敏区': bd_seg,
            '天平段': ctrl_seg,
            '欲望段': des_seg,
            '高潮段': org_seg,
            '堕落段': dep_seg,
            '阶梯锁': lock_seg,
            '防线': wall_seg,
            '欲拒还迎': coy,
            '合意沉沦': cons,
        }
        _ps_gh = phys_map_gh.get(name) if isinstance(phys_map_gh.get(name), dict) else None
        _p_masked_gh = bool(isinstance(_ps_gh, dict) and 'cycle_phase' in _ps_gh and not str(_ps_gh.get('cycle_phase') or '').strip())
        if not _p_masked_gh:
            _is_preg_gh = bool(
                row.get('怀孕') is True
                or str(row.get('怀孕') or '').strip() == 'True'
                or (isinstance(_ps_gh, dict) and (_ps_gh.get('pregnancy_stage') == 'confirmed' or _ps_gh.get('cycle_phase') == '孕期停经'))
            )
            if _is_preg_gh:
                entry['周期相'] = '孕期停经'
            else:
                _hp_gh = str((_ps_gh or {}).get('hormone_phase') or '')
                if not _hp_gh and cur_day_gh > 0 and hasattr(ic, 'determine_cycle_detail'):
                    _hp_gh = str((ic.determine_cycle_detail(name, cur_day_gh) or {}).get('hormone_phase') or '')
                if _hp_gh in _cyc_seg_labels:
                    entry['周期相'] = _cyc_seg_labels[_hp_gh]
        if aff >= 80:
            entry['社交微幅'] = '已满'
        if name == '苏婉青' and (aff >= 75 or bool(mech_gh.get('su_affection_85_unlocked'))):
            entry['好感锁'] = '已破初锁' if bool(mech_gh.get('su_affection_85_unlocked')) else ('临锁待破' if aff >= 80 else '逼近初锁')
        if name in held_set_gh:
            entry['悬停'] = '临界悬停'
        charm_bt_fl_gh, humil_bt_fl_gh = ic.compute_breakthrough_floors(host_charm_gh, dep)
        min_bt_fl_gh = min(charm_bt_fl_gh, humil_bt_fl_gh)
        if des < 100 and des >= min_bt_fl_gh - 10:
            if des >= humil_bt_fl_gh and des >= charm_bt_fl_gh:
                entry['破欲'] = '压迫/羞辱皆可'
            elif des >= charm_bt_fl_gh:
                entry['破欲'] = '魅力压迫可破'
            elif des >= humil_bt_fl_gh:
                entry['破欲'] = '心理羞辱可破'
            else:
                entry['破欲'] = '叠加刺激可破'
        _tp_gh = _safe_int((intl_gh.get('tipsy_turns') or {}).get(name), 0)
        if _tp_gh > 0:
            _hd_gh = ic.is_heavy_drunk(state, name, cur_sta=sta_gh, actor_buffs=(buff_map_gh.get(name) or ()), tipsy_turns=_tp_gh)
            entry['微醺'] = '重度醉意' if _hd_gh else '轻度微醺'
        _adr_gh = _safe_int(((intl_gh.get('adrenaline_window') or {}).get(name) or {}).get('turns'), 0)
        if _adr_gh > 0:
            entry['激发'] = '余波中'
        _pm_gh = _safe_int(((intl_gh.get('public_mask') or {}).get(name) or {}).get('turns'), 0)
        if _pm_gh > 0 and priv_gh != 'locked_private':
            entry['面具'] = '公开面具'
        _mast_gh = _safe_int((mech_gh.get('masturbation_trace') or {}).get(name), 0)
        if _mast_gh > 0:
            entry['自渎余韵'] = '留痕中'
        _wd_gh = _safe_int(((intl_gh.get('withdrawal_tracker') or {}).get(name) or {}).get('turns'), 0)
        if _wd_gh > 0:
            entry['打断重燃'] = '可重续'
        _ms_gh = (((state or {}).get('micro_states') or {}).get(name) or {}) if isinstance((state or {}).get('micro_states'), dict) else {}
        _sk_gh = str((mind.get(name) or {}).get('last_shift_kind') or '')
        if bool(_ms_gh.get('confusion_debt')) or _sk_gh == 'coy_fluster':
            entry['心绪余震'] = '认知失调'
        elif bool(_ms_gh.get('residual_tension')):
            entry['心绪余震'] = '残余紧绷'
        elif bool(_ms_gh.get('momentary_ease')):
            entry['心绪余震'] = '防备微松'
        _rec_gh = _safe_int((mind.get(name) or {}).get('recover_left'), 0)
        if _rec_gh > 0 and res < 55:
            entry['修复窗'] = '脆弱可哄'
        if res >= 55:
            entry['怨怼档'] = '深重决裂'
        elif res >= 30:
            entry['怨怼档'] = '带怨沉沦' if dep >= 45 else '显性裂痕'
        elif res >= 10:
            entry['怨怼档'] = '微芥蒂'
        out[name] = entry
    return out


def build_npc_mind_settlement_brief(state, cast):
    """为 Stage 2 动态 user_context 提炼当前在场角色的精简暗箱心绪现状（防止盲写/复读 mind_updates，静态前缀 +0）。"""
    mind_s2 = (state or {}).get('npc_mind') if isinstance((state or {}).get('npc_mind'), dict) else {}
    if not mind_s2 or not cast:
        return {}
    out = {}
    for cname in cast:
        if cname not in save_store.NPC_MIND_TARGETS:
            continue
        cm = mind_s2.get(cname)
        if not isinstance(cm, dict):
            continue
        item = {}
        if cm.get('mood') and _safe_int(cm.get('mood_ttl'), 0) > 0:
            item['余绪'] = str(cm['mood'])[:40]
        if cm.get('preoccupation'):
            item['牵挂'] = str(cm['preoccupation'])[:64]
        imps = [str(it.get('text') or '')[:48] for it in (cm.get('impressions') or ()) if isinstance(it, dict) and it.get('text')]
        if imps:
            item['印象'] = imps[-2:]
        pend = list(((cm.get('relations') or {}).get('pending') or ()))
        if pend:
            item['未了'] = pend
        if cname in save_store.HEROINES and _safe_int(cm.get('recover_left'), 0) > 0:
            item['修复窗'] = '生效中'
        if item:
            out[cname] = item
    return out


def build_host_gate_hint(state):
    """按纯中文零数字段向 Stage 2 提供宿主商战、魅力、本场魅力冷却与按需生理状态闸门提示（仅进动态 user_context，静态 +0）。"""
    panel_map = _parse_panel_map((state or {}).get('panels'))
    host_row = panel_map.get('系统宿主') if isinstance(panel_map.get('系统宿主'), dict) else {}
    mech_hgh = (state or {}).get('mechanics') if isinstance((state or {}).get('mechanics'), dict) else {}
    intl_hgh = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    hp_hgh = intl_hgh.get('host_phys') if isinstance(intl_hgh.get('host_phys'), dict) else {}
    biz_v = _safe_int(host_row.get('商业嗅觉'), 0)
    charm_v = _safe_int(host_row.get('魅力'), 70)
    _h_sk_hgh = set(mech_hgh.get('host_skills') or ())
    _biz_lev_thr_hgh = 45 if bool({'biz_mastery', 'biz_leverage_plus'} & _h_sk_hgh) else 60
    biz_seg = (
        '继承者' if biz_v >= 100 else (
            '深局棋手' if biz_v >= 80 else (
                '杠杆可用' if biz_v >= _biz_lev_thr_hgh else (
                    '牌桌' if biz_v >= 30 else (
                        '入门' if biz_v >= 15 else '外行'
                    )
                )
            )
        )
    )
    charm_seg = (
        '魅影' if charm_v >= 95 else (
            '磁吸' if charm_v >= 85 else (
                '锋芒' if charm_v >= 75 else (
                    '清俊' if charm_v >= 68 else '朴素'
                )
            )
        )
    )
    charm_cd = '冷却' if bool(mech_hgh.get('charm_scene_used')) else '可用'
    out_hgh = {
        '商战段': biz_seg,
        '魅力段': charm_seg,
        '魅力本场': charm_cd,
    }
    scene_act_hgh = bool(intl_hgh.get('scene_active'))
    h_des_v = _safe_int(hp_hgh.get('desire'), 0)
    h_clx_v = _safe_int(hp_hgh.get('climax'), 0)
    h_ref_v = _safe_int(hp_hgh.get('refractory'), 0)
    h_edge_v = _safe_int(hp_hgh.get('edging_streak'), 0)
    h_vig_v = _safe_int(hp_hgh.get('vigor'), 100) if hp_hgh.get('vigor') is not None else 100
    if scene_act_hgh or h_des_v >= 25:
        out_hgh['欲火段'] = (
            '控欲边缘' if h_des_v >= 85 else (
                '灼烫' if h_des_v >= 60 else (
                    '微躁' if h_des_v >= 25 else '平稳'
                )
            )
        )
    if scene_act_hgh or h_clx_v >= 40 or h_ref_v > 0:
        out_hgh['射精临界段'] = (
            '满槽待决' if h_clx_v >= 100 else (
                '临射边缘' if h_clx_v >= 80 else (
                    '攀升' if h_clx_v >= 40 else '平稳'
                )
            )
        )
    if h_ref_v > 0:
        out_hgh['不应期'] = '重度恢复' if h_ref_v >= 2 else '短不应期'
    if h_clx_v >= 80 and h_edge_v > 0:
        out_hgh['控场'] = '极限控场' if h_edge_v >= 3 else '蓄势中'
    if h_vig_v < 45:
        out_hgh['亲密耐力段'] = '见底' if h_vig_v < 15 else ('偏紧' if h_vig_v < 25 else '消耗')
    _sk_labels = {
        'biz_mastery': '商战统御',
        'biz_radar': '商战统御',
        'biz_leverage_plus': '商战统御',
        'social_insight': '局势斡旋',
        'stealth_cover': '暗线风声掩护',
        'vitality_pacing': '精力调息统筹',
    }
    _unlocked_sk = []
    for _sid in (mech_hgh.get('host_skills') or ()):
        _lbl = _sk_labels.get(str(_sid or '').strip())
        if _lbl and _lbl not in _unlocked_sk:
            _unlocked_sk.append(_lbl)
    if _unlocked_sk:
        out_hgh['专长'] = _unlocked_sk
    _spec_hgh = mech_hgh.get('specializations') if isinstance(mech_hgh.get('specializations'), dict) else {}
    _act_spec_hgh = str(_spec_hgh.get('equipped') or _spec_hgh.get('trial') or '').strip()
    if _act_spec_hgh and not _spec_hgh.get('used'):
        _spec_lbl = {'hold': '临界维持', 'compare': '反差拿捏', 'swap': '攻守易形'}.get(_act_spec_hgh)
        if _spec_lbl:
            out_hgh['本场专精'] = _spec_lbl
    return out_hgh


def build_vigilance_gate_hint(state, memory_text=''):
    """按纯中文零数字段向 Stage 2 提供徐承邺监视矩阵闸门提示（仅进动态 user_context，静态 +0）。"""
    vig = _parse_vigilance_state(memory_text, state=state)
    loc = str((state or {}).get('location') or '').strip()
    loc_norm = '徐家主宅' if loc == '徐家住宅' else loc
    pos_norm = '徐家主宅' if vig['position'] == '徐家住宅' else vig['position']
    cast_set = set((state or {}).get('cast') or ())
    intl = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    intel = (state or {}).get('intel') if isinstance((state or {}).get('intel'), dict) else {}
    if '徐承邺' in cast_set:
        xu_seg = '同场对峙'
    elif pos_norm in ('徐家主宅', '市中心顶层公寓') and pos_norm == loc_norm:
        xu_seg = '同栋在宅' if pos_norm == '徐家主宅' else '同栋在公寓'
    elif pos_norm != '外地':
        xu_seg = f'在{pos_norm}'
    else:
        xu_seg = '外地'
    witness_seg = '可用(须同室或闯门实见)' if xu_seg != '外地' else '禁(外地)'
    su_seg = '已反水掩护' if save_store.su_cover_confirmed(intel) else '未反水(可报眼线)'
    szy_info = (vig.get('targets') or {}).get('沈知韫') or {}
    szy_blind = '盲区已破(疑私情)' if (int(szy_info.get('discovery') or 0) >= 3 or int(szy_info.get('vigilance') or 0) >= 45) else '伦理盲区(仅疑家业)'
    locked_tgts = [
        who for who, info in (vig.get('targets') or {}).items()
        if isinstance(info, dict) and int(info.get('discovery') or 0) >= 3
    ]
    out = {
        '徐承邺': xu_seg,
        '可打目击': witness_seg,
        '苏婉青反水': su_seg,
        '沈知韫盲区': szy_blind,
    }
    if locked_tgts:
        out['已目击锁定'] = locked_tgts
    if bool(intl.get('scene_active')) or vig['max_vigilance'] >= 40 or xu_seg != '外地':
        out['查岗窗'] = '高危亲密遇承邺来电/敲门实证可报SHAME_08或DEPRAVITY_02'
    return out


STAGE2_PHONE_EVENTS_RULE = (
    '仅当正文明确发生发往或发自「徐志北本人手机」的真实来电/微信/短信（发信或收信对象为沈知韫/苏婉青/徐念薇/徐承邺）时，'
    '填 resolution.scene_state.phone_events=[{"contact":"沈知韫|苏婉青|徐念薇|徐承邺","kind":"call|text","direction":"incoming|outgoing","summary":"<=80字简明消息内容","evidence":"正文逐字子串"}]；'
    '严禁把旁人转述（如老李/管家消息）、女主自己平板/工作手机响起或心声填入；无则省略或[]。'
)
STAGE2_SPYCAM_CLUES_RULE = (
    '本轮为暗镜远程查探（inspect_deployed）：仅当正文在对应装置通道权限内确已拍到/录到明确商业或眼线/返程线索时，'
    '填 resolution.scene_state.spycam_clues=[{"kind":"intel|vigilance","intel_id":"INTEL-001|INTEL-002|INTEL-003或空串","target":"角色名","summary":"<=70字实证摘要","evidence":"正文逐字子串"}]'
    '（INTEL-001=沈知韫深圳走账异常，INTEL-002=苏婉青向承邺通风眼线，INTEL-003=徐承邺并购漏洞，vigilance=徐承邺返程/查岗动向）；无实证写[]。'
)


def build_settlement_spec(root, state, projection, text, selected, resolved_op, intent_evidence,
                          preview_cost, runtime, memory_text, resolution_policy, output_contract,
                          operation_context, required_sources=(), intel_catalog=None, director_roll=None,
                          settlement_custom_rules=None, memory_view=None, history=None,
                          protagonist_style='natural', cluster_beat_count=1):
    """Build static-system + compact-user specification for background SUMMARY Tools.Chat.call."""
    root_p = Path(root)
    dir_ctx_full = sp.build_director_settlement_context(
        root, memory_text, director_roll=director_roll, director_state=(state or {}).get('director'),
    )
    channels_enum = list(dir_ctx_full.get('channels_enum') or sp.DIRECTOR_DEFAULT_CHANNELS.keys())
    channels_enum_json = json.dumps(channels_enum, ensure_ascii=False, separators=(',', ':'))

    sys_cache_key = (
        'settlement_sys_base_v10',
        channels_enum_json,
        _stat_sig(root_p / 'txt文件/事件注册表.json'),
        _stat_sig(root_p / 'txt文件/知识库/系统标签类.json'),
    )
    base_sys_prompt = _sc_cache_get(sys_cache_key)
    if base_sys_prompt is None:
        catalog = compile_event_catalog(root, live_mode=True)
        sys_rules = compile_knowledge_rules(root, {}, '', '', mode='settlement')
        base_sys_prompt = _sc_cache_set(sys_cache_key, _clean_text(
            '你是深渊天平后台结构化结算器（非作家，不改写剧情）。根据玩家行动与前台完整微幕正文/选项，'
            '严格提取事实输出单个合法裸JSON，严禁代码围栏或前后解释。\n'
            '输出骨架（禁多余顶层键；仅foreground_decision_missing==true时附fallback_decision）：\n'
            '{"operation":""或合法操作对象,"handoff":""或原因,"checks":{"intent":"单行依据","knowledge":"信息边界","action":"操作核对","pace":"节奏依据"},'
            '"resolution":{"category":"A|B|C|SYSTEM","basis":"判档依据","clock":{"day":正整数,"time":"HH:MM","basis":"时间推进依据"},'
            '"events":[{"group":"事件组","target":"角色名或系统宿主","tags":["白名单原标签"],"evidence":"正文逐字子串"}],'
            '"memory":{"fact":"<=160字新因果或空串","anchor_ops":[],"chronicle_digest":""},'
            '"conditions":{"intensity":"A|B|C","effective_progress":true/false,"scene":"地点","npc":"角色或空串","action_changed":true/false,"stress_signals":非负整数,"breakout_triggered":[]}或""(仅SYSTEM),'
            '"sleep":{"kind":"none|collapse|interrupted|overnight","start":{"day":正整数,"time":"HH:MM"}或"HH:MM"或空串,"evidence":"正文子串或空串"},"task":""或6键对象,"items":[]},'
            '"quality_flags":[]}\n'
            '硬性规则：\n'
            '1. 空值：无operation/handoff/task/sleep.start/SYSTEM的conditions/无NPC的conditions.npc均写""，不得省略键。\n'
            '2. 分类与事实解耦：遵循resolution_policy；fixed_option仅锁体力档位(原样返required_category禁重判)，事件忠于正文与prev_turn_brief.recent_turns铺垫：'
            '日常态(intimate_mode=false)A/B禁C烈度_*，实标温和感官(刺激_视觉/嗅觉/听觉)、商业试探及心理破冰_暧昧试探；'
            '亲密态(intimate_mode=true)A允C烈度_轻度与基础感官，B允C烈度_轻/中度(深/重须C)；custom按实判A/B/C，system固定SYSTEM；禁口算数值。\n'
            '3. 事件与依据：events含group/target/tags/evidence（group限6英文组名禁中文；tags限白名单原名）；'
            'evidence须为foreground_messages逐字子串(禁改字/引decision；thought仅佐证心理，禁作公开/目击/vigilance/sleep/intel/items/body_acts或阻止侵犯_成功依据)；'
            'host_events固定"系统宿主"(严禁填女主名；优雅掌控_魅力精进每场限1次)；vigilance_events限四目标禁填徐承邺，无变省略；'
            'shame/depravity/ds/affection禁填徐承邺(死亡查岗_沉沦期填在场女主)；inspect_deployed允remote_cast结自慰/自渎类，余须在场；女主体力<35应给减负选项，≤15禁高负荷，0只留无负荷相处和恢复。括号、快捷、固定选项或补标签同限，明确停止即时生效；SYSTEM禁附事件/任务/物品。'
            '首次/首次核爆/同质化免疫/小憩限次/失眠防叠加/危险期由后端派生，只标基础事件。勿报空耗，维持与释放分开。衣物水痕按实际衣料和遮挡写，禁止按湿润值加痕迹。'
            '【三层判标】①纯礼仪照料(递水/挪椅/发夹勾挂无暧昧)→仅日常/好感，禁羞耻/刺激_物理/欲拒还迎；'
            '②香艳意外/走光/体香扑面/主动暧昧试探或商业探底→实标温和感官、心理破冰_暧昧试探或商业轨，禁避错空标；'
            '③逐项依据实际行为与结果核对C烈度_*、刺激_物理、堕落与高潮，禁止联动推定。她清醒说出口的许可可报「明确应允」(引原话，反问/转述不算，不加分)。'
            '多档标签判准速查（严禁自造白名单外标签）：'
            'C烈度_轻度(挑逗/近压/亲密A轻触)、C烈度_中度(亲吻/隔衣贴合/轻敏触)、C烈度_深度(褪衣/敏带/口交限C)、C烈度_重度(性交/强破限C)；'
            '高潮_轻度累积(爱抚喘息)、高潮_中度累积(密集快感)、高潮_重度累积(临界未泄)、触发高潮_绝顶清算(仅正文实泄/潮吹才打)；'
            '刺激_视觉(走光/凝视动容)、刺激_嗅觉(贴颈/体香动容)、刺激_听觉(耳语/喘息)、刺激_物理(亲密抚触；礼仪扶人禁)；'
            '临界突破_魅力压迫(破欲闸)、临界突破_心理羞辱(破欲闸)；'
            '外射_体表面部(体外免孕)、心理破冰_暧昧试探(见破冰闸)；验孕只写实际动作，结果与知情人由引擎记；其余羞耻特殊标签见sys.shame；'
            '消耗_轻微焦虑(心虚防备)、消耗_日常劳作(奔波/失眠)、消耗_剧烈抗拒(剧烈挣扎)；'
            '深度操控_首次/重复：她清醒愿意但害羞迟疑，被引导后顺从，须引她原话；'
            'VIGILANCE（专指徐承邺监控；女主盘问/起疑禁打走mind_updates；外地无外传渠道禁目击/异常行迹）：目击确认(撞见)、异常行迹(向承邺侧露馅)、'
            '降警惕_轻度(缓疑)、降警惕_中度(圆场)、降警惕_深度(消痕)，余见白名单。\n'
            '4. conditions：付费action交完整7字段对象，intensity=category；npc限四登记角色(沈知韫/苏婉青/徐念薇/徐承邺)，无登记角色或仅配角(林秘书等)时npc写""且stress_signals=0；对照context.prev_turn_brief判断action_changed与effective_progress（仅新线索/态度实变/明确约定/转场/有效事件判true，寒暄客套判false）；'
            'breakout_triggered仅在触发破局时填精确键名("破局_日常冗余"/"破局_模式重复"/"破局_社交淤积"/"破局_张力淤积")否则[]；SYSTEM写""。\n'
            '5. clock：单调向前，首次第1天初始化；sleep.kind=overnight须连续>=6h跨夜至05:00~12:59且引用主角实际入睡或醒来的叙述，短休（interrupted）须满30分钟并引用实际休息的叙述，不另打整夜恢复标签。劳动只计实际承担者，不替本人承担身体反应。\n'
            '6. memory：{"fact":"<=160字新因果或空串","anchor_ops":[],"chronicle_digest":""}。'
            'fact记长期因果（禁换行、不复述pending_facts）；只写实际发生的事，分开答应、履约、改约和失约。单次偏好限当时，改口按新事实，勿把猜想或心声归为共同事实。本人当面说清误会及误认的具体事项时保留原话，拒绝或违约不算误会。'
            'anchor_ops（<=3条，仅跨幕持久约定/线索/秘密/质变，禁逐拍建milestone、常规imp<=3，无变化[]）：'
            '{"op":"add|supersede","kind":"promise|milestone|secret|clue|relationship","importance":1-5,"topic_key":"主题","keywords":["2~4词"],"replaces":["旧A"],"text":"<=100字","private_host":false,"known_by":["知情人"]} / '
            '{"op":"update","id":"A-号","text":"<=100字"} / {"op":"share","ids":["A-号"],"add_known_by":["知情人"]} / {"op":"resolve","id":"A-号","note":"<=40字"}（仅暗谋private_host:true；共历留当事人或省略自动继承）；'
            'chronicle_digest仅含chronicle_archive_request填{"public":"<=260字","views":{"角色":"<=140字"}}，禁泄密或K01。\n'
            '7. operation：requested非空未拒原样返回（拒写""在handoff说明）；空但含free_text_item_hint且正文确动用按hint补发；均无写""（正文误写动用禁补发，记quality_flags:"premature_item_use:<名>"）。同(group,target)禁重复标签。\n'
            '8. checks：禁增basis等未知键，仅intent/knowledge/action/pace四条单行依据，禁“已读取/通过/同上”。intent仅据player_input与selection。action分清请求、实际结果、人物自主行为和外部事件；导演事件与推断不归玩家。\n'
            '9. quality_flags：无问题[]；违括号显形/未授权反派滤镜/擅自代做重大决定或物理升级/选项同质化(对照prev_turn_brief.prev_options记"option_stagnation")简列（按context.protagonist_style核对：natural允2～4来回口语与1～3条[T:徐志北]，faithful≤5句，silent禁[D:徐志北]；连带动作/生理反应及对三女主的三向禁忌暗涌念头不算代打或反派滤镜）；'
            '对照persona_anchors，仅对有依据的身份、辈分、认知或决定权矛盾报告"persona_ooc:<角色>:<≤24字>"。常规转暖或拒/改口非失真，但按persona_anchors核验初期无铺垫热络/求助/谈商；'
            '暗线穿帮对照unlocked_secrets（INTEL-001=深圳走账/沈,INTEL-002=眼线/苏,INTEL-003=并购漏洞/承邺,SECRET-XNW-PAINTING=蒙布旧画/念薇）记"secret_premature_leak:<角色>:<≤24字>"（知情者自身[T:]不算穿帮）。\n'
            '10. 任务续接与道具增量：仅context.cost_preview.kind=="action"且(context.tasks.current空或status=="已完成")时，'
            '据task_whitelist_current续接1新任务入resolution.task：'
            '{"title":"短标题","target":"系统宿主|沈知韫|徐念薇|苏婉青","attr":"宿主积分/经验值/商业嗅觉/体力，女主好感/堕落/羞耻","value":按task_caps的非负整数,"tier":"small|medium|large","item_name":"2~10字实物名词","item_desc":"10~40字外观说明"}；否则""。禁凑任务。'
            '凡由operation执行的道具（含batch_item_actions）后端自动扣减交付，items严禁重复consume/archive；无资格禁add，余写[]；确需登记填{"entry":{"name":"名","action":"add|consume|archive",...},"evidence":"正文子串"}。\n'
            '11. 商业情报：正文明确亮牌动用held_intel时填resolution.intel_used={"id":"INTEL-00X","target":"合法对象","evidence":"正文子串"}，否则省略或""。\n'
            '12. 活体世界回响：仅action填resolution.director_echo（无变化省略/""）：'
            '{"new_thread":{"who":["名"],"topic":"<=28字","tension":"soft|hard"}或"","close_thread":"编号或""","clock_nudges":{"CLK_XXX":1或-1}或{},"used_channel":"媒介或\\"\\"","mind_updates":{"在场角色":{"mood":"<=32字","preoccupation":"<=36字","impression":"<=36字"}}}；'
            f'channels_enum={channels_enum_json}；mind_updates禁泄未解锁绝密或K01。\n'
            '13. 抉择兜底：foreground_decision_missing为false省略fallback_decision；true补{"prompt":"<=300字","options":[{"id":"A","text":"<=500字"},{"id":"B","text":"<=500字"},{"id":"C","text":"<=500字"}]}。\n'
            '身体互动与偏好改口均按本幕可见实况逐人核实（署名/计划/否定/旧事/心声/普通照料不证触碰）；叫停后不追加动作，已发生照实保留；主动破锁只报当前一阶并引她清醒主动行为；body_acts仅报实际亲密部位；消耗品未实操不提交操作。\n'
            '14. resolution.scene_state（无变化省略/""）：仅隐私/子区/衣着/痕迹/女主暗流/部位开发/释放/贴身衣物/【商城定制】/赠礼拒收/画室旧画揭破或进出亲密态时填：'
            '{"intimate_active":bool,"privacy":"open_public|semi_open|thin_wall|under_cover|locked_private","sub_location":"<=48字","present_actors":["房内同席"],"attire_updates":{"女主":{"outfit":"名或default","state":"neat(整理/换衣)|disheveled(滑肩/散乱)|half_undressed(明确褪衣)|wet|torn"}},"trace_adds":{"女主":[{"kind":"吻痕|指印|潮红|发丝凌乱","desc":"<=60字","turns":4,"visible":true}]},"trace_clears":{"女主":["凌乱项"]},"inter_heroine_deltas":{"A->B":1或-1},"body_acts":{"女主":["oral|hand|chest|foot|core"]},"host_release":true,"gift_rejected":false,"npc_moves":{"场外角色":{"location":"徐家主宅|公司|大学|工作室|市中心顶层公寓","reason":"<=40字"}},"npc_arrivals":{"场外角色":{"eta_min":5-120,"reason":"<=40字"}},"keepsake_adds":[{"owner":"女主","name":"名","kind":"panties|stockings|bra|nightwear|accessory","method":"stolen|taken_intimate|gifted","condition":"fresh_warm|stained_damp|faded","desc":"<=60字"}],"keepsake_updates":[{"id":"KS-号","owner_aware":true,"condition":"stained_damp"}],"shop_adds":[],"unlock_secrets":["SECRET-XNW-PAINTING"]}'
            '（均可选；npc_moves仅正文交代场外改地；npc_arrivals仅正文交代正赶来时填eta_min；贴身衣物走keepsake_adds；shop_adds仅shop_custom_requested按context.shop_custom_rule填；念薇在场且处于工作室或好感≥70、正文揭破蒙布旧画线索时填unlock_secrets:["SECRET-XNW-PAINTING"]）。\n'
            '15. 全员基准：志北20生子(K01亡夫遗嘱唯一合法继承人,仅母子知)/知韫40生母(主宅)/承邺25养兄/婉青24大嫂(公寓)/念薇23二姐(工作室,长3岁禁称妹妹)。\n\n'
            '【合法事件标签白名单】\n'
            + json.dumps(catalog, ensure_ascii=False, separators=(',', ':'))
            + '\n\n【事件触发判定精简规则】\n'
            + '\n\n'.join(item['body'] for item in sys_rules if item.get('body'))
        ))
    system_prompt = _apply_custom_rules_section(
        base_sys_prompt,
        settlement_custom_rules,
        enabled_key='settlement_custom_rules_enabled',
        position_key='settlement_custom_rules_position',
        text_key='settlement_custom_rules_text',
        header='【玩家自定义后台结算规则（副模型结算补充偏好；严禁违背裸JSON输出格式、合法标签白名单与原文evidence逐字引用铁律）】',
        footer='【自定义后台结算规则结束】',
    )

    panels = (state or {}).get('panels', [])
    cast_s2 = list((state or {}).get('cast') or ())
    icat = intel_catalog if intel_catalog is not None else sp.load_intel_catalog(root, optional=True)
    istate = sp.parse_intel_block(memory_text)
    held_intel = [
        {
            'id': it['id'], 'name': it['name'], 'targets': sorted(it['effects'].keys()),
            'summary': str(it.get('effect_summary') or it.get('desc') or '').strip()[:64],
        }
        for it in icat.get('items', []) if it['id'] in istate['held']
    ]
    room_s2 = save_store.room_actors(state.get('intimate') or {},cast_s2)
    if isinstance(memory_view, dict):
        mem_store_ctx = {
            'active_anchors': _format_anchors_compact_lossless(memory_view.get('active_anchors_index', [])),
            'pending_facts': memory_view.get('pending_facts', []),
            'pending_known_by': memory_view.get('pending_known_by', []),
        }
        anchor_cat_s2 = memory_view.get('active_anchors_catalog') or []
        if anchor_cat_s2:
            mem_store_ctx['anchor_catalog_index'] = list(anchor_cat_s2)
        archive_batch = memory_view.get('chronicle_archive_batch') or []
        era_batch = memory_view.get('era_archive_batch') or []
    else:
        mem_store_ctx = {'active_anchors': [], 'pending_facts': []}
        archive_batch = []
        era_batch = []
    _cb_count = max(1, int(cluster_beat_count or 1))
    cluster_mem_budget = None
    if _cb_count >= 2:
        _c_fact_max = min(400, 160 + 60 * (_cb_count - 1))
        _c_anchor_max = min(6, 3 + _cb_count // 2)
        cluster_mem_budget = {
            'beat_count': _cb_count,
            'fact_max_chars': _c_fact_max,
            'anchor_ops_max': _c_anchor_max,
            'rule': f'本轮为{_cb_count}拍连拍合并结算：resolution.memory.fact 上限放宽至{_c_fact_max}字（按时间顺序串联各拍核心转折，勿压扁漏记），anchor_ops 上限放宽至{_c_anchor_max}条。',
        }

    raw_cp = (resolution_policy or {}).get('category_policy')
    compact_cp = (
        {'mode': raw_cp.get('mode', 'custom'), 'required_category': raw_cp.get('required_category')}
        if isinstance(raw_cp, dict) else raw_cp
    )
    compact_policy = {
        'kind': (resolution_policy or {}).get('kind', (preview_cost or {}).get('kind', 'action')),
        'conditions_required': bool((resolution_policy or {}).get('conditions_required', True)),
        'intimate_mode': bool((resolution_policy or {}).get('intimate_mode', False)),
        'category_policy': compact_cp,
    }
    dir_ctx_dynamic = {k: v for k, v in dir_ctx_full.items() if k != 'channels_enum'}
    tasks_obj = (state or {}).get('tasks')
    cur_task = tasks_obj.get('current') if isinstance(tasks_obj, dict) else None
    can_issue_task = (
        (preview_cost or {}).get('kind') == 'action'
        and (not isinstance(cur_task, dict) or cur_task.get('status') == '已完成')
    )
    compact_items = _compact_items_for_settlement((state or {}).get('items', []), text, operation_context)
    deployed_items = (state or {}).get('deployed_items', [])
    guard_reg = load_secret_guard_registry(root)
    vb_map = guard_reg.get('voice_budgets') if isinstance(guard_reg, dict) else {}
    role_identity_s2 = {
        '沈知韫': '40岁生母/代掌董事长·常住主宅',
        '苏婉青': '24岁大嫂/少奶奶·独居顶层公寓',
        '徐念薇': '23岁二姐/养姐(长志北3岁禁称妹妹)·校外工作室',
        '徐承邺': '25岁养兄/大哥(苏婉青之夫)·不知K01',
    }
    s2_panel_map = _parse_panel_map((state or {}).get('panels'))
    host_biz_s2 = _safe_int((s2_panel_map.get('系统宿主') or {}).get('商业嗅觉'), 0)
    persona_anchors = {}
    for cname in cast_s2:
        if isinstance(vb_map, dict) and isinstance(vb_map.get(cname), dict):
            id_note = f"{role_identity_s2[cname]}｜" if cname in role_identity_s2 else ''
            p_row_s2 = s2_panel_map.get(cname) if isinstance(s2_panel_map.get(cname), dict) else None
            if cname in _EARLY_GLASS_WALL_AFF and p_row_s2 is not None and not is_in_early_glass_wall(cname, p_row_s2):
                persona_anchors[cname] = f"{id_note}已越过初期疏离，正常转暖、试探或求助非失真，仅核验身份/辈分/认知矛盾。"
            else:
                biz_tag = '（主角商嗅尚低未显实绩）' if (cname == '沈知韫' and host_biz_s2 < 15) else ''
                persona_anchors[cname] = f"{id_note}{vb_map[cname].get('style', '')}{biz_tag}｜{vb_map[cname].get('daily_hint', '')}"
    unlocked_s2 = sorted({
        str(x).strip()
        for x in (((state or {}).get('mechanics') or {}).get('secrets_unlocked') or ())
        if str(x).strip()
    })

    # Compact handoff context: vigilance position/hot targets, active cast buffs, prev turn brief
    vig_s2 = _parse_vigilance_state(memory_text, state=state)
    vig_pub_s2 = (state or {}).get('vigilance') if isinstance((state or {}).get('vigilance'), dict) else {}
    vig_pos_s2 = str(vig_pub_s2.get('position') or vig_s2.get('position') or '外地')
    vig_brief_s2 = {'xu_position': vig_pos_s2}
    if vig_s2.get('hot'):
        vig_brief_s2['hot'] = vig_s2['hot']
    elif isinstance(vig_pub_s2.get('targets'), list):
        pub_hot = [
            f"{v.get('name', '')}:{int(v.get('vigilance', v.get('level', 0)) or 0)}/发现{int(v.get('discovery', 0) or 0)}"
            for v in vig_pub_s2['targets']
            if isinstance(v, dict) and v.get('name') and (int(v.get('vigilance', v.get('level', 0)) or 0) > 0 or int(v.get('discovery', 0) or 0) > 0)
        ]
        if pub_hot:
            vig_brief_s2['hot'] = pub_hot
    elif isinstance(vig_pub_s2.get('targets'), dict):
        pub_hot = [
            f"{t}:{int(v.get('vigilance', v.get('level', 0)) or 0)}/发现{int(v.get('discovery', 0) or 0)}"
            for t, v in vig_pub_s2['targets'].items()
            if isinstance(v, dict) and (int(v.get('vigilance', v.get('level', 0)) or 0) > 0 or int(v.get('discovery', 0) or 0) > 0)
        ]
        if pub_hot:
            vig_brief_s2['hot'] = pub_hot

    buff_map_s2, host_buffs_s2, zone_buffs_s2, expired_buffs_s2 = _extract_state_buffs_v3(state)
    loc_s2 = str((state or {}).get('location') or '')
    sub_loc_s2 = str(((state or {}).get('intimate') or {}).get('sub_location') or '')
    _, _, passive_aura_s2 = _collect_view_passive_auras(state, cast_s2, loc_s2, sub_location=sub_loc_s2)

    def _fmt_s2_buff(b, default_dom):
        _t = str(b.get('tier') or 'L1').upper()
        _m = f":{b['modifier']}" if b.get('modifier') else ''
        return f"{b['name']}[{b.get('domain', default_dom)}/{_t}{_m}](剩{b['turns']}轮)"

    active_buffs_s2 = {}
    if host_buffs_s2:
        active_buffs_s2['系统宿主'] = [_fmt_s2_buff(b, 'proxy') for b in host_buffs_s2]
    zones_here_s2 = [z for z in zone_buffs_s2 if ic.zone_matches_scene(z, loc_s2, sub_loc_s2)]
    if zones_here_s2:
        active_buffs_s2['房间环境'] = [_fmt_s2_buff(z, 'stealth') for z in zones_here_s2]
    has_non_contact_erotic_s2 = any(
        z.get('domain') == 'sensual' for z in zones_here_s2
    ) or any(
        isinstance(d, dict) and d.get('location') == loc_s2 and 'aroma' in str(d.get('system_effect') or '')
        for d in ((state or {}).get('deployed_items') or ())
    )
    for cname in cast_s2:
        c_rows_s2 = [b for b in (buff_map_s2.get(cname) or []) if not b.get('spent')]
        if any(b.get('modifier') in ('remote_vibe', 'aphrodisiac_potent', 'sensory_lock', 'micro_tease') for b in c_rows_s2):
            has_non_contact_erotic_s2 = True
        entries = [_fmt_s2_buff(b, 'sensual') for b in c_rows_s2]
        entries.extend(passive_aura_s2.get(cname) or [])
        if entries:
            active_buffs_s2[cname] = entries
    cast_s2_set = set(cast_s2)
    just_expired_s2 = [
        f"{eb.get('target', '现场')}:{eb['name']}[{eb.get('domain', 'sensual')}/{eb.get('tier', 'L1')}{(':' + eb['modifier']) if eb.get('modifier') else ''}]"
        for eb in (expired_buffs_s2 or ())
        if isinstance(eb, dict) and (eb.get('scope') in ('host', 'zone') or eb.get('target') in cast_s2_set)
    ][:4]
    cr_s2 = save_store.normalize_concierge_services(((state or {}).get('shop') or {}).get('concierge_services')).get('active_clear_room') or {}
    clear_room_active_s2 = bool(_safe_int(cr_s2.get('turns'), 0) > 0 and str(cr_s2.get('location') or '') == loc_s2 and loc_s2)
    prev_turn_brief = _build_prev_turn_brief(history)
    counters_s2 = (state or {}).get('counters') if isinstance((state or {}).get('counters'), dict) else (
        rr._counters(memory_text) if memory_text else {}
    )
    breakout_status_s2 = {
        k: int(v) for k, v in counters_s2.items()
        if (k.startswith('破局_') or k.startswith('冷却_破局')) and int(v or 0) > 0
    }
    mech_s2 = (state or {}).get('mechanics') if isinstance((state or {}).get('mechanics'), dict) else {}
    dep_caps_s2 = mech_s2.get('depravity_unlocked_caps') if isinstance(mech_s2.get('depravity_unlocked_caps'), dict) else {}
    task_caps_s2 = {
        'attr_max': 100,
        '苏婉青_好感_max': 95 if bool(mech_s2.get('su_affection_85_unlocked')) else 85,
        '羞耻_min': 0,
        '沈知韫_堕落_max': int(dep_caps_s2.get('沈知韫', 30) or 30),
        '徐念薇_堕落_max': int(dep_caps_s2.get('徐念薇', 30) or 30),
        '苏婉青_堕落_max': int(dep_caps_s2.get('苏婉青', 30) or 30),
    }

    user_context = {
        'location': (state or {}).get('location'),
        'cast': cast_s2,
        'protagonist_style': normalize_protagonist_style(protagonist_style),
        'presence': (state or {}).get('presence', {}),
        'vigilance_brief': vig_brief_s2,
        'intimate': _compact_intimate_for_settlement((state or {}).get('intimate'), room_s2),
        **({'persona_anchors': persona_anchors} if persona_anchors else {}),
        **({'unlocked_secrets': unlocked_s2} if unlocked_s2 else {}),
        **({'active_buffs': active_buffs_s2} if active_buffs_s2 else {}),
        **({'just_expired_buffs': just_expired_s2} if just_expired_s2 else {}),
        **({'clear_room_active': True} if clear_room_active_s2 else {}),
        **({'npc_mind_brief': build_npc_mind_settlement_brief(state, cast_s2)} if build_npc_mind_settlement_brief(state, cast_s2) else {}),
        **({'breakout_status': breakout_status_s2} if breakout_status_s2 else {}),
        'evidence_rule': '仅据本幕实际操作、动作和原话逐项列明对象与来源。旧记录、推断、心声和未选项不能证明本幕发生。',
        **({'sensory_settlement_guard': (
            '仅凭外形、环境气味、衣料变化或单方反应，不推定触碰、洗浴、同意或数值事件。实际刺激按各标签条件、对象与知情证据判断。'
            + ('若正文实写了生效中的暗震/催情/扩香引发的生理潮热或失稳反应，可按实证正常标注对应刺激与动摇标签。' if has_non_contact_erotic_s2 else '')
        )} if (preview_cost or {}).get('kind') == 'action' else {}),
        **({'task_whitelist_current': _extract_task_whitelist_values(panels), 'task_caps': task_caps_s2, 'task_pacing_hint': '好感/堕落步进≥5(好感85+≥4，堕落不超堕落_max)；羞耻为降破目标(须低于当前≥5且≥0)；优先轮换未饱和女主'} if can_issue_task else {}),
        **({'held_intel': held_intel} if held_intel else {}),
        'director_context': dir_ctx_dynamic,
        **({'prev_turn_brief': prev_turn_brief} if prev_turn_brief else {}),
        'player_input': text,
        'selection': selected,
        'operation_context': operation_context,
        'cost_preview': preview_cost,
        'runtime': runtime,
        'resolution_policy': compact_policy,
        'items': compact_items,
        **({'deployed_items': deployed_items} if deployed_items else {}),
        'tasks': tasks_obj,
        'memory_store_context': mem_store_ctx,
        **({'cluster_memory_budget': cluster_mem_budget} if cluster_mem_budget else {}),
        **({'chronicle_archive_request': {
            'episodes': archive_batch,
            'rule': '请将以上最旧8幕浓缩写入 resolution.memory.chronicle_digest={"public":"<=260字公共纪要","views":{"角色名":"<=140字私密线(可选)"}}，严禁混写二人私密事件至public。',
        }} if archive_batch else {}),
        **({'era_archive_request': {
            'chapters': era_batch,
            'rule': '请将以上最旧4章编年史浓缩为1卷长期总纲写入 resolution.memory.era_digest={"public":"<=300字跨章公共主线与转折","views":{"角色名":"<=160字该角色此卷关系演进与心结(可选)"}}，保留核心承诺/关系转折与因果，严禁把二人私密事件混入public或泄露未解锁绝密。',
        }} if era_batch else {}),
    }
    _gate_mode = normalize_gate_hint_mode(
        settlement_custom_rules.get('settlement_gate_hint')
        if isinstance(settlement_custom_rules, dict) and 'settlement_gate_hint' in settlement_custom_rules
        else 'on'
    )
    _gate_round = 0
    for _src in (runtime, (state or {}).get('runtime') if isinstance(state, dict) else None):
        if isinstance(_src, dict) and _src.get('memory_round'):
            _gate_round = _safe_int(_src.get('memory_round'), 0)
            break
    if _gate_mode == 'on' or (_gate_mode == 'ab' and _gate_round % 2 == 1):
        _gate_hint = build_gate_hint(state, cast_s2, runtime=runtime)
        _host_gh = build_host_gate_hint(state)
        _vig_gh = build_vigilance_gate_hint(state, memory_text)
        if _host_gh:
            user_context['host_gate_hint'] = _host_gh
        if _vig_gh:
            user_context['vigilance_gate_hint'] = _vig_gh
        if _gate_hint:
            user_context['gate_hint'] = _gate_hint
            user_context['gate_hint_note'] = (
                'gate_hint 仅为分段闸门提示（无精确数值）：好感段 低<30/中30-59/高60-79/极高≥80（社交微幅=已满时勿用社交微幅回馈占槽；苏婉青按需出现好感锁=逼近初锁/临锁待破/已破初锁）；被动段 凡人/洞察/滤镜/瓦解/深渊支配（滤镜起破冰窗口延至羞耻>55）；'
                '体力段 充沛/消耗/倦怠/断电/透支见底（倦怠应给减负选项，断电禁高负荷，透支见底只留无负荷与照料）；'
                '羞耻段 高>70/中40-70/低<40；破冰 可用(常规羞耻>70或滤镜起>55且未冷却)/冷却/超窗(冷却或超窗禁报心理破冰_暧昧试探)；瞬羞 涌动/平稳；'
                '欲望段 低<30/中30-59/平台60-79/临界≥80（临界突破_*以按需出现的破欲字段为准：压迫/羞辱皆可、魅力压迫可破或叠加刺激可破且正文有压迫/羞辱实证时可报）；'
                '高潮段 低<40/中40-79/临界≥80（临界未泄报重度累积，实泄才报绝顶清算；悬停=临界悬停时未实泄禁报绝顶清算）；'
                '余温 余温中/无（余温中时照料优先走余温链路）；湿润段 干爽/濡湿/泛滥；'
                '体液锁 满胀/余韵/无；首射 未破/已破（首次内射由引擎自动升级派生，正文实写内射/灌进深处即报常规内射或初次内射）；'
                '敏区 极敏/开敏/生涩（body_acts 仅报本幕实证触及的亲密部位）；'
                '天平段 她稳占上位/她略占主导/势均力敌/你渐占上风/你主导节奏（已含公开场合位阶修正）；'
                'host_gate_hint 为宿主段位（商战段/魅力段/魅力本场：魅力本场=冷却时禁重报优雅掌控_魅力精进；按需出现欲火段/射精临界段/不应期/控场/亲密耐力段，正文主角实写释放时须报 scene_state.host_release=true，同步绝顶须双方相符；商业_*须援引正文实际商业/情报/博弈语句，商业_战略突破须有实质战略破局依据）；'
                '堕落段 初裂<30/松动30-59/沉沦60-89/深渊≥90；'
                '阶梯锁 一/二/三阶临锁待破分别对应主动破锁_30/60/90阶梯（仅临锁待破且正文有她清醒主动越界动作或明确请求时可报对应一阶；正常或满顶禁报）；'
                '防线 高墙(羞耻≥90且堕落<10)/松动；欲拒还迎 锁定=芥蒂≥30；合意沉沦 未达=高好感门槛未达。'
                '隐藏态按需出现：微醺=轻度微醺不硬禁清醒主动破锁与欲拒还迎，重度醉意禁借醉强推与破锁；激发/面具/自渎余韵/打断重燃与intimate.noise_level仅反映当前氛围，按正文实证如实标注inter_heroine_deltas与keepsake_updates。'
                '心绪余震/修复窗/怨怼档与npc_mind_brief呈现当前在场角色已有余绪、牵挂与印象：填director_echo.mind_updates时优先提炼本幕未出口的情欲动摇、体面破绽、吃味嫉妒或心结转折，避免复读旧印象。'
                '只用于避免为不可用的闸找证据，不得据此编造证据，也不改任何结算规则。'
            )
    free_text_hint = _build_free_text_item_hint(text, state, operation_context, preview_cost)
    if free_text_hint:
        user_context['free_text_item_hint'] = free_text_hint
    shop_custom_query = sp.detect_shop_custom_request(text) if (preview_cost or {}).get('kind') == 'action' else None
    if shop_custom_query:
        shop_cat_s2 = sp.load_shop_catalog(root, optional=True)
        existing_s2_names = [it['name'] for it in shop_cat_s2.get('items', [])]
        cur_grade_s2 = 'T1'
        pm_s2 = _parse_panel_map((state or {}).get('panels', []))
        dyn_s2_snap = ((state or {}).get('shop') or {}).get('dynamic_catalog')
        if isinstance(dyn_s2_snap, list):
            existing_s2_names.extend(
                it.get('name', '') for it in dyn_s2_snap if isinstance(it, dict) and it.get('name')
            )
        if pm_s2.get('系统宿主'):
            host_s2 = pm_s2['系统宿主']
            biz_s2 = int(re.match(r'-?\d+', str(host_s2.get('商业嗅觉', '0'))).group(0)) if re.match(r'-?\d+', str(host_s2.get('商业嗅觉', '0'))) else 0
            charm_s2 = int(re.match(r'-?\d+', str(host_s2.get('魅力', '70'))).group(0)) if re.match(r'-?\d+', str(host_s2.get('魅力', '70'))) else 70
            max_dep_s2 = max(
                (int(re.match(r'-?\d+', str((pm_s2.get(h) or {}).get('堕落', '0'))).group(0))
                 if re.match(r'-?\d+', str((pm_s2.get(h) or {}).get('堕落', '0'))) else 0
                 for h in save_store.HEROINES),
                default=0,
            )
            cur_grade_s2 = sp.host_unlocked_shop_grade(biz_s2, max_dep_s2, charm_s2)
        else:
            try:
                st_s2, _, _ = save_store.load_bundle(root)
                if not isinstance(dyn_s2_snap, list):
                    existing_s2_names.extend(
                        it.get('name', '') for it in ((st_s2.get('shop') or {}).get('dynamic_catalog') or [])
                        if isinstance(it, dict) and it.get('name')
                    )
                panels_s2 = st_s2.get('panels') or {}
                host_s2 = panels_s2.get('系统宿主') or {}
                biz_s2 = int(host_s2.get('商业嗅觉', 0) or 0)
                charm_s2 = int(host_s2.get('魅力', 70) or 70)
                max_dep_s2 = max((int((panels_s2.get(h) or {}).get('堕落', 0) or 0) for h in save_store.HEROINES), default=0)
                cur_grade_s2 = sp.host_unlocked_shop_grade(biz_s2, max_dep_s2, charm_s2)
            except Exception:
                pass
        user_context['shop_custom_requested'] = True
        user_context['shop_custom_query'] = shop_custom_query
        user_context['shop_unlocked_grade'] = cur_grade_s2
        user_context['shop_existing_names'] = list(dict.fromkeys(n for n in existing_s2_names if n))
        user_context['shop_custom_rule'] = (
            f'本轮已触发【商城定制】（诉求见 shop_custom_query，当前已解锁最高阶：{cur_grade_s2}）。'
            'shop_adds每项Schema：{"name":"名","grade":"T1-T4","category":"sensual|covert|daily","usage_mode":"gift|consumable_target|reusable_tool|deployable_device","price":4-180,"pack_qty":1-3,"desc":"说明","system_effect":""或"buff:名:1-4:L1|L2|L3:domain:scope:效"或"aura:名:L1|L2:效"或"deploy_device:camera|camera_pro|audio|aroma","preferred_by":["可选偏好女主"],"max_per_save":1-5}（合法 domain:scope 仅限 sensual:actor|sensual:zone|medical:actor|stealth:zone|stealth:actor|stealth:host|mental:actor|mental:host|proxy:host；若定制贴身衣饰可附 wardrobe:{slot,boldness,linked_zone,traits,sensory_tags,wear_prompt_hint} 且 usage_mode 设 gift）。'
            '【商城定制】是深渊天平炼制「都市暗黑超凡奇物 / 规则造物」的专属通道（仅当玩家明确点名日常凡物礼赠时才设 category:"daily" 归入私人买手，否则默认按深渊奇物构思）；'
            '鼓励大胆设计现实金钱绝对买不到的规则概念奇物（如隔音结界、认知盲区、视线偏折、隔空共感触觉、记忆温感织物、真言失守露、身理背叛禁露、印象改写沙漏、无形因果窥瞳、条件反射敏感烙印等，可外表伪装成奢华日用品而内核承载系统法则）；'
            '前台正文仅作简短系统涟漪不列商品清单，必须由你结合本轮剧情与玩家诉求构思 1～3 件不与 shop_existing_names 重名的新道具填入 resolution.scene_state.shop_adds（严禁留空；若前台正文已提及具体道具则优先沿用）；'
            f'优先包含至少 1～2 件属于 {cur_grade_s2}（或以下）的立即可用款（T1=4~20分无门槛且可配 buff:名:1-2:L1:效，T2=22~48分可配 2-3轮 L2 或宿主体能法则，T3=55~95分可配 2-4轮 L2/L3 / deploy_device:* / 宿主法则，T4=110~180分可配 3-4轮 L3 / camera_pro / 终局宿主法则）；'
            '若玩家明确要求提升【宿主体力上限 / 持久续航 / 省力抗疲劳】类法则奇物，必须设为 usage_mode:"reusable_tool" + giftable:false 并使用宿主专属 system_effect（三选一）：'
            '① host_cap:stamina:<增量>:<说明>（随身常驻提升宿主体力上限，T2≤10/T3≤20/T4≤35）；'
            '② host_endure:<L1|L2|L3>:<说明>（常驻减耗续航，T2=L1/T3=L2/T4=L3）；'
            '③ host_vital:<增量>:<L1|L2>:<说明>（同时扩容体力上限+减耗，T2≤10+L1/T3≤15+L1/T4≤35+L2）；严禁用女主 buff: 假冒宿主体能法则；'
            '仅非布设类随身小物（无房间持久监视/扩香功能的工具）严禁误标 deployable_device；'
            '唯一硬底线：除上述合规宿主法则令牌外，严禁做成直接增减面板数字的数值修改器（如好感+50/羞耻归零/直接回体）或直接修改后台时效倒计时。'
        )
    has_free_text_transfer = bool(
        isinstance(free_text_hint, dict)
        and any(
            any(isinstance(op, dict) and op.get('code') == 'transfer_item' for op in (c.get('allowed_ops') or ()))
            for c in (free_text_hint.get('candidates') or ()) if isinstance(c, dict)
        )
    )
    if (
        isinstance(operation_context, dict)
        and isinstance(operation_context.get('detail'), dict)
        and operation_context['detail'].get('kind') == 'inspect_deployed'
        and operation_context['detail'].get('channel') in ('video', 'audio')
    ):
        user_context['spycam_clues_rule'] = STAGE2_SPYCAM_CLUES_RULE
    if isinstance(director_roll, dict) and str(director_roll.get('channel_hint') or director_roll.get('channel') or '') == 'phone_msg':
        user_context['phone_events_rule'] = STAGE2_PHONE_EVENTS_RULE
    has_resolved_transfer = bool(
        isinstance(resolved_op, dict) and (
            resolved_op.get('code') == 'transfer_item'
            or (
                resolved_op.get('code') == 'batch_item_actions'
                and any(
                    isinstance(sub, dict) and sub.get('code') == 'transfer_item'
                    for sub in (resolved_op.get('actions') or ())
                )
            )
        )
    )
    if has_resolved_transfer or has_free_text_transfer:
        user_context['transfer_gift_rule'] = (
            '本轮执行或可能触发道具赠予（transfer_item）。请核对前台正文：'
            '单件明确拒收、当场推回、退还或整批拒收，在 resolution.scene_state.gift_rejected 填 true；'
            '暂留、代管不视作收下。批量转交逐人逐物核对，部分拒收时省略全局标记。只有实际换上才算穿用。'
        )
    user_tail = _build_custom_rules_user_tail(
        settlement_custom_rules,
        enabled_key='settlement_custom_rules_enabled',
        position_key='settlement_custom_rules_position',
        text_key='settlement_custom_rules_text',
        header='【玩家自定义后台结算规则（消息末尾补充；严禁违背裸JSON输出格式、合法标签白名单与原文evidence逐字引用铁律）】',
    )
    out_spec = {
        'system_prompt': system_prompt,
        'system_sha256': _digest_text(system_prompt),
        'user_context': user_context,
    }
    if user_tail:
        out_spec['user_tail'] = user_tail
    return out_spec


_OPTION_COMPANION_ALIAS_MAP = {
    '沈知韫': '沈知韫', '知韫': '沈知韫', '沈董': '沈知韫', '董事长': '沈知韫', '妈': '沈知韫', '妈妈': '沈知韫', '母亲': '沈知韫',
    '苏婉青': '苏婉青', '婉青': '苏婉青', '嫂子': '苏婉青', '大嫂': '苏婉青', '少奶奶': '苏婉青',
    '徐念薇': '徐念薇', '念薇': '徐念薇', '二姐': '徐念薇', '姐姐': '徐念薇', '姐': '徐念薇',
    '徐承邺': '徐承邺', '承邺': '徐承邺', '大哥': '徐承邺', '徐总': '徐承邺',
}


def _resolve_option_move(raw_dest, valid_destinations, location_aliases, current_location,
                         *, allowed_companions=None, raw_companions=None):
    raw_s = (raw_dest or '').strip().strip('「」『』"\' ')
    if not raw_s:
        return None
    dest_part = raw_s
    comp_tokens = []
    if '|' in raw_s or '｜' in raw_s:
        parts = re.split(r'[|｜]', raw_s, maxsplit=1)
        dest_part = (parts[0] or '').strip().strip('「」『』"\' ')
        if len(parts) > 1 and parts[1].strip():
            comp_tokens.extend(re.split(r'[,，、+/+\s]+', parts[1].strip()))
    if isinstance(raw_companions, (list, tuple)):
        comp_tokens.extend(str(c or '').strip() for c in raw_companions)
    elif isinstance(raw_companions, str) and raw_companions.strip():
        comp_tokens.extend(re.split(r'[,，、+/+\s]+', raw_companions.strip()))

    if not dest_part:
        return None
    aliases = location_aliases if isinstance(location_aliases, dict) else {}
    if valid_destinations is not None:
        lookup = {d: d for d in valid_destinations}
        lookup.update(aliases)
        resolved = lookup.get(dest_part)
    else:
        resolved = aliases.get(dest_part, dest_part)
    if not resolved or resolved == current_location:
        return None

    allowed_set = set(allowed_companions) if allowed_companions is not None else None
    comps = []
    seen_c = set()
    for tok in comp_tokens:
        t = (tok or '').strip().strip('「」『』"\' ')
        if not t:
            continue
        t = re.sub(r'^(?:同行|携同|带|携)\s*[:：=]?\s*', '', t).strip()
        if not t or t == '徐志北':
            continue
        canon = _OPTION_COMPANION_ALIAS_MAP.get(t, t)
        if canon == '徐志北':
            continue
        if allowed_set is not None and canon not in allowed_set:
            continue
        if canon not in seen_c:
            seen_c.add(canon)
            comps.append(canon)
    out = {'code': 'move_player', 'destination': resolved}
    if comps:
        out['companions'] = comps[:4]
    return out


def _clean_decision_field(text):
    value = (text or '').strip()
    if value.endswith('**') and value.count('**') % 2 == 1:
        value = value[:-2].strip()
    if value.startswith('**') and value.count('**') % 2 == 1:
        value = value[2:].strip()
    return value


def _split_decision_text(text):
    """Split raw foreground text into (body_text, decision_text, has_explicit_sep)."""
    m = _DECISION_BLOCK_SPLIT_RE.search(text)
    if m:
        return text[:m.start()], text[m.end():], True
    m2 = _INLINE_DECISION_SEP_RE.search(text)
    if m2:
        return text[:m2.start()], text[m2.end():], True
    return text, '', False


def _detect_unmarked_decision_tail(lines):
    """If the model omitted ---DECISION--- but ended with a clean A/B/C block after the last story node, split it."""
    last_story_idx = -1
    for idx, raw_line in enumerate(lines):
        trimmed = raw_line.strip()
        if not trimmed:
            continue
        if _LINE_TAG_RE.match(trimmed) or _BARE_NARRATION_RE.match(trimmed):
            last_story_idx = idx
    tail_start = last_story_idx + 1
    if tail_start >= len(lines):
        return None
    opt_positions = {}
    first_prompt_idx = None
    for idx in range(tail_start, len(lines)):
        trimmed = lines[idx].strip()
        if not trimmed or trimmed == '```' or _BARE_DIVIDER_RE.match(trimmed):
            continue
        if first_prompt_idx is None and not opt_positions and _PROMPT_LINE_RE.match(trimmed):
            first_prompt_idx = idx
            continue
        om = _OPT_LINE_RE.match(trimmed)
        if om:
            letter = (om.group(1) or om.group(4) or '').upper()
            if letter in ('A', 'B', 'C') and letter not in opt_positions:
                opt_positions[letter] = idx
    if set(opt_positions) != {'A', 'B', 'C'}:
        return None
    if not (opt_positions['A'] < opt_positions['B'] < opt_positions['C']):
        return None
    split_idx = first_prompt_idx if first_prompt_idx is not None else opt_positions['A']
    while split_idx > tail_start:
        prev = lines[split_idx - 1].strip()
        if not prev or _BARE_DIVIDER_RE.match(prev):
            split_idx -= 1
        else:
            break
    return split_idx


def strip_preview_decision_leak(text):
    """Strip any leaked decision separator or trailing prompt/option lines from a streaming preview node."""
    if not isinstance(text, str) or not text:
        return ''
    body, _, _ = _split_decision_text(text)
    lines = body.splitlines()
    cut = len(lines)
    for idx in range(1, len(lines)):
        trimmed = lines[idx].strip()
        if _PROMPT_LINE_RE.match(trimmed) or _DECISION_SEP_RE.match(trimmed):
            cut = idx
            break
        om = _OPT_LINE_RE.match(trimmed)
        if om and (om.group(1) or om.group(4) or '').upper() == 'A':
            if any(
                (m2 := _OPT_LINE_RE.match(lines[j].strip())) and (m2.group(1) or m2.group(4) or '').upper() == 'B'
                for j in range(idx + 1, len(lines))
            ):
                cut = idx
                break
    lines = lines[:cut]
    while lines and (not lines[-1].strip() or _BARE_DIVIDER_RE.match(lines[-1].strip())):
        lines.pop()
    return '\n'.join(lines).strip()


_OPT_STOP_CONT_RE = re.compile(r'^\s*(?:#{1,6}\s|【|[（(]?\s*(?:注|说明|备注)\s*[:：]|```)')
_LEADING_VOICE_TAGS_RE = re.compile(r'^((?:\[[^\]\r\n]{1,180}\]\s*)*)(.*)$', re.S)
_ANY_VOICE_BRACKET_RE = re.compile(r'\[[^\]\r\n]{1,180}\]\s*')
_DRAMA3_XML_STRIP_RE = re.compile(
    r'</?(?:whisper|emphasis|soft|fast|slow|stress|forceful|chinese|english|japanese|korean|cantonese|french|german|spanish)>',
    re.I,
)
_DRAMA3_XML_VALID_NAMES = frozenset({
    'whisper', 'emphasis', 'soft', 'fast', 'slow', 'stress', 'forceful',
    'chinese', 'english', 'japanese', 'korean', 'cantonese', 'french', 'german', 'spanish',
})
_ANY_XML_TAG_RE = re.compile(r'<(/?)([a-zA-Z][a-zA-Z0-9_-]{1,24})(?:\s+[^>\r\n]{1,64})?>')
_FULLWIDTH_TAG_RE = re.compile(r'［(N|A|D|T)(?:[:：]([^］\r\n]{1,24}))?］')
_FULLWIDTH_MOVE_RE = re.compile(r'［(?i:MOVE)[:：]\s*([^］\r\n]+?)\s*］')
_MARKDOWN_FENCE_BLOCK_RE = re.compile(r'```[a-zA-Z0-9_-]*[ \t]*\r?\n([\s\S]*?)\r?\n?```')
_OUTER_QUOTES_ONLY_RE = re.compile(
    r'^(?:“([^“”]+)”|"([^"]+)"|「([^「」]+)」|『([^『』]+)』)\s*$',
    re.S,
)
_MIXED_ACTION_DIALOGUE_RE = re.compile(
    r'^(?P<act>[^“"「『\r\n]{2,180}?)'
    r'(?P<verb>[，,、；;\s]*(?:(?:低声|轻声|冷声|沉声|柔声|淡淡|缓声|随口|开口|抬眼|垂眸|侧头|转头)?'
    r'(?:说道|问道|答道|应道|反问|叮嘱|交代|开口|道|说|问|答))?\s*[：:，,])\s*'
    r'(?:“(?P<q1>[^”]+)”|"(?P<q2>[^"]+)"|「(?P<q3>[^」]+)」|『(?P<q4>[^』]+)』)\s*$',
    re.S,
)


def _strip_unknown_xml_tags(text):
    """Strip hallucinated or attribute-bearing XML tags while keeping valid bare Drama 3 tags."""
    def _repl(m):
        raw = m.group(0)
        name = (m.group(2) or '').lower()
        if name in _DRAMA3_XML_VALID_NAMES and ' ' not in raw and '\t' not in raw:
            return raw
        return ''
    return _ANY_XML_TAG_RE.sub(_repl, text or '')


def _normalize_fullwidth_script_tags(text):
    """Normalize full-width brackets on script headers ［N］/［A：...］/［D：...］ and ［MOVE：...］."""
    def _tag_repl(m):
        code, who = m.group(1), m.group(2)
        if who is not None:
            return f'[{code}:{who.strip()}]'
        return f'[{code}]'
    out = _FULLWIDTH_TAG_RE.sub(_tag_repl, text)
    out = _FULLWIDTH_MOVE_RE.sub(lambda m: f'[MOVE:{m.group(1).strip()}]', out)
    return out


def _unwrap_stream_markdown_fence(text):
    """Extract fenced script block if model wrapped Stage 1 output in ```...``` with chatter."""
    if '```' not in text:
        return text
    for fm in _MARKDOWN_FENCE_BLOCK_RE.finditer(text):
        inner = (fm.group(1) or '').strip()
        if any(_LINE_TAG_RE.match(ln) for ln in inner.splitlines()):
            if not _DECISION_BLOCK_SPLIT_RE.search(inner) and not _INLINE_DECISION_SEP_RE.search(inner):
                tail = text[fm.end():]
                dm = _DECISION_BLOCK_SPLIT_RE.search(tail) or _INLINE_DECISION_SEP_RE.search(tail)
                if dm:
                    return inner + '\n' + tail[dm.start():].strip()
            return inner
    if text.startswith('```'):
        stripped = re.sub(r'^```[a-zA-Z0-9_-]*\n?', '', text)
        stripped = re.sub(r'\n?```\s*$', '', stripped)
        return stripped
    return text


_MD_BOLD_RE = re.compile(r'\*\*([^\n*]{1,32}?)\*\*')
_HEROINE_SPEAKER_SET = frozenset({'沈知韫', '苏婉青', '徐念薇'})


def _clean_stray_markdown_bold(text, *, kind, speaker):
    """Strip leaked Markdown **bold** from story prose; convert 1-6 char emphasis in heroine [D:] to <emphasis>."""
    if '**' not in (text or ''):
        return text

    def _repl(m):
        inner = m.group(1)
        clean_in = inner.strip()
        if (
            kind == 'dialogue'
            and speaker in _HEROINE_SPEAKER_SET
            and 1 <= len(clean_in) <= 6
            and not re.search(r'[<>[\]{}｜|。！？\n]', clean_in)
        ):
            return f'<emphasis>{clean_in}</emphasis>'
        return inner

    return _MD_BOLD_RE.sub(_repl, text)


_PROTAG_ACT_LEAD_RE = re.compile(
    r'^你(?:没|伸|探|站|坐|起身|俯|蹲|半蹲|抬|握|接|推|拉|扣|扶|转|走|停|笑|凑|把|顺势|就势|顺手|低头|抬头|手掌|手指|指尖|双手|一步|向前|上前|迈|按|捏|端|拿|放|靠|贴|搂|抱|压|轻|缓|径直|直接|慢慢|微|先|这|才|一)'
)


def _split_mixed_protagonist_action(who, text):
    """Split a non-protagonist [A:who] node if a sentence boundary cleanly transitions into a protagonist '你' action."""
    if not who or who == '徐志北' or not text or len(text) < 12 or '你' not in text:
        return [{'kind': 'action', 'speaker': who, 'text': text}]
    in_quote = 0
    opens = '“「『"'
    closes = '”」』"'
    n = len(text)
    for i, ch in enumerate(text):
        if ch in opens and not (ch == '"' and in_quote > 0):
            in_quote += 1
            continue
        if ch in closes and in_quote > 0:
            in_quote -= 1
            continue
        if in_quote > 0:
            continue
        if ch in '。！？!?…':
            j = i + 1
            while j < n and text[j] in '。！？!?… \t':
                j += 1
            prefix = text[:j].strip()
            suffix = text[j:].strip()
            if len(prefix) >= 4 and len(suffix) >= 6 and _PROTAG_ACT_LEAD_RE.match(suffix):
                return [
                    {'kind': 'action', 'speaker': who, 'text': prefix},
                    {'kind': 'action', 'speaker': '徐志北', 'text': suffix},
                ]
    return [{'kind': 'action', 'speaker': who, 'text': text}]


_INTIMATE_VOICE_LEAD_RE = re.compile(
    r'moan|pant|breath|gasp|whimper|crying|sob|husky|choked|clenched|shaky|exhausted|娇喘|喘息|压喘|哭喘|哽咽|气喘',
    re.I,
)
_SENTENCE_BOUNDARY_RE = re.compile(r'([。！？!?]+)(\s*)')


def _ensure_intimate_sentence_retag(text, speaker):
    """Ensure multi-sentence intimate heroine dialogue re-applies a breathy tag after 。/！/？ to prevent Fish Audio baseline reset."""
    if speaker not in save_store.HEROINES or not isinstance(text, str):
        return text
    tm = _LEADING_VOICE_TAGS_RE.match(text.strip())
    if not tm:
        return text
    lead = (tm.group(1) or '').strip()
    if not _INTIMATE_VOICE_LEAD_RE.search(lead):
        return text
    # Do not reinterpret a sob, fatigue or a pause as a request to add panting.
    if not re.search(r'moan|pant|breathless|喘息|娇喘|压喘|气喘', lead, re.I):
        return text
    if re.search(r'停一下|先停|停下|暂停|别继续|别碰|不要了|不想继续|到这里|够了|想休息', text):
        return text
    cont_tag = _HEROINE_RETAG.get(speaker, '[panting softly, breathless]')

    out = []
    pos = 0
    n = len(text)
    in_subtext = 0
    for m in _SENTENCE_BOUNDARY_RE.finditer(text):
        seg = text[pos:m.end()]
        for ch in seg:
            if ch in '｛{':
                in_subtext += 1
            elif ch in '｝}' and in_subtext > 0:
                in_subtext -= 1
        out.append(seg)
        pos = m.end()
        if in_subtext > 0 or pos >= n:
            continue
        rem = text[pos:]
        rem_stripped = rem.lstrip()
        if not rem_stripped:
            continue
        if rem_stripped.startswith(('[', '<whisper>', '<soft>', '”', '"', '」', '』', '）', ')')):
            continue
        # Only re-tag when the next clause actually contains spoken CJK words (not bare ellipsis/punctuation)
        next_chunk = re.split(r'[。！？!?]+', rem_stripped, maxsplit=1)[0]
        if len(re.findall(r'[\u4e00-\u9fff]', next_chunk)) >= 2:
            out.append(f'{cont_tag} ')
    if pos < n:
        out.append(text[pos:])
    return ''.join(out)


def _normalize_stream_node(kind, who, body):
    text = (body or '').strip()
    if not text:
        return []
    if kind == 'narration':
        cleaned = _ANY_XML_TAG_RE.sub('', _DRAMA3_XML_STRIP_RE.sub('', _ANY_VOICE_BRACKET_RE.sub('', text))).strip() or text
        cleaned = _clean_stray_markdown_bold(cleaned, kind='narration', speaker='')
        return [{'kind': 'narration', 'speaker': '', 'text': cleaned}]
    if kind == 'action':
        cleaned = _ANY_XML_TAG_RE.sub('', _DRAMA3_XML_STRIP_RE.sub('', _ANY_VOICE_BRACKET_RE.sub('', text))).strip() or text
        cleaned = _clean_stray_markdown_bold(cleaned, kind='action', speaker=who)
        return _split_mixed_protagonist_action(who, cleaned)
    if kind == 'thought':
        cleaned = _ANY_XML_TAG_RE.sub('', _DRAMA3_XML_STRIP_RE.sub('', _ANY_VOICE_BRACKET_RE.sub('', text))).strip() or text
        cleaned = _clean_stray_markdown_bold(cleaned, kind='thought', speaker=who)
        qm = _OUTER_QUOTES_ONLY_RE.match(cleaned)
        if qm:
            inner = (qm.group(1) or qm.group(2) or qm.group(3) or qm.group(4) or '').strip()
            if inner:
                cleaned = inner
        if len(cleaned) >= 2 and ((cleaned[0] == '（' and cleaned[-1] == '）') or (cleaned[0] == '(' and cleaned[-1] == ')')):
            cleaned = cleaned[1:-1].strip() or cleaned
        return [{'kind': 'thought', 'speaker': who, 'text': cleaned}]
    # kind == 'dialogue'
    if who == '徐志北':
        # Protagonist dialogue stays clean & tag-free (default muted, optional clean voice); strip any stray bracket/XML tags.
        text = _ANY_XML_TAG_RE.sub('', _DRAMA3_XML_STRIP_RE.sub('', _ANY_VOICE_BRACKET_RE.sub('', text))).strip() or text
    else:
        text = _strip_unknown_xml_tags(text).strip() or text
        text = _ensure_intimate_sentence_retag(text, who)
    text = _clean_stray_markdown_bold(text, kind='dialogue', speaker=who)
    tm = _LEADING_VOICE_TAGS_RE.match(text)
    leading_tags = (tm.group(1) or '').strip() if tm else ''
    rest = (tm.group(2) or '').strip() if tm else text

    qm = _OUTER_QUOTES_ONLY_RE.match(rest)
    if qm:
        inner = (qm.group(1) or qm.group(2) or qm.group(3) or qm.group(4) or '').strip()
        if inner:
            final_text = f'{leading_tags} {inner}'.strip() if leading_tags else inner
            return [{'kind': 'dialogue', 'speaker': who, 'text': final_text}]

    mm = _MIXED_ACTION_DIALOGUE_RE.match(rest)
    if mm:
        act_raw = (mm.group('act') or '').strip()
        verb_raw = (mm.group('verb') or '').strip()
        speech_raw = (mm.group('q1') or mm.group('q2') or mm.group('q3') or mm.group('q4') or '').strip()
        has_colon_or_verb = ('：' in verb_raw or ':' in verb_raw or bool(re.search(r'道|说|问|答|开口|反问|叮嘱|交代', verb_raw)))
        is_third_person_lead = (
            act_raw.startswith(('她', '他'))
            or (bool(who) and act_raw.startswith(who))
            or has_colon_or_verb
        )
        starts_first_second = bool(re.match(r'^(?:我|你|您|咱们|我们|你们)(?:们|[，,。、\s]|$)', act_raw))
        if speech_raw and is_third_person_lead and not starts_first_second and not act_raw.startswith(('｛', '{', '[')):
            act_clean = _ANY_XML_TAG_RE.sub('', _DRAMA3_XML_STRIP_RE.sub('', _ANY_VOICE_BRACKET_RE.sub('', act_raw))).strip()
            act_clean = _clean_stray_markdown_bold(act_clean, kind='action', speaker=who)
            act_clean = act_clean.rstrip('，,、；;：: ')
            if act_clean and act_clean[-1] not in '。！？!?…':
                act_clean += '。'
            inner_qm = _OUTER_QUOTES_ONLY_RE.match(speech_raw)
            if inner_qm:
                speech_raw = (inner_qm.group(1) or inner_qm.group(2) or inner_qm.group(3) or inner_qm.group(4) or speech_raw).strip()
            final_speech = f'{leading_tags} {speech_raw}'.strip() if leading_tags else speech_raw
            out = []
            if act_clean:
                out.append({'kind': 'action', 'speaker': who, 'text': act_clean})
            if final_speech:
                out.append({'kind': 'dialogue', 'speaker': who, 'text': final_speech})
            if out:
                return out

    return [{'kind': 'dialogue', 'speaker': who, 'text': text}]


def _parse_decision_lines(decision_lines, valid_destinations=None, location_aliases=None, current_location='',
                          *, allowed_companions=None):
    prompt = ''
    opts = {}
    opt_ops = {}
    active_field = None
    for raw_line in decision_lines:
        line = raw_line.strip()
        if not line or line == '```' or _BARE_DIVIDER_RE.match(line) or _DECISION_SEP_RE.match(line):
            continue
        pm = _PROMPT_LINE_RE.match(line)
        if pm:
            prompt = _clean_decision_field(pm.group(1))
            active_field = 'prompt'
            continue
        om = _OPT_LINE_RE.match(line)
        if om:
            letter = (om.group(1) or om.group(4) or '').upper()
            raw_move = om.group(2) or om.group(3) or om.group(5) or om.group(6)
            opt_text = _clean_decision_field(om.group(7))
            if not raw_move:
                im = _OPT_INLINE_MOVE_RE.match(opt_text)
                if im:
                    raw_move = im.group(1)
                    opt_text = _clean_decision_field(opt_text[im.end():])
                else:
                    tm = _OPT_TRAILING_MOVE_RE.search(opt_text)
                    if tm:
                        raw_move = tm.group(1)
                        opt_text = _clean_decision_field(opt_text[:tm.start()])
                    else:
                        am = _OPT_ANY_MOVE_RE.search(opt_text)
                        if am:
                            raw_move = am.group(1)
                            opt_text = _clean_decision_field((opt_text[:am.start()] + opt_text[am.end():]).strip())
            opts[letter] = opt_text
            op = _resolve_option_move(
                raw_move, valid_destinations, location_aliases, current_location,
                allowed_companions=allowed_companions,
            )
            if op:
                opt_ops[letter] = op
            else:
                opt_ops.pop(letter, None)
            active_field = letter
            continue
        if _OPT_STOP_CONT_RE.match(line):
            active_field = None
            continue
        if active_field in ('A', 'B', 'C') and active_field in opts:
            merged_opt = _clean_decision_field((opts[active_field] + ' ' + line).strip())
            if active_field not in opt_ops:
                tm = _OPT_TRAILING_MOVE_RE.search(merged_opt)
                if tm:
                    op = _resolve_option_move(
                        tm.group(1), valid_destinations, location_aliases, current_location,
                        allowed_companions=allowed_companions,
                    )
                    if op:
                        opt_ops[active_field] = op
                    merged_opt = _clean_decision_field(merged_opt[:tm.start()])
                else:
                    am = _OPT_ANY_MOVE_RE.search(merged_opt)
                    if am:
                        op = _resolve_option_move(
                            am.group(1), valid_destinations, location_aliases, current_location,
                            allowed_companions=allowed_companions,
                        )
                        if op:
                            opt_ops[active_field] = op
                        merged_opt = _clean_decision_field((merged_opt[:am.start()] + merged_opt[am.end():]).strip())
            opts[active_field] = merged_opt
        elif active_field == 'prompt':
            prompt = _clean_decision_field((prompt + ' ' + line).strip())
        elif not opts:
            prompt = _clean_decision_field((prompt + ' ' + line).strip())
            active_field = 'prompt'
    return prompt, opts, opt_ops


def parse_stream_story(raw_text, allowed_speakers=None, partial=False,
                       valid_destinations=None, location_aliases=None, current_location='',
                       allow_missing_decision=False, allow_player_dialogue=False,
                       max_player_dialogue=MAX_PLAYER_DIALOGUE_PER_TURN):
    """Parse lightweight line-streaming script format into canonical {messages, decision}."""
    if not isinstance(raw_text, str):
        raise rr.RoundError('前台演播正文缺失')
    text = _normalize_fullwidth_script_tags(raw_text.strip())
    text = _unwrap_stream_markdown_fence(text)

    body_text, decision_text, in_decision = _split_decision_text(text)
    body_lines = body_text.splitlines()
    decision_lines = decision_text.splitlines() if in_decision else []

    if partial and not in_decision and raw_text and not raw_text.endswith('\n'):
        # Drop potentially incomplete trailing line while streaming.
        body_lines = body_lines[:-1]
    elif not in_decision and not partial:
        split_idx = _detect_unmarked_decision_tail(body_lines)
        if split_idx is not None:
            decision_lines = body_lines[split_idx:]
            body_lines = body_lines[:split_idx]
            in_decision = True

    raw_messages = []
    pending_header = None
    allowed = set(allowed_speakers) if allowed_speakers is not None else None
    dialogue_allowed = (allowed | {'徐志北'}) if (allowed is not None and allow_player_dialogue) else allowed

    for idx_line, raw_line in enumerate(body_lines):
        trimmed = raw_line.strip()
        if not trimmed or trimmed == '```' or _BARE_DIVIDER_RE.match(trimmed):
            continue
        if _DECISION_SEP_RE.match(trimmed):
            in_decision = True
            decision_lines = body_lines[idx_line + 1:] + decision_lines
            break
        for seg in _INLINE_TAG_SPLIT_RE.split(trimmed):
            line = seg.strip()
            if not line or _BARE_DIVIDER_RE.match(line):
                continue
            m = _LINE_TAG_RE.match(line)
            if m:
                code, who, body = m.group(1), (m.group(2) or '').strip(), m.group(3).strip()
                kind = {'N': 'narration', 'A': 'action', 'D': 'dialogue', 'T': 'thought'}[code]
                speaker = '' if code == 'N' else who
                if not body:
                    pending_header = (kind, speaker)
                    continue
                pending_header = None
                raw_messages.append({'kind': kind, 'speaker': speaker, 'text': body})
                continue
            bm = _BARE_NARRATION_RE.match(line)
            if bm:
                body = bm.group(1).strip()
                if body:
                    pending_header = None
                    raw_messages.append({'kind': 'narration', 'speaker': '', 'text': body})
                continue
            if pending_header is not None:
                p_kind, p_speaker = pending_header
                pending_header = None
                raw_messages.append({'kind': p_kind, 'speaker': p_speaker, 'text': line})
                continue
            if raw_messages:
                # Continuation line attaches to the active node safely.
                raw_messages[-1]['text'] = (raw_messages[-1]['text'] + '\n' + line).strip()
            elif not partial:
                # Tolerate untagged opening narration only if non-empty and not stray markup.
                if not line.startswith('{') and not line.startswith('---'):
                    raw_messages.append({'kind': 'narration', 'speaker': '', 'text': line})

    messages = []
    for rm in raw_messages:
        messages.extend(_normalize_stream_node(rm['kind'], rm['speaker'], rm['text']))

    if partial:
        safe = []
        player_dialogue_seen = 0
        for m in messages:
            if not m['text'] or len(m['text']) > 4000:
                continue
            if m['kind'] == 'dialogue':
                if dialogue_allowed is not None and m['speaker'] not in dialogue_allowed:
                    continue
                if m['speaker'] == '徐志北':
                    if not allow_player_dialogue or player_dialogue_seen >= max_player_dialogue:
                        continue
                    player_dialogue_seen += 1
            if m['kind'] in ('action', 'thought') and (not m['speaker'] or (allowed is not None and m['speaker'] not in (allowed | {'徐志北'}))):
                continue
            safe.append(m)
        return {'messages': safe, 'has_decision': in_decision}

    if not 1 <= len(messages) <= 1000:
        raise rr.RoundError('前台演播缺少有效剧情节点')
    player_dialogue_count = 0
    for m in messages:
        rr._text(m['text'], 'message.text', 4000)
        if m['kind'] == 'narration':
            if m['speaker'] != '':
                raise rr.RoundError('旁白不能携带说话人')
        elif m['kind'] == 'dialogue':
            if dialogue_allowed is not None and m['speaker'] not in dialogue_allowed:
                raise rr.RoundError('角色不在场或代写玩家台词：dialogue / ' + str(m['speaker']))
            if m['speaker'] == '徐志北':
                if not allow_player_dialogue:
                    raise rr.RoundError('角色不在场或代写玩家台词：dialogue / 徐志北')
                player_dialogue_count += 1
                if player_dialogue_count > max_player_dialogue:
                    raise rr.RoundError(f'主角台词超出单幕防呆上限（{max_player_dialogue} 句），请聚焦本轮核心交锋并及时交还玩家抉择')
        elif m['kind'] == 'action':
            if allowed is not None and m['speaker'] not in (allowed | {'徐志北'}):
                raise rr.RoundError('动作角色不在场：action / ' + str(m['speaker']))
        elif m['kind'] == 'thought':
            if not m['speaker'] or (allowed is not None and m['speaker'] not in (allowed | {'徐志北'})):
                raise rr.RoundError('心声角色不在场：thought / ' + str(m['speaker']))

    prompt, opts, opt_ops = _parse_decision_lines(
        decision_lines,
        valid_destinations=valid_destinations,
        location_aliases=location_aliases,
        current_location=current_location,
        allowed_companions=allowed,
    ) if in_decision else ('', {}, {})
    valid_letters = {k for k in ('A', 'B', 'C') if (opts.get(k) or '').strip()}

    if not in_decision or valid_letters != {'A', 'B', 'C'}:
        if not in_decision and not valid_letters:
            reason = '未检测到 ---DECISION--- 与 A/B/C 选项'
        else:
            missing = [k for k in ('A', 'B', 'C') if k not in valid_letters]
            reason = '缺少选项 ' + '/'.join(missing)
        if allow_missing_decision:
            return {'messages': messages, 'decision': None, 'decision_missing_reason': reason}
        raise rr.RoundError(f'前台演播缺少完整的 ---DECISION--- 与 A/B/C 三项抉择（{reason}）')

    if not prompt:
        prompt = _DEFAULT_DECISION_PROMPT

    option_items = []
    for letter in ('A', 'B', 'C'):
        item = {'id': letter, 'text': opts[letter]}
        if letter in opt_ops:
            item['operation'] = opt_ops[letter]
        option_items.append(item)
    decision = {
        'prompt': prompt,
        'options': option_items,
    }
    rr._text(decision['prompt'], 'decision.prompt', 300)
    for item in decision['options']:
        rr._text(item['text'], 'decision.option.text', 500)
    if len({item['text'].strip() for item in decision['options']}) != 3:
        raise rr.RoundError('前台演播三个选项须互不相同')
    return {'messages': messages, 'decision': decision}


_DISCLOSURE_ACTION_RE = re.compile(
    r'亮出|拿出|递给|出示|摊开|说破|告诉|告知|坦白|抖出|宣称|提起|提及|透露|说出|挑明|道出'
)
_NARRATION_REVEAL_RE = re.compile(
    r'说出|说破|脱口|挑明|告知|告诉|坦白|透露|道出|宣称|亮出|出示|递给|听见|听到|得知|知晓|知道|明白|震惊|脸色大变|追问|质问'
)
_HOST_INNER_RE = re.compile(
    r'心里|心中|暗自|暗忖|暗想|心底|脑海|念头|不动声色|没有说破|未曾说破|不能说破|只字未提'
)
_OFFSTAGE_CALL_NARRATION_RE = re.compile(
    r'(?:听筒(?:里|那边|那头)|电话那头|来电|语音留言|财务总监|林秘书|对方在电话)[^。\n]{0,30}(?:急报|汇报|漏出|传出|压低|询问|通知)'
)
_HOST_DOC_NARRATION_RE = re.compile(
    r'(?:^|[，,；;、\s])(?:你|徐志北)[^。\n]{0,24}(?:拿起|拿着|携|带着|取出|翻看|看着|盯着|揣着|收好|备好|摆着|标着|牛皮纸袋|文件袋|档案袋|资料|底牌)'
)
_XNW_CHENGYE_QUALIFIER_RE = re.compile(
    r'(?:徐?承邺|大哥|养兄|长兄)(?:的|这位|那位|那个)?(?:养妹|妹妹|小妹)|兄妹'
)
_XNW_SISTER_INVERSION_RE = re.compile(r'妹妹|养妹|小妹')
_XNW_CONTEXT_HINT_RE = re.compile(r'念薇|画室|工作室|美院|二姐')


def _detect_xnw_kinship_inversion(cast_set, messages, decision=None):
    """Detect non-徐承邺 prose or decision options that mislabel 二姐徐念薇 as 妹妹/养妹/小妹."""
    xnw_present = '徐念薇' in cast_set
    candidates = []
    for m in (messages or ()):
        if not isinstance(m, dict):
            continue
        speaker = str(m.get('speaker') or '').strip()
        if speaker == '徐承邺':
            continue
        txt = str(m.get('text') or '').strip()
        if txt:
            candidates.append((m.get('kind') or 'text', speaker, txt))
    if isinstance(decision, dict):
        pr = str(decision.get('prompt') or '').strip()
        if pr:
            candidates.append(('decision.prompt', '', pr))
        for opt in (decision.get('options') or ()):
            if isinstance(opt, dict):
                ot = str(opt.get('text') or '').strip()
                if ot:
                    candidates.append((f"decision.{opt.get('id') or 'opt'}", '', ot))
    for source, speaker, raw in candidates:
        cleaned = _XNW_CHENGYE_QUALIFIER_RE.sub('', raw)
        m_inv = _XNW_SISTER_INVERSION_RE.search(cleaned)
        if not m_inv:
            continue
        if _XNW_CONTEXT_HINT_RE.search(cleaned) or (xnw_present and source in ('dialogue', 'action', 'narration', 'thought')):
            return {
                'source': source,
                'speaker': speaker,
                'term': m_inv.group(0),
                'excerpt': raw[:80],
            }
    return None


def guardrail_check(root, location, cast, messages, memory_text='', *,
                    secrets_unlocked=(), allow_player_dialogue=False,
                    max_player_dialogue=MAX_PLAYER_DIALOGUE_PER_TURN,
                    panels=None, intimate_active=False, decision=None,
                    player_input='', held_intel=()):
    """Zero-cost deterministic checks protecting speaker sovereignty, info-gap secrets, kinship, and residence locks."""
    root = Path(root)
    warnings = []
    cast_set = set(cast or [])
    unlocked = {str(x).strip() for x in (secrets_unlocked or ()) if str(x).strip()}
    held_intel_set = {str(x).strip() for x in (held_intel or ()) if str(x).strip()}
    player_in_clean = str(player_input or '').strip()

    # 1. Speaker sovereignty & presence lock (defense-in-depth).
    player_dlg_count = 0
    for m in messages:
        if m['kind'] == 'dialogue':
            if m['speaker'] in cast_set:
                pass
            elif allow_player_dialogue and m['speaker'] == '徐志北':
                player_dlg_count += 1
                if player_dlg_count > max_player_dialogue:
                    raise rr.RoundError(
                        f'红线拦截：主角台词超出单幕防呆上限（{max_player_dialogue} 句）'
                    )
            else:
                raise rr.RoundError('红线拦截：角色不在场或代写玩家台词 (' + str(m['speaker']) + ')')
        if m['kind'] == 'action' and m['speaker'] not in (cast_set | {'徐志北'}):
            raise rr.RoundError('红线拦截：场外角色动作 (' + str(m['speaker']) + ')')
        if m['kind'] == 'thought' and m['speaker'] not in (cast_set | {'徐志北'}):
            raise rr.RoundError('红线拦截：场外角色心声 (' + str(m['speaker']) + ')')

    # 2. Information-gap secret boundary from authoritative 关系称谓库.json (per-speaker + action/narration check).
    reg = RelationshipRegistry(root)
    secret_holders = set()
    for fact in reg.data['facts'].values():
        if isinstance(fact['known_by'], list):
            secret_holders.update(fact['known_by'])
    k01_public_g = bool({'K01', 'K01_REVEALED', 'K01_PUBLIC'} & unlocked)
    k01_xcy_g = k01_public_g or ('K01_EXPOSED_XCY' in unlocked)
    if k01_xcy_g:
        secret_holders.add('徐承邺')
    all_present = cast_set | {'徐志北'}
    non_holders_present = [p for p in all_present if p not in secret_holders]
    if secret_holders and not k01_public_g:
        for m in messages:
            kind = m.get('kind')
            speaker = m.get('speaker', '')
            text = m.get('text', '')
            check_text = strip_dialogue_subtext(text) if kind == 'dialogue' else text
            hit = _WILL_SECRET_RE.search(check_text)
            if not hit:
                continue
            if kind == 'dialogue':
                if speaker not in secret_holders:
                    raise rr.RoundError(
                        f'信息差红线拦截：未解锁角色 {speaker} 的对白出现敏感继承/遗嘱真相词“{hit.group(0)}”'
                    )
                if non_holders_present:
                    raise rr.RoundError(
                        f'信息差红线拦截：知情角色 {speaker} 禁止在未解锁听众面前主动说出继承/遗嘱真相词“{hit.group(0)}”'
                    )
            if kind == 'action':
                if speaker == '徐志北':
                    if non_holders_present and _DISCLOSURE_ACTION_RE.search(text) and not _HOST_INNER_RE.search(text):
                        raise rr.RoundError(
                            f'信息差红线拦截：主角动作向未解锁在场角色泄露了继承/遗嘱真相词“{hit.group(0)}”'
                        )
                elif speaker not in secret_holders:
                    raise rr.RoundError(
                        f'信息差红线拦截：未解锁角色 {speaker} 的动作出现敏感继承/遗嘱真相词“{hit.group(0)}”'
                    )
                elif non_holders_present and _DISCLOSURE_ACTION_RE.search(text):
                    raise rr.RoundError(
                        f'信息差红线拦截：知情角色 {speaker} 的动作向未解锁角色泄露了继承/遗嘱真相词“{hit.group(0)}”'
                    )
            if kind == 'thought':
                if speaker not in secret_holders:
                    raise rr.RoundError(
                        f'信息差红线拦截：未解锁角色 {speaker} 的心声出现敏感继承/遗嘱真相词“{hit.group(0)}”'
                    )
            if kind == 'narration' and non_holders_present:
                for sent in re.split(r'[。！？\n]+', text):
                    s_hit = _WILL_SECRET_RE.search(sent)
                    if not s_hit:
                        continue
                    mentions_non_holder = any(p in sent for p in non_holders_present)
                    if (mentions_non_holder or _NARRATION_REVEAL_RE.search(sent)) and not _HOST_INNER_RE.search(sent):
                        raise rr.RoundError(
                            f'信息差红线拦截：旁白向未解锁在场角色泄露了继承/遗嘱真相词“{s_hit.group(0)}”'
                        )

    # 3. Su Wanqing residence lock warning when at main manor (on-stage or mentioned).
    if location == '徐家主宅':
        joined = '\n'.join(m['text'] for m in messages)
        if _SU_RESIDENCE_CONFLICT_RE.search(joined):
            warnings.append('驻地红线提示：检测到苏婉青主宅居住表述冲突，请核对是否误写成常住主宅。')

    # 4. Data-driven Tier-2 hidden-secret leak detection (non-K01; triggers immersive player review gate).
    review_signals = []
    guard_reg = load_secret_guard_registry(root)
    reg_secrets = guard_reg.get('secrets') if isinstance(guard_reg, dict) else {}
    if isinstance(reg_secrets, dict):
        for sid, meta in reg_secrets.items():
            if not isinstance(meta, dict):
                continue
            owner = str(meta.get('owner') or '').strip()
            ukey = str(meta.get('unlock_key') or '').strip()
            if not owner or (ukey and ukey in unlocked):
                continue
            co_holders = [str(c).strip() for c in (meta.get('co_holders') or ()) if str(c).strip()]
            watch_speakers = ({owner} | set(co_holders)) & cast_set
            if not watch_speakers:
                continue
            compiled = []
            for pat in (meta.get('leak_patterns') or ()):
                if isinstance(pat, str) and pat.strip():
                    try:
                        compiled.append(re.compile(pat))
                    except re.error:
                        continue
            if not compiled:
                continue
            matched_info = None
            host_holds_intel = bool(ukey and ukey in held_intel_set)
            player_broached = bool(
                player_in_clean and any(rx.search(player_in_clean) for rx in compiled)
            )
            if player_broached:
                # 玩家本轮主动点破或携该议题试探，不视作 NPC 主动过早泄密
                continue
            for m in messages:
                mkind = m.get('kind')
                if mkind == 'thought':
                    continue
                raw_txt = str(m.get('text') or '')
                if not raw_txt:
                    continue
                if mkind in ('dialogue', 'action'):
                    spk = str(m.get('speaker') or '').strip()
                    if spk not in watch_speakers:
                        continue
                    # Inspect visible/spoken surface only; right-hand ｜subtext is unspoken inner thought.
                    surface = strip_dialogue_subtext(raw_txt)
                    for rx in compiled:
                        hit = rx.search(surface)
                        if hit:
                            matched_info = (spk, hit.group(0), surface)
                            break
                elif mkind == 'narration':
                    surface = strip_dialogue_subtext(raw_txt)
                    for sent in re.split(r'[。！？\n]+', surface):
                        sent = sent.strip()
                        if not sent or _HOST_INNER_RE.search(sent):
                            continue
                        # 排除电话听筒/场外急报等非暗线持有人本人主动吐露语境
                        if _OFFSTAGE_CALL_NARRATION_RE.search(sent):
                            continue
                        mentioned_watchers = [w for w in watch_speakers if w in sent]
                        # 排除纯粹描写主角拿起/携带自身文件袋、且未出现暗线持有人的旁白句
                        if not mentioned_watchers:
                            if _HOST_DOC_NARRATION_RE.search(sent):
                                continue
                            if host_holds_intel and ('你' in sent or '徐志北' in sent):
                                continue
                            if '她' not in sent and '他' not in sent:
                                continue
                            if owner not in watch_speakers:
                                continue
                        spk = mentioned_watchers[0] if mentioned_watchers else owner
                        for rx in compiled:
                            hit = rx.search(sent)
                            if hit:
                                matched_info = (spk, hit.group(0), sent)
                                break
                        if matched_info:
                            break
                else:
                    continue
                if matched_info:
                    break
            if matched_info:
                spk, hit_str, surface = matched_info
                if spk == owner:
                    sig_summary = str(meta.get('immersive_summary') or f'「{spk}」过早道破了未解锁暗线（命中“{hit_str}”）。')
                    sig_hint = str(meta.get('correction_hint') or f'{spk}此刻须严守未解锁暗线，以无害日常自然岔开话题。')
                else:
                    sig_summary = f'「{spk}」在相关暗线未揭穿前过早道破了涉及「{owner}」的未解锁隐情（命中“{hit_str}”），违背此刻不动声色/沉默旁观的处境。'
                    sig_hint = f'{spk}此刻绝不主动挑明或提及涉及「{owner}」的未解锁暗线（“{hit_str}”），只使用本人可知且可以公开的事实。'
                review_signals.append({
                    'code': sid,
                    'kind': 'secret_leak',
                    'source': 'guardrail',
                    'character': spk,
                    'matched': hit_str,
                    'title': str(meta.get('immersive_title') or '暗线险些走漏，待你裁夺'),
                    'summary': sig_summary,
                    'correction_hint': sig_hint,
                    'excerpt': surface[:160],
                })

    # 5. Conservative zero-cost voice-budget soft warning (informational only; does not trigger review by itself).
    if panels and not intimate_active:
        pmap = _parse_panel_map(panels)
        for cname in ('苏婉青', '徐念薇'):
            if cname not in cast_set:
                continue
            stats = pmap.get(cname, {})
            aff_m = re.match(r'-?\d+', str(stats.get('好感', '60')))
            aff = int(aff_m.group(0)) if aff_m else 60
            if aff >= 60:
                continue
            spoken = [
                _DRAMA3_XML_STRIP_RE.sub(
                    '', _ANY_VOICE_BRACKET_RE.sub('', strip_dialogue_subtext(str(m.get('text') or '')))
                ).strip()
                for m in messages
                if m.get('kind') == 'dialogue' and m.get('speaker') == cname
            ]
            total_chars = sum(len(s) for s in spoken)
            if len(spoken) >= 6 or total_chars >= 260:
                warnings.append(
                    f'人设话量软提示：{cname}在日常低好感态本幕发言偏密（{len(spoken)}句/{total_chars}字），可留意是否偏向话多外化。'
                )

    # 6. Kinship seniority guard: 徐念薇 is 徐志北's elder sister (二姐/养姐, 23yo vs 20yo), never 妹妹.
    kin_hit = _detect_xnw_kinship_inversion(cast_set, messages, decision)
    if kin_hit:
        warnings.append(
            f'辈分称谓纠偏：徐念薇是徐志北的二姐/养姐（长志北三岁），检测到 {kin_hit["source"]} 误写为「{kin_hit["term"]}」。'
        )
        review_signals.append({
            'code': 'GUARD_XNW_KINSHIP',
            'kind': 'persona_ooc',
            'character': '徐念薇',
            'source': 'guardrail',
            'title': '辈分称谓倒置，待你裁夺',
            'summary': f'将二姐徐念薇误写为「{kin_hit["term"]}」（徐念薇长志北三岁，系徐志北养姐/二姐）。',
            'correction_hint': '徐念薇是徐志北的二姐/养姐（长志北三岁），严禁在徐志北/沈知韫视角、旁白或抉择选项中将她写成「妹妹/养妹/小妹」；请一律改称「二姐/姐姐」。',
            'excerpt': kin_hit['excerpt'],
        })

    res = {'ok': True, 'warnings': warnings}
    if review_signals:
        res['review_signals'] = review_signals
    return res


def guardrail_check_prefix(root, location, cast, messages, *,
                           secrets_unlocked=(), allow_player_dialogue=False,
                           max_player_dialogue=MAX_PLAYER_DIALOGUE_PER_TURN,
                           player_input='', held_intel=()):
    """Sub-millisecond streaming prefix sentinel for early curtain lift and System 1 replies."""
    if not messages:
        return {'ok': False, 'error': '前缀消息为空', 'leak_hits': []}
    try:
        res = guardrail_check(
            root,
            location,
            cast,
            messages,
            '',
            secrets_unlocked=secrets_unlocked,
            allow_player_dialogue=allow_player_dialogue,
            max_player_dialogue=max_player_dialogue,
            panels=None,
            intimate_active=False,
            decision=None,
            player_input=player_input,
            held_intel=held_intel,
        )
    except rr.RoundError as exc:
        return {'ok': False, 'error': str(exc), 'leak_hits': [{'kind': 'tier1', 'detail': str(exc)}]}
    signals = res.get('review_signals') or []
    leaks = [s for s in signals if s.get('kind') in ('secret_leak', 'persona_ooc')]
    if leaks:
        return {
            'ok': False,
            'error': str(leaks[0].get('summary') or leaks[0].get('title') or '前缀命中暗线或人设守卫'),
            'leak_hits': leaks,
        }
    return {'ok': True, 'error': '', 'leak_hits': []}


_QUALITY_FLAG_DRIFT_RE = re.compile(
    r'^\s*(persona_ooc|secret_premature_leak)\s*[:：]\s*([^:：\n]{1,16})\s*[:：]?\s*(.*)$',
    re.I,
)


def _clean_preview_line(text):
    cleaned = strip_dialogue_subtext(str(text or ''))
    cleaned = _DRAMA3_XML_STRIP_RE.sub('', _ANY_VOICE_BRACKET_RE.sub('', cleaned))
    return re.sub(r'\s+', ' ', cleaned).strip()


_OOC_HARSHNESS_NITPICK_RE = re.compile(
    r'(?:过于|太|态度|语气|显得|表现得)?(?:不够刻薄|没有冷嘲|不够带刺|没有羞辱|不够尖酸|会开玩笑|愿意认错|主动道歉|不够强势|没有试探)'
)
_OOC_WARMTH_DRIFT_RE = re.compile(
    r'(?:过于|太|态度|语气|显得|表现得)?(?:温柔|温和|主动|热情|友好|不够冷淡|不够冷艳|不够疏离|主动求助)'
)


def extract_settlement_review_signals(root, quality_flags, *, secrets_unlocked=(), panels=None):
    """Extract Tier-2 review signals reported by Stage 2 quality_flags (persona_ooc / secret_premature_leak)."""
    if not isinstance(quality_flags, (list, tuple)) or not quality_flags:
        return []
    guard_reg = load_secret_guard_registry(root)
    reg_secrets = guard_reg.get('secrets') if isinstance(guard_reg, dict) else {}
    vb_map = guard_reg.get('voice_budgets') if isinstance(guard_reg, dict) else {}
    unlocked = {str(x).strip() for x in (secrets_unlocked or ()) if str(x).strip()}
    panel_dict = _parse_panel_map(panels) if panels else {}
    out = []
    for raw in quality_flags:
        if not isinstance(raw, str):
            continue
        m = _QUALITY_FLAG_DRIFT_RE.match(raw.strip())
        if not m:
            continue
        tag = m.group(1).lower()
        char = m.group(2).strip()
        reason = m.group(3).strip().rstrip('。；;')[:40]
        if tag == 'persona_ooc' and char in PEOPLE:
            if _OOC_HARSHNESS_NITPICK_RE.fullmatch(reason):
                continue
            if _OOC_WARMTH_DRIFT_RE.fullmatch(reason):
                p_row = panel_dict.get(char) if isinstance(panel_dict.get(char), dict) else None
                if p_row is None:
                    # Legacy caller without panels: preserve backward-compatible suppression
                    continue
                # Suppress warmth-drift complaints only AFTER the heroine has left her early glass-wall phase
                if not is_in_early_glass_wall(char, p_row):
                    continue
        if tag == 'secret_premature_leak':
            is_k01_reason = bool(reason and ('K01' in reason.upper() or '遗嘱' in reason or '继承' in reason or '瑞士' in reason))
            rel_metas = [
                (sid, meta)
                for sid, meta in (reg_secrets or {}).items()
                if isinstance(meta, dict)
                and (
                    str(meta.get('owner') or '').strip() == char
                    or char in (meta.get('co_holders') or ())
                )
            ]
            # Only suppress if this is NOT a K01 leak AND ALL secrets involving `char` (as owner OR co_holder) are unlocked.
            if (not is_k01_reason) and rel_metas and all(
                str(meta.get('unlock_key') or '').strip() in unlocked
                for _, meta in rel_metas
                if str(meta.get('unlock_key') or '').strip()
            ):
                continue
            locked_meta = next(
                (meta for _, meta in rel_metas if str(meta.get('owner') or '').strip() == char and str(meta.get('unlock_key') or '').strip() not in unlocked),
                None,
            ) or next(
                (meta for _, meta in rel_metas if str(meta.get('unlock_key') or '').strip() not in unlocked),
                None,
            )
            is_owner_meta = bool(locked_meta and str(locked_meta.get('owner') or '').strip() == char)
            title = (locked_meta or {}).get('immersive_title') or '暗线险些走漏，待你裁夺'
            summary = (
                f'「{char}」疑似过早触及未解锁暗线（{reason}），与当下信息差和隐忍处境不合。'
                if reason else (
                    (locked_meta or {}).get('immersive_summary')
                    if is_owner_meta else f'「{char}」疑似提前道破未解锁暗线。'
                )
            )
            hint = (
                (locked_meta or {}).get('correction_hint')
                if is_owner_meta else None
            ) or f'{char}此刻绝不主动提及或暗示“{reason or "未解锁暗线"}”，以无害日常与微动作自然岔开。'
            out.append({
                'code': f'S2_SECRET_{char}',
                'kind': 'secret_leak',
                'source': 'settlement',
                'character': char,
                'reason': reason,
                'title': str(title),
                'summary': str(summary),
                'correction_hint': str(hint),
            })
        else:
            vb = vb_map.get(char) if isinstance(vb_map, dict) else None
            style_txt = (vb or {}).get('style', '')
            daily_txt = (vb or {}).get('daily_hint', '')
            summary = (
                f'「{char}」在本幕中的言行略有出戏（{reason}），与人物当下心境和一贯分寸不合。'
                if reason else f'「{char}」在本幕中的言行略有出戏，与一贯人设分寸不合。'
            )
            if style_txt:
                hint = f'{char}核对已知事实、身份与行为依据。{daily_txt}'
                if reason:
                    hint += '请对照本幕实际发生的事，勿预设固定语气。'
            else:
                hint = f'{char}言行须收敛回归人物原设定分寸（避免：{reason or "人设失真"}）。'
            out.append({
                'code': f'S2_OOC_{char}',
                'kind': 'persona_ooc',
                'source': 'settlement',
                'character': char,
                'reason': reason,
                'title': '人物神色微偏，待你裁夺',
                'summary': summary,
                'correction_hint': hint,
            })
    return out


def build_review_payload(signals, messages, *, regen_count=0):
    """Merge guardrail + settlement Tier-2 signals into a compact immersive review payload for the theater UI."""
    deduped = []
    seen = set()
    for sig in (signals or ()):
        if not isinstance(sig, dict):
            continue
        char_name = str(sig.get('character') or sig.get('char') or '').strip()
        key = (sig.get('kind', ''), char_name)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(sig)
    if not deduped:
        return None
    # Prioritize secret_leak over persona_ooc for headline clarity.
    deduped.sort(key=lambda s: (0 if s.get('kind') == 'secret_leak' else 1, 0 if s.get('source') == 'guardrail' else 1))
    primary = deduped[0]
    title = str(primary.get('title') or '人物脉络微偏，待你裁夺')
    summaries = []
    hints = []
    flagged_chars = set()
    for s in deduped[:3]:
        ch = str(s.get('character') or s.get('char') or '').strip()
        if ch:
            flagged_chars.add(ch)
        sm = str(s.get('summary') or s.get('reason') or '').strip()
        if sm and sm not in summaries:
            summaries.append(sm)
        ht = str(s.get('correction_hint') or s.get('recovery_hint') or '').strip()
        if ht and ht not in hints:
            hints.append(ht)
    combined_summary = ' '.join(summaries)[:220]
    combined_hint = '；'.join(hints)
    if len(combined_hint) > 160:
        combined_hint = combined_hint[:157].rstrip('；，, ') + '…'

    excerpt = []
    prioritized = []
    fallback = []
    for m in (messages or ()):
        if not isinstance(m, dict):
            continue
        kind = m.get('kind', '')
        spk = str(m.get('speaker') or '').strip()
        line_txt = _clean_preview_line(m.get('text', ''))
        if not line_txt:
            continue
        if kind == 'dialogue':
            formatted = f'{spk}：「{line_txt[:110]}」'
        elif kind == 'action':
            formatted = f'[{spk or "动作"}] {line_txt[:110]}'
        elif kind == 'thought':
            formatted = f'[心声·{spk or "内省"}] {line_txt[:110]}'
        else:
            formatted = line_txt[:110]
        if kind == 'dialogue' and spk in flagged_chars:
            prioritized.append(formatted)
        elif spk in flagged_chars:
            fallback.append(formatted)
        else:
            fallback.append(formatted)
    for line in (prioritized + fallback):
        if line not in excerpt:
            excerpt.append(line)
        if len(excerpt) >= 4:
            break

    return {
        'title': title,
        'summary': combined_summary,
        'correction_hint': combined_hint,
        'excerpt': excerpt,
        'signals': [
            {
                'code': str(s.get('code') or ''),
                'kind': str(s.get('kind') or ''),
                'character': str(s.get('character') or s.get('char') or ''),
                'source': str(s.get('source') or ''),
            }
            for s in deduped[:4]
        ],
        'regen_count': int(regen_count or 0),
    }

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
_INTIMATE_TURN_RE = re.compile(
    r'强吻|亲吻|舌吻|拥吻|轻吻|热吻|亲她|亲他|亲一下|亲额头|亲脸|亲嘴|嘴唇|红唇|唇瓣|舌头|伸舌|法式|吻(?:上|住|下|向|过|了|进|着|落|她|在)|'
    r'抚摸|爱抚|轻揉|揉捏|按摩|按揉|摩挲|轻抚|抚过|贴近|凑近|抱紧|抱住|抱起|抱她|抱一下|搂住|搂她|搂腰|掐腰|揽住|拉进怀里|依偎|贴住|靠在怀里|'
    r'摸她|碰她|撩她|勾引|调情|挑逗|暧昧|桌下|压倒|推倒|扑倒|按倒|压住|按住|跨到|骑在|壁咚|坐到腿上|抱上床|抱进卧室|上床|反锁房门|反锁|关灯|'
    r'脱衣|脱掉|褪下|掀起裙|裙摆|吊带|解开衣|解开扣|解扣|解开[^\n。！？]{0,4}(?:衣|扣|裙|领|胸|带|袜|裤)|纽扣|扣子|扯开|扯掉|撕破|扒开|扒衣|撩起|衣领|领口|肩带|'
    r'睡裙|睡衣|内衣|文胸|胸罩|蕾丝|内裤|底裤|丝袜|黑丝|白丝|丝袜脚|偷藏|私藏|嗅闻|脚踝|玉足|美足|足背|足弓|脚心|足底|足尖|脚尖|脚趾|袜尖|'
    r'手腕|指尖|掌心|锁骨|后颈|颈侧|腰线|腰侧|胸线|36D|大腿内侧|大腿|腿根|小腿|膝盖|腿间|腿软|'
    r'胸部|胸口|胸前|体温|双乳|乳房|乳尖|乳头|奶头|乳晕|奶子|大奶|酥胸|丰臀|屁股|臀部|肉臀|翘臀|胴体|私处|下身|小穴|穴口|骚逼|嫩逼|花穴|阴蒂|阴唇|鸡巴|肉棒|龟头|阳具|阴茎|大屌|卵蛋|淫水|爱液|'
    r'体香|沐浴露|耳垂|耳畔|耳边|喘息|呻吟|精油|催情|桃露|香薰|眼罩|滚轮|润滑|束缚|项圈|丝带|摄像头|针孔|偷拍|监听|'
    r'足交|乳交|手交|素股|胸推|口交|颜射|射精|潮吹|舔|吮|咬|啃|捏|掐|揉|摸胸|揉胸|抓奶|捏奶|磨|蹭|蹭她|探进去|插进去|伸进去|含进去|吞下去|跨坐|压在身下|按在墙上|把玩|掰开|'
    r'挺入|抽插|顶入|顶进|顶她|插进|插她|捅|操|肏|干她|睡她|上她|要她|想要她|做那事|帮我解决|用手帮我|用嘴帮我|用脚帮我|撸|撞击|调教|侍奉|跪下含|含住|指奸|后入|骑乘|内射|外射|吞精|自慰|自渎|换衣|洗澡|沐浴|走光|湿身|高潮|性爱|做爱|情欲|亲密接触|'
    r'(?:感受|摸|揉|捏|抓|贴|搂|抱|压|蹭|吻|舔|抚|触)[^\n。！？]{0,6}(?:身体|身子|胸|乳|奶|腰|臀|腿|温度|曲线|触感|软)'
)
_PLAYER_BODY_SENSORY_RE = re.compile(
    r'感受[^\n。！？]{0,6}(?:身|胸|乳|奶|腰|臀|腿|温度|曲线|触感|软)|'
    r'(?:摸|揉|捏|抓|掐|托|捧|贴|搂|抱|压|吻|舔|吮|咬|蹭|操|肏|插|顶|捅|撸)[^\n。！？]{0,8}'
    r'(?:身|胸|乳|奶|腰|臀|屁股|腿|脚|足|手|颈|肩|背|锁骨|耳|唇|穴|逼|鸡巴|肉棒|龟头|丝袜|睡裙|内衣)'
)
_PLAYER_ACTION_EMBODIMENT_RE = re.compile(
    r'伸手|抬手|俯身|弯腰|走近|靠近|凑近|贴近|坐下|起身|转身|递|倒|接过|拉住|握住|扶|抱|搂|揽|摸|揉|捏|抓|贴|吻|亲|舔|压|推|按|抽|插|顶|操|肏|感受|脱|解开|撩起|掀开|放|拿|递给|塞进|扣住|捏住|托住'
)

# 5-Zone × 3-Tier concrete sensory enactment bank (replaces bare 4-char labels in Zone 2)
_BODY_DEV_TIER_CUES = {
    'oral': {
        1: '唇舌被吻或轻含时不再只剩僵硬，呼吸易乱、唇瓣发软微启',
        2: '唇齿已生习惯记忆，贴近或吻入便本能发软迎合、呼吸急促带湿意，喉间易漏闷哼',
        3: '口舌彻底熟稔敏感，仅指腹摩挲唇瓣或温热吐息逼近便唇舌微颤湿软、下意识轻含迎缠',
    },
    'hand': {
        1: '指节与腕心被握揉时易泛红发烫，力道不知不觉松软',
        2: '掌心指腹形成条件反射，十指相扣或摩挲腕骨便指尖发麻脱力、无意识回勾抓紧',
        3: '双手与腕心已成开关，轻蹭指缝或握腕便整条手臂发软泛红、指尖本能颤着贴合摩挲',
    },
    'chest': {
        1: '隔衣轻触或揉捏双乳时乳尖很快发硬发烫，胸口起伏变急',
        2: '双乳与乳尖极度敏锐，隔衣轻蹭便迅速挺立发酸、喉间压不住抽气，衣料摩擦即起酥麻',
        3: '胸乳已彻底调教成敏带开关，轻拂锁骨乳尖或冷风微掠便硬挺发颤、胸脯无意识前挺迎蹭并带动身下发湿',
    },
    'foot': {
        1: '脚踝与足弓被握揉时足趾无意识蜷紧，脚背泛起薄红发烫',
        2: '足心与脚踝形成敏锐记忆，隔丝袜轻捏或指腹划过足弓便脚趾猛蜷、小腿发软漏出低喘',
        3: '玉足丝袜已成破防开关，目光落向脚踝或指尖轻勾足心便瞬间战栗塌软、足尖不自觉贴蹭求抚',
    },
    'core': {
        1: '腿根与小穴初开记忆，贴近或浅触便很快发烫泛潮、小腹发紧',
        2: '花穴熟稔记住了节奏，刚触腿心或隔衣轻抵便迅速潮湿发软、不自觉收紧迎合',
        3: '深处已彻底烙下身体记忆，稍受挑逗或近身压迫便湿滑发烫、穴肉本能轻绞发颤、难以自控',
    },
}
_HEROINE_SIGNATURE_CONTRAST = {
    '沈知韫': '掌权长辈越端着冷傲仪态，黑丝足踝/足弓被触时足趾蜷缩与嗓音走调的反差越刺骨',
    '苏婉青': '温婉大嫂越顾忌名分强撑微笑，丰盈胸乳被隔衣轻蹭或托揉时越快发烫漏喘、软进怀里',
    '徐念薇': '清冷画手越嘴硬拒人，修长冷白指节与腕骨被摩挲时越瞬间失力泛红、嘴上冷斥手却抽不回',
}

# Dynamic Zone-2-only intimate acting blueprints (zero Zone 0 / calm Zone 1 KV impact)
_HEROINE_INTIMATE_PROFILES = {
    '沈知韫': {
        'archetype': '神坛跌落 × 上位反噬（40岁铁腕掌舵人/生母）',
        'power_posture': '高位博弈、争抢主导：哪怕身处下位喘得嗓子发哑仍在冷声发号施令或咬牙反呛，绝不做逆来顺受的木偶；防线彻底碎裂时表现为反客为主死死箍住你腰身不准退的熟女病态独占',
        'somatic_tells': '乌发散贴冷白脖颈、指尖死掐你肩背/后颈留下红痕、超薄黑丝长腿本能盘绞腰际或细跟/足尖抵胸推拒又泄力滑落、下巴微扬强压喉间低哑鼻音',
        'voice_and_thought': '床话短促带命令与冷嘲反问，破防后转低哑沙哑失控低唤；[T:] 为掌舵人威严寸裂的冷厉自嘲与滚烫母兽独占',
        'forbidden': '严禁写成哭哭啼啼求饶的软糯小媳妇，严禁喊「轻一点嘛/人家受不了了」等娇嗔腔',
        'retag': '[clenched teeth, husky, breathless]',
        'stage_samples': {
            'stage1': (
                '[A:沈知韫] 她被你按在桌沿动弹不得，乌发散开一缕贴在冷白脖颈上，非但没软着躲开，反而反手死死扣住你手腕、黑丝脚尖绷直抵在你小腹上发狠外推，指尖却把你袖口掐出了褶。\n'
                '[T:沈知韫] 胆子真是肥了，连亲妈都敢这么按着揉……腿根怎么不受控发烫了，不行，绝不能让他看出我呼吸已经乱了。\n'
                '[D:沈知韫] [clenched teeth, husky, breathless] 嗯、唔……手松开！[panting low, forced cold] 徐志北，你把那点小心思收一收——哈啊，别以为按住我就能骑到妈头上来。'
            ),
            'stage2': (
                '[A:沈知韫] 你的掌心骤然收紧狠揉她臀肉往怀里按，她下巴微扬强撑着不肯闭眼，指甲却猛地掐进你后肩留下一排红印，超薄黑丝包裹的小腿在半空绷直又无力垂落。\n'
                '[T:沈知韫] 疯了……他那根硬烫的东西隔着布料抵得我小腹直发麻，明明该一巴掌扇醒他，我的手怎么只会死抠着他肩膀不放……\n'
                '[D:沈知韫] [clenched teeth, husky, breathless] 哈啊……力气就这点？[gasp] 抬起头看着妈——[panting low, husky] 既然敢做到这一步，嗯……就别缩手缩脚的。'
            ),
            'stage3': (
                '[A:沈知韫] 被整根顶到最深处那一下，平日高不可攀的董事长彻底卸了铠甲，修长黑丝长腿死死盘绞住你的精腰不准你抽离半寸，滚烫红唇贴着你耳骨咬出细碎沙哑的喘息。\n'
                '[T:沈知韫] 什么董事长、什么亲妈体面全被他操碎了……往死里顶吧，反正这辈子他只准这么压着我一个人发疯。\n'
                '[D:沈知韫] [panting heavily, husky, breathless] 嗯啊……志北、别退——[moaning low, husky] 往里顶，再深一点……哈啊，操死妈算了，你眼里以后只准看我一个……'
            ),
        },
    },
    '苏婉青': {
        'archetype': '外媚内怯 × 偷情背德 × 软媚浪荡觉醒（24岁36D娇媚少妇/大嫂）',
        'power_posture': '诱敌深入、软媚迎合：日常晃着36D风情游刃有余，真被粗暴按住揉奶狠顶时风情面具瞬间烧穿变眼尾泛泪的纸老虎；对「大嫂名分/承邺来电」背德刺激最敏感，一边泪眼软求一边身体最诚实主动迎合讨欢',
        'somatic_tells': '雪白沉甸的36D奶子随撞击剧烈晃颤变形、细肩带滑落勒出粉痕、锁骨到胸口大片洇粉、水汽最快泛滥腿根发黏、软腰自发微挪角度吃得更深、眼尾泛水雾埋进你颈窝',
        'voice_and_thought': '床话尾音软糯湿滑，夹杂偷情羞耻与浪荡讨好；[T:] 交织背德惊慌、肉体贪欢与「彻底绑住他摆脱徐承邺」的清醒沉沦',
        'forbidden': '严禁写成高冷冷斥或咬死不吭声的冰山，严禁丢掉丰盈水汽与主动讨好迎合感',
        'retag': '[moaning softly, breathy, whimpering]',
        'stage_samples': {
            'stage1': (
                '[A:苏婉青] 你的大掌刚罩住她隔着碎花睡裙的饱满36D狠狠揉了一把，她刚才那副游刃有余的娇媚笑意瞬间烧穿，肩带滑到臂弯、胸口雪白皮肉一下子洇开大片绯红，推在你胸口的小手软绵绵的毫无力道。\n'
                '[T:苏婉青] 完、完了……原本只是想逗他多留一会儿，他怎么真敢下手揉得这么重，奶头隔着布料都被他捏硬了，腿根怎么一下就湿热起来……\n'
                '[D:苏婉青] [flustered, breathy, whimpering] 呀、唔……小叔、你手别那么重嘛……[panting softly, breathy] 万一叫人看见……哈啊，嫂子真要没脸见人了……'
            ),
            'stage2': (
                '[A:苏婉青] 茶几上徐承邺的手机屏刚亮了一瞬，你偏偏在这拍狠狠顶进她湿透的小穴，她惊得浑身一颤、饱满双乳剧烈晃荡，眼尾瞬间泛起水雾，细腰却诚实地往你胯下塌软贴紧。\n'
                '[T:苏婉青] 承邺还在发消息呢，他的亲弟弟就在这儿把我的骚逼顶得直冒水……好丢人可又好舒服，反正承邺根本赢不了，不如就这么被志北彻底占透算了……\n'
                '[D:苏婉青] [moaning softly, breathy, whimpering] 嗯啊……手机还亮着呢，轻、[gasp] 轻一点嘛……[panting, soft whimper] 别顶那么深，哈啊……嫂子底下全湿透了……'
            ),
            'stage3': (
                '[A:苏婉青] 她彻底抛开大房少奶奶的矜持，主动跪起身挺起两团雪白晃眼的36D大奶往你掌心里蹭，水汪汪的桃花眼仰望着你，软腰扭着自己往你粗烫鸡巴上套弄迎合。\n'
                '[T:苏婉青] 管他什么徐家大嫂，承邺那点本事连志北一根手指头都比不上……只要把他伺候爽了，往后这屋里屋外谁还敢轻看我。\n'
                '[D:苏婉青] [moaning softly, panting heavily, breathy] 哈啊……志北、比承邺厉害多了……[panting, soft whimper] 再重一点揉嫂子奶子，嗯啊……狠狠操进去，把嫂子彻底操成你的人嘛……'
            ),
        },
    },
    '徐念薇': {
        'archetype': '亵渎神明 × 冰山自虐崩裂（23岁清冷美院画家/二姐）',
        'power_posture': '针锋抗衡、拒绝驯服：绝不闭眼装死或撒娇求饶，红着眼眶强睁黑眸用画家之眼直盯你拆穿欲望、冷言反呛，宁可死咬下唇或你肩头借痛感对抗快感；冰山被顶碎时落下一滴清醒绝望的热泪并带刺反咬拉你共沉沦',
        'somatic_tells': '冷白如画纸的肌肤极易留刺眼红痕与指印（极强色差冲击）、死咬下唇或你肩头尝出血锈味、修长冰凉十指痉挛抓皱床单或反攥你手腕、修长小腿绷直发颤、黑眸失焦仍直锁你视线',
        'voice_and_thought': '床话干净冷削带刺、字字戳破虚伪，绝不示弱讨好；[T:] 为画家式冷锐感官解剖、高傲被亵渎的痛爽痉挛与偏执占有',
        'forbidden': '严禁写成娇滴滴撒娇献媚或上位发号施令霸总，严禁闭眼装死或用甜腻叠词软求',
        'retag': '[tight, breathless, shaky breath]',
        'stage_samples': {
            'stage1': (
                '[A:徐念薇] 你反手将她修长冷白的双腕按死在画桌边缘，冷白皮肤瞬间被你的指腹攥出几道刺眼绯红；她非但没偏头躲开，黑眸红着眼尾死死锁住你的脸，下唇咬得泛白硬生生咽回喉间抽气。\n'
                '[T:徐念薇] 装了这么多年老实人，眼神终于藏不住这股下流劲了……他掌心怎么烫成这样，手腕一被扣紧整条小臂都在发麻，绝不能在他面前露怯。\n'
                '[D:徐念薇] [tight, breathless, holding back moan] 嘶、唔……装了这么多年乖弟弟，[shaky breath, biting] 原来私底下就这副德行？[panting, stubborn, breathless] 手拿开，哈啊……我没准你碰我。'
            ),
            'stage2': (
                '[A:徐念薇] 你的指节顶开她冷白腿根探进湿热嫩逼搅弄时，她整条脊背骤然弓起，纤长微凉的十指死死揪皱身下画布，一口狠狠咬在你肩头渗出一点铁锈味，借痛感硬撑着不肯闭眼求饶。\n'
                '[T:徐念薇] 脏死了……我的小穴怎么会发出这么下流的水声，连脚趾都绷直发抖，可他盯着我看的眼神像要把我从里到外拆开画一遍……真该死，根本停不下来。\n'
                '[D:徐念薇] [tight, breathless, shaky breath] 唔……别用那种眼神看我——[gasp] 嘶、你故意的……[panting, stubborn, breathless] 别停在那里磨，哈啊……有本事就别装好人。'
            ),
            'stage3': (
                '[A:徐念薇] 连续狠顶撞碎最后一道清高防线，冷白锁骨与腰侧遍布刺眼指痕，这位从不肯低头的画手眼尾骤然滚下一滴清醒又绝望的热泪，却反手死攥住你后颈衣领把你拽下来逼着对视。\n'
                '[T:徐念薇] 彻底毁了……这座冰山被他亲手捅碎染满脏东西，连哭都止不住。既然把我拖进泥里了，他这辈子都别想再干净抽身去碰别人。\n'
                '[D:徐念薇] [crying softly, tight, breathless] 嗯啊……你把我弄成这样，[panting, stubborn, voice cracking] 满意了没有……[shaky breath, intense] 不准停，哈啊……也不准以后再看别人，听见没有……'
            ),
        },
    },
}

_HEROINE_PAIR_INTIMATE_CONTRAST = {
    ('沈知韫', '苏婉青'): '同框双女主极致反差：沈知韫死扛掌舵威仪、咬牙低哑压喘绝不软求；苏婉青水汽泛滥、36D晃颤眼尾泛泪软声迎合还心虚偷瞥婆婆神色——严禁把婆媳二人写成同款反应。',
    ('沈知韫', '徐念薇'): '同框双女主极致反差：两代冷艳美人本质截然不同——沈知韫是40岁上位权贵争抢主导与低哑命令反噬，徐念薇是23岁冷白画家死盯冷嘲、咬肩忍痛自虐抗衡——严禁写成同款冷脸。',
    ('苏婉青', '徐念薇'): '同框双女主极致反差：苏婉青丰盈软媚、一触即湿、泪眼娇吟主动讨欢；徐念薇冷白孤傲、红痕刺眼、咬唇倔颤冷声呛人绝不讨好——严禁情绪与床话串味。',
}

_HEROINE_INTIMATE_SPARK_LENSES = {
    '沈知韫': (
        '【沈知韫高光切口·上位反噬】让她即使在身下喘得发哑也突然反手扣腕、扯领带或冷声发号施令争抢节奏，再写你加力把她重新按回失控边缘的权力反转张力。',
        '【沈知韫高光切口·黑丝玉足与掌权仪态反差】将镜头钉在超薄黑丝包裹的足弓/脚踝、半挂细跟鞋尖抵胸推拒又彻底泄力滑落，与她平日冷艳执棋的威仪撞出窒息反差。',
        '【沈知韫高光切口·掐肩留痕与咬牙破防】写她越接近失神越死扛不求饶，指甲掐进你肩背留痕、喉间闷压低哑鼻音，直到你骤停悬停或一句贴耳逼问瞬间扯裂她最后的端持。',
        '【沈知韫高光切口·熟女病态独占】借近距交缠写出她卸下守墓人铠甲后的偏执母兽本能——长腿盘绞不准你退、嗓音沙哑逼你看着她，只准她一人独占你的失控。',
    ),
    '苏婉青': (
        '【苏婉青高光切口·外媚内怯瞬间烧穿】先让她用娇柔眼波或36D曲线半开玩笑似地撩拨，下一拍你粗暴按住狠揉深顶，写她风情面具瞬间烧穿变眼尾泛水雾的纸老虎。',
        '【苏婉青高光切口·偷情背德感爆燃】借手机微亮/门外细响/「大嫂」「小叔」称呼刺激她最敏感的神经，写她一边惊慌软求压喘、一边身下反而更滚烫湿滑的极致背德反差。',
        '【苏婉青高光切口·36D视觉与软腰迎合暴击】聚焦滑落肩带、雪白饱满胸乳在掌下揉挤晃颤与锁骨大片洇粉，嘴上说受不了、软腰却最诚实自己挪角度吃得更深。',
        '【苏婉青高光切口·浪荡讨好与清醒沉沦】写出她被彻底点燃后的主动献媚——主动挺胸黏缠、尾音软糯吐出羞人浪语，同时在[T:]里闪过一句抓住你彻底甩开徐承邺的清醒暗算。',
    ),
    '徐念薇': (
        '【徐念薇高光切口·冷白玉肌刺眼红痕】用画家对色彩的敏锐放大冷白皮肉被你揉捏攥出刺眼红印与湿滑汗光的视觉冲击，写出把高岭之花染脏亵渎的强烈禁忌快感。',
        '【徐念薇高光切口·画家之眼死盯冷嘲】严禁她闭眼逃避！写她眼眶通红、呼吸发乱却仍强睁黑眸死盯你脸上欲望，一句带刺冷嘲戳破你伪装，反把你激出更狠的侵略欲。',
        '【徐念薇高光切口·咬肩自虐对抗快感】写她不肯像常人那样软声讨饶，而是死咬自己下唇或你肩头尝出血锈味借痛保清醒，纤长冷白十指抓皱床单发抖，把隐忍拉到崩断临界。',
        '【徐念薇高光切口·冰山碎裂清醒热泪】写清高防线被骤然狠顶击穿的瞬间——眼尾滚落一滴清醒又绝望的热泪，嘴上仍不服输却反攥住你衣领发出带刺偏执占有宣言。',
    ),
}

_HEROINE_SOMATIC_ESCALATION = {
    '沈知韫': {
        'shame_betrayal': '【高羞耻生理背叛反差·掌舵人失控】嘴上与眼神仍死撑严母与董事长威严冷斥，身下却已不受控发烫濡湿、黑丝足弓骤绷指甲掐紧，上位面具与肉体诚实剧烈撕裂',
        'desire_85': '欲火烧穿冷傲外壳(脖颈洇红、低哑压喘难掩滚烫侵略感，哪怕身处下位仍本能想反客为主锁住你)',
        'desire_70': '情潮翻涌难压(成熟熟女的温热体息混着急促低喘，指尖发紧却仍咬牙强撑掌权者体面)',
        'desire_50': '欲火明显升温(冷白脖颈与黑丝足踝发烫，声线沉哑紧绷，平日从容的威仪已出现裂口)',
        'orgasm_85': '濒临生理绝顶(高潮累积{orgasm}%，掌舵人最后的理性即将被顶碎，长腿痉挛绷紧、喉间压不住沙哑低叫)',
        'orgasm_70': '临近生理峰值(高潮累积{orgasm}%，指甲死掐进你肩背、咬牙冷嘲已被喘息撞碎成断续低哑命令)',
        'orgasm_35': '快感持续叠高(高潮进度{orgasm}%，腰臀紧绷发烫、咽喉压出低沉闷哼却死不肯先松口示弱)',
        'orgasm_15': '快感在敏感带与小腹攒聚(高潮进度{orgasm}%，黑丝足弓微绷、呼吸沉乱半拍，冷艳眼尾透出隐忍躁意)',
    },
    '苏婉青': {
        'shame_betrayal': '【高羞耻生理背叛反差·大嫂风情烧穿】表面还顾忌大房礼数柔声推辞，身下早已水汽泛滥浸湿布料、36D胸口大片晕粉、眼尾泛水雾软腰无力反迎',
        'desire_85': '欲火彻底泛滥(浑身滚烫软成一滩水、眼尾湿红发颤，丰盈身段本能贴蹭迎合、软糯尾音满是渴求)',
        'desire_70': '情潮灼烧发软(锁骨到36D深沟洇满绯红，呼吸湿热软糯，背德羞耻反把她烘得愈发敏感贪欢)',
        'desire_50': '欲火明显升温(风情面具已发虚烧穿，指尖发软、腿根泛热，软声推拒里藏不住娇媚漏喘)',
        'orgasm_85': '濒临生理绝顶(高潮累积{orgasm}%，眼泪在眼眶打转、饱满双乳剧烈颤晃，软腰痉挛着快哭着求你狠狠顶到底)',
        'orgasm_70': '临近生理峰值(高潮累积{orgasm}%，软湿哭喘收不住、自己忍不住调整软腰角度迎着深顶)',
        'orgasm_35': '快感持续叠高(高潮进度{orgasm}%，湿滑水声渐重、每揉一下胸乳都惹出软糯发颤的娇吟)',
        'orgasm_15': '快感在小腹与胸口泛开(高潮进度{orgasm}%，锁骨泛粉、呼吸湿软微乱，推拒的手早已绵软无力)',
    },
    '徐念薇': {
        'shame_betrayal': '【高羞耻生理背叛反差·冰山孤傲撕裂】黑眸红着眼尾冷嘲抗衡绝不软求，冷白肌肤却泛出刺眼潮红、身下发烫濡湿、宁肯咬唇借痛也不肯承认失控',
        'desire_85': '欲火焚穿冰壳(冷白玉肌泛满刺眼绯红与细汗，死咬唇齿仍压不住剧烈颤栗，眼神失焦却死锁你不放)',
        'desire_70': '情潮剧烈反噬(高傲理性与肉体背叛天人交战，修长十指痉挛抓皱床单，抽气发颤却句句带刺不认输)',
        'desire_50': '欲火明显升温(冷白腕骨与耳尖透红发烫，呼吸发紧发脆，话锋越冷越掩不住细微颤音)',
        'orgasm_85': '濒临生理绝顶(高潮累积{orgasm}%，冰山防线濒临彻底炸裂，眼尾泛起清醒绝望的泪光、咬肩反攥的手剧烈发抖)',
        'orgasm_70': '临近生理峰值(高潮累积{orgasm}%，脊背弓紧、紧绷抽气几近破音，死盯着你的黑眸彻底失焦发红)',
        'orgasm_35': '快感持续叠高(高潮进度{orgasm}%，冷白小腿绷直发抖，牙关咬紧仍漏出脆哑颤气)',
        'orgasm_15': '快感在腕骨与小腹窜起(高潮进度{orgasm}%，指节泛白收紧、呼吸骤短一拍，冷傲神色出现细碎裂纹)',
    },
}


def _heroine_somatic_escalation(name, kind, orgasm=0):
    tbl = _HEROINE_SOMATIC_ESCALATION.get(name) or {}
    tmpl = tbl.get(kind)
    if tmpl:
        return tmpl.format(orgasm=orgasm)
    fallbacks = {
        'shame_betrayal': '【高羞耻生理背叛反差】嘴上与理智仍死守端庄，身下却已不受控地发烫濡湿，极度反差',
        'desire_85': '欲望处于高位滞留(全身发烫紧绷、呼吸与克制极难维持)',
        'desire_70': '情潮灼烧难耐(呼吸紊乱、嗓音易颤漏喘，体面自持摇摇欲坠)',
        'desire_50': '欲火明显升温(体温发烫、声息紧绷难再维持平日冷静语调)',
        'orgasm_85': f'濒临生理绝顶(高潮累积{orgasm}%，全身痉挛发颤、随时在加码刺激下崩泄)',
        'orgasm_70': f'临近生理峰值(高潮累积{orgasm}%，呼吸失控、声线发抖难以端住体面)',
        'orgasm_35': f'生理快感持续叠高(高潮进度{orgasm}%，肢体微颤、喉间压不住轻吟)',
        'orgasm_15': f'快感已在敏感带与小腹攒聚发麻(高潮进度{orgasm}%，须写出呼吸打乱等递进反应)',
    }
    return fallbacks.get(kind, '')


def _build_intimate_heroine_acting_card(heroines_here, char_stage_map=None):
    """Build concise, high-impact Zone 2 per-heroine intimate acting card (only present heroines x active stage)."""
    stage_map = char_stage_map if isinstance(char_stage_map, dict) else {}
    cards = []
    present_h = [h for h in (heroines_here or ()) if h in _HEROINE_INTIMATE_PROFILES]
    if not present_h:
        return ''
    for h in present_h[:2]:
        prof = _HEROINE_INTIMATE_PROFILES[h]
        st_key = stage_map.get(h, 'stage1')
        if st_key not in ('stage1', 'stage2', 'stage3'):
            st_key = 'stage1'
        sample = prof['stage_samples'][st_key]
        cards.append(
            f'《{h}·{prof["archetype"]}｜当前阶段={st_key}》\n'
            f'- 权力姿态：{prof["power_posture"]}\n'
            f'- 专属躯体暗语：{prof["somatic_tells"]}\n'
            f'- 床话与[T:]风味：{prof["voice_and_thought"]}\n'
            f'- 严禁串味禁区：{prof["forbidden"]}\n'
            f'- 语感节奏微标本（仅学张力与腔调，禁照抄情节台词）：\n{sample}'
        )
    pair_note = ''
    if len(present_h) >= 2:
        pair_key = tuple(sorted(present_h[:2]))
        for pk, ptxt in _HEROINE_PAIR_INTIMATE_CONTRAST.items():
            if set(pk) == set(pair_key):
                pair_note = '\n【同场双女主反差铁律】' + ptxt
                break
    return (
        '【本幕在场女主专属床戏演出卡（最高优先级·禁止换皮趋同）】\n'
        + '\n\n'.join(cards)
        + pair_note
    )


def _pick_intimate_spark_cue(history, heroines_here, *, scene_turns=0):
    """Deterministically rotate heroine-specific high-voltage intimate lenses so multi-turn bed scenes never go bland."""
    present_h = [h for h in (heroines_here or ()) if h in _HEROINE_INTIMATE_SPARK_LENSES]
    if not present_h:
        return ''
    valid_hist = [t for t in (history or ()) if isinstance(t, dict)]
    seed = len(valid_hist) + int(scene_turns or 0)
    target_h = present_h[seed % len(present_h)]
    lenses = _HEROINE_INTIMATE_SPARK_LENSES[target_h]
    return lenses[seed % len(lenses)]
_BODY_ZONE_DAILY_TELLS = {
    'oral': {
        2: '说话凑近或视线落在她唇瓣时，她唇角微不可察轻颤、下意识抿唇吞咽',
        3: '仅靠近吐息或被你凝视嘴唇便唇瓣微润发烫、话音漏半拍显出藏不住的渴意',
    },
    'hand': {
        2: '递物或并肩时手指一旦擦过你的指节，便瞬时发软发红、差点拿不稳手里物件',
        3: '被你轻碰手腕或指尖就整条小臂泛酥微颤，嘴上移开视线手指却迟半拍才肯抽回',
    },
    'chest': {
        2: '俯身、抱臂或衣料擦过胸前时耳根发红、胸口起伏陡然变浅，无意识收紧双臂遮掩乳尖发硬',
        3: '单是你目光停在她领口胸线或衣料轻摩，她便呼吸一窒、胸前发烫微挺且下意识夹紧双腿',
    },
    'foot': {
        2: '落座交叠双腿或察觉你视线扫向脚踝丝袜时，鞋尖与足趾无意识蜷紧、脚踝泛薄红',
        3: '听见你脚步靠近或目光落在丝袜足背上，小腿便一阵发软发烫、足尖克制不住轻蹭鞋沿',
    },
    'core': {
        2: '贴近落座或被你低声逗弄时，腿根隐秘发烫发软、双膝不自觉并紧夹住掩饰异样',
        3: '单是近身压迫与体温靠近便惹得小腹一缩、贴身布料隐隐泛潮，起身迈步都带一丝发软',
    },
}
_BODY_ZONE_GAZE_FACETS = {
    'oral': '被你彻底吻软开发过的嫣红微润唇瓣与说话间隐约发颤的唇角呼吸',
    'hand': '已被你摩挲出敏感记忆的纤长手指、泛红指节与微微发颤的腕骨',
    'chest': '衣料下愈发敏锐挺立的饱满胸线、泛红锁骨与随呼吸轻颤的乳沟轮廓',
    'foot': '丝袜包裹下已记住你掌心温度的纤细脚踝、绷紧足弓与鞋尖微蜷的玉足',
    'core': '裙摆/衣褶下隐隐发软夹紧的修长腿根弧度与强撑镇定却藏不住的腰臀微颤',
}
_PLAYER_ZONE_TOUCH_PATTERNS = {
    'oral': re.compile(
        r'亲吻|深吻|热吻|轻吻|吻她|吻住|亲她|亲嘴|堵住[^\n。！？]{0,4}嘴|唇舌|舌尖|含住|舔|吮|口交|深喉|用嘴|'
        r'(?:抚|碰|捏|摩挲|擦过|咬)[^\n。！？]{0,5}(?:唇|嘴唇|嘴角|下唇|唇瓣)'
    ),
    'hand': re.compile(
        r'纤手|玉手|手腕|腕骨|指尖|指节|指缝|掌心|手背|十指相扣|牵手|手交|套弄|撸|用手帮|'
        r'(?:握住|拉住|扣住|捏住|牵住|吻|舔|揉|摩挲|轻抚|蹭)[^\n。！？]{0,5}(?:她的手|她手|那只手|手心|手指|小手)'
    ),
    'chest': re.compile(
        r'双乳|乳房|奶子|大奶|乳头|奶头|乳尖|乳晕|乳沟|胸线|胸乳|酥胸|36D|乳交|胸推|揉胸|摸胸|捏奶|抓奶|'
        r'(?:揉|捏|摸|抓|掐|托|捧|贴|蹭|吻|舔|吮|咬|埋进|解开|撩开|拉开|滑落)[^\n。！？]{0,6}(?:胸|胸部|胸口|胸前|锁骨|领口|内衣|文胸|胸罩|肩带)'
    ),
    'foot': re.compile(
        r'玉足|美足|足弓|足心|脚心|脚背|脚踝|脚趾|足尖|脚尖|袜尖|黑丝|白丝|丝袜|高跟鞋|足交|脱鞋|用脚|'
        r'(?:揉|捏|握|吻|舔|吮|抚|蹭|勾|踩|摩挲|按)[^\n。！？]{0,5}(?:脚|足|踝|小腿|鞋)'
    ),
    'core': re.compile(
        r'小穴|花穴|嫩逼|骚逼|穴口|穴肉|阴蒂|阴唇|腿心|腿根|大腿内侧|私处|股间|裙底|底裤|内裤|素股|指奸|抽插|顶进|插进|挺入|操|肏|'
        r'(?:探进|伸进|摸|揉|蹭|抵住|隔衣按|隔着布料)[^\n。！？]{0,6}(?:下身|腿间|腿根|裙下|深处|底裤|内裤)'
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
    'DS_11', 'SHAME_15', 'SHAME_16', 'SHAME_17', 'SHAME_18',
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


def compile_relationships(root, cast, references=()):
    """Losslessly compile scoped relationship facts, secret boundaries, beliefs, and address forms."""
    root = Path(root)
    reg = RelationshipRegistry(root)
    rows = reg.verify_view()[1:]
    data = reg.data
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
    for person in participants:
        secrets = [
            fact['text'] for fact in data['facts'].values()
            if isinstance(fact['known_by'], list) and person in fact['known_by']
        ]
        if secrets:
            known_by[person] = secrets

    unknown_by_present = [p for p in participants if p not in known_by]

    beliefs = {}
    for person in participants:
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
    if known_only:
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


def compile_relationships_delta(root, cast, new_refs):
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


def compile_event_catalog(root, active_groups=None, live_mode=False):
    """Strip internal numeric calculation parameters; emit only valid tag whitelist & patterns."""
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
            if live_mode and item.get('id') in _LIVE_FORBIDDEN_HOST_IDS:
                continue
            tag = item.get('tag', '')
            pattern = item.get('pattern')
            tags.append(f'{tag} (正则:{pattern})' if pattern else tag)
        catalog[group] = tags
    return _sc_cache_set(key, catalog)


def _parse_vigilance_state(memory_text):
    pos_match = re.search(r'^徐承邺位置：([^\n]+)', memory_text or '', re.M)
    position = pos_match.group(1).strip() if pos_match else '外地'
    max_vig = 0
    max_disc = 0
    max_prob = 0
    details = []
    high_risk = []
    targets = {}
    for m in re.finditer(
        r'^徐承邺_([^\n：:]+)[：:]\s*警惕\s*(\d+)\s*\|\s*发现\s*(\d+)(?:\s*\|\s*发现几率\s*(\d+))?(?:\s*\|\s*动因[：:]\s*([^\n|]+))?',
        memory_text or '', re.M,
    ):
        who = m.group(1).strip()
        v, d = int(m.group(2)), int(m.group(3))
        p = int(m.group(4)) if m.group(4) is not None else 0
        reason = (m.group(5) or '').strip()[:48]
        max_vig = max(max_vig, v)
        max_disc = max(max_disc, d)
        max_prob = max(max_prob, p)
        targets[who] = {'vigilance': v, 'discovery': d, 'prob': p, 'reason': reason}
        if v >= 20 or d > 0:
            r_part = f'/{reason}' if reason else ''
            details.append(f'{who}(警惕{v}/发现{d}{r_part})')
        if p >= 70:
            high_risk.append(f'{who}(发现几率高危)')
    return {
        'position': position,
        'max_vigilance': max_vig,
        'max_discovery': max_disc,
        'max_prob': max_prob,
        'hot': details,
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
    vig = _parse_vigilance_state(memory_text)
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
    """Scene-level gating for narrative.intimate in Zone 1 (activates smoothly once arousal/intimacy ramps up,
    while calm daily scenes rely on the enriched always-on narrative.sensory)."""
    if bool(((state or {}).get('intimate') or {}).get('scene_active')):
        return True
    cast = (state or {}).get('cast', [])
    if not cast:
        return False
    panel_map = _parse_panel_map((state or {}).get('panels', []))
    actor_buffs_z1, _, _, _ = _extract_state_buffs_v3(state)
    for name in cast:
        stats = panel_map.get(name, {})
        des_m = re.match(r'-?\d+', str(stats.get('欲望', '0')))
        dep_m = re.match(r'-?\d+', str(stats.get('堕落', '0')))
        shame_m = re.match(r'-?\d+', str(stats.get('羞耻', '100')))
        des = int(des_m.group(0)) if des_m else 0
        dep = int(dep_m.group(0)) if dep_m else 0
        shame = int(shame_m.group(0)) if shame_m else 100
        if des >= 35 or dep >= 10 or shame <= 85:
            return True
        if any(
            isinstance(b, dict) and ('体液锁定' in str(b.get('name', '')) or b.get('domain') == 'physiology')
            for b in (actor_buffs_z1.get(name) or [])
        ):
            return True
    return False


def _needs_intimate_turn(text='', selected=None, operation_context=None, state=None):
    """Transient per-turn check for loading narrative.intimate in Zone 2 delta without touching Zone 1."""
    if bool(((state or {}).get('intimate') or {}).get('scene_active')):
        return True
    sel_text = selected.get('text', '') if isinstance(selected, dict) else ''
    op_blobs = []

    def _inspect_op_detail(det):
        if not isinstance(det, dict):
            return False
        kind = det.get('kind')
        if kind in ('inspect_deployed', 'keepsake_action'):
            return True
        if kind == 'batch_item_actions':
            for sub in (det.get('items') or ()):
                if _inspect_op_detail(sub):
                    return True
            return False
        if kind in ('use_item', 'transfer_item'):
            if det.get('is_intimate_gift'):
                return True
            it = det.get('item') or {}
            if it.get('has_buff') or str(it.get('system_effect', '')).startswith('buff:'):
                return True
            op_blobs.append(
                f"{it.get('name', '')} {it.get('desc', '')} {it.get('effect', '')} {it.get('system_effect', '')}"
            )
        return False

    if isinstance(operation_context, dict):
        if _inspect_op_detail(operation_context.get('detail')):
            return True
    return bool(_INTIMATE_TURN_RE.search((text or '') + '\n' + (sel_text or '') + '\n' + '\n'.join(op_blobs)))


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
            pinfo.get('pregnancy_stage') in ('latent', 'confirmed')
            or int(pinfo.get('latent_days_left') or 0) > 0
            or int(pinfo.get('creampie_count') or 0) > 0
        ):
            return True
    if re.search(r'怀孕\s+True|内射\s+[1-9]\d*次|持续_体液锁定|着床潜伏', (memory_text or '') + '\n' + panel_text):
        return True
    if re.search(r'内射|外射|精液|怀孕|受孕|危险期|体液锁定|早孕|孕吐|验孕|试纸', extra_text or ''):
        return True
    return False


def compile_knowledge_rules(root, state, memory_text='', extra_text='', mode='foreground',
                            *, protagonist_style='faithful', protocol_mode='dual_stream_v2'):
    """Compile slimmed, state-gated knowledge rules from authoritative JSON sources."""
    root = Path(root)
    vig_active = _needs_vigilance_rules(state, memory_text)
    intimate_active = _needs_intimate_zone1(state, memory_text)
    preg_active = _needs_pregnancy_rules(state, memory_text, extra_text)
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
                blocks.append({
                    'key': key,
                    'body': _strip_kb_noise(
                        entry['content'],
                        mode='foreground',
                        protagonist_style=protagonist_style,
                        protocol_mode=protocol_mode,
                    ),
                })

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
_SPINE_BLOCK_RE = re.compile(
    r'【三阶亲密心理脊梁】\s*\n((?:\[阶段[123]:[^\]]+\][^\n]*(?:\n|$))+)',
    re.M,
)
_SPINE_STAGE_LINE_RE = re.compile(r'^\[阶段([123]):[^\]]+\]\s*(.+)$')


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
                if not is_recent:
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


def compute_zone1_persona_flags(state, memory_text=''):
    """Compute coarse session-freezable persona stage buckets and unlocked secret keys for Zone 1."""
    panel_map = _parse_panel_map((state or {}).get('panels', []))
    mind_map = (state or {}).get('npc_mind') if isinstance((state or {}).get('npc_mind'), dict) else {}
    intl = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    intl_active = bool(intl.get('scene_active'))
    wet_map = intl.get('wetness') if isinstance(intl.get('wetness'), dict) else {}
    cast = (state or {}).get('cast', [])
    char_stage = {}
    for name in cast:
        if name not in PEOPLE:
            continue
        stats = panel_map.get(name, {})
        shame_m = re.match(r'-?\d+', str(stats.get('羞耻', '100')))
        dep_m = re.match(r'-?\d+', str(stats.get('堕落', '0')))
        aff_m = re.match(r'-?\d+', str(stats.get('好感', '0')))
        des_m = re.match(r'-?\d+', str(stats.get('欲望', '0')))
        shame = int(shame_m.group(0)) if shame_m else 100
        dep = int(dep_m.group(0)) if dep_m else 0
        aff = int(aff_m.group(0)) if aff_m else 0
        desire = int(des_m.group(0)) if des_m else 0
        pas_m = re.search(r'(\d+)', str(stats.get('被动', '0')))
        pas_lv = int(pas_m.group(1)) if pas_m else 0
        wet = int(wet_map.get(name, 0) or 0)
        resentment = int(((mind_map.get(name) or {}).get('resentment') or 0))
        coy_floor = max(20, ic.COY_AFF_FLOORS.get(name, 65) - (5 if pas_lv >= 3 else 0))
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
        if dep >= 35 or shame < 45:
            char_stage[name] = 'stage3'
        elif (
            (shame >= 75 and dep < 15 and not coy_unlock)
            or (shame >= 70 and dep < 15 and resentment >= 30)
            or (shame >= 70 and dep < 15 and desire < 30 and aff < coy_floor)
        ):
            char_stage[name] = 'stage1'
        else:
            char_stage[name] = 'stage2'
    mech = (state or {}).get('mechanics') if isinstance((state or {}).get('mechanics'), dict) else {}
    raw_unlocked = list(mech.get('secrets_unlocked') or ())
    if not raw_unlocked and isinstance((state or {}).get('secrets_unlocked'), (list, tuple)):
        raw_unlocked = list(state.get('secrets_unlocked') or ())
    intel_consumed = ((state or {}).get('intel') or {}).get('consumed') if isinstance((state or {}).get('intel'), dict) else ()
    if 'INTEL-002' in (intel_consumed or ()) and 'INTEL-002' not in raw_unlocked:
        raw_unlocked.append('INTEL-002')
    unlocked = sorted({str(x).strip() for x in raw_unlocked if str(x).strip()})
    return {'char_stage': char_stage, 'unlocked_secrets': unlocked}


def _extract_character_stage_spine(root, name, stage_bucket):
    """Extract only the single-line active psychological spine for a heroine's stage (for Zone 2 mid-session upgrade patches)."""
    if stage_bucket not in ('stage1', 'stage2', 'stage3') or name not in PEOPLE:
        return ''
    entries = _load_kb_entries(root, '角色类')
    found = [e.get('content', '') for e in entries if '※索引key※ char.' + name in e.get('content', '')]
    if len(found) != 1:
        return ''
    m = _SPINE_BLOCK_RE.search(found[0])
    if not m:
        return ''
    target_num = stage_bucket[-1]
    for ln in (x.strip() for x in m.group(1).splitlines() if x.strip()):
        sm = _SPINE_STAGE_LINE_RE.match(ln)
        if sm and sm.group(1) == target_num:
            return sm.group(2).strip()
    return ''


def _filter_character_body_for_scene(root, name, body, *, stage_bucket=None, unlocked_secrets=()):
    """Deterministically desensitize locked secret branches and slice psychological spine to active stage."""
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

    if stage_bucket in ('stage1', 'stage2', 'stage3'):
        target_num = stage_bucket[-1]

        def _slice_spine(match):
            lines = [ln.strip() for ln in match.group(1).splitlines() if ln.strip()]
            picked = ''
            for ln in lines:
                sm = _SPINE_STAGE_LINE_RE.match(ln)
                if sm and sm.group(1) == target_num:
                    picked = sm.group(2).strip()
                    break
            if not picked:
                return match.group(0)
            return f'【仅私密亲密边界】{picked}\n'

        text = _SPINE_BLOCK_RE.sub(_slice_spine, text)

    return _clean_text(text)


def compile_characters(root, cast, references=(), *, include_host=True,
                       stage_filter=None, unlocked_secrets=None):
    """Compile character profiles; when stage_filter/unlocked_secrets are given, slice spine & desensitize secrets."""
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
    '沈知韫': ('好感',),
    '徐念薇': ('好感',),
    '苏婉青': ('好感',),
}


def _parse_panel_map(panels):
    panel_map = {}
    for line in panels or ():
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
        return '继承者视野(沈知韫承认你已具备同桌执棋资格，愿在关键局势上互通战略级情报，但依然保持顶级操盘手的独立主见与暗中较劲)'
    if biz >= lev_min:
        return '成为变量(徐承邺视宿主为威胁；可动用商业杠杆)'
    if biz >= 30:
        return '被看见(沈知韫主动讨论非机密决策；苏婉青不再刻意隐瞒承邺动向)'
    if biz >= 10:
        return '商业入门(沈知韫商业对话不再视宿主为外行)'
    return '商业外行(初阶观察阶段)'


def compile_breakout_hint(memory_text):
    """Return a concise gated breakout hint ONLY when a counter hits threshold and is not cooling down."""
    if not memory_text:
        return None
    counters = rr._counters(memory_text)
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
    return {
        'triggered_reasons': triggered,
        'allowed_accidents': [
            '家人来电或工作消息切入',
            '突发日常家务/送物打断',
            '门铃或宅内动静带来的短暂停顿',
            '随身小物件移位/光线角度变化等轻量生活插曲',
            '天气/灯光/设备突发变化',
            '时间节点或行程提醒',
        ],
        'rule': '当前节奏已达到自然破局窗口：可在不违背玩家本轮意图与宿主主权的前提下，顺势引入1个克制的日常意外或外部切入打破停滞；严禁强行狗血、严禁擅自推进越界或凭空制造无依据目击。',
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


def _heroine_affection_desc(name, aff):
    if name == '沈知韫':
        if aff >= 95:
            return '卸下对外冷漠伪装，对你倾注极深的私密偏爱与掌控式独占，但骨子里仍是杀伐果断的徐氏执棋人——公事与家族局势上绝不示弱依附，爱得越深越习惯以女王姿态拿捏节奏、反将一军'
        if aff >= 88:
            return '严苛保护壳已裂开大半，私下流露隐秘偏护与怕你抽身的控制欲；台面仍端着顶级掌权者的定力与冷幽默，遇你试探或插手公事常嘴硬反制、以退为进，绝不轻言退让'
        if aff >= 80:
            return '表面仍端着严苛冷艳的长辈保护壳与克制威严，实则底层对你天然偏护信任、日常容错率极高且暗藏怕你独立抽身的控制欲；独处疲惫卸防时易漏熟女反差与默许试探，不变成苦情倒苦水'
        if aff >= 70:
            return '台面冷淡严苛、习惯以懂事分寸施压，心底却暗护着你、日常容错率高，偶有冒失多半冷声轻斥却不真发火'
        if aff >= 55:
            return '对你表面严苛疏离、公事公办地过问作息，长辈保护壳与底线分明'
        if aff >= 40:
            return '对你冷淡克制、刻意保持距离，谈话多停在敲打与规矩面上'
        return '对你极度冷峻疏离、心存戒备，言行满是上位者威严与距离'
    if name == '徐念薇':
        if aff >= 90:
            return '卸下独立疏离的硬壳，对你极度坦诚且带着不肯明说的执拗偏爱'
        if aff >= 78:
            return '对你产生明显依赖与偏心，清冷外壳下藏着怕被敷衍的敏感与占有欲'
        if aff >= 65:
            return '私下已把你当同病相怜的自己人，虽仍冷面克制，真有事会暗中替你预警或留门'
        if aff >= 50:
            return '嘴上仍维持疏离锋芒、暗中审视你是否还在装睡，但戒心已松，嫌弃之余会顺手照料细节'
        if aff >= 35:
            return '对你维持礼貌疏离、安静旁观，暗中隐约察觉你的懦弱并不简单'
        return '对你表面冷淡疏离、沉默旁观，偶一句冷话直戳要害却不愿多掺和'
    if name == '苏婉青':
        if aff >= 86:
            return '彻底看清退路并向你倾斜，甘愿站在你这边暗中替你周全、做你最贴心的活棋'
        if aff >= 78:
            return '对你心生强烈眷恋并看清你深不可测，只在名分与处境上留着最后一层清醒迟疑'
        if aff >= 65:
            return '对你颇为亲近依赖，柔顺试探里渐渐卸下大房少奶奶拘谨、暗动另寻出路之心'
        if aff >= 50:
            return '对你已熟稔不少、娇柔里带清醒权衡，独处时会悄悄希望你多坐一会儿'
        if aff >= 35:
            return '对你礼貌温和中带着隐忍克制与察言观色，初时只当同情边缘小叔子'
        return '对你客气周全却藏着明显拘谨与清醒防备，言谈事事留后路'
    return '态度平和自然'


def _heroine_shame_desc(shame, name=''):
    if shame >= 90:
        return '礼法与体面防线完好，任何越矩试探都会立刻触及她的自持与警觉'
    if shame >= 75:
        return '体面防线仍在，但近距试探时偶会出现一瞬迟疑或耳根发烫'
    if shame >= 55:
        return '端庄外壳已现松动，嘴硬掩饰与心虚破绽并存'
    if shame >= 35:
        return '私密羞赧防线大幅瓦解，亲密接触时理智克制与本能顺从剧烈拉扯（公事判断与日常人格底色不受削弱）'
    return '亲密维度羞耻防线大半溃散，仅限私密独处压迫时极易失守（公事手腕与日常独立判断不受削弱）'


def _heroine_depravity_desc(dep, name=''):
    if dep >= 60:
        if name == '沈知韫':
            return '私密维度深陷沉沦与掌控式独占，仅在卧房独处显露熟女失守反差；切回公事与外局仍手腕铁血、绝不沦为依附者'
        if name == '苏婉青':
            return '私密维度沉溺贪欢、主动黏缠，但内里仍保清醒权衡与察言观色，绝不退化成失去判断力的盲从附庸'
        if name == '徐念薇':
            return '私密维度渗出带刺偏执与嘴硬占有欲，即便失守仍不肯轻言讨好认输，日常清冷独立棱角不减'
        return '私密维度深陷沉沦与独占欲，仅作用于亲密互动，不削弱角色固有性格棱角'
    if dep >= 30:
        if name == '沈知韫':
            return '亲密场下已生较深身体记忆与隐秘失守惯性，但日常与公事台面仍死守掌舵人威仪'
        if name == '苏婉青':
            return '亲密场下身体已难压住迎合惯性，同时仍清醒权衡筹码与自身退路'
        if name == '徐念薇':
            return '私密接触时理智已难压住颤栗惯性，嘴上却依旧清冷带刺、拒绝被驯服'
        return '亲密维度已有较深身体记忆惯性，但不外溢为日常降智或盲从'
    if dep >= 10:
        return '亲密试探时已有轻微沉沦惯性，身体偶会先于理智放软'
    return ''


def _heroine_passive_desc(lv_num, *, remote=False, char_name='', control=None, dep=0, privacy='open_public'):
    if lv_num <= 0:
        return ''
    if lv_num == 1:
        if remote:
            return ''
        if char_name == '沈知韫':
            return '洞察之瞳生效(她城府极深难以一眼看透全貌，但你仍能精准捕捉她极细微的呼吸停顿、足弓绷紧与言不由衷破绽)'
        return '洞察之瞳生效(你极易捕捉她眼神躲闪、呼吸停顿与言不由衷的微妙破绽)'
    if lv_num == 2:
        eye = '；你亦能捕捉她细微的心虚破绽' if not remote else ''
        return f'认知欺诈滤镜生效(仅在近距试探与私密互动中，她潜意识会优先替你的反常靠近找合理解释，不影响她对商战公事的清醒判断{eye})'
    if lv_num == 3:
        eye = '；你亦能敏锐捕捉她的心虚与防线裂口' if not remote else ''
        return (
            '心防瓦解Lv.3生效(承袭Lv.2认知欺诈并触发天平撬动与嘴硬身软质变：仅作用于近距亲密与敏感处轻触，'
            '即便口头轻斥或强装端庄，身躯也会泛热发软、不躲反迎，且你在心理博弈中更易撬动主导权；'
            f'严禁外溢削弱其在商战、公事或日常立场中的智谋与独立人格{eye})'
        )
    eye4 = '与洞察之瞳细微破绽捕捉' if not remote else ''
    raw_c = save_store.DEFAULT_HEROINE_CONTROL.get(char_name, -30) if control is None else int(control)
    dom_ready = (privacy == 'locked_private') and (raw_c >= 15 or int(dep or 0) >= 30)
    if dom_ready:
        return (
            f'深渊支配Lv.4生效(承袭Lv.2认知欺诈、Lv.3天平撬动与嘴硬身软{eye4}，且私密主导权已就绪：'
            '当前独处私密场下，她对你下达的姿态、着装调整与亲密配合指令会压下矜持低声顺从、红着耳根照做；'
            '切回商战、家族博弈或公开场合仍保持铁腕独立人格)'
        )
    return (
        f'深渊支配Lv.4生效(承袭Lv.2认知欺诈、Lv.3天平撬动与嘴硬身软{eye4}；'
        '当前尚未在独处私密场彻底压过她的主导权，直接发号施令仍会遭遇她的自尊反制与危险拉锯，须先借商战筹码、把柄或私密破防扳转天平)'
    )


def _heroine_power_balance_cue(name, eff_ctrl, privacy='open_public'):
    """Character-specific acting cue for bidirectional Power Balance (Control -100..+100)."""
    is_pub = privacy in ('open_public', 'semi_open')
    if -20 <= eff_ctrl <= 20:
        if name == '沈知韫':
            return '【权力天平·危险拉锯】母子与棋手身份势均力敌，她暗惊你已不再好拿捏，试探与反试探间谁也不肯先低头'
        if name == '苏婉青':
            return '【权力天平·危险拉锯】她的娇柔试探与你的反制势均力敌，眼神暗递间既心动又在衡量底牌'
        if name == '徐念薇':
            return '【权力天平·危险拉锯】清冷锋芒与你的近身压迫针锋相对，嘴上不饶人却谁都退不得半步'
        return '【权力天平·危险拉锯】双方主导权势均力敌，心理博弈张力拉满'
    if eff_ctrl < -20:
        if name == '沈知韫':
            return '【权力天平·她占上位】她仍以掌权长辈之姿从容拿捏分寸，遇冒进会反过来按住你的节奏冷笑审视'
        if name == '苏婉青':
            return '【权力天平·她略占主导】她游刃有余地用温柔礼数与留白拿捏距离，把主动权悄然握在手里'
        if name == '徐念薇':
            return '【权力天平·她占主导】她以冷静审视居高临下戳破你的小动作，绝不轻易顺着你的步调走'
        return '【权力天平·她占主导】她稳握场面节奏，遇试探会从容反制'
    if is_pub:
        return '【权力天平·私下你占上风（公开仍端体面）】她私下已被你扳转节奏，但公事或公开场合仍强撑独立威仪与体面外壳'
    if name == '沈知韫':
        return '【权力天平·私密你反客为主】独处时她掌权者的防线已被你压过一头，强撑冷艳却不得不顺着你的呼吸与节奏失守'
    if name == '苏婉青':
        return '【权力天平·你主导节奏】她看清你深不可测后甘愿贴近迎合，娇软黏缠中仍透着清醒的试探与依赖'
    if name == '徐念薇':
        return '【权力天平·你占上风】她虽被你的步步紧逼压得耳热退让，眼神却仍带着不肯服输的倔强偏执'
    return '【权力天平·你主导节奏】你在私密博弈中占据上风，能够拿捏当下互动节奏'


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

    notes = []
    host = panel_map.get('系统宿主', {})
    if host:
        st = int(re.match(r'-?\d+', host.get('体力', '100')).group(0)) if re.match(r'-?\d+', host.get('体力', '100')) else 100
        st_desc = '精力偏低(注意耗神)' if st < 20 else ('精力尚可' if st < 55 else '精力充沛')
        biz = int(re.match(r'-?\d+', host.get('商业嗅觉', '0')).group(0)) if re.match(r'-?\d+', host.get('商业嗅觉', '0')) else 0
        charm = int(re.match(r'-?\d+', host.get('魅力', '70')).group(0)) if re.match(r'-?\d+', host.get('魅力', '70')) else 70
        ctier = ic.charm_tier_info(charm)
        if charm >= 75 and ctier.get('brief'):
            charm_part = f'，个人气场：{ctier["name"]}（{ctier["brief"]}）'
        elif charm < 68:
            charm_part = f'，个人气场：{ctier["name"]}（气场略显局促受挫，初次压场易遭反问）'
        else:
            charm_part = ''
        h_skills_host_sc = set(mech.get('host_skills') or [])
        for sk_it in ((state or {}).get('host_skills') or []):
            if isinstance(sk_it, dict) and sk_it.get('unlocked') and sk_it.get('id'):
                h_skills_host_sc.add(str(sk_it['id']))
            elif isinstance(sk_it, str) and sk_it:
                h_skills_host_sc.add(sk_it)
        has_lev_plus_sc = bool({'biz_mastery', 'biz_leverage_plus'} & h_skills_host_sc)
        extra_skill_tags = []
        if 'social_insight' in h_skills_host_sc:
            extra_skill_tags.append('局势斡旋(极擅借家事与体面借口掌控场面：玩家出言周旋时可顺理成章支开旁人创造独处，试探或送礼遇冷亦可顺水推舟圆场不冷场)')
        if 'stealth_cover' in h_skills_host_sc:
            extra_skill_tags.append('暗线风声掩护(善隐行迹控声消痕：隔墙/半私密/同席暗触遭遇脚步或旁人回眸时，可从容借位遮掩化险为夷、维持偷欢暗流而不中断暴露)')
        if 'vitality_pacing' in h_skills_host_sc:
            extra_skill_tags.append('气息调息回神极快')
        skill_clause = f'（特质：{"；".join(extra_skill_tags)}）' if extra_skill_tags else ''
        hp = intl.get('host_phys') if isinstance(intl.get('host_phys'), dict) else {}
        h_des = int(hp.get('desire', 0) or 0)
        h_climax = int(hp.get('climax', 0) or 0)
        h_ref = int(hp.get('refractory', 0) or 0)
        h_vig = int(hp.get('vigor', 100) if hp.get('vigor') is not None else 100)
        h_edge = int(hp.get('edging_streak', 0) or 0)
        phys_parts = []
        if h_climax >= 100:
            phys_parts.append('宿主射精临界已满(一触即发，严禁代打擅自射精，须在段末交由玩家自主选择顺势释放或咬牙强忍)')
        elif h_climax >= 80:
            if h_edge >= 3:
                phys_parts.append(f'宿主极限控场(临射边缘已连蓄{h_edge}轮，侵略张力极强且耐力承压，严禁代打擅自射精)')
            else:
                edge_tag = f'，已连蓄{h_edge}轮' if h_edge >= 2 else ''
                phys_parts.append(f'宿主临射边缘(小腹发紧克制控场{edge_tag}，严禁代打擅自射精)')
        elif h_climax >= 40:
            phys_parts.append('宿主快感明显攀升(刺激累积中)')
        elif h_des >= 60:
            phys_parts.append('宿主欲火灼烫(呼吸沉热、侵略感抬升)')
        elif h_des >= 30:
            phys_parts.append('宿主情欲渐起')
        if h_ref > 0:
            phys_parts.append('宿主处于射后不应期(敏锐略缓、宜温存缓冲)')
        if intl.get('scene_active') or h_vig < 80:
            if h_vig < 15:
                phys_parts.append('亲密耐力见底(已失护底托举，体能透支动作略沉，宜稍作缓冲或温存收束)')
            elif h_vig < 25:
                phys_parts.append('亲密耐力逼近断崖(再释放或强推极易失护底，宜留力缓冲)')
            elif h_vig < 45:
                phys_parts.append('亲密耐力偏低(体能消耗明显)')
            else:
                phys_parts.append('亲密耐力充沛(护航中，日间体力锁底不中断)')
        phys_clause = ('；' + '；'.join(phys_parts)) if phys_parts else ''
        extra = f'，积分{host.get("积分", "0")}，经验值{host.get("经验值", "0")}' if include_points else ''
        biz_base = _biz_sense_desc(biz, has_leverage_plus=has_lev_plus_sc)
        biz_note = f'{biz_base}·深局棋手' if biz >= 80 else biz_base
        notes.append(f'宿主状态：{st_desc}{charm_part}，商战眼界[{biz_note}]{skill_clause}{extra}{phys_clause}。')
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
                f"{b['name']}[{save_store.BUFF_DOMAIN_LABELS.get(b.get('domain', ''), '法则')}](剩{b['turns']}轮：{_strip_buff_math_jargon(b.get('effect', '')) or b.get('effect', '')})"
                for b in host_buffs[:4]
            ]
            notes.append('宿主当前生效持续法则：' + '；'.join(hb_bits) + '（自然体现在行动底气与外线进展中，严禁口播回合数或机制词）。')
        # 商业嗅觉 60 / 80 / 100 阶前台剧情权力特权（仅达标时动态入包，不占低阶与 Zone 0 预算）
        priv_host_sc = str((intl or {}).get('privacy') or 'open_public')
        cast_host_sc = list((state or {}).get('cast') or [])
        biz_priv_parts = []
        if biz >= 60 and priv_host_sc in ('open_public', 'semi_open', 'thin_wall'):
            biz_priv_parts.append('【60阶清场调度权】宿主在半公开/公开场所可以商业密谈、临时清场、锁门拒访或包厢静谈为由自然屏退闲人，顺势将现场转为二人私密独处空间')
        if biz >= 80 and any(h in cast_host_sc for h in ('沈知韫', '苏婉青', '徐念薇')):
            biz_priv_parts.append('【80阶资本上位者气场】宿主在商战或权力语境下展露锋芒时，女强人沈知韫会因亲生子亮出的筹码生出棋逢对手的暗惊与隐秘压迫感（仅在私密试探时化作反客为主的失守张力，公事台面绝不降智示弱）；苏婉青愈发清醒地评估宿主筹码；徐承邺暗生忌惮')
        if biz >= 100:
            biz_priv_parts.append('【100阶继承者令箭】宿主已具与掌舵人平起平坐的资本筹码与话事威压：沈知韫视你为唯一可同桌对弈的继承者（公事仍手腕铁血、各有后手绝不退成附庸，仅私密独处时容你反客为主）；苏婉青出于清醒权衡将你视为最优同盟与退路；徐念薇即便面对你的权势仍守住独立清冷自尊、绝不沦为顺从挂件')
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
    cur_loc_brief = str((state or {}).get('location') or '')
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
        zb_bits = [
            f"{z['name']}[{save_store.BUFF_DOMAIN_LABELS.get(z.get('domain', ''), '环境')}](剩{z['turns']}轮：{_strip_buff_math_jargon(z.get('effect', '')) or z.get('effect', '')})"
            for z in active_zones_here[:3]
        ]
        notes.append('当前房间生效环境法则：' + '；'.join(zb_bits) + '（仅笼罩当前房间，可自然体现空间隔绝/氛围变化，严禁口播回合数或机制词）。')
    if just_expired_buffs:
        cast_set_exp = set((state or {}).get('cast') or ())
        rel_exp = [
            eb for eb in just_expired_buffs
            if eb.get('scope') in ('host', 'zone') or eb.get('target') in cast_set_exp
        ][:4]
        if rel_exp:
            exp_bits = [
                f"{(eb.get('target') or '现场')}的「{eb['name']}」({_strip_buff_math_jargon(eb.get('effect', '')) or '效果'})"
                for eb in rel_exp
            ]
            notes.append('【本轮刚刚消退的状态（仅一次性过渡提示）】：' + '、'.join(exp_bits) + ' 已于上刻彻底散去，严禁继续按仍在生效状态书写，可自然承接余韵消退或声色/防线回归常态的转折。')

    def _int_stat(raw_val, default=0):
        m = re.match(r'-?\d+', str(raw_val or ''))
        return int(m.group(0)) if m else default

    su_unlocked = bool(mech.get('su_affection_85_unlocked'))
    dep_caps = mech.get('depravity_unlocked_caps') if isinstance(mech.get('depravity_unlocked_caps'), dict) else {}
    attire_map = intl.get('attire') if isinstance(intl.get('attire'), dict) else {}
    traces_map = intl.get('traces') if isinstance(intl.get('traces'), dict) else {}
    sess_orgasms = intl.get('session_orgasms') if isinstance(intl.get('session_orgasms'), dict) else {}
    cast = (state or {}).get('cast', [])
    location = (state or {}).get('location', '')
    priv_now = str(intl.get('privacy') or 'open_public')
    public_crowded = (priv_now == 'open_public') and (len(cast) >= 2 or '徐承邺' in cast)
    stealth_flags_sc = ic.collect_stealth_buff_flags(
        state, actor_buffs_map=buff_map, active_cast=cast,
        location=cur_loc_brief, sub_location=cur_sub_brief,
    )

    def _heroine_tension_directive(name, tension_prof, last_shift_kind='', blindspot_lv=0):
        """Translate dual-axis SES/SIS tension & dark-box resentment into concise character-faithful acting cues."""
        res = int((tension_prof or {}).get('resentment') or 0)
        quad = str((tension_prof or {}).get('quadrant') or 'neutral')
        if res >= 50:
            return '【真实裂痕·严正冷淡】近期粗暴越界或失信已伤及底线，明确抗拒亲近与敷衍哄骗，禁演成嘴硬心软，须见实质道歉与退让方能缓和'
        if res >= 30:
            return '【真实裂痕·委屈戒备】因先前越界或压迫仍存真实委屈与戒心，防备收紧且拒走半推半就，须先展现尊重与诚意方渐冰释'
        if quad == 'coy_tension' or last_shift_kind == 'coy_fluster':
            if public_crowded:
                if blindspot_lv >= 1:
                    return '【盲区掩护·同席暗涌】虽身处多人公开场合，但有视线/认知盲区遮掩旁人目光，适合桌下/死角隐秘拉扯，她表面强装镇定应答却耳热发颤'
                return '【公开顾忌·压抑局促】心底虽有隐秘软意，但此刻身处多人公开场合顾忌旁人视线，遇明显肢体越界必先抽身挡驾，绝不可当众顺水迎合'
            if name == '沈知韫':
                return '【表里拉扯】嘴上端着长辈体面低声轻斥或借正事岔开，耳尖泛红、呼吸发软却未真推开，显出默许试探的隐秘偏心'
            if name == '苏婉青':
                return '【表里拉扯】台面仍挂得体礼数与浅笑周旋，指尖微颤、声息放缓却顺水留人，藏不住心防松动与暗中迎合'
            if name == '徐念薇':
                return '【表里拉扯】嘴硬嫌弃或拿兄妹规矩轻哼挡驾，耳根透热、眼神躲闪却不肯挪开半步，透出别扭依赖与隐秘心动'
            return '【表里拉扯】台面矜持轻拒，肢体与呼吸却悄然发软未真抽离，显出口是心非的暗涌拉扯'
        if quad == 'true_reject':
            return '【真实防线·明确拒越】当前好感与情潮均未到位且羞耻防线严密，遇明显亲密或试探越界须按人设冷静抽身、明确推拒，禁演成欲拒还迎或顺水推舟'
        if quad == 'yielding':
            if public_crowded:
                return '【暗许克制·顾忌旁人】内心对主角已高度接纳松动，但此刻多人同场须先维持体面与克制，仅可在暗处流露默许与偏爱信号'
            if name == '沈知韫':
                return '【防线松动·女王私密反差】私密独处下抵触消退，容你贴近甚至反客为主拿捏节奏，但语态仍带成熟冷幽默与上位者余威；切回公事或家族局势瞬间恢复铁腕清醒，绝不变成无助柔弱的依附者'
            if name == '苏婉青':
                return '【防线松动·清醒柔媚倒戈】娇柔迎合与黏缠中仍透着察言观色与清醒算计，顺势递话或借软语试探你的底牌与承诺，绝不丢掉双面情报员的机敏分寸'
            if name == '徐念薇':
                return '【防线松动·冷傲带刺偏心】内心接纳却绝不温顺讨好，嘴上仍清冷带刺、拒绝被施舍或代做决定，仅在细微停顿与私密失守处流露倔强依赖'
            return '【防线松动·私密迎合】私密情感抵触消退，但仍须紧扣角色固有性格与独立判断，绝不千人一面'
        return ''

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

        core_parts = [_heroine_affection_desc(name, aff), _heroine_shame_desc(shame, name)]
        dep_desc = _heroine_depravity_desc(dep, name)
        if dep_desc:
            core_parts.append(dep_desc)
        mind_slot = mind_map.get(name) or {}
        aff_trend = int(mind_slot.get('aff_delta_last') or 0)
        resentment = int(mind_slot.get('resentment') or 0)
        shift_kind = str(mind_slot.get('last_shift_kind') or '').strip()
        if shift_kind == 'coy_fluster':
            core_parts.append('刚经历嘴硬心软的近距试探，余热与窘迫交织未散')
        elif shift_kind == 'true_friction' or (not shift_kind and aff_trend < 0):
            if aff_trend <= -3:
                core_parts.append('刚因越界或摩擦心生芥蒂，态度明显收冷')
            else:
                core_parts.append('刚才略有不快，语气比平日收紧了些')
        elif aff_trend >= 3:
            core_parts.append('近来对你态度比先前明显松动热络了些')
        elif aff_trend >= 1:
            core_parts.append('近来对你态度比先前略微缓和了半分')

        char_buffs = buff_map.get(name, [])
        adr_slot = (intl.get('adrenaline_window') or {}).get(name) if isinstance(intl.get('adrenaline_window'), dict) else {}
        adr_turns = int((adr_slot or {}).get('turns') or 0)
        adr_src = str((adr_slot or {}).get('source') or '')
        pm_slot = (intl.get('public_mask') or {}).get(name) if isinstance(intl.get('public_mask'), dict) else {}
        pm_turns = int((pm_slot or {}).get('turns') or 0)
        ac_sh_val = max(0, min(100, int(((intl.get('acute_shame') or {}).get(name) or 0))))
        ag_slot = (intl.get('afterglow_window') or {}).get(name) if isinstance(intl.get('afterglow_window'), dict) else {}
        ag_turns_sc = max(0, int((ag_slot or {}).get('turns') or 0))
        ag_satiated_sc = bool(ag_turns_sc > 0 and (ag_slot or {}).get('fluid_relief_grace'))
        tipsy_t_sc = max(0, int(((intl.get('tipsy_turns') or {}).get(name) or 0)))
        wd_slot_sc = (intl.get('withdrawal_tracker') or {}).get(name) if isinstance(intl.get('withdrawal_tracker'), dict) else {}
        wd_turns_sc = max(0, int((wd_slot_sc or {}).get('turns') or 0))
        ctrl_map_sc = intl.get('control') if isinstance(intl.get('control'), dict) else {}
        ctrl_val = int(ctrl_map_sc.get(name, save_store.DEFAULT_HEROINE_CONTROL.get(name, -30)))
        phys_pre_sc = ((state or {}).get('physiology') or {}).get(name) or {}
        is_preg_sc = bool(stats.get('怀孕') == 'True' or phys_pre_sc.get('pregnancy_stage') == 'confirmed')
        cur_day_sc = int(((((state or {}).get('progression') or {}).get('runtime') or {}).get('clock') or {}).get('day') or 1)
        h_phase_sc = ''
        if not is_preg_sc:
            h_phase_sc = str(phys_pre_sc.get('hormone_phase') or '')
            if not h_phase_sc and hasattr(ic, 'determine_cycle_detail'):
                h_phase_sc = str(ic.determine_cycle_detail(name, cur_day_sc).get('hormone_phase') or '')
        tension_prof = {}
        if not remote:
            has_sens_sc = ic._sensual_buff_level(char_buffs, aroma_active=passive_aura_lv_map.get(name, 0)) >= 1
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
                withdrawal_active=(wd_turns_sc > 0),
                hormone_phase=h_phase_sc,
            )
            tension_dir = _heroine_tension_directive(
                name, tension_prof, shift_kind,
                blindspot_lv=int(stealth_flags_sc['blindspot_levels'].get(name, 0) or 0),
            )
            if tension_dir:
                core_parts.append(tension_dir)
            pb_cue = _heroine_power_balance_cue(name, tension_prof['effective_control'], privacy=priv_now)
            if pb_cue:
                core_parts.append(pb_cue)
            if adr_turns > 0:
                src_lbl = save_store.ADRENALINE_SOURCE_LABELS.get(adr_src, '高压余波')
                core_parts.append(f'【激发转移余波】刚经历{src_lbl}心跳与呼吸未平，此刻密闭独处或近距贴近极易将紧张错位放大为灼热悸动')
            if ac_sh_val >= 45:
                core_parts.append('【瞬时羞耻潮】此刻处境戳中强烈羞窘反差，耳根颈侧烧透绷紧，越觉难堪身体反倒越发敏感发烫')
            if ag_turns_sc > 0:
                if ag_satiated_sc:
                    core_parts.append('【绝顶余温·极敏期（饱足缓流）】刚被彻底满足、紧绷燥意已化作瘫软依恋的催产素余温，严禁再写欲求不满；温柔拥抚最易令其彻底卸防，若玩家主动继续触碰则仍可一触即溃滑入连潮')
                else:
                    core_parts.append('【绝顶余温·极敏期】催产素余韵未散：温柔拥抚最易令其彻底卸防依恋，若顺势继续触碰则会一触即溃滑入连潮')
            if tipsy_t_sc > 0:
                core_parts.append('【微醺松防】酒意令目光微漾、理智阀门松动半拍，言语试探更易吐露真话与暗藏软意')
            if 15 < npc_st < 35:
                core_parts.append('【疲惫卸甲】精气耗损令克制防线发软，此刻细致照料或轻柔贴近格外容易撬开心防')
            if wd_turns_sc > 0:
                core_parts.append('【撤离空虚回涌】先前被你悬在半空后骤然撤离的空虚感此刻反噬上头，她更易克制不住主动靠近试探或松口求索')
            if pm_turns > 0 and priv_now != 'locked_private':
                core_parts.append('【事后体面面具】方才/昨夜亲密失守后重回体面场合，她刻意端得比平时更冷淡规矩、回避直视，越装若无其事越易被暗喻或轻触戳破心虚')

        flags = []
        pas_desc = _heroine_passive_desc(lv_num, remote=remote, char_name=name, control=ctrl_val, dep=dep, privacy=priv_now)
        if pas_desc:
            flags.append(pas_desc)
        if (not remote) and lv_num >= 1:
            tr_raw = traces_map.get(name) if isinstance(traces_map.get(name), list) else []
            eye_cues = []
            if shift_kind == 'coy_fluster':
                eye_cues.append('心绪失守余波(语调与逻辑刚乱半拍，追问最易露馅)')
            if any(isinstance(t, dict) and str(t.get('kind') or '') in ('极敏余韵', '腿软潮红') for t in tr_raw):
                eye_cues.append('余韵未平(身体仍留紧绷酥麻惯性，故作镇定一戳就破)')
            if aff_trend >= 1 and resentment < 30 and not eye_cues:
                eye_cues.append('戒备微松(呼吸刚放软半分，顺势递话最易接纳)')
            if any(isinstance(t, dict) and t.get('kind') and not t.get('visible') for t in tr_raw):
                eye_cues.append('身藏隐性留痕/余韵(面对目光下意识心虚躲闪)')
            if not eye_cues:
                if shame >= 90 and dep < 10 and lv_num < 4:
                    eye_cues.append('防线表面完好(忌硬闯硬推，宜借言辞暧昧试探破冰)')
                elif shame > 70:
                    eye_cues.append('高羞耻破冰窗口(言辞试探可精准戳穿她嘴硬心虚的停顿)')
                elif shame < 55 and aff > 70:
                    eye_cues.append('矜持松动暗涌(身体与呼吸已比理智先一步诚实)')
            if eye_cues:
                flags.append('洞察之瞳实时捕捉：' + '；'.join(eye_cues[:2]))

        if char_buffs:
            b_parts = []
            for b in char_buffs:
                is_fl_b = (b.get('name') == '持续_体液锁定' or b.get('domain') == 'physiology')
                eff_txt = '绝顶余温暂缓中，暂不迫燥' if (is_fl_b and ag_satiated_sc) else (_strip_buff_math_jargon(b.get('effect', '')) or b.get('effect', ''))
                b_parts.append(f"{b['name']}[{save_store.BUFF_DOMAIN_LABELS.get(b.get('domain', ''), '状态')}](剩{b['turns']}轮:{eff_txt})")
            flags.append('生效持久化状态：' + '、'.join(b_parts))

        w_val = int((intl.get('wetness') or {}).get(name, 0) or 0)
        bd_all = intl.get('body_dev') if isinstance(intl.get('body_dev'), dict) else {}
        h_bd = bd_all.get(name) if isinstance(bd_all.get(name), dict) else {}
        sig_z = save_store.HEROINE_SIGNATURE_ZONES.get(name)

        # Compact read-only telemetry so the main model perceives every incremental climb (also prevents qual_hash diff freeze).
        dev_telemetry = [
            f"{save_store.BODY_ZONE_LABELS.get(z, z)}{int(h_bd.get(z, 0) or 0)}"
            for z in save_store.BODY_ZONES
            if int(h_bd.get(z, 0) or 0) > 0
        ]
        dev_t_part = f'｜部位开发[{"/".join(dev_telemetry)}]' if dev_telemetry else ''
        telemetry_str = (
            f'后台体感刻度(仅导演标尺、严禁写进正文)：'
            f'好感{aff}｜欲望{desire}/100｜羞耻{shame}/100｜堕落{dep}/100｜高潮{orgasm}%｜湿润{w_val}%{dev_t_part}'
        )

        somatic_lead = []
        if w_val >= 80:
            somatic_lead.append('身下生理湿润：已泛滥湿透(淫水顺腿根滑落、彻底浸湿贴身衣物)')
        elif w_val >= 50:
            somatic_lead.append('身下生理湿润：明显湿润泛水(贴身布料洇湿黏腻、动静间带水声)')
        elif w_val >= 20:
            somatic_lead.append('身下生理湿润：贴身处已微微濡湿(指尖触及略感滑润)')
        elif intl.get('scene_active'):
            somatic_lead.append('身下尚干爽未濡湿(严禁提前描写流淫水或湿透)')
        if (w_val >= 40 or desire >= 55) and shame >= 75:
            somatic_lead.append(_heroine_somatic_escalation(name, 'shame_betrayal'))
        cues_for_h = [
            save_store.HEROINE_BODY_CUE_INDEX[cid]['name']
            for cid in ((intl.get('body_cues') or {}).get(name) or ())
            if cid in save_store.HEROINE_BODY_CUE_INDEX
        ]
        if cues_for_h and not remote:
            somatic_lead.append('已铭刻身体记忆锚点：' + '、'.join(f'【{cn}】' for cn in cues_for_h) + '（日常或暧昧中若被拨动，会触发瞒不住的条件反射生理微破绽）')

        h_skills_sc = set(mech.get('host_skills') or [])
        for sk_it in ((state or {}).get('host_skills') or []):
            if isinstance(sk_it, dict) and sk_it.get('unlocked') and sk_it.get('id'):
                h_skills_sc.add(str(sk_it['id']))
            elif isinstance(sk_it, str) and sk_it:
                h_skills_sc.add(sk_it)
        if (not remote) and ('social_insight' in h_skills_sc):
            cast_now_sc = [c for c in ((state or {}).get('cast') or []) if isinstance(c, str) and c and c != '徐志北']
            multi_room_cue = '；当前多人同席，玩家若出言周旋可自然支开旁人制造独处' if len(cast_now_sc) >= 2 else ''
            if resentment >= 30:
                flags.append(f'【局势斡旋研判】她心底积压着明显芥蒂与抵触，宜借温和话题顺势圆场安抚、暂避硬推{multi_room_cue}')
            elif resentment >= 15:
                flags.append(f'【局势斡旋研判】她尚留有轻微顾虑与心结，宜顺水推舟温言递梯化解{multi_room_cue}')
            elif tension_prof.get('quadrant') == 'true_reject' and lv_num < 4:
                flags.append(f'【局势斡旋研判】她此刻防线严密，硬推或贴身礼极易遭当场退回，但借体面借口圆场可全身而退{multi_room_cue}')
            elif tension_prof.get('quadrant') == 'yielding' or lv_num >= 4:
                flags.append(f'【局势斡旋研判】她对你的近距示好与贴身礼赠接受度颇高{multi_room_cue}')
            elif multi_room_cue:
                flags.append(f'【局势斡旋研判】场面可借话术掌控{multi_room_cue}')
        if (not remote) and ('stealth_cover' in h_skills_sc):
            stealth_priv = str(intl.get('privacy') or '')
            vig_targets_now = ((state or {}).get('vigilance') or {}).get('targets') or []
            high_vig_now = any(int(t.get('vigilance', 0) or 0) >= 35 for t in vig_targets_now if isinstance(t, dict))
            if stealth_priv in ('thin_wall', 'under_cover', 'semi_open', 'open_public') or high_vig_now:
                flags.append('【暗线风声掩护护航】当前处于隔墙/高危或有耳目环境：若玩家借位暗触或遭遇敲门脚步，你须配合写出他以极自然动作与控声遮掩化险为夷的偷欢张力，不因轻微动静直接中断')

        if desire >= 85:
            somatic_lead.append(_heroine_somatic_escalation(name, 'desire_85'))
        elif desire >= 70:
            somatic_lead.append(_heroine_somatic_escalation(name, 'desire_70'))
        elif desire >= 50:
            somatic_lead.append(_heroine_somatic_escalation(name, 'desire_50'))
        elif desire >= 30:
            somatic_lead.append('情欲已起微澜(肢体与声息敏锐度抬升)')
        elif desire >= 15:
            flags.append('隐约泛起燥意(对靠近与触碰已生微妙感知)')

        if orgasm >= 85:
            somatic_lead.append(_heroine_somatic_escalation(name, 'orgasm_85', orgasm=orgasm))
        elif orgasm >= 70:
            somatic_lead.append(_heroine_somatic_escalation(name, 'orgasm_70', orgasm=orgasm))
        elif orgasm >= 35:
            somatic_lead.append(_heroine_somatic_escalation(name, 'orgasm_35', orgasm=orgasm))
        elif orgasm >= 15:
            somatic_lead.append(_heroine_somatic_escalation(name, 'orgasm_15', orgasm=orgasm))
        s_org = int(sess_orgasms.get(name, 0) or 0)
        if s_org >= 1:
            somatic_lead.append(f'本场已达高潮{s_org}次(余韵敏锐且耐受下降)')

        if npc_st <= 15:
            flags.append('身心透支进入生理断电期(除非玩家输入含括号强行授权如（强行继续/不管断电），否则严禁深/重度推进，须转入照料、低声安抚或余韵收束)')
        elif npc_st < 40:
            flags.append('神态略显疲倦，支撑克制更耗心力')
        elif npc_st < 60 and lv_num >= 3:
            flags.append('精力已有消耗，在高阶压迫下防线与端持更易松动')

        cap_val = int(dep_caps.get(name, 30) or 30)
        if dep >= cap_val - 3 and cap_val < 100 and dep > 0:
            flags.append('心理沉沦触及阶段瓶颈(须清醒主动顺从或重大心理破口方能更进一步)')
        c_streak_raw = (mech.get('c_streak') or {}).get(name) if isinstance(mech.get('c_streak'), dict) else None
        c_streak = int((c_streak_raw or {}).get('count', 0) or 0) if isinstance(c_streak_raw, dict) else int(c_streak_raw or 0)
        if c_streak >= 1 and not remote:
            flags.append(f'近轮连续高压接触({c_streak}轮，重复同套路易钝化，宜换节奏/换区/言语心理变奏)')

        att = attire_map.get(name) if isinstance(attire_map.get(name), dict) else {}
        att_state = str(att.get('state') or 'neat')
        att_gifts = list(att.get('gifted_items') or [])
        eq_wd_list = ic.get_heroine_equipped_wardrobe_items(state, name) if not remote else []
        resolved_outfit = (
            save_store.resolve_heroine_active_outfit(
                state, name, root=root, location=location, clock=clock,
                daily_rotation_enabled=daily_rotation_enabled,
            )
            if (not remote and name in save_store.HEROINES) else None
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
                kept_acc.append(f"{sl_lbl}·{wi['name']}")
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
                tr_cues.append('颈环标记顺从压迫')
            tr_suffix = f"（特性：{'/'.join(tr_cues)}）" if tr_cues else ''
            state_prefix = f"{save_store.ATTIRE_LABELS.get(att_state, att_state)}｜" if att_state != 'neat' else ''
            merged_line = (resolved_outfit or {}).get('summary_line') or ''
            if merged_line:
                flags.append('【此刻真实穿着（覆盖默认档案对应部位，严禁写回旧默认衣着）】：' + state_prefix + merged_line + tr_suffix)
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
                flags.append('身体留痕/余韵：' + tr_txt)

        dev_entries = []
        max_bd_lv = 0
        for z in save_store.BODY_ZONES:
            sc = int(h_bd.get(z, 0) or 0)
            if sc < 8:
                continue
            star = '★' if z == sig_z else ''
            z_lbl = save_store.BODY_ZONE_LABELS.get(z, z)
            if sc >= 20:
                lv = ic.body_dev_level(sc)
                max_bd_lv = max(max_bd_lv, lv)
                lv_lbl = ic.BODY_DEV_LEVEL_LABELS.get(lv, '')
                cue = (_BODY_DEV_TIER_CUES.get(z) or {}).get(lv, '')
                contrast = f'；{_HEROINE_SIGNATURE_CONTRAST[name]}' if (z == sig_z and name in _HEROINE_SIGNATURE_CONTRAST) else ''
                dev_entries.append((sc, z == sig_z, f'{z_lbl}{star}[{lv_lbl}]({cue}{contrast})'))
            else:
                dev_entries.append((sc, z == sig_z, f'{z_lbl}{star}(已反复揉热渐生敏感记忆，再触反应更快更酥)'))
        dev_entries.sort(key=lambda it: (it[0], 1 if it[1] else 0), reverse=True)
        dev_items = [it[2] for it in dev_entries[:3]]
        if dev_items:
            sig_lbl = save_store.BODY_ZONE_LABELS.get(sig_z, '')
            bd_line = f'身体敏感记忆(招牌={sig_lbl})：' + '；'.join(dev_items)
            if max_bd_lv >= 2:
                somatic_lead.insert(0, bd_line)
            else:
                somatic_lead.append(bd_line)
        elif intl.get('scene_active') and sig_z:
            sig_lbl = save_store.BODY_ZONE_LABELS.get(sig_z, '')
            contrast = f'，{_HEROINE_SIGNATURE_CONTRAST[name]}' if name in _HEROINE_SIGNATURE_CONTRAST else ''
            somatic_lead.append(f'招牌敏感带={sig_lbl}(针对触碰更易破防升温{contrast})')

        if name == '苏婉青':
            if not (su_unlocked or aff > 85) and aff >= 75:
                flags.append('心底仍对大房名分与徐承邺留着最后一层顾忌，尚未彻底交底')
            su_exposed = (
                'INTEL-002' in (mech.get('secrets_unlocked') or ())
                or 'INTEL-002' in (intel_state.get('consumed') or ())
            )
            if su_exposed and aff >= 70 and shame <= 50:
                flags.append('眼线身份已被宿主当面揭穿且彻底倒戈(心虚受制，不再主动替徐承邺盯梢，转入私下共谋/妥协线)')
            elif su_exposed:
                flags.append('眼线身份已被宿主当面揭穿(心虚受制、明面敷衍周旋，但尚未彻底倒戈，暗底仍可能顾忌大房留后手)')
            elif not remote and location == '徐家主宅' and (aff < 70 or shame > 80):
                flags.append('心底仍顾忌大房名分与婆婆礼数，在主宅言行愈发谨小慎微，遇试探必先以礼数微笑岔开')
        phys = ((state or {}).get('physiology') or {}).get(name) or {}
        cp_cnt = int(phys.get('creampie_count', _int_stat(stats.get('内射', '0'), 0)) or 0)
        if cp_cnt == 1:
            flags.append('生涯首次内射印记已刻下(对亲密失控怀有深刻余悸与身体记忆)')
        elif cp_cnt >= 2:
            flags.append(f'已有多次亲密失守经历(身体对宿主气息形成隐秘惯性)')
        if stats.get('怀孕') == 'True' or phys.get('pregnancy_stage') == 'confirmed':
            flags.append('已确诊怀孕(孕期易倦、体态敏感与伦理身份反差并存)')
        elif phys.get('pregnancy_stage') == 'latent':
            flags.append('早孕潜伏微兆(尚在2日观察期未确诊，偶现嗜睡/晨起微恶心/小腹微胀，未正式验孕前禁直断已怀孕)')
        elif not remote:
            c_phase = phys.get('cycle_phase') or ic.determine_cycle_phase(name, cur_day_sc)
            if h_phase_sc == '温养休整期':
                flags.append('自然体态线索：这日小腹微凉喜暖、精神略带温倦，格外受用热饮轻抚与温柔体贴（仅作轻淡底色，禁写医疗术语、不必每轮重复，非核心亲密照常自然过渡）')
            elif (h_phase_sc == '排卵高欲期' or c_phase == '危险期') and (intl.get('scene_active') or desire >= 25 or shame <= 85 or aff >= 65):
                flags.append('自然体态线索：生理周期正值敏感高欲期，身子易热泛潮、呼吸比平时更轻软易动情')
            elif h_phase_sc == '黄体敏倦期' and (intl.get('scene_active') or desire >= 30 or aff >= 60):
                flags.append('自然体态线索：这日胸口微胀且情绪细腻敏软，更渴望被耐心贴身安抚')
        if int(phys.get('masturbation_trace', 0) or 0) > 0:
            flags.append('自渎余韵(近期曾暗中自慰泄欲，面对宿主易心虚闪躲或腿根发软)')
        if int(phys.get('unrelieved_streak', 0) or 0) >= 1 and (not ag_satiated_sc) and npc_st > 15:
            flags.append('高欲久未纾解，气息与心神暗藏燥意')

        high_arousal = bool(intl.get('scene_active') or desire >= 50 or w_val >= 40 or orgasm >= 15)
        prefix = f'【远程监控对象态势】{name}' if remote else f'{name}当下心理与边界'
        core_txt = '；'.join(core_parts)
        if high_arousal and somatic_lead:
            lead_txt = '；'.join(somatic_lead)
            tail_txt = f'（{"；".join(flags)}）' if flags else ''
            return (
                f'{prefix}：{telemetry_str}\n'
                f'  【当下主导生理态势·须正面写透且严禁借长篇公事谈话冲淡】{lead_txt}。\n'
                f'  【外层体面心理壳】{core_txt}{tail_txt}。'
            )
        all_flags = somatic_lead + flags
        if all_flags:
            return f'{prefix}：{telemetry_str}；{core_txt}（{"；".join(all_flags)}）。'
        return f'{prefix}：{telemetry_str}；{core_txt}。'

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
        if pname in cast:
            if preason:
                onstage_reasons.append(f'{pname}({preason[:36]})')
        elif ploc:
            r_part = f'·{preason[:24]}' if preason else ''
            offstage_locs.append(f'{pname}在{ploc}{r_part}')
    if onstage_reasons:
        notes.append('在场角色此刻事由：' + '；'.join(onstage_reasons) + '。')
    if offstage_locs:
        notes.append('场外人物当前所在（背景事实，严禁写成在场对白）：' + '；'.join(offstage_locs) + '。')
    for name in cast:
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
            notes.append(f'徐承邺当轮态势：已抵达{place_label}且真实在场（{x_mood}；可合法对白与动作；按监视态势、礼貌掌控欲与信息差边界推演，严禁直呼数值）。')
            continue
        line = _compile_heroine_line(name, remote=False)
        if line:
            notes.append(line)

    # 空间隐私、房间级同席与女主间暗流态势
    priv = priv_now
    sub_loc = str(intl.get('sub_location') or '').strip()
    p_actors = [a for a in (intl.get('present_actors') or []) if a in cast]
    noise = int(intl.get('noise_risk') or 0)
    ih_map = intl.get('inter_heroine') if isinstance(intl.get('inter_heroine'), dict) else {}
    ih_hot = [
        f'{pair}={save_store.INTER_HEROINE_LABELS.get(int(lv), str(lv))}'
        for pair, lv in ih_map.items() if int(lv or 0) > 0
    ]
    if intl.get('scene_active') or priv != 'open_public' or sub_loc or noise > 0 or (p_actors and set(p_actors) != set(cast)) or ih_hot:
        sp_parts = [f'隐私={save_store.PRIVACY_LABELS.get(priv, priv)}']
        if sub_loc:
            sp_parts.append(f'当前子区={sub_loc}')
        if p_actors and set(p_actors) != set(cast):
            offroom = [c for c in cast if c not in p_actors]
            sp_parts.append(f'本房间在场={"、".join(p_actors)}（同栋楼门外/另室：{"、".join(offroom)}，须守信息差与隔墙听觉张力）')
        if intl.get('scene_active'):
            sp_parts.append(f'亲密进行态(第{int(intl.get("session_beats", 0) or 0) + 1}拍，按慢燃节奏连贯推进)')
        if noise > 0:
            noise_warn_thr = 50 if any(int(lv or 0) >= 2 for lv in ih_map.values()) else 60
            risk_tag = '【高危：随时可能被门外/同席察觉】' if noise >= noise_warn_thr else '须压低呼吸与动静'
            sp_parts.append(f'声响暴露压迫={noise}%({risk_tag})')
        if ih_hot:
            sp_parts.append('女主间暗流：' + '、'.join(ih_hot))
        notes.append('空间与私密态势：' + '；'.join(sp_parts) + '。')

    # 私密贴身收藏态势（跳过已封存归箱项；优先在场角色藏品，同时若玩家明确提及场外藏品/衣物也一并带出，守知情隔离）
    ks_list = [k for k in (intl.get('keepsakes') or []) if isinstance(k, dict) and k.get('name') and not k.get('sealed')]
    if ks_list:
        onstage_ks = [k for k in ks_list if k.get('owner') in cast]
        offstage_ks = [k for k in ks_list if k.get('owner') not in cast]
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
        notes.append(f'宿主私密珍藏（随身暗藏，未主动出示前严禁失主凭空撞破；若偷藏且失主在场可自然流露一丝丢件微惑）：{ks_txt}。')

    # 远程监控对象态势（inspect_deployed 激活时透传远程地点女主真实生理/余韵/衣着）
    remote_targets = [r for r in ((state or {}).get('remote_vitals_targets') or []) if r in save_store.HEROINES and r not in cast]
    for rname in remote_targets:
        rline = _compile_heroine_line(rname, remote=True)
        if rline:
            notes.append(rline)

    vig = _parse_vigilance_state(memory_text)
    if vig['position'] != '外地' or vig['max_vigilance'] >= 20 or vig['max_discovery'] > 0 or vig['max_prob'] >= 70:
        detail = '、'.join(vig['hot']) if vig['hot'] else '低警惕'
        risk_clause = ''
        if vig['max_prob'] >= 70:
            risk_targets = '、'.join(vig['high_risk']) if vig['high_risk'] else '在场目标'
            risk_clause = f'；【高危暴露压迫】{risk_targets}发现几率达高危线，本轮须按将被发现/逼近查岗推进，不得写侥幸蒙混'
        szy_v = (vig['targets'].get('沈知韫') or {}).get('vigilance', 0)
        szy_d = (vig['targets'].get('沈知韫') or {}).get('discovery', 0)
        blind_clause = ''
        if 0 < szy_v < 45 and szy_d < 3:
            blind_clause = '；徐承邺对母亲存在伦理盲区（警惕<45只疑志北讨好母亲争家业，不疑母子私情）'
        notes.append(f'监视态势：徐承邺位置={vig["position"]}，关注={detail}{risk_clause}{blind_clause}（未实际目击/来电/第三方外传前不凭数值凭空造实锤）。')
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


CUSTOM_RULES_POSITIONS = ('append', 'prepend', 'user_tail')
DRIFT_REVIEW_MODES = ('ask', 'auto_regen', 'soft_only')


def normalize_protagonist_style(value):
    val = str(value or '').strip().lower()
    return val if val in PROTAGONIST_STYLES else 'natural'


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
                    '   - 主角档位（自然流畅）：[N]/[A:徐志北]用「你」，保持连带动作、自主神经生理本能反应、1～3条 [T:徐志北] 心声与 2～4 来回自然口语复句（[D:徐志北] 零标签、≤10句，沿用玩家称呼）。\n'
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
                '你是深渊天平前台叙事演播者，专注现代口语交锋、直白肉感诱惑、身份反差与 Drama 3 声演；数值与结算由后台完成，正文禁混入 JSON、面板数值、事件标签或系统词。\n'
                '1. 创作与推进：\n'
                '   - 一幕一位移（单行≤4000字）：以沉浸爽快感为准，告别文言散文腔与电报式碎短句，每幕须落地实质推进、信息松口、气氛升温或清晰诱惑信号。\n'
                '   - 防OOC与防同质化内检（仅内部默检禁入正文）：落笔前核对遮住姓名能否凭语调与处事一眼分辨沈知韫（铁腕掌控不示弱）、苏婉青（清醒权衡柔媚借势）、徐念薇（清冷锋芒拒依附），绝不降智弱化女主；高好感/深陷仅软化私密防线，各人【不可让渡内核】与公事手腕绝不塌缩。\n'
                + protagonist_rule +
                '   - 外部变数（delta 含 surprise_directive 时生效）：化作客观动静自然织入；thread_spark 融意象；offstage_clock 且 owner_in_scene=false 不瞬移，只借物件或转述浮现；含 choice_hook_guide 时在临界半拍定格，段末 PROMPT 与 B/C 直接锚定该契机；避开 banned_channels，不提机制词。\n'
                '   - 微回响（delta 含 milestone_echo 时生效）：自然间隙用 1 句氛围或内心轻顿带过，禁提系统/任务/商城/积分词。\n'
                '2. 逐行流式格式（直接以英文方括号标签起头，不用 JSON/代码块/列表符或中文前缀）：\n'
                '   [N] 旁白叙述（单行≤4000字，零声学/XML标签）\n'
                + action_line_rule
                + dialogue_line_rule +
                '   [T:角色名] 第一人称零滤镜瞬时心声（零标签/引号，旁人听不见，禁上帝视角点评）：在场女主日常≤3/亲密≤4条，主角独立 1～3 条\n'
                '   格式示意（仅示语法，禁照抄）：\n'
                '   [A:沈知韫] 她顺手把冷掉的杯子推开半寸，抬眼瞥了你一下，眼尾带着几分漫不经心的笑意。\n'
                '   [D:沈知韫] [amused, warm] 这么晚还专门跑一趟，外头风那么大也不多穿件外套，先过来坐下喘口气吧。\n'
                + (
                    '   [D:徐志北] 我顺路过来看看你忙完没有，外头其实没那么冷，倒是你这儿空调开得太低了。\n'
                    if style != 'silent'
                    else '   [A:徐志北] 你顺手把带过来的保温袋搁在桌边，拉过椅子在她对面坐下。\n'
                ) +
                '   [T:徐志北] 嘴上嫌我多跑一趟，眼神倒是比刚进门那会儿软了不少。\n'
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
                '【防OOC内检（仅内部思考禁入正文）】落笔前默检：遮住姓名能否一眼区分沈知韫（铁腕掌控不求助）、苏婉青（清醒权衡柔媚借势）、徐念薇（清冷带刺拒依附），绝不把沈知韫写成等儿子兜底的弱者；高好感/深陷仅软化私密防线，公事能力与人格棱角绝不塌缩。'
                + single_player_rule +
                'dialogue.text只写纯台词不混入第三人称动作旁白或外层引号；thought写角色未说出口第一人称零滤镜心声（零声学/XML标签及外层引号）。'
                '无操作operation、无待处理handoff、无任务resolution.task、无睡眠起点resolution.sleep.start及无对象conditions.npc明确写空字符串""（decision.options内无转场时省略operation键，不写operation:""），不得省略顶层值。'
                '普通付费action必须交完整7字段conditions；固定A/B/C不得重新判档（日常态固定A/B禁C烈度_*；亲密进行态A允许C烈度_轻度、B允许C烈度_轻度/中度）；host_events对象固定为“系统宿主”；vigilance_events.target只能填被徐承邺监视的人（沈知韫/苏婉青/徐念薇/徐志北），严禁填徐承邺本人；「首次/同质化免疫_回合2/3/小憩限次/空耗惩罚/生理周期」由后端确定性派生拦截；不写文件、不执行命令。\n'
                'memory 填 {"fact":"<=160字新因果事实或空串","anchor_ops":[],"chronicle_digest":""}：长期重要承诺/关系转折用 anchor_ops(add/update/resolve) 原子维护；仅当 delta 携带 chronicle_archive_request 时交 chronicle_digest。\n'
                '进行中任务不驱动剧情；仅当delta携带milestone_echo时用1句低侵入氛围轻顿且不提系统词。'
                '若cost_preview.kind=="action"且tasks.current为空或status=="已完成"，结合task_whitelist_current按task_schema六键续接新任务（value严格大于当前值）；进行中或SYSTEM时resolution.task写""。'
                '仅当玩家在正文中明确亮牌动用 delta.held_intel 中某条情报时才填 resolution.intel_used；action回合可选填 resolution.director_echo 维护未完线头、暗钟与角色心绪印象(mind_updates)，不编造。'
                '可选填 resolution.scene_state（无变化省略或写""）：{"intimate_active":true/false,"privacy":"open_public|semi_open|thin_wall|under_cover|locked_private","sub_location":"<=48字","present_actors":["当前房内实际在场女主"],"attire_updates":{},"trace_adds":{},"inter_heroine_deltas":{},"body_acts":{},"host_release":true,"gift_rejected":false,"keepsake_adds":[],"keepsake_updates":[],"shop_adds":[],"unlock_secrets":["SECRET-XNW-PAINTING"]}（所有子键可选；shop_adds 仅当 delta.shop_custom_directive 生效时按定制诉求填写；unlock_secrets 仅当徐念薇在场且正文确已揭开蒙布旧画或点破画展赞助受阻时填写）。'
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
    else:
        vig_on = _needs_vigilance_rules(state, memory_text)
        intl_on = _needs_intimate_zone1(state, memory_text)
        pflags = compute_zone1_persona_flags(state, memory_text)
        char_stage = pflags['char_stage']
        unlocked_secrets = tuple(pflags['unlocked_secrets'])

    chars = compile_characters(
        root, cast, references, include_host=False,
        stage_filter=char_stage, unlocked_secrets=unlocked_secrets,
    )
    rels = compile_relationships(root, cast, references)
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

    if mode == 'single_prefix_v2':
        sys_rules = compile_knowledge_rules(root, state, memory_text, extra_text, mode='single', protocol_mode=mode)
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
_RHYTHM_VARIATION_LENSES = (
    ('allure', '本幕可从她某个不经意却极勾人的体态动作或衣料绷紧细节切入，先稳稳吊起视觉与感官张力，再自然带出对话。'),
    ('banter', '本幕可直接由自然流畅的口语交锋起手，顺势来回接上两三句有血有肉的试探与调侃，动作与神态穿插在话头缝隙里。'),
    ('proximity', '本幕可借递物件、俯身看东西或擦肩让路的自然由头拉近半步身距，让吐息、体香与身份反差把气氛烘热。'),
    ('spark', '本幕可让在场女主主动抛出一个带点私心、试探或俏皮意味的小话头或小要求，给足情绪钩子与互动空间。'),
)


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


def analyze_recent_prose_rhythm(history, *, current_cast=(), intimate_active=False):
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

    # Keep existing rhythm hints intact (at most 2-3), then append high-priority POV / beauty / agency guardrails.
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

    # 7. Clinical/unflattering grit words & 3-turn heroine figure-gaze drought detector
    heroines_in_cast = [c for c in (current_cast or ()) if c in PEOPLE]
    if heroines_in_cast:
        _clinical_ugly_re = re.compile(r'青筋|骨节分明|骨节显得|一屁股|凸出一个尖|凸出一块|浅筋一条条')
        _figure_allure_re = re.compile(r'曲线|丰盈|饱满|圆润|弧度|深沟|乳沟|细腰|腰臀|臀线|大腿|小腿|玉足|雪白|冷白|白皙|黑丝|锁骨|酥胸|丰腴|曼妙|修长|纤细')
        ugly_hits = []
        for turn in last2:
            for m in (turn.get('messages') or ()):
                if isinstance(m, dict) and m.get('kind') in ('narration', 'action') and isinstance(m.get('text'), str):
                    for hit in _clinical_ugly_re.findall(m['text']):
                        if hit not in ugly_hits:
                            ugly_hits.append(hit)
        if ugly_hits:
            parts.append(f'近幕出现枯涩出戏词[{"/".join(ugly_hits[:3])}]，本幕严禁把美人写老写瘪，请从你的眼下机位刻画丰盈曲线、雪白肤质、衣料绷紧弧度或黑丝美腿玉足的视觉吸引力。')
        elif len(recent_turns) >= 3:
            last3_blob = '\n'.join(
                str(m.get('text') or '')
                for turn in recent_turns[-3:]
                for m in (turn.get('messages') or ())
                if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
            )
            if not _figure_allure_re.search(last3_blob):
                parts.append('近几幕缺少从你眼下机位捕获的女主身材视觉吸引，本幕请借动作与光线自然写实 1～2 笔勾住你视线的曲线、肤质或腿腰胸细节。')
        if not intimate_active and '徐念薇' in heroines_in_cast and len(recent_turns) >= 3:
            _xnw_face_re = re.compile(r'眉|睫|眼尾|侧脸|唇|面容|脸颊|五官|眸')
            _xnw_blob = '\n'.join(
                str(m.get('text') or '')
                for turn in recent_turns[-3:]
                for m in (turn.get('messages') or ())
                if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
            )
            _xnw_referenced = bool(re.search(r'念薇|二姐', _xnw_blob)) or (
                heroines_in_cast == ['徐念薇'] and '她' in _xnw_blob
            )
            if _xnw_referenced and not _xnw_face_re.search(_xnw_blob):
                parts.append('近几幕没写到徐念薇的脸。若本幕有自然契机（光线、近距、她神色起伏、旁人反应），借一两笔让你被那张脸牵住视线；没有契机就不写，禁报幕式夸美。')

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
                parts.append('近两幕对白偏碎偏短（电报体），本幕请放开写自然流利的现代口语复句（每句可自然带出语气词、试探、解释或小调侃），让来回接话有真实呼吸感。')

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
        parts.append('近两幕主角存在感偏弱或缺少[A:徐志北]，本幕请把你写活：落出具体连带动作[A:徐志北]、鲜明生理本能反应、2～4句自然口语接话与1～3条零滤镜[T:徐志北]心声。')

    # 10. Omniscient / guidebook-commentary [T:] thought detector
    omni_t_hits = 0
    for turn in last2:
        for m in (turn.get('messages') or ()):
            if isinstance(m, dict) and m.get('kind') == 'thought' and isinstance(m.get('text'), str):
                if _OMNISCIENT_THOUGHT_RE.search(m['text']):
                    omni_t_hits += 1
    if omni_t_hits >= 1:
        parts.append('近幕[T:]心声偏像旁观者点评局势，本幕[T:]请写当下最直白、零滤镜的个人直觉、私心悸动或鲜活吐槽，像人脑子里刚闪过的真念头。')

    # 11. Kinship address drought detector (all 4 core family relationships: mother/sister-in-law/elder-sister/elder-brother)
    if len(last2) >= 2 and current_cast:
        _kinship_specs = (
            ('沈知韫', re.compile(r'妈|母亲|沈董|知韫|儿子'), '「妈」（公场「沈董」）'),
            ('苏婉青', re.compile(r'嫂子|嫂嫂|小叔|婉青'), '「嫂子 / 小叔」'),
            ('徐念薇', re.compile(r'二姐|姐姐|(?<!大)姐|念薇'), '「姐 / 二姐」'),
            ('徐承邺', re.compile(r'大哥|承邺哥|(?<!大)哥|徐总'), '「大哥 / 哥」（公场「徐总」）'),
        )
        cast_set = set(current_cast)
        missing_kin_cues = []
        for rel_name, kin_rx, sample_hint in _kinship_specs:
            if rel_name not in cast_set:
                continue
            rel_d_lines = []
            for turn in last2:
                for m in (turn.get('messages') or ()):
                    if (
                        isinstance(m, dict)
                        and m.get('kind') == 'dialogue'
                        and m.get('speaker') in ('徐志北', rel_name)
                        and isinstance(m.get('text'), str)
                    ):
                        rel_d_lines.append(m['text'])
            if len(rel_d_lines) >= 8 and not any(kin_rx.search(t) for t in rel_d_lines):
                missing_kin_cues.append(f'{rel_name}({sample_hint})')
        if missing_kin_cues:
            parts.append(
                f'近两幕与{"、".join(missing_kin_cues[:2])}对白全用裸「你」，本幕请在打招呼、话锋转折或暧昧反差处自然带出1～2声符合场合的亲属称呼或自称，放大身份张力（勿句句机械复读）。'
            )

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
                f'近几幕反复写了同套桥段或感官比喻[{" / ".join(repeated_motifs[:2])}]，本幕请切换全新部位或改写体温、触感、气味、衣料声响与神态反差，严禁复用同款意外或近似句式。'
            )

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

    # 13. Maternal-obsession anti-checklist cooldown radar (prevents repetitive grudge/obsession monologues when with Shen Zhiyun)
    if '沈知韫' in set(current_cast or ()) and len(last2) >= 2:
        obs_hit_turns = 0
        for turn in last2:
            obs_blob = '\n'.join(
                str(m.get('text') or '')
                for m in (turn.get('messages') or ())
                if isinstance(m, dict)
                and (
                    m.get('kind') == 'narration'
                    or (m.get('kind') == 'thought' and m.get('speaker') == '徐志北')
                )
            )
            if obs_blob and _MOTHER_OBSESSION_MOTIF_RE.search(obs_blob):
                obs_hit_turns += 1
        if obs_hit_turns >= 2:
            parts.append(
                '近两幕[N]/[T:徐志北]连续写了恋母执念/旧怨念头，本幕请留白收敛、专注眼下真实触感与自然对话，严禁每幕打卡式复读「十二年冷落/撕面具/独占」套话。'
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
            h_focus = [c for c in (current_cast or ()) if c in _HEROINE_INTIMATE_PROFILES]
            h_hint = f'请切回{"/".join(h_focus[:2])}的专属躯体暗语与权力反差（详见本幕演出卡）' if h_focus else '请改写更具人物辨识度的躯体反应与权力拉锯'
            parts.append(
                f'近两幕床戏连续复读通用套词[{" / ".join(repeated_bed_cliches[:3])}]，易显寡淡趋同；本幕禁用上述套词，{h_hint}，用动静骤变打出全新爽点。'
            )

    return ' '.join(parts)


_MOTHER_OBSESSION_MOTIF_RE = re.compile(
    r'十二年.*?(?:冷落|疏离|欠|委屈)|'
    r'(?:撕碎|扯下|剥开|撕开).*?(?:面具|冷壳|外壳|伪装)|'
    r'(?:病态|扭曲|阴暗|偏执).*?(?:占有|独占|执念|贪念)|'
    r'(?:只属于我|眼里只有我|独属于我|归我一人|分走她的目光|欠我的母爱|独占欲|占有欲)|'
    r'为你好.*?(?:面具|借口|冷漠|壳)'
)

_MOTHER_OBS_TRIGGERS = (
    (
        'divided_attention',
        re.compile(r'承邺|大哥|公司|公事|并购|分部|账目|忙|早点睡|规矩|懂事|别闹|轮不到|外人|苏婉青|念薇'),
        '【对母隐秘占有·可选微显】若眼下对话触及她分神他人/公事或摆出疏离长辈腔，可在[N]或[T:徐志北]轻笔掠过一瞬被分走目光的酸涩独占欲或嫌她推远自己的偏执刺痛（表面仍按玩家意图克制）；非必写，若当下氛围轻松或不贴合直接留白，切忌复读「十二年冷落/撕面具」套话。',
    ),
    (
        'cold_shell_crack',
        re.compile(r'疲惫|倦|叹|眉心|耳红|泛红|发颤|轻颤|屏息|失神|卸|滑落|鞋|脚踝|足背|慌|乱|咬唇|低喘|发软'),
        '【对母隐秘占有·可选微显】若沈知韫此刻露出倦态卸防、耳红失神或被你逼乱呼吸，可在[N]或[T:徐志北]顺势透出一瞬隐秘的病态快感——爱看这位平日高不可攀的母亲只在自己面前卸下冷壳、露出软肋（半句点睛即可，绝不代打越界）；非必写，氛围不合可留白，禁复读旧怨套话。',
    ),
    (
        'scarce_warmth',
        re.compile(r'喝|汤|水|披肩|毛巾|冷|凉|坐|歇|吃|小心|别着凉|陪妈|手边|看你|关切|心软|轻声'),
        '【对母隐秘占有·可选微显】若她此刻流露难得的关切、叮嘱或近身松动，可在[N]或[T:徐志北]自然交织一瞬童年匮乏的母爱贪恋与成年男人发烫的独占欲——既贪她这一声温柔，又嫌这份分寸远远不够（点到即止，不改玩家意图）；非必写，氛围不合可留白，禁复读套话。',
    ),
)


def _pick_mother_obsession_cue(
    history,
    *,
    current_cast=(),
    player_text='',
    scene_turns=0,
    intimate_active=False,
    high_arousal=False,
):
    """Emit an optional, non-mandatory, cooldown-gated micro-cue for protagonist's morbid maternal possessiveness.

    Never forces every-turn output: requires Shen Zhiyun present, zero hits across the last 2 turns (2-turn cooldown),
    and a genuine contextual trigger in the current input/recent mother beat or active sensual arousal.
    """
    if '沈知韫' not in set(current_cast or ()):
        return ''
    valid_hist = [t for t in (history or ()) if isinstance(t, dict)]
    for turn in valid_hist[-2:]:
        obs_blob = '\n'.join(
            str(m.get('text') or '')
            for m in (turn.get('messages') or ())
            if isinstance(m, dict)
            and (
                m.get('kind') == 'narration'
                or (m.get('kind') == 'thought' and m.get('speaker') == '徐志北')
            )
        )
        if obs_blob and _MOTHER_OBSESSION_MOTIF_RE.search(obs_blob):
            return ''

    ctx_parts = [str(player_text or '')]
    if valid_hist:
        for m in (valid_hist[-1].get('messages') or ()):
            if isinstance(m, dict) and m.get('speaker') == '沈知韫' and m.get('kind') in ('action', 'dialogue'):
                ctx_parts.append(str(m.get('text') or ''))
    ctx_blob = '\n'.join(ctx_parts)

    matched = []
    for tag, rx, cue_text in _MOTHER_OBS_TRIGGERS:
        if (tag == 'cold_shell_crack' and (intimate_active or high_arousal)) or (ctx_blob and rx.search(ctx_blob)):
            matched.append(cue_text)
    if not matched:
        return ''
    idx = (len(valid_hist) + int(scene_turns or 0)) % len(matched)
    return matched[idx]


def _pick_rhythm_variation_cue(history, *, scene_turns=0, intimate_active=False, has_surprise=False, has_breakout=False):
    """Deterministically rotate a lightweight positive opening/pacing lens when no surprise/breakout competes."""
    if has_surprise or has_breakout or intimate_active or int(scene_turns or 0) < 1:
        return ''
    valid_hist = [t for t in (history or ()) if isinstance(t, dict)]
    if not valid_hist:
        return ''
    prev_msgs = [m for m in (valid_hist[-1].get('messages') or ()) if isinstance(m, dict)]
    prev_first_kind = prev_msgs[0].get('kind', '') if prev_msgs else ''
    candidates = [
        (tag, text) for tag, text in _RHYTHM_VARIATION_LENSES
        if not (prev_first_kind == 'dialogue' and tag == 'banter')
    ] or list(_RHYTHM_VARIATION_LENSES)
    idx = (len(valid_hist) + int(scene_turns or 0)) % len(candidates)
    return candidates[idx][1]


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
    r'[（(][^）)]*(?:惩罚减半|掉好感减半|不衰减|穿透)[^）)]*[）)]'
    r'|[，,、；;]?\s*(?:且|并)?\s*(?:轻中度越界(?:好感惩罚|掉好感)减半|视觉(?:刺激不衰减|羞耻穿透))'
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
    if s.startswith('buff:'):
        pb = sp.parse_buff_effect_v3(s)
        if pb:
            bdesc = _strip_buff_math_jargon(pb['desc']) or '持续状态生效'
            dom = pb['domain']
            if dom == 'sensual':
                lv_prefix = {'L1': '轻度氛围·', 'L2': '进阶催化·', 'L3': '强效催化·'}.get(pb['tier'], '')
            else:
                lv_prefix = {
                    'medical': '医疗舒缓·',
                    'stealth': '隐蔽法则·',
                    'proxy': '代行法则·',
                    'mental': '醒神专注·',
                    'physiology': '生理锁定·',
                }.get(dom, '')
            return f"持续{pb['turns']}轮「{lv_prefix}{pb['name']}」：{bdesc}"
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
                     custom_rules=None):
    """Build compact per-turn user message (tiny diff-only delta on turns 2..N, bounded anchor on turn 1)."""
    style = normalize_protagonist_style(protagonist_style)
    intl_now = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    intimate_active_now = bool(intl_now.get('scene_active'))
    keep_t_turns = 3 if intimate_active_now else 2
    raw_history_for_voice = history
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
        dstate = sp.parse_director_block(memory_text)
        scene_turns = (dstate['scene_turns'] + 1) if dstate['scene_location'] == location else 1
    exit_threshold = int(dcfg.get('scene_exit_threshold', 3))

    avail_dests = _build_available_destinations(root, location, cur_weekday, clock)
    can_diff_blocks = (not include_full_anchor) and (mode == 'dual_stream_v2') and isinstance(prev_state_hashes, dict)
    unchanged_blocks = []

    delta = {
        'mode': mode,
        'anchor': 'full_scene_start' if include_full_anchor else 'incremental_delta',
        'clock': clock,
        'weekday': cur_weekday,
        'stamina_before': (preview_cost or {}).get('before'),
        'location': location,
        'cast': cast,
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
                if 0 <= _in_min <= 120:
                    _outlook.append({'who': e['who'], 'in_min': max(0, _in_min), 'kind': 'eta'})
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
        delta['arrival_outlook'] = {
            'entries': _outlook,
            'rule': '可在[N]借传话/车声/管家通报带一笔“她快到了”；到场前不得开口或有当场动作，入场只认程序的arrival_now。',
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

    delta['selection'] = selected
    delta['player_input'] = text
    delta['operation_context'] = operation_context

    # Instant pre-detection: if player_input subtly triggers an unlocked heroine body_cue (off cooldown),
    # inject a high-priority transient director note into user_delta (zero static prefix cost).
    pre_cue_hits = ic.detect_body_cue_triggers(
        text, '', intl_now.get('body_cues'), cast, cooldown_map=intl_now.get('body_cue_cooldown'),
    )
    if pre_cue_hits:
        delta['body_cue_trigger'] = [
            f"玩家本轮精准拨动了{h['heroine']}已铭刻的身体记忆锚点【{h['name']}】（触发词：{h['keyword']}），即便在日常谈事中也必须写出她无法克制的条件反射生理微破绽与零滤镜[T:{h['heroine']}]惊慌心声。"
            for h in pre_cue_hits
        ]

    raw_mind = (state or {}).get('npc_mind') if isinstance((state or {}).get('npc_mind'), dict) else {}
    cast_mind_view = {}
    for cname in cast:
        cm = raw_mind.get(cname)
        if not isinstance(cm, dict):
            continue
        entry = {}
        if cm.get('mood') and int(cm.get('mood_ttl') or 0) > 0:
            entry['余绪'] = cm['mood']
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
        dstate_entry = sp.parse_director_block(memory_text) if memory_text else {}
        entry_res = (
            sp.build_scene_entry_snapshot(
                root, location, entry_cast, weekday=cur_weekday, clock=clock,
                director_state=dstate_entry, npc_mind=raw_mind,
                present_actors=intl_now.get('present_actors') if not is_move_op else None,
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
            ref_rels = compile_relationships_delta(root, cast, new_ref_names)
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

    # Mid-session char_stage transition patch in Zone 2 (supports both upgrades and shame rebounds cleanly)
    if mode in ('dual_stream_v2', 'single_prefix_v2') and isinstance(zone1_flags, dict) and isinstance(zone1_flags.get('char_stage'), dict):
        z1_stages = zone1_flags['char_stage']
        emitted_stage_by_char = {}
        for g in (injected_guides or ()):
            if isinstance(g, str) and g.startswith('stage:'):
                parts_g = g.split(':', 2)
                if len(parts_g) == 3 and parts_g[1] and parts_g[2]:
                    emitted_stage_by_char[parts_g[1]] = parts_g[2]
        stage_patches = {}
        for cname in cast:
            cur_st = pflags_now_delta['char_stage'].get(cname)
            frozen_st = z1_stages.get(cname)
            prev_effective_st = emitted_stage_by_char.get(cname, frozen_st)
            needs_stage_patch = bool(cur_st) and (
                (prev_effective_st is not None and cur_st != prev_effective_st)
                or (prev_effective_st is None and cur_st != 'stage1')
            )
            if needs_stage_patch:
                spine_txt = _extract_character_stage_spine(root, cname, cur_st)
                if spine_txt:
                    stage_patches[cname] = f'[{cur_st}] {spine_txt}'
                    newly_injected_guides.append(f'stage:{cname}:{cur_st}')
        if stage_patches:
            delta['persona_stage_updates'] = {
                'characters': stage_patches,
                'rule': '本会话内以下在场角色私密亲密维度心理防线阶段已更新，优先按此最新阶段演绎亲密失守（严禁覆盖其公事能力与不可让渡内核）。',
            }

    # Mid-session unlocked_secrets patch in Zone 2 (safety net if a secret unlocks without session rotation)
    cur_unlocked_set = set(pflags_now_delta.get('unlocked_secrets') or ())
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
                if ukey in newly_unlocked and gkey not in seen_guides_set and (owner in cast_set_local or bool(co_h & cast_set_local)):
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
    need_vig_now = _needs_vigilance_rules(state, memory_text)
    mentions_vig_now = _mentions_vigilance(vig_probe_text)
    if mode in ('dual_stream_v2', 'single_prefix_v2') and (need_vig_now or mentions_vig_now) and not z1_vig and 'vigilance' not in seen_guides_set:
        vig_body = _load_vigilance_body(root, protocol_mode=mode)
        if vig_body:
            delta['vigilance_craft_guide'] = vig_body
            newly_injected_guides.append('vigilance')
        elif mentions_vig_now:
            delta['vigilance_turn_note'] = '本轮玩家提及徐承邺或监视相关词：遵循信息差与真实证据原则，未实际目击或来电前不凭空制造撞见或实锤。'

    if sd:
        delta['surprise_directive'] = sd
    if breakout_hint:
        delta['breakout_hint'] = breakout_hint
    is_erotic_roll = isinstance(director_roll, dict) and (
        director_roll.get('category') in ('erotic_accident', 'sensual_hook')
        or director_roll.get('sub_mode') == 'heroine_spark'
        or str(director_roll.get('event_id') or director_roll.get('beat_id') or '').startswith(
            ('BEAT-T0-SENSUAL-', 'BEAT-T1-EROTIC-', 'BEAT-T2-EROTIC-', 'BEAT-T3-EROTIC-', 'BEAT-T4-EROTIC-')
        )
    )
    need_intl_now = (
        _needs_intimate_zone1(state, memory_text)
        or _needs_intimate_turn(text, selected, operation_context=operation_context, state=state)
        or is_erotic_roll
    )
    if mode in ('dual_stream_v2', 'single_prefix_v2') and need_intl_now and not z1_intl and 'intimate' not in seen_guides_set:
        intimate_body = _load_intimate_body(root)
        if intimate_body:
            delta['intimate_craft_guide'] = intimate_body
            newly_injected_guides.append('intimate')
    _high_arousal_now = False
    if cast:
        _heroines_here = [c for c in cast if c in PEOPLE]
        _bd_all_now = intl_now.get('body_dev') if isinstance(intl_now.get('body_dev'), dict) else {}
        _hit_zones_now = _detect_targeted_body_zones(turn_probe_text)
        if _heroines_here:
            _gaze_facets_map = {
                '沈知韫': (
                    '超薄黑丝包裹的修长小腿、纤细脚踝与玉足鞋尖微动',
                    '收腰衬衫领口绷紧的成熟饱满胸线、雪白锁骨与冷调幽兰香',
                    '高腰包臀裙/缎裙绷出的丰腴腰臀弧度、交叠腿根与衣料光泽',
                    '高挽盘发下的雪白后颈、耳垂潮红与掌权者威严松动瞬间',
                ),
                '苏婉青': (
                    '深领蕾丝下丰盈饱满的36D胸线、雪白深沟与细肩带勒痕',
                    '修身裙/吊带勾出的纤细软腰、丰盈圆润臀线与俯身弧度',
                    '暖甜沐浴体香、温润雪颈、泛红耳根与局促抿唇眼神',
                    '柔软裙摆下白皙匀称的小腿、凉拖脚踝与柔顺垂落发丝',
                ),
                '徐念薇': (
                    '冷白修长玉手、清瘦精致腕骨与指尖微动/颜料痕迹',
                    '高脚凳/裙摆下冷白修长美腿与收腰勾出的纤韧腰臀轮廓',
                    '散落碎发的冷白后颈、清瘦锁骨与清冽皂香/松节油气味',
                    '冷白瓜子脸上垂睫又抬眼的一瞬、眼尾微红与抿紧的唇线，清冷五官裂开一道缝（嘴硬紧绷时耳尖透红）',
                ),
            }
            _gaze_seed = len(history or new_history_only or ()) + int(delta.get('scene_turns_in_place') or 0)
            _focus_parts = []
            for _h in _heroines_here:
                if _h not in _gaze_facets_map:
                    continue
                _hbd = _bd_all_now.get(_h) if isinstance(_bd_all_now.get(_h), dict) else {}
                _top_z, _top_sc = '', 0
                for _z in save_store.BODY_ZONES:
                    _zsc = int(_hbd.get(_z, 0) or 0)
                    if _zsc > _top_sc:
                        _top_z, _top_sc = _z, _zsc
                _dev_facet = ''
                if _hit_zones_now:
                    for _hz in _hit_zones_now:
                        if int(_hbd.get(_hz, 0) or 0) >= 20 or _hz == save_store.HEROINE_SIGNATURE_ZONES.get(_h):
                            _dev_facet = _BODY_ZONE_GAZE_FACETS.get(_hz, '')
                            break
                if not _dev_facet and _top_z and (_top_sc >= 50 or (_top_sc >= 20 and _gaze_seed % 2 == 1)):
                    _dev_facet = _BODY_ZONE_GAZE_FACETS.get(_top_z, '')
                _chosen_facet = _dev_facet or _gaze_facets_map[_h][_gaze_seed % len(_gaze_facets_map[_h])]
                _eq_h_gaze = [e for e in ic.get_heroine_equipped_wardrobe_items(state, _h) if e.get('state') != 'removed']
                if _eq_h_gaze:
                    _w_match = None
                    if _hit_zones_now:
                        _w_match = next(
                            (e for e in _eq_h_gaze if ((e['item'].get('wardrobe') or {}).get('linked_zone') in _hit_zones_now)),
                            None,
                        )
                    _w_pick = _w_match or _eq_h_gaze[_gaze_seed % len(_eq_h_gaze)]
                    _wm_g = _w_pick['item'].get('wardrobe') or {}
                    _w_tags = '、'.join((_wm_g.get('sensory_tags') or ())[:2])
                    _chosen_facet = f"{_chosen_facet}＋此刻穿着「{_w_pick['item']['name']}」" + (f"（{_w_tags}）" if _w_tags else '')
                _focus_parts.append(f'{_h}（本幕优先切入角度：{_chosen_facet}）')
            _focus_str = '；'.join(_focus_parts)
            delta['pov_gaze_anchor'] = (
                '【第二人称「你」随身视距、轮换肉感显影与生理悸动】'
                '1) [N]与[A:徐志北]全程用第二人称「你」贴紧眼下机位、掌心温度与身体距离，[T:徐志北]用「我」；'
                f'2) 顺着俯视、平视或半蹲仰视的真实视线，把眼前美人的曼妙身段、衣料绷紧、肌肤光泽与禁欲身份反差写活写勾人（{_focus_str}；避免连续两幕重复同套比喻或只盯同一部位），同时自然写出你藏不住的生理悸动——目光黏在曲线上移不开、喉头发紧、小腹泛起躁意或近距贴触时下身不受控发烫发硬，与理智拉扯得越真越带感；'
                '3) 保持美人细腻饱满的视觉质感，不用「青筋」「骨节分明」「踝骨凸出个尖」「一屁股坐下」等枯涩出戏词。'
            )

            # 1) Direct targeted body-sensitivity enactment trigger when player touches/targets developed or signature zones
            _named_in_input = [h for h in _heroines_here if h in turn_probe_text]
            _target_heroines = _named_in_input or _heroines_here
            _trig_lines = []
            _triggered_pairs = set()
            if _hit_zones_now:
                for _h in _target_heroines:
                    _hbd = _bd_all_now.get(_h) if isinstance(_bd_all_now.get(_h), dict) else {}
                    _sig_z = save_store.HEROINE_SIGNATURE_ZONES.get(_h)
                    for _z in _hit_zones_now:
                        _sc = int(_hbd.get(_z, 0) or 0)
                        _lv = ic.body_dev_level(_sc)
                        _is_sig = (_z == _sig_z)
                        if _lv >= 1 or (_is_sig and (_sc >= 8 or intimate_active_now or need_intl_now)):
                            _z_lbl = save_store.BODY_ZONE_LABELS.get(_z, _z)
                            _star = '★招牌敏感带' if _is_sig else '已开发敏感带'
                            _lv_lbl = ic.BODY_DEV_LEVEL_LABELS.get(_lv, '初生敏感')
                            _cue = (_BODY_DEV_TIER_CUES.get(_z) or {}).get(_lv, '天生最怕此处被逗弄，骤然绷紧发烫、极易露怯失态')
                            if _lv >= 3:
                                _rule_s = '一触即溃级质变：哪怕隔衣轻碰或吐息贴近也会瞬间激起剧烈颤栗/腿软/濡湿与下意识贴蹭迎合，声线直接发颤破调，严禁写得冷静克制'
                                _high_arousal_now = True
                            elif _lv >= 2:
                                _rule_s = '条件反射先于理智：嘴上还没来得及拦，身体已先一步发软/蜷缩/泛湿并漏出压不住的抽气或轻吟，明显比未开发部位更难把持'
                                _high_arousal_now = True
                            elif _lv >= 1:
                                _rule_s = '敏感初开：比寻常部位快半拍发烫发酥、皮肤泛红、呼吸错拍，防线更易被撕开缺口'
                                if _is_sig:
                                    _high_arousal_now = True
                            else:
                                _rule_s = '招牌敏感初触：比其他部位更易骤然绷紧发红、呼吸骤乱'
                            _contrast_s = f'（{_HEROINE_SIGNATURE_CONTRAST[_h]}）' if (_is_sig and _h in _HEROINE_SIGNATURE_CONTRAST) else ''
                            _eq_zone_w = next(
                                (
                                    e for e in ic.get_heroine_equipped_wardrobe_items(state, _h)
                                    if e.get('state') != 'removed' and ((e['item'].get('wardrobe') or {}).get('linked_zone') == _z)
                                ),
                                None,
                            )
                            _wd_syn = ''
                            if _eq_zone_w:
                                _ew_item = _eq_zone_w['item']
                                _ew_tags = '·'.join(((_ew_item.get('wardrobe') or {}).get('sensory_tags') or ())[:2])
                                _wd_syn = f"｜隔衣联动：正穿着「{_ew_item['name']}」" + (f"({_ew_tags})" if _ew_tags else '') + "，隔料触碰放大敏感记忆"
                            _trig_lines.append(f'{_h}·{_z_lbl}[{_star}/{_lv_lbl}]：{_cue}；本轮必须兑现→{_rule_s}{_contrast_s}{_wd_syn}')
                            _triggered_pairs.add((_h, _z))
            if _trig_lines:
                delta['body_sensitivity_trigger'] = (
                    '【本轮精准命中已开发/招牌敏感带·强制生理兑现（严禁写数字）】'
                    + '；'.join(_trig_lines[:3])
                    + '。必须把该部位此刻的异常敏锐、失控反射与[T:]里对身体背叛的惊慌/贪恋写实写透。'
                )

            # 2) Daily/ambient body-memory undertow for Lv.2+ (score >= 50) zones not directly touched this turn
            _undertow_lines = []
            _option_hook_zones = []
            for _h in _heroines_here:
                _hbd = _bd_all_now.get(_h) if isinstance(_bd_all_now.get(_h), dict) else {}
                _hi_zones = sorted(
                    (
                        (int(_hbd.get(_z, 0) or 0), _z)
                        for _z in save_store.BODY_ZONES
                        if int(_hbd.get(_z, 0) or 0) >= 50 and (_h, _z) not in _triggered_pairs
                    ),
                    reverse=True,
                )
                if not _hi_zones:
                    continue
                _top_sc, _top_z = _hi_zones[0]
                _top_lv = ic.body_dev_level(_top_sc)
                _z_lbl = save_store.BODY_ZONE_LABELS.get(_top_z, _top_z)
                _tell = (_BODY_ZONE_DAILY_TELLS.get(_top_z) or {}).get(_top_lv, '')
                if _tell:
                    _undertow_lines.append(f'{_h}的{_z_lbl}已达「{ic.BODY_DEV_LEVEL_LABELS.get(_top_lv, "")}」：{_tell}')
                    _option_hook_zones.append(f'{_h}的{_z_lbl}')
            if _undertow_lines:
                _opt_hint = f'；段末B/C选项可顺势留出借{"/".join(_option_hook_zones[:2])}弱点试探或借位轻触的切口' if _option_hook_zones else ''
                delta['body_memory_undertow'] = (
                    '【高开发部位·日常身体记忆暗涌（克制渗透、不破坏当前正事节奏）】'
                    + '；'.join(_undertow_lines[:2])
                    + f'。即便本轮在谈正事或未直接亲密，只要你靠近、目光扫过或衣料动作轻擦，须自然带出1处极克制却藏不住的条件反射微破绽{_opt_hint}。'
                )

            # 3) One-shot breakthrough echo when a body zone just leveled up on the previous turn
            _just_lv_raw = intl_now.get('just_leveled_body_dev') if isinstance(intl_now.get('just_leveled_body_dev'), list) else []
            _lv_echo_parts = []
            for _jl in _just_lv_raw:
                if not isinstance(_jl, dict):
                    continue
                _jh = str(_jl.get('heroine') or '')
                _jz = str(_jl.get('zone') or '')
                _jnl = int(_jl.get('new_level', 0) or 0)
                if _jh in _heroines_here and _jz in save_store.BODY_ZONES and _jnl >= 1:
                    _jlbl = str(_jl.get('label') or save_store.BODY_ZONE_LABELS.get(_jz, _jz))
                    _jtier = ic.BODY_DEV_LEVEL_LABELS.get(_jnl, '')
                    _jcue = (_BODY_DEV_TIER_CUES.get(_jz) or {}).get(_jnl, '')
                    _lv_echo_parts.append(f'{_jh}的{_jlbl}刚破阶步入「{_jtier}」（{_jcue}）')
            if _lv_echo_parts:
                delta['body_dev_breakthrough'] = (
                    '【上幕敏感度破阶质变回响（本幕一次性高光，严禁泄数字/系统词）】'
                    + '；'.join(_lv_echo_parts[:2])
                    + '。本幕须用1～2处具象身体余韵或[T:]惊觉写出这道新门槛被推开后的前后反差（她自己都察觉这处再难回到从前的迟钝与克制）。'
                )

            # 4) 8-Slot Wardrobe Dynamic Enactment Hooks (Zone 2 only; zero Zone 0/1 KV impact)
            _just_eq_raw = intl_now.get('just_equipped_wardrobe') if isinstance(intl_now.get('just_equipped_wardrobe'), list) else []
            _je_lines = []
            _wd_spines = {
                '沈知韫': '端庄克制外壳与羞耻潮红剧烈反差',
                '苏婉青': '明艳含笑反撩下难掩纵容悸动',
                '徐念薇': '清冷孤傲骤绷、耳尖透红咬唇强撑',
            }
            for _je in _just_eq_raw:
                if not isinstance(_je, dict):
                    continue
                _jh = str(_je.get('heroine') or '')
                if _jh not in _heroines_here:
                    continue
                _js_lbl = save_store.WARDROBE_SLOT_LABELS.get(str(_je.get('slot') or ''), '衣饰')
                _jtags = '、'.join((_je.get('sensory_tags') or ())[:3])
                _je_lines.append(
                    f"{_jh}刚刚换上{_js_lbl}「{_je.get('name', '')}」"
                    + (f"（{_jtags}）" if _jtags else '')
                    + f"：须落笔初穿时的贴肤温差、松紧勒痕与{_wd_spines.get(_jh, '性格反差')}"
                )
            if _je_lines:
                delta['wardrobe_just_equipped'] = (
                    '【初穿首幕高光（一次性消费，严禁写回旧默认衣着）】' + '；'.join(_je_lines[:2]) + '。'
                )

            _concealed_lines = []
            _trait_rules_seen = []
            _trait_directives = {
                'blindfold': '盲视法则：视觉被彻底剥夺，严禁写“她看见你/目光直视”，必须放大脚步声、呼吸温差与未知触碰的惊颤',
                'hood_muffle': '头套闷哑法则：皮罩内热气回荡，她的[D:]台词必须带 [muffled, breathless] 闷哑破碎气音，严禁写成清晰敞亮发言',
                'open_crotch': '开档法则：底裤裆部开隙虚掩，亲密探入无需褪去底裤即可直接触及湿热深处',
                'collar_leash': '项圈牵引法则：贴颈微勒感持续存在，轻勾扣环或牵扯即可引发咽喉收紧与屈从微颤',
                'high_heel': '高跟张力法则：保留细跟敲地脆响与足弓高拱曲线（即便褪去外衣仍留高跟则反差翻倍）',
                'fragile': '易撕织物法则：极薄面料在粗重揉捏或拉扯下会发出紧绷微响乃至破口',
            }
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
                if (not _has_custom_outer) and _hidden_sexy and not intimate_active_now:
                    _hn_names = '、'.join(e['item']['name'] for e in _hidden_sexy[:2])
                    _concealed_lines.append(f"{_h}外穿端庄常服、衣下暗藏「{_hn_names}」")
                for _e in _active_eq:
                    _em = _e['item'].get('wardrobe') or {}
                    for _tr in (_em.get('traits') or ()):
                        if _tr in _trait_directives:
                            _line = f"{_h}·{_e['item']['name']}→{_trait_directives[_tr]}"
                            if _line not in _trait_rules_seen:
                                _trait_rules_seen.append(_line)
            if _concealed_lines:
                delta['wardrobe_concealed_tension'] = (
                    '【外正内骚·日常衣下暗涌（不打断正事节奏）】'
                    + '；'.join(_concealed_lines[:2])
                    + '。外人完全看不出端倪，仅在迈步、落座、交叠双腿或被你意味深长瞥视时，自然渗出1处只有你们两人心照不宣的衣下勒感或羞耻微颤。'
                )
            if _trait_rules_seen:
                delta['wardrobe_special_traits'] = (
                    '【当前衣饰物理与声演硬约束（必须严格兑现）】' + '；'.join(_trait_rules_seen[:4]) + '。'
                )
            # Anti-checklist first-sight daily outfit / proactive gifted wear hint (emitted once per scene/day, silent afterwards)
            _first_sight_bits = []
            _je_heroines = {str(x.get('heroine') or '') for x in _just_eq_raw if isinstance(x, dict)}
            for _h in _heroines_here:
                if _h in _je_heroines:
                    continue
                _res_fs = save_store.resolve_heroine_active_outfit(
                    state, _h, root=root, location=location, clock=clock,
                    daily_rotation_enabled=_daily_rot_sc,
                )
                if not _res_fs:
                    continue
                if _res_fs.get('auto_gifted_name'):
                    _first_sight_bits.append(f"{_h}今日特意挑了你送的「{_res_fs['auto_gifted_name']}」穿戴在身")
                elif _daily_rot_sc and _res_fs.get('is_first_sight') and not (_res_fs.get('context_kind') == 'outer' and str(_res_fs['base_set'].get('id') or '').endswith('_01')):
                    _first_sight_bits.append(f"{_h}今日常服换为「{_res_fs['base_set'].get('name', '')}」")
            if _first_sight_bits:
                delta['daily_outfit_first_sight'] = (
                    '【本幕衣着初见轻注（仅一次性，禁报菜名打卡）】'
                    + '；'.join(_first_sight_bits[:2])
                    + '。仅作场景一致底色，可在视线交汇或动作间隙自然轻带1笔，严禁开场逐件列清单。'
                )
        _pm_sens = _parse_panel_map((state or {}).get('panels', []))
        _wet_sens = intl_now.get('wetness') if isinstance(intl_now.get('wetness'), dict) else {}
        for _cname in cast:
            if _cname not in PEOPLE:
                continue
            _st_c = _pm_sens.get(_cname, {})
            _dm = re.match(r'-?\d+', str(_st_c.get('欲望', '0')))
            _om = re.match(r'-?\d+', str(_st_c.get('高潮', '0')))
            if (
                (int(_dm.group(0)) if _dm else 0) >= 50
                or (int(_om.group(0)) if _om else 0) >= 15
                or int(_wet_sens.get(_cname, 0) or 0) >= 40
            ):
                _high_arousal_now = True
                break
        if intimate_active_now or need_intl_now or _high_arousal_now:
            delta['sensual_pacing_lock'] = (
                '当前处于近距感官/亲密升温拍：'
                '1) 严禁写成平淡按摩流水账！本幕须对照intimate_heroine_acting_card打出至少1处让读者气血喷张的角色专属面具撕裂/权力反转/感官暴击高光([A]/[N]/[T]占≥65%)；'
                '2) 善用动静骤变（极慢悬停↔突袭狠顶/粗重揉捏）与qualitative_state中当下最高涨的欲望/湿润/高潮/部位开发刻度写出比上轮更深的失守递进(严禁泄数字)；'
                '3) [D:]严格贴合该女主专属声口、收束为受身体刺激打断的短句、压喘或半句强撑，严禁转入冷静多句商战/公事/家宴闲聊，声演须切入专属失守标签而非[measured]/[dry]。'
            )
            if _heroines_here:
                _acting_card = _build_intimate_heroine_acting_card(
                    _heroines_here,
                    pflags_now_delta.get('char_stage'),
                )
                if _acting_card:
                    delta['intimate_heroine_acting_card'] = _acting_card
    rhythm_hist = history or new_history_only
    prose_hint = analyze_recent_prose_rhythm(
        rhythm_hist,
        current_cast=cast,
        intimate_active=intimate_active_now,
    )
    if prose_hint:
        delta['fresh_detail_hint'] = prose_hint
    rhythm_cue = _pick_rhythm_variation_cue(
        rhythm_hist,
        scene_turns=scene_turns,
        intimate_active=intimate_active_now,
        has_surprise=bool(sd),
        has_breakout=bool(breakout_hint),
    )
    if not rhythm_cue and (intimate_active_now or _high_arousal_now) and not sd and not breakout_hint and cast:
        rhythm_cue = _pick_intimate_spark_cue(
            rhythm_hist,
            [c for c in cast if c in PEOPLE],
            scene_turns=scene_turns,
        )
    if rhythm_cue:
        delta['rhythm_cue'] = rhythm_cue
    mother_obs_cue = _pick_mother_obsession_cue(
        rhythm_hist,
        current_cast=cast,
        player_text=text,
        scene_turns=scene_turns,
        intimate_active=intimate_active_now,
        high_arousal=_high_arousal_now,
    )
    if mother_obs_cue:
        delta['mother_obsession_cue'] = mother_obs_cue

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

    if isinstance(memory_view, dict):
        scoped_block = {}
        if memory_view.get('shared_scene_memory'):
            scoped_block['shared_with_cast'] = memory_view['shared_scene_memory']
        if memory_view.get('actor_private_memory'):
            scoped_block['actor_private_with_host'] = memory_view['actor_private_memory']
        if memory_view.get('host_private_memory'):
            scoped_block['host_private_only'] = memory_view['host_private_memory']
        if scoped_block:
            if include_full_anchor or mode != 'dual_stream_v2':
                scoped_block['rule'] = (
                    '严格按知情分区引用：shared_with_cast可自然提及；'
                    'actor_private_with_host仅该角色与徐志北私下共知（禁当众对其他人说破）；'
                    'host_private_only仅徐志北私下知晓（在场NPC严禁察觉）。'
                )
            delta['scoped_memory'] = scoped_block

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
            'events': [{'kind': e['kind'], 'summary': e['summary']} for e in pending_echoes],
            'rule': _echo_rule,
        }

    shop_custom_query = sp.detect_shop_custom_request(text) if (preview_cost or {}).get('kind') == 'action' else None
    if shop_custom_query:
        shop_cat = sp.load_shop_catalog(root, optional=True)
        existing_shop_names = [it['name'] for it in shop_cat.get('items', [])]
        try:
            st_shop, _, _ = save_store.load_bundle(root)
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
        istate = sp.parse_intel_block(memory_text)
        held_intel = [
            {'id': it['id'], 'name': it['name'], 'targets': sorted(it['effects'].keys())}
            for it in cat.get('items', []) if it['id'] in istate['held']
        ]
        delta['cost_preview'] = preview_cost
        delta['resolution_policy'] = resolution_policy
        delta['output_contract'] = output_contract
        delta['held_intel'] = held_intel
        delta['director_context'] = sp.build_director_settlement_context(root, memory_text, director_roll=director_roll)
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

    elif mode == 'dual_stream_v2':
        heroines_here = [c for c in cast if c in save_store.HEROINES]
        lateral_hint = (
            '同场多位人物之间须自然留出至少1拍彼此直接接话、眼神暗递、替对方圆场或轻声拆台，切忌排队只朝徐志北发言。'
            if len(cast) >= 2 else ''
        )
        multi_hint = (
            '当前同地有两位以上女主在场，可按当前关系与防线自然提供暗触试探、避开视线、醋意周旋或高堕落共谋的选项（严守宿主主权，绝不强推）。'
            if len(heroines_here) >= 2 else ''
        )
        sel_text_now = selected.get('text', '') if isinstance(selected, dict) else ''
        action_blob = f"{text or ''}\n{sel_text_now or ''}"
        body_sensory_now = bool(_PLAYER_BODY_SENSORY_RE.search(action_blob))
        action_embodiment_now = bool(body_sensory_now or _PLAYER_ACTION_EMBODIMENT_RE.search(action_blob))
        intimate_voice_cue = (
            '亲密[D:]须边喘边说、把轻哼/抽气揉进词句缝隙，跨句号与感叹号(。/！)续句开头同样须重挂气喘/呻吟持续标签，严禁前句呻吟后句平静或用[pause]断气；'
            if intimate_active_now else ''
        )
        if cast:
            if body_sensory_now or intimate_active_now:
                acting_anchor = (
                    '演法锚点：开场先将player_input自然演成[A:徐志北]/[N]具体动作与第一手触感'
                    '（触及身体部位须直写部位实名、重量、软弹、温湿度与主角体感，性器官与性行为用直白粗俗口语词禁委婉），'
                    + intimate_voice_cue
                    + '再接入在场人物带着各自余绪与分寸的实时反应。'
                )
            elif action_embodiment_now:
                acting_anchor = (
                    '演法锚点：先将player_input自然演成[A:徐志北]/[N]具体动作与现场触感，全幕持续写出你的连带动作、生理悸动与零滤镜[T:徐志北]心声，'
                    '再顺势接出在场人物带着鲜活情绪、身份反差与暧昧张力的实时回应。'
                )
            else:
                acting_anchor = (
                    '演法锚点：先将player_input自然落进画面与你的动作/口语交锋，全幕保持[A:徐志北]连带动作、自然生理悸动与1～3条零滤镜[T:徐志北]心声在场，'
                    '同时让在场人物主动带出各自手头事、情绪余波、身份反差与明确互动钩子，绝不把主角写成后台指令工具人。'
                )
        else:
            acting_anchor = ''
        if intimate_active_now:
            tier_c = intl_now.get('active_costs') or sp.COSTS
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
            long_scene_exit = int(dir_now_d.get('scene_turns') or 0) >= 12
            aftercare_exit_cue = (
                '【事后收束出口】当前已完成释放整理或目标体倦临近外部事务，A档须提供自然收束亲密态、切回手头要务或转场[MOVE:登记地点]的体面出口，避免三项选项全困在原地亲密循环。'
                if (any_tidied_after_release or any_blackout_here or long_scene_exit) else ''
            )
            decision_clause = (
                f'文末完整单行---DECISION---后接PROMPT:与亲密节奏三档A:/B:/C:（当前处于亲密进行态，严禁强切回无关日常客套）：'
                f'A=缓拍温存/耳语挑逗/喘息照料或事后收束({tier_c["A"]}体力)；'
                f'B=肢体加深/换姿换区/动用情趣道具({tier_c["B"]}体力)；'
                f'C=强势压制/破防升级/高烈度冲刺({tier_c["C"]}体力)。{aftercare_exit_cue}{multi_hint}'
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
                    '逐行以[N]/[A:名]/[D:在场角色名]/[T:名]起头（不输出[D:徐志北]，全程以[A:徐志北]/[N]呈现主角连带动作、触感、生理悸动与追问，[T:徐志北]享有1～2条零滤镜心声；[D:名]只写纯台词无动作旁白或外层引号，用自然流利现代口语对话）。'
                    + voice_tier_cue + lateral_hint + acting_anchor + decision_clause
                )
        else:
            # Zone 0 already freezes line-tag syntax; Turn 2+ carries compact embodiment + speaker lock + dynamic cues.
            if style == 'natural':
                protag_cue = '顺戏流自然写2～4个来回的完整口语[D:徐志北](防呆≤10句、零标签)与全幕[A:徐志北]连带动作/生理悸动/1～3条零滤镜[T:徐志北]；'
            elif style == 'faithful':
                protag_cue = '允≤5句贴合原意的自然口语[D:徐志北](零标签)及全幕[A:徐志北]连带动作/生理悸动/1～2条[T:徐志北]；'
            else:
                protag_cue = '不输出[D:徐志北]，全程以[A:徐志北]/[N]呈现连带动作、生理悸动与1～2条[T:徐志北]；'
            if body_sensory_now or intimate_active_now:
                embody_cue = (
                    '开场先将player_input演成[A:徐志北]/[N]具身动作与部位实名触感（性描写用直白粗俗口语词禁委婉），'
                    + intimate_voice_cue
                    + '再接NPC实时反应；'
                )
            else:
                embody_cue = '先将player_input自然演成[A:徐志北]/[N]动作与体感，再顺势接出流利口语交锋与女主实时反应；'
            dyn_format = (embody_cue + protag_cue + voice_tier_cue + lateral_hint + decision_clause).strip()
            if dyn_format:
                delta['output_format'] = dyn_format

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
        if is_non_default or (scene_active and who in cast_set):
            attire_out[who] = {k: v for k, v in att.items() if k != 'outfit_ctx'}
    raw_traces = intl.get('traces') if isinstance(intl.get('traces'), dict) else {}
    traces_out = {who: tr for who, tr in raw_traces.items() if tr}
    keepsakes_out = [
        {k: ks[k] for k in ('id', 'owner', 'name', 'kind', 'method', 'condition', 'owner_aware') if k in ks}
        for ks in (intl.get('keepsakes') or ())
        if isinstance(ks, dict) and not ks.get('sealed')
    ]
    raw_ih = intl.get('inter_heroine') if isinstance(intl.get('inter_heroine'), dict) else {}
    ih_hot = {k: int(v) for k, v in raw_ih.items() if int(v or 0) > 0}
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
        ops = []
        if umode == 'deployable_device':
            ops.append({'code': 'deploy_item', 'item_id': it['id'], 'spot': '点位', 'hidden': True})
        else:
            ops.append({'code': 'use_item', 'item_id': it['id'], 'target': '在场角色或室内氛围'})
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
    dec = last.get('decision')
    if isinstance(dec, dict) and isinstance(dec.get('options'), list):
        opts = []
        for o in dec['options'][:3]:
            if isinstance(o, dict) and o.get('text'):
                oid = str(o.get('id') or '').strip()
                opts.append(f"{oid}:{str(o['text']).strip()[:24]}" if oid else str(o['text']).strip()[:24])
        if opts:
            brief['prev_options'] = opts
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
    return brief or None


def build_settlement_spec(root, state, projection, text, selected, resolved_op, intent_evidence,
                          preview_cost, runtime, memory_text, resolution_policy, output_contract,
                          operation_context, required_sources=(), intel_catalog=None, director_roll=None,
                          settlement_custom_rules=None, memory_view=None, history=None,
                          protagonist_style='natural'):
    """Build static-system + compact-user specification for background SUMMARY Tools.Chat.call."""
    root_p = Path(root)
    dir_ctx_full = sp.build_director_settlement_context(root, memory_text, director_roll=director_roll)
    channels_enum = list(dir_ctx_full.get('channels_enum') or sp.DIRECTOR_DEFAULT_CHANNELS.keys())
    channels_enum_json = json.dumps(channels_enum, ensure_ascii=False, separators=(',', ':'))

    sys_cache_key = (
        'settlement_sys_base_v7',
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
            'shame/depravity/ds/affection禁填徐承邺(死亡查岗_沉沦期填在场女主)；inspect_deployed允remote_cast结自慰/自渎类，余须在场；体力 ≤ 15 无括号强推禁C烈度_深度/重度；SYSTEM禁附事件/任务/物品。'
            '首次/首次核爆/同质化免疫/小憩限次/失眠防叠加/空耗惩罚/危险期由后端派生，只标基础事件。'
            '【三层判标】①纯礼仪照料(递水/挪椅/发夹勾挂无暧昧)→仅日常/好感，禁羞耻/刺激_物理/欲拒还迎；'
            '②香艳意外/走光/体香扑面/主动暧昧试探或商业探底→实标温和感官、心理破冰_暧昧试探或商业轨，禁避错空标；'
            '③实质越界/亲密→标C烈度_*、刺激_物理、堕落与高潮。'
            '多档标签判准速查（严禁自造白名单外标签）：'
            '心理破冰_暧昧试探(羞耻>70主动撩拨或香艳失态引羞窘-1，纯礼仪禁)、'
            'C烈度_轻度(挑逗/近压/亲密A轻触)、C烈度_中度(亲吻/隔衣贴合/轻敏触)、C烈度_深度(褪衣/敏带/口交限C)、C烈度_重度(性交/强破限C)；'
            '高潮_轻度累积(爱抚喘息)、高潮_中度累积(密集快感)、高潮_重度累积(临界未泄)、触发高潮_绝顶清算(仅正文实泄/潮吹才打)；'
            '刺激_视觉(走光/凝视)、刺激_嗅觉(贴颈/体香)、刺激_听觉(耳语/喘息)、刺激_物理(亲密抚触；礼仪扶人禁)；'
            '临界突破_魅力压迫(魅力破欲80)、临界突破_心理羞辱(羞辱破80)；'
            '解离保护(空洞解离)；确诊怀孕(限潜伏/已孕)；'
            '无意识被侵_苏醒发现(断电苏醒察觉)、耻感反弹_苏醒(失守反扑)、外射_体表面部(体外不进受孕)；'
            '消耗_轻微焦虑(心虚防备)、消耗_日常劳作(奔波/失眠)、消耗_剧烈抗拒(剧烈挣扎)；'
            'VIGILANCE（专指徐承邺监控；女主盘问/起疑禁打走mind_updates；外地无外传渠道禁目击/异常行迹）：目击确认(撞见)、异常行迹(向承邺侧露馅)、'
            '降警惕_轻度(缓疑)、降警惕_中度(圆场)、降警惕_深度(消痕)，余见白名单。\n'
            '4. conditions：付费action交完整7字段对象，intensity=category；npc限四登记角色(沈知韫/苏婉青/徐念薇/徐承邺)，无登记角色或仅配角(林秘书等)时npc写""且stress_signals=0；对照context.prev_turn_brief判断action_changed与effective_progress（仅新线索/态度实变/明确约定/转场/有效事件判true，寒暄客套判false）；'
            'breakout_triggered仅在触发破局时填精确键名("破局_日常冗余"/"破局_模式重复"/"破局_社交淤积"/"破局_张力淤积")否则[]；SYSTEM写""。\n'
            '5. clock：单调向前，首次第1天初始化；sleep.kind=overnight须连续>=6h跨夜至05:00~12:59且含正文evidence。\n'
            '6. memory：{"fact":"<=160字新因果或空串","anchor_ops":[],"chronicle_digest":""}。'
            'fact记长期因果（禁换行、不复述pending_facts）；'
            'anchor_ops（<=3条，仅跨幕持久约定/线索/秘密/质变，禁逐拍建milestone、常规imp<=3，无变化[]）：'
            '{"op":"add|supersede","kind":"promise|milestone|secret|clue|relationship","importance":1-5,"topic_key":"主题","keywords":["2~4词"],"replaces":["旧A"],"text":"<=100字","private_host":false,"known_by":["知情人"]} / '
            '{"op":"update","id":"A-号","text":"<=100字"} / {"op":"share","ids":["A-号"],"add_known_by":["知情人"]} / {"op":"resolve","id":"A-号","note":"<=40字"}（仅暗谋private_host:true；共历留当事人或省略自动继承）；'
            'chronicle_digest仅含chronicle_archive_request填{"public":"<=260字","views":{"角色":"<=140字"}}，禁泄密或K01。\n'
            '7. operation：requested非空未拒原样返回（拒写""在handoff说明）；空但含free_text_item_hint且正文确动用按hint补发；均无写""（正文误写动用禁补发，记quality_flags:"premature_item_use:<名>"）。同(group,target)禁重复标签。\n'
            '8. checks：禁增basis等未知键，仅intent/knowledge/action/pace四条单行依据，禁“已读取/通过/同上”。\n'
            '9. quality_flags：无问题[]；违括号显形/未授权反派滤镜/擅自代做重大决定或物理升级/选项同质化(对照prev_turn_brief.prev_options记"option_stagnation")简列（按context.protagonist_style核对：natural允2～4来回口语与1～3条[T:徐志北]，faithful≤5句，silent禁[D:徐志北]；连带动作/生理反应及对母占有念头不算代打或反派滤镜）；'
            '明显OOC对照persona_anchors记"persona_ooc:<角色>:<≤24字>"（严重崩坏、辈分倒置、或公事/日常中强人设降智成无能依附者/高好感女主台词彻底失去个人棱角趋同时必记；自然口语/反撩/[T:]心声及stage2/3纯粹私密亲密失守属正常勿误报）；'
            '暗线穿帮对照unlocked_secrets（INTEL-001=深圳走账/沈,INTEL-002=眼线/苏,INTEL-003=并购漏洞/承邺,SECRET-XNW-PAINTING=蒙布旧画/念薇）记"secret_premature_leak:<角色>:<≤24字>"（知情者自身[T:]不算穿帮）。\n'
            '10. 任务续接与道具增量：仅context.cost_preview.kind=="action"且(context.tasks.current空或status=="已完成")时，'
            '据task_whitelist_current续接1新任务入resolution.task：'
            '{"title":"短标题","target":"系统宿主|沈知韫|徐念薇|苏婉青","attr":"宿主限积分/经验值/商业嗅觉/体力，女主仅好感","value":大于当前且不超task_caps正整数,"tier":"small|medium|large","item_name":"2~10字实物名词","item_desc":"10~40字外观说明"}；否则""。禁凑任务。'
            '凡由operation执行的道具（含batch_item_actions）后端自动扣减交付，items严禁重复consume/archive；无资格禁add，余写[]；确需登记填{"entry":{"name":"名","action":"add|consume|archive",...},"evidence":"正文子串"}。\n'
            '11. 商业情报：正文明确亮牌动用held_intel时填resolution.intel_used={"id":"INTEL-00X","target":"合法对象","evidence":"正文子串"}，否则省略或""。\n'
            '12. 活体世界回响：仅action填resolution.director_echo（无变化省略/""）：'
            '{"new_thread":{"who":["名"],"topic":"<=28字","tension":"soft|hard"}或"","close_thread":"编号或""","clock_nudges":{"CLK_XXX":1或-1}或{},"used_channel":"媒介或\\"\\"","mind_updates":{"在场角色":{"mood":"<=32字","preoccupation":"<=36字","impression":"<=36字"}}}；'
            f'channels_enum={channels_enum_json}；mind_updates禁泄未解锁绝密或K01。\n'
            '13. 抉择兜底：foreground_decision_missing为false省略fallback_decision；true补{"prompt":"<=300字","options":[{"id":"A","text":"<=500字"},{"id":"B","text":"<=500字"},{"id":"C","text":"<=500字"}]}。\n'
            '14. resolution.scene_state（无变化省略/""）：仅隐私/子区/衣着/痕迹/女主暗流/部位开发/释放/贴身衣物/【商城定制】/赠礼拒收/画室旧画揭破或进出亲密态时填：'
            '{"intimate_active":bool,"privacy":"open_public|semi_open|thin_wall|under_cover|locked_private","sub_location":"<=48字","present_actors":["房内同席"],"attire_updates":{"女主":{"outfit":"名或default","state":"neat(整理/换衣)|disheveled(滑肩/散乱)|half_undressed(明确褪衣)|wet|torn"}},"trace_adds":{"女主":[{"kind":"吻痕|指印|潮红|发丝凌乱","desc":"<=60字","turns":4,"visible":true}]},"trace_clears":{"女主":["凌乱项"]},"inter_heroine_deltas":{"A->B":1或-1},"body_acts":{"女主":["oral|hand|chest|foot|core"]},"host_release":true,"gift_rejected":false,"npc_moves":{"场外角色":{"location":"徐家主宅|公司|大学|工作室|市中心顶层公寓","reason":"<=40字"}},"npc_arrivals":{"场外角色":{"eta_min":5-120,"reason":"<=40字"}},"keepsake_adds":[{"owner":"女主","name":"名","kind":"panties|stockings|bra|nightwear|accessory","method":"stolen|taken_intimate|gifted","condition":"fresh_warm|stained_damp|faded","desc":"<=60字"}],"keepsake_updates":[{"id":"KS-号","owner_aware":true,"condition":"stained_damp"}],"shop_adds":[],"unlock_secrets":["SECRET-XNW-PAINTING"]}'
            '（均可选；npc_moves仅正文借来电/消息交代场外角色改地；npc_arrivals仅正文已交代其正赶来本幕所在地时填eta_min；贴身衣物走keepsake_adds；shop_adds仅shop_custom_requested==true按context.shop_custom_rule填；念薇在场揭破旧画/画展填unlock_secrets:["SECRET-XNW-PAINTING"]）。\n'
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
    raw_mind_s2 = (state or {}).get('npc_mind') if isinstance((state or {}).get('npc_mind'), dict) else {}
    cast_mind_s2 = {}
    for cname in cast_s2:
        if cname not in raw_mind_s2 or not isinstance(raw_mind_s2.get(cname), dict):
            continue
        cm = raw_mind_s2[cname]
        entry_m = {
            'mood': cm.get('mood', ''),
            'preoccupation': cm.get('preoccupation', ''),
            'impressions': [it.get('text', '') for it in (cm.get('impressions') or []) if isinstance(it, dict) and it.get('text')],
        }
        res_v = int(cm.get('resentment') or 0)
        if res_v > 0:
            entry_m['resentment'] = res_v
        sk = str(cm.get('last_shift_kind') or '').strip()
        if sk:
            entry_m['last_shift_kind'] = sk
        cast_mind_s2[cname] = entry_m

    if isinstance(memory_view, dict):
        mem_store_ctx = {
            'active_anchors': _format_anchors_compact_lossless(memory_view.get('active_anchors_index', [])),
            'pending_facts': memory_view.get('pending_facts', []),
        }
        archive_batch = memory_view.get('chronicle_archive_batch') or []
    else:
        mem_store_ctx = {'active_anchors': [], 'pending_facts': []}
        archive_batch = []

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
    pflags_s2 = compute_zone1_persona_flags(state, memory_text)
    stage_labels_s2 = {
        'stage1': 'stage1初防(严守日常克制)',
        'stage2': 'stage2拉扯(允许半推半就与试探增多)',
        'stage3': 'stage3深陷(亲密态允许情感外露与主动互动，勿按初防误报OOC)',
    }
    role_identity_s2 = {
        '沈知韫': '40岁生母/代掌董事长·常住主宅',
        '苏婉青': '24岁大嫂/少奶奶·独居顶层公寓',
        '徐念薇': '23岁二姐/养姐(长志北3岁禁称妹妹)·校外工作室',
        '徐承邺': '25岁养兄/大哥(苏婉青之夫)·不知K01',
    }
    persona_anchors = {}
    for cname in cast_s2:
        if isinstance(vb_map, dict) and isinstance(vb_map.get(cname), dict):
            st_key = (pflags_s2.get('char_stage') or {}).get(cname, '')
            st_note = f'｜当前阶段:{stage_labels_s2.get(st_key, st_key)}' if st_key else ''
            id_note = f"{role_identity_s2[cname]}｜" if cname in role_identity_s2 else ''
            persona_anchors[cname] = f"{id_note}{vb_map[cname].get('style', '')}｜{vb_map[cname].get('daily_hint', '')}{st_note}"
    unlocked_s2 = sorted({
        str(x).strip()
        for x in (((state or {}).get('mechanics') or {}).get('secrets_unlocked') or ())
        if str(x).strip()
    })

    # Compact handoff context: vigilance position/hot targets, active cast buffs, latent pregnancy, prev turn brief
    vig_s2 = _parse_vigilance_state(memory_text)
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

    buff_map_s2, host_buffs_s2, zone_buffs_s2, _ = _extract_state_buffs_v3(state)
    loc_s2 = str((state or {}).get('location') or '')
    sub_loc_s2 = str(((state or {}).get('intimate') or {}).get('sub_location') or '')
    _, _, passive_aura_s2 = _collect_view_passive_auras(state, cast_s2, loc_s2, sub_location=sub_loc_s2)
    active_buffs_s2 = {}
    if host_buffs_s2:
        active_buffs_s2['系统宿主'] = [
            f"{b['name']}[{b.get('domain', 'proxy')}](剩{b['turns']}轮)" for b in host_buffs_s2
        ]
    zones_here_s2 = [z for z in zone_buffs_s2 if ic.zone_matches_scene(z, loc_s2, sub_loc_s2)]
    if zones_here_s2:
        active_buffs_s2['房间环境'] = [
            f"{z['name']}[{z.get('domain', 'stealth')}](剩{z['turns']}轮)" for z in zones_here_s2
        ]
    for cname in cast_s2:
        entries = [
            f"{b['name']}[{b.get('domain', 'sensual')}](剩{b['turns']}轮)"
            for b in (buff_map_s2.get(cname) or [])
        ]
        entries.extend(passive_aura_s2.get(cname) or [])
        if entries:
            active_buffs_s2[cname] = entries
    phys_s2 = (state or {}).get('physiology') if isinstance((state or {}).get('physiology'), dict) else {}
    latent_preg_s2 = [
        cname for cname in cast_s2
        if isinstance(phys_s2.get(cname), dict) and (
            phys_s2[cname].get('pregnancy_stage') == 'latent'
            or int(phys_s2[cname].get('latent_days_left') or 0) > 0
            or bool(phys_s2[cname].get('latent_until'))
        )
    ]
    prev_turn_brief = _build_prev_turn_brief(history)
    counters_s2 = (state or {}).get('counters') if isinstance((state or {}).get('counters'), dict) else (
        rr._counters(memory_text) if memory_text else {}
    )
    breakout_status_s2 = {
        k: int(v) for k, v in counters_s2.items()
        if (k.startswith('破局_') or k.startswith('冷却_破局')) and int(v or 0) > 0
    }
    mech_s2 = (state or {}).get('mechanics') if isinstance((state or {}).get('mechanics'), dict) else {}
    task_caps_s2 = {
        'attr_max': 100,
        '苏婉青_好感_max': 95 if bool(mech_s2.get('su_affection_85_unlocked')) else 85,
    }

    user_context = {
        'location': (state or {}).get('location'),
        'cast': cast_s2,
        'protagonist_style': normalize_protagonist_style(protagonist_style),
        'presence': (state or {}).get('presence', {}),
        'vigilance_brief': vig_brief_s2,
        'intimate': _compact_intimate_for_settlement((state or {}).get('intimate'), cast_s2),
        **({'cast_mind': cast_mind_s2} if cast_mind_s2 else {}),
        **({'persona_anchors': persona_anchors} if persona_anchors else {}),
        **({'unlocked_secrets': unlocked_s2} if unlocked_s2 else {}),
        **({'active_buffs': active_buffs_s2} if active_buffs_s2 else {}),
        **({'pregnancy_latent': latent_preg_s2} if latent_preg_s2 else {}),
        **({'breakout_status': breakout_status_s2} if breakout_status_s2 else {}),
        'panels': panels,
        **({'task_whitelist_current': _extract_task_whitelist_values(panels), 'task_caps': task_caps_s2, 'task_pacing_hint': '好感目标步进≥5（85+≥4）且优先轮换未饱和女主'} if can_issue_task else {}),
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
        **({'chronicle_archive_request': {
            'episodes': archive_batch,
            'rule': '请将以上最旧8幕浓缩写入 resolution.memory.chronicle_digest={"public":"<=260字公共纪要","views":{"角色名":"<=140字私密线(可选)"}}，严禁混写二人私密事件至public。',
        }} if archive_batch else {}),
    }
    free_text_hint = _build_free_text_item_hint(text, state, operation_context, preview_cost)
    if free_text_hint:
        user_context['free_text_item_hint'] = free_text_hint
    shop_custom_query = sp.detect_shop_custom_request(text) if (preview_cost or {}).get('kind') == 'action' else None
    if shop_custom_query:
        shop_cat_s2 = sp.load_shop_catalog(root, optional=True)
        existing_s2_names = [it['name'] for it in shop_cat_s2.get('items', [])]
        cur_grade_s2 = 'T1'
        try:
            st_s2, _, _ = save_store.load_bundle(root)
            existing_s2_names.extend(
                it.get('name', '') for it in ((st_s2.get('shop') or {}).get('dynamic_catalog') or [])
                if isinstance(it, dict) and it.get('name')
            )
            panels_s2 = st_s2.get('panels') or {}
            host_s2 = panels_s2.get('系统宿主') or {}
            biz_s2 = int(host_s2.get('商业嗅觉', 0) or 0)
            charm_s2 = int(host_s2.get('魅力', 70) or 70)
            dep_s2 = max((int((panels_s2.get(h) or {}).get('堕落', 0) or 0) for h in save_store.HEROINES), default=0)
            cur_grade_s2 = sp.host_unlocked_shop_grade(biz_s2, dep_s2, charm_s2)
        except Exception:
            pass
        user_context['shop_custom_requested'] = True
        user_context['shop_custom_query'] = shop_custom_query
        user_context['shop_unlocked_grade'] = cur_grade_s2
        user_context['shop_existing_names'] = list(dict.fromkeys(n for n in existing_s2_names if n))
        user_context['shop_custom_rule'] = (
            f'本轮已触发【商城定制】（诉求见 shop_custom_query，当前已解锁最高阶：{cur_grade_s2}）。'
            'shop_adds每项Schema：{"name":"名","grade":"T1-T4","category":"sensual|covert|daily","usage_mode":"gift|consumable_target|reusable_tool|deployable_device","price":4-180,"pack_qty":1-3,"desc":"说明","system_effect":""或"buff:名:1-4:L1|L2|L3:domain:scope:效"或"aura:名:L1|L2:效"或"deploy_device:camera|camera_pro|audio|aroma","preferred_by":["可选偏好女主"],"max_per_save":1-5}。'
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
            '若接收人明确拒收、当场推回或退还该礼物（并未收下），必须在 resolution.scene_state.gift_rejected 填 true；'
            '若已收下（含嘴硬半推半就收下或暂留手边）则省略或填 false。'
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
    if re.search(r'loudly|crying|sob|哭', lead, re.I):
        cont_tag = '[panting heavily, breathless]'
    elif re.search(r'exhausted|whisper|weak|faint', lead, re.I):
        cont_tag = '[panting softly, shaky breath]'
    else:
        prof_sp = _HEROINE_INTIMATE_PROFILES.get(speaker)
        cont_tag = prof_sp['retag'] if prof_sp else '[panting softly, breathless]'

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
    all_present = cast_set | {'徐志北'}
    non_holders_present = [p for p in all_present if p not in secret_holders]
    if secret_holders and 'K01' not in unlocked:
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
                    sig_hint = f'{spk}此刻绝不主动挑明或提及涉及「{owner}」的未解锁暗线（“{hit_str}”），保持既有分寸与留白，以无害日常自然岔开话题。'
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


_QUALITY_FLAG_DRIFT_RE = re.compile(
    r'^\s*(persona_ooc|secret_premature_leak)\s*[:：]\s*([^:：\n]{1,16})\s*[:：]?\s*(.*)$',
    re.I,
)


def _clean_preview_line(text):
    cleaned = strip_dialogue_subtext(str(text or ''))
    cleaned = _DRAMA3_XML_STRIP_RE.sub('', _ANY_VOICE_BRACKET_RE.sub('', cleaned))
    return re.sub(r'\s+', ' ', cleaned).strip()


def extract_settlement_review_signals(root, quality_flags, *, secrets_unlocked=()):
    """Extract Tier-2 review signals reported by Stage 2 quality_flags (persona_ooc / secret_premature_leak)."""
    if not isinstance(quality_flags, (list, tuple)) or not quality_flags:
        return []
    guard_reg = load_secret_guard_registry(root)
    reg_secrets = guard_reg.get('secrets') if isinstance(guard_reg, dict) else {}
    vb_map = guard_reg.get('voice_budgets') if isinstance(guard_reg, dict) else {}
    unlocked = {str(x).strip() for x in (secrets_unlocked or ()) if str(x).strip()}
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
                hint = f'{char}须回归「{style_txt}」底色：{daily_txt}'
                if reason:
                    hint += f'（避免：{reason}）'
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

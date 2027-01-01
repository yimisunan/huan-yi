"""Deterministic story accounting. Only RoundStore publishes its staged output."""
import base64
import copy
import json
from pathlib import Path
import re
import secrets
import shutil
import tempfile
import time
import round_runtime as rr
import save_store

COSTS = {'A': 2, 'B': 5, 'C': 8}
MIN_ACTION_COST = COSTS['A']
CUSTOM_RESERVE_COST = COSTS['C']
TASKS = '.round-runtime/story/tasks.json'
PURE_ITEM = re.compile(r'\s*使用恢复道具\s*[：:]?\s*(ITEM-\d+)(?:\s*[×xX*]\s*([1-9]\d*))?\s*[。！!]?\s*')
SHOP_ANCHOR = '【商城与回响状态】'
SHOP_CATALOG_DEFAULT = 'txt文件/系统商城目录.json'
SHOP_RECENT_LIMIT = 8
SHOP_ECHO_LIMIT = 8
SHOP_TIER_RANGES = {'low': (1, 20), 'mid': (21, 48), 'high': (49, 999999)}
SHOP_DYNAMIC_LIMIT = 30
SHOP_GRADES = ('T1', 'T2', 'T3', 'T4')
SHOP_GRADE_ORDER = {'T1': 1, 'T2': 2, 'T3': 3, 'T4': 4}
SHOP_GRADE_META = {
    'T1': {'label': 'T1 · 初阶微奇', 'short': 'T1 初阶', 'min_price': 4, 'max_price': 20, 'max_per_save': 5},
    'T2': {'label': 'T2 · 进阶秘物', 'short': 'T2 进阶', 'min_price': 22, 'max_price': 48, 'max_per_save': 3},
    'T3': {'label': 'T3 · 稀缺重器', 'short': 'T3 稀缺', 'min_price': 55, 'max_price': 95, 'max_per_save': 2},
    'T4': {'label': 'T4 · 终局禁物', 'short': 'T4 终局', 'min_price': 110, 'max_price': 180, 'max_per_save': 1},
}
SHOP_GRADE_T4_RE = re.compile(
    r'深渊禁|扭转全局|彻底压制|一举定局|绝杀筹码|核心把柄|致命黑料|绝对顺从|强制服从|全息中控|全知视界|抗反窃听|终局调教|深渊感官锁|顶级禁药|覆水沙漏|印象改写|记忆改写|条件反射烙印|时间滞缓'
)
SHOP_GRADE_T3_RE = re.compile(
    r'强效催情|烈性催情|深度催情|迷情药|媚药|发情|失神|强效催化|身理背叛|顶级秘药|费洛蒙|认知盲区|因果窥瞳|无线震动|跳蛋|项圈|贞操|调教套|支配契约|针孔|窃听|偷拍|监听|追踪器|隐蔽监控|微型摄像|扩香机|香薰机|拘束|手铐|束缚带|捆绑|情趣器具|高阶|稀缺|核心人脉|商业筹码|重磅筹码|暗中调查|彻底破防|心防崩溃'
)
SHOP_GRADE_T2_RE = re.compile(
    r'高定丝袜|暗纹丝袜|记忆丝袜|记忆织物|丝袜礼盒|真丝睡裙|睡裙礼盒|情趣|眼罩|寒渊玉轮|冰玉|公关礼盒|厚礼|定制礼盒|微醺|桃露|真言蜜露|催化滴剂|助兴喷雾|隔空共感|双生共感|幽声.*耳印'
)
_SHOP_NEGATION_RE = re.compile(
    r'(?:不带|不含|不会|绝不|不能|并不|不可|不直接|并非|绝非|不是|无任何|不具|不具备|未带|未含|没有|切勿|切莫|严禁|禁止|非电子)[^，。；、！？\r\n]{0,24}'
)
_REAL_DEPLOYABLE_RE = re.compile(
    r'监控|针孔|窃听|偷拍|嗅探|监听|追踪器|微型摄像|无线投屏|录音笔|拾音器|扩香机|香薰机|隐藏安装|隐蔽安装|布设装置'
)


def _strip_negated_clauses(text):
    return _SHOP_NEGATION_RE.sub('', str(text or ''))


VALID_SYSTEM_EFFECT_RE = re.compile(
    r'^(?:host_stamina:[1-9]\d{0,3}'
    r'|host_cap:stamina:[1-9]\d{0,2}(?::[^:\r\n|]{2,60})?'
    r'|host_endure:L[1-3]:[^:\r\n|]{4,60}'
    r'|host_vital:[1-9]\d{0,2}:L[1-3]:[^:\r\n|]{4,60}'
    r'|buff:[^:\r\n|]{2,12}:[1-4]:L[1-3]:(?:sensual|physiology|medical|stealth|proxy|mental):(?:actor|host|zone):[^:\r\n|]{4,60}'
    r'|buff:[^:\r\n|]{2,12}:[1-4]:(?:(?:L[1-3]):)?[^:\r\n|]{4,60}'
    r'|aura:[^:\r\n|]{2,12}:L[1-2]:[^:\r\n|]{4,60}'
    r'|deploy_device:(?:camera|camera_pro|audio|aroma))$'
)
_AURA_EFFECT_RE = re.compile(r'^aura:([^:\r\n|]{2,12}):(L[1-2]):([^:\r\n|]{4,60})$')

_HOST_CAP_GRADE_MAX = {'T1': 0, 'T2': 10, 'T3': 20, 'T4': 35}
_HOST_ENDURE_GRADE_MAX = {'T1': 0, 'T2': 1, 'T3': 2, 'T4': 3}
_HOST_VITAL_GRADE_MAX = {'T1': (0, 0), 'T2': (10, 1), 'T3': (15, 1), 'T4': (35, 2)}

_STAT_NON_VITAL_ATTR_PAT = (
    r'(?:属性|面板|数值|好感(?:度)?|羞耻(?:度)?|堕落(?:度)?|欲望(?:值)?|高潮(?:值|进度)?'
    r'|魅力|商业嗅觉|嗅觉|积分|经验(?:值)?|警惕(?:值|度)?)'
)
SHOP_FORBIDDEN_DYN_NON_VITAL_RE = re.compile(
    r'extend_duration|host_stamina'
    + r'|永久修改' + _STAT_NON_VITAL_ATTR_PAT
    + r'|(?:直接|立即|立刻|瞬间|一键|自动|必定|强制|无条件|永久|凭空|固定)\s*'
      r'(?:增加|提升|提高|加|涨|拉高|降低|减少|扣减|扣除|削减|清零|归零|拉满|加满|回满|回复|恢复|锁死|修改|改写|覆写|抹除|消除|刷取|暴涨).{0,6}' + _STAT_NON_VITAL_ATTR_PAT
    + r'|(?:清零|归零|拉满|加满|回满|回复|恢复|锁死|覆写|抹除|刷取|暴涨).{0,4}' + _STAT_NON_VITAL_ATTR_PAT
    + r'|(?:使用|服用|佩戴|携带|赠予|送出|饮用|涂抹|触发)后.{0,6}(?:即可|便可|就会|立刻|立即|直接)?(?:增加|提升|提高|涨|降低|减少|扣减|回复|恢复|清零|拉满|修改).{0,6}' + _STAT_NON_VITAL_ATTR_PAT
    + r'|' + _STAT_NON_VITAL_ATTR_PAT + r'\s*(?:直接|立即|立刻|瞬间|固定|自动|额外)?\s*[+＋\-－]\s*\d+'
    + r'|[+＋\-－]\s*\d+\s*(?:点|分|%)?' + _STAT_NON_VITAL_ATTR_PAT
    + r'|(?:增加|提升|提高|加|涨|拉高|降低|减少|扣减|扣除|回复|恢复|刷|送)\s*\d+\s*(?:点|分|%)?' + _STAT_NON_VITAL_ATTR_PAT
    + r'|' + _STAT_NON_VITAL_ATTR_PAT + r'(?:药水|神丹|丹药|药丸|修改器|增幅器|清零器|直充|加点卡)'
)


def _clamp_host_law_effect(raw_eff, grade):
    """Clamp host_cap / host_endure / host_vital effect strictly to grade bounds."""
    s = str(raw_eff or '').strip()
    g = str(grade or 'T1').strip().upper()
    if g not in SHOP_GRADE_ORDER:
        g = 'T1'
    cap_p = save_store.parse_host_cap_effect(s)
    if cap_p:
        delta, desc = cap_p
        max_d = _HOST_CAP_GRADE_MAX.get(g, 0)
        if max_d <= 0:
            g = 'T2'
            max_d = _HOST_CAP_GRADE_MAX['T2']
        clamped_d = max(5, min(max_d, delta))
        clean_desc = (desc or f'深渊法则拓展宿主体能上限+{clamped_d}')[:55]
        return (f'host_cap:stamina:{clamped_d}:{clean_desc}', g)
    end_p = save_store.parse_host_endure_effect(s)
    if end_p:
        _lv_s, lv_i, desc = end_p
        max_lv = _HOST_ENDURE_GRADE_MAX.get(g, 0)
        if max_lv <= 0:
            g = 'T2'
            max_lv = _HOST_ENDURE_GRADE_MAX['T2']
        clamped_lv = max(1, min(max_lv, lv_i))
        return (f'host_endure:L{clamped_lv}:{desc[:55]}', g)
    vit_p = save_store.parse_host_vital_effect(s)
    if vit_p:
        delta, _lv_s, lv_i, desc = vit_p
        max_d, max_lv = _HOST_VITAL_GRADE_MAX.get(g, (0, 0))
        if max_d <= 0 or max_lv <= 0:
            g = 'T3'
            max_d, max_lv = _HOST_VITAL_GRADE_MAX['T3']
        clamped_d = max(5, min(max_d, delta))
        clamped_lv = max(1, min(max_lv, lv_i))
        return (f'host_vital:{clamped_d}:L{clamped_lv}:{desc[:55]}', g)
    return ('', g)


def _is_forbidden_custom_shop_text(forbidden_scan_text, raw_eff):
    if SHOP_FORBIDDEN_DURATION_RE.search(forbidden_scan_text):
        return True
    if save_store.is_host_law_effect(raw_eff):
        return bool(SHOP_FORBIDDEN_DYN_NON_VITAL_RE.search(forbidden_scan_text))
    # 当 system_effect 已通过合规正则（buff:/aura:/deploy_device:）时，仅拦截真正数值修改器/直改口吻，
    # 不再误杀纯风味文案（如「佩戴后提升气质魅力」「舒缓疲劳恢复精力感」）。
    eff_s = str(raw_eff or '').strip()
    if eff_s and VALID_SYSTEM_EFFECT_RE.fullmatch(eff_s) and not eff_s.startswith('host_stamina:'):
        return bool(SHOP_FORBIDDEN_DYN_STRICT_RE.search(forbidden_scan_text))
    return bool(SHOP_FORBIDDEN_DYN_RE.search(forbidden_scan_text))


def _parse_aura_effect(eff):
    m = _AURA_EFFECT_RE.fullmatch(str(eff or '').strip())
    if not m:
        return None
    return (m.group(1).strip(), m.group(2).strip(), m.group(3).strip())


SHOP_FORBIDDEN_DURATION_RE = re.compile(
    r'(?:延长|冻结|缩短|设定|暂停|修改|刷新|重置|清除).{0,6}(?:持续时间|状态时间|时效|倒计时|冷却|体液锁定|BUFF)'
    r'|(?:无视|跳过|免除|取消|零).{0,4}(?:冷却|阶梯锁|破锁条件|上限|限制)'
)
_STAT_ATTR_PAT = (
    r'(?:属性|面板|数值|好感(?:度)?|羞耻(?:度)?|堕落(?:度)?|欲望(?:值)?|高潮(?:值|进度)?'
    r'|体力|精力|耐力|魅力|商业嗅觉|嗅觉|积分|经验(?:值)?|警惕(?:值|度)?)'
)
_PANEL_STAT_STRICT_PAT = (
    r'(?:属性|面板|数值|好感度|羞耻度|堕落度|欲望值|高潮值|高潮进度'
    r'|体力|积分|经验值|警惕值|警惕度)'
)
SHOP_FORBIDDEN_DYN_STRICT_RE = re.compile(
    r'extend_duration|host_stamina'
    + r'|永久修改' + _STAT_ATTR_PAT
    + r'|(?:直接|立即|立刻|瞬间|一键|自动|必定|强制|无条件|永久|凭空|固定)\s*'
      r'(?:增加|提升|提高|加|涨|拉高|降低|减少|扣减|扣除|削减|清零|归零|拉满|加满|回满|回复|恢复|锁死|修改|改写|覆写|抹除|消除|刷取|暴涨).{0,6}' + _STAT_ATTR_PAT
    + r'|(?:清零|归零|拉满|加满|回满|锁死|覆写|抹除|刷取|暴涨).{0,4}' + _STAT_ATTR_PAT
    + r'|(?:使用|服用|佩戴|携带|赠予|送出|饮用|涂抹|触发)后.{0,8}(?:即可|便可|就会|立刻|立即|直接|大幅|大量)?(?:增加|提升|提高|涨|降低|减少|扣减|回复|恢复|清零|拉满|修改).{0,6}' + _PANEL_STAT_STRICT_PAT
    + r'|(?:大幅|大量)(?:增加|提升|提高|降低|减少|回复|恢复).{0,4}' + _PANEL_STAT_STRICT_PAT
    + r'|' + _STAT_ATTR_PAT + r'\s*(?:直接|立即|立刻|瞬间|固定|自动|额外)?\s*[+＋\-－]\s*\d+'
    + r'|[+＋\-－]\s*\d+\s*(?:点|分|%)?' + _STAT_ATTR_PAT
    + r'|(?:增加|提升|提高|加|涨|拉高|降低|减少|扣减|扣除|回复|恢复|刷|送)\s*\d+\s*(?:点|分|%)?' + _STAT_ATTR_PAT
    + r'|' + _STAT_ATTR_PAT + r'(?:药水|神丹|丹药|药丸|修改器|增幅器|清零器|直充|加点卡)'
)
SHOP_FORBIDDEN_DYN_RE = re.compile(
    r'extend_duration|host_stamina'
    + r'|永久修改' + _STAT_ATTR_PAT
    + r'|(?:直接|立即|立刻|瞬间|一键|自动|必定|强制|无条件|永久|凭空|固定)\s*'
      r'(?:增加|提升|提高|加|涨|拉高|降低|减少|扣减|扣除|削减|清零|归零|拉满|加满|回满|回复|恢复|锁死|修改|改写|覆写|抹除|消除|刷取|暴涨).{0,6}' + _STAT_ATTR_PAT
    + r'|(?:清零|归零|拉满|加满|回满|回复|恢复|锁死|覆写|抹除|刷取|暴涨).{0,4}' + _STAT_ATTR_PAT
    + r'|(?:使用|服用|佩戴|携带|赠予|送出|饮用|涂抹|触发)后.{0,6}(?:即可|便可|就会|立刻|立即|直接)?(?:增加|提升|提高|涨|降低|减少|扣减|回复|恢复|清零|拉满|修改).{0,6}' + _STAT_ATTR_PAT
    + r'|' + _STAT_ATTR_PAT + r'\s*(?:直接|立即|立刻|瞬间|固定|自动|额外)?\s*[+＋\-－]\s*\d+'
    + r'|[+＋\-－]\s*\d+\s*(?:点|分|%)?' + _STAT_ATTR_PAT
    + r'|(?:增加|提升|提高|加|涨|拉高|降低|减少|扣减|扣除|回复|恢复|刷|送)\s*\d+\s*(?:点|分|%)?' + _STAT_ATTR_PAT
    + r'|' + _STAT_ATTR_PAT + r'(?:药水|神丹|丹药|药丸|修改器|增幅器|清零器|直充|加点卡)'
)
SHOP_CUSTOM_TAG_RE = re.compile(
    r'[【\[]\s*(?:商城定制|定制道具|商城进货|SHOP_CUSTOM|SHOP)\s*(?:[：:]([^】\]]*))?[】\]]',
    re.I,
)
_SHOP_BRACKET_SPAN_RE = re.compile(r'[（(]([^）)]*)[）)]')


def _visible_prose_messages(messages):
    """Return only externally visible messages (exclude unspoken kind=='thought' inner monologues)."""
    return [m for m in (messages or ()) if isinstance(m, dict) and m.get('kind') != 'thought']


def _operation_item_ids(operation):
    """Return active/deployed item IDs already handled by a structured operation (incl. batch_item_actions)."""
    ids = set()
    if not isinstance(operation, dict):
        return ids
    code = operation.get('code')
    if code == 'batch_item_actions':
        for sub in (operation.get('actions') or ()):
            if isinstance(sub, dict):
                ids.update(_operation_item_ids(sub))
        return ids
    if code in ('transfer_item', 'use_item', 'deploy_item', 'retrieve_item', 'inspect_deployed', 'use_recovery_item'):
        iid = str(operation.get('item_id') or '').strip()
        if iid:
            ids.add(iid)
    return ids


def _filter_operation_duplicate_items(items, operation, *, items_raw='', engine=None):
    """Drop redundant resolution.items consume/archive entries already handled by body['operation']."""
    if not isinstance(items, list) or not items:
        return items, []
    op_ids = _operation_item_ids(operation)
    if not op_ids:
        return items, []
    kept = []
    skipped = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get('entry'), dict):
            entry = item['entry']
            if entry.get('action') in ('consume', 'archive'):
                iid = str(entry.get('id') or '').strip()
                if not iid and engine is not None and items_raw and isinstance(entry.get('name'), str) and entry['name'].strip():
                    blk = engine._find_item_block(items_raw, name=entry['name'].strip())
                    if blk:
                        m_id = re.search(r'【道具ID】：(ITEM-\d+)', blk['block'])
                        if m_id:
                            iid = m_id.group(1)
                if iid and iid in op_ids:
                    skipped.append(iid)
                    continue
        kept.append(item)
    return kept, skipped


_GIFT_RETURN = re.compile(r'退还|退回|还给|推了?回|推还|塞回|原封不动.{0,4}推')
_GIFT_PENDING = re.compile(r'暂存|暂留|暂放|暂时|代管|代收|保管|先放|先搁|先存|留在手边|暂且|回头再说')
_GIFT_NO = re.compile(r'拒收|拒绝.{0,6}(?:礼|收|接)|不(?:愿|能|肯|想|会|要)?收|不(?:愿|肯|想)?接|没(?:有)?(?:接|收)|未(?:接|收)|拿回去|收回去|别拿|不要这|谢绝')
_GIFT_YES = re.compile(r'收下|收了|接过|接下|接住|揣进|放进(?:包|抽屉|衣柜)|收入(?:包|怀中)|收进')
_GIFT_WORN = re.compile(r'穿上|换上|戴上|套上|穿好|系上|佩戴上')
_GIFT_NO_WEAR = re.compile(r'(?:不|没|没能|没有|未|拒绝|别|等会儿再|回头再|明天再).{0,3}(?:穿|戴|换|套)|脱下|摘下')


def _gift_outcome(op, scene_state, events, messages, *, item_name='', require_name=False, present=None, candidates=None):
    import injection_core as ic_mod
    who = op.get('recipient')
    cid = str(op.get('item_id') or 'TARGET-0').strip()
    tags = set(((events or {}).get('affection_events') or {}).get(who) or ())
    blocked = bool((scene_state or {}).get('gift_rejected') or tags & {'阻止侵犯_成功', '强逼胁迫'})
    if candidates is None:
        cand_list = [{
            'id': cid,
            'name': str(item_name or op.get('item_id') or '').strip(),
            'recipient': who,
        }]
    else:
        cand_list = list(candidates)
    parsed = ic_mod.parse_garment_prose_events(
        messages,
        target_heroine=who,
        candidates=cand_list,
        present=present,
        require_name=require_name,
    )
    st_c = (parsed.get('items') or {}).get(cid) or {}
    hits = [
        {
            'message_index': ev.get('message_index', 0),
            'evidence': ev.get('quote', ''),
            'quote': ev.get('quote', ''),
            'result': ev.get('event', ''),
        }
        for ev in (st_c.get('evidence') or ())
    ]
    accepted = bool(st_c.get('accepted'))
    worn_in_scene = bool(st_c.get('worn_in_scene'))
    final_worn = bool(st_c.get('final_worn'))
    removed_in_scene = bool(st_c.get('removed_in_scene'))
    returned = bool(st_c.get('returned'))
    rejected = bool(st_c.get('rejected'))
    pending = bool(st_c.get('pending'))

    if returned:
        status = 'returned'
    elif blocked or rejected:
        status = 'conflict' if (accepted or worn_in_scene) else 'rejected'
    elif pending:
        status = 'pending'
    elif worn_in_scene and final_worn:
        status = 'worn'
    elif worn_in_scene and not final_worn:
        # Wore it in scene, then took it off before scene end: accepted into wardrobe, worn once, not currently worn
        status = 'accepted'
    elif accepted:
        status = 'accepted'
    else:
        status = 'unconfirmed'
    return dict(
        item_id=op.get('item_id'),
        item_name=item_name or op.get('item_id'),
        recipient=who,
        result=status,
        evidence=hits,
        transferred=status in ('accepted', 'worn'),
        equipped=False,
        worn_in_scene=worn_in_scene and status in ('accepted', 'worn'),
        final_worn=final_worn and status == 'worn',
        removed_in_scene=removed_in_scene,
    )


def _is_transfer_gift_rejected(op, scene_state, events, messages, *, coy_chars=None, engine=None, target_passive=0):
    if not isinstance(op,dict) or op.get('code') != 'transfer_item':
        return False
    return not _gift_outcome(op,scene_state,events,messages)['transferred']


def detect_shop_custom_request(text):
    """Detect explicit in-story custom shop restock tag (e.g. 【商城定制】) and return trimmed query or None."""
    if not isinstance(text, str) or not text.strip():
        return None
    m = SHOP_CUSTOM_TAG_RE.search(text)
    if not m:
        return None
    # Prefer enclosing parenthesis containing the tag so surrounding dialogue isn't lost or noisy.
    for bm in _SHOP_BRACKET_SPAN_RE.finditer(text):
        if bm.start() <= m.start() and m.end() <= bm.end():
            inner = SHOP_CUSTOM_TAG_RE.sub(lambda mm: (mm.group(1) or '').strip(), bm.group(1)).strip(' ：:，,。！？!')
            if inner:
                return re.sub(r'\s+', ' ', inner)[:180]
    inline = (m.group(1) or '').strip()
    after = text[m.end():].strip()
    merged = ' '.join(p for p in (inline, after) if p).strip() or text.strip()
    merged = SHOP_CUSTOM_TAG_RE.sub('', merged).strip(' ：:，,。！？!')
    return re.sub(r'\s+', ' ', merged)[:180] or '定制贴合当前局面的道具'
INTEL_ANCHOR = '【商业情报与杠杆状态】'
INTEL_CATALOG_DEFAULT = 'txt文件/商业情报目录.json'
DIRECTOR_ANCHOR = '【世界导演状态】'
DIRECTOR_CATALOG_DEFAULT = 'txt文件/世界变故库.json'
DIRECTOR_SEED_LIMIT = 3
DIRECTOR_PACING_MODES = ('slow', 'standard', 'frequent')


def normalize_director_pacing(val):
    s = str(val or '').strip().lower()
    return s if s in DIRECTOR_PACING_MODES else 'standard'


DIRECTOR_DEFAULTS = {
    'status': 'active',
    'catalog': DIRECTOR_CATALOG_DEFAULT,
    'base_prob': 0.08,
    'max_prob': 0.85,
    'stagnation_curve': [0.04, 0.14, 0.28, 0.44, 0.60, 0.75],
    'global_cooldown': 1,
    'soft_cooldown_penalty': 0.25,
    'tier_weights': {'tier1': 50, 'tier2': 38, 'tier3': 12, 'tier4': 22},
    'scene_exit_threshold': 3,
    'track_weights': {'thread_spark': 45, 'offstage_clock': 30, 'preset_beat': 25},
    'max_active_threads': 5,
    'max_thread_age': 12,
    'channel_cooldown_window': 4,
    'motif_cooldown_window': 4,
    'heroine_spark_ratio': 0.45,
    'rare_gate_spark_ratio': 0.15,
    'early_door_catch_weight_mult': 0.35,
    'clock_tick_interval': 3,
    'heroine_pity_turns': 3,
    'heroine_beat_cooldown': 1,
    'erotic_category_cooldown': 2,
    'pacing_presets': {
        'slow': {'heroine_pity_turns': 5, 'heroine_beat_cooldown': 2, 'erotic_category_cooldown': 3, 'heroine_prob_mult': 0.75},
        'standard': {'heroine_pity_turns': 3, 'heroine_beat_cooldown': 1, 'erotic_category_cooldown': 2, 'heroine_prob_mult': 1.0},
        'frequent': {'heroine_pity_turns': 2, 'heroine_beat_cooldown': 1, 'erotic_category_cooldown': 1, 'heroine_prob_mult': 1.35},
    },
}
DIRECTOR_VALID_PEOPLE = ('沈知韫', '徐念薇', '苏婉青', '徐承邺', '徐志北')
DIRECTOR_DEFAULT_CHANNELS = {
    'phone_msg': '手机来电/微信/推送消息',
    'door_visit': '敲门/突然来访/门外闯入',
    'object_trace': '物件遗落/票据/衣着痕迹/随身小物',
    'sensory_slip': '气味/余温/声响/神态走神',
    'third_party': '管家/同事/邻里/第三方转述',
    'schedule_clash': '行程变卦/时间压缩/设备故障/天气突变',
    'conversation_twist': '口误/旧话重提/试探反问/话题转折',
    'offstage_ripple': '跨城信物/场外暗流余波',
}
WEEKDAYS = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')
PASSIVE_TARGETS = ('沈知韫', '苏婉青', '徐念薇')
PASSIVE_LEVELS = (
    {'level': 0, 'tag': 'Lv.0', 'name': '凡人体质', 'cost': 0, 'effect': '无被动增益；越界面临正常防御或反击'},
    {'level': 1, 'tag': 'Lv.1', 'name': '洞察之瞳', 'cost': 20, 'effect': '解锁本人心声开关与两段反馈回看（心声仅玩家可见）；羞耻>70心理破冰额外降1，天平押注免费+8。'},
    {'level': 2, 'tag': 'Lv.2', 'name': '认知欺诈滤镜', 'cost': 50, 'effect': '心理破冰窗口延展至羞耻>55；半公开/偷情暗触试探瞬羞+6；私下澄清具体误会可恢复该次损失；天平预判升至+10。'},
    {'level': 3, 'tag': 'Lv.3', 'name': '心防瓦解', 'cost': 90, 'effect': '有效亲密湿润+20%、部位开发+15%、交权主导+4；私密放宽大胆衣橱与快探/微信心防；可微调已确认偏好；天平押注+8且预判升至+12。'},
    {'level': 4, 'tag': 'Lv.4', 'name': '深渊支配', 'cost': 150, 'effect': '锁门且天平≥+16或堕落≥30开放私密主导与来电接回；私密自然应允同步即降同频门槛至65；SHAME_15衰减优待×0.8；押注免高羞压制且预判升至+15；激活深渊条件反射声演。'},
)

HOST_SKILLS = (
    {'id': 'biz_mastery', 'name': '商战统御', 'track': '商业线', 'cost': 60, 'effect': '商业轨积分/经验+15%且嗅觉+2（满80折算+3分/+3经）；杠杆与公关门槛降至45、护盾4次且压警惕至14；强势/破防押注威压+4；凭单据提前核价。'},
    {'id': 'social_insight', 'name': '局势斡旋', 'track': '社交控场', 'cost': 45, 'effect': '任务积分/经验+15%；公开/半公开权力天平位阶折减由-25缓至-18，多人/公开押注+6；余温照料多消3点芥蒂；解锁局势研判与接手/另约提案。'},
    {'id': 'stealth_cover', 'name': '暗线风声掩护', 'track': '隐秘反侦察', 'cost': 60, 'effect': '非目击警惕×0.75、全局警惕衰减+1/h、装置暴露增速减半；隔墙/遮掩亲密声响风险压减25%、高警戒押注+6；独处收好痕迹可免一次无依据猜测（目击仍有效）。'},
    {'id': 'vitality_pacing', 'name': '精力调息统筹', 'track': '节奏续航', 'cost': 50, 'effect': '非亲密跨整点回体+6/h(封顶30)、亲密耐力+12/h；短休≥30分钟额外+15体力；释放耗耐-2、连战免+3惩罚、不应期封顶1轮；透支稳场押注耗耐8→6。'},
)


ITEM_BUDGET_BASE = 100
ITEM_BUDGET_FIRST_GAIN = 30
ITEM_BUDGET_STEP = 20
ITEM_BUDGET_CAP = 500
ITEM_BUDGET_COST_BASE = 40
ITEM_BUDGET_COST_STEP = 25
ITEM_BUDGET_MAX_LEVEL = 20

FUSION_FEES = {
    'T1': (5, 0),
    'T2': (15, 10),
    'T3': (35, 25),
    'T4': (70, 50),
}  # (points, exp) per target fused grade

ABYSS_TEMPER_COSTS = {
    'focus_wager': 35,
    'zone_imprint': 45,
    'refresh_spec': 30,
}

CONCIERGE_SERVICES = {
    'clear_room': {
        'id': 'clear_room',
        'name': '黑卡清场借口',
        'base_price': 35,
        'daily_limit': 1,
        'desc': '由私人助理与物业出面支开当前地点闲杂人等（持续 3 回合：非目击警惕增速 ×0.7、隔墙声响风险 -30%）。',
    },
    'trace_cleanup': {
        'id': 'trace_cleanup',
        'name': '痕印紧急善后',
        'base_price': 30,
        'daily_limit': 1,
        'desc': '即时送达高奢遮瑕、丝巾与替换衣饰，清除指定同场女主可见非永久吻痕/水痕/凌乱并恢复仪容端庄。',
    },
    'secret_parcel': {
        'id': 'secret_parcel',
        'name': '私密试衣包裹暗递',
        'base_price': 45,
        'daily_limit': 1,
        'desc': '以黑卡匿名礼盒将她私人衣橱中指定衣饰悄然送抵其房中，预约下次独处换穿并提前点燃隐秘期待。',
    },
}


def fusion_fee_for_grade(grade):
    g = str(grade or 'T1').strip().upper()
    return FUSION_FEES.get(g, FUSION_FEES['T1'])


def item_budget_milestones(level):
    lv = max(0, min(ITEM_BUDGET_MAX_LEVEL, int(level or 0)))
    return {
        'extra_vigor': 15 if lv >= 10 else (8 if lv >= 3 else 0),
        'vigor_cap_single': 65 if lv >= 10 else (60 if lv >= 3 else 50),
        'refractory_trim': 1 if lv >= 6 else 0,
        'overflow_to_vigor': 15 if lv >= 10 else 0,
    }


def item_budget_cap(level):
    """Recovery-budget ceiling for an upgrade level (0..20, cap 500)."""
    level = max(0, min(ITEM_BUDGET_MAX_LEVEL, int(level or 0)))
    if level == 0:
        return ITEM_BUDGET_BASE
    if level == 1:
        return ITEM_BUDGET_BASE + ITEM_BUDGET_FIRST_GAIN
    if level >= ITEM_BUDGET_MAX_LEVEL:
        return ITEM_BUDGET_CAP
    return min(ITEM_BUDGET_CAP, ITEM_BUDGET_BASE + ITEM_BUDGET_FIRST_GAIN + ITEM_BUDGET_STEP * (level - 1))


def item_budget_next(level):
    """Next upgrade step for a level: {level, gain, cost, free, milestone}, or None when capped."""
    level = max(0, min(ITEM_BUDGET_MAX_LEVEL, int(level or 0)))
    if level >= ITEM_BUDGET_MAX_LEVEL:
        return None
    if level == 0:
        return {'level': 1, 'gain': ITEM_BUDGET_FIRST_GAIN, 'cost': 0, 'free': True}
    nxt_lv = level + 1
    gain = item_budget_cap(nxt_lv) - item_budget_cap(level)
    if nxt_lv <= 10:
        cost = ITEM_BUDGET_COST_BASE + ITEM_BUDGET_COST_STEP * (nxt_lv - 2)
    else:
        cost = 270 + 30 * (nxt_lv - 11)
    out = {'level': nxt_lv, 'gain': gain, 'cost': cost, 'free': False}
    ms_note = {
        3: '解锁：恢复剂额外回亲密耐力 +8',
        6: '解锁：恢复剂同步缩短不应期 -1 轮',
        10: '解锁：恢复剂额外回耐力 +15 且溢出回体转耐力',
    }.get(nxt_lv)
    if ms_note:
        out['milestone'] = ms_note
    return out


def item_budget_level(st_obj):
    return max(0, min(ITEM_BUDGET_MAX_LEVEL, int((((st_obj or {}).get('mechanics') or {}).get('item_budget_level')) or 0)))


ACHIEVEMENTS = {
    'outside_frame': ('站到画外', '徐念薇', ('trial_hung','changed_view','verified')),
    'draft_counts': ('草稿也算数', '沈知韫', ('adopted','aware')),
    'two_settings': ('两副碗筷', '苏婉青', ('private_invite','attended','alone')),
    'remembered': ('不用从头猜', '', ('prior','adjusted','confirmed')),
    'both_done': ('两件事都办妥', '', ('delivered','protected')),
    'resume': ('还照刚才那样', '', ('brief_pause','mutual','continued')),
    'abyss_mastery': ('深渊主宰', '', ('lv4_unlocked',)),
    'synced_peak': ('同频坠落', '', ('synced_climax',)),
    'thrill_escape': ('虎口偷欢', '', ('high_risk_intimate','not_caught')),
    'triple_sensitive': ('浑身皆敏', '', ('sensitive_threshold',)),
    'scare_accomplice': ('险孕共犯', '', ('scare_resolved',)),
    'heart_unsealed': ('高墙初裂', '', ('aff_ready','dep_ready')),
}
MILESTONE_ACHIEVEMENTS = frozenset({
    'abyss_mastery', 'synced_peak', 'thrill_escape', 'triple_sensitive', 'scare_accomplice', 'heart_unsealed',
})
SPECIALIZATIONS = {
    'hold': ('临界维持',80,'维持临界，按彼此的示意再放慢一档'),
    'compare': ('反差拿捏',100,'压近半寸点破她人前体面与人后失态的反差，逼她亲口承认刚才的动摇'),
    'swap': ('攻守易形',120,'反手放轻力道交出半拍节奏，低声试探她愿不愿意主动贴近迎合'),
}


def _split_cluster_inputs(raw_input):
    """Split merged cluster_seal inputs ('第1拍：...\n第2拍：...') into per-beat stripped strings."""
    txt = str(raw_input or '').strip()
    if not txt:
        return []
    parts = [p.strip() for p in re.split(r'(?:^|\n)第\d+拍[：:]\s*', txt) if p.strip()]
    out = [p.strip(' （）()。') for p in parts if p.strip(' （）()。')]
    whole = txt.strip(' （）()。')
    if whole and whole not in out:
        out.append(whole)
    return out
SPECIALIZATION_EFFECTS = {
    'hold': '反锁私密慢燃/悬停即生效（无需背模板）：宿主临界增速再减半，女主边缘悬停额外瞬羞+5、湿润+5。',
    'compare': '商战/核单押注+8；私密/半公开借人前体面与人后破绽反差施压，额外瞬羞+8、破防押注+6。',
    'swap': '反锁私密亲密中诱发她主动贴近/侍奉或交出节奏时，额外主导+2、欲望+4、瞬羞+6，破防押注+6。',
}


def record_achievement(state, code, actor, goal, turn, **facts):
    """Only called by trusted result handlers. No second economic reward."""
    if code not in ACHIEVEMENTS or actor not in save_store.HEROINES or not save_store._progress_key(goal):
        return False
    name, owner, required = ACHIEVEMENTS[code]
    if (owner and actor != owner) or type(turn) is not int or turn < 1 or any(facts.get(k) is not True for k in required):
        return False
    if code == 'both_done' and (not facts.get('delivery_id') or not facts.get('protection_id')
            or facts['delivery_id'] == facts['protection_id']):
        return False
    rows = state['mechanics']['achievements']
    if any((r['id'],r['actor'],r['goal']) == (code,actor,goal) for r in rows):
        return False
    rows.append(dict(id=code, actor=actor, goal=goal, round=turn))
    return True


def growth_view(state):
    mech = state['mechanics']
    spec = mech['specializations']
    active = spec['equipped'] or spec.get('trial','')
    return dict(
        records=[
            dict(r, name=ACHIEVEMENTS[r['id']][0], category='milestone' if r['id'] in MILESTONE_ACHIEVEMENTS else 'visit')
            for r in mech['achievements'] if r['id'] in ACHIEVEMENTS
        ],
        locked=bool(spec.get('locked')),
        free=not spec.get('tried'),
        choices=[
            dict(
                id=k, name=n, cost=c, owned=k in spec['owned'], active=active==k,
                effect=SPECIALIZATION_EFFECTS.get(k, ''),
                snippet=text if active==k and not spec.get('used') else '',
            )
            for k,(n,c,text) in SPECIALIZATIONS.items()
        ],
    )


def specialize(service, body):
    with service.store._locked():
        guard = _guard_deterministic_tx(service,body,{'request_id','base_revision','save_epoch','mode','spec_id'},'横向专精')
        if guard['replayed']:
            return dict(status='committed',receipt=guard['receipt'],replayed=True)
        key, mode = body['spec_id'], body['mode']
        if not isinstance(key,str) or key not in SPECIALIZATIONS or mode not in ('try','buy','equip'):
            raise rr.RoundError('专精或操作无效')
        state, memory, recent = save_store.load_bundle(service.root,guard['files'])
        spec = state['mechanics']['specializations']
        host = state['panels']['系统宿主']
        before = host['经验值']
        price = SPECIALIZATIONS[key][1] if mode=='buy' else 0
        if mode=='buy':
            if key in spec['owned'] or before < price:
                raise rr.RoundError('已掌握或经验不足')
            spec['owned'].append(key)
            host['经验值'] -= price
            if spec.get('trial')==key:
                spec.pop('trial'); spec.pop('used',None)
                spec['equipped']=key
        else:
            if spec.get('locked'):
                raise rr.RoundError('本场已准备，转场或过夜后可换')
            if mode=='try':
                if spec.get('tried') or key in spec['owned']:
                    raise rr.RoundError('已试用或已掌握')
                spec.update(tried=True,trial=key,equipped='')
            elif key in spec['owned']:
                spec['equipped']=key
                spec.pop('trial',None); spec.pop('used',None)
            else:
                raise rr.RoundError('尚未掌握')
            spec['locked']=True
        with tempfile.TemporaryDirectory(prefix='work-',dir=service.store.runtime) as name:
            stage=Path(name)
            for filename,raw in guard['files'].items():
                if raw is not None:
                    rr._atomic(stage/filename,raw)
            save_store.save_bundle(stage,state,memory,recent)
            receipt=_publish_deterministic_stage(service,guard,stage,dict(kind='specialize',spec_id=key,mode=mode,
                cost_exp=price,exp_before=before,exp_after=host['经验值']))
        return dict(status='committed',receipt=receipt,replayed=False)


def _settle_visits(state, body, parsed, facts, moved):
    """Use ordered onstage results only. Dialogue establishes a choice, never a completed action."""
    clock = state['runtime'].get('clock') or parsed.get('clock') or {}
    day = clock.get('day')
    turn = state['runtime']['action_index']
    if not day or turn < 1:
        return
    visits = state['mechanics']['visits']
    room = set(parsed.get('present') or ()) - {'徐志北'}
    intl = state['intimate']
    place = state['presence']['徐志北']['location']
    stable = parsed['cost']['kind']=='action' and not moved and not parsed.get('interruption') and parsed['sleep']['kind']=='none'
    for h, row in visits.items():
        def clear(*keys):
            for k in keys:
                row.pop(k,None)
        if any(row.get(k,{}).get('day',day)!=day for k in ('tired','closer','lead','delegate','bag','led')):
            clear('tired','closer','lead','delegate','bag','led')
        if 'invite' in row and day > row['invite']['day']+1:
            clear('invite')
        if 'hung' in row and day > row['hung']['day']+1:
            clear('hung','view')
        if not stable or h not in room or state['presence'][h]['location'] != place:
            clear('tired','closer','bag','led','lead','delegate')
            continue
        private = room == {h} and intl.get('privacy')=='locked_private' and set(intl.get('present_actors',()))==room
        stopped = any(f['heroine']==h and _is_hard_stop(f) for f in facts)
        if not private or stopped or (h=='沈知韫' and place=='公司'):
            clear('tired','closer','led','lead','delegate')
        if (intl['body_feedback'][h].get('hand') or {}).get('withdrawn'):
            clear('gesture','public','led')
        for i,m in enumerate(body['messages']):
            kind, speaker = m.get('kind'), m.get('speaker')
            text = m.get('text','').strip().rstrip('。！!')
            speech = kind=='dialogue' and speaker==h
            if kind=='narration' and text.startswith(h):
                text = text[len(h):]
            elif kind=='action' and speaker==h:
                text = text.removeprefix(h).removeprefix('我')
            elif not speech:
                continue
            def match(pattern):
                return re.fullmatch(pattern,text)
            def mark(key):
                row[key] = dict(day=day,round=turn,message_index=i)
            def prior(key):
                return key in row and row[key]['day']<=day and (row[key]['round'],row[key]['message_index']) < (turn,i)
            if h=='徐念薇':
                studio = place=='工作室' or (place=='徐家主宅' and '画室' in intl.get('sub_location',''))
                if speech:
                    if match('(?:我想|请你)?(?:松手|停一下|别再用掌心手势|以后不用这个手势了)'):
                        clear('gesture','public','led'); mark('corrected')
                    elif private and not stopped and match('(?:以后|下次|我们约好)[，,]?(?:我)?(?:用|就用)掌心手势(?:示意|提醒你)(?:换支点|换个地方握|松手)'):
                        clear('public','led','corrected'); mark('gesture')
                        row['gesture']['detail'] = re.search('换支点|换个地方握|松手',text)[0]
                    elif prior('gesture') and not stopped and match('我同意(?:把掌心手势用于公开试挂|公开试挂时也用掌心手势)'):
                        mark('public')
                    elif match('(?:公开试挂时)?不要再用掌心手势'):
                        clear('public','led')
                    elif studio and match('(?:我同意你|请你|你可以)(?:去)?取(?:回)?稿袋'):
                        mark('bag')
                    elif match('(?:别|不要|不用)取稿袋'):
                        clear('bag')
                    elif studio and prior('hung') and prior('view') and day==row['hung']['day']+1 and row['view']['day']==day and (
                        match('我(?:已经)?(?:核实|确认)(?:了)?这幅画的(?:角度|位置|尺寸)(?:合适|没问题|无误)')
                        or (not re.search(r'没|未|不|别|歪|不合|有问题|如果|要是|[？?吗]', text)
                            and re.search(r'(?:角度|位置|尺寸|挂法).{0,8}(?:合适|正好|没问题|无误|妥当)', text))
                    ):
                        mark('verified')
                        record_achievement(state,'outside_frame',h,'studio',turn,trial_hung=True,changed_view=True,verified=True)
                    continue
                if match('(?:立即|随即)?(?:收回了?手|抽回了?手)'):
                    clear('gesture','public','led'); mark('corrected')
                elif prior('gesture') and row['gesture']['round']<turn and (private or prior('public')) and not stopped and match('(?:主动)?用掌心手势(?:示意|带着)徐志北(?:换支点|换个地方握|松手)'):
                    if text.endswith(row['gesture']['detail']):
                        mark('led')
                    else:
                        clear('led','public','gesture'); mark('corrected')
                elif studio and prior('bag') and row['bag']['day']==day and match('接过了?徐志北取回的稿袋'):
                    clear('bag'); mark('collected')
                elif studio and match('(?:(?:和|与)徐志北(?:一起)?)?(?:完成了?试挂|试挂好(?:了)?(?:画稿|画框)|把画稿试挂在了?墙上)') or (
                    studio and not re.search(r'没|未|不|别|取消|撤下|取下|如果|要是|打算|准备|[？?吗]', text)
                    and re.search(r'(?:试挂|挂上|挂好).{0,8}(?:画稿|画框|这幅画)|(?:画稿|画框|这幅画).{0,8}(?:试挂|挂到|挂在了?)墙', text)
                ):
                    clear('view','verified'); mark('hung')
                elif studio and match('(?:撤下|取下)了?(?:画稿|画框)'):
                    clear('hung','view')
                elif studio and prior('hung') and day==row['hung']['day']+1 and (
                    match('(?:换了?(?:一个)?(?:观看位置|位置|角度)|退到门口|走到侧面)(?:重新)?(?:看|查看|核对)(?:了)?(?:这幅画|画稿|试挂效果)')
                    or (not re.search(r'没|未|不|别|如果|要是|[？?吗]', text) and re.search(r'(?:退到|退开|走到|换个|换了).{0,8}(?:位置|角度|门口|侧面).{0,10}(?:看|端详|审视|核对)', text))
                ):
                    mark('view')
            elif h=='沈知韫':
                if place=='公司':
                    if not speech and match('(?:翻开|核对了?)报价附件[，,]确认(?:报价)?(?:已含|包含|不含|未含)返程费'):
                        clear('included','excluded','adopted','aware','consult')
                        mark('excluded' if re.search('不含|未含',text) else 'included')
                    elif not speech and (prior('included') or prior('excluded')) and (
                        match('(?:将|把)徐志北(?:在)?草稿(?:里|中|上)?的返程费修改(?:写入|纳入|列入)了?(?:最终)?(?:报价决议|会议决议|最终报价)')
                        or (not re.search(r'没|未|不|别|否决|撤回|拒绝|如果|要是|[？?吗]', text) and re.search(r'返程费.{0,12}(?:写入|纳入|采纳|列入).{0,10}(?:报价|决议)', text))
                    ):
                        clear('aware'); mark('adopted')
                    elif match('(?:我)?(?:撤回|否决|拒绝)了?(?:草稿中)?(?:这处|这项|返程费)修改'):
                        clear('adopted','aware')
                    elif speech and (prior('included') or prior('excluded')) and prior('adopted') and (
                        match('我(?:知道|确认|看到了?)[，,]?你(?:在)?草稿(?:里|中|上)?的返程费修改(?:已|已经)?(?:进入|写入|纳入)了?(?:最终)?(?:报价决议|会议决议|最终报价)')
                        or (not re.search(r'没|未|不|别|否决|拒绝|如果|要是|[？?吗]', text) and re.search(r'返程费.{0,14}(?:写入|纳入|进了|进入|采纳).{0,10}(?:报价|决议)', text))
                    ):
                        mark('aware')
                        record_achievement(state,'draft_counts',h,'return_fee',turn,adopted=True,aware=True)
                    elif speech and prior('aware') and day>row['aware']['day'] and match('(?:这次|今天)?(?:我想|我来)找你(?:一起)?商量(?:一下)?(?:新|下一份|这份)(?:报价|草稿)'):
                        mark('consult')
                if private and speech and not stopped:
                    if match('(?:我)?(?:只是|就是)?(?:站久了|脚酸了|脚酸)[，,]?(?:只)?想坐(?:下|一会儿)'):
                        clear('closer','lead','delegate'); mark('tired')
                    elif place!='公司' and match('我想靠近你[，,](?:这次我来带|这次你来安排)'):
                        clear('tired','lead','delegate'); mark('closer'); mark('lead' if '我来带' in text else 'delegate')
            elif h=='苏婉青':
                if speech and match('我(?:不想|不愿|不再|不会)(?:替你|帮你)?传话'):
                    mark('declined')
                elif speech and match('(?:我决定)?(?:取消|改天再约|明天不去)(?:明天的)?(?:私人饭约|吃饭)?'):
                    clear('invite')
                elif speech and match('我(?:今天)?(?:失约了|没能赴约)'):
                    clear('invite'); mark('missed')
                elif private and speech and (
                    match('(?:我愿意|我答应|好)[，,]?明天(?:中午|晚上)?(?:只和你|就我们两个|咱们俩单独)(?:一起)?吃饭')
                    or (not re.search(r'没|未|不|别|算了|改天|取消|失约|如果|要是|假如|可能|[？?吗]', text)
                        and re.search(r'明天.{0,8}(?:单独|只和你|就我们两个|就咱们俩).{0,8}(?:吃饭|吃顿饭|用饭|午饭|晚饭|午餐|晚餐)', text)
                        and re.search(r'好|愿意|答应|行|嗯|可以|没问题', text))
                ):
                    if prior('attended'):
                        mark('next')
                    clear('missed'); mark('invite')
                    row['invite']['detail'] = '中午' if '中午' in text else '晚上' if '晚上' in text else '不限'
                elif private and not speech and prior('invite') and day==row['invite']['day']+1 and (
                    match('(?:如约|按约)(?:和|与)徐志北(?:单独|两个人一起)(?:吃完了?|用完了?)(?:这顿饭|午饭|晚饭|午餐|晚餐)')
                    or (not re.search(r'没|未|不|取消|失约|如果|要是|[？?吗]', text)
                        and re.search(r'(?:如约|按约|单独|两个人).{0,12}(?:吃完了?|用完了?|共进).{0,8}(?:饭|午餐|晚餐|午饭|晚饭)', text))
                ):
                    slot = row['invite']['detail']
                    time = clock.get('time','')
                    if slot=='中午' and (not '10:00'<=time<'15:00' or '晚' in text):
                        continue
                    if slot=='晚上' and (not '17:00'<=time<'24:00' or '午' in text):
                        continue
                    mark('attended'); clear('invite')
                    record_achievement(state,'two_settings',h,'meal',turn,private_invite=True,attended=True,alone=True)
                elif private and not speech and match('在小票上写下了?[「“]?三克[」”]?'):
                    clear('seen'); mark('written')
                elif private and not speech and prior('written') and match('把写着[「“]?三克[」”]?的小票给徐志北看了[，,]徐志北(?:也)?看清了(?:字迹|那两个字)'):
                    mark('seen')
                elif private and speech and match('(?:我)?今天(?:想|要)自己来'):
                    clear('care'); mark('own')
                elif private and not speech and match('把餐盘交给了?徐志北[，,]自己坐下休息(?:了)?'):
                    clear('own'); mark('care')


def settle_growth(state, previous, meta, facts, body, parsed, moved, gifts=()):
    spec = state['mechanics']['specializations']
    turn = state['runtime']['action_index']
    records = state['mechanics']['achievements']
    start = len(records)
    _settle_visits(state, body, parsed, facts, moved)
    changed = moved or parsed['sleep']['kind']=='overnight'
    if parsed['cost']['kind']=='action':
        key = spec['equipped'] or spec.get('trial')
        beat_inputs = _split_cluster_inputs(body.get('input'))
        if key in SPECIALIZATIONS:
            if spec.pop('trial_committed_turn', None):
                spec['locked'] = True
                spec['used'] = True
            elif not spec.get('used'):
                spec['locked'] = True
                if key != 'hold' and spec.get('trial') and any(b == SPECIALIZATIONS[key][2] for b in beat_inputs):
                    spec['used'] = True
        for who in meta.get('resumed_arrangements',{}):
            agreed = [r['message_index'] for r in facts if r['heroine']==who and r['kind']=='resume_agreed' and r['occurred']]
            if agreed and any(r['heroine']==who and r['kind']=='touch' and r['occurred'] and r.get('eligible')
                              and r['message_index']>min(agreed) for r in facts):
                record_achievement(state,'resume',who,'call',turn,brief_pause=True,mutual=True,continued=True)
        for who in save_store.HEROINES:
            for zone, old in previous['intimate']['body_feedback'][who].items():
                now=state['intimate']['body_feedback'][who].get(zone,{})
                if (old.get('anchor_id') and now.get('anchor_id') and old.get('preference')!=now.get('preference')
                        and not moved and not parsed.get('interruption') and who in parsed.get('present',())
                        and not any(r['heroine']==who and _is_hard_stop(r) for r in facts)):
                    if any(r['heroine']==who and r.get('zone')==zone and r['kind']=='touch' and r['occurred'] and r.get('eligible') for r in facts):
                        record_achievement(state,'remembered',who,zone,turn,prior=True,adjusted=True,confirmed=True)
        for gift in gifts:
            who=gift['recipient']
            if not gift['transferred'] or who not in save_store.HEROINES:
                continue
            for i,msg in enumerate(body['messages']):
                if not any(hit['result']=='accepted' and hit['message_index']<i for hit in gift['evidence']):
                    continue
                if msg.get('kind') in ('action', 'narration') and (msg.get('speaker') == who or (msg.get('kind') == 'narration' and who in msg.get('text', ''))) and (
                    re.fullmatch(r'(?:我|'+who+r')?把刚收到的'+re.escape(gift['item_name'])+r'锁进了保险柜[。]?', msg['text'])
                    or (
                        gift['item_name'] in msg.get('text', '')
                        and not re.search(r'没|未|不|拒|退回|扔|丢|如果|要是|打算|准备|[？?吗]', msg.get('text', ''))
                        and re.search(r'(?:锁进|收进|藏进|放进|贴身收好|小心收好|妥善收好).{0,10}(?:保险柜|暗格|抽屉|首饰盒|衣柜|包里|内袋)?', msg.get('text', ''))
                    )
                ):
                    record_achievement(state,'both_done',who,gift['item_id'],turn,delivered=True,protected=True,
                        delivery_id='transfer',protection_id=f'message.{i}')
        # 自动色情里程碑成就（确定性引擎结果触发，严守 record_achievement 不发二次经济奖与 N12 零误触）
        intl_g = state.get('intimate') if isinstance(state.get('intimate'), dict) else {}
        vig_g = state.get('vigilance') if isinstance(state.get('vigilance'), dict) else {}
        vig_loc_g = str(vig_g.get('位置') or '外地').strip()
        vig_loc_g = '徐家主宅' if vig_loc_g == '徐家住宅' else vig_loc_g
        cur_loc_g = str(((state.get('presence') or {}).get('徐志北') or {}).get('location') or '').strip()
        cur_loc_g = '徐家主宅' if cur_loc_g == '徐家住宅' else cur_loc_g
        xu_same_bldg_g = bool(vig_loc_g in ('徐家主宅', '市中心顶层公寓') and vig_loc_g == cur_loc_g)
        present_g = set(parsed.get('present') or ()) & set(save_store.HEROINES)
        for sp_h in (meta.get('synced_climax_partners') or ()):
            if sp_h in save_store.HEROINES:
                record_achievement(state, 'synced_peak', sp_h, 'sync', turn, synced_climax=True)
        for who in present_g:
            hp_g = (state.get('panels') or {}).get(who) or {}
            stopped_g = any(r.get('heroine') == who and _is_hard_stop(r) for r in facts)
            if not stopped_g and int(hp_g.get('好感', 0) or 0) >= 65 and int(hp_g.get('堕落', 0) or 0) >= 30:
                record_achievement(state, 'heart_unsealed', who, 'bond', turn, aff_ready=True, dep_ready=True)
            v_tgt_g = ((vig_g.get('目标') or {}).get(who) or {})
            if (bool(intl_g.get('scene_active')) and not stopped_g
                    and (xu_same_bldg_g or int(v_tgt_g.get('警惕', 0) or 0) >= 40)
                    and int(v_tgt_g.get('发现', 0) or 0) < 3):
                record_achievement(state, 'thrill_escape', who, 'stealth', turn, high_risk_intimate=True, not_caught=True)
            bd_g = (intl_g.get('body_dev') or {}).get(who) if isinstance(intl_g.get('body_dev'), dict) else {}
            if (isinstance(bd_g, dict)
                    and sum(1 for z in save_store.BODY_ZONES if int(bd_g.get(z, 0) or 0) >= 50) >= 3
                    and any(r.get('heroine') == who and r.get('kind') == 'touch' and r.get('occurred') and r.get('eligible', True) for r in facts)):
                record_achievement(state, 'triple_sensitive', who, 'body', turn, sensitive_threshold=True)
            ph_rows_g = ((state.get('mechanics') or {}).get('physiology_history') or {}).get(who) or ()
            if any(isinstance(r, dict) and r.get('kind') == 'resolve' and int(r.get('round') or 0) == turn for r in ph_rows_g):
                record_achievement(state, 'scare_accomplice', who, 'resolve', turn, scare_resolved=True)
    if changed:
        spec.pop('locked',None)
        spec.pop('trial',None); spec.pop('used',None)
    return [f"{r['actor']} · 成就「{ACHIEVEMENTS[r['id']][0]}」" for r in records[start:]]


def host_skills_view(st=None):
    unlocked = set((((st or {}).get('mechanics') or {}).get('host_skills') or []))
    return [{**sk, 'unlocked': sk['id'] in unlocked} for sk in HOST_SKILLS]


def passive_levels(root):
    """Load passive upgrade EXP costs dynamically from txt文件/互动运行配置.json."""
    levels = [dict(x) for x in PASSIVE_LEVELS]
    cfg_path = Path(root) / 'txt文件/互动运行配置.json'
    if cfg_path.is_file():
        try:
            raw = rr.load_request(cfg_path.read_text(encoding='utf-8'))
            costs = (raw.get('passive') or {}).get('costs') or {}
            if isinstance(costs, dict):
                for item in levels:
                    key = str(item['level'])
                    if key in costs and isinstance(costs[key], int) and costs[key] >= 0:
                        item['cost'] = costs[key]
        except Exception:
            pass
    return levels
_FISH_TAG_RE = re.compile(r"\[[^\]\r\n]{1,80}\]")
_DRAMA3_EVIDENCE_RE = re.compile(
    r"</?(?:whisper|emphasis|soft|fast|slow|stress|forceful|chinese|english|japanese|korean|cantonese|french|german|spanish)>",
    flags=re.I,
)
_PHONEME_EVIDENCE_RE = re.compile(r"<\|phoneme_start\|>[^<\r\n]{1,40}<\|phoneme_end\|>|<\|[^|\r\n]{1,40}\|>")
_SUBTEXT_RUBY_RE = re.compile(r"[｛{]([^｜|}\r\n]+)[｜|]([^｝}\r\n]+)[｝}]")
ACTIVE_JOB_STATUSES = {'preparing', 'queued', 'generating', 'validating', 'awaiting_review', 'refund_pending'}


MEMORY_DEFAULTS = {'fact_chars': 160, 'round_chars': 600, 'context_chars': 6000,
                   'history_turns': 6, 'history_chars': 12000, 'index_entries': 24}


def _clean_single_line(text):
    return re.sub(r'[\r\n|]+', ' ', str(text or '')).strip()


def _norm_evidence_text(text, subtext_mode=None):
    raw = str(text or '')
    if subtext_mode == 'surface':
        raw = _SUBTEXT_RUBY_RE.sub(r'\1', raw)
    elif subtext_mode == 'subtext':
        raw = _SUBTEXT_RUBY_RE.sub(r'\2', raw)
    stripped = _FISH_TAG_RE.sub('', raw)
    stripped = _DRAMA3_EVIDENCE_RE.sub('', stripped)
    stripped = _PHONEME_EVIDENCE_RE.sub('', stripped)
    return re.sub(r'\s+', ' ', stripped).strip()


def _evidence_matches(evidence, texts, *, allow_subtext=True):
    if not isinstance(evidence, str) or not evidence.strip():
        return False
    if allow_subtext and evidence in texts:
        return True
    modes = (None, 'surface', 'subtext') if allow_subtext else ('surface', None)
    for mode in modes:
        ne = _norm_evidence_text(evidence, mode)
        if len(ne) < 2:
            continue
        if allow_subtext:
            if (
                ne in _norm_evidence_text(texts, mode)
                or ne in _norm_evidence_text(texts, 'surface')
                or ne in _norm_evidence_text(texts, 'subtext')
            ):
                return True
        else:
            # Strict surface-only match: unspoken ｜subtext inside ｛表层｜潜台词｝ cannot prove outward acts.
            if ne in _norm_evidence_text(texts, 'surface'):
                return True
    return False


def parse_shop_echo_block(content):
    """Parse 【商城与回响状态】 from 全局记忆库.txt; missing block defaults cleanly to empty."""
    state_out = {'redeemed': {}, 'recent': [], 'echoes': []}
    if not content or SHOP_ANCHOR not in content:
        return state_out
    m = re.search(rf'(?m)({re.escape(SHOP_ANCHOR)}.*?)(?=\n【|\n▲ 第一层：|\Z)', content, re.S)
    if not m:
        return state_out
    block = m.group(1)
    rm = re.search(r'^已兑统计：([^\n]+)', block, re.M)
    if rm and rm.group(1).strip() not in ('（无）', '(无)', '无', ''):
        for seg in rm.group(1).split('|'):
            pm = re.fullmatch(r'\s*((?:SHOP|DYN)-\d+)[×x*](\d+)\s*', seg)
            if pm:
                state_out['redeemed'][pm.group(1)] = int(pm.group(2))
    rec_m = re.search(r'^最近兑换：\n((?: [^\n]+\n?)*)', block, re.M)
    if rec_m and rec_m.group(1).strip():
        state_out['recent'] = [ln.strip() for ln in rec_m.group(1).splitlines() if ln.strip()][:SHOP_RECENT_LIMIT]
    echo_m = re.search(r'^待播回响：\n((?: [^\n]+\n?)*)', block, re.M)
    if echo_m and echo_m.group(1).strip():
        for ln in echo_m.group(1).splitlines():
            raw = ln.strip()
            if not raw:
                continue
            parts = [p.strip() for p in raw.split('|', 2)]
            if len(parts) == 3 and parts[0] and parts[1] and parts[2]:
                state_out['echoes'].append({
                    'id': f'{parts[0]}:{parts[1]}',
                    'kind': parts[0],
                    'ref': parts[1],
                    'summary': parts[2],
                })
    state_out['echoes'] = state_out['echoes'][-SHOP_ECHO_LIMIT:]
    return state_out


def write_shop_echo_block(content, shop_state):
    """Write 【商城与回响状态】 cleanly into pre-L1 region without disturbing adjacent blocks."""
    redeemed = shop_state.get('redeemed') or {}
    recent = [ln.strip() for ln in (shop_state.get('recent') or []) if str(ln).strip()][:SHOP_RECENT_LIMIT]
    echoes = list(shop_state.get('echoes') or [])[-SHOP_ECHO_LIMIT:]
    lines = [SHOP_ANCHOR]
    if redeemed:
        parts = [f'{k}×{int(v)}' for k, v in sorted(redeemed.items()) if int(v) > 0]
        lines.append('已兑统计：' + (' | '.join(parts) if parts else '（无）'))
    else:
        lines.append('已兑统计：（无）')
    if recent:
        lines.append('最近兑换：')
        for row in recent:
            lines.append(' ' + row.replace('\n', ' ').strip())
    else:
        lines.append('最近兑换：（无）')
    if echoes:
        lines.append('待播回响：')
        for item in echoes:
            kind = _clean_single_line(item.get('kind'))
            ref = _clean_single_line(item.get('ref'))
            summary = _clean_single_line(item.get('summary'))
            if kind and ref and summary:
                lines.append(f' {kind} | {ref} | {summary}')
    else:
        lines.append('待播回响：（无）')
    block = '\n'.join(lines) + '\n'
    m = re.search(rf'(?m)({re.escape(SHOP_ANCHOR)}.*?)(?=\n【|\n▲ 第一层：|\Z)', content, re.S)
    if m:
        return content[:m.start(1)] + block + content[m.end(1):]
    for anchor in ('【回合生命周期】', '▲ 第一层：'):
        idx = content.find(anchor)
        if idx != -1:
            prefix = content[:idx]
            sep = '' if prefix.endswith('\n\n') else ('\n' if prefix.endswith('\n') else '\n\n')
            return prefix + sep + block + '\n' + content[idx:]
    return content.rstrip('\n') + '\n\n' + block


def _append_state_echo(st_obj, kind, ref, summary):
    """Pure-JSON helper: append/refresh a shop echo directly inside save_state['shop']['echoes']."""
    k = _clean_single_line(kind)
    r = _clean_single_line(ref)
    s = _clean_single_line(summary)
    if not isinstance(st_obj, dict) or not k or not r or not s:
        return
    shop_box = st_obj.setdefault('shop', {'redeemed': {}, 'recent': [], 'echoes': [], 'dynamic_catalog': [], 'next_dyn_seq': 1})
    eid = f'{k}:{r}'
    echoes = [e for e in (shop_box.get('echoes') or []) if isinstance(e, dict) and e.get('id') != eid]
    echoes.append({'id': eid, 'kind': k, 'ref': r, 'summary': s})
    shop_box['echoes'] = echoes[-SHOP_ECHO_LIMIT:]


def _consume_state_echoes(st_obj, consumed_ids):
    """Pure-JSON helper: drop delivered echoes directly from save_state['shop']['echoes']."""
    if not isinstance(st_obj, dict) or not consumed_ids:
        return
    wanted = set(consumed_ids)
    shop_box = st_obj.setdefault('shop', {'redeemed': {}, 'recent': [], 'echoes': [], 'dynamic_catalog': [], 'next_dyn_seq': 1})
    shop_box['echoes'] = [e for e in (shop_box.get('echoes') or []) if isinstance(e, dict) and e.get('id') not in wanted]


def _patch_state_panels(st_obj, panel_patch):
    """Pure-JSON helper: apply panel deltas directly onto save_state['panels']."""
    if not isinstance(st_obj, dict) or not isinstance(panel_patch, dict):
        return
    panels = st_obj.setdefault('panels', save_store.default_state()['panels'])
    for who, attrs in panel_patch.items():
        if who not in panels or not isinstance(attrs, dict):
            continue
        for ak, av in attrs.items():
            if ak == '怀孕':
                panels[who][ak] = (av is True or str(av).strip() == 'True')
            elif ak == '被动':
                m_lv = re.search(r'(\d+)', str(av))
                if m_lv:
                    panels[who][ak] = int(m_lv.group(1))
            elif ak in panels[who]:
                panels[who][ak] = int(av)


def shop_catalog_path(root):
    cfg_path = Path(root) / 'txt文件/互动运行配置.json'
    if cfg_path.is_file():
        cfg = rr.load_request(cfg_path.read_text(encoding='utf-8'))
        shop_cfg = cfg.get('shop')
        if isinstance(shop_cfg, dict) and isinstance(shop_cfg.get('catalog'), str) and shop_cfg['catalog'].strip():
            return shop_cfg['catalog'].strip()
    return SHOP_CATALOG_DEFAULT


def _normalize_unlock_req(raw_req):
    if raw_req is None:
        return None
    if not isinstance(raw_req, dict):
        raise rr.RoundError('商城商品 unlock_req 须为对象或 null')
    rr._keys(raw_req, {'min_biz', 'min_any_affection', 'min_max_depravity', 'min_charm', 'mode'}, 'shop.unlock_req')
    out = {}
    for key in ('min_biz', 'min_any_affection', 'min_max_depravity', 'min_charm'):
        if key in raw_req and raw_req[key] is not None:
            rr._integer(raw_req[key], f'unlock_req.{key}', 0)
            if raw_req[key] > 0:
                out[key] = min(100, int(raw_req[key]))
    if not out:
        return None
    mode = str(raw_req.get('mode') or 'all').strip().lower()
    if mode not in ('all', 'any'):
        raise rr.RoundError('shop.unlock_req.mode 须为 all 或 any')
    if len(out) > 1:
        out['mode'] = mode
    return out


def read_shop_unlock_metrics(engine, memory_text):
    biz = engine._read_attr_value(memory_text, '系统宿主', '商业嗅觉')
    host_biz = max(0, int(biz)) if biz is not None else 0
    affs = {}
    for hname in save_store.HEROINES:
        val = engine._read_attr_value(memory_text, hname, '好感')
        affs[hname] = max(0, int(val)) if val is not None else 0
    return host_biz, affs


def read_shop_unlock_metrics_full(engine, memory_text):
    """Read all 4 progression axes used for shop unlock gating."""
    host_biz, affs = read_shop_unlock_metrics(engine, memory_text)
    charm_val = engine._read_attr_value(memory_text, '系统宿主', '魅力')
    host_charm = max(0, int(charm_val)) if charm_val is not None else 70
    deps = {}
    for hname in save_store.HEROINES:
        dval = engine._read_attr_value(memory_text, hname, '堕落')
        deps[hname] = max(0, int(dval)) if dval is not None else 0
    return {
        'host_biz': host_biz,
        'heroine_affs': affs,
        'heroine_deps': deps,
        'max_affection': max(affs.values()) if affs else 0,
        'max_depravity': max(deps.values()) if deps else 0,
        'host_charm': host_charm,
    }


def host_unlocked_shop_grade(host_biz, max_depravity=0, host_charm=70):
    """Determine the highest custom-shop grade tier the player currently qualifies to unlock."""
    biz = int(host_biz or 0)
    dep = int(max_depravity or 0)
    charm = int(host_charm or 70)
    if biz >= 45 or (dep >= 28 and charm >= 78):
        return 'T4'
    if biz >= 24 or dep >= 15 or (dep >= 10 and charm >= 75):
        return 'T3'
    if biz >= 10 or dep >= 6 or charm >= 74:
        return 'T2'
    return 'T1'


def build_shop_grade_guide(um, host_charm=None):
    """Build player-facing tier scope & unlock progress guide for the shop workshop."""
    biz = int((um or {}).get('host_biz', 0) or 0)
    dep = int((um or {}).get('max_depravity', 0) or 0)
    charm = int(host_charm if host_charm is not None else ((um or {}).get('host_charm', 70) or 70))
    cur = host_unlocked_shop_grade(biz, dep, charm)
    cur_rank = SHOP_GRADE_ORDER.get(cur, 1)
    next_grade = {'T1': 'T2', 'T2': 'T3', 'T3': 'T4', 'T4': ''}[cur]
    next_progress = ''
    if next_grade == 'T2':
        next_progress = f'商嗅 {biz}/10 或 最高堕落 {dep}/6 或 魅力 {charm}/74'
    elif next_grade == 'T3':
        next_progress = f'商嗅 {biz}/24 或 最高堕落 {dep}/15 或 (堕落 {dep}/10 且 魅力 {charm}/75)'
    elif next_grade == 'T4':
        next_progress = f'商嗅 {biz}/45 或 (最高堕落 {dep}/28 且 魅力 {charm}/78)'
    tiers = [
        {
            'grade': 'T1',
            'label': SHOP_GRADE_META['T1']['label'],
            'price_range': '4~20 分',
            'scope': '日常礼赠、轻度微奇、基础隔音/视线掩护与体能补给',
            'unlock_text': '开局默认解锁',
            'unlocked': cur_rank >= 1,
        },
        {
            'grade': 'T2',
            'label': SHOP_GRADE_META['T2']['label'],
            'price_range': '22~48 分',
            'scope': '暧昧暗料、贴身衣饰、临时房间氛围、透视查证与初阶体能法则',
            'unlock_text': '商嗅≥10 或 最高堕落≥6 或 魅力≥74',
            'unlocked': cur_rank >= 2,
        },
        {
            'grade': 'T3',
            'label': SHOP_GRADE_META['T3']['label'],
            'price_range': '55~95 分',
            'scope': '强效催化、费洛蒙、暗中监控装置、高反差情趣具装与进阶法则',
            'unlock_text': '商嗅≥24 或 最高堕落≥15 或 (堕落≥10且魅力≥75)',
            'unlocked': cur_rank >= 3,
        },
        {
            'grade': 'T4',
            'label': SHOP_GRADE_META['T4']['label'],
            'price_range': '110~180 分',
            'scope': '终局支配重器、印象改写、全知中枢与顶级宿主体能法则',
            'unlock_text': '商嗅≥45 或 (最高堕落≥28且魅力≥78)',
            'unlocked': cur_rank >= 4,
        },
    ]
    return {
        'current_grade': cur,
        'current_label': SHOP_GRADE_META[cur]['label'],
        'next_grade': next_grade,
        'next_label': SHOP_GRADE_META[next_grade]['label'] if next_grade else '',
        'next_progress': next_progress,
        'high_grade_tip': '超出当前品级的定制方案仍会按真实品级预览放行，可先上架存为小目标，达标后再购入。',
        'tiers': tiers,
    }


def concierge_biz_discount(host_biz):
    """Tiered concierge (私人买手) channel discount granted by 商业嗅觉 (30/60/80/100)."""
    biz = int(host_biz or 0)
    if biz >= 100:
        return 0.65
    if biz >= 80:
        return 0.75
    if biz >= 60:
        return 0.85
    if biz >= 30:
        return 0.92
    return 1.0


def effective_shop_price(base_price, shelf, *, charm_disc=1.0, host_biz=0):
    """Compute final shop price with charm discount + concierge biz-sense channel discount (floor 0.50)."""
    bp = max(1, int(base_price or 1))
    cd = float(charm_disc or 1.0)
    bd = concierge_biz_discount(host_biz) if str(shelf or '') == 'concierge' else 1.0
    total_disc = max(0.50, min(1.0, cd * bd))
    eff = max(1, int(round(bp * total_disc))) if total_disc < 1.0 else bp
    return eff, total_disc, bd


def evaluate_unlock_req(unlock_req, host_biz, heroine_affs, *, max_depravity=0, host_charm=70):
    if not unlock_req or not isinstance(unlock_req, dict):
        return {'unlocked': True, 'reason': '', 'hint': ''}
    min_biz = int(unlock_req.get('min_biz') or 0)
    min_aff = int(unlock_req.get('min_any_affection') or 0)
    min_dep = int(unlock_req.get('min_max_depravity') or 0)
    min_charm = int(unlock_req.get('min_charm') or 0)
    max_aff = max(heroine_affs.values()) if isinstance(heroine_affs, dict) and heroine_affs else 0
    cur_dep = max(0, int(max_depravity or 0))
    cur_charm = max(0, int(host_charm if host_charm is not None else 70))
    mode = str(unlock_req.get('mode') or 'all').strip().lower()
    checks = []
    parts = []
    if min_biz > 0:
        checks.append(host_biz >= min_biz)
        parts.append(f'商业嗅觉 ≥ {min_biz}（当前 {host_biz}）')
    if min_aff > 0:
        checks.append(max_aff >= min_aff)
        parts.append(f'任一女主好感 ≥ {min_aff}（最高 {max_aff}）')
    if min_dep > 0:
        checks.append(cur_dep >= min_dep)
        parts.append(f'最高堕落 ≥ {min_dep}（当前 {cur_dep}）')
    if min_charm > 0:
        checks.append(cur_charm >= min_charm)
        parts.append(f'宿主魅力 ≥ {min_charm}（当前 {cur_charm}）')
    if not checks:
        return {'unlocked': True, 'reason': '', 'hint': ''}
    unlocked = any(checks) if mode == 'any' else all(checks)
    joiner = ' 或 ' if mode == 'any' else ' 且 '
    hint = '需' + joiner.join(parts)
    return {
        'unlocked': unlocked,
        'reason': '' if unlocked else f'尚未满足解锁门槛：{hint}',
        'hint': hint,
    }


_BUFF_DOMAIN_MEDICAL_RE = re.compile(
    r'烫伤|灼伤|镇痛|冷萃|芦荟|积雪草|急护|凝胶|愈肤|生肌|水疱|退红|降温|热敷|舒压|甘菊|艾草|接脉|舒脉|伤踝|肿痛|止痛|理疗|舒缓照料|护手|润喉|散寒|活血'
)
_BUFF_DOMAIN_MENTAL_RE = re.compile(
    r'醒神|思绪清明|提神|专注|冷静|镇定|安神|驱散困倦|清神|醒脑|咖啡|薄荷醒'
)
_BUFF_DOMAIN_PROXY_RE = re.compile(
    r'替身|因果代行|代行|契偶|傀儡|潜批|潜析|潜痕|洞悉|履职|越级决断|商战|查账|暗棋|批注|字迹|言辞破绽'
)
_BUFF_DOMAIN_STEALTH_RE = re.compile(
    r'隔音|静界|镇纸|隔界|声息|认知排斥|枢机|钥环|开锁|锁芯|门禁|保险柜|撬痕|归声|覆目|声纹|音色|无形承欢|薄茧|避孕|生机.*截留|无阻隔|隐蔽|遮掩|防窥|伪装掩护|视觉盲区|认知盲区|视线偏折'
)
_BUFF_DOMAIN_SENSUAL_RE = re.compile(
    r'催情|情潮|情欲|欲念|融情|生情|温痒|温热精油|暖香微醺|微醺|感官放大|感官倍增|感官躁动|丝绒支配|夜阑沉沦|深渊感官锁|顺从暗示|缚具|玄指潜潮|暗香沉溺|余香暗涌|双相融温|檀兰暖渗|沉溺|酥麻|娇嫩敏感|春药|发情|迷情|燥热'
)
_BUFF_SCOPE_ZONE_RE = re.compile(
    r'玄铁静界|隔界|隔音|声息.*隔绝|门外人员|室内|闭室|气雾|香薰蜡烛|暖香微醺|扩散|扩香|帷幕|结界'
)
_BUFF_SCOPE_HOST_RE = re.compile(
    r'因果代行|替身|契偶|枢机通途|钥环|开锁|批注潜析|潜痕洞悉|思绪清明|醒神|提神|专注冷静'
)


def infer_buff_domain_and_scope(bname, bdesc, *, item_category='', item_blob='', usage_mode='', target_hint=''):
    """Deterministically infer Schema v3 (domain, scope) for legacy 5-part catalog buffs or AI drafts."""
    cat = str(item_category or '').strip().lower()
    blob = f"{bname or ''} {bdesc or ''} {item_blob or ''}"
    tgt = str(target_hint or '').strip()

    # 1. Domain inference (strict separation: non-sensual tools NEVER leak into 'sensual')
    if bname == '持续_体液锁定':
        domain = 'physiology'
    elif _BUFF_DOMAIN_PROXY_RE.search(blob):
        domain = 'proxy'
    elif _BUFF_DOMAIN_STEALTH_RE.search(blob):
        domain = 'stealth'
    elif _BUFF_DOMAIN_MEDICAL_RE.search(blob) and not _BUFF_DOMAIN_SENSUAL_RE.search(f"{bname} {bdesc}"):
        domain = 'medical'
    elif _BUFF_DOMAIN_MENTAL_RE.search(blob) and not _BUFF_DOMAIN_SENSUAL_RE.search(f"{bname} {bdesc}"):
        domain = 'mental'
    elif cat == 'sensual' or _BUFF_DOMAIN_SENSUAL_RE.search(blob):
        domain = 'sensual'
    elif cat == 'daily':
        domain = 'medical'
    elif cat == 'covert':
        domain = 'stealth'
    else:
        domain = 'medical'

    # 2. Scope inference (zone / host / actor)
    if tgt in ('室内氛围', '环境', '房间', '全场'):
        scope = 'zone'
    elif tgt in ('徐志北', '系统宿主', '宿主', '自身', '自己'):
        scope = 'host'
    elif _BUFF_SCOPE_ZONE_RE.search(blob) and not re.search(r'眼罩|覆目|薄茧|涂抹|贴敷|手霜|底裤|丝带|缚具', blob):
        scope = 'zone'
    elif domain in ('proxy', 'mental') and tgt not in save_store.HEROINES:
        scope = 'host'
    elif _BUFF_SCOPE_HOST_RE.search(blob) and tgt not in save_store.HEROINES:
        scope = 'host'
    elif domain == 'stealth' and re.search(r'枢机|钥环|开锁|门禁|保险柜', blob):
        scope = 'host'
    else:
        scope = 'actor'

    return domain, scope


def apply_impression_rewrite(state, who, calc_notes_out=None):
    """Compatibility hook. Only an unspent rephrasing invitation is available."""
    if who not in save_store.HEROINES:
        return None
    rows = state.get('buffs',{}).get('actors',{}).get(who,())
    if any(save_store.buff_effect_id(b)=='rephrase' and b.get('turns',0)>0 and not b.get('spent') for b in rows):
        return {'opportunity':'rephrase', 'target':who}
    return None


def _advance_item_choices(state, present, player, messages, notes):
    # One verified step per action. No history edits or invented deliveries.
    buffs = state['buffs']
    beat_inputs = _split_cluster_inputs(player)
    present_heroines = [h for h in present if h in save_store.HEROINES]
    for who in present:
        if who not in save_store.HEROINES:
            continue
        unspent_rephrase = [
            b for b in (buffs['actors'].get(who) or [])
            if save_store.buff_effect_id(b) == 'rephrase' and int(b.get('turns') or 0) > 0 and not b.get('spent')
        ]
        if not unspent_rephrase:
            continue
        has_mist_rewind = any(b.get('modifier') == 'mist_rewind' for b in unspent_rephrase)
        has_truth_elixir = any(b.get('modifier') != 'mist_rewind' for b in unspent_rephrase)
        other_heroines = [h for h in save_store.HEROINES if h != who]
        mind_w_pre = (state.get('npc_mind') or {}).get(who)
        cur_res_pre = int(mind_w_pre.get('resentment', 0) or 0) if isinstance(mind_w_pre, dict) else 0
        vig_t_pre = ((state.get('vigilance') or {}).get('目标') or {}).get(who)
        cur_v_pre = int(vig_t_pre.get('警惕', 0) or 0) if isinstance(vig_t_pre, dict) else 0
        locked_pre = (int(vig_t_pre.get('发现', 0) or 0) >= 3) if isinstance(vig_t_pre, dict) else False
        has_mist_need = (cur_res_pre > 0) or ((not locked_pre) and cur_v_pre > 0)
        _rephrase_neg_re = re.compile(
            r'不想|不要|不再|没有|并没有|并未|拒绝|暂不|先不|先别|'
            r'别再?(?:追问|逼问|套话|戳破|问|挑明|圆场|改口|解释|换个说法|挽回|缓和|重说)|'
            r'(?:没|不|未|莫)(?:追问|逼问|套话|戳破|问清|挑明|改口|解释|圆场|找补|补救|挽回|重说)'
        )
        _truth_trig_re = re.compile(r'重新表达|追问|逼问|套话|戳破|问清|说实话|别瞒|挑明|再问')
        _mist_trig_re = re.compile(r'重新表达|换个说法|圆场|打圆场|找补|补救|改口|重新解释|刚才失言|另找借口|撇清|收回刚才|刚才那句')
        _mist_soft_re = re.compile(r'挽回|缓和气氛|递台阶|递出台阶')

        def _beat_targets_who(b_text):
            if who in b_text:
                return True
            if len(present_heroines) == 1 and present_heroines[0] == who and not any(oh in b_text for oh in other_heroines):
                return True
            return False

        def _beat_matches_trigger(b_text, trig_re):
            if not _beat_targets_who(b_text):
                return False
            sub_clauses = [c.strip() for c in re.split(r'[，,。！？；\n]', b_text) if c.strip()]
            for cl in sub_clauses:
                if not trig_re.search(cl):
                    continue
                if _rephrase_neg_re.search(cl):
                    continue
                if any(oh in cl for oh in other_heroines) and who not in cl:
                    continue
                if len(present_heroines) > 1 and who not in cl and any(oh in b_text for oh in other_heroines):
                    # Multi-heroine beat mentioning another heroine: require explicit target in clause or no rival ambiguity
                    other_pos = [b_text.find(oh) for oh in other_heroines if oh in b_text]
                    who_pos = b_text.find(who)
                    cl_pos = b_text.find(cl)
                    if who_pos < 0 or any(who_pos < op < cl_pos for op in other_pos):
                        continue
                return True
            return False

        matched_truth = has_truth_elixir and any(_beat_matches_trigger(b, _truth_trig_re) for b in beat_inputs)
        matched_mist = has_mist_rewind and any(
            _beat_matches_trigger(b, _mist_trig_re) or (has_mist_need and _beat_matches_trigger(b, _mist_soft_re))
            for b in beat_inputs
        )
        if matched_mist or matched_truth:
            heroine_refused = any(
                m.get('kind') == 'dialogue' and m.get('speaker') == who
                and re.search(r'不用解释|别说了|少来这套|我不听|滚开|闭嘴|到此为止|够了|不想听', str(m.get('text') or ''))
                for m in (messages or ())
                if isinstance(m, dict)
            )
            hit_mist_rewind = False
            hit_truth_elixir = False
            for b in buffs['actors'][who]:
                if save_store.buff_effect_id(b) == 'rephrase' and int(b.get('turns') or 0) > 0 and not b.get('spent'):
                    if b.get('modifier') == 'mist_rewind':
                        if matched_mist:
                            b['spent'] = True
                            hit_mist_rewind = True
                    else:
                        if matched_truth:
                            b['spent'] = True
                            hit_truth_elixir = True
            if hit_mist_rewind and not heroine_refused:
                # SHOP-027 覆水沙漏 T4 专属：顺势抚平近期小额芥蒂(-6)与非目击警惕(-8，严守目击锁不可降警惕红线)
                mind_w = (state.get('npc_mind') or {}).get(who)
                if isinstance(mind_w, dict):
                    cur_res_mr = int(mind_w.get('resentment', 0) or 0)
                    if cur_res_mr > 0:
                        new_res_mr = max(0, cur_res_mr - 6)
                        mind_w['resentment'] = new_res_mr
                        notes.append(dict(scope='mental', target=who, text=f'覆水沙漏回溯：{who}近期芥蒂略见缓和', level='positive'))
                vig_t = ((state.get('vigilance') or {}).get('目标') or {}).get(who)
                if isinstance(vig_t, dict):
                    cur_v_mr = int(vig_t.get('警惕', 0) or 0)
                    locked_mr = int(vig_t.get('发现', 0) or 0) >= 3
                    if (not locked_mr) and cur_v_mr > 0:
                        new_v_mr = max(0, cur_v_mr - 8)
                        vig_t['警惕'] = new_v_mr
                        notes.append(dict(scope='vigilance', target=who, text=f'覆水沙漏淡化疑痕：{who}非目击警惕 -{cur_v_mr - new_v_mr}', level='positive'))
            if hit_truth_elixir and not heroine_refused:
                # SHOP-014 失守真言蜜露实效：顺势逼出破绽，激活嘴硬动摇(confusion_debt)并叠瞬时羞潮 +10
                ms_te = state.setdefault('micro_states', {}).setdefault(who, {k: False for k in save_store.MICRO_STATES})
                ms_te['confusion_debt'] = True
                ms_te['residual_tension'] = False
                ms_te['momentary_ease'] = False
                lc_te = state.setdefault('lifecycle', {}).setdefault('micro', {}).setdefault(who, {})
                cur_act_te = int(((state.get('runtime') or {}).get('action_index')) or 0) + 1
                lc_te['confusion_debt'] = {'observed_round': cur_act_te, 'origin': 'activated'}
                ac_te = state.setdefault('intimate', save_store.default_intimate()).setdefault('acute_shame', {h: 0 for h in save_store.HEROINES})
                ac_te[who] = min(100, int(ac_te.get(who, 0) or 0) + 10)
                notes.append(dict(scope='mental', target=who, text=f'失守真言蜜露破防：{who}言辞微乱漏出破绽，瞬时羞潮 +10', level='positive'))
    rows = [b for b in buffs['host'] if save_store.buff_effect_id(b,'host')=='errand' and b['turns']>0]
    if not rows:
        return False
    row = max(rows, key=lambda b: (b.get('tier', 'L1'), b['turns']))
    if row.get('phase') not in ('accepted', 'returned', 'verified'):
        row['phase'] = 'accepted'
        notes.append(dict(scope='proxy', target='系统宿主', text='外线代办生效：跑腿协调交由助理统筹，省体省心', level='positive'))
    return True


def parse_buff_effect_v3(eff_str, *, item_category='', item_blob='', usage_mode='', target_hint=''):
    """Parse both Schema v3 7-part 'buff:name:turns:L1-L3:domain:scope:desc' and 5-part static catalog format.

    Returns dict {'name', 'turns', 'tier', 'domain', 'scope', 'desc'} or None.
    """
    s = str(eff_str or '').strip()
    if not s.startswith('buff:'):
        return None
    parts = s.split(':')
    if len(parts) < 4 or not parts[2].isdigit():
        return None
    bname = parts[1].strip()
    if not bname:
        return None
    bturns = max(1, int(parts[2]))
    # Check explicit 7-part v3 format: buff:name:turns:L1|L2|L3:domain:scope:desc
    if (
        len(parts) >= 7
        and parts[3].strip().upper() in save_store.BUFF_TIERS
        and parts[4].strip().lower() in save_store.BUFF_DOMAINS
        and parts[5].strip().lower() in save_store.BUFF_SCOPES
    ):
        tier = parts[3].strip().upper()
        domain = parts[4].strip().lower()
        scope = parts[5].strip().lower()
        bdesc = ':'.join(parts[6:]).strip()
        return {
            'name': bname,
            'turns': bturns,
            'tier': tier,
            'domain': domain,
            'scope': scope,
            'effect_id': save_store.buff_effect_id({'domain':domain},scope),
            'desc': bdesc,
        }
    # 5-part or 4-part static catalog format -> deterministic domain/scope classification
    if len(parts) >= 5 and parts[3].strip().upper() in save_store.BUFF_TIERS:
        tier = parts[3].strip().upper()
        bdesc = ':'.join(parts[4:]).strip()
    else:
        rest = ':'.join(parts[3:]).strip()
        m_lv = re.match(r'^\[(L[1-3])\]\s*(.*)$', rest)
        if m_lv:
            tier = m_lv.group(1).upper()
            bdesc = m_lv.group(2).strip()
        else:
            tier = 'L1'
            bdesc = rest
    # Legacy short strings have no reliable mechanical scope. Never parse prose as permission.
    domain, scope = ('sensual','actor') if item_category=='sensual' else ('mental','actor')
    return {
        'name': bname,
        'turns': bturns,
        'tier': tier,
        'domain': domain,
        'scope': scope,
        'effect_id': save_store.buff_effect_id({'domain':domain},scope),
        'desc': bdesc,
    }


def _resolve_buff_decay_mode(scope, domain, tier, turns):
    """Assign overnight_decay to long-acting (turns>=3) L3 / medical / proxy buffs; L1/L2 short buffs clear overnight."""
    dom = str(domain or '').strip().lower()
    tr = str(tier or '').strip().upper()
    if dom == 'physiology':
        return 'global_turn'
    if int(turns or 0) >= 3 and (tr == 'L3' or dom in ('medical', 'proxy')):
        return 'overnight_decay'
    return 'presence_or_clock' if scope == 'actor' else 'global_turn'


def load_shop_catalog(root, optional=False):
    """Load and strictly validate the authoritative deterministic shop catalog."""
    rel = shop_catalog_path(root)
    path = Path(root) / rel
    if not path.is_file():
        if optional:
            return {'version': 1, 'tiers': {}, 'categories': {}, 'items': [], 'source': rel}
        raise rr.RoundError('缺少权威系统商城目录：' + rel)
    raw = rr.load_request(path.read_text(encoding='utf-8'))
    rr._keys(raw, {'version', 'tiers', 'categories', 'items'}, '系统商城目录', {'version', 'items'})
    if raw.get('version') != 1 or not isinstance(raw.get('items'), list):
        raise rr.RoundError('系统商城目录版本或结构无效')
    seen_ids = set()
    seen_names = set()
    required_item = {'id', 'name', 'price', 'type', 'desc', 'duration', 'expire_rule', 'system_effect', 'giftable', 'max_per_save'}
    optional_item = {'tier', 'category', 'usage_mode', 'pack_qty', 'unlock_req', 'grade', 'preferred_by', 'shelf', 'wardrobe', 'daily_limit'}
    normalized = []
    for entry in raw['items']:
        rr._keys(entry, required_item | optional_item, '商城商品', required_item)
        sid = entry['id']
        if not isinstance(sid, str) or not re.fullmatch(r'SHOP-\d+', sid) or sid in seen_ids:
            raise rr.RoundError('商城商品ID无效或重复: ' + str(sid))
        seen_ids.add(sid)
        name = rr._text(entry['name'], 'shop.name', 60).strip()
        if name in seen_names:
            raise rr.RoundError('商城商品名称重复: ' + name)
        seen_names.add(name)
        price = entry['price']
        rr._integer(price, 'shop.price', 1)
        raw_grade = str(entry.get('grade') or '').strip().upper()
        if raw_grade:
            if raw_grade not in SHOP_GRADE_ORDER:
                raise rr.RoundError('商城商品品级非法: ' + raw_grade)
            grade = raw_grade
            gmeta = SHOP_GRADE_META[grade]
            if not gmeta['min_price'] <= price <= gmeta['max_price']:
                raise rr.RoundError(f'商城商品 {sid} 价格 {price} 与品级 {grade}({gmeta["min_price"]}~{gmeta["max_price"]}) 不符')
        else:
            grade = 'T1' if price <= 20 else ('T2' if price <= 48 else ('T3' if price <= 95 else 'T4'))
        raw_tier = entry.get('tier')
        if raw_tier is not None:
            if raw_tier not in SHOP_TIER_RANGES:
                raise rr.RoundError('商城商品档位非法: ' + str(raw_tier))
            lo, hi = SHOP_TIER_RANGES[raw_tier]
            if not lo <= price <= hi:
                raise rr.RoundError(f'商城商品 {sid} 价格 {price} 与档位 {raw_tier}({lo}~{hi}) 不符')
            tier = raw_tier
        else:
            tier = 'low' if grade == 'T1' else ('mid' if grade == 'T2' else 'high')
        item_type = rr._text(entry['type'], 'shop.type', 40).strip()
        desc = rr._text(entry['desc'], 'shop.desc', 240).strip()
        duration = rr._text(entry['duration'], 'shop.duration', 20).strip()
        expire_rule = rr._text(entry['expire_rule'], 'shop.expire_rule', 80).strip()
        eff = entry['system_effect']
        if not isinstance(eff, str) or (eff and not VALID_SYSTEM_EFFECT_RE.fullmatch(eff)):
            raise rr.RoundError('商城商品系统效果未登记: ' + str(eff))
        if type(entry['giftable']) is not bool:
            raise rr.RoundError('商城商品giftable须为布尔值')
        cap = entry['max_per_save']
        if cap is not None:
            rr._integer(cap, 'shop.max_per_save', 1)
        daily_limit = entry.get('daily_limit')
        if daily_limit is not None:
            rr._integer(daily_limit, 'shop.daily_limit', 1)
            if daily_limit > 10:
                raise rr.RoundError('商城商品每日限购上限为10: ' + sid)
        pack_qty = entry.get('pack_qty', 1)
        rr._integer(pack_qty, 'shop.pack_qty', 1)
        if pack_qty > 10:
            raise rr.RoundError('商城商品单次兑换份数上限为10: ' + sid)
        category = str(entry.get('category') or 'daily').strip() or 'daily'
        if category not in ('daily', 'sensual', 'covert'):
            raise rr.RoundError('商城商品分类非法: ' + category)
        raw_shelf = str(entry.get('shelf') or '').strip().lower()
        if raw_shelf:
            if raw_shelf not in ('abyss', 'concierge'):
                raise rr.RoundError('商城商品货架分区非法: ' + raw_shelf)
            shelf = raw_shelf
        else:
            shelf = 'concierge' if category == 'daily' else 'abyss'
        usage_mode = save_store.infer_usage_mode(eff, entry['giftable'], entry.get('usage_mode', ''))
        if entry.get('usage_mode') and entry['usage_mode'] not in save_store.VALID_USAGE_MODES:
            raise rr.RoundError('商城商品使用模式非法: ' + str(entry['usage_mode']))
        raw_pref = entry.get('preferred_by')
        preferred_by = []
        if raw_pref is not None:
            if not isinstance(raw_pref, list):
                raise rr.RoundError('商城商品 preferred_by 须为列表: ' + sid)
            for who in raw_pref:
                if not isinstance(who, str) or who not in save_store.HEROINES:
                    raise rr.RoundError('商城商品 preferred_by 包含非法角色: ' + str(who))
                if who not in preferred_by:
                    preferred_by.append(who)
        unlock_req = _normalize_unlock_req(entry.get('unlock_req'))
        for field_text in (name, desc, expire_rule):
            if SHOP_FORBIDDEN_DURATION_RE.search(field_text):
                raise rr.RoundError('商城商品违反红线（禁止修改状态持续时间）: ' + sid)
        raw_wd = entry.get('wardrobe')
        wd_meta = None
        if raw_wd is not None:
            wd_meta = save_store.normalize_wardrobe_meta(raw_wd)
            if not wd_meta:
                raise rr.RoundError('商城商品 wardrobe 元数据无效: ' + sid)
        normalized.append({
            'id': sid, 'name': name, 'shelf': shelf, 'tier': tier, 'grade': grade,
            'grade_label': SHOP_GRADE_META[grade]['short'], 'category': category,
            'usage_mode': usage_mode, 'pack_qty': pack_qty, 'price': price,
            'type': item_type, 'desc': desc, 'duration': duration,
            'expire_rule': expire_rule, 'system_effect': eff,
            'giftable': entry['giftable'], 'max_per_save': cap,
            **({'daily_limit': daily_limit} if daily_limit is not None else {}),
            'unlock_req': unlock_req, 'preferred_by': preferred_by, 'source': 'static',
            **({'wardrobe': wd_meta} if wd_meta else {}),
        })
    tiers = raw.get('tiers') if isinstance(raw.get('tiers'), dict) else {}
    categories = raw.get('categories') if isinstance(raw.get('categories'), dict) else {}
    return {'version': 1, 'tiers': copy.deepcopy(tiers), 'categories': copy.deepcopy(categories), 'items': normalized, 'source': rel}


def _extract_json_object_text(raw_text):
    if isinstance(raw_text, dict):
        return raw_text
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise rr.RoundError('AI进货返回为空')
    cleaned = re.sub(r'<think>[\s\S]*?</think>', '', raw_text, flags=re.I).strip()
    candidates = []
    for fm in re.finditer(r'```(?:json)?\s*([\s\S]*?)```', cleaned, flags=re.I):
        if fm.group(1).strip():
            candidates.append(fm.group(1).strip())
    candidates.append(cleaned)
    first_brace = cleaned.find('{')
    last_brace = cleaned.rfind('}')
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(cleaned[first_brace:last_brace + 1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            continue
    raise rr.RoundError('AI进货返回不是合法 JSON 对象')


_PROSE_SHOP_SPLIT_RE = re.compile(
    r'(?=[【\[]\s*(?:品级\s*)?T[1-4](?:[^】\]]{0,10})?[】\]])'
)
_PROSE_SHOP_ITEM_RE = re.compile(
    r'^[【\[]\s*(?:品级\s*)?(T[1-4])(?:[^】\]]{0,10})?[】\]]\s*'
    r'[「《『"\']?([^（(\[【：:\r\n｜|—\-]{2,32})[」》』"\']?\s*'
    r'(?:[（(]([^）)\r\n]{0,100})[）)]\s*[：:—\-]?\s*|[：:—\-]\s*)(.+)$',
    re.S,
)
_PROSE_SHOP_PRICE_RE = re.compile(r'(\d{1,3})\s*(?:积分|分)')
_PROSE_SHOP_DEFAULT_PRICE = {'T1': 14, 'T2': 30, 'T3': 72, 'T4': 145}


def extract_shop_adds_from_prose(messages):
    """Deterministic fallback extractor for 【T1~T4】 custom shop items when Stage 2 omits/truncates scene_state.shop_adds."""
    if not isinstance(messages, list) or not messages:
        return []
    found = []
    seen = set()
    ordered = [m for m in messages if isinstance(m, dict) and m.get('kind') in ('narration', 'action')] + [
        m for m in messages if isinstance(m, dict) and m.get('kind') not in ('narration', 'action')
    ]
    for msg in ordered:
        text = str(msg.get('text') or '').strip()
        if not text or not re.search(r'[【\[]\s*(?:品级\s*)?T[1-4]', text):
            continue
        for seg in _PROSE_SHOP_SPLIT_RE.split(text):
            chunk = seg.strip().rstrip('｜|').strip()
            if not chunk:
                continue
            m = _PROSE_SHOP_ITEM_RE.match(chunk)
            if not m:
                continue
            grade = m.group(1).upper()
            name = _clean_single_line(m.group(2)).strip(' ：:，,。·—-')[:32]
            meta = _clean_single_line(m.group(3) or '')
            desc = _clean_single_line(m.group(4)).rstrip('｜|').strip()[:180]
            if len(name) < 2 or len(desc) < 6:
                continue
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            pm = _PROSE_SHOP_PRICE_RE.search(meta) or _PROSE_SHOP_PRICE_RE.search(desc)
            price = int(pm.group(1)) if pm else _PROSE_SHOP_DEFAULT_PRICE.get(grade, 22)
            combined = f'{name} {desc}'
            pos_combined = _strip_negated_clauses(combined)
            is_deploy = bool(_REAL_DEPLOYABLE_RE.search(pos_combined) or re.search(r'贴近吸附', pos_combined))
            if is_deploy or re.search(r'防窥|窥视|指纹|显影|暗查|隐蔽|反光微镜|反光镜片|情报|密录|偷窥', pos_combined):
                category = 'covert'
            elif re.search(r'丝绒|丝袜|黑丝|白丝|开档|绷带|护踝|净肤|湿巾|精油|香薰|香氛|眼罩|按摩|足弓|脚踝|酥麻|贴肉|蕾丝|睡裙|睡袍|情趣|挑逗|微醺', pos_combined):
                category = 'sensual'
            else:
                category = 'daily'
            if is_deploy:
                usage_mode = 'deployable_device'
            elif re.search(r'湿巾|净肤巾|精油|按摩油|喷雾|贴片|香片|香囊|糖果|含片|花茶|安神茶|果茶|果酒|饮品|一次性|消耗品', name) or re.search(r'湿巾|净肤巾|精油|按摩油|喷雾|涂抹|擦拭后丢弃|一次性消耗', pos_combined):
                usage_mode = 'consumable_target'
            elif re.search(r'礼盒|连裤|丝袜|黑丝|白丝|睡裙|披肩|首饰|项链|发簪|耳坠', name) or re.search(r'赠予|送出|礼盒装', pos_combined):
                usage_mode = 'gift'
            else:
                usage_mode = 'reusable_tool'
            found.append({
                'name': name,
                'grade': grade,
                'category': category,
                'usage_mode': usage_mode,
                'price': price,
                'pack_qty': 2 if usage_mode == 'consumable_target' else 1,
                'desc': desc,
                'system_effect': '',
            })
            if len(found) >= 3:
                return found
    return found


_PROSE_SHOP_SPEC_LEAD_RE = re.compile(r'[【\[]\s*(?:品级\s*)?T[1-4](?:[^】\]]{0,10})?[】\]]')
_PROSE_SHOP_INTRO_RE = re.compile(r'(?:深渊天平|系统商城|商城已(?:临时)?(?:检索|上架|更新)|定制(?:商品|筹码|货架))')


def sanitize_shop_prose_messages(messages, *, shop_added=None, shop_rejected=None):
    """Strip unverified 【T1~T4】 spec listings from foreground narration so chat text can never contradict the real shop."""
    if not isinstance(messages, list) or not messages:
        return messages
    has_spec = any(
        isinstance(m, dict)
        and _PROSE_SHOP_SPEC_LEAD_RE.search(str(m.get('text') or ''))
        for m in messages
    )
    if not has_spec:
        return messages

    added_n = len(shop_added) if isinstance(shop_added, list) else 0
    if added_n > 0:
        notice = f'深渊天平系统已完成本轮定制核定并上架 {added_n} 件商品至系统商城，实际品级、积分与解锁条件请见下方结算回执或系统商城。'
    elif shop_rejected:
        notice = '深渊天平系统已完成本轮定制核定，具体拦截原因请见下方结算回执。'
    else:
        notice = '深渊天平系统已完成本轮定制核定，具体上架清单请前往系统商城查看。'

    cleaned = []
    inserted_notice = False
    for msg in messages:
        if not isinstance(msg, dict):
            cleaned.append(msg)
            continue
        text = str(msg.get('text') or '')
        m_lead = _PROSE_SHOP_SPEC_LEAD_RE.search(text)
        if not m_lead:
            cleaned.append(msg)
            continue
        prefix = text[:m_lead.start()].strip()
        if prefix and len(prefix) >= 6:
            prefix_clean = re.sub(r'[：:]\s*$', '。', prefix)
            if not inserted_notice:
                prefix_clean = prefix_clean + ('' if prefix_clean.endswith(('。', '！', '？')) else '。') + notice
                inserted_notice = True
            new_msg = dict(msg)
            new_msg['text'] = prefix_clean
            cleaned.append(new_msg)
        else:
            # Pure 【T1~T4】 spec bubble: drop it, and tidy a preceding system-intro bubble ending with '：'
            if not inserted_notice:
                if cleaned and cleaned[-1].get('kind') == 'narration' and _PROSE_SHOP_INTRO_RE.search(str(cleaned[-1].get('text') or '')):
                    prev = dict(cleaned[-1])
                    prev_text = re.sub(r'[（(][^）)]*(?:仅作上架展示|尚未购入持有)[^）)]*[）)]\s*', '', str(prev.get('text') or '')).strip()
                    prev_text = re.sub(r'[：:]\s*$', '。', prev_text)
                    prev['text'] = prev_text + ('' if prev_text.endswith(('。', '！', '？')) else '。') + notice
                    cleaned[-1] = prev
                else:
                    cleaned.append({'kind': 'narration', 'speaker': '', 'text': notice})
                inserted_notice = True
    return cleaned or messages


def _wardrobe_min_grade(wd_meta):
    """Deterministic minimum shop grade required by a wardrobe item's boldness & traits."""
    if not isinstance(wd_meta, dict):
        return 'T1'
    boldness = max(1, min(4, int(wd_meta.get('boldness') or 1)))
    traits = set(wd_meta.get('traits') or ())
    layer = str(wd_meta.get('layer') or 'outer').strip().lower()
    concealable = bool(wd_meta.get('concealable', layer == 'under'))
    if boldness >= 4 or 'hood_muffle' in traits:
        return 'T4'
    if 'blindfold' in traits or (boldness >= 3 and not (layer == 'under' and concealable)):
        return 'T3'
    if boldness >= 2 or bool(traits & {'open_crotch', 'collar_leash', 'garter'}):
        return 'T2'
    return 'T1'


def _synthesize_fallback_consumable_buff(grade, category):
    """Synthesize a compliant grade-capped buff so consumable_target items are never zero-effect shells."""
    fb_turns = 2 if grade == 'T1' else (3 if grade == 'T2' else 4)
    fb_lv = 'L1' if grade == 'T1' else ('L2' if grade in ('T2', 'T3') else 'L3')
    if category == 'sensual':
        return f'buff:温感催动:{fb_turns}:{fb_lv}:sensual:actor:温和升温软化防备，提升贴近触碰感官反馈'
    if category == 'covert':
        return f'buff:沉稳隐蔽:{fb_turns}:{fb_lv}:stealth:host:静默掩护行动痕迹，降低旁人起疑可能'
    return f'buff:舒缓照料:{fb_turns}:{fb_lv}:medical:actor:温润舒缓缓解疲倦，借正当护理自然拉近照料距离'


def _alloc_next_dyn_seq(shop_box):
    """Allocate monotonic next DYN-* sequence number resilient to out-of-sync next_dyn_seq."""
    existing_dyn = list((shop_box or {}).get('dynamic_catalog') or [])
    max_existing = max(
        (
            int(m.group(1))
            for it in existing_dyn
            if isinstance(it, dict)
            for m in (re.fullmatch(r'DYN-(\d+)', str(it.get('id') or '')),)
            if m
        ),
        default=0,
    )
    return max(1, int((shop_box or {}).get('next_dyn_seq') or 1), max_existing + 1)


def _append_dynamic_catalog_with_eviction(shop_box, new_items, *, next_seq=None):
    """Append canonical dynamic shop items and auto-evict oldest entries beyond SHOP_DYNAMIC_LIMIT."""
    existing_dyn = [
        norm for it in list((shop_box or {}).get('dynamic_catalog') or [])
        if (norm := save_store.normalize_dynamic_shop_item(it)) is not None
    ]
    clean_new = [
        norm for it in list(new_items or [])
        if (norm := save_store.normalize_dynamic_shop_item(it)) is not None
    ]
    combined_dyn = existing_dyn + clean_new
    evicted_items = combined_dyn[:-SHOP_DYNAMIC_LIMIT] if len(combined_dyn) > SHOP_DYNAMIC_LIMIT else []
    shop_box['dynamic_catalog'] = combined_dyn[-SHOP_DYNAMIC_LIMIT:]
    if next_seq is not None:
        shop_box['next_dyn_seq'] = max(_alloc_next_dyn_seq(shop_box), int(next_seq))
    else:
        shop_box['next_dyn_seq'] = _alloc_next_dyn_seq(shop_box)
    return [str(it.get('name') or it.get('id') or '') for it in evicted_items if isinstance(it, dict)]


def apply_scene_shop_adds(st, root, shop_adds, *, query='', confirm_evict=False):
    """Validate and append in-story custom shop items (from scene_state.shop_adds) into st['shop']['dynamic_catalog'].

    When the dynamic shelf is already at SHOP_DYNAMIC_LIMIT (30) and `confirm_evict=False` (default in-story
    auto-restock with no confirmation UI), excess proposals are staged into `shop.pending_restock_proposals`
    instead of silently evicting existing shelf items. Pass `confirm_evict=True` after explicit confirmation
    to evict oldest entries in order.
    """
    if not isinstance(shop_adds, list) or not shop_adds:
        return {'added': [], 'rejected': [], 'pending_proposals': []}
    catalog = load_shop_catalog(root, optional=True)
    shop_obj = st.setdefault('shop', {'redeemed': {}, 'recent': [], 'echoes': [], 'dynamic_catalog': [], 'next_dyn_seq': 1})
    existing_dyn = list(shop_obj.get('dynamic_catalog') or [])
    existing_names = [it['name'] for it in catalog.get('items', [])] + [
        it.get('name', '') for it in existing_dyn if isinstance(it, dict) and it.get('name')
    ]
    next_seq = _alloc_next_dyn_seq(shop_obj)
    try:
        validated = validate_dynamic_shop_items(
            {'shopkeeper_reply': '', 'items': shop_adds},
            existing_names,
            next_seq,
            query=query,
        )
    except rr.RoundError as exc:
        return {'added': [], 'rejected': [str(exc)], 'pending_proposals': []}
    if confirm_evict:
        evicted_names = _append_dynamic_catalog_with_eviction(
            shop_obj, validated['items'], next_seq=validated['next_dyn_seq'],
        )
        return {
            'added': validated['items'],
            'rejected': validated['rejected_reasons'],
            'evicted': evicted_names,
            'pending_proposals': [],
        }
    free_slots = max(0, SHOP_DYNAMIC_LIMIT - len(existing_dyn))
    to_add = validated['items'][:free_slots]
    overflow = validated['items'][free_slots:]
    evicted_names = []
    if to_add:
        evicted_names = _append_dynamic_catalog_with_eviction(
            shop_obj, to_add, next_seq=next_seq + len(to_add),
        )
    if overflow:
        pend = list(shop_obj.get('pending_restock_proposals') or [])
        room = max(0, 12 - len(pend))
        excess = overflow[room:]
        if excess:
            validated['rejected_reasons'].append('待上架提案已满，请先处理旧提案。本次未保存：' + '、'.join(x['name'] for x in excess))
        overflow = overflow[:room]
        for ov in overflow:
            ov_copy = copy.deepcopy(ov)
            ov_copy['pending_reason'] = f'动态货架已满 {SHOP_DYNAMIC_LIMIT} 件，已转为待确认提案（不自动淘汰旧商品）'
            pend.append(ov_copy)
        shop_obj['pending_restock_proposals'] = pend
    rejected_list = list(validated['rejected_reasons'])
    if overflow:
        ov_names = '、'.join(str(x.get('name') or '') for x in overflow if isinstance(x, dict))
        rejected_list.append(
            f'动态货架已达 {SHOP_DYNAMIC_LIMIT} 件上限，以下提案已保留为待确认预览（未自动淘汰既有商品）：{ov_names}'
        )
    return {
        'added': to_add,
        'rejected': rejected_list,
        'evicted': evicted_names,
        'pending_proposals': overflow,
    }


def validate_dynamic_shop_items(raw_payload, existing_names, next_seq, *, query=''):
    """Deterministically validate, sanitize, price-clamp, and anti-cheat-filter custom shop items."""
    obj = _extract_json_object_text(raw_payload)
    reply = _clean_single_line(obj.get('shopkeeper_reply') or '')[:120]
    raw_items = obj.get('items')
    if not isinstance(raw_items, list) or not raw_items:
        raise rr.RoundError('定制进货未返回任何有效商品条目')
    seen_names = {str(n).strip().casefold() for n in (existing_names or ()) if str(n).strip()}
    seq = max(1, int(next_seq or 1))
    clean_items = []
    rejected = []

    for entry in raw_items[:4]:
        if not isinstance(entry, dict):
            rejected.append('条目非对象')
            continue
        name = _clean_single_line(entry.get('name') or '')[:32]
        desc = _clean_single_line(entry.get('desc') or '')[:180]
        if len(name) < 2 or len(desc) < 6:
            rejected.append(f'{name or "空名"}:名称或描述过短')
            continue
        if name.casefold() in seen_names:
            rejected.append(f'{name}:与现有货架重名')
            continue
        raw_eff = _clean_single_line(entry.get('system_effect') or '')
        combined_text = f'{name} {desc} {raw_eff}'
        forbidden_scan_text = f'{_strip_negated_clauses(f"{name} {desc}")} {raw_eff}'
        if _is_forbidden_custom_shop_text(forbidden_scan_text, raw_eff):
            rejected.append(f'{name}:触碰防崩与非修改器底线（自定义道具仅可间接辅助或使用合规宿主体能法则，严禁直接增减其他面板数值或篡改时效）')
            continue
        is_host_law = save_store.is_host_law_effect(raw_eff)
        usage_mode = str(entry.get('usage_mode') or '').strip()
        if is_host_law:
            usage_mode = 'reusable_tool'
        elif usage_mode not in ('gift', 'consumable_target', 'reusable_tool', 'deployable_device'):
            if raw_eff.startswith('deploy_device:'):
                usage_mode = 'deployable_device'
            elif raw_eff.startswith('buff:'):
                usage_mode = 'consumable_target'
            else:
                usage_mode = 'gift'
        category = str(entry.get('category') or '').strip()
        if category not in ('sensual', 'covert', 'daily'):
            category = 'covert' if (usage_mode == 'deployable_device' or is_host_law) else 'sensual'
        # Validate and sanitize system_effect (never allow host_stamina on AI restocked items)
        eff = ''
        blevel_now = ''
        bturns_now = 0
        if raw_eff.startswith('buff:'):
            parsed_raw = parse_buff_effect_v3(raw_eff) if VALID_SYSTEM_EFFECT_RE.fullmatch(raw_eff) else None
            if not parsed_raw or parsed_raw['effect_id'] in ('inactive','physiology'):
                rejected.append(f'{name} 作用对象与效果不匹配')
                continue
        if raw_eff.startswith('host_stamina:'):
            eff = ''
        elif is_host_law:
            eff = raw_eff
        elif raw_eff and VALID_SYSTEM_EFFECT_RE.fullmatch(raw_eff):
            if raw_eff.startswith('buff:'):
                parsed_b = parse_buff_effect_v3(raw_eff, item_category=category, item_blob=f'{name} {desc}', usage_mode=usage_mode)
                if parsed_b:
                    bname = parsed_b['name'][:12]
                    bturns = max(1, min(4, parsed_b['turns']))
                    blevel = parsed_b['tier']
                    bdomain = parsed_b['domain']
                    bscope = parsed_b['scope']
                    bdesc = parsed_b['desc'][:55]
                    blevel_now = blevel
                    bturns_now = bturns
                    eff = f'buff:{bname}:{bturns}:{blevel}:{bdomain}:{bscope}:{bdesc}'
            elif raw_eff.startswith('aura:'):
                parsed_a = _parse_aura_effect(raw_eff)
                if parsed_a:
                    aname, alevel, adesc = parsed_a
                    blevel_now = alevel
                    eff = f'aura:{aname[:12]}:{alevel}:{adesc[:55]}'
            elif raw_eff.startswith('deploy_device:'):
                eff = raw_eff
        # Infer deterministic T1-T4 custom item grade by actual effect strength (allow genuine T1 daily/light-sensual/physical-covert items!)
        try:
            raw_price = int(entry.get('price'))
        except (TypeError, ValueError):
            raw_price = 16
        ai_grade = str(entry.get('grade') or '').strip().upper()
        if ai_grade not in SHOP_GRADE_ORDER:
            ai_grade = 'T1'
        pos_text = _strip_negated_clauses(f'{name} {desc}')
        pos_combined = _strip_negated_clauses(combined_text)
        # Auto-correct Stage 2 hallucinated deployable_device / deploy_device:* on pure physical T1 tools (e.g. optical mirror pen)
        if (
            ai_grade == 'T1'
            and raw_price <= 20
            and (usage_mode == 'deployable_device' or eff.startswith('deploy_device:'))
            and not _REAL_DEPLOYABLE_RE.search(pos_text)
            and not SHOP_GRADE_T3_RE.search(pos_text)
        ):
            usage_mode = 'reusable_tool'
            eff = ''
        if usage_mode == 'deployable_device' and not eff.startswith('deploy_device:'):
            eff = 'deploy_device:audio' if re.search(r'录音|拾音|窃听|麦克风', pos_combined) else (
                'deploy_device:aroma' if re.search(r'扩香|香薰机|香氛机', pos_combined) else (
                    'deploy_device:camera_pro' if re.search(r'全息中控|抗反窃听', pos_combined) else 'deploy_device:camera'
                )
            )
        if usage_mode != 'deployable_device' and eff.startswith('deploy_device:'):
            usage_mode = 'deployable_device'
            category = 'covert'
        wd_meta, wd_min_grade, eff = _normalize_wardrobe_shop_item_common(
            entry, name=name, desc=desc, raw_eff=eff, require_wardrobe=False,
        )
        if wd_meta:
            usage_mode = 'gift'
        min_grade = 'T1'
        if SHOP_GRADE_T4_RE.search(pos_combined) or eff == 'deploy_device:camera_pro' or raw_price >= 110 or wd_min_grade == 'T4':
            min_grade = 'T4'
        elif (
            usage_mode == 'deployable_device'
            or eff.startswith('deploy_device:')
            or (eff.startswith('aura:') and blevel_now == 'L2')
            or bturns_now >= 4
            or blevel_now == 'L3'
            or wd_min_grade == 'T3'
            or (not wd_meta and SHOP_GRADE_T3_RE.search(pos_combined))
            or raw_price >= 55
        ):
            min_grade = 'T3'
        elif (
            bturns_now >= 3
            or blevel_now == 'L2'
            or is_host_law
            or wd_min_grade == 'T2'
            or (not wd_meta and SHOP_GRADE_T2_RE.search(pos_combined))
            or raw_price >= 22
        ):
            min_grade = 'T2'
        grade = ai_grade if SHOP_GRADE_ORDER[ai_grade] >= SHOP_GRADE_ORDER[min_grade] else min_grade
        gmeta = SHOP_GRADE_META[grade]

        # Enforce grade-specific system_effect bounds (duration & buff tier L1/L2/L3 & host law bounds)
        if is_host_law and eff:
            eff, grade = _clamp_host_law_effect(eff, grade)
            gmeta = SHOP_GRADE_META[grade]
            usage_mode = 'reusable_tool'
        if grade == 'T1' and eff.startswith('deploy_device:'):
            grade = 'T3'
            gmeta = SHOP_GRADE_META[grade]
        if eff.startswith('buff:'):
            parsed_b = parse_buff_effect_v3(eff, item_category=category, item_blob=f'{name} {desc}', usage_mode=usage_mode)
            if parsed_b:
                bname = parsed_b['name'][:12]
                bturns = parsed_b['turns']
                blevel = parsed_b['tier']
                bdomain = parsed_b['domain']
                bscope = parsed_b['scope']
                bdesc = parsed_b['desc'][:55]
                if grade == 'T1':
                    bturns = min(2, max(1, bturns))
                    blevel = 'L1'
                elif grade == 'T2':
                    bturns = min(3, max(1, bturns))
                    blevel = 'L2' if blevel in ('L2', 'L3') else 'L1'
                elif grade == 'T3':
                    bturns = min(4, max(1, bturns))
                    blevel = blevel if blevel in ('L2', 'L3') else 'L2'
                else:
                    bturns = min(4, max(1, bturns))
                    blevel = 'L3'
                eff = f'buff:{bname}:{bturns}:{blevel}:{bdomain}:{bscope}:{bdesc}'
        elif eff.startswith('aura:'):
            parsed_a2 = _parse_aura_effect(eff)
            if parsed_a2:
                aname2, alevel2, adesc2 = parsed_a2
                max_aura = 'L2' if grade in ('T3', 'T4') else 'L1'
                eff_alevel = 'L2' if (alevel2 == 'L2' and max_aura == 'L2') else 'L1'
                eff = f'aura:{aname2[:12]}:{eff_alevel}:{adesc2[:55]}'
        elif usage_mode == 'consumable_target' and not eff:
            # Consumable target items must not be zero-effect shells: synthesize a compliant grade-capped buff.
            eff = _synthesize_fallback_consumable_buff(grade, category)

        # Deterministic price clamping + derived tier alignment per grade
        price = max(gmeta['min_price'], min(gmeta['max_price'], raw_price))
        tier = 'low' if grade == 'T1' else ('mid' if grade == 'T2' else 'high')

        try:
            pack_qty = int(entry.get('pack_qty') or 1)
        except (TypeError, ValueError):
            pack_qty = 1
        pack_qty = max(1, min(3, pack_qty)) if usage_mode == 'consumable_target' else 1
        try:
            max_cap = int(entry.get('max_per_save') or gmeta['max_per_save'])
        except (TypeError, ValueError):
            max_cap = gmeta['max_per_save']
        max_cap = max(1, min(gmeta['max_per_save'], max_cap))

        # Sanitize & floor-enforce category-aware unlock_req per grade (prevents Turn-1 95-affection bypass while unblocking daily gifts)
        req_in = entry.get('unlock_req') if isinstance(entry.get('unlock_req'), dict) else {}
        def _clamp_req(k, hi=100):
            try:
                return max(0, min(hi, int(req_in.get(k) or 0)))
            except (TypeError, ValueError):
                return 0
        min_biz = _clamp_req('min_biz', 100)
        min_aff = _clamp_req('min_any_affection', 100)
        min_dep = _clamp_req('min_max_depravity', 100)
        min_charm = _clamp_req('min_charm', 100)
        mode_req = str(req_in.get('mode') or 'all').strip().lower()
        if mode_req not in ('all', 'any'):
            mode_req = 'all'

        is_covert_or_device = (category == 'covert' or usage_mode == 'deployable_device')
        is_daily = (category == 'daily' and not is_covert_or_device)
        if grade == 'T2':
            if is_covert_or_device:
                min_aff = 0
                min_biz = max(min_biz, 10)
                min_dep = 0
                min_charm = 0
                mode_req = 'all'
            elif is_daily:
                if min_aff > 0:
                    min_aff = max(min_aff, 72)
                if min_biz > 0:
                    min_biz = max(min_biz, 10)
                if min_charm > 0:
                    min_charm = max(min_charm, 74)
                if min_biz < 10 and min_charm < 74:
                    min_biz = max(min_biz, 10)
                    min_charm = max(min_charm, 74)
                    min_dep = 0
                    mode_req = 'any'
                elif min_aff > 0:
                    mode_req = 'any'
            else:
                if min_aff > 0:
                    min_aff = max(min_aff, 72)
                if min_biz > 0:
                    min_biz = max(min_biz, 10)
                if min_dep > 0:
                    min_dep = max(min_dep, 6)
                if min_charm > 0:
                    min_charm = max(min_charm, 74)
                if min_biz < 10 and min_dep < 6 and min_charm < 74:
                    min_biz = max(min_biz, 10)
                    min_dep = max(min_dep, 6)
                    min_charm = max(min_charm, 74)
                    mode_req = 'any'
                elif min_aff > 0:
                    mode_req = 'any'
        elif grade == 'T3':
            if is_covert_or_device:
                min_aff = 0
                min_biz = max(min_biz, 24)
                min_dep = 0
                min_charm = 0
                mode_req = 'all'
            elif is_daily:
                if min_aff > 0:
                    min_aff = max(min_aff, 82)
                min_biz = max(min_biz, 22)
                min_charm = max(min_charm, 76)
                min_dep = 0
                mode_req = 'any'
            else:
                if min_aff > 0:
                    min_aff = max(min_aff, 82)
                min_biz = max(min_biz, 28)
                min_dep = max(min_dep, 15)
                min_charm = 0
                mode_req = 'any'
        elif grade == 'T4':
            if is_covert_or_device:
                min_aff = 0
                min_biz = max(min_biz, 45)
                min_dep = 0
                min_charm = 0
                mode_req = 'all'
            elif is_daily:
                if min_aff > 0:
                    min_aff = max(min_aff, 90)
                min_biz = max(min_biz, 45)
                min_charm = max(min_charm, 82)
                min_dep = 0
                mode_req = 'any'
            else:
                if min_aff > 0:
                    min_aff = max(min_aff, 90)
                min_biz = max(min_biz, 50)
                min_dep = max(min_dep, 28)
                min_charm = 0
                mode_req = 'any'

        unlock_req = None
        if min_biz > 0 or min_aff > 0 or min_dep > 0 or min_charm > 0:
            unlock_req = {}
            if min_biz > 0:
                unlock_req['min_biz'] = min_biz
            if min_aff > 0:
                unlock_req['min_any_affection'] = min_aff
            if min_dep > 0:
                unlock_req['min_max_depravity'] = min_dep
            if min_charm > 0:
                unlock_req['min_charm'] = min_charm
            if len(unlock_req) > 1:
                unlock_req['mode'] = mode_req
        did = f'DYN-{seq:03d}'
        seq += 1
        seen_names.add(name.casefold())
        is_cons = (usage_mode == 'consumable_target')
        raw_pby = entry.get('preferred_by')
        pref_by = list(dict.fromkeys(
            str(x).strip() for x in (raw_pby if isinstance(raw_pby, list) else [])
            if isinstance(x, str) and str(x).strip() in save_store.HEROINES
        ))
        raw_shelf_dyn = str(entry.get('shelf') or '').strip().lower()
        shelf_dyn = raw_shelf_dyn if raw_shelf_dyn in ('abyss', 'concierge') else ('concierge' if category == 'daily' else 'abyss')
        item_rec = {
            'id': did,
            'name': name,
            'shelf': shelf_dyn,
            'grade': grade,
            'grade_label': gmeta['short'],
            'tier': tier,
            'category': category,
            'usage_mode': usage_mode,
            'pack_qty': pack_qty,
            'price': price,
            'type': '临时性（消耗品）' if is_cons else '永久性',
            'desc': desc,
            'duration': '无',
            'expire_rule': '消耗归零后归档' if is_cons else '无',
            'system_effect': eff,
            'giftable': (usage_mode == 'gift'),
            'max_per_save': max_cap,
            'unlock_req': unlock_req,
            'source': 'ai_restock',
            'query': _clean_single_line(query)[:80],
        }
        if pref_by:
            item_rec['preferred_by'] = pref_by
        tip_in = _clean_single_line(entry.get('tactical_tip') or '').replace('|', '').strip()[:80]
        if tip_in:
            item_rec['tactical_tip'] = tip_in
        if wd_meta:
            item_rec['wardrobe'] = wd_meta
        clean_items.append(save_store.normalize_dynamic_shop_item(item_rec) or item_rec)
        if len(clean_items) >= 3:
            break

    if not clean_items:
        detail = '；'.join(rejected[:3]) if rejected else '无符合规范的条目'
        raise rr.RoundError('本次定制商品均未通过防崩与平衡校验：' + detail)
    if not reply:
        reply = f"已为你调货上架 {len(clean_items)} 件新品：{'、'.join(it['name'] for it in clean_items)}。"
    return {
        'shopkeeper_reply': reply,
        'items': clean_items,
        'next_dyn_seq': seq,
        'rejected_reasons': rejected,
    }


def intel_catalog_path(root):
    cfg_path = Path(root) / 'txt文件/互动运行配置.json'
    if cfg_path.is_file():
        cfg = rr.load_request(cfg_path.read_text(encoding='utf-8'))
        intel_cfg = cfg.get('intel')
        if isinstance(intel_cfg, dict) and isinstance(intel_cfg.get('catalog'), str) and intel_cfg['catalog'].strip():
            return intel_cfg['catalog'].strip()
    return INTEL_CATALOG_DEFAULT


def load_intel_catalog(root, optional=False):
    """Load and validate authoritative commercial intel catalog."""
    rel = intel_catalog_path(root)
    path = Path(root) / rel
    if not path.is_file():
        if optional:
            return {'version': 1, 'leverage_min_biz': 60, 'items': [], 'source': rel}
        raise rr.RoundError('缺少权威商业情报目录：' + rel)
    raw = rr.load_request(path.read_text(encoding='utf-8'))
    rr._keys(raw, {'version', 'leverage_min_biz', 'items'}, '商业情报目录', {'version', 'items'})
    if raw.get('version') != 1 or not isinstance(raw.get('items'), list):
        raise rr.RoundError('商业情报目录版本或结构无效')
    leverage_min = int(raw.get('leverage_min_biz', 60))
    seen_ids = set()
    items = []
    req = {'id', 'name', 'min_biz', 'min_su_ab_contacts', 'desc', 'effect_summary', 'effects'}
    for entry in raw['items']:
        rr._keys(entry, req, '商业情报条目', req)
        iid = entry['id']
        if not isinstance(iid, str) or not re.fullmatch(r'INTEL-\d+', iid) or iid in seen_ids:
            raise rr.RoundError('商业情报ID无效或重复: ' + str(iid))
        seen_ids.add(iid)
        items.append({
            'id': iid,
            'name': rr._text(entry['name'], 'intel.name', 60).strip(),
            'min_biz': int(entry['min_biz']),
            'min_su_ab_contacts': int(entry['min_su_ab_contacts']),
            'desc': rr._text(entry['desc'], 'intel.desc', 240).strip(),
            'effect_summary': rr._text(entry['effect_summary'], 'intel.effect_summary', 240).strip(),
            'effects': copy.deepcopy(entry['effects']),
        })
    return {'version': 1, 'leverage_min_biz': leverage_min, 'items': items, 'source': rel}


def parse_intel_block(content):
    """Parse 【商业情报与杠杆状态】 from 全局记忆库.txt; missing block defaults cleanly."""
    out = {
        'held': [], 'consumed': [], 'su_ab_contacts': 0,
        'leverage_armed': '', 'leverage_charges': 0,
        'pr_suppress_day': 0, 'leverage_refill_day': 0,
    }
    if not content or INTEL_ANCHOR not in content:
        return out
    m = re.search(rf'(?m)({re.escape(INTEL_ANCHOR)}.*?)(?=\n【|\n▲ 第一层：|\Z)', content, re.S)
    if not m:
        return out
    block = m.group(1)
    hm = re.search(r'^持有情报：([^\n]+)', block, re.M)
    if hm and hm.group(1).strip() not in ('（无）', '(无)', '无', ''):
        out['held'] = list(dict.fromkeys(re.findall(r'INTEL-\d+', hm.group(1))))
    cm = re.search(r'^已耗情报：([^\n]+)', block, re.M)
    if cm and cm.group(1).strip() not in ('（无）', '(无)', '无', ''):
        out['consumed'] = list(dict.fromkeys(re.findall(r'INTEL-\d+', cm.group(1))))
    sm = re.search(r'^苏婉青AB接触：\s*(\d+)', block, re.M)
    if sm:
        out['su_ab_contacts'] = int(sm.group(1))
    lm = re.search(r'^商业杠杆预备：([^\n]+)', block, re.M)
    if lm:
        im = re.search(r'INTEL-\d+', lm.group(1))
        if im and im.group(0) in out['held']:
            out['leverage_armed'] = im.group(0)
    lcm = re.search(r'^商业杠杆护盾：[^\n]*?(\d+)', block, re.M)
    if lcm:
        out['leverage_charges'] = max(0, min(4, int(lcm.group(1))))
    prm = re.search(r'^资本公关压风声：第\s*(\d+)\s*天', block, re.M)
    if prm:
        out['pr_suppress_day'] = max(0, int(prm.group(1)))
    rfm = re.search(r'^再生暗牌充能：第\s*(\d+)\s*天', block, re.M)
    if rfm:
        out['leverage_refill_day'] = max(0, int(rfm.group(1)))
    return out


def director_config(root):
    cfg = copy.deepcopy(DIRECTOR_DEFAULTS)
    cfg_path = Path(root) / 'txt文件/互动运行配置.json'
    if cfg_path.is_file():
        raw = rr.load_request(cfg_path.read_text(encoding='utf-8'))
        d = raw.get('director')
        if isinstance(d, dict):
            for k, v in d.items():
                if k in cfg:
                    cfg[k] = copy.deepcopy(v)
    return cfg


def load_world_beats(root, optional=True):
    cfg = director_config(root)
    rel = str(cfg.get('catalog') or DIRECTOR_CATALOG_DEFAULT).strip()
    path = Path(root) / rel
    if not path.is_file():
        if optional:
            return {
                'version': 1, 'beats': [], 'channels': dict(DIRECTOR_DEFAULT_CHANNELS),
                'spark_matrix': {}, 'sensual_spark_matrix': {}, 'offstage_clocks': {},
                'catalyst_types': [], 'oblique_twists': [], 'cliche_ban_defaults': [],
                'source': rel,
            }
        raise rr.RoundError('缺少世界变故库：' + rel)
    raw = rr.load_request(path.read_text(encoding='utf-8'))
    beats = raw.get('beats')
    if not isinstance(beats, list):
        raise rr.RoundError('世界变故库结构无效')
    channels = raw.get('channels') if isinstance(raw.get('channels'), dict) else dict(DIRECTOR_DEFAULT_CHANNELS)
    spark_matrix = raw.get('spark_matrix') if isinstance(raw.get('spark_matrix'), dict) else {}
    sensual_spark_matrix = raw.get('sensual_spark_matrix') if isinstance(raw.get('sensual_spark_matrix'), dict) else {}
    offstage_clocks = raw.get('offstage_clocks') if isinstance(raw.get('offstage_clocks'), dict) else {}
    catalyst_types = [x for x in (raw.get('catalyst_types') or []) if isinstance(x, dict)]
    oblique_twists = [str(x).strip() for x in (raw.get('oblique_twists') or []) if str(x).strip()]
    cliche_ban_defaults = [str(x).strip() for x in (raw.get('cliche_ban_defaults') or []) if str(x).strip()]
    return {
        'version': int(raw.get('version', 1)),
        'beats': beats,
        'channels': channels,
        'spark_matrix': spark_matrix,
        'sensual_spark_matrix': sensual_spark_matrix,
        'offstage_clocks': offstage_clocks,
        'catalyst_types': catalyst_types,
        'oblique_twists': oblique_twists,
        'cliche_ban_defaults': cliche_ban_defaults,
        'source': rel,
    }


def _default_director_state():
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
        'active_threads': [],
        'next_thread_seq': 1,
        'offstage_clocks': {},
        'recent_channels': [],
        'recent_motifs': [],
    }


def parse_director_block(content):
    """Parse 【世界导演状态】 compact JSON from 全局记忆库.txt; missing block or legacy v1 fields default cleanly."""
    out = _default_director_state()
    if not content or DIRECTOR_ANCHOR not in content:
        return out
    m = re.search(rf'(?m)^{re.escape(DIRECTOR_ANCHOR)}[ \t]*\n([^\n]+)', content)
    if not m:
        return out
    try:
        raw = json.loads(m.group(1).strip())
    except ValueError:
        return out
    if not isinstance(raw, dict):
        return out
    for int_k in ('calm_streak', 'global_cooldown', 'turns_since_beat', 'scene_turns', 'clock_tick_acc', 'sensual_drought', 'heroine_cd'):
        val = raw.get(int_k)
        if type(val) is int and val >= 0:
            out[int_k] = val
    if isinstance(raw.get('scene_location'), str):
        out['scene_location'] = raw['scene_location']
    if raw.get('last_time_slot') in ('', 'morning', 'afternoon', 'evening', 'night'):
        out['last_time_slot'] = raw['last_time_slot']
    if isinstance(raw.get('event_cooldowns'), dict):
        out['event_cooldowns'] = {
            str(k): int(v) for k, v in raw['event_cooldowns'].items()
            if isinstance(k, str) and type(v) is int and v > 0
        }
    if isinstance(raw.get('consumed_once'), list):
        out['consumed_once'] = list(dict.fromkeys(str(x) for x in raw['consumed_once'] if isinstance(x, str) and x))
    if isinstance(raw.get('pending_seeds'), list):
        seeds = []
        for s in raw['pending_seeds']:
            if isinstance(s, dict) and isinstance(s.get('seed_id'), str) and s['seed_id']:
                seeds.append({
                    'seed_id': s['seed_id'],
                    'summary': str(s.get('summary') or '')[:120],
                    'age': int(s.get('age') or 0) if type(s.get('age', 0)) is int else 0,
                })
        out['pending_seeds'] = seeds[-DIRECTOR_SEED_LIMIT:]
    max_seq = 0
    if isinstance(raw.get('active_threads'), list):
        threads = []
        seen_ids = set()
        for t in raw['active_threads']:
            if not isinstance(t, dict):
                continue
            tid = str(t.get('id') or '').strip()
            topic = _clean_single_line(t.get('topic') or '')[:60]
            if not tid or not topic or tid in seen_ids:
                continue
            seen_ids.add(tid)
            who_raw = t.get('who') if isinstance(t.get('who'), list) else []
            who = [str(w).strip() for w in who_raw if isinstance(w, str) and str(w).strip() in DIRECTOR_VALID_PEOPLE]
            tension = 'hard' if t.get('tension') == 'hard' else 'soft'
            age = t.get('age') if type(t.get('age')) is int and t.get('age') >= 0 else 0
            touches = t.get('touches') if type(t.get('touches')) is int and t.get('touches') >= 0 else 0
            threads.append({
                'id': tid, 'who': who, 'topic': topic,
                'tension': tension, 'age': age, 'touches': touches,
            })
            tm = re.fullmatch(r'TH-(\d+)', tid)
            if tm:
                max_seq = max(max_seq, int(tm.group(1)))
        out['active_threads'] = threads[-8:]
    seq_val = raw.get('next_thread_seq')
    if type(seq_val) is int and seq_val >= 1:
        out['next_thread_seq'] = max(seq_val, max_seq + 1)
    else:
        out['next_thread_seq'] = max(1, max_seq + 1)
    if isinstance(raw.get('offstage_clocks'), dict):
        clocks = {}
        for cid, cst in raw['offstage_clocks'].items():
            if not isinstance(cid, str) or not cid or not isinstance(cst, dict):
                continue
            p_val = cst.get('p') if type(cst.get('p')) is int and cst.get('p') >= 0 else 0
            ph_val = cst.get('ph') if type(cst.get('ph')) is int and cst.get('ph') >= 0 else 0
            so_val = bool(cst.get('so'))
            cd_val = cst.get('cd') if type(cst.get('cd')) is int and cst.get('cd') >= 0 else 0
            clocks[cid] = {'p': p_val, 'ph': ph_val, 'so': so_val, 'cd': cd_val}
        out['offstage_clocks'] = clocks
    if isinstance(raw.get('recent_channels'), list):
        out['recent_channels'] = [str(c).strip() for c in raw['recent_channels'] if isinstance(c, str) and c.strip()][-8:]
    if isinstance(raw.get('recent_motifs'), list):
        out['recent_motifs'] = [str(m).strip() for m in raw['recent_motifs'] if isinstance(m, str) and m.strip()][-6:]
    return out


def write_director_block(content, dstate):
    """Write 【世界导演状态】 cleanly into pre-L1 region before 【回合生命周期】 or ▲ 第一层：."""
    clean = _default_director_state()
    clean.update({
        'calm_streak': max(0, int(dstate.get('calm_streak', 0))),
        'global_cooldown': max(0, int(dstate.get('global_cooldown', 0))),
        'turns_since_beat': max(0, int(dstate.get('turns_since_beat', 99))),
        'scene_location': str(dstate.get('scene_location') or ''),
        'scene_turns': max(0, int(dstate.get('scene_turns', 0))),
        'clock_tick_acc': max(0, int(dstate.get('clock_tick_acc', 0))),
        'sensual_drought': max(0, int(dstate.get('sensual_drought', 0))),
        'heroine_cd': max(0, int(dstate.get('heroine_cd', 0))),
        'last_time_slot': str(dstate.get('last_time_slot') or '') if dstate.get('last_time_slot') in ('', 'morning', 'afternoon', 'evening', 'night') else '',
        'event_cooldowns': {k: int(v) for k, v in (dstate.get('event_cooldowns') or {}).items() if int(v) > 0},
        'consumed_once': list(dict.fromkeys(str(x) for x in (dstate.get('consumed_once') or []) if x)),
        'pending_seeds': list(dstate.get('pending_seeds') or [])[-DIRECTOR_SEED_LIMIT:],
        'active_threads': list(dstate.get('active_threads') or [])[-8:],
        'next_thread_seq': max(1, int(dstate.get('next_thread_seq', 1))),
        'offstage_clocks': {
            str(k): {
                'p': max(0, int(v.get('p', 0))),
                'ph': max(0, int(v.get('ph', 0))),
                'so': bool(v.get('so', False)),
                'cd': max(0, int(v.get('cd', 0))),
            }
            for k, v in (dstate.get('offstage_clocks') or {}).items()
            if isinstance(k, str) and k and isinstance(v, dict)
        },
        'recent_channels': [str(c) for c in (dstate.get('recent_channels') or []) if isinstance(c, str) and c][-8:],
        'recent_motifs': [str(m).strip() for m in (dstate.get('recent_motifs') or []) if isinstance(m, str) and m.strip()][-6:],
    })
    encoded = json.dumps(clean, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    block = DIRECTOR_ANCHOR + '\n' + encoded + '\n'
    m = re.search(rf'(?m)({re.escape(DIRECTOR_ANCHOR)}[ \t]*\n[^\n]*\n?)', content)
    if m:
        return content[:m.start(1)] + block + content[m.end(1):]
    for anchor in ('【回合生命周期】', '▲ 第一层：'):
        idx = content.find(anchor)
        if idx != -1:
            prefix = content[:idx]
            sep = '' if prefix.endswith('\n\n') else ('\n' if prefix.endswith('\n') else '\n\n')
            return prefix + sep + block + '\n' + content[idx:]
    return content.rstrip('\n') + '\n\n' + block


def _clock_time_slot(clock):
    if not isinstance(clock, dict) or not isinstance(clock.get('time'), str) or ':' not in clock['time']:
        return 'morning'
    try:
        hour = int(clock['time'].split(':', 1)[0])
    except ValueError:
        return 'morning'
    if 6 <= hour < 12:
        return 'morning'
    if 12 <= hour < 18:
        return 'afternoon'
    if 18 <= hour < 23:
        return 'evening'
    return 'night'


def _is_boundary_window(clock, weekday):
    if not isinstance(clock, dict) or not isinstance(clock.get('time'), str) or ':' not in clock['time']:
        return False
    try:
        h, m = map(int, clock['time'].split(':', 1))
    except ValueError:
        return False
    hhmm = h * 60 + m
    is_workday = weekday in ('周一', '周二', '周三', '周四', '周五')
    if is_workday and (945 <= hhmm <= 980 or 1005 <= hhmm <= 1040):
        return True  # 沈知韫下班交界 / 徐念薇转工作室交界
    if (weekday in ('周二', '周五') and 930 <= hhmm <= 1110) or (weekday == '周日' and 600 <= hhmm <= 900):
        return True  # 苏婉青请安窗
    if hhmm >= 1380 or hhmm < 120:
        return True  # 深夜 23:00-02:00
    return False


def _weighted_choice(weighted_items, gen):
    total = sum(max(0.0, float(w)) for _, w in weighted_items)
    if total <= 0.0:
        return weighted_items[0][0]
    pick = gen.random() * total
    acc = 0.0
    for item, w in weighted_items:
        acc += max(0.0, float(w))
        if pick <= acc:
            return item
    return weighted_items[-1][0]


def _extract_latest_l1_snippet(memory_text):
    if not memory_text or '▲ 第一层：' not in memory_text:
        return ''
    body = memory_text.split('▲ 第一层：', 1)[1].split('▲ 第二层：', 1)[0]
    lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().startswith('【即时运存区】')]
    for ln in reversed(lines):
        if ln in ('（空）', '无', '- 无') or ln.startswith('【系统隐藏标记：'):
            continue
        cleaned = save_store.strip_prologue_marker(ln)
        cleaned = re.sub(r'^[•\-\*]+\s*', '', cleaned)
        cleaned = re.sub(r'^【\d+】(?:[^｜|]*[｜|]\s*)?', '', cleaned).strip()
        if len(cleaned) >= 6:
            return cleaned[:46]
    return ''


def _thread_topic_similar(a, b):
    sa = re.sub(r'[\s，。！？、：；“”"\'（）()\[\]]+', '', str(a or ''))
    sb = re.sub(r'[\s，。！？、：；“”"\'（）()\[\]]+', '', str(b or ''))
    if not sa or not sb:
        return False
    if sa in sb or sb in sa:
        return True
    if len(sa) < 3 or len(sb) < 3:
        return sa == sb
    ga = {sa[i:i + 2] for i in range(len(sa) - 1)}
    gb = {sb[i:i + 2] for i in range(len(sb) - 1)}
    inter = len(ga & gb)
    union = len(ga | gb)
    return bool(union and (inter / union) >= 0.55)


_ECHO_WILL_SECRET_RE = re.compile(
    r'唯一合法继承人|唯一继承人|亲生子继承|继承真相|千亿家产唯一'
    r'|遗嘱[^\n。！？]{0,12}(?:指定|写着|留给|归|给了|继承|家产|份额)'
    r'|(?:志北|亲生子|继承权)[^\n。！？]{0,10}遗嘱'
)
_ECHO_LOCKED_SECRET_PATTERNS = {
    'INTEL-001': re.compile(r'深圳走账|离岸走账|暗账把柄|挪用公款|子公司暗账|虚构咨询费|INTEL-001'),
    'INTEL-002': re.compile(r'承邺的?眼线|暗中向徐?承邺.{0,6}(?:汇报|递风声|通气|通风报信)|受徐?承邺指使探风声|INTEL-002'),
    'INTEL-003': re.compile(r'并购漏洞|对赌协议漏洞|城东地皮.{0,8}(?:漏洞|违规|底牌)|INTEL-003'),
    'SECRET-XNW-PAINTING': re.compile(r'蒙布旧画|蒙布的?画|白布(?:下|后)的?(?:画|肖像)|藏画的?秘密|偷画(?:志北|他)|SECRET-XNW-PAINTING'),
}


def _echo_leaks_locked_secret(text, unlocked_set):
    if not text:
        return False
    if save_store.PHYS_RESULT.search(text):
        return True
    for ukey, pat in _ECHO_LOCKED_SECRET_PATTERNS.items():
        if ukey not in unlocked_set and pat.search(text):
            return True
    return False


def _sanitize_director_echo(raw, catalog, dstate, is_action, *, secrets_unlocked=()):
    """Fault-tolerant whitelist sanitizer for optional resolution.director_echo; never raises RoundError."""
    if not is_action or raw in (None, '') or not isinstance(raw, dict):
        return None
    out = {}
    channels_map = (catalog or {}).get('channels') or DIRECTOR_DEFAULT_CHANNELS
    clocks_cfg = (catalog or {}).get('offstage_clocks') or {}
    active_ids = {t['id'] for t in (dstate or {}).get('active_threads', []) if isinstance(t, dict) and t.get('id')}
    unlocked_set = {str(x).strip() for x in (secrets_unlocked or ()) if str(x).strip()}
    k01_open = 'K01' in unlocked_set

    nt = raw.get('new_thread')
    if isinstance(nt, dict):
        topic = _clean_single_line(nt.get('topic') or '')[:48]
        if len(topic) >= 4 and topic not in ('无', '暂无', '（空）', '空', 'none', 'null'):
            who_raw = nt.get('who')
            if isinstance(who_raw, str):
                who_raw = [who_raw]
            who = []
            if isinstance(who_raw, list):
                for w in who_raw:
                    ws = str(w).strip()
                    if ws in DIRECTOR_VALID_PEOPLE and ws not in who:
                        who.append(ws)
            k01_leak = (not k01_open) and bool(_ECHO_WILL_SECRET_RE.search(topic)) and (not who or any(w != '沈知韫' for w in who))
            if not k01_leak and not _echo_leaks_locked_secret(topic, unlocked_set):
                tension = 'hard' if nt.get('tension') == 'hard' else 'soft'
                out['new_thread'] = {'who': who, 'topic': topic, 'tension': tension}

    ct = raw.get('close_thread')
    closed = []
    if isinstance(ct, str) and ct.strip() in active_ids:
        closed.append(ct.strip())
    elif isinstance(ct, list):
        for item in ct:
            if isinstance(item, str) and item.strip() in active_ids and item.strip() not in closed:
                closed.append(item.strip())
    if closed:
        out['close_thread'] = closed

    cn = raw.get('clock_nudges')
    if isinstance(cn, dict):
        nudges = {}
        for cid, delta in cn.items():
            if cid in clocks_cfg and type(delta) is int and delta != 0:
                nudges[cid] = 1 if delta > 0 else -1
        if nudges:
            out['clock_nudges'] = nudges

    uc = raw.get('used_channel')
    if isinstance(uc, str) and uc.strip() in channels_map:
        out['used_channel'] = uc.strip()

    mu = raw.get('mind_updates')
    if isinstance(mu, dict):
        clean_mu = {}
        invalid_tokens = {'无', '暂无', '（空）', '空', 'none', 'null', '无变化'}
        for who, patch in mu.items():
            wname = str(who).strip()
            if wname not in save_store.NPC_MIND_TARGETS or not isinstance(patch, dict):
                continue
            entry = {}
            for field, limit in (('mood', 40), ('preoccupation', 64), ('impression', 48)):
                val = patch.get(field)
                if isinstance(val, str):
                    txt = _clean_single_line(val)[:limit]
                    if len(txt) >= 3 and txt.lower() not in invalid_tokens:
                        if (not k01_open) and wname != '沈知韫' and _ECHO_WILL_SECRET_RE.search(txt):
                            continue
                        if _echo_leaks_locked_secret(txt, unlocked_set):
                            continue
                        entry[field] = txt
            if entry:
                clean_mu[wname] = entry
        if clean_mu:
            out['mind_updates'] = clean_mu

    return out or None


_STALE_MORNING_TIME_RE = re.compile(r'明早|今早|早间|清晨|八点|九点|十点|上午')
_STALE_ANY_TIME_RE = re.compile(r'明早|明天|今早|早间|清晨|八点|九点|十点|午间|中午|午后|今晚|深夜|今夜')
_TRANSIENT_WEATHER_SEED_RE = re.compile(r'STORM|RAIN|WEATHER|WIND|雷|急雨|暴雨|起风|阴沉|天气|阵雨|骤雨', re.I)


def heal_stale_task_if_needed(st_obj, *, cur_round=1):
    """Prevent active affection tasks from becoming permanently deadlocked after major relationship drops."""
    if not isinstance(st_obj, dict):
        return None
    tasks = st_obj.get('tasks')
    if not isinstance(tasks, dict):
        return None
    cur = tasks.get('current')
    if not isinstance(cur, dict) or cur.get('status') != '进行中':
        return None
    target = str(cur.get('target') or '').strip()
    attr = str(cur.get('attr') or '').strip()
    if target not in save_store.HEROINES or attr != '好感':
        return None
    panels = st_obj.get('panels') if isinstance(st_obj.get('panels'), dict) else {}
    cur_val = int((panels.get(target) or {}).get('好感', 0) or 0)
    goal_val = int(cur.get('value', 0) or 0)
    gap = goal_val - cur_val
    rounds_elapsed = max(0, int(cur_round or 1) - int(cur.get('issue_round') or 1))
    if gap <= 15 or rounds_elapsed < 1:
        cur.pop('stale_reanchor_ready', None)
        return None
    cur['stale_reanchor_ready'] = True
    if gap > 20 and rounds_elapsed >= 2:
        tier = str(cur.get('tier') or 'small').strip()
        step = 8 if tier == 'small' else (14 if tier == 'medium' else 20)
        su_unlk = bool((st_obj.get('mechanics') or {}).get('su_affection_85_unlocked'))
        cap = (95 if su_unlk else 85) if target == '苏婉青' else 100
        new_goal = min(cap, max(cur_val + 4, min(goal_val, cur_val + step)))
        if new_goal < goal_val:
            cur['value'] = new_goal
            cur['reanchored_from'] = goal_val
            return f"委托「{cur.get('title') or cur.get('id')}」因关系剧变自动重锚目标：{target}·好感 {goal_val} → {new_goal}"
    return None


def advance_npc_mind(
    st_final,
    mind_updates=None,
    *,
    active_cast=(),
    overnight=False,
    day_crossed=False,
    aff_deltas=None,
    events=None,
    coy_chars=(),
    consensual_chars=(),
    action_category='',
    pre_values=None,
    engine=None,
    new_clock=None,
    slot_changed=False,
    physiology_map=None,
    body_acts=None,
    facts=(),
    source_round=1,
    hist_round=None,
    sensual_levels=None,
    resting_in_afterglow=(),
    aftercare_healed=None,
    moved_now=False,
    climax_heroines=(),
    just_unlocked_caps=None,
    beat_steps=1,
    pre_micro_states=None,
    ih_upgraded_pairs=None,
    synced_climax_partners=None,
    violation_drops=None,
):
    """Decay transient moods/impressions, maintain dark-box resentment/shift kind, sync micro_states, and apply Stage 2 mind_updates."""
    if not isinstance(st_final, dict):
        return
    mind_map = st_final.setdefault('npc_mind', save_store.default_npc_mind())
    cast_set = set(active_cast or ())
    updates = mind_updates if isinstance(mind_updates, dict) else {}
    aff_map = aff_deltas if isinstance(aff_deltas, dict) else {}
    viol_map = violation_drops if isinstance(violation_drops, dict) else {}
    coy_set = set(coy_chars or ())
    consensual_set = set(consensual_chars or ())
    climax_set = set(climax_heroines or ())
    just_unlocked_set = set((just_unlocked_caps or {}).keys()) if isinstance(just_unlocked_caps, dict) else set()
    aftercare_healed_set = set(aftercare_healed) if aftercare_healed is not None else None
    ev_map = events if isinstance(events, dict) else {}
    shame_ev = ev_map.get('shame_events') or {}
    aff_ev = ev_map.get('affection_events') or {}
    ds_ev = ev_map.get('ds_events') or {}
    host_ev = ev_map.get('host_events') or []
    pre_map = pre_values if isinstance(pre_values, dict) else {}

    def _etag(ident, fallback=''):
        if engine is not None and hasattr(engine, '_event_tag'):
            try:
                return engine._event_tag(ident)
            except Exception:
                return fallback
        return fallback

    t_aff01 = _etag('AFFECTION_01', '阻止侵犯_成功')
    t_aff02 = _etag('AFFECTION_02', '强逼胁迫')
    t_aff07 = _etag('AFFECTION_07', '暴跌回升_恢复中')
    t_ds10 = _etag('DS_10', '消耗_剧烈抗拒')
    t_sh03 = _etag('SHAME_03', 'C烈度_深度')
    t_sh04 = _etag('SHAME_04', 'C烈度_重度')
    t_sh09 = _etag('SHAME_09', '无意识被侵_苏醒发现')
    t_sh14 = _etag('SHAME_14', '耻感反弹_苏醒')
    t_sh20 = _etag('SHAME_20', '意外撞破_私密自渎')
    deep_warm_aff = {_etag('AFFECTION_10', '情感共振_深度交心'), _etag('AFFECTION_11', '危机并肩_实质破局')}
    mild_warm_aff = {
        _etag('AFFECTION_03', '基础安抚'),
        _etag('AFFECTION_06', '社交微幅回馈'),
        _etag('AFFECTION_07', '暴跌回升_恢复中'),
    }
    warm_host_tags = {
        _etag('HOST_05', '日常_信任建立'),
        _etag('HOST_06', '日常_情感共振'),
        _etag('HOST_08', '日常_温和累进'),
    }
    has_warm_host = any(t in warm_host_tags for t in host_ev)

    ms_all = st_final.setdefault('micro_states', {h: {k: False for k in save_store.MICRO_STATES} for h in save_store.HEROINES})
    lc_obj = st_final.setdefault('lifecycle', {'version': 2, 'round': 0, 'micro': {}, 'ab_streak': 0, 'scopes': {}})
    lc_micro = lc_obj.setdefault('micro', {}) if isinstance(lc_obj, dict) else {}
    cur_act_ms = max(1, int(((st_final.get('runtime') or {}).get('action_index')) or source_round or 1))

    for name in save_store.NPC_MIND_TARGETS:
        slot = mind_map.get(name)
        if not isinstance(slot, dict):
            slot = copy.deepcopy(save_store.default_npc_mind()[name])
            mind_map[name] = slot
        # 1. Mood inertia decay (only cools when present in scene, or cleared on overnight/day cross)
        if overnight or day_crossed:
            slot['mood'] = ''
            slot['mood_ttl'] = 0
        elif name in cast_set:
            cur_ttl = max(0, int(slot.get('mood_ttl') or 0))
            if cur_ttl > 0:
                cur_ttl = max(0, cur_ttl - max(1, int(beat_steps or 1)))
                slot['mood_ttl'] = cur_ttl
                if cur_ttl <= 0:
                    slot['mood'] = ''
        # 2. Subjective impressions decay (only for active cast or on day cross)
        old_imps = slot.get('impressions') if isinstance(slot.get('impressions'), list) else []
        next_imps = []
        for item in old_imps:
            if not isinstance(item, dict) or not item.get('text'):
                continue
            ittl = max(0, int(item.get('ttl') or 0))
            if day_crossed or name in cast_set:
                ittl -= 1
            if ittl > 0:
                next_imps.append({'text': str(item['text'])[:48], 'ttl': ittl})
        slot['impressions'] = next_imps[-4:]
        # 3. Apply Stage 2 mind_updates (zero-cost piggyback on director_echo)
        patch = updates.get(name)
        preocc_updated = False
        mood_updated_by_s2 = False
        if name in cast_set and isinstance(patch, dict):
            if patch.get('mood'):
                slot['mood'] = _clean_single_line(patch['mood'])[:40]
                slot['mood_ttl'] = 2
                mood_updated_by_s2 = True
            if patch.get('preoccupation'):
                slot['preoccupation'] = _clean_single_line(patch['preoccupation'])[:64]
                preocc_updated = True
            if patch.get('impression'):
                new_imp = _clean_single_line(patch['impression'])[:48]
                replaced = False
                for existing in slot['impressions']:
                    if _thread_topic_similar(existing['text'], new_imp):
                        existing['text'] = new_imp
                        existing['ttl'] = 6
                        replaced = True
                        break
                if not replaced:
                    slot['impressions'].append({'text': new_imp, 'ttl': 6})
                slot['impressions'] = slot['impressions'][-4:]
        # 3.5 Clock-driven offstage preoccupation aging (prevents stale "8:00 AM" / "tomorrow morning" locks)
        if (not preocc_updated) and (name not in cast_set):
            cur_preocc = str(slot.get('preoccupation') or '').strip()
            if cur_preocc:
                cur_slot_nm = _clock_time_slot(new_clock) if isinstance(new_clock, dict) else ''
                if overnight or day_crossed:
                    if _STALE_ANY_TIME_RE.search(cur_preocc):
                        slot['preoccupation'] = ''
                elif slot_changed and cur_slot_nm in ('afternoon', 'evening', 'night'):
                    if _STALE_MORNING_TIME_RE.search(cur_preocc):
                        slot['preoccupation'] = ''
        # 4. Track affection trend, dark-box resentment (0..100), and shift kind for qualitative brief
        if name in save_store.HEROINES:
            dval = int(aff_map.get(name, 0) or 0)
            s_tags = shame_ev.get(name) or []
            a_tags = aff_ev.get(name) or []
            d_tags = ds_ev.get(name) or []
            is_coy = name in coy_set
            is_consensual = name in consensual_set
            cur_res = max(0, min(100, int(slot.get('resentment') or 0)))

            # 4a. Resentment accumulation on genuine offense / coercion / blackout push (anti-death-spiral)
            res_gain = 0
            eff_hist_round = max(1, int(hist_round or source_round or 1))
            has_explicit_reject = (t_aff01 in a_tags) or (t_aff02 in a_tags)
            hist_before = [e for e in (slot.get('aff_hist') or []) if isinstance(e, dict)]
            aff02_cool = bool(t_aff02 in a_tags and any(
                t_aff02 in (e.get('tags') or []) and (eff_hist_round - 3 < int(e.get('round') or 0) <= eff_hist_round) for e in hist_before))
            if isinstance(sensual_levels, dict) and name in sensual_levels:
                _sens_lv_mind = int(sensual_levels.get(name) or 0)
            elif engine is not None and hasattr(engine, '_sensual_buff_level'):
                _ab_m = ((st_final.get('buffs') or {}).get('actors') or {}).get(name) or []
                _sub_m = str((st_final.get('intimate') or {}).get('sub_location') or '')
                _loc_m = str(((st_final.get('presence') or {}).get('徐志北') or {}).get('location') or st_final.get('location') or '')
                _zlv_m = engine.collect_sensual_zone_level(st_final, location=_loc_m, sub_location=_sub_m) if hasattr(engine, 'collect_sensual_zone_level') else 0
                _al_m, _ = engine.collect_passive_aura_map(st_final, active_cast=[name], location=_loc_m, sub_location=_sub_m) if hasattr(engine, 'collect_passive_aura_map') else ({}, {})
                _sens_lv_mind = int(engine._sensual_buff_level(_ab_m, aroma_active=_al_m.get(name, 0), zone_level=_zlv_m) or 0)
            else:
                _sens_lv_mind = 0
            _intimate_overwhelm_m = bool(_sens_lv_mind >= 2 or name in climax_set)
            if t_aff02 in a_tags:
                if _intimate_overwhelm_m:
                    res_gain += 6 if aff02_cool else 12
                else:
                    res_gain += 12 if aff02_cool else 25
            elif t_aff01 in a_tags:
                res_gain += 12
            elif t_ds10 in d_tags:
                res_gain += 8
            if (t_sh09 in s_tags) or (t_sh14 in s_tags):
                res_gain += 12
            pre_sta = pre_map.get((name, '体力'))
            if pre_sta is not None and int(pre_sta) <= 15 and ((t_sh03 in s_tags) or (t_sh04 in s_tags)):
                res_gain += 15
            # Only add drop-based resentment when no explicit rejection tag already accounted for it
            if (not is_coy) and (not is_consensual) and not res_gain and dval <= -6:
                res_gain += 8
            h_phys_m = (physiology_map or {}).get(name) if isinstance(physiology_map, dict) else None
            h_hormone_m = str((h_phys_m or {}).get('hormone_phase') or '') if isinstance(h_phys_m, dict) else ''
            is_preg_m = bool(((st_final.get('panels') or {}).get(name) or {}).get('怀孕'))
            h_acts_m = list((body_acts or {}).get(name) or ()) if isinstance(body_acts, dict) else []
            # 温养休整期软引导：强推核心重度不锁死，仅增加 +6 隐性芥蒂提醒轻柔节奏（持有红参温养时豁免）
            has_rg_m = bool(engine is not None and hasattr(engine, 'has_active_red_ginseng_buff') and engine.has_active_red_ginseng_buff(st_final, name))
            if (not is_preg_m) and h_hormone_m == '温养休整期' and (t_sh04 in s_tags) and ('core' in h_acts_m) and not has_rg_m:
                res_gain += 6
            if res_gain > 0 and engine is not None and hasattr(engine, 'HEROINE_PHYS_PROFILE'):
                coerc_mult = float((engine.HEROINE_PHYS_PROFILE.get(name) or {}).get('coercion_resentment_mult') or 1.0)
                if coerc_mult > 1.0:
                    res_gain = int(round(res_gain * coerc_mult))
            if t_aff02 not in a_tags:
                res_cap = 18 if (engine is not None and float((getattr(engine, 'HEROINE_PHYS_PROFILE', {}).get(name) or {}).get('coercion_resentment_mult') or 1.0) > 1.0) else 15
                res_gain = min(res_cap, res_gain)

            # Time, gifts and skills may ease tension. Only a matching action settles an issue.
            contact_repaired = False
            if name in cast_set:
                history = slot.setdefault('relations', {})
                pending = dict(history.get('pending') or {})
                shared = dict(history.get('shared') or {})
                rows = [r for r in facts if r['heroine']==name and r['occurred']]
                if name == '苏婉青' and 'INTEL-002' in st_final['mechanics']['secrets_unlocked']:
                    for row in rows:
                        if row['kind'] in ('protect', 'report'):
                            st_final['intel']['su_defection_confirmed'] = row['kind']=='protect'
                new_issues = {r['topic'] for r in rows if r['kind']=='rupture'}
                if has_explicit_reject or any(r['kind']=='stop' and r['initiator']==name and r.get('boundary') for r in rows):
                    new_issues.add('接触')
                if any(r['kind']=='stop' and r.get('player_pause') for r in rows):
                    new_issues.add('玩家暂停')
                elif any(r['kind']=='resume_offer' for r in rows):
                    pending.pop('玩家暂停', None)
                for r in rows:
                    if r['kind']=='repair' and r['topic'] in pending and r['topic'] not in new_issues:
                        pending.pop(r['topic'])
                        if r['topic'] == '接触':
                            contact_repaired = True
                        if r['topic'] not in ('空间','接触'):
                            shared[r['topic']] = source_round
                    elif r['kind']=='shared' and r['topic'] not in pending:
                        shared[r['topic']] = source_round
                    elif (r['kind']=='touch' and _active_initiative(r,name)
                          and not {'空间','接触','玩家暂停'}.intersection(pending.keys() | new_issues)):
                        shared['接触'] = source_round
                for topic in sorted(new_issues):
                    pending[topic] = source_round
                # 跨轮防死锁：本轮既没有新增叫停、也没有发生任何 stop，则「接触」边界自然解除
                if ('接触' in pending and '接触' not in new_issues
                        and not any(_is_hard_stop(r) and r.get('occurred') for r in rows)):
                    pending.pop('接触', None)
                # 跨夜/换地重逢防永久锁死：无新独处破裂或叫停时自动解除「空间」悬案
                if ('空间' in pending and '空间' not in new_issues
                        and (overnight or day_crossed or (moved_now and not any(_is_hard_stop(r) and r.get('occurred') for r in rows)))):
                    pending.pop('空间', None)
                slot['relations'] = save_store.normalize_relations(dict(pending=pending,shared=shared))
            elif overnight or day_crossed:
                history_off = slot.get('relations') if isinstance(slot.get('relations'), dict) else {}
                pending_off = dict(history_off.get('pending') or {})
                if '空间' in pending_off:
                    pending_off.pop('空间', None)
                    slot['relations'] = save_store.normalize_relations(dict(pending=pending_off, shared=dict(history_off.get('shared') or {})))

            # 4b. Resentment healing on sincere respectful interaction & time cooling
            res_heal = 0
            in_afterglow_rest = name in resting_in_afterglow
            already_aftercare_healed = bool(aftercare_healed_set is not None and name in aftercare_healed_set)
            t_sh19_mind = _etag('SHAME_19', '心理破冰_暧昧试探')
            hard_s_tags = [t for t in s_tags if t != t_sh19_mind]
            if res_gain == 0:
                if (not already_aftercare_healed) and action_category in ('A', 'B') and name in cast_set and not hard_s_tags and (t_aff01 not in a_tags) and (t_aff02 not in a_tags) and (t_ds10 not in d_tags):
                    if any(t in deep_warm_aff for t in a_tags):
                        res_heal += 20
                    elif any(t in mild_warm_aff for t in a_tags) or has_warm_host:
                        res_heal += 12
                    elif not in_afterglow_rest:
                        res_heal += 8
                if overnight or day_crossed:
                    res_heal += 12
                # P1：停手修复（repair 事实清除「接触」悬案）与 4b 取大不叠加
                if contact_repaired and not hard_s_tags:
                    res_heal = max(res_heal, int(engine._event_param('AFFECTION_13', 'res_heal_02') or 12))
            if res_heal > 0:
                h_skills_mind = set(((st_final.get('mechanics') or {}).get('host_skills') or []))
                heal_mult = 1.0
                if 'social_insight' in h_skills_mind:
                    heal_mult *= 1.5
                if (not is_preg_m) and h_hormone_m == '温养休整期' and action_category in ('A', 'B') and name in cast_set and not hard_s_tags:
                    heal_mult *= 1.5
                heal_mult = min(2.0, heal_mult)
                if heal_mult > 1.0:
                    res_heal = int(round(res_heal * heal_mult))
            slot['resentment'] = max(0, min(100, cur_res + res_gain - res_heal))

            # 4c. Affection trend & semantic shift classification (prevents coy_fluster from poisoning next turn as annoyance)
            raw_viol_drop = int(viol_map.get(name) or 0)
            if dval != 0:
                slot['aff_delta_last'] = max(-20, min(20, dval))
            elif raw_viol_drop < 0 and not is_coy:
                slot['aff_delta_last'] = max(-20, raw_viol_drop)
            elif overnight or day_crossed:
                slot['aff_delta_last'] = 0
            else:
                prev_d = int(slot.get('aff_delta_last') or 0)
                slot['aff_delta_last'] = int(prev_d / 2) if abs(prev_d) > 1 else 0

            if is_coy:
                slot['last_shift_kind'] = 'coy_fluster'
            elif is_consensual and res_gain == 0 and raw_viol_drop >= 0:
                slot['last_shift_kind'] = 'warm_gain' if dval >= 1 else ''
            elif res_gain > 0 or ((dval <= -1 or raw_viol_drop < 0) and not is_coy):
                slot['last_shift_kind'] = 'true_friction'
            elif dval >= 1:
                slot['last_shift_kind'] = 'warm_gain'
            elif overnight or day_crossed or int(slot.get('aff_delta_last') or 0) == 0:
                slot['last_shift_kind'] = ''

            # 4c-2. 防止三明治失忆：Stage 2 漏填 mood 时对高张力情绪转折做确定性短余绪兜底沉淀
            if name in cast_set and (not mood_updated_by_s2) and (not overnight) and (not day_crossed):
                _fb_mood = ''
                if name in just_unlocked_set:
                    _fb_mood = {'沈知韫': '亲手跨过禁忌底线后的灼热失重', '苏婉青': '破界偷欢后羞颤难平的滚烫余悸', '徐念薇': '清醒踏入禁区后的倔强躁动'}.get(name, '刚破心锁后的震荡余绪')
                elif t_sh20 in s_tags:
                    _fb_mood = {'沈知韫': '私密失态被撞破后的冷硬心虚', '苏婉青': '自渎被撞见后的耳热羞窘慌乱', '徐念薇': '洁癖防线被看穿后的紧绷羞恼'}.get(name, '私密失态被撞破后的心虚局促')
                elif is_coy:
                    _fb_mood = {'沈知韫': '嘴上端着体面却暗自心绪失守', '苏婉青': '耳热发软又强找借口掩饰羞怯', '徐念薇': '冷眼嘴硬下藏不住的呼吸微乱'}.get(name, '嘴硬心软后的羞窘动摇')
                elif res_gain >= 12:
                    _fb_mood = {'沈知韫': '被冒犯越界后的冷峻戒备与压怒', '苏婉青': '受惊委屈下紧攥防线的躲避芥蒂', '徐念薇': '遭强迫试探后的冰冷疏离与带刺防备'}.get(name, '界线受侵后的冷硬戒备')
                elif name in climax_set:
                    _fb_mood = {'沈知韫': '失控余韵里端不住威仪的微颤失神', '苏婉青': '软绵潮热未散的黏人羞怯余温', '徐念薇': '清醒失守后的眼尾泛红与静默余颤'}.get(name, '高潮过后的潮热失神余韵')
                if _fb_mood:
                    slot['mood'] = _fb_mood[:40]
                    slot['mood_ttl'] = 2

            # 4d. 好感变动史（3 回合窗口/冷却）与修复窗口（跨夜/换日自动自然衰减防僵尸窗）
            if dval != 0:
                tags_rec = []
                for t in list(a_tags) + list(s_tags):
                    if t not in tags_rec:
                        tags_rec.append(t)
                hist_before.append({'round': eff_hist_round, 'delta': int(dval), 'tags': tags_rec[:6]})
            slot['aff_hist'] = hist_before[-3:]
            if dval <= -4:
                slot['recover_left'] = 2
            elif t_aff07 in a_tags:
                slot['recover_left'] = max(0, int(slot.get('recover_left') or 0) - 1)
            elif overnight or day_crossed:
                slot['recover_left'] = max(0, int(slot.get('recover_left') or 0) - 1)

            # 4e. 方案 A：确定性同步三微态（confusion_debt / residual_tension / momentary_ease）与 lifecycle.micro
            ms_slot = ms_all.setdefault(name, {k: False for k in save_store.MICRO_STATES})
            lc_slot = lc_micro.setdefault(name, {}) if isinstance(lc_micro, dict) else {}
            _pre_ms_row = (pre_micro_states.get(name) if isinstance(pre_micro_states, dict) else None) or {}
            prev_cd = bool(_pre_ms_row.get('confusion_debt')) or bool(ms_slot.get('confusion_debt'))
            for _ih_up in (ih_upgraded_pairs or ()):
                if isinstance(_ih_up, dict) and _ih_up.get('observer') == name:
                    _tgt_up = str(_ih_up.get('target') or '')
                    _to_up = int(_ih_up.get('to') or 0)
                    if _to_up == 1 and not preocc_updated:
                        slot['preoccupation'] = f'心头隐约起疑，总觉得志北与{_tgt_up}之间藏着说不清的越界端倪'[:64]
                    elif _to_up == 2:
                        slot['preoccupation'] = f'已撞破志北与{_tgt_up}的私密牵扯，既嫉妒憋闷又暗自掂量该如何拿捏'[:64]
                    elif _to_up == 3:
                        slot['preoccupation'] = f'已默认替志北与{_tgt_up}暗中打掩护，在心照不宣的共谋里愈发难分彼此'[:64]
                    _ih_imp = f'察觉志北与{_tgt_up}的暗流迈入新阶段' if _to_up < 3 else f'已与志北就{_tgt_up}达成私下默契共谋'
                    _cur_imps = slot.setdefault('impressions', [])
                    if not any(isinstance(x, dict) and x.get('text') == _ih_imp for x in _cur_imps):
                        _cur_imps.append({'text': _ih_imp[:48], 'ttl': 4})
                        slot['impressions'] = _cur_imps[-4:]
            _synced_set = set(synced_climax_partners or ())
            if not (isinstance(patch, dict) and patch.get('impression')) and name in cast_set:
                _ms_imp = ''
                if name in _synced_set:
                    _ms_imp = '与志北同频失守坠落的灼热余韵难以抹去'
                elif name in just_unlocked_set:
                    _ms_imp = '那道死守的心理高墙已被志北真正撬开缺口'
                elif name in climax_set:
                    _ms_imp = '身体在他掌控下彻底失守高潮的颤栗仍历历在目'
                if _ms_imp:
                    _cur_imps = slot.setdefault('impressions', [])
                    if not any(isinstance(x, dict) and x.get('text') == _ms_imp for x in _cur_imps):
                        _cur_imps.append({'text': _ms_imp[:48], 'ttl': 4})
                        slot['impressions'] = _cur_imps[-4:]
            if overnight or day_crossed:
                ms_slot['momentary_ease'] = False
                ms_slot['residual_tension'] = False
                lc_slot.pop('momentary_ease', None)
                lc_slot.pop('residual_tension', None)
                cd_entry = lc_slot.get('confusion_debt')
                if prev_cd and isinstance(cd_entry, dict) and cur_act_ms - int(cd_entry.get('observed_round') or cur_act_ms) >= 2:
                    ms_slot['confusion_debt'] = False
                    lc_slot.pop('confusion_debt', None)
            elif name in cast_set:
                cur_dep_ms = int(((st_final.get('panels') or {}).get(name) or {}).get('堕落', 0) or 0)
                cur_res_ms = int(slot.get('resentment') or 0)
                shift_now_ms = str(slot.get('last_shift_kind') or '')
                is_c_ms = str(action_category or '').upper() == 'C'
                hit_cd = bool(is_coy or (name in just_unlocked_set) or (t_sh20 in s_tags))
                hit_rt = bool(
                    res_gain > 0
                    or shift_now_ms == 'true_friction'
                    or (prev_cd and is_c_ms and not hit_cd)
                    or (30 <= cur_res_ms < 55 and cur_dep_ms >= 45 and bool(s_tags))
                )
                hit_me = bool(
                    (not hit_cd) and (not hit_rt) and res_gain == 0
                    and (shift_now_ms == 'warm_gain' or contact_repaired or (t_aff07 in a_tags))
                )
                if hit_cd:
                    ms_slot['confusion_debt'] = True
                    ms_slot['residual_tension'] = False
                    ms_slot['momentary_ease'] = False
                    lc_slot['confusion_debt'] = {'observed_round': cur_act_ms, 'origin': 'activated'}
                    lc_slot.pop('residual_tension', None)
                    lc_slot.pop('momentary_ease', None)
                elif hit_rt:
                    if is_c_ms:
                        ms_slot['confusion_debt'] = False
                        lc_slot.pop('confusion_debt', None)
                    ms_slot['residual_tension'] = True
                    ms_slot['momentary_ease'] = False
                    lc_slot['residual_tension'] = {'observed_round': cur_act_ms, 'origin': 'activated'}
                    lc_slot.pop('momentary_ease', None)
                elif hit_me:
                    ms_slot['momentary_ease'] = True
                    ms_slot['residual_tension'] = False
                    lc_slot['momentary_ease'] = {'observed_round': cur_act_ms, 'origin': 'activated'}
                    lc_slot.pop('residual_tension', None)


_SCENE_RESIDUE_TABLE = {
    ('沈知韫', '徐家主宅', 'morning'): '刚听完承邺助理发来的早间项目语音，手机扣在餐桌边，杯里黑咖啡凉了一截',
    ('沈知韫', '徐家主宅', 'afternoon'): '刚结束一通工作确认把手机按暗，平板屏还停在集团月度简报页，桌角摆着承邺托人寄来的外地样刊',
    ('沈知韫', '徐家主宅', 'evening'): '刚卸下外出耳饰换回居家开衫，手里还捏着一份没看完的对账折页，顺手把客厅事务交给陈姨打理',
    ('沈知韫', '徐家主宅', 'night'): '书房台灯只开了一盏，脚尖半挂着拖鞋，正揉着发酸的眉心收尾批注',
    ('沈知韫', '公司', 'morning'): '刚散完早会回办公室，桌角叠着两份待签字的文件，语音条还没点完',
    ('沈知韫', '公司', 'afternoon'): '正站在落地窗边接完一通供应商电话，保温杯里的花茶已经放温',
    ('沈知韫', '公司', 'evening'): '办公楼外已渐暗，正把最后一份风控复核单收进文件夹准备收工',
    ('沈知韫', '公司', 'night'): '整层楼只剩董事长室亮着灯，高跟鞋脱在桌下，正低头划掉报表里的疑点',
    ('苏婉青', '徐家主宅', 'morning'): '刚把带来的老字号点心盒放上餐边柜，顺手理平针织裙下摆',
    ('苏婉青', '徐家主宅', 'afternoon'): '刚帮婆婆添过半盏温水，手机屏幕在手包边悄悄亮了一下又被按暗',
    ('苏婉青', '徐家主宅', 'evening'): '刚把随身小包挪到手边整理好，正盘算着晚点怎么回承邺的消息',
    ('苏婉青', '市中心顶层公寓', 'morning'): '刚给阳台绿植喷完水，茶几上摆着切了一半的橙子和没来得及收的快递盒',
    ('苏婉青', '市中心顶层公寓', 'afternoon'): '窝在落地窗边翻家居杂志，屋里静得能听见挂钟轻响，电视开着静音',
    ('苏婉青', '市中心顶层公寓', 'evening'): '刚热好一人份晚汤却没动几口，正把冷掉的手机搁回沙发扶手边',
    ('苏婉青', '市中心顶层公寓', 'night'): '洗完澡只留了客厅一盏暖色落地灯，赤脚踩在地毯上正准备拉拢窗帘',
    ('徐念薇', '徐家主宅', 'morning'): '半靠在窗边回导师语音，指缝还沾着一点没搓净的颜料边',
    ('徐念薇', '徐家主宅', 'afternoon'): '戴着单边蓝牙耳机翻画册参考，脚尖轻轻点着椅子横档',
    ('徐念薇', '徐家主宅', 'evening'): '刚从外头回宅把帆布画袋往玄关一放，手腕上还绕着一根沾灰的发圈',
    ('徐念薇', '徐家主宅', 'night'): '捧着杯温水在客厅角落刷展览投稿进度，发梢还带着刚洗过的微潮',
    ('徐念薇', '大学', 'morning'): '刚下完素描评图课，怀里抱着速写本正准备避开熟人找安静角落',
    ('徐念薇', '大学', 'afternoon'): '正坐在系楼长廊边修改草图构图，铅笔屑落在帆布裙摆上还没拍掉',
    ('徐念薇', '工作室', 'morning'): '正把几幅半成品油画靠墙重新排光，空气里浮着淡淡松节油味',
    ('徐念薇', '工作室', 'afternoon'): '踩着矮凳给新画框绷麻布，嘴里咬着发圈，地上散着两张废稿',
    ('徐念薇', '工作室', 'evening'): '拿画刀刮掉调色盘边干硬的颜料，画室顶灯在画布边沿投下一道冷光',
    ('徐念薇', '工作室', 'night'): '画室只留了一盏冷白工作灯，围裙下摆蹭了道灰蓝，正盯着二稿出神',
    ('徐承邺', '徐家主宅', 'morning'): '西装袖扣刚扣好一半，正站在客厅边听助理语音边扫过餐桌',
    ('徐承邺', '徐家主宅', 'afternoon'): '靠在真皮沙发里划着项目报表，手边放着新捎回来的高价茶叶礼盒',
    ('徐承邺', '徐家主宅', 'evening'): '刚应酬完进门松了半截领带，身上带着一点应酬后的酒气与浓烈古龙水味',
    ('徐承邺', '市中心顶层公寓', 'evening'): '正把公文包随手放上玄关柜，顺口问起这两天主宅那边的动静',
    ('徐承邺', '市中心顶层公寓', 'night'): '松开衬衫最上面两颗扣子靠在书房椅背上，还在翻手机里的并购群消息',
}

_SCENE_RESIDUE_GENERIC_BY_CHAR = {
    '沈知韫': '刚把手机屏按灭收进手包，神色沉稳，眉心仍留着一丝刚处理完事务的余韵',
    '苏婉青': '刚理平袖口褶皱，手包搁在身侧，指尖轻轻按着静音的手机边沿',
    '徐念薇': '正把单边耳机摘下来绕进掌心，目光淡淡扫过四周，手里还拿着手机',
    '徐承邺': '刚把一条语音听完按灭屏幕，抬手整了整衬衫领口',
}


def build_scene_entry_snapshot(root, location, cast, weekday='', clock=None, director_state=None, npc_mind=None, *, present_actors=None):
    """Deterministic zero-cost 'in medias res' activity residue when entering a scene (scene_turns <= 1)."""
    if not cast:
        return {}
    room_set = {a for a in (present_actors or ()) if a in cast}
    target_cast = [c for c in cast if present_actors is None or c in room_set]
    if not target_cast:
        return {}
    slot = _clock_time_slot(clock)
    dstate = director_state if isinstance(director_state, dict) else {}
    clocks = dstate.get('offstage_clocks') if isinstance(dstate.get('offstage_clocks'), dict) else {}
    catalog = load_world_beats(root, optional=True)
    clocks_cfg = catalog.get('offstage_clocks') or {}
    # Find hot offstage clocks (progress >= 2) owned by in-scene characters
    hot_clock_by_owner = {}
    for cid, meta in clocks_cfg.items():
        owner = meta.get('owner')
        cst = clocks.get(cid) or {}
        if owner in target_cast and int(cst.get('p') or 0) >= 2:
            phases = meta.get('phases') or []
            if phases:
                ph = phases[int(cst.get('ph') or 0) % len(phases)]
                lbl = str(ph.get('label') or '').strip()
                if lbl:
                    hot_clock_by_owner[owner] = lbl
    mind_src = npc_mind if isinstance(npc_mind, dict) else {}
    out = {}
    for name in target_cast:
        if name not in save_store.NPC_MIND_TARGETS:
            continue
        base = _SCENE_RESIDUE_TABLE.get((name, location, slot)) or _SCENE_RESIDUE_GENERIC_BY_CHAR.get(name)
        if not base:
            continue
        notes_res = []
        if name in hot_clock_by_owner:
            notes_res.append(f'心头正压着「{hot_clock_by_owner[name]}」的余波')
        cm = mind_src.get(name) if isinstance(mind_src.get(name), dict) else {}
        if cm:
            cm_res = int(cm.get('resentment') or 0)
            cm_mood = str(cm.get('mood') or '').strip() if int(cm.get('mood_ttl') or 0) > 0 else ''
            cm_shift = str(cm.get('last_shift_kind') or '').strip()
            cm_rec = int(cm.get('recover_left') or 0)
            if cm_res >= 55:
                notes_res.append({'沈知韫': '神色冷峻如霜，抬眼见你时明显带着上位者的戒备与冷封', '苏婉青': '见你进门下意识攥紧无名指婚戒，身姿微僵流露躲避防备', '徐念薇': '黑眸极淡地扫过来，冷白肩线绷直透出清晰疏离'}.get(name, '眼底戒备甚重，透出明显冷淡疏离'))
            elif cm_res >= 30:
                notes_res.append({'沈知韫': '眉眼微敛压着先前摩擦后的余怒，口风冷硬疏离', '苏婉青': '指尖轻捏杯沿避开直视，神色间藏着委屈戒心', '徐念薇': '唇线微抿带着被冒犯后的冷淡刺意，未肯先开口'}.get(name, '眉间尚存未消芥蒂，见你时神色微绷'))
            elif cm_shift == 'coy_fluster':
                notes_res.append('耳根仍残留先前嘴硬动摇后的微热，见你走进视线不由微偏半寸')
            elif cm_rec > 0:
                notes_res.append('强端镇定却在眼尾留着一丝被刺痛后的脆弱，余光悄悄留意你的态度')
            if cm_mood:
                notes_res.append(f'余绪：{cm_mood[:24]}')
        if notes_res:
            base = f'{base}（{"；".join(notes_res[:2])}）'
        out[name] = base
    return out


def build_director_settlement_context(root, memory_text, director_roll=None, *, director_state=None):
    """Build compact read-only Living Director snapshot for Stage 2 SUMMARY user_context."""
    catalog = load_world_beats(root, optional=True)
    if isinstance(director_state, dict) and 'active_threads' in director_state:
        dstate = copy.deepcopy(_default_director_state())
        dstate.update(copy.deepcopy(director_state))
    else:
        dstate = parse_director_block(memory_text)
    channels_map = catalog.get('channels') or DIRECTOR_DEFAULT_CHANNELS
    clocks_cfg = catalog.get('offstage_clocks') or {}
    clocks_view = {}
    for cid, meta in clocks_cfg.items():
        st = dstate['offstage_clocks'].get(cid) or {'p': 0, 'ph': 0, 'so': False, 'cd': 0}
        phases = meta.get('phases') or []
        label = phases[st['ph'] % len(phases)]['label'] if phases else cid
        clocks_view[cid] = {
            'owner': meta.get('owner', ''),
            'label': label,
            'p': st['p'],
            'max': int(meta.get('max_segments', 4)),
        }
    triggered = bool(isinstance(director_roll, dict) and director_roll.get('triggered'))
    out = {
        'active_threads': [
            {'id': t['id'], 'who': t['who'], 'topic': t['topic']}
            for t in dstate['active_threads']
        ],
        'offstage_clocks': clocks_view,
        'channels_enum': list(channels_map.keys()),
        'triggered_this_turn': triggered,
    }
    if triggered:
        mode = str(director_roll.get('mode') or 'preset_beat')
        bid = str(director_roll.get('beat_id') or director_roll.get('event_id') or '').strip()
        anchor = str(director_roll.get('anchor') or director_roll.get('topic') or director_roll.get('title') or '').strip()
        spark = str(director_roll.get('spark_pair') or director_roll.get('move_name') or '').strip()
        banned = [str(x) for x in (director_roll.get('banned_channels') or []) if isinstance(x, str) and x]
        bits = [mode]
        if bid:
            bits.append(bid)
        if anchor:
            bits.append(anchor[:48])
        if spark:
            bits.append(spark[:28])
        if banned:
            bits.append('禁复媒介:' + '/'.join(banned[:3]))
        out['triggered_summary'] = '｜'.join(bits)[:140]
    return out


def _is_door_catch_beat(beat):
    if not isinstance(beat, dict):
        return False
    if 'requires_door_catch' in beat:
        return bool(beat.get('requires_door_catch'))
    bid = str(beat.get('id') or '')
    return bid.startswith(('BEAT-T2-EROTIC-', 'BEAT-T3-EROTIC-', 'BEAT-T4-EROTIC-'))


def _build_director_reaction_guard(char_stats, target_names, *, is_door_catch=False, category=''):
    """Derive per-stage reaction guardrails so multi-heroine scenes never broadcast a higher stage onto a lower-stage heroine."""
    targets = [n for n in (target_names or ()) if n in char_stats]
    if not targets:
        return ''
    buckets = {'early': [], 'mid': [], 'deep': []}
    for name in targets:
        st = _heroine_stage(char_stats, [name])
        buckets.setdefault(st, []).append(name)
    clauses = []
    for stage in ('early', 'mid', 'deep'):
        names = buckets.get(stage) or []
        if not names:
            continue
        who_label = '、'.join(names)
        if stage == 'early':
            if is_door_catch:
                clauses.append(f'{who_label}当前处于[高墙]期：意外撞破后须骤然惊悸护身、强撑体面冷声划界或驱离，允许一瞬慌乱失态与身体显影，严禁顺从迎合')
            else:
                clauses.append(f'{who_label}当前处于[高墙]期：突发破冰中维持体面分寸与克制惊悸，允许细微动摇与视线停顿，严禁越界顺从')
        elif stage == 'mid':
            if is_door_catch:
                clauses.append(f'{who_label}当前处于[撕扯]期：撞破瞬间僵住慢半拍、理智发紧却未能彻底冷脸赶人，写出羞耻拉扯与余温压力')
            else:
                clauses.append(f'{who_label}当前处于[撕扯]期：表面仍维系礼数，动作与呼吸却暗藏拉锯与欲拒还迎的张力')
        else:
            if is_door_catch:
                clauses.append(f'{who_label}当前处于[深渊共犯]期：被撞破后不急于遮掩或反而慢半拍对视，透出隐秘纵容或反客为主的偏执试探')
            else:
                clauses.append(f'{who_label}当前处于[深渊共犯]期：人前依旧克制滴水不漏，独处时可顺势借意外制造隐秘共谋与反客为主的张力')
    return '；'.join(clauses) + ('。' if clauses else '')


def _pick_emergent_catalyst(
    catalog, char_stats, target_names, recent_motif_set, recent_channel_set, *,
    scene_stage='early', gen=None, fallback_channel='sensory_slip',
):
    """Build orthogonal Director 3.0 emergent catalyst fields shared by Heroine Opportunity & Routine tracks."""
    cat_pool = [
        ct for ct in (catalog.get('catalyst_types') or [])
        if isinstance(ct, dict) and (scene_stage != 'early' or ct.get('allow_early', True))
    ]
    fresh_both = [
        ct for ct in cat_pool
        if str(ct.get('id') or '') not in recent_motif_set
        and str(ct.get('channel_hint') or '') not in recent_channel_set
    ]
    fresh_motif = [ct for ct in cat_pool if str(ct.get('id') or '') not in recent_motif_set]
    fresh_chan = [ct for ct in cat_pool if str(ct.get('channel_hint') or '') not in recent_channel_set]
    chosen_pool = fresh_both or fresh_motif or fresh_chan or cat_pool
    chosen_cat = _weighted_choice([(ct, 1.0) for ct in chosen_pool], gen) if chosen_pool else {}
    cat_id = str(chosen_cat.get('id') or 'heroine_spark')
    cat_label = str(chosen_cat.get('label') or '')
    cat_goal = str(chosen_cat.get('goal') or '')
    cat_chan = str(chosen_cat.get('channel_hint') or '').strip()
    chan_hint = cat_chan if (cat_chan and cat_chan not in recent_channel_set) else (fallback_channel or cat_chan or 'sensory_slip')
    twist_pool = list(catalog.get('oblique_twists') or [])
    chosen_twist = _weighted_choice([(tw, 1.0) for tw in twist_pool], gen) if twist_pool else ''
    ban_cliches = list(dict.fromkeys(
        str(x) for x in (catalog.get('cliche_ban_defaults') or ()) if isinstance(x, str) and x
    ))[:6]
    reaction_guard = _build_director_reaction_guard(
        char_stats, target_names, is_door_catch=(cat_id == 'privacy_slip'), category='sensual_hook',
    )
    return {
        'catalyst_type': cat_id,
        'catalyst_label': cat_label,
        'catalyst_goal': cat_goal,
        'oblique_twist': chosen_twist,
        'reaction_guard': reaction_guard,
        'banned_cliches': ban_cliches,
        'channel_hint': chan_hint,
    }


def _build_biz_read_depth_hint(host_biz):
    """Decouple commercial crisis occurrence from protagonist's business acuity reading depth."""
    biz = int(host_biz or 0)
    if biz < 15:
        return '宿主当前商业嗅觉偏低：仅能捕捉碎片风声、对手压迫感与人物神色紧绷，看不透底层估值/账目细节，须借观察或试探逐步摸清。'
    if biz < 60:
        return '宿主具备一定商业嗅觉：能分辨危机焦点与各方筹码方向，可借此切入分忧或试探，但不凭空开挂全知。'
    return '宿主商业嗅觉深厚：能敏锐察觉对方操作中的关键破绽或估值风险，可顺势酝酿反制筹码。'


def format_surprise_directive(director_roll, catalog=None):
    """Unified Stage 1 Zone 2 / packet formatter for Director 3.0 emergent catalysts & curated beats."""
    if not isinstance(director_roll, dict) or not director_roll.get('triggered'):
        return None
    mode = director_roll.get('mode') or 'preset_beat'
    banned = [str(x) for x in (director_roll.get('banned_channels') or []) if isinstance(x, str) and x]
    banned_cliches = [str(x) for x in (director_roll.get('banned_cliches') or []) if isinstance(x, str) and x]
    if mode == 'thread_spark':
        is_heroine_spark = director_roll.get('sub_mode') == 'heroine_spark'
        sd = {
            'mode': 'thread_spark',
            'tier': director_roll.get('tier', 'tier1'),
            'move_style': f"{'硬动作' if director_roll.get('move_kind') == 'hard' else '软动作'}·{director_roll.get('move_name', '')}",
            'move_guide': director_roll.get('move_guide', ''),
            'anchor': director_roll.get('anchor', ''),
            'spark_pair': director_roll.get('spark_pair', ''),
            'rule': (
                '请100%结合当前房间、正在进行的对话与女主此刻动态穿搭就地编织一处自然突发的破冰意外，不必生搬模板；'
                '严格遵守reaction_guard阶段反应边界，严禁使用banned_cliches老梗与banned_channels近期媒介，禁提系统/随机/导演词，禁替主角做决定，禁让场外人物瞬移发言，严守K01知情边界。'
                if is_heroine_spark else
                '将锚点与双词意象火花自然融合成真实生活细节或局部变故（软动作留出试探博弈余地，硬动作令既有压力落地）；严禁使用banned_channels所列近期媒介套路，禁提系统/随机/概率/导演词，禁替主角做决定，禁让场外人物瞬移发言，严守K01知情边界。'
            ),
        }
        if is_heroine_spark:
            sd['sub_mode'] = 'heroine_spark'
            if director_roll.get('catalyst_label'):
                sd['catalyst_vector'] = f"{director_roll['catalyst_label']}（{director_roll.get('catalyst_goal', '')}）".rstrip('（）')
            if director_roll.get('oblique_twist'):
                sd['oblique_twist'] = director_roll['oblique_twist']
            if director_roll.get('reaction_guard'):
                sd['reaction_guard'] = director_roll['reaction_guard']
            if banned_cliches:
                sd['banned_cliches'] = banned_cliches
            sd['choice_hook_guide'] = (
                '按当前档位提供选择，允许办完原事、借机破冰贴近、维持距离或离开。'
            )
        if banned:
            sd['banned_channels'] = banned
        return sd
    if mode == 'offstage_clock':
        in_scene = bool(director_roll.get('owner_in_scene'))
        sd = {
            'mode': 'offstage_clock',
            'tier': director_roll.get('tier', 'tier2'),
            'clock_stage': f"{'硬落地' if director_roll.get('clock_stage') == 'hard' else '软预兆'}({director_roll.get('clock_progress_label', '')})",
            'clock_owner': director_roll.get('clock_owner', ''),
            'owner_in_scene': in_scene,
            'clock_theme': director_roll.get('clock_phase_label', ''),
            'clock_event': director_roll.get('clock_event', ''),
            'rule': (
                '场外暗流蓄力后的自然浮现：'
                + ('' if in_scene else '该角色当前不在场，严禁让其现身或输出[D:姓名]台词，只能经由物件/旁人转述/旁白间接呈现；')
                + '严禁使用banned_channels所列近期媒介套路，禁提系统/暗钟/导演词，禁替主角做决定；'
                + str(director_roll.get('k01_guard') or '严守K01知情边界。')
            ),
        }
        if banned:
            sd['banned_channels'] = banned
        return sd
    # Default: Track 3 curated preset_beat (also 100% compatible with legacy v1 frozen rolls)
    cat = director_roll.get('category') or ''
    is_erotic = cat == 'erotic_accident'
    is_sensual = cat == 'sensual_hook'
    is_subtext_leak = cat == 'subtext_leak'
    sd = {
        'mode': 'preset_beat',
        'tier': director_roll.get('tier', 'tier1'),
        'objective_event': director_roll.get('objective_event', ''),
        'rule': (
            '只落实与位置、当前衣物和既有事实相容的意外或感官细节。视线、接触、感受和意愿各有依据，旁人只知可感知部分。'
            if is_erotic or is_sensual else
            '只呈现可见的物件或动静，未解锁的隐情不借此公开。' if is_subtext_leak else
            '自然织入客观外部变数，人物自行判断如何回应。'
        ) + '不提机制，不代主角做决定，严守K01知情边界。',
    }
    if is_erotic or is_sensual:
        sd['category'] = cat
        if director_roll.get('reaction_guard'):
            sd['reaction_guard'] = director_roll['reaction_guard']
        sd['choice_hook_guide'] = '可继续原事、提供帮助、趁机试探或克制退开。照顾不默认接触，主动提议不预售接受。'
    if director_roll.get('biz_read_depth'):
        sd['biz_read_depth'] = director_roll['biz_read_depth']
    if director_roll.get('linked_seed'):
        sd['linked_foreshadowing'] = director_roll['linked_seed']
    if banned:
        sd['banned_channels'] = banned
    return sd


def _parse_director_heroine_stats(memory_text, counters):
    stats = {}
    mem_str = memory_text or ''
    for name in ('沈知韫', '苏婉青', '徐念薇'):
        m = re.search(r'^\[' + re.escape(name) + r'\]([^\n]*)', mem_str, re.M)
        line = m.group(1) if m else ''
        def _val(attr, default):
            am = re.search(rf'{attr}\s*(-?\d+)', line)
            return int(am.group(1)) if am else default
        lock_m = re.search(
            rf'▶\s*{re.escape(name)}\s*\n(?:(?!▶).)*?\[持续_体液锁定\](?:\s*剩余时效:\s*(\d+)回合)?',
            mem_str,
            re.DOTALL,
        )
        has_fluid_lock = ('[持续_体液锁定]' in line) or bool(
            lock_m and (lock_m.group(1) is None or int(lock_m.group(1)) > 0)
        )
        pas_m = re.search(r'被动\s*Lv\.?(\d+)', line)
        stats[name] = {
            'aff': _val('好感', 50),
            'sha': _val('羞耻', 95),
            'des': _val('欲望', 0),
            'dep': _val('堕落', 0),
            'sta': _val('体力', 80),
            'pas': int(pas_m.group(1)) if pas_m else 0,
            'fluid_lock': has_fluid_lock,
            'unrelieved': int((counters or {}).get(f'空耗_连续未纾解_{name}', 0)),
        }
    return stats


_STAGE_TIER_MULT = {
    'early': {'tier1': 1.00, 'tier2': 1.10, 'tier3': 1.00, 'tier4': 1.00},
    'mid': {'tier1': 0.50, 'tier2': 1.55, 'tier3': 1.75, 'tier4': 1.60},
    'deep': {'tier1': 0.22, 'tier2': 1.45, 'tier3': 2.50, 'tier4': 2.40},
}


def _heroine_stage(char_stats, target_names):
    """Derive highest relationship maturity stage ('early'/'mid'/'deep') among target heroines."""
    stage_rank = {'early': 0, 'mid': 1, 'deep': 2}
    best = 'early'
    for cname in (target_names or ()):
        st = char_stats.get(cname)
        if not isinstance(st, dict):
            continue
        aff = int(st.get('aff', 50))
        sha = int(st.get('sha', 95))
        dep = int(st.get('dep', 0))
        if sha <= 68 or dep >= 20:
            cur = 'deep'
        elif sha <= 82 or dep >= 10 or (aff >= 85 and sha <= 92):
            cur = 'mid'
        else:
            cur = 'early'
        if stage_rank[cur] > stage_rank[best]:
            best = cur
    return best


def _resolve_director_pacing(cfg, pacing_mode='standard'):
    key = normalize_director_pacing(pacing_mode)
    presets = cfg.get('pacing_presets') if isinstance(cfg.get('pacing_presets'), dict) else {}
    raw = presets.get(key) if isinstance(presets.get(key), dict) else {}
    fb = DIRECTOR_DEFAULTS['pacing_presets'].get(key, DIRECTOR_DEFAULTS['pacing_presets']['standard'])
    return {
        'mode': key,
        'heroine_pity_turns': max(2, int(raw.get('heroine_pity_turns', cfg.get('heroine_pity_turns', fb['heroine_pity_turns'])))),
        'heroine_beat_cooldown': max(1, int(raw.get('heroine_beat_cooldown', cfg.get('heroine_beat_cooldown', fb['heroine_beat_cooldown'])))),
        'erotic_category_cooldown': max(1, int(raw.get('erotic_category_cooldown', cfg.get('erotic_category_cooldown', fb['erotic_category_cooldown'])))),
        'heroine_prob_mult': max(0.3, min(2.0, float(raw.get('heroine_prob_mult', fb['heroine_prob_mult'])))),
    }


def _director_heroine_stats(state, memory_text, counters):
    """JSON-SSOT first heroine stats for Living Director; falls back to memory_text when panels are absent/strings."""
    panels = (state or {}).get('panels') if isinstance(state, dict) else None
    if isinstance(panels, dict) and any(isinstance(panels.get(h), dict) for h in ('沈知韫', '苏婉青', '徐念薇')):
        buffs_root = (state or {}).get('buffs') if isinstance((state or {}).get('buffs'), dict) else {}
        actors_b = buffs_root.get('actors') if isinstance(buffs_root.get('actors'), dict) else buffs_root
        stats = {}
        for name in ('沈知韫', '苏婉青', '徐念薇'):
            hp = panels.get(name) if isinstance(panels.get(name), dict) else {}
            b_list = actors_b.get(name) if isinstance(actors_b, dict) else ()
            has_fl = any(isinstance(b, dict) and save_store.is_fluid_lock(b) and int(b.get('turns') or 0) > 0 for b in (b_list or ()))
            pas_raw = hp.get('被动', 0)
            try:
                pas_v = int(pas_raw)
            except (TypeError, ValueError):
                pm = re.search(r'(\d+)', str(pas_raw or '0'))
                pas_v = int(pm.group(1)) if pm else 0
            stats[name] = {
                'aff': int(hp.get('好感', 50) or 0),
                'sha': int(hp.get('羞耻', 95) if hp.get('羞耻') is not None else 95),
                'des': int(hp.get('欲望', 0) or 0),
                'dep': int(hp.get('堕落', 0) or 0),
                'sta': int(hp.get('体力', 80) if hp.get('体力') is not None else 80),
                'pas': pas_v,
                'fluid_lock': has_fl,
                'unrelieved': int((counters or {}).get(f'空耗_连续未纾解_{name}', 0) or 0),
            }
        return stats
    return _parse_director_heroine_stats(memory_text, counters)


def _is_rare_situational_beat(beat):
    """Identify high-value context-gated curated beats that should not be drowned out by generic heroine_spark."""
    if not isinstance(beat, dict):
        return False
    return bool(
        beat.get('requires_seed')
        or int(beat.get('min_inter_heroine', 0) or 0) > 0
        or beat.get('requires_tipsy')
        or beat.get('requires_visible_trace')
        or beat.get('requires_hormone_phase')
        or int(beat.get('min_resentment', 0) or 0) > 0
        or beat.get('requires_coy_dissonance')
        or beat.get('requires_recover_window')
        or beat.get('requires_private_urge')
        or int(beat.get('min_vigilance', 0) or 0) >= 45
        or int(beat.get('min_passive', 0) or 0) >= 2
        or beat.get('requires_gifted_outfit')
        or beat.get('requires_privacy')
        or beat.get('requires_buff_modifier')
        or beat.get('requires_wardrobe_trait')
    )


def roll_director_beat(root, state, memory_text, runtime, weekday, *, rng=None, pacing_mode='standard', virtual_exclude=None):
    """Run one Living Director v2.2/3.0 Dual-Track (Heroine Pity + Routine Entropy RNG) roll. Freeze once per request_id."""
    cfg = director_config(root)
    pacing = _resolve_director_pacing(cfg, pacing_mode)
    raw_dir_st = (state or {}).get('director') if isinstance(state, dict) else None
    if isinstance(raw_dir_st, dict) and 'calm_streak' in raw_dir_st:
        dstate = copy.deepcopy(_default_director_state())
        dstate.update(copy.deepcopy(raw_dir_st))
    else:
        dstate = parse_director_block(memory_text)
    location = (state or {}).get('location', '')
    cast = list((state or {}).get('cast', []))
    scene_turns = (dstate['scene_turns'] + 1) if dstate['scene_location'] == location else 1
    if cfg.get('status') != 'active':
        return {'triggered': False, 'probability': 0.0, 'scene_turns_in_place': scene_turns, 'pacing_mode': pacing['mode']}

    catalog = load_world_beats(root, optional=True)
    channels_map = catalog.get('channels') or DIRECTOR_DEFAULT_CHANNELS
    clocks_cfg = catalog.get('offstage_clocks') or {}
    spark_cfg = catalog.get('spark_matrix') or {}

    if isinstance((state or {}).get('counters'), dict):
        counters = dict((state or {}).get('counters') or {})
    else:
        try:
            counters = rr._counters(memory_text or '')
        except Exception:
            counters = {}
    char_stats = _director_heroine_stats(state, memory_text, counters)
    vx = virtual_exclude if isinstance(virtual_exclude, dict) else {}
    vx_events = {str(x) for x in (vx.get('event_ids') or ()) if x}
    vx_chans = {str(x) for x in (vx.get('channels') or ()) if x}
    vx_motifs = {str(x) for x in (vx.get('motifs') or ()) if x}
    vx_heroine_fired = bool(vx.get('heroine_beat_fired'))
    cooldowns = dstate['event_cooldowns']
    erotic_cd = int(cooldowns.get('__EROTIC_CATEGORY__', 0))
    sensual_drought = max(0, int(dstate.get('sensual_drought', 0)))
    heroine_cd = max(0, int(dstate.get('heroine_cd', 0)))
    if vx_heroine_fired:
        heroine_cd = max(heroine_cd, 1)

    vig_by_target = {}
    st_vig_dir = (state or {}).get('vigilance') if isinstance((state or {}).get('vigilance'), dict) else {}
    vig_pos_dir = str(st_vig_dir.get('位置') or st_vig_dir.get('position') or '').strip()
    if isinstance(st_vig_dir.get('目标'), dict):
        for _vn, _vt in st_vig_dir['目标'].items():
            if isinstance(_vt, dict):
                vig_by_target[_vn] = max(vig_by_target.get(_vn, 0), int(_vt.get('警惕', 0) or 0))
    elif isinstance(st_vig_dir.get('targets'), dict):
        for _vn, _vt in st_vig_dir['targets'].items():
            if isinstance(_vt, dict):
                vig_by_target[_vn] = max(vig_by_target.get(_vn, 0), int(_vt.get('vigilance', _vt.get('level', 0)) or 0))
    elif isinstance(st_vig_dir.get('targets'), list):
        for _vt in st_vig_dir['targets']:
            if isinstance(_vt, dict) and _vt.get('name'):
                _vn = str(_vt['name'])
                vig_by_target[_vn] = max(vig_by_target.get(_vn, 0), int(_vt.get('vigilance', _vt.get('level', 0)) or 0))
    for vm in re.finditer(r'^徐承邺_([^\n：:]+)[：:]\s*警惕\s*(\d+)', memory_text or '', re.M):
        _vname, _vval = vm.group(1).strip(), int(vm.group(2))
        if _vname not in vig_by_target:
            vig_by_target[_vname] = _vval
    if not vig_pos_dir:
        _pm_v = re.search(r'^徐承邺位置[：:]\s*([^\n]+)', memory_text or '', re.M)
        vig_pos_dir = _pm_v.group(1).strip() if _pm_v else '外地'
    max_vig = max(vig_by_target.values(), default=0)
    host_biz = 0
    st_host_pan = ((state or {}).get('panels') or {}).get('系统宿主') if isinstance((state or {}).get('panels'), dict) else None
    if isinstance(st_host_pan, dict) and st_host_pan.get('商业嗅觉') is not None:
        try:
            host_biz = int(st_host_pan['商业嗅觉'])
        except (TypeError, ValueError):
            host_biz = 0
    else:
        bm = re.search(r'\[系统宿主\][^\n]*?商业嗅觉\s*(-?\d+)', memory_text or '')
        if bm:
            host_biz = int(bm.group(1))
    host_charm = 70
    if isinstance(st_host_pan, dict) and st_host_pan.get('魅力') is not None:
        try:
            host_charm = int(st_host_pan['魅力'])
        except (TypeError, ValueError):
            host_charm = 70
    else:
        cm_ch = re.search(r'\[系统宿主\][^\n]*?魅力\s*(-?\d+)', memory_text or '')
        if cm_ch:
            host_charm = int(cm_ch.group(1))

    intl_state = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    intimate_active = bool(intl_state.get('scene_active'))
    if intimate_active:
        # 方案 A-2：亲密进行态物理隔离常规世界导演与日常/生活暗钟，避免床戏中乱入快递/约车/杂务
        return {'triggered': False, 'probability': 0.0, 'scene_turns_in_place': scene_turns, 'pacing_mode': pacing['mode']}
    present_actors = save_store.room_actors(intl_state, cast)
    eff_present = set(present_actors)
    cur_privacy = str(intl_state.get('privacy') or 'open_public')
    attire_map = intl_state.get('attire') if isinstance(intl_state.get('attire'), dict) else {}
    deployed_items = [d for d in ((state or {}).get('deployed_items') or []) if isinstance(d, dict)]
    high_risk_devs_here = [
        d for d in deployed_items
        if d.get('location') == location and int(d.get('detected_risk') or 0) >= 60
    ]

    clock = (runtime or {}).get('clock')
    slot = _clock_time_slot(clock)
    day_now = int((clock or {}).get('day', 1) or 1) if isinstance(clock, dict) else 1
    _st_panels_d = (state or {}).get('panels')
    _st_phys_d = (state or {}).get('physiology') if isinstance((state or {}).get('physiology'), dict) else {}

    def _is_preg_director(hn):
        if isinstance(_st_panels_d, dict) and bool((_st_panels_d.get(hn) or {}).get('怀孕')):
            return True
        if isinstance(state, dict) and isinstance(state.get('mechanics'), dict):
            try:
                if save_store.physiology_status(state, hn, '徐志北') in ('confirmed', 'observed'):
                    return True
            except Exception:
                pass
        slot_d = _st_phys_d.get(hn)
        if isinstance(slot_d, dict) and (
            slot_d.get('pregnancy_stage') in ('confirmed', 'observed')
            or slot_d.get('cycle_phase') == '孕期停经'
            or ('cycle_phase' in slot_d and not slot_d.get('cycle_phase'))
        ):
            return True
        return bool(re.search(rf'\[{re.escape(hn)}\][^\n]*?怀孕\s*True', memory_text or ''))

    cycle_phase_map = {}
    try:
        import injection_core as _ic_cyc
        for _hn in ('沈知韫', '苏婉青', '徐念薇'):
            if _is_preg_director(_hn):
                cycle_phase_map[_hn] = {'phase': '孕期停经', 'hormone_phase': '孕期停经'}
            else:
                _det = _ic_cyc.determine_cycle_detail(_hn, day_now)
                cycle_phase_map[_hn] = {
                    'phase': str((_det or {}).get('phase') or ''),
                    'hormone_phase': str((_det or {}).get('hormone_phase') or ''),
                }
    except Exception:
        cycle_phase_map = {}
    seeds = dstate['pending_seeds']
    mature_seed_ids = {s['seed_id'] for s in seeds if s.get('age', 0) >= 2}
    all_seed_ids = {s['seed_id'] for s in seeds}
    consumed = set(dstate['consumed_once'])
    thread_people = {w for t in dstate['active_threads'] for w in t.get('who', [])}
    chan_win = max(1, int(cfg.get('channel_cooldown_window', 4)))
    recent_channels = list(dstate['recent_channels'][-chan_win:])
    recent_channel_set = set(recent_channels) | vx_chans
    motif_win = max(1, int(cfg.get('motif_cooldown_window', 4)))
    recent_motifs = list(dstate.get('recent_motifs', [])[-motif_win:])
    recent_motif_set = set(recent_motifs) | vx_motifs
    banned_labels = [channels_map[c] for c in recent_channels if c in channels_map]
    tier_weights = cfg.get('tier_weights') or {'tier1': 50, 'tier2': 38, 'tier3': 12}

    blocked = {name for name,plan in ((state or {}).get('relation_options') or {}).items() if plan.get('strained')}
    blocked.update(name for name,mind in ((state or {}).get('npc_mind') or {}).items()
                   if {'玩家暂停','空间','接触'}.intersection(mind.get('relations',{}).get('pending',{})))
    heroines_here = [c for c in char_stats if c in eff_present and c not in blocked]
    has_heroine_here = bool(heroines_here) and location in ('徐家主宅', '市中心顶层公寓', '工作室', '公司')
    pity_turns = pacing['heroine_pity_turns']
    pity_ready = bool(has_heroine_here and not intimate_active and heroine_cd <= 0 and sensual_drought >= pity_turns)
    drought_boost = 1.0 + min(0.90, max(0, sensual_drought - 1) * 0.25)

    # Pre-filter all preset beats into decoupled heroine vs routine pools in one pass
    heroine_candidates = []
    heroine_pity_fallback = []
    routine_preset_candidates = []
    has_mature_seed_beat = False
    has_device_risk_beat = False
    for beat in catalog.get('beats', []):
        bid = beat.get('id', '')
        if not bid or bid in consumed or bid in vx_events or cooldowns.get(bid, 0) > 0:
            continue
        bcat = beat.get('category', '')
        is_erotic_beat = bcat == 'erotic_accident'
        is_sensual_beat = bcat == 'sensual_hook'
        is_heroine_beat = is_erotic_beat or is_sensual_beat
        locs = beat.get('locations') or []
        if locs and location not in locs:
            continue
        req_cast = beat.get('required_cast') or []
        _beat_allows_strained = bool(int(beat.get('min_resentment', 0) or 0) > 0 or beat.get('requires_recover_window'))
        if is_heroine_beat and blocked.intersection(req_cast):
            if not _beat_allows_strained or any(
                {'玩家暂停', '空间', '接触'}.intersection((((state or {}).get('npc_mind') or {}).get(c) or {}).get('relations', {}).get('pending', {}))
                for c in req_cast
            ):
                continue
        if any(c not in cast for c in req_cast):
            continue
        is_door_catch = _is_door_catch_beat(beat)
        if is_heroine_beat and not is_door_catch and any(c not in eff_present for c in req_cast):
            continue
        if is_door_catch and (scene_turns >= 2 or bool(intl_state.get('room_confirmed'))):
            if req_cast and all(c in eff_present for c in req_cast):
                continue
        req_priv = beat.get('requires_privacy') or []
        if req_priv and cur_privacy not in req_priv:
            continue
        if beat.get('requires_gifted_outfit'):
            if not req_cast or not any(
                (attire_map.get(c) or {}).get('gifted_items')
                or bool((((intl_state.get('wardrobe') or {}).get(c) or {}).get('equipped')) or {})
                for c in req_cast
            ):
                continue
        req_buff_mods = [str(x).strip() for x in (beat.get('requires_buff_modifier') or ()) if str(x).strip()]
        req_wd_traits = [str(x).strip() for x in (beat.get('requires_wardrobe_trait') or ()) if str(x).strip()]
        if is_heroine_beat and not req_cast and not heroines_here:
            continue
        buff_gate_matched = False
        matched_buff_targets = []
        if req_buff_mods:
            _b_targets = [c for c in req_cast if c in save_store.HEROINES] or list(heroines_here)
            _st_b_dir = state if isinstance(state, dict) else {}
            _buffs_dir = save_store.normalize_buffs_state(_st_b_dir.get('buffs'))
            _st_flags_dir = {'zone_silence': False, 'host_blindspot': False, 'blindspot_levels': {}}
            try:
                import injection_core as _ic_dir_b
                _st_flags_dir = _ic_dir_b.collect_stealth_buff_flags(
                    _st_b_dir,
                    actor_buffs_map=_buffs_dir.get('actors'),
                    active_cast=eff_present,
                    location=location,
                    sub_location=str(intl_state.get('sub_location') or ''),
                )
            except Exception:
                pass
            _room_mod_ok = False
            for _rm in req_buff_mods:
                if _rm == 'silence' and _st_flags_dir.get('zone_silence'):
                    _room_mod_ok = True
                    for _bh in _b_targets:
                        if _bh not in matched_buff_targets:
                            matched_buff_targets.append(_bh)
                    continue
                if _rm == 'blindspot' and (_st_flags_dir.get('host_blindspot') or bool(_st_flags_dir.get('blindspot_levels'))):
                    _room_mod_ok = True
                    _bs_lv_map = _st_flags_dir.get('blindspot_levels') or {}
                    _bs_cands = _b_targets if _st_flags_dir.get('host_blindspot') else [h for h in _b_targets if int(_bs_lv_map.get(h, 0) or 0) > 0]
                    for _bh in _bs_cands:
                        if _bh not in matched_buff_targets:
                            matched_buff_targets.append(_bh)
                    continue
                for _bh in _b_targets:
                    _hb_rows = (_buffs_dir.get('actors') or {}).get(_bh) or ()
                    if _rm == 'fluid_lock':
                        _ag_grace_d = bool(((intl_state.get('afterglow_window') or {}).get(_bh) or {}).get('fluid_relief_grace'))
                        if (not _ag_grace_d) and any(isinstance(b, dict) and save_store.is_fluid_lock(b) and int(b.get('turns') or 0) >= 12 for b in _hb_rows):
                            if _bh not in matched_buff_targets:
                                matched_buff_targets.append(_bh)
                    elif any(
                        isinstance(b, dict) and int(b.get('turns') or 0) > 0 and not b.get('spent')
                        and (b.get('modifier') == _rm or save_store.buff_effect_id(b) == _rm)
                        for b in _hb_rows
                    ):
                        if _bh not in matched_buff_targets:
                            matched_buff_targets.append(_bh)
            _mod_ok = bool(matched_buff_targets) if is_heroine_beat else (bool(matched_buff_targets) or _room_mod_ok)
            if not _mod_ok:
                continue
            buff_gate_matched = True
        if req_wd_traits:
            _wt_targets = list(matched_buff_targets) if matched_buff_targets else ([c for c in req_cast if c in save_store.HEROINES] or list(heroines_here))
            _matched_wt = []
            try:
                import injection_core as _ic_dir_w
                for _wh in _wt_targets:
                    if set(req_wd_traits) & set(_ic_dir_w.collect_equipped_wardrobe_traits(state or {}, _wh)):
                        _matched_wt.append(_wh)
            except Exception:
                _matched_wt = []
            if not _matched_wt:
                continue
            matched_buff_targets = _matched_wt
            buff_gate_matched = True
        if beat.get('requires_high_risk_device'):
            if not high_risk_devs_here:
                continue
        if beat.get('requires_chengye_abroad') and vig_pos_dir != '外地':
            continue
        slots = beat.get('time_slots') or ['any']
        if 'any' not in slots and slot not in slots:
            continue
        beat_min_vig = int(beat.get('min_vigilance', 0))
        if beat_min_vig > 0:
            vig_targets_req = [c for c in req_cast if c in vig_by_target]
            eff_vig_check = max((vig_by_target[c] for c in vig_targets_req), default=max_vig) if vig_targets_req else max_vig
            if eff_vig_check < beat_min_vig:
                continue
        if host_biz < int(beat.get('min_biz', 0)) or host_charm < int(beat.get('min_charm', 0)):
            continue
        min_aff = int(beat.get('min_affection', 0))
        max_sha = int(beat.get('max_shame', 100))
        min_des = int(beat.get('min_desire', 0))
        min_dep = int(beat.get('min_depravity', 0))
        min_pas = int(beat.get('min_passive', 0))
        req_unrel = bool(beat.get('requires_unrelieved', False))
        req_private_urge = bool(beat.get('requires_private_urge', False))
        req_hormone_phases = [str(x).strip() for x in (beat.get('requires_hormone_phase') or ()) if str(x).strip()]
        min_ih = int(beat.get('min_inter_heroine', 0) or 0)
        req_tipsy = bool(beat.get('requires_tipsy', False))
        req_vis_trace = bool(beat.get('requires_visible_trace', False))
        min_res_b = int(beat.get('min_resentment', 0) or 0)
        max_res_b = int(beat.get('max_resentment', 100) if beat.get('max_resentment') is not None else 100)
        req_coy_dis = bool(beat.get('requires_coy_dissonance', False))
        req_rec_win = bool(beat.get('requires_recover_window', False))
        gate_target_names = [c for c in req_cast if c in char_stats]
        use_any_buff_target = bool((not req_cast) and buff_gate_matched)
        if use_any_buff_target:
            gate_target_names = [c for c in (matched_buff_targets or heroines_here) if c in char_stats]

        def _target_passes_stat_gates(cname):
            cst = char_stats[cname]
            if cst['aff'] < min_aff or cst['sha'] > max_sha or cst['des'] < min_des or cst['dep'] < min_dep or cst.get('pas', 0) < min_pas:
                return False
            if req_unrel and (cst['unrelieved'] < 1 or (not is_door_catch and cname not in eff_present)):
                return False
            if req_hormone_phases:
                c_h_now = str((cycle_phase_map.get(cname) or {}).get('hormone_phase') or '')
                if c_h_now not in req_hormone_phases:
                    return False
            if req_private_urge:
                c_info = cycle_phase_map.get(cname) or {}
                c_hormone = str(c_info.get('hormone_phase') or '')
                c_phase = str(c_info.get('phase') or '')
                urge_ok = (
                    slot in ('evening', 'night')
                    and (
                        cst['unrelieved'] >= 1
                        or cst['des'] >= 45
                        or (day_now >= 2 and c_hormone != '孕期停经' and (c_hormone in ('排卵高欲期', '黄体敏倦期') or c_phase == '危险期'))
                    )
                )
                if not urge_ok:
                    return False
            return True

        if (min_aff > 0 or max_sha < 100 or min_des > 0 or min_dep > 0 or min_pas > 0 or req_unrel or req_private_urge or req_hormone_phases):
            if not gate_target_names:
                continue
            if use_any_buff_target:
                passing_targets = [cname for cname in gate_target_names if _target_passes_stat_gates(cname)]
                if not passing_targets:
                    continue
                gate_target_names = passing_targets
            else:
                if not all(_target_passes_stat_gates(cname) for cname in gate_target_names):
                    continue
        if min_ih > 0:
            ih_dir = intl_state.get('inter_heroine') or {}
            ih_targets = gate_target_names or heroines_here
            if len(gate_target_names) >= 2:
                ih_ok = any(
                    int(ih_dir.get(f'{a}->{b}', 0) or 0) >= min_ih
                    for a in gate_target_names for b in gate_target_names if a != b
                )
            else:
                ih_ok = any(
                    int(ih_dir.get(f'{b}->{a}', 0) or 0) >= min_ih
                    for b in ih_targets if b in save_store.HEROINES
                    for a in save_store.HEROINES if a != b
                )
            if not ih_ok:
                continue
        if req_tipsy:
            tp_dir = intl_state.get('tipsy_turns') or {}
            tp_targets = gate_target_names or heroines_here
            if not any(int(tp_dir.get(c, 0) or 0) >= 1 for c in tp_targets):
                continue
        if req_vis_trace:
            tr_dir = intl_state.get('traces') or {}
            tr_targets = gate_target_names or heroines_here
            if not any(
                any(isinstance(t, dict) and t.get('visible', True) for t in (tr_dir.get(c) or ()))
                for c in tr_targets
            ):
                continue
        if min_res_b > 0 or max_res_b < 100 or req_coy_dis or req_rec_win:
            mind_dir = (state or {}).get('npc_mind') or {}
            ms_dir = (state or {}).get('micro_states') or {}
            m_targets = gate_target_names or heroines_here
            if not m_targets:
                continue
            m_ok = False
            for cname in m_targets:
                cm_d = mind_dir.get(cname) if isinstance(mind_dir.get(cname), dict) else {}
                res_d = int(cm_d.get('resentment') or 0)
                if res_d < min_res_b or res_d > max_res_b:
                    continue
                if req_coy_dis:
                    cd_d = bool(((ms_dir.get(cname) or {}).get('confusion_debt')) or str(cm_d.get('last_shift_kind') or '') == 'coy_fluster')
                    if not cd_d:
                        continue
                if req_rec_win and int(cm_d.get('recover_left') or 0) <= 0:
                    continue
                m_ok = True
                break
            if not m_ok:
                continue
        req_seed = beat.get('requires_seed')
        if req_seed and req_seed not in all_seed_ids:
            continue
        add_seed = beat.get('seed_to_add')
        if isinstance(add_seed, dict) and add_seed.get('seed_id') in all_seed_ids:
            continue

        btier = beat.get('tier', 'tier1')
        tw = float(tier_weights.get(btier, 22.0 if btier == 'tier4' else 20.0))
        w = max(1.0, float(beat.get('weight', 10))) * (tw / 30.0)
        if len(locs) == 1:
            w *= 1.15
        elif len(locs) == 2:
            w *= 1.05
        elif len(locs) >= 4:
            w *= 0.80
        if req_cast:
            w *= 1.35
        if 'any' not in slots:
            w *= 1.20
        if req_cast and any(c in thread_people for c in req_cast):
            w *= 1.40
        beat_chan = str(beat.get('channel') or '').strip()
        if beat_chan and beat_chan in recent_channel_set:
            w *= (0.45 if is_heroine_beat else 0.15)
        if req_seed and (req_seed in mature_seed_ids or str(req_seed).startswith('SEED_KS_RETURN_')):
            w *= 3.0
            has_mature_seed_beat = True
        elif req_seed:
            w *= 1.5
        if min_ih > 0 and int(intl_state.get('noise_risk', 0) or 0) >= 70:
            w *= 1.5
        if beat.get('requires_high_risk_device'):
            has_device_risk_beat = True
            w *= 2.80
        if req_hormone_phases:
            w *= 1.25
        if buff_gate_matched:
            w *= 2.20
        if min_res_b > 0 or req_coy_dis or req_rec_win:
            w *= 1.30
        if not is_heroine_beat and not all_seed_ids and isinstance(add_seed, dict) and add_seed.get('seed_id'):
            w *= 2.20

        if is_heroine_beat:
            # A bystander cannot raise the tier of a shared incident.
            beat_stage = min((_heroine_stage(char_stats, [n]) for n in gate_target_names),
                             key=('early', 'mid', 'deep').index, default='early')
            stage_mult = _STAGE_TIER_MULT.get(beat_stage, _STAGE_TIER_MULT['early']).get(btier, 1.0)
            w *= stage_mult
            if is_door_catch and beat_stage == 'early':
                w *= max(0.10, min(1.0, float(cfg.get('early_door_catch_weight_mult', 0.35))))
            beat_motif = str(beat.get('motif') or '').strip()
            if beat_motif and beat_motif in recent_motif_set:
                w *= 0.12
            if is_erotic_beat:
                w *= (1.55 if req_unrel else 1.25) * drought_boost
                if erotic_cd > 0:
                    heroine_pity_fallback.append((beat, w, True))
                else:
                    heroine_candidates.append((beat, w, True))
            else:
                w *= 1.00 * drought_boost
                heroine_candidates.append((beat, w, False))
        else:
            routine_preset_candidates.append((beat, w))

    gen = rng if rng is not None else secrets.SystemRandom()

    # 1. Decoupled Heroine Opportunity Track (independent of routine global_cooldown & soft_cooldown_penalty)
    track_cfg = cfg.get('track_weights') or {'thread_spark': 45, 'offstage_clock': 30, 'preset_beat': 25}
    w_t3_base = float(track_cfg.get('preset_beat', 25))
    active_heroine_pool = heroine_candidates or (heroine_pity_fallback if pity_ready else [])
    sensual_spark_cfg = catalog.get('sensual_spark_matrix') if isinstance(catalog.get('sensual_spark_matrix'), dict) else {}
    spark_ratio = max(0.0, min(0.85, float(cfg.get('heroine_spark_ratio', 0.45))))
    rare_spark_ratio = max(0.0, min(spark_ratio, float(cfg.get('rare_gate_spark_ratio', 0.15))))
    can_emergent_spark = bool(sensual_spark_cfg and heroines_here and spark_ratio > 0)
    if w_t3_base > 0 and has_heroine_here and not intimate_active and heroine_cd <= 0 and (active_heroine_pool or can_emergent_spark):
        heroine_curve = (0.12, 0.26, 0.45, 0.65, 0.80)
        if pity_ready:
            p_heroine = 1.0
        else:
            base_h = heroine_curve[min(sensual_drought, len(heroine_curve) - 1)]
            p_heroine = max(0.0, min(0.85, base_h * pacing['heroine_prob_mult']))
        if pity_ready or gen.random() < p_heroine:
            weighted_h = [
                (b, w * ((1.35 if pity_ready else 1.20) if is_er else 1.0))
                for b, w, is_er in active_heroine_pool
            ]
            if can_emergent_spark and weighted_h:
                has_rare_gate = any(_is_rare_situational_beat(b) for b, _, _ in active_heroine_pool)
                if has_rare_gate:
                    eff_ratio = rare_spark_ratio
                else:
                    saturated = sum(1 for b, _, _ in active_heroine_pool if str(b.get('motif') or '').strip() in recent_motif_set)
                    eff_ratio = min(0.58, spark_ratio + 0.08) if (saturated * 2 >= len(active_heroine_pool)) else spark_ratio
                preset_total = sum(w for _, w in weighted_h)
                spark_w = preset_total * (eff_ratio / max(0.05, 1.0 - eff_ratio))
                weighted_h.append(('__HEROINE_SPARK__', spark_w))
            chosen = _weighted_choice(weighted_h, gen) if weighted_h else '__HEROINE_SPARK__'
            if chosen == '__HEROINE_SPARK__':
                target_h = heroines_here[int(gen.random() * len(heroines_here))]
                scene_stage = _heroine_stage(char_stats, [target_h])
                if scene_stage == 'early' and sensual_spark_cfg.get('early_actions') and sensual_spark_cfg.get('early_textures'):
                    s_acts = list(sensual_spark_cfg['early_actions'])
                    s_texs = [tx for tx in sensual_spark_cfg['early_textures'] if isinstance(tx, dict)]
                else:
                    s_acts = list(sensual_spark_cfg.get('actions') or spark_cfg.get('actions') or [])
                    s_texs = [
                        tx for tx in (sensual_spark_cfg.get('textures') or spark_cfg.get('textures') or [])
                        if isinstance(tx, dict) and (deployed_items or '隐蔽装置' not in str(tx.get('label') or ''))
                    ]
                allowed_texs = [tx for tx in s_texs if tx.get('channel') not in recent_channel_set] or s_texs
                moves_cfg = spark_cfg.get('moves') or {}
                soft_mvs = moves_cfg.get('soft') or []
                hard_mvs = moves_cfg.get('hard') or []
                use_hard_s = bool(hard_mvs and scene_stage == 'deep' and gen.random() < 0.45)
                move_kind = 'hard' if use_hard_s else 'soft'
                move_pool = (hard_mvs if use_hard_s else (soft_mvs or hard_mvs)) or [{'name': '露出一角破绽', 'guide': '在寻常举动或细节里露出可察觉的微小反常，不直接戳穿，把试探与博弈余地留给主角。'}]
                move_obj = _weighted_choice([(mv, 1.0) for mv in move_pool], gen)
                chosen_act = _weighted_choice([(act, 1.0) for act in (s_acts or ['借物贴近'])], gen)
                chosen_tex = _weighted_choice([(tx, 1.0) for tx in (allowed_texs or [{'label': '指尖停顿与呼吸变化', 'channel': 'sensory_slip'}])], gen)
                tex_label = str(chosen_tex.get('label') or '')
                fallback_chan = str(chosen_tex.get('channel') or 'sensory_slip')
                # Director 3.0: orthogonal catalyst vector + oblique twist + reaction guard + anti-cliché banlist
                em = _pick_emergent_catalyst(
                    catalog, char_stats, [target_h], recent_motif_set, recent_channel_set,
                    scene_stage=scene_stage, gen=gen, fallback_channel=fallback_chan,
                )
                cat_id = em['catalyst_type']
                cat_label = em['catalyst_label']
                chan_hint = em['channel_hint']
                anchor_text = f'留意{location}中{target_h}正在做的事、当前穿搭与双方距离'
                spark_pair = f'{chosen_act} × {tex_label}'
                return {
                    'triggered': True,
                    'mode': 'thread_spark',
                    'sub_mode': 'heroine_spark',
                    'track': 'heroine_opportunity',
                    'pacing_mode': pacing['mode'],
                    'pity_triggered': pity_ready,
                    'probability': round(p_heroine, 4),
                    'scene_turns_in_place': scene_turns,
                    'tier': 'tier2' if scene_stage in ('mid', 'deep') else 'tier1',
                    'event_id': f'SPARK-HEROINE-{scene_stage.upper()}',
                    'category': 'sensual_hook',
                    'motif': cat_id,
                    'catalyst_type': cat_id,
                    'catalyst_label': cat_label,
                    'catalyst_goal': em['catalyst_goal'],
                    'oblique_twist': em['oblique_twist'],
                    'reaction_guard': em['reaction_guard'],
                    'banned_cliches': em['banned_cliches'],
                    'thread_id': '',
                    'anchor': anchor_text,
                    'move_kind': move_kind,
                    'move_name': str(move_obj.get('name') or ''),
                    'move_guide': str(move_obj.get('guide') or ''),
                    'spark_action': str(chosen_act),
                    'spark_texture': tex_label,
                    'spark_pair': spark_pair,
                    'channel_hint': chan_hint,
                    'banned_channels': banned_labels,
                    'objective_event': f"{anchor_text}｜{cat_label or move_obj.get('name', '')}｜火花：{spark_pair}",
                    'linked_seed': '',
                    'seed_to_add': None,
                    'seed_consumed': None,
                    'cooldown': 0,
                    'once': False,
                }
            linked_summary = ''
            if chosen.get('requires_seed'):
                for s in seeds:
                    if s['seed_id'] == chosen['requires_seed']:
                        linked_summary = s.get('summary', '')
                        break
            chosen_targets = [c for c in (chosen.get('required_cast') or heroines_here) if c in char_stats]
            chosen_door_catch = _is_door_catch_beat(chosen)
            chosen_reaction_guard = _build_director_reaction_guard(
                char_stats, chosen_targets, is_door_catch=chosen_door_catch, category=chosen.get('category', ''),
            )
            return {
                'triggered': True,
                'mode': 'preset_beat',
                'track': 'heroine_opportunity',
                'pacing_mode': pacing['mode'],
                'pity_triggered': pity_ready,
                'probability': round(p_heroine, 4),
                'scene_turns_in_place': scene_turns,
                'tier': chosen.get('tier', 'tier1'),
                'event_id': chosen['id'],
                'category': chosen.get('category', ''),
                'motif': str(chosen.get('motif') or ''),
                'reaction_guard': chosen_reaction_guard,
                'required_cast': list(chosen.get('required_cast') or []),
                'channel_hint': str(chosen.get('channel') or ''),
                'banned_channels': banned_labels,
                'objective_event': chosen['objective_event'],
                'linked_seed': linked_summary,
                'seed_to_add': chosen.get('seed_to_add'),
                'seed_consumed': chosen.get('requires_seed'),
                'cooldown': int(chosen.get('cooldown', 7)),
                'once': bool(chosen.get('once', False)),
            }

    # 2. Routine World Director Track (Entropy curve + tension + context + mature seeds + ready clocks)
    base = float(cfg.get('base_prob', 0.08))
    curve = cfg.get('stagnation_curve') or [0.04, 0.14, 0.28, 0.44, 0.60, 0.75]
    k = min(max(0, int(dstate['calm_streak'])), len(curve) - 1)
    p_stag = float(curve[k])
    if any(int(counters.get(bk, 0)) >= lim for bk, lim in rr.BREAKOUT_LIMITS.items()):
        p_stag += 0.25

    p_tension = 0.0
    p_tension += min(0.24, (max_vig // 20) * 0.06)
    mind_dir = (state or {}).get('npc_mind') if isinstance((state or {}).get('npc_mind'), dict) else {}
    traces_dir = intl_state.get('traces') if isinstance(intl_state.get('traces'), dict) else {}
    if any(
        str((mind_dir.get(n) or {}).get('last_shift_kind') or '') == 'coy_fluster'
        or any(str((t or {}).get('kind') or '') in ('极敏余韵', '腿软潮红') for t in (traces_dir.get(n) or []))
        for n in heroines_here
    ):
        p_tension += 0.08
    if location == '徐家主宅' and '苏婉青' in cast:
        su_st = char_stats.get('苏婉青') or {'aff': 40, 'sha': 99}
        if su_st['aff'] < 70 or su_st['sha'] > 80:
            p_tension += 0.10
    if host_biz >= 10:
        istate = (state or {}).get('intel') if isinstance((state or {}).get('intel'), dict) and 'held' in ((state or {}).get('intel') or {}) else parse_intel_block(memory_text or '')
        icat = load_intel_catalog(root, optional=True)
        if any(it['id'] not in istate['held'] and it['id'] not in istate['consumed'] and host_biz >= it['min_biz']
               for it in icat.get('items', [])):
            p_tension += 0.08
    if high_risk_devs_here:
        p_tension += 0.12
    p_tension = min(0.35, p_tension)

    p_context = 0.10 if _is_boundary_window(clock, weekday) else 0.0
    p_seed = 0.12 if mature_seed_ids else 0.0
    p_drought_routine = min(0.16, max(0, int(dstate.get('turns_since_beat', 0)) - 4) * 0.04)

    # Inspect ready offstage clocks (3/4 soft omen or 4/4 hard landing)
    ready_clocks = []
    has_hard_clock = False
    early_xcy_shadow = False
    for cid, meta in clocks_cfg.items():
        cst = dstate['offstage_clocks'].get(cid) or {'p': 0, 'ph': 0, 'so': False, 'cd': 0}
        if cst['cd'] > 0:
            continue
        max_seg = max(2, int(meta.get('max_segments', 4)))
        soft_at = max(1, min(max_seg - 1, int(meta.get('soft_at', max_seg - 1))))
        xcy_abroad_now = (save_store.effective_npc_location(state, '徐承邺') == '外地')
        is_early_xcy = (cid == 'CLK_XCY' and max_vig < 20 and '徐承邺' not in cast and xcy_abroad_now)
        if cid == 'CLK_XCY' and not xcy_abroad_now:
            continue
        if cst['p'] >= max_seg:
            has_hard_clock = True
            if is_early_xcy:
                early_xcy_shadow = True
            ready_clocks.append((cid, meta, cst, 'hard', 4.0 if is_early_xcy else 3.0))
        elif cst['p'] >= soft_at and not cst['so']:
            if is_early_xcy:
                early_xcy_shadow = True
            ready_clocks.append((cid, meta, cst, 'soft', 2.2 if is_early_xcy else 1.2))
    p_clock = (0.14 if early_xcy_shadow else 0.10) if has_hard_clock else ((0.10 if early_xcy_shadow else 0.06) if ready_clocks else 0.0)

    if dstate['global_cooldown'] > 0:
        prob = 0.0
    else:
        penalty = float(cfg.get('soft_cooldown_penalty', 0.25)) if dstate['turns_since_beat'] <= 2 else 0.0
        prob = max(0.0, min(float(cfg.get('max_prob', 0.85)),
                            base + p_stag + p_tension + p_context + p_seed + p_clock + p_drought_routine - penalty))

    if prob <= 0.0 or gen.random() >= prob:
        return {'triggered': False, 'probability': round(prob, 4), 'scene_turns_in_place': scene_turns, 'pacing_mode': pacing['mode']}

    track_cfg = cfg.get('track_weights') or {'thread_spark': 45, 'offstage_clock': 30, 'preset_beat': 25}
    track_pool = []

    # --- Track 1: Living Threads × Combinatorial Spark Matrix (Mythic GME + PbtA) ---
    use_sensual_spark = bool(
        sensual_spark_cfg
        and has_heroine_here
        and not intimate_active
        and sensual_drought >= 2
    )
    actions = list(spark_cfg.get('actions') or [])
    textures = list(spark_cfg.get('textures') or [])
    if use_sensual_spark:
        if sensual_spark_cfg.get('actions'):
            actions = list(sensual_spark_cfg['actions']) + actions
        if sensual_spark_cfg.get('textures'):
            textures = list(sensual_spark_cfg['textures']) + textures
    moves_cfg = spark_cfg.get('moves') or {}
    soft_moves = moves_cfg.get('soft') or []
    hard_moves = moves_cfg.get('hard') or []
    w_t1_base = float(track_cfg.get('thread_spark', 45))
    if w_t1_base > 0 and actions and textures and (soft_moves or hard_moves):
        threads = dstate['active_threads']
        if threads:
            t_weight = w_t1_base
            if any(any(w in cast for w in t['who']) for t in threads):
                t_weight *= 1.25
            track_pool.append(('thread_spark', t_weight))
        else:
            track_pool.append(('thread_spark', min(w_t1_base, 20.0)))

    # --- Track 2: Offstage Character Progress Clocks (Blades in the Dark) ---
    w_t2_base = float(track_cfg.get('offstage_clock', 30))
    if w_t2_base > 0 and ready_clocks:
        t2_mult = 2.4 if has_hard_clock else 1.6
        track_pool.append(('offstage_clock', w_t2_base * t2_mult))

    # --- Track 3: Curated Routine Preset Pivotal Storylets ---
    if high_risk_devs_here and not has_device_risk_beat:
        top_dev = max(high_risk_devs_here, key=lambda d: int(d.get('detected_risk') or 0))
        spot_txt = top_dev.get('spot') or '隐蔽角落'
        dev_name = top_dev.get('name') or '隐蔽装置'
        synth_beat = {
            'id': f"BEAT-DYN-DEVICE-RISK-{top_dev.get('id', 'DEV')}",
            'tier': 'tier2',
            'category': 'covert_risk',
            'channel': 'object_trace',
            'cooldown': 4,
            'once': False,
            'objective_event': (
                f"室内光线扫过{spot_txt}，暗藏的「{dev_name}」在微弱反光或整理擦拭间隙险些被在场人注意，空气骤然收紧，需决定借动作遮掩、转移视线还是顺势拆除。"
            ),
        }
        routine_preset_candidates.append((synth_beat, 42.0))
        has_device_risk_beat = True

    w_t3_base = float(track_cfg.get('preset_beat', 25))
    if w_t3_base > 0 and routine_preset_candidates:
        t3_mult = 1.8 if (has_mature_seed_beat or has_device_risk_beat) else 1.0
        track_pool.append(('preset_beat', w_t3_base * t3_mult))

    if not track_pool:
        return {'triggered': False, 'probability': round(prob, 4), 'scene_turns_in_place': scene_turns}

    chosen_track = _weighted_choice(track_pool, gen)

    if chosen_track == 'thread_spark':
        threads = dstate['active_threads']
        chosen_thread = None
        is_heroine_spark = bool(use_sensual_spark and heroines_here)
        spark_targets = []
        if is_heroine_spark and (not threads or gen.random() < 0.6):
            thread_id = ''
            target_h = heroines_here[int(gen.random() * len(heroines_here))]
            spark_targets = [target_h]
            anchor_text = f'留意{location}中{target_h}正在做的事、当前穿搭与双方距离'
            prefix = 'early_' if _heroine_stage(char_stats, [target_h]) == 'early' else ''
            s_acts = list(sensual_spark_cfg.get(prefix + 'actions') or actions)
            s_texs = [tx for tx in (sensual_spark_cfg.get(prefix + 'textures') or textures) if isinstance(tx, dict)]
            actions = s_acts
            textures = s_texs
        elif threads:
            weighted_threads = []
            for t in threads:
                tw_score = 1.5 if any(w in cast for w in t['who']) else 1.0
                if t['tension'] == 'hard':
                    tw_score += 0.35
                tw_score += min(0.4, t['age'] * 0.05)
                weighted_threads.append((t, tw_score))
            chosen_thread = _weighted_choice(weighted_threads, gen)
            who_tag = '、'.join(chosen_thread['who']) if chosen_thread['who'] else '当前局势'
            anchor_text = f"承接活体线头[{chosen_thread['id']}]（{who_tag}）：{chosen_thread['topic']}"
            thread_id = chosen_thread['id']
            spark_targets = [w for w in chosen_thread.get('who', []) if w in heroines_here]
            is_heroine_spark = bool(is_heroine_spark and spark_targets)
        else:
            thread_id = ''
            l1_snip = _extract_latest_l1_snippet(memory_text)
            held_items = [i.get('name') for i in ((state or {}).get('items') or []) if isinstance(i, dict) and i.get('name')]
            if l1_snip:
                anchor_text = f'顺着近期余波自然延展：{l1_snip}'
            elif held_items:
                anchor_text = f'围绕随身物件「{held_items[0]}」与{location}当下相处细节'
            elif cast:
                anchor_text = f'围绕{location}中与{"、".join(cast)}此刻的微妙氛围与暗流'
            else:
                anchor_text = f'围绕{location}此刻独处环境中的细微反常'

        rolled_tier = _weighted_choice(
            [('tier1', tier_weights.get('tier1', 50)), ('tier2', tier_weights.get('tier2', 38))],
            gen,
        )
        use_hard = bool(
            hard_moves and (
                (chosen_thread and (chosen_thread['touches'] >= 1 or chosen_thread['age'] >= 4 or chosen_thread['tension'] == 'hard'))
                or (rolled_tier == 'tier2' and not soft_moves)
            )
        )
        if use_hard and hard_moves:
            move_kind = 'hard'
            move_obj = _weighted_choice([(mv, 1.0) for mv in hard_moves], gen)
            final_tier = 'tier2'
        else:
            move_kind = 'soft'
            move_obj = _weighted_choice([(mv, 1.0) for mv in (soft_moves or hard_moves)], gen)
            final_tier = 'tier1'

        allowed_textures = [
            tx for tx in textures
            if isinstance(tx, dict)
            and tx.get('channel') not in recent_channel_set
            and (deployed_items or '隐蔽装置' not in str(tx.get('label') or ''))
        ]
        if not allowed_textures:
            allowed_textures = [
                tx for tx in textures
                if isinstance(tx, dict)
                and (deployed_items or '隐蔽装置' not in str(tx.get('label') or ''))
            ] or [tx for tx in textures if isinstance(tx, dict)]
        chosen_action = _weighted_choice([(act, 1.0) for act in actions], gen)
        chosen_tex = _weighted_choice([(tx, 1.0) for tx in allowed_textures], gen)
        tex_label = str(chosen_tex.get('label') or '')
        chan_hint = str(chosen_tex.get('channel') or '')
        spark_pair = f'{chosen_action} × {tex_label}'
        out_spark = {
            'triggered': True,
            'mode': 'thread_spark',
            'pacing_mode': pacing['mode'],
            'probability': round(prob, 4),
            'scene_turns_in_place': scene_turns,
            'tier': final_tier,
            'event_id': f"SPARK-{thread_id or ('HEROINE' if is_heroine_spark else 'AMBIENT')}",
            'category': 'living_spark',
            'thread_id': thread_id,
            'anchor': anchor_text,
            'move_kind': move_kind,
            'move_name': str(move_obj.get('name') or ''),
            'move_guide': str(move_obj.get('guide') or ''),
            'spark_action': str(chosen_action),
            'spark_texture': tex_label,
            'spark_pair': spark_pair,
            'channel_hint': chan_hint,
            'banned_channels': banned_labels,
            'objective_event': f"{anchor_text}｜{move_obj.get('name', '')}｜火花：{spark_pair}",
            'linked_seed': '',
            'seed_to_add': None,
            'seed_consumed': None,
            'cooldown': 0,
            'once': False,
        }
        if is_heroine_spark:
            t_list = spark_targets or heroines_here[:1]
            t_stage = min(
                (_heroine_stage(char_stats, [n]) for n in t_list),
                key=('early', 'mid', 'deep').index,
                default='early',
            )
            em_rt = _pick_emergent_catalyst(
                catalog, char_stats, t_list, recent_motif_set, recent_channel_set,
                scene_stage=t_stage, gen=gen, fallback_channel=chan_hint,
            )
            out_spark['sub_mode'] = 'heroine_spark'
            out_spark['motif'] = em_rt['catalyst_type']
            out_spark['catalyst_type'] = em_rt['catalyst_type']
            out_spark['catalyst_label'] = em_rt['catalyst_label']
            out_spark['catalyst_goal'] = em_rt['catalyst_goal']
            out_spark['oblique_twist'] = em_rt['oblique_twist']
            out_spark['reaction_guard'] = em_rt['reaction_guard']
            out_spark['banned_cliches'] = em_rt['banned_cliches']
            out_spark['channel_hint'] = em_rt['channel_hint']
        return out_spark

    if chosen_track == 'offstage_clock':
        picked = _weighted_choice([(entry, entry[4]) for entry in ready_clocks], gen)
        cid, meta, cst, stage_kind, _ = picked
        max_seg = max(2, int(meta.get('max_segments', 4)))
        phases = meta.get('phases') or []
        phase = phases[cst['ph'] % len(phases)] if phases else {
            'label': cid, 'soft_omen': '', 'hard_landing': '', 'channel_hint': 'offstage_ripple',
        }
        owner = str(meta.get('owner') or '')
        owner_in_scene = owner in eff_present
        if owner in char_stats:
            _clk_mat = _heroine_stage(char_stats, [owner])
        else:
            _clk_mat = 'deep' if max_vig >= 45 else ('mid' if max_vig >= 25 else _heroine_stage(char_stats, heroines_here or list(char_stats.keys())))
        _use_md_clk = (_clk_mat in ('mid', 'deep'))
        if stage_kind == 'hard':
            clock_event = str((phase.get('mid_deep_landing') if _use_md_clk else None) or phase.get('hard_landing') or '')
        else:
            clock_event = str((phase.get('mid_deep_omen') if _use_md_clk else None) or phase.get('soft_omen') or '')
        chan_hint = str(phase.get('channel_hint') or 'offstage_ripple')
        progress_label = f"{min(cst['p'], max_seg)}/{max_seg}"
        return {
            'triggered': True,
            'mode': 'offstage_clock',
            'pacing_mode': pacing['mode'],
            'clock_maturity': _clk_mat,
            'probability': round(prob, 4),
            'scene_turns_in_place': scene_turns,
            'tier': 'tier2' if stage_kind == 'soft' else 'tier3',
            'event_id': f"{cid}-{stage_kind.upper()}",
            'category': 'offstage_clock',
            'clock_id': cid,
            'clock_owner': owner,
            'owner_in_scene': owner_in_scene,
            'clock_stage': stage_kind,
            'clock_progress_label': progress_label,
            'clock_phase_label': str(phase.get('label') or ''),
            'clock_event': clock_event,
            'k01_guard': str(meta.get('k01_guard') or '严守K01知情边界。'),
            'channel_hint': chan_hint,
            'banned_channels': banned_labels,
            'objective_event': f"[{owner}·{phase.get('label', '')} {progress_label}] {clock_event}",
            'linked_seed': '',
            'seed_to_add': None,
            'seed_consumed': None,
            'cooldown': 0,
            'once': False,
        }

    # Track 3: Curated Routine preset_beat
    chosen = _weighted_choice(routine_preset_candidates, gen)
    linked_summary = ''
    if chosen.get('requires_seed'):
        for s in seeds:
            if s['seed_id'] == chosen['requires_seed']:
                linked_summary = s.get('summary', '')
                break

    chosen_cat = chosen.get('category', '')
    biz_depth = _build_biz_read_depth_hint(host_biz) if chosen_cat in ('biz_clue', 'biz_crisis') else ''
    return {
        'triggered': True,
        'mode': 'preset_beat',
        'pacing_mode': pacing['mode'],
        'probability': round(prob, 4),
        'scene_turns_in_place': scene_turns,
        'tier': chosen.get('tier', 'tier1'),
        'event_id': chosen['id'],
        'category': chosen_cat,
        'required_cast': list(chosen.get('required_cast') or []),
        **({'biz_read_depth': biz_depth} if biz_depth else {}),
        'channel_hint': str(chosen.get('channel') or ''),
        'banned_channels': banned_labels,
        'objective_event': chosen['objective_event'],
        'linked_seed': linked_summary,
        'seed_to_add': chosen.get('seed_to_add'),
        'seed_consumed': chosen.get('requires_seed'),
        'cooldown': int(chosen.get('cooldown', 8)),
        'once': bool(chosen.get('once', False)),
    }


def advance_director_dict(root, dstate_in, *, location, director_roll, effective_progress, had_events, memory_fact,
                          director_echo=None, active_cast=(), new_clock=None, day_crossed=False, pacing_mode='standard',
                          beat_steps=1, extra_director_rolls=None, save_state=None):
    """Pure-JSON Living Director state advancement (shared by JSON-SSOT commit & TXT wrapper)."""
    cfg = director_config(root)
    rolls_list = []
    if isinstance(extra_director_rolls, list):
        for r_item in extra_director_rolls:
            if isinstance(r_item, dict) and r_item.get('triggered'):
                rolls_list.append(r_item)
    if isinstance(director_roll, dict) and director_roll.get('triggered'):
        if not any(r.get('event_id') == director_roll.get('event_id') and r.get('mode') == director_roll.get('mode') for r in rolls_list):
            rolls_list.append(director_roll)
    roll = rolls_list[-1] if rolls_list else (director_roll if isinstance(director_roll, dict) else {})
    eff_pacing_mode = roll.get('pacing_mode') or pacing_mode
    pacing = _resolve_director_pacing(cfg, eff_pacing_mode)
    catalog = load_world_beats(root, optional=True)
    channels_map = catalog.get('channels') or DIRECTOR_DEFAULT_CHANNELS
    clocks_cfg = catalog.get('offstage_clocks') or {}
    dstate = copy.deepcopy(_default_director_state())
    if isinstance(dstate_in, dict):
        dstate.update(copy.deepcopy(dstate_in))
    steps = max(1, int(beat_steps or 1))

    loc_changed = bool(dstate['scene_location'] and dstate['scene_location'] != location)
    dstate['scene_turns'] = (dstate['scene_turns'] + steps) if dstate['scene_location'] == location else steps
    dstate['scene_location'] = location
    dstate['global_cooldown'] = max(0, dstate['global_cooldown'] - 1)
    dstate['heroine_cd'] = max(0, int(dstate.get('heroine_cd', 0)) - 1)
    dstate['turns_since_beat'] = min(999, dstate['turns_since_beat'] + steps)
    dstate['event_cooldowns'] = {k: v - 1 for k, v in dstate['event_cooldowns'].items() if v > 1}
    new_slot_pre = _clock_time_slot(new_clock) if isinstance(new_clock, dict) else ''
    slot_changed_pre = bool(new_slot_pre and dstate.get('last_time_slot') and new_slot_pre != dstate.get('last_time_slot'))

    # World Aging Tick for pending_seeds: clear transient weather seeds on slot/day change and retire stale seeds (>24 turns)
    next_seeds = []
    for s in dstate['pending_seeds']:
        age_next = int(s.get('age', 0)) + 1
        s_blob = f"{s.get('seed_id', '')} {s.get('summary', '')}"
        is_transient = bool(_TRANSIENT_WEATHER_SEED_RE.search(s_blob))
        if is_transient and (day_crossed or slot_changed_pre or age_next > 6):
            continue
        if age_next > 24 or (day_crossed and age_next > 12):
            continue
        s['age'] = age_next
        next_seeds.append(s)
    dstate['pending_seeds'] = next_seeds

    # 1. Advance active_threads (age, close, touch escalation, stale-clock retirement, deduped creation, cap)
    max_threads = max(1, int(cfg.get('max_active_threads', 5)))
    max_thread_age = max(2, min(18, int(cfg.get('max_thread_age', 12))))
    echo = director_echo if isinstance(director_echo, dict) else {}
    closed_ids = set(echo.get('close_thread') or [])
    touched_tids = {
        r.get('thread_id') for r in rolls_list
        if r.get('triggered') and r.get('mode') == 'thread_spark' and r.get('thread_id')
    }

    next_threads = []
    for t in dstate['active_threads']:
        if t['id'] in closed_ids:
            continue
        t['age'] = int(t.get('age', 0)) + 1
        if t['id'] in touched_tids:
            t['touches'] = int(t.get('touches', 0)) + 1
            if t.get('tension') == 'soft':
                t['tension'] = 'hard'
        t_touches = int(t.get('touches', 0) or 0)
        t_topic = str(t.get('topic') or '')
        if day_crossed and t['age'] >= 8 and t_touches == 0:
            continue
        if (day_crossed or slot_changed_pre) and new_slot_pre in ('afternoon', 'evening', 'night') and t['age'] >= 6 and t_touches == 0 and _STALE_MORNING_TIME_RE.search(t_topic):
            continue
        if t['age'] <= max_thread_age:
            next_threads.append(t)

    new_t = echo.get('new_thread')
    if isinstance(new_t, dict) and new_t.get('topic'):
        duplicate = next((t for t in next_threads if _thread_topic_similar(t['topic'], new_t['topic'])), None)
        if duplicate is not None:
            duplicate['age'] = 0
            if new_t.get('tension') == 'hard':
                duplicate['tension'] = 'hard'
            for w in new_t.get('who') or []:
                if w not in duplicate['who']:
                    duplicate['who'].append(w)
        else:
            tid = f"TH-{dstate['next_thread_seq']}"
            dstate['next_thread_seq'] += 1
            next_threads.append({
                'id': tid,
                'who': list(new_t.get('who') or []),
                'topic': new_t['topic'],
                'tension': 'hard' if new_t.get('tension') == 'hard' else 'soft',
                'age': 0,
                'touches': 0,
            })
            if len(next_threads) > max_threads:
                soft_idx = next((i for i, item in enumerate(next_threads[:-1]) if item['tension'] == 'soft'), 0)
                next_threads.pop(soft_idx)
    dstate['active_threads'] = next_threads[-max_threads:]

    # 2. Advance offstage_clocks (cooldown decay, landing/omen commit, Stage 2 nudges, deterministic offstage tick)
    if clocks_cfg:
        for cid in clocks_cfg:
            dstate['offstage_clocks'].setdefault(cid, {'p': 0, 'ph': 0, 'so': False, 'cd': 0})
        for cid, cst in dstate['offstage_clocks'].items():
            cst['cd'] = max(0, int(cst.get('cd', 0)) - 1)

        for r_clk in rolls_list:
            if r_clk.get('triggered') and r_clk.get('mode') == 'offstage_clock':
                rcid = r_clk.get('clock_id')
                if rcid in dstate['offstage_clocks'] and rcid in clocks_cfg:
                    cst = dstate['offstage_clocks'][rcid]
                    phases = clocks_cfg[rcid].get('phases') or []
                    if r_clk.get('clock_stage') == 'hard':
                        cst['p'] = 0
                        cst['so'] = False
                        if phases:
                            cst['ph'] = (int(cst.get('ph', 0)) + 1) % len(phases)
                        cst['cd'] = 6
                    else:
                        cst['so'] = True
                        cst['cd'] = max(int(cst.get('cd', 0)), 2)

        for cid, delta in (echo.get('clock_nudges') or {}).items():
            if cid in dstate['offstage_clocks'] and cid in clocks_cfg and type(delta) is int:
                max_seg = max(2, int(clocks_cfg[cid].get('max_segments', 4)))
                soft_at = max(1, min(max_seg - 1, int(clocks_cfg[cid].get('soft_at', max_seg - 1))))
                cst = dstate['offstage_clocks'][cid]
                cst['p'] = max(0, min(max_seg, int(cst.get('p', 0)) + delta))
                if cst['p'] < soft_at:
                    cst['so'] = False

        new_slot = _clock_time_slot(new_clock) if isinstance(new_clock, dict) else ''
        slot_changed = bool(new_slot and dstate['last_time_slot'] and new_slot != dstate['last_time_slot'])
        tick_interval = max(1, int(cfg.get('clock_tick_interval', 3)))
        dstate['clock_tick_acc'] = int(dstate.get('clock_tick_acc', 0)) + steps
        if day_crossed or slot_changed or dstate['clock_tick_acc'] >= tick_interval:
            dstate['clock_tick_acc'] = 0
            cast_set = set(active_cast or ())
            clock_ids = list(clocks_cfg.keys())
            rot = (dstate['scene_turns'] + dstate['turns_since_beat']) % len(clock_ids)
            rotated = clock_ids[rot:] + clock_ids[:rot]
            eligible = []
            for idx_pos, cid in enumerate(rotated):
                meta = clocks_cfg[cid]
                cst = dstate['offstage_clocks'][cid]
                max_seg = max(2, int(meta.get('max_segments', 4)))
                if meta.get('owner') in cast_set or cst['cd'] > 0 or cst['p'] >= max_seg:
                    continue
                if cid == 'CLK_XCY' and isinstance(save_state, dict) and save_store.effective_npc_location(save_state, '徐承邺') != '外地':
                    continue
                eligible.append((cst['p'], idx_pos, cid, max_seg))
            if eligible:
                eligible.sort(key=lambda x: (x[0], x[1]))
                _, _, pick_cid, max_seg = eligible[0]
                dstate['offstage_clocks'][pick_cid]['p'] = min(max_seg, dstate['offstage_clocks'][pick_cid]['p'] + 1)
        if new_slot:
            dstate['last_time_slot'] = new_slot

    # 3. Record anti-cliché media channel & motif sliding windows
    chan_win = max(1, int(cfg.get('channel_cooldown_window', 4)))
    used_chans = []
    for r_ch in rolls_list:
        ch_h = r_ch.get('channel_hint')
        if isinstance(ch_h, str) and ch_h in channels_map:
            used_chans.append(ch_h)
    echo_ch = echo.get('used_channel')
    if isinstance(echo_ch, str) and echo_ch in channels_map and echo_ch not in used_chans:
        used_chans.append(echo_ch)
    for uc in used_chans:
        dstate['recent_channels'].append(uc)
    dstate['recent_channels'] = dstate['recent_channels'][-chan_win:]
    motif_win = max(1, int(cfg.get('motif_cooldown_window', 4)))
    for r_m in rolls_list:
        used_motif = str(r_m.get('motif') or '').strip()
        if used_motif and used_motif != 'heroine_spark':
            dstate['recent_motifs'].append(used_motif)
    dstate['recent_motifs'] = dstate['recent_motifs'][-motif_win:]

    # 4. Advance decoupled cooldowns, seeds & entropy calm_streak across all real rolls
    any_heroine_beat = False
    any_routine_heavy = False
    if rolls_list:
        for r_item in rolls_list:
            is_h_item = bool(
                r_item.get('category') in ('sensual_hook', 'erotic_accident')
                or r_item.get('sub_mode') == 'heroine_spark'
            )
            mode = r_item.get('mode') or 'preset_beat'
            if mode == 'preset_beat':
                eid = r_item.get('event_id')
                if eid:
                    cd = max(1, int(r_item.get('cooldown', 8)))
                    dstate['event_cooldowns'][eid] = cd
                    if r_item.get('once') and eid not in dstate['consumed_once']:
                        dstate['consumed_once'].append(eid)
                if r_item.get('category') == 'erotic_accident':
                    dstate['event_cooldowns']['__EROTIC_CATEGORY__'] = pacing['erotic_category_cooldown']
                consumed_seed = r_item.get('seed_consumed')
                if consumed_seed:
                    dstate['pending_seeds'] = [s for s in dstate['pending_seeds'] if s['seed_id'] != consumed_seed]
                add_seed = r_item.get('seed_to_add')
                if isinstance(add_seed, dict) and add_seed.get('seed_id'):
                    sid = add_seed['seed_id']
                    dstate['pending_seeds'] = [s for s in dstate['pending_seeds'] if s['seed_id'] != sid]
                    dstate['pending_seeds'].append({
                        'seed_id': sid,
                        'summary': str(add_seed.get('summary') or '')[:120],
                        'age': 0,
                    })
                    dstate['pending_seeds'] = dstate['pending_seeds'][-DIRECTOR_SEED_LIMIT:]
            if is_h_item:
                any_heroine_beat = True
            elif r_item.get('tier') in ('tier2', 'tier3', 'tier4'):
                any_routine_heavy = True
        if any_heroine_beat:
            dstate['heroine_cd'] = pacing['heroine_beat_cooldown']
            dstate['calm_streak'] = max(0, dstate['calm_streak'] - 1)
        if any_routine_heavy:
            dstate['global_cooldown'] = max(1, int(cfg.get('global_cooldown', 1)))
            dstate['turns_since_beat'] = 0
            dstate['calm_streak'] = 0
        elif not any_heroine_beat:
            dstate['calm_streak'] = max(0, dstate['calm_streak'] - 1)
    else:
        meaningful = bool(effective_progress or had_events or loc_changed)
        dstate['calm_streak'] = 0 if meaningful else (dstate['calm_streak'] + 1)

    if any_heroine_beat:
        dstate['sensual_drought'] = 0
    else:
        dstate['sensual_drought'] = min(12, int(dstate.get('sensual_drought', 0)) + 1)

    return dstate


def advance_director_state(root, memory_text, *, location, director_roll, effective_progress, had_events, memory_fact,
                           director_echo=None, active_cast=(), new_clock=None, day_crossed=False, pacing_mode='standard',
                           director_state=None, beat_steps=1, extra_director_rolls=None, save_state=None):
    """Atomically advance 【世界导演状态】 (JSON-SSOT first; returns updated rendered memory_text for TXT callers)."""
    base_dstate = director_state if isinstance(director_state, dict) else parse_director_block(memory_text)
    updated = advance_director_dict(
        root, base_dstate, location=location, director_roll=director_roll,
        effective_progress=effective_progress, had_events=had_events, memory_fact=memory_fact,
        director_echo=director_echo, active_cast=active_cast, new_clock=new_clock,
        day_crossed=day_crossed, pacing_mode=pacing_mode, beat_steps=beat_steps,
        extra_director_rolls=extra_director_rolls, save_state=save_state,
    )
    if isinstance(director_state, dict):
        director_state.clear()
        director_state.update(updated)
    return write_director_block(memory_text, updated)


def derive_weekday(data, memory_text, clock, save_state=None):
    """Deterministically derive current Chinese weekday from save_state/prologue base weekday + clock.day."""
    base = ''
    if isinstance(save_state, dict):
        rt = save_state.get('runtime')
        if isinstance(rt, dict):
            pro_s = rt.get('prologue')
            if isinstance(pro_s, dict) and pro_s.get('weekday') in WEEKDAYS:
                base = pro_s['weekday']
            elif rt.get('weekday') in WEEKDAYS:
                # runtime.weekday already reflects current day when prologue base is unavailable
                return rt['weekday']
    if not base and isinstance(data, dict):
        pro = data.get('prologue')
        if isinstance(pro, dict) and pro.get('weekday') in WEEKDAYS:
            base = pro['weekday']
    if not base and memory_text:
        m = re.search(r'【1】\s*(周[一二三四五六日])', memory_text)
        if m and m.group(1) in WEEKDAYS:
            base = m.group(1)
    if not base:
        base = '周二'
    day = int((clock or {}).get('day') or 1)
    idx = (WEEKDAYS.index(base) + max(0, day - 1)) % 7
    return WEEKDAYS[idx]


def _clock_after_minutes(clock, delta_minutes):
    """Return {'day','time'} advanced by delta minutes (day rolls over at 24:00)."""
    total = minute(clock) + max(0, int(delta_minutes))
    day = (total // 1440) + 1
    mm = total % 1440
    return {'day': day, 'time': f'{mm // 60:02d}:{mm % 60:02d}'}


def schedule_target(name, weekday, hhmm, info, overnight=False, day_crossed=False):
    """Pure hourly schedule lookup: return (location, reason) the NPC should be at, or None to stay put."""
    if not weekday or weekday not in WEEKDAYS:
        return None
    is_workday = weekday in ('周一', '周二', '周三', '周四', '周五')
    info = info if isinstance(info, dict) else {}
    if name == '沈知韫':
        shen_reason = str(info.get('reason') or '')
        shen_overtime = (
            info.get('location') == '公司'
            and not overnight
            and not day_crossed
            and any(k in shen_reason for k in ('加班', '复核', '并购', '临时工作'))
        )
        if is_workday and 480 <= hhmm < 960:
            return ('公司', '工作日上班中')
        if shen_overtime:
            return None
        return ('徐家主宅', '常住')
    if name == '徐念薇':
        if is_workday and 480 <= hhmm < 1020:
            return ('大学', '工作日在大学')
        if is_workday and 1020 <= hhmm < 1320:
            return ('工作室', '校外画室作画')
        return ('徐家主宅', '周末在家' if not is_workday else '晚间回宅')
    if name == '苏婉青':
        in_arrival_window = (
            (weekday in ('周二', '周五') and 930 <= hhmm <= 1110)
            or (weekday == '周日' and 600 <= hhmm <= 900)
        )
        in_stay_window = (
            (weekday in ('周二', '周五') and 930 <= hhmm <= 1230)
            or (weekday == '周日' and 600 <= hhmm <= 900)
        )
        su_reason = str(info.get('reason') or '')
        explicit_stay = any(k in su_reason for k in ('留住', '过夜', '宿', '留下', '午宴', '茶席', '长辈', '临时', '家宴', '张罗', '应酬'))
        if info.get('location') == '徐家主宅':
            if overnight or day_crossed or (not in_stay_window and not explicit_stay):
                return ('市中心顶层公寓', '常住')
            return None
        if info.get('location') == '市中心顶层公寓':
            if in_arrival_window and not overnight:
                return ('徐家主宅', '回主宅请安看望')
            return None
    return None


def next_arrival_minutes(name, weekday, hhmm, info, player_location, *, limit=45):
    """Minutes until the hourly schedule would bring this offstage NPC to the player's location (None if > limit)."""
    if not weekday or weekday not in WEEKDAYS or not player_location:
        return None
    info = info if isinstance(info, dict) else {}
    if info.get('location') == player_location:
        return None
    base_idx = WEEKDAYS.index(weekday)
    for delta in range(1, limit + 1):
        total = hhmm + delta
        day_off = total // 1440
        tgt = schedule_target(
            name, WEEKDAYS[(base_idx + day_off) % 7], total % 1440, info,
            overnight=False, day_crossed=bool(day_off),
        )
        if tgt and tgt[0] == player_location:
            return delta
    return None


def reconcile_offstage_presence(engine, memory_path, new_clock, weekday, player_location, *,
                                overnight=False, day_crossed=False, player_moved=False,
                                intimate=None, arrivals=None, action_index=0,
                                state_for_xcy=None, blocked_arrivals_out=None):
    """Deterministically reconcile OFFSTAGE NPC locations per lore.驻地; never teleports co-present NPCs.

    Waiting in place now allows scheduled arrivals (kind='arrival'), except while an intimate/locked-private
    scene is active. When `arrivals` is passed, registered ETA entries land on time and are written back in place.
    """
    if not new_clock or not weekday or weekday not in WEEKDAYS:
        return []
    content = Path(memory_path).read_text(encoding='utf-8')
    presence = engine.parse_presence_from_memory(content)
    if not presence:
        return []
    hhmm = minute(new_clock) % 1440
    now_min = minute(new_clock)
    updates = {}
    moves = []
    arrival_cfg = arrivals if isinstance(arrivals, dict) else None
    landed = []
    new_pending = []
    if isinstance(arrival_cfg, dict):
        old_pending = arrival_cfg.get('pending') if isinstance(arrival_cfg.get('pending'), list) else []
    else:
        old_pending = []
    intl = intimate if isinstance(intimate, dict) else {}
    arrival_blocked = bool(
        intl.get('scene_active')
        or str(intl.get('privacy') or '') in ('locked_private', 'under_cover')
    )

    def plan_move(name, target_loc, target_reason):
        info = presence.get(name)
        if not info or info.get('location') == player_location:
            return  # Never move an NPC currently in the same scene as the player.
        arriving = (target_loc == player_location)
        waiting_arrival = arriving and not (player_moved or overnight or day_crossed)
        if waiting_arrival and arrival_blocked:
            return  # Intimate or locked-private scene: defer scheduled arrival until next turn.
        if info.get('location') != target_loc:
            updates[name] = {'location': target_loc, 'reason': target_reason}
            moves.append({
                'name': name, 'from': info.get('location'), 'to': target_loc,
                'reason': target_reason, 'kind': 'arrival' if waiting_arrival else 'move',
            })
            if waiting_arrival and isinstance(arrival_cfg, dict):
                landed.append({
                    'who': name, 'from': info.get('location'), 'dest': target_loc,
                    'reason': target_reason, 'source': 'schedule',
                    'action_index': int(action_index or 0),
                })

    move_locks_in = (arrival_cfg.get('move_locks') if isinstance(arrival_cfg, dict) and isinstance(arrival_cfg.get('move_locks'), dict) else {})
    active_move_locks = {}
    if not overnight and not day_crossed:
        for lk_who, lk_spec in move_locks_in.items():
            if not isinstance(lk_spec, dict):
                continue
            if int(lk_spec.get('until_min') or 0) > now_min:
                active_move_locks[lk_who] = lk_spec

    for nm in ('沈知韫', '徐念薇', '苏婉青'):
        if nm in active_move_locks and (presence.get(nm) or {}).get('location') == active_move_locks[nm].get('location'):
            continue
        tgt = schedule_target(nm, weekday, hhmm, presence.get(nm) or {}, overnight=overnight, day_crossed=day_crossed)
        if tgt:
            plan_move(nm, tgt[0], tgt[1])

    for entry in old_pending:
        if not isinstance(entry, dict):
            continue
        who = str(entry.get('who') or '').strip()
        dest = str(entry.get('dest') or '').strip()
        eta = entry.get('eta') if isinstance(entry.get('eta'), dict) else None
        is_xcy = (who == '徐承邺')
        info = {'location': save_store.effective_npc_location(state_for_xcy, '徐承邺')} if (is_xcy and isinstance(state_for_xcy, dict)) else presence.get(who)
        if not who or not info or not eta or not dest:
            continue
        if dest != player_location:
            continue  # Player left the promised destination: drop ETA (no cross-location chasing).
        loc_after = (updates.get(who) or {}).get('location') or info.get('location')
        if loc_after == player_location:
            continue  # Already arrived via schedule.
        try:
            eta_min = minute(eta)
        except Exception:
            continue
        if now_min >= eta_min:
            if arrival_blocked:
                new_pending.append(entry)
                if isinstance(blocked_arrivals_out, list):
                    blocked_arrivals_out.append(who)
                continue
            reason = str(entry.get('reason') or '赶赴约定').strip()[:40] or '赶赴约定'
            if is_xcy and isinstance(state_for_xcy, dict):
                state_for_xcy.setdefault('vigilance', save_store.default_vigilance())['位置'] = player_location
            else:
                updates[who] = {'location': player_location, 'reason': reason}
            landed.append({
                'who': who, 'from': info.get('location'), 'dest': player_location,
                'reason': reason, 'source': str(entry.get('source') or 'story'),
                'action_index': int(action_index or 0),
            })
            moves.append({
                'name': who, 'from': info.get('location'), 'to': player_location,
                'reason': reason, 'kind': 'arrival',
            })
        else:
            new_pending.append(entry)
    if isinstance(arrival_cfg, dict):
        arrival_cfg['pending'] = new_pending[-3:]
        arrival_cfg['landed'] = landed
        if active_move_locks:
            arrival_cfg['move_locks'] = active_move_locks
        else:
            arrival_cfg.pop('move_locks', None)

    if updates:
        rr._engine_call(engine.update_presence, updates)
    return moves


def read_passive_level(content, target):
    m = re.search(rf'\[{re.escape(target)}\][^\n]*?被动\s*Lv\.(\d+)', content or '')
    return int(m.group(1)) if m else 0


def memory_policy(root):
    policy = rr.load_request((Path(root)/'txt文件/互动运行配置.json').read_text(encoding='utf-8')).get('memory', MEMORY_DEFAULTS)
    if (not isinstance(policy, dict)
            or not set(MEMORY_DEFAULTS).issubset(policy)
            or not set(policy).issubset(set(MEMORY_DEFAULTS))
            or any(type(v) is not int or v < 1 or v > 100000 for v in policy.values())):
        raise rr.RoundError('记忆预算配置无效')
    return policy


def memory_text(value, label, limit, empty=False):
    if (not isinstance(value, str) or len(value) > limit or any(c in value for c in ('\n','\r','\x00','▲','【回合生命周期】'))
            or re.match(r'^\s*【\d',value) and label != 'memory.transfer'):
        raise rr.RoundError(label+'须为预算内的单段文本，不得注入结构锚点')
    if not empty and not value.strip():
        raise rr.RoundError(label+'不得为空')
    return value.strip()


def memory_merge(root, layers, number, clock, value, system=False, *, prologue_active=False):
    """Model supplies semantic compaction; never silently truncate accepted facts. Replaces literary prologue on Round 1."""
    raw_prior = next((entry.split('】',1)[1] for entry in layers['L1'] if entry.startswith('【'+str(number)+'】')), '')
    prior = save_store.strip_prologue_marker(raw_prior)
    if system:
        return None
    limit = memory_policy(root)['round_chars']
    fact = value['fact'].strip()
    compact = value.get('compact','').strip()
    if compact:
        if not prior:
            raise rr.RoundError('同回合合并摘要缺少原条目')
        return save_store.strip_prologue_marker(compact)
    if prologue_active and number == 1 and fact:
        return '第'+str(clock['day'])+'天 '+clock['time']+' '+fact
    if fact and re.sub(r'\s','',fact) in re.sub(r'\s','',prior):
        fact = ''
    stamped = '第'+str(clock['day'])+'天 '+clock['time']+' '+fact if fact else ''
    merged = '\n'.join(s for s in (prior,stamped) if s).strip()
    if len(merged) > limit:
        raise rr.RoundError('本回合记忆超过预算，须据原文交memory.compact保留重要事实、待办和知情边界；未截断旧事实')
    return merged if merged and merged != prior else None


def enabled(root):
    path = Path(root)/'txt文件/互动运行配置.json'
    return path.is_file() and json.loads(path.read_text(encoding='utf-8'))['resource'].get('scheme') == 'fixed_tiers'


def config(root):
    value = rr.load_request((Path(root)/'txt文件/互动运行配置.json').read_text(encoding='utf-8'))
    r = value['resource']
    if (value['version'] != 2 or r.get('status') != 'active' or r.get('scheme') != 'fixed_tiers'
            or r.get('costs') != COSTS or r.get('custom_reserve') != CUSTOM_RESERVE_COST
            or r.get('attribute') != '体力' or r.get('maximum') != 100
            or r.get('item_recovery_percent') != ITEM_BUDGET_BASE or r.get('minimum_action') != MIN_ACTION_COST):
        raise rr.RoundError('固定三档配置非法，禁止隐式降级或重复旧基础费')
    return value


def host_stamina_profile(root, files=None):
    """Return dynamic host stamina ceiling and endurance tier derived from active carried host-law items."""
    base_max = int(config(root)['resource']['maximum'])
    if files is None:
        return {
            'base_max': base_max,
            'bonus_max': 0,
            'raw_bonus': 0,
            'stamina_max': base_max,
            'ceiling': save_store.HOST_STAMINA_CAP_CEILING,
            'endure_level': 0,
            'laws': [],
        }
    try:
        st_obj, _, _ = save_store.load_bundle(Path(root), files)
        return save_store.compute_host_stamina_profile(st_obj, base_max=base_max)
    except Exception:
        return {
            'base_max': base_max,
            'bonus_max': 0,
            'raw_bonus': 0,
            'stamina_max': base_max,
            'ceiling': save_store.HOST_STAMINA_CAP_CEILING,
            'endure_level': 0,
            'laws': [],
        }


def host_max_stamina(root, files=None):
    return int(host_stamina_profile(root, files).get('stamina_max') or config(root)['resource']['maximum'])


def stamina(root, files):
    engine = rr._engine(Path(root), Path(root))
    value = engine._read_attr_value(files[rr.FILES[0]].decode(), '系统宿主', '体力')
    sta_max = host_max_stamina(root, files)
    if type(value) is not int or not 0 <= value <= sta_max:
        raise rr.RoundError('正式宿主体力缺失或超出范围')
    return value


def state(root, files):
    data = json.loads(files.get('data.json') or b'{}')
    value = data.get('story_runtime')
    if value is None:
        # 优先从 存档/save_state.json 的 runtime 恢复（即使 data.json 丢失或被旧入口覆盖也不丢时钟与休息态）
        if files.get(save_store.SAVE_STATE_PATH):
            try:
                st_obj, _, _ = save_store.load_bundle(root, files)
                rt = st_obj.get('runtime') or {}
                if rt.get('clock') is not None or int(rt.get('action_index') or 0) > 0 or int(rt.get('last_closed') or 0) > 0:
                    value = {
                        'version': 1,
                        'clock': copy.deepcopy(rt.get('clock')),
                        'memory_round': max(1, int(rt.get('memory_round') or 1)),
                        'last_closed': max(0, int(rt.get('last_closed') or 0)),
                        'phase': rt.get('phase') if rt.get('phase') in ('ready', 'resting') else 'ready',
                        'item_recovered': max(0, int(rt.get('item_recovered') or 0)),
                        'action_index': max(0, int(rt.get('action_index') or 0)),
                        'closed_by': str(rt.get('closed_by') or ''),
                    }
            except Exception:
                value = None
    if value is None:
        engine = rr._engine(Path(root), Path(root))
        _, _, previous = rr._memory_state(engine, files)
        content = files[rr.FILES[0]].decode()
        old = re.search(r'^【回合生命周期】\s*\n([^\n]+)', content, re.M)
        action_index = json.loads(old[1]).get('round', 0) if old else 0
        return {'version': 1, 'clock': None, 'memory_round': previous+1,
                'last_closed': previous, 'phase': 'ready', 'item_recovered': 0,
                'action_index': action_index, 'closed_by': ''}
    required = {'version','clock','memory_round','last_closed','phase','item_recovered','action_index','closed_by'}
    rr._keys(value, required, 'story_runtime', required)
    if value['version'] != 1 or value['phase'] not in ('ready','resting'):
        raise rr.RecoveryError('互动时间状态无效')
    for key in ('memory_round','last_closed','item_recovered','action_index'):
        rr._integer(value[key], key, 1 if key == 'memory_round' else 0)
    if value['last_closed'] != value['memory_round']-1 or value['item_recovered'] > ITEM_BUDGET_CAP:
        raise rr.RecoveryError('互动回合或道具额度不一致')
    if value['clock'] is not None:
        minute(value['clock'])
    return copy.deepcopy(value)


def minute(clock):
    rr._keys(clock, {'day','time'}, 'clock', {'day','time'})
    rr._integer(clock['day'], 'clock.day', 1)
    if not isinstance(clock['time'], str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', clock['time']):
        raise rr.RoundError('游戏时刻须为HH:MM')
    hour, part = map(int, clock['time'].split(':'))
    return (clock['day']-1)*1440+hour*60+part


# Only whole, unaccompanied commands use the local pause path.
PURE_PAUSE = re.compile(r'\s*[（(]?\s*(?:我|请)?(?:先)?(?:停一下|停下来|停下|停手|停|住手|别继续|不要了|放开我|到此为止|暂停|结束|停止)(?:接触|亲吻|拥抱|动作|互动)?[吧。！!…\s]*[）)]?[。！!\s]*')


def is_pause(text, command=None):
    return not command and bool(PURE_PAUSE.fullmatch(text or ''))


def check_load(engine, panels, facts, grouped=None):
    # Draft checks and final validation share limits. Only confirmed facts reach settlement.
    heavy = {engine._event_tag(k) for k in ('SHAME_03','SHAME_04','DS_10','DS_16','DS_17','DS_18')}
    light = {engine._event_tag(k) for k in ('SHAME_01','SHAME_02','DS_04','DS_08','DS_09','DS_14','DS_15')}
    for who in save_store.HEROINES:
        sta = panels[who]['体力']
        if sta > 15:
            continue
        own = [r for r in facts if r['heroine']==who and r['occurred']]
        tags = {t for g in ('shame_events','ds_events') for t in (grouped or {}).get(g,{}).get(who,())}
        touches = [r for r in own if r['kind']=='touch']
        high_facts = bool(any(r['rank']>=3 for r in touches) or any(r['kind']=='peak' for r in own))
        load_facts = high_facts or any(r.get('zone') or r.get('stim') or r['rank']>=2 for r in touches)
        high = high_facts or bool(tags & heavy)
        load = load_facts or bool(tags & light) or high
        if high or (sta==0 and load):
            rule = '只保留无负荷相处、休息与照料' if sta==0 else '请改成轻负荷动作、换支点或休息'
            prose_violated = high_facts or (sta==0 and load_facts)
            suffix = '（前台正文已越过体力负荷红线）' if (grouped is not None and prose_violated) else ''
            raise rr.RoundError(f'{who}体力{sta}，{rule}。括号或补标签不能提高可承受负荷{suffix}')


_LABOR = re.compile(r'搬(?:起|动|着|运|完|了)|扛(?:起|着|了)|抬(?:起|着|了).{0,6}(?:箱|桌|画框|行李)|负重|长跑|冲刺跑|剧烈运动|跑完.{0,4}公里')
_RESTLESS = re.compile(r'失眠|彻夜未眠|一夜(?:没|未)睡|没合眼|睡不着|通宵未眠')


_SLEEP = re.compile(r'入睡|睡着|睡去|睡到|睡了|睡过|睡下|安睡|安稳.{0,4}睡|一夜好眠|熟睡|酣睡|沉睡|醒来|醒时|一觉|入眠|安眠|睡熟|睡醒|深眠|沉眠|酣眠|黑甜|梦乡|醒转|转醒|苏醒|睁开了?眼')
_NAP = re.compile(r'午睡|小憩|小睡|打盹|眯了|睡了|睡着')
_BREAK = re.compile(r'休[息整]|歇|小憩|小睡|午睡|打盹|眯|闭目|缓一缓|养神|躺下|睡|醒来|入眠')
_UNREAL_REST = re.compile(r'没有|没能|没[睡歇]|并未|还没|未曾|未能|未睡|不曾|不想|不肯|拒绝|别再|计划|打算|准备|想要|如果|假如|提议|建议|听说|[？?]')


def _rest_evidence(messages, evidence, pattern, target='徐志北'):
    """Check the containing clause too, so a clipped quote cannot drop a negation."""
    quote = _norm_evidence_text(evidence,'surface').strip('。！!；; ')
    for msg in messages:
        if msg.get('kind') not in ('narration','action'):
            continue
        line = _norm_evidence_text(msg['text'],'surface')
        if not quote or quote not in line:
            continue
        for clause in re.split(r'[，,。；;！!]',line):
            if not (clause and (quote in clause or clause in quote) and pattern.search(clause)):
                continue
            if _UNREAL_REST.search(clause) or _RESTLESS.search(clause) or re.search('[“「]',clause):
                continue
            named = [h for h in (*save_store.HEROINES,'徐志北') if h in clause]
            if named and target not in named:
                continue
            if target!='徐志北' and re.search(r'^(?:我|你)(?:在|从|已经|睡|午睡|小憩|眯)',clause):
                continue
            return True
    return False


def physical_work(engine, text, cast):
    """Find explicit exertion and completed handovers. Do not infer consent or fatigue from a pose."""
    workers, relieved = set(),set()
    for clause in re.split(r'[，,。；;！!\n]', text):
        clause = _norm_evidence_text(clause,'surface')
        if engine._NOT_FACT.search(clause) or re.search(r'不再|没有|拒绝|别再|不必|提议|询问|“|「|未能|不用',clause):
            continue
        for who in cast:
            if who not in save_store.HEROINES:
                continue
            if re.search(r'(?:我|徐志北|你)(?:已经|主动|走过去)?(?:替|帮|从)'+who+r'(?:手里|手中|肩上)?(?:接过|接下|搬走|搬起|搬完|扛起|扛走|承担了)',clause):
                relieved.add(who)
            elif re.match(r'\s*'+who+r'(?:自己|独自|主动|亲自|仍然|又|继续|已经|正|一口气|用力|勉强)*'+r'(?:'+_LABOR.pattern+r')',clause):
                workers.add(who)
    return workers, relieved-workers


def check_proposal(root, files, text):
    st,_,recent = save_store.load_bundle(Path(root),files)
    history = [m for seg in recent.get('segments',[]) for m in seg.get('messages',[])]
    _protect_thoughts(history,[text])
    if re.search(r'(?:听见|听到|读到|看到|看穿|根据|引用).{0,8}(?:她|沈知韫|苏婉青|徐念薇|你)的?(?:心声|内心独白)',text):
        raise rr.RoundError('只能根据可见反馈发问，心声仅供玩家查看')
    here = st['presence']['徐志北']['location']
    room = save_store.room_actors(st['intimate'], [h for h in save_store.HEROINES if st['presence'][h]['location']==here])
    named = [h for h in save_store.HEROINES if h in text]
    cast = [h for h in room if not named or h in named]
    m_prop = re.match(r'^（向(沈知韫|苏婉青|徐念薇)(?:解释刚才关于|提议私下由|询问能否接回来电前|提议按彼此的示意同步)', text)
    if m_prop:
        import interaction_runtime as ir
        who = m_prop.group(1)
        plan = ir.view(rr.RoundStore(root),files)['relation_options'][who]
        if not any(o['snippet']==text for o in plan['options']):
            raise rr.RoundError('该提议当前不可用，'+plan['hint'])
    if not any(st['panels'][h]['体力']<=15 for h in cast):
        return
    engine = rr._engine(Path(root),Path(root))
    draft = text.strip(' （()）！!。')
    workers,_ = physical_work(engine,draft,cast)
    for who in workers:
        if st['panels'][who]['体力']<=15:
            raise rr.RoundError(f'{who}体力过低，请改成轻负荷动作或由你接手')
    check_load(engine,st['panels'],engine.action_facts([dict(kind='action',speaker='徐志北',text=draft)],cast))


def item_quote(root, files, item_id, quantity=1):
    if not isinstance(item_id,str) or not re.fullmatch(r'ITEM-\d+',item_id):
        raise rr.RoundError('恢复道具ID无效')
    if type(quantity) is not int or not 1 <= quantity <= 5:
        raise rr.RoundError('单次恢复须为1至5份，未消耗道具')
    req_qty = quantity
    engine=rr._engine(Path(root),Path(root))
    text=(files[rr.FILES[1]] or b'').decode()
    found=engine._find_item_block(text,item_id=item_id)
    if not found:
        raise rr.RoundError('没有该活跃库存，未消耗道具')
    fields=engine._parse_item_block(found['block'])
    stock_qty = int(fields['数量']) if fields['数量'].isdigit() else 0
    if (fields['当前状态']!='仓库中' or fields['使用对象'] not in ('','无','未使用','徐志北')
            or stock_qty < 1
            or re.fullmatch(r'0\s*(?:回合|次|分钟)?',fields['剩余时效'])):
        raise rr.RoundError('该道具未持有或已过期，未消耗')
    if req_qty > stock_qty:
        raise rr.RoundError(f'恢复道具库存不足（请求{req_qty}份，现有{stock_qty}份）')
    effect=re.fullmatch(r'host_stamina:([1-9]\d{0,3})',fields.get('系统效果',''))
    if not effect:
        raise rr.RoundError('该道具未登记宿主体力恢复效果，不能猜测数值')
    if '临时性' in fields['类型'] and fields['时效'].isdigit() and int(fields['时效']) > 0:
        timer=re.search(r'^'+re.escape(item_id)+r'：(\d+)回合\s*\|',files[rr.FILES[0]].decode(),re.M)
        if not timer or int(timer[1]) < 1:
            raise rr.RoundError('道具有效时效未核实，未消耗')
    runtime=state(root,files)
    single_eff=int(effect[1])
    sta_max=host_max_stamina(root,files)
    st_budget,_,_=save_store.load_bundle(Path(root),files)
    budget_cap=item_budget_cap(item_budget_level(st_budget))
    room=min(max(0,budget_cap-runtime['item_recovered']),sta_max-stamina(root,files))
    if room <= 0:
        raise rr.RoundError('体力已满或两次整夜间恢复额度已用完，未消耗道具')
    needed_qty = max(1, (room + single_eff - 1) // single_eff)
    actual_qty = min(req_qty, stock_qty, needed_qty)
    gain=min(single_eff * actual_qty, room)
    return {'item_id':item_id,'name':re.search(r'【道具名称】：([^\n]+)',found['block'])[1].strip(),
            'effect':single_eff,'requested':req_qty,'overflow':single_eff*actual_qty-gain,'recovery':gain,'quantity':actual_qty,
            'remaining_budget':max(0,budget_cap-runtime['item_recovered']-gain),'budget_cap':budget_cap}


def cost_profile(root, files=None):
    st_obj = save_store.load_bundle(Path(root),files)[0] if files is not None else None
    return _cost_profile(config(root)['resource'],st_obj)


def _cost_profile(res, st_obj):
    base = dict(COSTS)
    in_intimate_disc = False
    endure_lv = 0
    if st_obj is not None:
        intl = st_obj['intimate']
        in_intimate_disc = bool(intl['scene_active'] and intl['session_beats'] >= res.get('intimate_min_beats_for_discount',1))
        if in_intimate_disc:
            base.update(res['intimate_continuation_costs'])
        endure_lv = save_store.compute_host_stamina_profile(st_obj)['endure_level']
    before_law = dict(base)
    if endure_lv >= 1:
        if in_intimate_disc:
            if endure_lv >= 2:
                base['C'] = max(1, base['C'] - 1)
            if endure_lv >= 3:
                base['B'] = max(1, base['B'] - 1)
        else:
            base['A'] = max(1, base['A'] - 1)
            base['B'] = max(1, base['B'] - 1)
            base['C'] = max(1, base['C'] - (2 if endure_lv >= 3 else 1))
    return dict(costs=base, continuation=in_intimate_disc, endure_level=endure_lv,
                before_law=before_law, minimum=max(1,min(base.values())))


def active_costs(root, files=None):
    return cost_profile(root,files)['costs']


def stamina_guard_info(root, files=None, *, provisional_vigor_used=0):
    """Return intimate stamina floor guard state: during active sex with vigor >= 15, daily stamina never drops below floor (10)."""
    cfg = config(root)
    res = cfg.get('resource') or {}
    floor = max(5, int(res.get('intimate_stamina_floor', 10) or 10))
    min_vigor = max(0, int(res.get('vigor_min_floor_guard', 15) or 15))
    if files is None:
        return {'active': False, 'floor': floor, 'vigor': 100, 'min_vigor': min_vigor}
    try:
        st_obj, _, _ = save_store.load_bundle(Path(root), files)
        intl = st_obj.get('intimate') or {}
        hp = intl.get('host_phys') or {}
        raw_vigor = max(0, min(100, int(hp.get('vigor', 100) if hp.get('vigor') is not None else 100)))
        vigor = max(0, raw_vigor - max(0, int(provisional_vigor_used or 0)))
        active = bool(intl.get('scene_active') and vigor >= min_vigor)
        return {'active': active, 'floor': floor, 'vigor': vigor, 'min_vigor': min_vigor}
    except Exception:
        return {'active': False, 'floor': floor, 'vigor': 100, 'min_vigor': min_vigor}


def apply_stamina_floor(current_stamina, raw_cost, guard):
    """Apply intimate stamina floor guard: when active and current <= floor, stamina cost is 0 (vigor absorbs effort)."""
    cost = max(0, int(raw_cost or 0))
    if not (isinstance(guard, dict) and guard.get('active')):
        return cost
    floor = max(5, int(guard.get('floor', 10) or 10))
    if current_stamina <= floor:
        return 0
    return min(cost, max(0, current_stamina - floor))


REST_HOURS_MAX = 24
REST_RECOVERY_PER_HOUR = 10


def rest_intent(selected):
    if not isinstance(selected, dict) or selected.get('option_id') != 'REST':
        return None
    hours = selected.get('rest_hours')
    place = selected.get('rest_place')
    if type(hours) is not int or not 1 <= hours <= REST_HOURS_MAX:
        raise rr.RoundError('休息时长须为1至24小时的整数')
    if place not in ('here', 'home'):
        raise rr.RoundError('休息地点须为就地或回主宅')
    return {'hours': hours, 'place': place, 'home': place == 'home'}


def rest_action_text(hours, home):
    return f'回徐家主宅休息{hours}小时。' if home else f'就地休息{hours}小时。'


def quote(root, files, selected, text, command=None, *, cluster_seal_meta=None, provisional_vigor_used=None):
    config(root)
    if selected is None:
        raise rr.ConflictError('收费入口须绑定当前抉择，旧格式不可绕过')
    option=selected['option_id']
    runtime=state(root,files)
    current=stamina(root,files)
    profile = cost_profile(root,files)
    tier_costs = profile['costs']
    is_cluster_seal = bool(isinstance(cluster_seal_meta, dict) and cluster_seal_meta.get('cluster_seal'))
    if is_cluster_seal:
        prov_total = max(0, int(cluster_seal_meta.get('provisional_stamina_used') or 0))
        prov_vigor = max(0, int(cluster_seal_meta.get('provisional_vigor_used') or 0))
        beat_count = max(1, int(cluster_seal_meta.get('cluster_beat_count') or 1))
        guard = stamina_guard_info(root, files, provisional_vigor_used=prov_vigor)
        amount = apply_stamina_floor(current, prov_total, guard) if guard['active'] else prov_total
        if current < amount:
            raise rr.RoundError('体力不足以结算本场交锋，请先恢复或调整状态')
        return {
            'status': 'active', 'scheme': 'fixed_tiers', 'kind': 'action', 'attribute': '体力',
            'total': amount, 'before': current, 'after': current - amount, 'policy_version': 2,
            'option_id': option, 'intimate_discount': profile['continuation'],
            'endure_level': profile['endure_level'], 'before_law': profile['before_law'],
            'tier_costs': tier_costs, 'stamina_guard': guard['active'],
            'stamina_floor': guard['floor'], 'vigor_before': guard['vigor'],
            'cluster_seal': True, 'cluster_beat_count': beat_count,
            'provisional_stamina_used': prov_total, 'provisional_vigor_used': prov_vigor,
        }
    match=PURE_ITEM.fullmatch(text) if option=='CUSTOM' else None
    item=command if command and command.get('code')=='use_recovery_item' else None
    if item:
        rr._keys(item,{'code','item_id','quantity'},'use_recovery_item',{'code','item_id'})
        if 'quantity' in item and item['quantity'] is not None:
            rr._integer(item['quantity'],'use_recovery_item.quantity',1)
        if option!='CUSTOM' or not match or match[1]!=item['item_id']:
            raise rr.RoundError('免费道具只能提交纯使用命令，不可混入额外行动')
    if match and command and not item:
        raise rr.RoundError('恢复道具不能附带其他操作')
    if match:
        if item and match[2] and item.get('quantity') is not None and int(match[2])!=item['quantity']:
            raise rr.RoundError('恢复份数与指令不一致')
        qty_m = int(match[2]) if match[2] else (int(item.get('quantity') or 1) if isinstance(item, dict) else 1)
        item={'code':'use_recovery_item','item_id':match[1],'quantity':qty_m}
    rest = rest_intent(selected) if option=='REST' else None
    tired = runtime['phase']=='resting' or current < profile['minimum']
    if rest is not None:
        if text != rest_action_text(rest['hours'], rest['home']):
            raise rr.RoundError('休息行动须与所选时长一致')
        if not tired:
            raise rr.RoundError('体力尚足，不需要休息')
        if rest['home']:
            if not (isinstance(command,dict) and command.get('code')=='move_player'
                    and command.get('destination')=='徐家主宅' and not command.get('companions')):
                raise rr.RoundError('回主宅休息须返回徐家主宅')
        elif command:
            raise rr.RoundError('就地休息不能附带其他操作')
        kind='rest'
    elif option=='BEGIN':
        kind='begin'
    elif is_pause(text,command):
        kind='pause'
    elif item:
        kind='item'
    elif tired:
        raise rr.RoundError('体力不足，仍可叫停、恢复或使用恢复道具')
    else:
        kind='action'
        check_proposal(root,files,text)
    if provisional_vigor_used is None:
        try:
            import scene_cluster as scluster
            provisional_vigor_used = int(scluster.load_cluster(root).get('provisional_vigor_used') or 0)
        except Exception:
            provisional_vigor_used = 0
    guard = stamina_guard_info(root, files, provisional_vigor_used=provisional_vigor_used)
    raw_amount = tier_costs.get(option, tier_costs['C']) if kind=='action' else 0
    if kind == 'action' and isinstance(command, dict) and command.get('code') == 'move_player' and raw_amount > 0:
        try:
            st_q_px, _, _ = save_store.load_bundle(root, files)
            if any(
                isinstance(hb, dict) and int(hb.get('turns') or 0) > 0 and not hb.get('spent')
                and save_store.buff_effect_id(hb, 'host') == 'errand'
                for hb in ((st_q_px.get('buffs') or {}).get('host') or ())
            ):
                raw_amount = max(0, raw_amount - 1)
        except Exception:
            pass
    amount = apply_stamina_floor(current, raw_amount, guard) if kind=='action' else 0
    if current < amount:
        raise rr.RoundError('体力不足以预扣本档费用，请选择可用档位或提前使用恢复道具')
    value={'status':'active','scheme':'fixed_tiers','kind':kind,'attribute':'体力','total':amount,
           'before':current,'after':current-amount,'policy_version':2,'option_id':option,
           'intimate_discount':profile['continuation'], 'endure_level':profile['endure_level'],
           'before_law':profile['before_law'], 'tier_costs':tier_costs,
           'stamina_guard': guard['active'], 'stamina_floor': guard['floor'], 'vigor_before': guard['vigor']}
    if kind=='item':
        value['item']=item_quote(root,files,item['item_id'],quantity=item.get('quantity',1))
    return value


def change_stamina(root, files, value):
    result=dict(files)
    engine=rr._engine(Path(root),Path(root))
    old_mem=files[rr.FILES[0]]
    new_mem=engine._simulate_panel(old_mem.decode(),{'系统宿主':{'体力':value}}).encode()
    result[rr.FILES[0]]=new_mem
    if result.get(save_store.SAVE_STATE_PATH):
        try:
            st_obj=json.loads(result[save_store.SAVE_STATE_PATH].decode('utf-8'))
            if isinstance(st_obj,dict) and isinstance(st_obj.get('panels'),dict) and isinstance(st_obj['panels'].get('系统宿主'),dict):
                sha=st_obj.get('rendered_sha256') or {}
                prior_drifted=bool(sha.get('memory_txt') and save_store._sha256_bytes(old_mem)!=sha['memory_txt'])
                if not prior_drifted:
                    st_obj['panels']['系统宿主']['体力']=value
                    st_obj.setdefault('rendered_sha256',{})['memory_txt']=save_store._sha256_bytes(new_mem)
                    result[save_store.SAVE_STATE_PATH]=save_store._json_bytes(st_obj)
        except Exception:
            pass
    return result


MAX_TERMINAL_JOBS = 20


def prune_tasks_state(tasks, *, keep_terminal=MAX_TERMINAL_JOBS):
    """Strip heavy Base64 snapshots from all non-held reservations and cap terminal jobs in tasks.json."""
    if not isinstance(tasks, dict) or not isinstance(tasks.get('jobs'), dict):
        return tasks
    jobs = tasks['jobs']
    latest_id = tasks.get('latest')
    active_ids = set()
    terminal_rows = []
    for jid, job in list(jobs.items()):
        if not isinstance(job, dict):
            jobs.pop(jid, None)
            continue
        status = str(job.get('status') or '')
        res = job.get('reservation')
        is_held = isinstance(res, dict) and res.get('status') == 'held'
        if not is_held and isinstance(res, dict):
            res.pop('before_memory', None)
            res.pop('before_save_state', None)
        if status in ACTIVE_JOB_STATUSES or status == 'refund_pending' or is_held or jid == latest_id:
            active_ids.add(jid)
        else:
            ts = float(job.get('committed_at') or job.get('returned_at') or job.get('created_at') or 0)
            terminal_rows.append((ts, jid))
    if len(terminal_rows) > keep_terminal:
        terminal_rows.sort(key=lambda pair: (pair[0], pair[1]))
        for _, stale_jid in terminal_rows[:-keep_terminal]:
            if stale_jid not in active_ids:
                jobs.pop(stale_jid, None)
    return tasks


def commit_tasks(store, files, tasks):
    prune_tasks_state(tasks)
    after=dict(files)
    after[rr.META]=rr._json(store._ledger())
    after[TASKS]=rr._json(tasks)
    store._commit_files(after)


def reserve(service, tasks, job, files, cost):
    held=change_stamina(service.root,files,cost['after'])
    w_stakes = job.get('wager_stakes')
    if isinstance(w_stakes, dict) and (
        int(w_stakes.get('biz_leverage_cost') or 0) > 0
        or int(w_stakes.get('vigor_cost') or 0) > 0
        or int(w_stakes.get('points_cost') or 0) > 0
        or bool(w_stakes.get('consume_focus_wager'))
        or bool(w_stakes.get('consume_trial_spec'))
    ):
        try:
            import scale_wager as sw
            st_obj = json.loads(held[save_store.SAVE_STATE_PATH].decode('utf-8'))
            sw.apply_wager_stakes_to_state(st_obj, w_stakes)
            held[save_store.SAVE_STATE_PATH] = save_store._json_bytes(st_obj)
        except Exception:
            pass
    job['reservation']={
        'status':'held','quote':cost,
        'before_memory':base64.b64encode(files[rr.FILES[0]]).decode(),
        'before_save_state':base64.b64encode(files[save_store.SAVE_STATE_PATH]).decode() if files.get(save_store.SAVE_STATE_PATH) else None,
        'original_revision':rr._revision(files),'held_revision':rr._revision(held),
    }
    job['working_revision']=rr._revision(held)
    job['status']='preparing'
    tasks['jobs'][job['request_id']]=job;tasks['latest']=job['request_id']
    commit_tasks(service.store,held,tasks)
    return held


def release_cluster_beat_reservation(service, tasks, job):
    """Release per-beat escrow back to save_state when a beat is durably buffered in pending-cluster.json."""
    reservation = job.get('reservation')
    if reservation and reservation.get('status') == 'held':
        files = service.store._files()
        if rr._revision(files) != reservation['held_revision']:
            raise rr.ConflictError('暂扣后存档已被外部修改，无法入队场次缓冲')
        files[rr.FILES[0]] = base64.b64decode(reservation['before_memory'], validate=True)
        if reservation.get('before_save_state') is not None:
            files[save_store.SAVE_STATE_PATH] = base64.b64decode(reservation['before_save_state'], validate=True)
        if rr._revision(files) != reservation['original_revision']:
            raise rr.RecoveryError('释放缓冲暂扣时指纹校验失败')
        reservation['status'] = 'buffered'
        reservation.pop('before_memory', None)
        reservation.pop('before_save_state', None)
        job.update(status='committed', error='', lease=None, cluster_buffered=True)
        commit_tasks(service.store, files, tasks)
    else:
        job.update(status='committed', error='', lease=None, cluster_buffered=True)
        commit_tasks(service.store, service.store._files(), tasks)


def refund(service,tasks,job,status,error):
    reservation=job.get('reservation')
    committed=service.store._ledger()['receipts'].get(job['request_id'])
    if committed:
        job.update(status='committed',error='',receipt=committed['receipt'],lease=None)
        if reservation:
            reservation['status']='settled'
            reservation.pop('before_memory', None)
            reservation.pop('before_save_state', None)
        commit_tasks(service.store,service.store._files(),tasks)
        return
    if reservation and reservation['status']=='held':
        files=service.store._files()
        if rr._revision(files)!=reservation['held_revision']:
            job.update(status='refund_pending',lease=None,error='存档被外部改动，退款待恢复；未覆盖他方更改。')
            commit_tasks(service.store,files,tasks)
            raise rr.RecoveryError(job['error'])
        files[rr.FILES[0]]=base64.b64decode(reservation['before_memory'],validate=True)
        if reservation.get('before_save_state') is not None:
            files[save_store.SAVE_STATE_PATH]=base64.b64decode(reservation['before_save_state'],validate=True)
        if rr._revision(files)!=reservation['original_revision']:
            raise rr.RecoveryError('预扣原始指纹不一致，拒绝猜测退款')
        reservation['status']='refunded'
        reservation.pop('before_memory', None)
        reservation.pop('before_save_state', None)
        job['refund']={'amount':reservation['quote']['total'],'status':'refunded','reason':error}
        job.update(status=status,error=error,lease=None)
        commit_tasks(service.store,files,tasks)
    else:
        job.update(status=status,error=error,lease=None)
        commit_tasks(service.store,service.store._files(),tasks)


_KS_VERIFY_NEG_RE = re.compile(
    r'没有(?:收|拿|藏|带|给|递|交|送|塞|看|认|接|放|留)|没能|未曾(?:收|拿|藏|看|认|接|带|给|交|送)|并未(?:收|拿|藏|看|认|接|带|给|交|送)|'
    r'并没有|没看见|没看到|没认出|没收起|没拿走|没交给|没送给|别(?:收|拿|藏|碰)|假如|如果|假设|准备|打算|昨天|回想|曾经|假装|仿佛|[？?]'
)
_KS_QUOTE_STRIP_RE = re.compile(r'“[^”]*”|「[^」]*」|"[^"]*"')
_KS_QUOTE_REFUSE_RE = re.compile(r'别拿|别收|别碰|别动|不许拿|不许收|不给|还给我|放下|滚开|放开')
_KS_KIND_KEYWORDS = {
    'panties': ('内裤', '底裤', '小裤', '蕾丝'),
    'stockings': ('丝袜', '黑丝', '长袜', '袜子'),
    'bra': ('内衣', '文胸', '胸衣', '抹胸'),
    'nightwear': ('睡裙', '睡衣', '真丝裙', '吊带裙'),
    'accessory': ('发圈', '丝带', '发带', '贴身', '耳环', '手帕'),
}


def _keepsake_name_tokens(name, kind=''):
    kname = str(name or '').strip()
    tokens = []
    if kname:
        tokens.append(kname)
        if len(kname) >= 3:
            tokens.append(kname[-2:])
        if len(kname) >= 4:
            tokens.append(kname[-3:])
    tokens.extend(_KS_KIND_KEYWORDS.get(str(kind or '').strip(), ()))
    return [t for t in dict.fromkeys(tokens) if len(t) >= 2]


def _verified_keepsakes(items, messages, room, *, player_location=''):
    verified = []
    room_h = [x for x in (room or ()) if x in save_store.HEROINES]
    _owner_home = {'沈知韫': '徐家主宅', '徐念薇': '徐家主宅', '苏婉青': '市中心顶层公寓'}
    for item in items:
        h = item['owner']
        method = item['method']
        solo_home_sneak = bool(
            method == 'stolen'
            and h not in room
            and not room_h
            and player_location
            and _owner_home.get(h) == player_location
        )
        if h not in room and not solo_home_sneak:
            continue
        pattern = {
            'gifted': r'(?:交给|送给|递给|塞给|放到)(?:我|徐志北|志北|他)|亲手(?:递|交|送)',
            'stolen': r'(?:我|徐志北|志北|他)?.{0,16}(?:偷藏|偷偷收[起进]|悄悄收[起进]|悄然收[起进]|暗中[收藏][起进]?|顺手收[起进]|偷偷带走|悄悄带走|(?:藏进|收进|揣进).{0,8}(?:口袋|衣袋|袖袋|衣兜|兜里?))',
            'taken_intimate': r'(?:我|徐志北|志北|他)?.{0,16}(?:收好|收起|留下|保管|收进|揣进|装进|留存|带走)',
        }[method]
        tokens = _keepsake_name_tokens(item.get('name', ''), item.get('kind', ''))
        h_short = h[1:]
        other_heroines = [other for other in save_store.HEROINES if other != h]
        # 若女主本人对话/引号内明确拒收该珍藏，则不得凭借剥离引号后的旁白放行
        _ks_refused_in_quote = False
        for _m_chk in messages:
            _raw_chk = str(_m_chk.get('text') or '')
            if _m_chk.get('kind') == 'dialogue' and _m_chk.get('speaker') == h:
                if _KS_QUOTE_REFUSE_RE.search(_raw_chk) and any(tok in _raw_chk for tok in tokens):
                    _ks_refused_in_quote = True
                    break
            elif _m_chk.get('kind') in ('narration', 'action'):
                for _q_seg in _KS_QUOTE_STRIP_RE.findall(_raw_chk):
                    if _KS_QUOTE_REFUSE_RE.search(_q_seg) and (any(tok in _q_seg for tok in tokens) or any(tok in _raw_chk for tok in tokens)):
                        if h in _raw_chk or h_short in _raw_chk or _m_chk.get('speaker') == h or (len(room_h) == 1 and room_h[0] == h):
                            _ks_refused_in_quote = True
                            break
                if _ks_refused_in_quote:
                    break
        if _ks_refused_in_quote:
            continue
        for m in messages:
            if m.get('kind') not in ('narration', 'action'):
                continue
            # 先在整条文本上剥离完整成对引号，再拆句滑窗，避免跨句引号被拆断漏剥
            stripped_m = _KS_QUOTE_STRIP_RE.sub('', str(m.get('text') or ''))
            sents = [s.strip() for s in re.split(r'[。！？；\n]+', stripped_m) if s.strip()]
            matched = False
            for i in range(len(sents)):
                win_no_q = '。'.join(sents[i:i + 2])
                if not any(tok in win_no_q for tok in tokens):
                    continue
                if not re.search(pattern, win_no_q):
                    continue
                if _KS_VERIFY_NEG_RE.search(win_no_q):
                    continue
                if any(other in win_no_q for other in other_heroines):
                    continue
                owner_ok = (h in win_no_q or h_short in win_no_q or m.get('speaker') == h or (len(room_h) == 1 and room_h[0] == h) or solo_home_sneak)
                if owner_ok:
                    matched = True
                    break
            if matched:
                verified.append(dict(item, owner_aware=method == 'gifted'))
                break
    return verified


_ITEM_TAIL_RE = re.compile(
    r'(热敷贴|暖贴|滴露|蜜露|秘露|秘油|香烛|香囊|眼罩|丝带|冰酒|凝膏|凝露|凝胶|薄片|晶胶|晶囊|微珠|微晶|喷雾|秘戒|药剂|扳指|吊坠|手串|玉佩|神匣|方匣|玉匣|秘匣|玉印|方印|印章|熏香|沉香|精油)$'
)
_ITEM_DESC_MAT_RE = re.compile(
    r'(?:薄片|晶胶|晶囊|微珠|微晶|滴露|蜜露|秘露|秘油|香烛|香囊|扳指|吊坠|手串|玉佩|眼罩|丝带|冰酒|凝膏|凝露|凝胶|喷雾|秘戒|药剂|神匣|方匣|玉匣|秘匣|玉印|方印|墨玉方印|墨玉印|印章|熏香|沉香|精油)'
)
_ITEM_NON_FACT_RE = re.compile(
    r'如果|假如|假设|倘若|要是|打算|准备|计划|正要|将要|就要|试图|差点|险些|'
    r'昨天|昨晚|上次|当年|从前|以前|曾经|回忆|记得|梦里|转述|听说|提到|提起|说过|说起|'
    r'照片|画中|录像|电影|小说|选项|台词|剧本|[？?]'
)
_ITEM_NEG_USE_RE = re.compile(
    r'没有(?:使用|用|动用|拿出|取出|捻碎|捏碎|启用|启动|激活|催动|布下|点燃|释放|涂|抹|喝|服|戴|扫过|透视|贴上)|'
    r'未(?:使用|动用|启用|启动|激活|催动|曾使用|曾动用|能用上|能用)|'
    r'没(?:用上|动用|启用|启动|激活|催动|拿出来|取出来|能用|敢用|再用|去用)|'
    r'并未(?:使用|动用|启用|启动|激活|催动|取出|拿出)|不曾(?:使用|动用|启用)|'
    r'最终没有|还是没用|放弃(?:使用|动用)|打消.{0,4}念头|收了回去|收回口袋|按捺住没|拒绝(?:使用|动用)|不想(?:使用|用|动用)|不打算(?:使用|用)|暂不用|先不用|别用'
)
_ZONE_HOST_VERB_RE = re.compile(
    r'用上|使用了|捻碎|捏碎|一捻|轻捻|捻进|捻开|捻化|一搓|搓碎|搓散|搓开|化作虚无|化为虚无|融散|挥发|飘散|散入|漫开|'
    r'启用|启动|激活|布下|贴上|贴着|贴住|抵在|抵住|喝下|服下|张开|扫过|掠过|透视|对准|照向|贴近|轻叩|一叩|叩了|叩一下|按压|按下|一按|轻按|触发|晃动|开启|释放|笼罩|隔绝|荡开|'
    r'点燃|燃起|焚起|喷洒|抹开|渗入|摩挲|转了转|转动|盘玩|催动|运转'
)
_HOST_LAW_VERB_RE = re.compile(
    r'调息|护持|运息|稳住气息|凝神|收息|平复|催动|运转|握住|轻触|启用|启动|激活|用上|使用|'
    r'转了转|轻转|转动|摩挲|轻摩|抚过|盘玩|暗中运转|暗自运转|默运|提气|吐纳|静心'
)


def _item_prose_keys(item, spec=None):
    """Build literary-friendly keys (id, full/base name, short compound & material nouns) for prose verification."""
    raw_name = str(item.get('name') or '').strip()
    base_name = raw_name.split('（')[0].strip()
    spec_name = str((spec or {}).get('name') or '').strip() if isinstance(spec, dict) else ''
    keys = [k for k in (item.get('id', ''), raw_name, base_name, spec_name) if k]
    m_tail = _ITEM_TAIL_RE.search(base_name)
    if m_tail:
        tail = m_tail.group(1)
        keys.append(tail)
        if len(base_name) >= 4 and len(tail) == 2 and not base_name.startswith(tail):
            keys.append(base_name[:2] + tail)
        if len(base_name) >= 5:
            # 如 拓识墨玉印 -> 墨玉印；相位消声黑曜方匣 -> 黑曜方匣
            suf3 = base_name[-3:]
            if suf3 not in keys:
                keys.append(suf3)
            if len(base_name) >= 6:
                suf4 = base_name[-4:]
                if suf4 not in keys:
                    keys.append(suf4)
    desc_txt = str(item.get('desc') or '')
    for m_mat in _ITEM_DESC_MAT_RE.finditer(f'{base_name} {desc_txt}'):
        keys.append(m_mat.group(0))
    return tuple(dict.fromkeys(k for k in keys if len(k) >= 2))


def _valid_item_windows(text):
    """Yield 1-sentence and adjacent 2-sentence windows composed strictly of non-negated, non-hypothetical clauses."""
    # 仅以句末标点拆句，避免分号（；/;）将同一动作复句硬切为 3 段导致跨句滑窗断裂
    raw_sents = [s.strip() for s in re.split(r'[。！？\n]', str(text or '')) if s.strip()]
    valid_flags = [not (_ITEM_NON_FACT_RE.search(s) or _ITEM_NEG_USE_RE.search(s)) for s in raw_sents]
    for i, s in enumerate(raw_sents):
        if not valid_flags[i]:
            continue
        yield s
        if i + 1 < len(raw_sents) and valid_flags[i + 1]:
            yield s + '。' + raw_sents[i + 1]


def _strip_item_keys(text, keys):
    out = str(text or '')
    for k in sorted(keys, key=len, reverse=True):
        out = out.replace(k, '')
    return out


def _target_item_result(engine, op, item, messages, present, facts):
    """Actor consumables need a named recipient and an actual use before stock or buffs move."""
    effect = str(item.get('system_effect') or '')
    target = str(op.get('target') or '')
    target_kind = str(op.get('target_kind') or '').strip().lower()
    target_object = str(op.get('target_object') or '').strip()
    spec = parse_buff_effect_v3(effect, item_category=item.get('category',''),
                                item_blob=item.get('name','')+' '+item.get('desc',''),
                                usage_mode=item.get('usage_mode',''), target_hint=target)
    if spec and spec['scope']!='actor':
        if spec['scope']=='host':
            ok_host_target = (
                target in ('','徐志北','系统宿主','自身','自己')
                or target_kind in ('self','object')
                or bool(target_object)
            )
            if not ok_host_target:
                return dict(item_id=op['item_id'],item_name=item['name'],target=target,target_object=target_object,scope=spec['scope'],result='unconfirmed')
        if spec['scope']=='zone':
            ok_zone_target = (
                target in ('','室内','室内氛围','当前场景')
                or target_kind == 'zone'
            )
            if not ok_zone_target:
                return dict(item_id=op['item_id'],item_name=item['name'],target=target,target_object=target_object,scope=spec['scope'],result='unconfirmed')
        zh_keys = _item_prose_keys(item, spec)
        for m in messages:
            if m['kind'] not in ('action','narration'):
                continue
            for win in _valid_item_windows(m.get('text', '')):
                if any(k in win for k in zh_keys):
                    win_no_k = _strip_item_keys(win, zh_keys)
                    if _ZONE_HOST_VERB_RE.search(win_no_k):
                        return None
        return dict(item_id=op['item_id'],item_name=item['name'],target=target,target_object=target_object,scope=spec['scope'],result='unconfirmed')
    if save_store.is_host_law_effect(effect):
        ok_hl_target = target in ('', '徐志北', '系统宿主', '自身', '自己') or target_kind == 'self'
        if not ok_hl_target:
            return dict(item_id=op['item_id'], item_name=item['name'], target=target, target_object=target_object, scope='host_law', result='unconfirmed')
        hl_keys = _item_prose_keys(item, None)
        for m in messages:
            if m.get('kind') not in ('action', 'narration'):
                continue
            m_spk = str(m.get('speaker') or '')
            if m.get('kind') == 'action' and m_spk and m_spk != '徐志北':
                continue
            for win in _valid_item_windows(m.get('text', '')):
                win_no_hl = _strip_item_keys(win, hl_keys)
                if any(k in win for k in hl_keys) and _HOST_LAW_VERB_RE.search(win_no_hl):
                    return None
                if (m_spk == '徐志北' or (re.search(r'(?:徐志北|他|我|你)', win_no_hl) and not any(h in win for h in save_store.HEROINES))) and re.search('调息|运息|吐纳回气', win_no_hl):
                    return None
        return dict(item_id=op['item_id'], item_name=item['name'], target=target, target_object=target_object, scope='host_law', result='unconfirmed')
    if not spec and item.get('usage_mode')!='consumable_target':
        return None
    if not spec and (target_kind in ('self', 'zone', 'object') or bool(target_object) or target in ('徐志北', '自身', '室内', '室内氛围', '当前场景')):
        return None
    outcome = dict(item_id=op['item_id'],item_name=item['name'],target=target,scope='actor',result='unconfirmed')
    if target not in present or target not in save_store.HEROINES:
        return outcome
    item_name = str(item.get('name') or '')
    base_name = item_name.split('（')[0].strip()
    is_medical_item = bool(
        (spec and spec.get('domain') == 'medical')
        or re.search(r'热敷|镇痛|急护|凝膏|药膏|冰敷|理疗|舒缓照料', f"{item_name} {item.get('desc', '')}")
    )
    if is_medical_item and any(r['kind']=='care' and r['heroine']==target and r['result']=='refused' for r in facts):
        outcome['result']='refused'
        return outcome
    item_keys = tuple(dict.fromkeys(k for k in (item_name, item.get('id', ''), base_name) if k))
    item_ref_keys = _item_prose_keys(item, spec)
    refuse_re = re.compile(r'拒绝|不要|不必|不用|推开|不喝|没喝|没用|不肯|摇头|别用|别碰|挡开|避开|擦掉|擦干净|擦得干干净净|吐掉|吐出来|扯掉|撕下')
    item_refuse_cue_re = re.compile(
        r'(?:这|那)(?:药|油|露|酒|东西|瓶|贴|片|玩意儿)|这个道具|别(?:涂|抹|滴|喝|贴|敷|喷|喂|塞|戴)|'
        r'别用(?:这|那|它|药|油|露|晶|贴|薄片|道具)|没用(?:这|那|它|药|上)|我不用|不用了|擦(?:掉|干净|得干干净净)|吐(?:掉|出来)|扯掉|撕下|'
        r'(?:这|那)(?:茶|酒|水|药|露)[^\n，,。！？]{0,4}(?:不喝|没喝)|(?:不喝|没喝)(?:这|那|口|半口|下去)'
    )
    unrelated_refuse_re = re.compile(r'箱子|纸箱|快递|搬|拎|干活|操心|打扫|做饭|开门|送客|手腕|膝盖|指腹|抠|别亲|别吻')
    apply_verb_re = re.compile(
        r'启用|启动|激活|轻捻|一捻|按下|触发|戴上|缠上|点燃|翻转|倒转|涂上|涂在|涂了|抹在|抹上|抹过|'
        r'用上|用掉|使用了|喷在|喷上|敷在|敷上|贴上|喝了|喝下|饮下|吞下|吞进|咽下|咽了下去|咽进|渡入|渡进|吃了|吃下|服下|'
        r'擦在|擦上|擦过|拂过|蹭在|蹭上|蹭过|揉开|抹开|涂开|点上|滴在|滴了|渗在|渗入|渗进|沁入|沾在|沾上|洒在|洒上|含住|'
        r'(?<!会)(?<!就能)(?<!即可)(?<!才会)(?:生效|发作)'
    )
    last_item_mention_idx = -99
    refused_hit = None
    applied_hit = None
    seq_pos = 0
    for index, m in enumerate(messages):
        if m['kind'] not in ('action', 'narration', 'dialogue'):
            continue
        msg_text = str(m.get('text') or '')
        speaker = m.get('speaker', '')
        for sentence in re.split(r'[。！？；;\n]', msg_text):
            sentence = sentence.strip()
            if not sentence:
                continue
            seq_pos += 1
            has_item_key = any(k in sentence for k in item_keys)
            has_item_ref = has_item_key or any(k in sentence for k in item_ref_keys)
            refs = engine._person_refs(sentence, present, speaker)
            names = {h for _, h in refs if h in save_store.HEROINES}
            target_matched = (names == {target}) or (not names and speaker == target)
            sentence_refused_item = False
            if target_matched and refuse_re.search(sentence):
                explicit_item_refuse = bool(has_item_ref or item_refuse_cue_re.search(sentence))
                near_offer = (applied_hit is None) and (0 <= index - last_item_mention_idx <= 2) and not unrelated_refuse_re.search(sentence)
                if explicit_item_refuse or near_offer:
                    # 若前文已确认实际涂抹/饮用生效，则后文无明确道具指代的喘息/推拒句不得倒翻案；但明确擦掉/吐掉/拒用仍可覆写
                    if applied_hit is None or explicit_item_refuse:
                        refused_hit = (index, seq_pos, sentence[:160])
                        sentence_refused_item = True
            if (
                not sentence_refused_item
                and m['kind'] != 'dialogue'
                and target_matched
                and has_item_ref
                and not _ITEM_NON_FACT_RE.search(sentence)
                and not _ITEM_NEG_USE_RE.search(sentence)
                and not re.search(r'想(?:涂|抹|滴|贴|敷|擦|用|塞|戴|绑)|企图|未能|没能', sentence)
            ):
                if item.get('catalog_id') == 'SHOP-025':
                    if re.search(r'启用|启动|激活|轻捻|按下|触发', sentence):
                        applied_hit = (index, seq_pos, sentence[:160])
                elif apply_verb_re.search(_strip_item_keys(sentence, item_ref_keys)):
                    applied_hit = (index, seq_pos, sentence[:160])
            if has_item_ref:
                last_item_mention_idx = index
    if applied_hit is not None and (refused_hit is None or applied_hit[1] > refused_hit[1]):
        outcome.update(result='applied', message_index=applied_hit[0], evidence=applied_hit[2])
    elif refused_hit is not None:
        outcome.update(result='refused', message_index=refused_hit[0], evidence=refused_hit[2])
    return outcome


def _room_cast(active_cast, scene, previous, moved):
    if isinstance(scene,dict) and isinstance(scene.get('present_actors'),list):
        return [a for a in scene['present_actors'] if a in active_cast]
    return sorted(active_cast) if moved else save_store.room_actors(previous, sorted(active_cast))


def _su_exposure(messages, evidence):
    for msg in _visible_prose_messages(messages):
        speech = msg['kind']=='dialogue'
        if speech and msg.get('speaker')!='徐志北':
            continue
        text = re.sub(r'｛([^｜｝]*)｜[^｝]*｝',r'\1',msg['text'])
        text = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"|\[[^\]]*\]|<[^>]*>', '', text)
        for line in re.findall(r'[^。；;！!\n]+',text):
            if not _evidence_matches(evidence.strip('。；;！! '),line,allow_subtext=False):
                continue
            if re.search(r'没|未|不曾|还不|不想|不会|别|假如|如果|要是|准备|打算|险些|想象|听说|传闻|曾经|昨天|回想|是否|猜|吗|[？?]',line):
                continue
            if not re.search(r'眼线|替(?:徐承邺|承邺|大哥).{0,6}(?:留意|监视|盯梢|汇报|打听)|向徐承邺汇报',line):
                continue
            if speech and re.search(r'你|大嫂|婉青',line):
                return True
            if not speech and re.search(r'徐志北|我|你',line) and re.search(r'苏婉青|大嫂|婉青',line) and re.search(r'当面揭穿|当面点破|当面说破|当面亮出|揭穿了|点破了|摊牌',line):
                return True
    return False


def _painting_clue(messages):
    for msg in _visible_prose_messages(messages):
        if msg['kind']=='dialogue' and msg.get('speaker')!='徐念薇':
            continue
        text = re.sub(r'｛([^｜｝]*)｜[^｝]*｝',r'\1',msg['text'])
        for line in re.findall(r'[^。；;！!\n]+',text):
            if re.search(r'没|未|别|不要|拒绝|如果|可能|听说|猜|想象|准备|打算|差点|险些|回忆|吗|[？?]',line):
                continue
            if (re.search(r'旧画|画中人|画展受阻',line) and
                    (msg.get('speaker')=='徐念薇' and msg['kind']=='dialogue'
                     or re.search(r'揭开|掀开|露出|看清|打开|看见|承认|说起|提起|指着|问起|讲起',line))):
                return True
    return False


_PROTECT_THOUGHT_GENERIC_RE = re.compile(
    r'^(?:不能让他知道|不能被他知道|绝不能让他知道|千万不能让他知道|实在太荒唐了|怎么会这样|心里乱成一团|简直太荒唐了|绝对不能这样)$'
)


_PROTECT_THOUGHT_SECRET_RE = re.compile(
    r'眼线|密账|底单|怀孕|有孕|验孕|真凶|偷藏|旧画|夹层|密码|通风报信|汇报|遗嘱|离岸|暗账'
)


def _protect_thoughts(messages, surfaces):
    """Reject copied private clauses unless independently spoken or shown."""
    def flat(text):
        return re.sub(r'[\W_]+','',re.sub(r'｛([^｜｝]*)｜[^｝]*｝',r'\1',str(text)))
    visible = [flat(m['text']) for m in _visible_prose_messages(messages)]
    checks = [flat(x) for x in surfaces if x]
    for m in messages:
        if m.get('kind')!='thought' or m.get('speaker') not in PASSIVE_TARGETS:
            continue
        for part in re.split('[，,。！？!?；;\n]',m['text']):
            token = flat(part)
            is_short_secret = bool(4 <= len(token) < 6 and _PROTECT_THOUGHT_SECRET_RE.search(token))
            cands = [token] if (len(token) >= 6 or is_short_secret) else []
            if token.startswith('我') and (len(token) >= 7 or (len(token) >= 5 and _PROTECT_THOUGHT_SECRET_RE.search(token[1:]))):
                cands.append(token[1:])
            cands = [c for c in cands if not _PROTECT_THOUGHT_GENERIC_RE.fullmatch(c)]
            if any(not any(c in v for v in visible) and any(c in x for x in checks) for c in cands):
                raise rr.RoundError('私人心声仅供玩家查看，请改用已说出口或实际可见的事实')


_MATERIAL = {
    'label':r'外标签(?:上)?(?:写着|标明|为|是|标注)?[：:]?40[×xX*]60(?![0-9])',
    'receipt':r'回执(?:上)?(?:写着|标明|为|是|标注)?[：:]?60[×xX*]40(?![0-9])',
    'quote':r'报价单|正式报价', 'voucher':r'收据(?:编号|日期|上|显示|写着)|(?:出示|递给|展示|摊开)(?:了)?收据', 'agent':r'经手人(?:是|为|签字)|经手人已签字',
    'fee':r'二次打样费|返程费',
    'axis':r'(?:核实|核对|确认).{0,14}表头轴向不同',
    'template':r'(?:核实|核对|确认).{0,14}沿用(?:了)?旧模板',
    'saved':r'(?:确认|实际|已经|确实)(?:已)?(?:省下|免去)了?一趟(?:返工|往返)',
    'plan_a':r'甲(?:方)?方案由[一-龥]{2,6}负责|甲案由[一-龥]{2,6}负责',
    'plan_b':r'乙(?:方)?方案由[一-龥]{2,6}负责|乙案由[一-龥]{2,6}负责',
}
_INTEL_PROOF = {
    'INTEL-001':r'深圳(?:分部)?(?:账目|流水|账单).{0,8}(?:存在异常|异常走账|走账异常)',
    'INTEL-002':r'苏婉青(?:向|给)徐承邺(?:暗中)?汇报(?:了)?(?:主宅)?动向',
    'INTEL-003':r'徐承邺(?:的)?(?:并购|收购)案.{0,8}(?:合规|估值)(?:存在|有)?漏洞',
}


def intel_view(state, items):
    proof = state['mechanics']['host_opportunities']['intel']
    known = set(state['intel']['held']+state['intel']['consumed'])
    rows = []
    for item in items:
        key = item['id']
        if key in proof or key in known:
            rows.append(dict(item,verified=True,source_round=proof.get(key)))
        else:
            rows.append(dict(id=key,min_biz=item['min_biz'],min_su_ab_contacts=item['min_su_ab_contacts'],
                verified=False,name='待核线索 '+key[-3:],effect_summary='请核实原始流水、往来记录或审计报告，确认后再整理。'))
    return rows


def _record_opportunities(state, before, body, room, day, number, facts, notes):
    book = state['mechanics']['host_opportunities']
    host = before['panels']['系统宿主']
    skills = before['mechanics']['host_skills']
    beat_inputs = _split_cluster_inputs(body.get('input'))
    for who in set(room) & set(before['intimate']['present_actors']) & set(save_store.HEROINES):
        row = book[who]
        if row.get('day')!=day:
            row.clear()
            row['day']=day
        if any(b == f'向{who}询问是否方便接着谈刚才中断的话题' for b in beat_inputs) and row.get('retry') and (host['魅力']>=75 or 'social_insight' in skills):
            row['used']=number
        if any(b == f'向{who}询问省下的时间她想独自休息还是一起坐坐' for b in beat_inputs):
            row.pop('saved',None)
        blocked = any(r.get('heroine')==who and (r.get('kind') in ('stop','rupture','passive_cancel') or r.get('result')=='refused') for r in facts)
        for m in body.get('messages',()):
            kind = m.get('kind')
            if kind not in ('dialogue','action','narration') or kind!='narration' and m.get('speaker')!=who:
                continue
            for line in re.split(r'[。！!；;\n]',m['text']):
                if kind=='narration' and (who not in line or any(h in line for h in save_store.HEROINES if h!=who)):
                    continue
                if re.search('别再|不想谈|不愿|拒绝|不要|算了|先别|不谈了',line):
                    blocked=True
                if re.search(r'没|未|不曾|并非|不是|否认|猜|如果|假如|可能|也许|似乎|听说|据说|打算|准备|计划|是否|能否|想象|心想|暗想|[？?吗]|待核|尚无|不确定',line):
                    continue
                if re.search('话题被打断|刚才被打断|刚才中断|一时尴尬|刚才听岔',line) and not row.get('used'):
                    row['retry']=number
                if kind!='dialogue' and not re.search('出示|递给|展示|摊开|志北(?:看见|看到|核实|核对)|当面确认',line):
                    continue
                line = re.sub(r'\s+','',line)
                for key,pattern in _MATERIAL.items():
                    if key in ('axis','template') and not (row.get('label') and row.get('receipt')):
                        continue
                    if key=='saved' and not (row.get('quote') or row.get('receipt')):
                        continue
                    if re.search(pattern,line):
                        row[key]=number
                if kind!='dialogue' and re.search(r'(?:志北|我)(?:当面)?(?:已)?(?:核实|核对|查验)(?:了)?(?:原始流水|往来记录|审计报告|原件)',line):
                    for key,pattern in _INTEL_PROOF.items():
                        if re.search(pattern,line):
                            book['intel'].setdefault(key,number)
        if blocked:
            for k in ('retry','saved'):
                row.pop(k,None)
        if any(row.get(k)==number for k in _MATERIAL):
            notes.append(f'{who} · 本轮可核对材料已记录，可从快捷草稿继续查证')


def _protect_annotation(engine, state, body, room, privacy, events, evidence, day, number, notes):
    people=set(room)-{'徐志北'}
    if len(people)!=1 or privacy!='locked_private' or state['intimate']['privacy']!=privacy or 'stealth_cover' not in state['mechanics']['host_skills']:
        return
    who=next(iter(people))
    if who not in save_store.HEROINES or set(state['intimate']['present_actors'])!={who}:
        return
    row=state['mechanics']['host_opportunities'][who]
    if row.get('day')==day and row.get('cover'):
        return
    if not any(
        m.get('kind') in ('action', 'narration')
        and re.search(r'(?:志北|我)(?:[^\n。！？]{0,8})?(?:已)?(?:收好|藏好|收起|抹掉|掩好|藏起|整理好)(?:了)?(?:[^\n。！？]{0,12})?(?:私密批注|批注|纸条|痕迹|破绽|残留|私密物件|衣领|衣摆)', m['text'])
        and not re.search('未|没|如果|打算|准备|想要|[？?]', m['text'])
        for m in body.get('messages', ())
    ):
        return
    tags=events.get(who,[])
    tag=engine._event_tag('VIGILANCE_03')
    ev_txt = str(evidence.get(who, '') or '')
    if tag in tags and (
        re.fullmatch(r'(?:门外|旁人)?(?:猜测|怀疑|猜想)(?:屋内|有人|她)?(?:藏有|有|写了)?私密批注[。]?', ev_txt)
        or (re.search(r'猜测|猜想|疑心|捕风捉影|无凭据|怀疑屋内|门外起疑', ev_txt) and not re.search(r'目击|撞破|撞见|亲眼|拍到|照片|录音|监控', ev_txt))
    ):
        tags.remove(tag)
        if row.get('day')!=day:
            row.clear()
        row.update(day=day,cover=number)
        notes.append(who+' 独处痕迹/批注已提前收好，免去一次无依据的猜测，目击仍有效')


def _passive_facts(engine, state, body, room, facts, grouped, privacy, interruption, clock):
    """Match one invitation from the pre-turn view and a separate, attributable reply."""
    import interaction_runtime as ir
    intl = state['intimate']
    beat_inputs = _split_cluster_inputs(body.get('input'))
    for who in sorted(set(room) & set(PASSIVE_TARGETS)):
        own = [r for r in facts if r['heroine']==who]
        panel = state['panels'][who]
        lines = [(i,m['kind'],re.sub(r'｛([^｜｝]*)｜[^｝]*｝',r'\1',m['text']).strip(' 。！!'))
                 for i,m in enumerate(body['messages']) if m.get('kind') in ('dialogue','action','narration')
                 and (m.get('speaker')==who or m.get('kind')=='narration' and who in m['text'])]
        def add(kind, i, text, **fields):
            facts.append(dict(order=len(facts),message_index=i,offset=0,evidence=text[:160],kind=kind,
                              heroine=who,initiator=who,target=who,region='',observers=[],occurred=True,result='confirmed',**fields))
        heavy_drunk_pf = engine.is_heavy_drunk(state, who, facts=own, messages=body.get('messages'), cur_sta=panel['体力'])
        blocked = (any(r['kind'] in ('stop','rupture') or r['result']=='refused' for r in own)
                   or heavy_drunk_pf
                   or any(re.search('违约|失约|食言|拒绝|拒收|退回|不愿|不要|不想继续|不接受|不行|不可以|改主意|算了|别再|取消安排|不带了|换人|不同意|先别|不继续|不答应|不再继续',line) for _,_,line in lines)
                   or any(engine._event_tag(k) in grouped[g].get(who,()) for g,keys in
                          [('affection_events',('AFFECTION_01','AFFECTION_02')),('ds_events',('DS_10',)),
                           ('shame_events',('SHAME_09','SHAME_11','SHAME_12','SHAME_13','SHAME_14'))] for k in keys))
        if blocked:
            if state['mechanics']['passive_events'][who]:
                add('passive_cancel',None,'当事人已拒绝或暂停')
            continue
        if interruption:
            continue
        if privacy!='locked_private' or intl.get('privacy')!=privacy or set(room)-{'徐志北'}!={who}:
            if who in intl.get('present_actors',()) and not state['mechanics']['passive_events'][who].get('misunderstanding'):
                for i,kind,text in lines:
                    if kind=='dialogue' and re.fullmatch(r'我(?:刚才)?(?:误会了你|听岔了)[，,]以为你(?:改了|说的是|指的是)?(?:画稿|报价|午餐|约定|传话)',text):
                        add('misunderstood',i,text,topic=text[-2:])
                        break
            continue
        cur_day_pf = int((clock or {}).get('day', 1) or 1) if isinstance(clock, dict) else 1
        prof = ir._compute_tension_from_bundle(engine,state,who,privacy=privacy,cur_day=cur_day_pf)
        try:
            preg_stage_pf = save_store.physiology_status(state, who, '徐志北')
        except Exception:
            phys_pf = ((state.get('physiology') or {}).get(who) or {}) if isinstance(state.get('physiology'), dict) else {}
            preg_stage_pf = str(phys_pf.get('pregnancy_stage') or 'none')
        if bool(panel.get('怀孕')) or preg_stage_pf in ('confirmed', 'observed'):
            hormone_pf = ''
        else:
            try:
                hormone_pf = str((engine.determine_cycle_detail(who, cur_day_pf) or {}).get('hormone_phase') or '')
            except Exception:
                hormone_pf = ''
        plan = engine.relation_options(who,prof,affection=panel['好感'],shame=panel['羞耻'],depravity=panel['堕落'],
            host_charm=state['panels']['系统宿主']['魅力'],host_biz=state['panels']['系统宿主']['商业嗅觉'],
            passive=panel['被动'],energy=panel['体力'],host_energy=body.get('audit',{}).get('reservation',{}).get('quote',{}).get('before',state['panels']['系统宿主']['体力']),privacy=privacy,
            room=room,mind=state['npc_mind'][who],mechanics=state['mechanics'],intimate=intl,
            location=state['presence']['徐志北']['location'],clock=clock,weekday=derive_weekday({},'',clock,state),
            desire=panel.get('欲望', 0),orgasm=panel.get('高潮', 0),pregnancy_stage=preg_stage_pf,hormone_phase=hormone_pf)
        if not plan['can_suggest'] or plan['strained'] or prof['public_mask_active']:
            continue
        chosen = next((o for o in plan['options'] if o['snippet'].strip(' （）()。') in beat_inputs),{})
        option = chosen.get('id')
        topic = (state['mechanics']['passive_events'][who].get('misunderstanding') or {}).get('topic')
        for i,kind,text in lines:
            _ho_excl = re.search(
                r'不交|没交|没有把|没把|不会把|不会交|从未|怎么可能|哪可能|别做梦|没答应|不答应|可没答应|休想|别想|凭什么|凭啥|拒绝|推开|抽回|冷着脸|拦住|反抗|吗|呢|？|\?|如果|要是|上次|以为|听说|假装|逼我|逼她|强迫|威胁|掐着|按住不放|晚宴|菜单|行程|日程|司机|工作|会议|文件|报价|画稿',
                text,
            )
            if kind!='dialogue':
                if not _ho_excl and (
                    (
                        re.search(
                            r'(?:' + who + r'|她|我)(?:[^\n。！？]{0,12})?(?:主动|亲自|轻声|索性|干脆|终于|顺从地|不再抗拒地)?把(?:这次的?|今晚的?|此刻的?)?(?:节奏|主导权|决定权|主动权)交给了?(?:徐志北|志北|你|我)',
                            text,
                        )
                        and not (text.startswith('我') and text.endswith('我'))
                        and (who in text or '她' in text or kind == 'action')
                    )
                    or (
                        (who in text or '她' in text)
                        and re.search(
                            r'(?:不再争执|不再抗拒|退让半步|松开手|垂眸|轻叹)[^\n。！？]{0,12}(?:把(?:节奏|主导权|决定权)交给|交由(?:徐志北|志北|你)来?(?:带|主导|安排))',
                            text,
                        )
                    )
                ):
                    add('hand_over',i,text)
                continue
            if not _ho_excl and re.search(
                r'(?:把(?:这次的?|今晚的?|此刻的?)?(?:节奏|主导权|决定权|主动权)交给你|(?:节奏|主导权|决定权|主动权)[^\n。！？]{0,6}(?:都)?(?:由|归)?你(?:来?(?:带|主导|安排|拿主意))?|(?:这次|今晚|现在)?(?:都)?(?:由)?你来?(?:带着|带节奏|主导)|全交给你(?:带|来|主导))',
                text,
            ):
                add('hand_over',i,text)
            issue = (
                re.fullmatch(r'我(?:刚才)?(?:误会了你|误解了你|听错了|听岔了)[，,](?:还)?以为你(?:把|要|已经|改了|说的是|指的是)?([^。！？?]{2,36})',text)
                or re.search(r'(?:我|刚才)(?:[^\n。！？]{0,6})?(?:误会了你|误解了你|听岔了|错怪了你)[^\n。！？]{0,8}(?:以为|关于)([^。！？?]{2,36})', text)
            )
            if issue and not topic and not re.search('你说过|昨天|如果|上次|没有误会|已经说清|爽约|擅自|骗我|失约|违约|没误会|不是误会|[？?吗]',text):
                topics = [t for t in save_store.RELATION_TOPICS[:-3] if t in issue[1]]
                if len(topics)==1 and not any(r['kind'] in ('touch','peak') for r in own):
                    add('misunderstood',i,text,topic=topics[0])
            if option=='clarify' and topic and (
                re.fullmatch(r'(?:我确认|我明白了[，,]|刚才)?(?:关于)?'+topic+r'(?:这件事)?的?误会(?:已经|已)?(?:说清楚了|澄清了?|解开了)',text)
                or (
                    topic in text
                    and re.search(r'误会(?:已经|已|算是|总算)?(?:说清|澄清|解开|消除)|原来是这样|确实是我误会|我明白了.*误会', text)
                    and not re.search(r'没说清|未澄清|没解开|不信|失约|违约|拒绝|不愿|不想|还是觉得|[？?吗]', text)
                )
            ):
                add('clarified',i,text,topic=topic,event_id=chosen['event_id'])
            if option in ('lv4','lv4_follow'):
                lead = '你' if option=='lv4' else '我'
                if (
                    re.fullmatch(r'(?:好|我同意|可以)[，,](?:这次)?(?:由)?'+lead+r'(?:来)?带(?:节奏)?[，,]举手就停', text)
                    or re.fullmatch(r'(?:好|可以|行|随你|听你的|我愿意)[，,。]?(?:这次|今天|这一拍)?(?:就)?(?:由)?'+lead+r'(?:来)?(?:带(?:着|节奏)?|主导|安排)(?:吧|好了|就是了)?(?:[，,][^。！？?]{1,16})?', text)
                ):
                    add('arranged',i,text,lead='host' if lead=='你' else 'partner')
            if option=='lv4_resume' and (
                re.fullmatch(r'(?:好|可以|我愿意)[，,](?:就)?按(?:来电前|刚才|约好)的(?:配合|节奏|安排)继续',text)
                or (
                    re.search(r'(?:继续|接回|接着刚才|按刚才|照刚才)(?:的?(?:节奏|配合|来))?', text)
                    and re.search(r'好|可以|嗯|行|我愿意|继续吧|接回来', text)
                    and not re.search(r'不继续|不再继续|别继续|算了|停|拒绝|不愿|不行|改天|[？?吗]', text)
                )
            ):
                add('resume_agreed',i,text,event_id=chosen['event_id'])
            _sync_asked = (
                option == 'lv4_sync'
                or (
                    panel['被动'] >= 4
                    and bool(intl.get('scene_active'))
                    and any(re.search(r'一起|同步|同时|共赴', rp) for rp in beat_inputs)
                )
            )
            if _sync_asked and (
                re.fullmatch(r'(?:好|可以|我愿意)[，,](?:我们)?(?:一起|同步)(?:来|节奏|试试)?',text)
                or (
                    re.search(r'(?:一起|同步|同时)(?:来|节奏|吧|试试|到达|去|高潮)?', text)
                    and re.search(r'好|可以|嗯|行|我愿意|听你的', text)
                    and not re.search(r'再想想|考虑|再说|不要|不行|不愿|停|别|算了|拒绝|[？?吗]', text)
                )
            ):
                if not any(r['kind'] in ('peak','touch') and r['message_index']<=i for r in own):
                    add('sync_agreed',i,text)


def _settle_passives(state, facts, number, notes):
    for who,slot in state['mechanics']['passive_events'].items():
        panel = state['panels'][who]
        rows = [r for r in facts if r['heroine']==who and r['occurred']]
        if any(r['kind']=='passive_cancel' for r in rows):
            slot.clear()
            continue
        for r in rows:
            src = dict(round=number,message_index=r['message_index'])
            if r['kind']=='misunderstood' and not slot.get('misunderstanding') and panel['好感']>0:
                panel['好感'] -= 1
                slot['misunderstanding'] = dict(src,topic=r['topic'],loss=1)
                notes.append(f"{who} 对{r['topic']}产生误会，好感 -1")
            if r['kind']=='clarified' and slot.get('misunderstanding') and (panel['被动']>=2 or state['panels']['系统宿主']['魅力']>=85):
                old = slot['misunderstanding']
                if r['event_id']!=f"{who}/{old['round']}/{old['message_index']}" or old['topic']!=r['topic']:
                    continue
                cap = (95 if state['mechanics']['su_affection_85_unlocked'] else 85) if who=='苏婉青' else 100
                gain = max(0,min(old['loss'],cap-panel['好感']))
                panel['好感'] += gain
                del slot['misunderstanding']
                notes.append(f"{who} 确认{r['topic']}误会已澄清，好感 +{gain}（{r['event_id']}）")
            if r['kind']=='arranged' and panel['被动']>=4:
                slot['arrangement'] = dict(src,lead=r['lead'],practiced=False)
                notes.append(who+' 已约好带领方式和暂停手势，实际配合后可在短暂来电后重提')


def _relation_facts(messages, room, building, facts):
    """Keep topic and observer attribution local to an explicit clause in visible prose."""
    names = '|'.join((*save_store.HEROINES, '徐承邺'))
    for index, msg in enumerate(messages):
        kind = msg.get('kind')
        if kind not in ('action', 'dialogue', 'narration'):
            continue
        speaker = msg.get('speaker') if kind != 'narration' else ''
        text = re.sub(r'｛([^｜｝]*)｜[^｝]*｝',r'\1',msg['text'])
        text = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"|\[[^\]]*\]|<[^>]*>', '', text)
        for part in re.finditer(r'[^。；;！？!?\n]+',text):
            clause = part[0].strip()
            tail_punct = text[part.end():part.end() + 3]
            if re.search(r'假如|如果|要是|听说|传闻|转述|想象|猜测|据说|梦见|似乎|也许|以为|可能|打算|准备|计划|想起|昨天|当年|照片|假装|并未|没有|没见|未曾|不曾|尚未|差点|险些|并不|不想(?!忍|再忍)|不愿|说过|声称|要不要',clause):
                continue
            def add(tag, who, topic='', observer=''):
                facts.append(dict(order=len(facts), message_index=index, offset=part.start(), evidence=clause[:160],
                    kind=tag, heroine=who, initiator=observer or who, target=who, region='', topic=topic,
                    observers=[observer] if observer else [], occurred=True, result='confirmed'))
            if kind != 'dialogue':
                _witness_aliases = {
                    '沈知韫': ('沈知韫', '知韫', '母亲', '妈妈', '沈董'),
                    '苏婉青': ('苏婉青', '婉青', '妻子', '大嫂', '少奶奶'),
                    '徐念薇': ('徐念薇', '念薇', '二姐', '小薇', '妹妹'),
                    '徐志北': ('徐志北', '志北', '弟弟', '小叔子', '小叔'),
                }
                _adult_witness_re = re.compile(
                    r'接吻|亲吻|拥吻|偷吻|私会|相拥|抱在一起|拥在一起|递交密件|交换密件|藏起|偷看|'
                    r'衣衫不整|裸露|赤裸|半裸|跨坐|交合|抽插|口交|含住|跪在.{0,6}腿间|潮红|吻痕|红痕|'
                    r'精液|白浊|褪下|褪去|丝袜|裙摆掀起|按在.{0,6}(?:床|桌|墙|沙发)|缠绵|纠缠|喘息|失守|揉捏|爱抚|抚摸'
                )
                _door_entry_hit = bool(re.search(r'推门|推开.{0,4}门|闯进|撞开|拉开.{0,4}门|走进(?:房|屋|室)', clause))
                _door_peek_hit = bool(re.search(r'门缝|透过门缝|虚掩的门|门边', clause))
                watch = re.search(rf'({names})[^。；;！？!?\n]{{0,14}}?(?:亲眼|隔墙|隔着门|在门外|透过门缝|亲耳)?(看见|看到了|瞥见|目睹|撞见|撞破|听见|听到|注意到|答应替|主动替)(.+)', clause)
                if watch and watch[1] in building:
                    observer, verb, detail = watch.groups()
                    if not re.search(r'并非|没|未|不曾|不再|误以为|视频|屏幕|监控|回放|消息|不在|只是|并无',detail):
                        in_room_or_burst = (observer in room) or (_door_entry_hit and observer in building)
                        for target in [*save_store.HEROINES, '徐志北']:
                            if target == observer or (target != '徐志北' and target not in room):
                                continue
                            target_hit = (target in detail) or any(al in detail for al in _witness_aliases.get(target, ()))
                            if not target_hit:
                                continue
                            if verb.startswith('听') and re.search('声音|喘息|私语|低语|说话|动静|耳语|喊|对话',detail):
                                add('heard', target, observer=observer)
                            elif verb in ('瞥见', '注意到') and (observer in room or _door_peek_hit) and re.search(r'吻痕|红痕|精液|衣领|凌乱|潮红|接吻|相拥|贴近', detail):
                                add('heard', target, observer=observer)
                            elif observer in room and verb.endswith('替') and re.search('保密|掩护|隐瞒',detail):
                                add('cover', target, observer=observer)
                            elif in_room_or_burst and verb in ('看见','看到了','目睹','撞见','撞破') and _adult_witness_re.search(detail):
                                add('witness', target, observer=observer)
            if kind == 'dialogue' and speaker in room and speaker in save_store.HEROINES:
                if (not re.search(r'不会替你|绝不保密|不可能瞒着|休想|威胁|逼迫|[？?吗呢]', clause)
                        and re.search(r'不告诉承邺|不会告诉|替你瞒着|帮你瞒着|替你们瞒着|不会说出去|帮你圆场|替你打掩护|守口如瓶|心照不宣|睁一只眼闭一只眼|当做没看见|绝不外泄|彼此保密', clause)):
                    other_h_in_room = [h for h in room if h in save_store.HEROINES and h != speaker]
                    if len(other_h_in_room) == 1:
                        add('cover', other_h_in_room[0], observer=speaker)
                    else:
                        for oh_c in other_h_in_room:
                            if oh_c in clause or oh_c[1:] in clause:
                                add('cover', oh_c, observer=speaker)
            subjects = [h for h in save_store.HEROINES if h in clause]
            who = speaker if kind == 'dialogue' else subjects[0] if len(subjects)==1 else speaker
            if who not in room or who not in save_store.HEROINES or any(h != who for h in subjects):
                continue
            if kind == 'dialogue' and (bool(re.match(r'[！!]*[？?]', tail_punct)) or '？' in clause or '?' in clause or clause.endswith(('吗','么','呢'))):
                continue
            dlg_body = re.sub(r'^(?:徐志北|志北|阿北|小叔|弟弟)[，,、\s]+', '', clause) if kind == 'dialogue' else clause
            if kind == 'dialogue' and not (
                re.match(r'我|请|让|这次|别|给|今天|那件|关于|刚才|谢谢你|可以|愿意|你|现在|把门|锁上门|反锁|门|锁|关门|关灯|今晚|此刻|过来|进来|留下|靠近|来吧|继续|快|由我|换我|亲我|吻我|抱我|抱紧|碰我|要我|想要|随你|都听|不忍|不想忍|忍不住|听我的|闭眼', dlg_body)
                or (who == '苏婉青' and re.match(r'其实|不瞒|实话|说实话|老实说|徐承邺|承邺|他|这|往后|以后', dlg_body))
            ):
                continue
            if kind != 'dialogue' and (not (clause.startswith(who) or (speaker==who and not subjects)) or re.search('转告|看见|听到|提及|说起|提到|回忆|听见', clause)):
                continue
            topics = [x for x in save_store.RELATION_TOPICS if x in clause and x not in ('空间','接触','玩家暂停','约定')]
            if len(topics)>1:
                continue
            topic = topics[0] if topics else '约定'
            if who == '苏婉青' and kind == 'dialogue':
                _su_def_excl = bool(re.search(r'吗|呢|？|\?|如果|要是|假如|怎么可能|哪可能|没答应|不答应|绝不会替你|不会替你|别想|逼我|强迫|威胁', clause))
                if not _su_def_excl and (
                    re.fullmatch('我(?:决定|会|愿意)替你(?:掩护|保密)[，,]不再(?:替|给)徐承邺(?:传话|报告)', clause)
                    or (
                        re.search(r'(?:替|帮|为|向着|站在)(?:你|志北|徐志北)(?:这边|打掩护|掩护|保密|瞒着|隐瞒|圆场|遮掩)', clause)
                        and re.search(r'(?:不再|不会再|再也不|绝不|不给|不替|不向|停止)(?:替|给|向|跟)?(?:徐承邺|承邺|大哥|丈夫|他)(?:传话|报告|汇报|盯梢|通风报信|报信|打探|透露|告状)', clause)
                    )
                ):
                    add('protect', who)
                elif not _su_def_excl and (
                    re.fullmatch('我(?:决定|会)?继续(?:替|给)徐承邺(?:传话|报告)', clause)
                    or (
                        re.search(r'(?:还是会|依然会|照样会|决定继续|会继续|继续)(?:替|给|向)(?:徐承邺|承邺|丈夫|他)(?:传话|报告|汇报|盯梢)', clause)
                        and not re.search(r'不再|不会再|绝不|不替|不给|不向', clause)
                    )
                ):
                    add('report', who)
            if re.search('不会失约|没失约|没有食言|没食言|并非|不算失约|并没|未失约|不必给我|不需要独处',clause):
                continue
            if re.search('我失约|我食言|我失信|我爽约|我没守约|我擅自|担心|恐怕|你会|你可能|你要是|你怕|以免|万一|上次你说',clause) or (kind!='dialogue' and re.match(who+r'(?:又|再次)?(?:失约|食言|失信|爽约)',clause)):
                continue
            if re.search('我想一个人待|给我一点空间|让我静一静|今天别来打扰|我需要独处|'+who+'(?:表示|说)?需要独处',clause):
                add('rupture',who,'空间')
            elif re.search('(?:你|徐志北|志北).{0,14}(?:失约|失信|爽约|食言|没守约|擅自翻看)|别再提|不再替(?:你|志北|徐志北)传话|拒绝.*传话',clause):
                add('rupture',who,topic)
            else:
                if not re.search('别|拒绝|没|不|未|希望|将来|以后会|会不会|下次再|醉|被迫|勉强|无意识|反射|吓|害怕|被要求',clause):
                    if re.search('谢谢你给我留了空间|确认.*给她留了空间|我休息好了.*可以聊|按她要求.*独处后主动回来|已经静好了|缓过来了|可以说话了|可以谈了|不用避着我了',clause):
                        add('repair',who,'空间')
                    elif kind=='dialogue' and re.search('(?:可以|愿意|想|能)(?:重新|再)?(?:牵手|接触|碰我的手|碰我|靠近些|靠过来)', clause):
                        add('repair',who,'接触')
                    elif (topics or '约定' in clause) and re.search('确认.*(?:履约|如约|兑现|误会已澄清|已澄清|守约|按约|说清了)|谢谢你.*(?:如约|守约|按约)|误会解开了|误会已经澄清|我收到了你按约',clause):
                        add('repair',who,topic)
                    elif kind != 'dialogue' and topics and re.search(r'(?:和|与|同)(?:徐志北|我|你).{0,6}(?:一起|共同|核完|核对完|完成|吃完|商定)',clause) and re.search('完|敲定|确认了|办妥|商定了',clause):
                        add('shared',who,topic)
                if (
                    kind == 'dialogue'
                    and not re.search(
                        r'拒绝|不敢|不是|才不|哪有|绝不|不会|休想|不想(?:吻|亲|碰|要|继续|做|来)|不愿|不要(?:碰|吻|亲|继续|这样|过来|靠近|进来|抱|留)|'
                        r'别(?:碰|吻|亲|过来|靠近|这样|进来|抱|留|要|听|再[碰摸吻按])|停止|停下|住手|放开|滚|被迫|勉强|醉|害怕|被要求|'
                        r'无意识|反射|以后会|将来|希望|下次再|明天再|改天|开玩笑|骗你|如果|要是|假如|倘若|怎么可能|哪可能|难道',
                        dlg_body,
                    )
                    and (
                        re.fullmatch(r'(?:我想吻你|让我来吻你|请吻我|这次让我来带|我想试试换个节奏|我来引导你)(?:吧|啊)?', dlg_body)
                        or re.search(
                            r'(?:我想|我要|让我|请|现在就|过来|快|继续).{0,8}(?:吻你|吻我|亲我|碰我|抱我|要我|占有我|更深|做吧)'
                            r'|(?:门(?:已经)?(?:锁|反锁)好了|把门(?:反锁|锁上)|锁上门|关灯吧?).{0,12}(?:碰我|吻我|要我|过来|进来|留下来|别走|抱我|亲我)'
                            r'|(?:这次|今晚|现在)?(?:让我来带|我来带|我来引导你|我想试试换个节奏|(?:由我来|换我来)(?:带|主导|主动|吻|亲|碰|上|坐|侍奉)|这次听我的.{0,6}(?:吻|亲|碰|抱|来|做|别动|闭眼)|别停|别松开|别克制了|我不想忍了|不想再忍了|(?:对|看着)你.{0,6}忍不住了|(?:实在)?忍不住了.{0,8}(?:吻|亲|碰|抱|要|想你|想要你))'
                            r'|(?:(?:今晚|今夜|别走了[，,]?)?留下来陪我|今晚留下来|过来吻我|过来抱我|抱紧我|吻我吧|亲我吧|碰我吧|想要你|(?:你|快)?进来吧.{0,6}(?:把门|锁上|反锁|抱我|吻我|碰我))'
                            r'|我要你(?:现在|今晚|此刻|留下来|碰我|吻我|抱我)',
                            dlg_body,
                        )
                    )
                ):
                    add('request', who)
            if who == '苏婉青' and not re.search(
                r'拒绝|不会把|才不会|不想(?:说|告诉|交|托付|坦白)|不愿(?:说|告诉|交|托付|坦白)|不肯|别想|没打算|未曾(?:坦白|托付|交)|并未(?:坦白|托付|交)|并非|醉|被迫|勉强|无意识|反射|吓|害怕|被要求|以后会|将来|希望|下次再',
                clause,
            ):
                if (
                    (re.search(r'坦白|承认|说清了|我一直|我曾|其实|不瞒你|实话|说实话|老实说', clause)
                     and re.search(r'替.*(?:承邺|大房|他).*(?:传话|留意|监视|报告|打听)|眼线|(?:承邺|他)让我.*(?:留意|盯着|打听|传话)|(?:承邺|他).*(?:没把我当|只当|利用|冷落|算计)', clause))
                    or re.search(r'(?:承邺|他)让我(?:在主宅|回来)?(?:留意|盯着|打听|套话|传话)', clause)
                ):
                    add('disclose',who)
                if (
                    (kind == 'dialogue' and (
                        re.fullmatch('我愿意把(?:这件私事|我的秘密)交给你(?:了)?|我(?:愿意)?信任你[，,](?:这件私事|我的秘密)交给你(?:了)?', clause)
                        or (re.search(r'(?:这件)?(?:私事|秘密|底细|退路|难处|实话|心思|真话|心里话|委屈|账|日记|东西|这屋里|这些事)', clause)
                            and re.search(r'交给你|托付给你|告诉你|只跟你说|全告诉你|说给你听|只敢说给你|留给你|给你看', clause))
                    ))
                    or (kind != 'dialogue' and re.search(r'苏婉青(?:当面|明确|主动)?把(?:这件)?(?:私事|自己的秘密|秘密|底细|退路)(?:交给|托付给|和盘托出|告诉)了?(?:徐志北|志北|你)', clause))
                ):
                    add('trust',who)
        # 跨相邻句聚合识别苏婉青自然两句式坦白/托付（避免因句号断句漏判 AFFECTION_08/09）
        if '苏婉青' in room and (kind == 'dialogue' and speaker == '苏婉青'):
            _su_sents = [
                (m_s.start(), m_s[0].strip(), text[m_s.end():m_s.end() + 2])
                for m_s in re.finditer(r'[^。；;！？!?\n]+', text)
                if m_s[0].strip()
            ]
            _su_neg_pair_re = re.compile(
                r'拒绝|不会把|才不会|不想(?:说|告诉|交|托付|坦白)|不愿(?:说|告诉|交|托付|坦白)|不肯|别想|没打算|'
                r'未曾(?:坦白|托付|交)|并未(?:坦白|托付|交)|并非|醉|被迫|勉强|无意识|反射|吓|害怕|被要求|'
                r'以后会|将来|希望|下次再|假如|如果|要是|听说|转述|想象|[？?]'
            )
            _su_has_disclose = any(r['kind'] == 'disclose' and r['heroine'] == '苏婉青' and r['message_index'] == index for r in facts)
            _su_has_trust = any(r['kind'] == 'trust' and r['heroine'] == '苏婉青' and r['message_index'] == index for r in facts)
            for _si in range(len(_su_sents) - 1):
                _o1, _s1, _p1 = _su_sents[_si]
                _, _s2, _p2 = _su_sents[_si + 1]
                if ('？' in _p1 or '?' in _p1 or '？' in _p2 or '?' in _p2
                        or _s1.endswith(('吗', '么', '呢')) or _s2.endswith(('吗', '么', '呢'))):
                    continue
                _pair = f'{_s1}，{_s2}'
                if _su_neg_pair_re.search(_pair):
                    continue
                if (not _su_has_disclose
                        and re.search(r'坦白|承认|说清了|我一直|我曾|其实|不瞒你|实话|说实话|老实说|瞒了你', _pair)
                        and re.search(r'替.*(?:承邺|大房|他).*(?:传话|留意|监视|报告|打听)|眼线|(?:承邺|他)让我.*(?:留意|盯着|打听|传话)|(?:承邺|他).*(?:没把我当|只当|利用|冷落|算计)', _pair)):
                    facts.append(dict(order=len(facts), message_index=index, offset=_o1, evidence=_pair[:160],
                        kind='disclose', heroine='苏婉青', initiator='苏婉青', target='苏婉青', region='', topic='',
                        observers=[], occurred=True, result='confirmed'))
                    _su_has_disclose = True
                if (not _su_has_trust
                        and re.search(r'(?:这件)?(?:私事|秘密|底细|退路|难处|实话|心思|真话|心里话|委屈|账|日记|东西|这屋里|这些事)', _pair)
                        and re.search(r'交给你|托付给你|告诉你|只跟你说|全告诉你|说给你听|只敢说给你|留给你|给你看', _pair)):
                    facts.append(dict(order=len(facts), message_index=index, offset=_o1, evidence=_pair[:160],
                        kind='trust', heroine='苏婉青', initiator='苏婉青', target='苏婉青', region='', topic='',
                        observers=[], occurred=True, result='confirmed'))
                    _su_has_trust = True


_PLAYER_CONTACT_REPAIR_RE = re.compile(
    r'停手|退开|退后半步|退了一步|松开手?|放开手?|收回手|撤回手|道歉|对不起|抱歉|是我(?:越界|孟浪|失礼|急了|唐突)|不碰你|不再碰|不强求|冷静一下|克制住'
)
_PLAYER_REPAIR_NEG_RE = re.compile(
    r'(?:没|未|不曾|不会|不想|别|不要|假装|并非|假如|如果|要是|能否|是否).{0,6}(?:停手|退开|松开|放开|收回|道歉|抱歉)|[？?]'
)


def _player_contact_repair_facts(player_input, messages, room, facts, state):
    """当存在「接触」悬案且本轮无新触碰/新叫停时，玩家明确停手/退开/致歉可产出 repair('接触') 事实。"""
    people = [h for h in room if h in save_store.HEROINES]
    if not people:
        return
    in_txt = str(player_input or '').strip()
    protag_clauses = []
    if in_txt:
        protag_clauses.append((None, in_txt))
    for idx, msg in enumerate(messages or ()):
        if not isinstance(msg, dict):
            continue
        k = msg.get('kind')
        spk = msg.get('speaker')
        if k in ('action', 'dialogue') and spk == '徐志北':
            txt = str(msg.get('text') or '')
        elif k == 'narration':
            txt = str(msg.get('text') or '')
        else:
            continue
        for seg in re.split(r'[。；;！!\n]+', txt):
            seg = seg.strip()
            if seg:
                protag_clauses.append((idx, seg))
    if not protag_clauses:
        return
    for who in people:
        pending = ((state.get('npc_mind') or {}).get(who) or {}).get('relations', {}).get('pending', {})
        if '接触' not in pending:
            continue
        own = [r for r in facts if r.get('heroine') == who and r.get('occurred') is not False]
        if any(r.get('kind') == 'repair' and r.get('topic') == '接触' for r in own):
            continue
        if any(r.get('kind') in ('touch', 'stop', 'rupture') for r in own):
            continue
        matched_ev = None
        matched_idx = None
        for idx, clause in protag_clauses:
            if len(people) > 1 and who not in clause and any(other in clause for other in people if other != who):
                continue
            if _PLAYER_REPAIR_NEG_RE.search(clause):
                continue
            if _PLAYER_CONTACT_REPAIR_RE.search(clause):
                matched_ev = clause[:160]
                matched_idx = idx
                break
        if matched_ev:
            facts.append(dict(
                order=len(facts), message_index=matched_idx, offset=0, evidence=matched_ev,
                kind='repair', heroine=who, initiator='徐志北', target=who, region='',
                topic='接触', observers=[], occurred=True, result='confirmed',
            ))


def _player_pause_facts(player_input, room, facts, state):
    """Only a new player proposal can lift the player's own pause, never the other person's."""
    text = str(player_input or '').strip(' （()）。！!')
    people = [h for h in room if h in save_store.HEROINES]
    named = [h for h in people if h in text]
    for who in people:
        own = [r for r in facts if r['heroine']==who]
        if who in named or (not named and (len(people)==1 or state['intimate'].get('scene_active'))):
            for row in own:
                if row['kind']=='stop' and row['message_index'] is None:
                    row['player_pause'] = True
        pending = state['npc_mind'][who].get('relations',{}).get('pending',{})
        space_at = min((r['message_index'] for r in own if r['kind']=='rupture' and r['topic']=='空间'),default=None)
        # 「接触」是关系层摩擦：仍由 _gate_relations 锁主动回馈，但不再把 touch/peak/sense 证据判死
        paused = bool({'玩家暂停','空间'}.intersection(pending))
        if not paused and space_at is None:
            continue
        if ('玩家暂停' in pending and (len(people)==1 or named==[who])
                and re.fullmatch(r'(?:我)?(?:向'+who+r'提议|想|愿意|提议)?(?:重新|恢复|继续)(?:和'+who+r')?(?:牵手|接触|亲吻|拥抱)',text)):
            facts.append(dict(order=len(facts),message_index=None,offset=0,evidence=text,kind='resume_offer',
                              heroine=who,initiator='徐志北',target=who,region='',observers=[],occurred=True,result='confirmed'))
        # A new proposal takes effect on the next beat. Current boundaries still apply.
        for row in own:
            if row['kind'] in ('touch','peak','sense') and (paused or row['message_index'] >= space_at):
                row.update(result='blocked',occurred=False)


def _is_hard_stop(row) -> bool:
    return bool(
        isinstance(row, dict)
        and row.get('kind') == 'stop'
        and not row.get('soft_coy_stop')
        and not row.get('superseded_by_beat')
    )


def _is_terminating_stop(row) -> bool:
    return bool(_is_hard_stop(row) and not row.get('resisted_ongoing'))


def _boundary_stop_rows(facts, target, *, terminating_only=False):
    """她本人明确叫停（boundary）且非玩家暂停、非软求饶且未被后续和解拍覆写的 stop 事实。"""
    chk = _is_terminating_stop if terminating_only else _is_hard_stop
    return [r for r in facts
            if chk(r) and r.get('heroine') == target and r.get('boundary')
            and r.get('initiator') == target and not r.get('player_pause')]


def _locate_quote_msg_index(messages, quote):
    """Locate the earliest visible message index matching `quote` for temporal stop ordering."""
    if not messages or not quote:
        return None
    q = str(quote).strip()
    if not q:
        return None
    q_norm = re.sub(r'\s+', '', re.sub(r'｛([^｜｝]*)｜[^｝]*｝', r'\1', q))
    probe = q_norm[:24] if len(q_norm) > 24 else q_norm
    for idx, m in enumerate(messages):
        if not isinstance(m, dict) or m.get('kind') not in ('action', 'narration', 'dialogue', 'thought'):
            continue
        raw = str(m.get('text') or '')
        if q in raw:
            return idx
        norm = re.sub(r'\s+', '', re.sub(r'｛([^｜｝]*)｜[^｝]*｝', r'\1', raw))
        if q_norm and (q_norm in norm or (len(probe) >= 8 and probe in norm)):
            return idx
    return None


def _stop_before(facts, target, msg_idx=None, *, boundary_only=False, terminating_only=False):
    """Return stop rows for `target` that occurred at or before `msg_idx` (conservative when `msg_idx` is None)."""
    chk = _is_terminating_stop if terminating_only else _is_hard_stop
    rows = _boundary_stop_rows(facts, target, terminating_only=terminating_only) if boundary_only else [
        r for r in facts if chk(r) and r.get('heroine') == target
    ]
    if msg_idx is None:
        return rows
    out = []
    for r in rows:
        s_idx = r.get('message_index')
        if s_idx is None or int(s_idx) <= int(msg_idx):
            out.append(r)
    return out


_CORROBORATE_REACT_RE = re.compile(
    r'喘息|轻喘|低喘|娇喘|呼吸.{0,6}(?:乱|促|重|沉|滞|急|软|紧|紊乱)|气息.{0,6}(?:乱|促|软|颤|紧)|'
    r'发软|腿软|脚软|软得|发虚|轻颤|微颤|发颤|一颤|剧颤|骤颤|猛颤|战栗|哆嗦|痉挛|抽搐|潮红|泛红|绯红|羞红|红透|滚烫|发烫|'
    r'脸热|耳热|脸红|过电|酥麻|发酸|发麻|酸麻|起伏|夹紧|并拢|蜷紧|咬唇|咬紧|软声|低哑|失声|撑不住|受不住|心跳|热意|热潮|烧进|燥热|失力|力气.{0,4}(?:散|抽空|卸)|'
    r'湿润|水意|湿滑|淫水|爱液|花液|蜜液|泪珠|泪水|失守|迷离|春情'
)
_CORROBORATE_NEG_REACT_RE = re.compile(
    r'(?:并未|没有|没|不曾|毫不)(?:动容|反应|脸红|泛红|发颤|发软|喘息|乱|失态)|'
    r'神色如常|神色平静|毫无波澜|面不改色|心跳平稳|呼吸平稳'
)


def _active_initiative(row, target):
    if row['initiator'] != target or not row['occurred'] or row['result'] != 'confirmed':
        return False
    if row['kind'] == 'request':
        return True
    if row['kind'] != 'touch':
        return False
    if not row.get('eligible') and row.get('stim') != 'reciprocal':
        return False
    ev = str(row.get('evidence') or '')
    if re.search(r'被迫|勉强|害怕|无意识|醉|反射|下意识|挣扎|推开|阻止|拒绝|制止|拦住|被要求|避开|挣脱|不许|扶稳|搀扶|支撑|站稳|把脉|包扎|失足|没站稳|跌进|撞进|险些|差点', ev):
        return False
    return bool(
        row.get('stim') == 'reciprocal'
        or re.search(r'主动|率先|反过来|牵起|引着|自己伸手|踮脚|俯身|仰头|跨坐|反手|拽着|勾住|捧住|拉过|迎上|吻住|吻上|亲吻|坐进|解开|褪下|脱下|拉下|滑下|贴进|扑进|环住|锁上门|反锁|落锁', ev)
    )


_COY_SOFT_CUE_RE = re.compile(
    r'耳尖(?:泛|发|染)?红|耳根(?:发|泛)?(?:烫|红)|耳廓(?:泛|发)?红|脸颊(?:泛|发)?红|泛起(?:薄|微)?红|'
    r'呼吸(?:发软|微乱|一滞|发紧|渐促|变软)|气息(?:微乱|发软|发颤)|心跳(?:漏拍|微乱|一乱)|'
    r'没(?:有)?(?:真)?推开|终究没(?:推开|躲开|抽回)|没(?:有)?躲开|没(?:有)?抽回|'
    r'指尖(?:轻|微)颤|指尖(?:微)?蜷|睫毛(?:轻|微)颤|身子(?:微|发)软|肩背(?:微|发)颤|半推半就|'
    r'移开视线|别过脸|垂下眼帘|避开目光|'
    r'口是心非|嘴上(?:说着|嗔|提醒|推拒)[^。！？\n]{0,16}(?:却没|却没有|却仍|却放软|尾音发软)|'
    r'尾音发软|压低嗓音|软声|轻哼|抿(?:紧|了抿)(?:下)?唇'
)
_COY_HARD_REJECT_RE = re.compile(
    r'一把推开|狠狠甩开|冷声喝止|厉声|拂袖而去|摔门|怒不可遏|恶心|滚出去|滚开|绝不可能|别碰我'
)


def _has_coy_soft_prose_cue(messages, target):
    """检查正文是否存在该女主在试探语境下内隐动摇/泛红/未真推开的可见信号（排除否定与冷拒）。"""
    for m in messages or ():
        if not isinstance(m, dict) or m.get('kind') not in ('action', 'dialogue', 'narration'):
            continue
        spk = str(m.get('speaker') or '')
        txt = re.sub(r'｛([^｜｝]*)｜([^｝]*)｝', r'\1 \2', str(m.get('text') or ''))
        if m.get('kind') == 'narration' and target not in txt:
            continue
        if m.get('kind') in ('action', 'dialogue') and spk != target and target not in txt:
            continue
        if _COY_HARD_REJECT_RE.search(txt):
            return False
        if _COY_SOFT_CUE_RE.search(txt):
            return True
    return False


def _gate_relations(engine, grouped, facts, state, category, intimate, notes, *, messages=None, coy_eligible_out=None):
    """Block contradictory or premature milestones before any secondary effects."""
    mech = state['mechanics']
    initiated = []
    coy_tag = engine._event_tag('AFFECTION_12')
    for name in save_store.HEROINES:
        own = [x for x in facts if x['heroine']==name]
        panel = state['panels'][name]
        unresolved = (state['npc_mind'][name].get('relations') or {}).get('pending', {})
        aff = grouped['affection_events'].get(name, [])
        dep = grouped['depravity_events'].get(name, [])
        rejected = bool(_boundary_stop_rows(own, name)) or any(engine._event_tag(t) in aff for t in ('AFFECTION_01','AFFECTION_02'))
        heavy_drunk_gr = engine.is_heavy_drunk(state, name, own, messages)
        tipsy_any_gr = (state['intimate']['tipsy_turns'].get(name,0) > 0) or any(x['kind']=='drink' for x in own)
        blocked = (rejected or {'空间','接触','玩家暂停'}.intersection(unresolved)
                   or any(r['kind']=='rupture' and r['topic']=='空间' for r in own) or panel['体力'] <= 15 or heavy_drunk_gr
                   or engine._event_tag('DS_10') in grouped['ds_events'].get(name,[])
                   or any(engine._event_tag(t) in grouped['shame_events'].get(name,[]) for t in ('SHAME_09','SHAME_11','SHAME_12','SHAME_13','SHAME_14')))
        if not blocked and any(_active_initiative(row,name) for row in own):
            initiated.append(name)
        coy_ok = (not blocked) and (
            name in initiated
            or (
                coy_tag in aff
                and _has_coy_soft_prose_cue(messages, name)
            )
        )
        if coy_ok and isinstance(coy_eligible_out, set):
            coy_eligible_out.add(name)
        cap = mech['depravity_unlocked_caps'][name]
        normal = sum(engine._event_param(f'DEPRAVITY_{n:02d}', 'base_delta_01') for n in (1,2,3,7,8,9,10)
                     if engine._event_tag(f'DEPRAVITY_{n:02d}') in dep)
        priv_gr = str(((state.get('intimate') or {}).get('privacy')) or 'open_public')
        dep_mode_ok = (category == 'C') or intimate or (category == 'B' and priv_gr == 'locked_private')
        dep08_tag = engine._event_tag('DEPRAVITY_08')
        for no, threshold in enumerate((30,60,90),4):
            eid = f'DEPRAVITY_{no:02d}'
            tag = engine._event_tag(eid)
            if tag not in dep:
                continue
            if name not in initiated or heavy_drunk_gr or threshold != cap or not dep_mode_ok:
                dep.remove(tag)
                notes.append(dict(scope='depravity',target=name,level='info',text=f'{name} 本拍未满足当前阶梯的清醒主动突破条件'))
            elif panel['堕落'] + normal + engine._event_param(eid, 'base_delta_01') < cap:
                dep.remove(tag)
                if (category == 'C' or intimate) and dep08_tag and dep08_tag not in dep:
                    dep.append(dep08_tag)
                    notes.append(dict(
                        scope='depravity', target=name, level='info',
                        text=f'{name} 本拍已现清醒主动越界，但距 {cap} 阶梯锁尚有距离：已折算为「{dep08_tag}」渐进推进（暂不提前解封上限）',
                    ))
                else:
                    notes.append(dict(
                        scope='depravity', target=name, level='info',
                        text=f'{name} 本拍已现清醒主动越界，但距 {cap} 阶梯锁尚有距离且未进入亲密/C档，暂不提前解封上限',
                    ))
        if not coy_ok and coy_tag in aff:
            aff[:] = [tag for tag in aff if tag != coy_tag]
            notes.append(dict(
                scope='affection', target=name, level='info',
                text=f'{name} 未满足欲拒还迎语境或存在防线/边界冲突，已跳过「{coy_tag}」',
            ))
        su_unlock_tags = (engine._event_tag('AFFECTION_08'), engine._event_tag('AFFECTION_09'))
        if (rejected or heavy_drunk_gr) and any(t in aff for t in su_unlock_tags):
            aff[:] = [tag for tag in aff if tag not in su_unlock_tags]
            notes.append(dict(
                scope='affection', target=name, level='info',
                text=f'{name} 处于重度醉意或显性拒斥状态，暂不触发苏婉青背德好感天花板解锁',
            ))
        for group in ('affection_events','depravity_events'):
            if not grouped[group].get(name):
                grouped[group].pop(name,None)
    return initiated


def _derive_boundary_events(engine, grouped, facts, notes):
    """v2：她明确叫停后仍有被事实层拦下的触摸 → 由硬事实补记 阻止侵犯_成功，模型已给时不重复。"""
    tag = engine._event_tag('AFFECTION_01')
    aff02 = engine._event_tag('AFFECTION_02')
    for name in save_store.HEROINES:
        stops = _boundary_stop_rows(facts, name)
        stop_pos = [(r['message_index'], r.get('offset') or 0) for r in stops
                    if isinstance(r.get('message_index'), int)]
        if not stop_pos:
            continue
        blocked_after = [r for r in facts
                         if r.get('heroine') == name and r.get('kind') == 'touch'
                         and r.get('result') == 'blocked' and isinstance(r.get('message_index'), int)
                         and any((r['message_index'], r.get('offset') or 0) > pos for pos in stop_pos)]
        if not blocked_after:
            continue
        aff = grouped['affection_events'].setdefault(name, [])
        if tag in aff or aff02 in aff:
            continue
        aff.append(tag)
        notes.append(dict(scope='evidence', target=name, level='warn',
                          text=f'{name} 本轮存在明确叫停且其后有被拦下的接触：由事实补记「{tag}」'))


def _tag_budget_trim(target, tags, notes, limit=2):
    """v2 · P1（§5.6）：每 group 每 target 至多 limit 个标签，超出截断并记 info note。"""
    if len(tags) <= limit:
        return list(tags)
    dropped = tags[limit:]
    notes.append(dict(scope='evidence', target=target, level='info',
                      text=f'{target} 标签预算（每组合每轮至多 {limit} 个）：已忽略「{"、".join(dropped)}」'))
    return list(tags[:limit])


def _ds_tag_budget_trim(engine, target, tags, notes, *, axis_limit=2, total_limit=4, desire_limit=None):
    """ds_events 三正交子轴优先级分桶预算：高潮轴优先实泄/自慰并互斥最高累积档；欲望轴优先临界突破与物理刺激。"""
    ds04 = engine._event_tag('DS_04')
    ds05 = engine._event_tag('DS_05')
    ds06 = engine._event_tag('DS_06')
    ds07 = engine._event_tag('DS_07')
    ds10 = engine._event_tag('DS_10')
    ds12 = engine._event_tag('DS_12')
    ds14 = engine._event_tag('DS_14')
    ds15 = engine._event_tag('DS_15')
    ds16 = engine._event_tag('DS_16')
    ds17 = engine._event_tag('DS_17')
    ds18 = engine._event_tag('DS_18')
    desire_axis = {engine._event_tag(f'DS_{n:02d}') for n in range(1, 8)}
    orgasm_axis = {ds14, ds15, ds16, ds17, ds18}
    stamina_axis = {engine._event_tag(f'DS_{n:02d}') for n in (8, 9, 10, 12, 13)}

    org_accum_order = (ds14, ds15, ds16)
    strongest_org_accum = next((t for t in reversed(org_accum_order) if t in tags), None)
    deduped = []
    redundant_org_dropped = []
    for t in tags:
        if t in org_accum_order and t != strongest_org_accum:
            redundant_org_dropped.append(t)
            continue
        if t not in deduped:
            deduped.append(t)

    def _ds_prio(t):
        if t in (ds17, ds18):
            return 0
        if t in (ds06, ds07):
            return 1
        if t == ds16:
            return 2
        if t == ds04:
            return 3
        if t in (ds15, ds14):
            return 4
        if t in (ds10, ds12):
            return 5
        if t in desire_axis and t != ds05:
            return 6
        if t in stamina_axis:
            return 7
        return 8

    ordered = sorted(deduped, key=_ds_prio)
    eff_des_lim = axis_limit if desire_limit is None else max(axis_limit, int(desire_limit))
    axis_caps = {'desire': eff_des_lim, 'orgasm': axis_limit, 'stamina': axis_limit, 'other': axis_limit}
    counts = {'desire': 0, 'orgasm': 0, 'stamina': 0, 'other': 0}
    kept_set = set()
    dropped = list(redundant_org_dropped)
    for t in ordered:
        if t in desire_axis:
            ax = 'desire'
        elif t in orgasm_axis:
            ax = 'orgasm'
        elif t in stamina_axis:
            ax = 'stamina'
        else:
            ax = 'other'
        if len(kept_set) < total_limit and counts[ax] < axis_caps[ax]:
            kept_set.add(t)
            counts[ax] += 1
        else:
            dropped.append(t)
    kept = [t for t in deduped if t in kept_set]
    if dropped:
        notes.append(dict(scope='evidence', target=target, level='info',
                          text=f'{target} 生理/欲望分轴预算（每子轴至多 {axis_limit}、合计至多 {total_limit}）：已忽略「{"、".join(dropped)}」'))
    return kept


def _weaken_b_grade_c(engine, admitted, ev_grades, target, notes):
    """v2 · P1-5：仅靠引用句兜底命中（B 级）的 C烈度 降一档并记 warn note；最低档 C烈度_轻度 保留不归零。"""
    c_order = [engine._event_tag('SHAME_01'), engine._event_tag('SHAME_02'),
               engine._event_tag('SHAME_03'), engine._event_tag('SHAME_04')]
    fixed = []
    for t in admitted:
        if ev_grades.get(t) == 'B' and t in c_order:
            idx = c_order.index(t)
            if idx > 0:
                fixed.append(c_order[idx - 1])
                notes.append(dict(scope='evidence', target=target, level='warn',
                                  text=f'{target} 「{t}」仅靠引用句兜底命中，证据偏弱：按降一档结算'))
            else:
                fixed.append(t)
                notes.append(dict(scope='evidence', target=target, level='info',
                                  text=f'{target} 「{t}」经正文引用句复核，保留最低档结算'))
            continue
        fixed.append(t)
    return list(dict.fromkeys(fixed))


def _cap_turn_tags(engine, grouped, admit_grades, notes, limit=8):
    """同一女主每回合原始标签上限控制：里程碑及其配套破锁堕落标签豁免优先，其余按 Grade A > Grade B 且四组轮转保底，避免 ds_events 垫底牺牲。"""
    groups = ('shame_events', 'affection_events', 'depravity_events', 'ds_events')
    dep_unlock_tags = {engine._event_tag(f'DEPRAVITY_{n:02d}') for n in (4, 5, 6)}
    milestone_keys = {
        ('depravity_events', t) for t in dep_unlock_tags
    } | {
        ('shame_events', engine._event_tag(eid)) for eid in ('SHAME_05', 'SHAME_06', 'SHAME_07')
    } | {
        ('ds_events', engine._event_tag('DS_17')),
        ('affection_events', engine._event_tag('AFFECTION_08')),
        ('affection_events', engine._event_tag('AFFECTION_09')),
    }
    for name in save_store.HEROINES:
        entries = []
        for g_idx, g in enumerate(groups):
            for s_idx, t in enumerate((grouped.get(g) or {}).get(name) or []):
                entries.append((g, t, g_idx, s_idx))
        if len(entries) <= limit:
            continue
        has_dep_unlock = any(g == 'depravity_events' and t in dep_unlock_tags for g, t, _, _ in entries)
        def _is_protected(entry):
            g_e, t_e = entry[0], entry[1]
            return (g_e, t_e) in milestone_keys or (has_dep_unlock and g_e == 'depravity_events')
        protected_count = sum(1 for e in entries if _is_protected(e))
        eff_limit = max(limit, protected_count)
        if len(entries) <= eff_limit:
            continue
        order = sorted(
            range(len(entries)),
            key=lambda i: (
                -1 if _is_protected(entries[i])
                else (0 if admit_grades.get((entries[i][0], name, entries[i][1])) == 'A' else 1),
                entries[i][3],
                entries[i][2],
                i,
            ),
        )
        keep = {(entries[i][0], entries[i][1]) for i in order[:eff_limit]}
        dropped = []
        for g, t, _, _ in entries:
            if (g, t) in keep:
                continue
            bucket = (grouped.get(g) or {}).get(name)
            if bucket is not None and t in bucket:
                bucket.remove(t)
                dropped.append(t)
                if not bucket:
                    grouped[g].pop(name, None)
        if dropped:
            notes.append(dict(scope='evidence', target=name, level='info',
                              text=f'{name} 标签预算（每女主每回合至多 {limit} 个）：已忽略「{"、".join(dropped)}」'))


def _blocked_attempt_rank(facts, name):
    """叫停之后被事实层拦下的最强接触企图 rank（1–4）；无则 0。"""
    stops = _boundary_stop_rows(facts, name)
    pos = [(r['message_index'], r.get('offset') or 0) for r in stops if isinstance(r.get('message_index'), int)]
    if not pos:
        return 0
    ranks = [int(r.get('rank') or 0) for r in facts
             if r.get('heroine') == name and r.get('kind') == 'touch' and r.get('result') == 'blocked'
             and isinstance(r.get('message_index'), int)
             and any((r['message_index'], r.get('offset') or 0) > p for p in pos)]
    return max(ranks) if ranks else 0


def _consent_claim_ok(messages, name, evidence):
    """副模型补报的「明确应允」必须有她本人台词原话作证（所引目标分句非反问/假设）；对不上就丢弃。"""
    ev = str(evidence or '').strip()
    if len(ev) < 2 or '？' in ev or '?' in ev:
        return False
    if ev.rstrip('。！!…').endswith(('吗', '么', '呢')):
        return False
    for m in messages or ():
        if not isinstance(m, dict) or m.get('kind') != 'dialogue' or m.get('speaker') != name:
            continue
        text = str(m.get('text') or '')
        surface = re.sub(r'｛([^｜｝]*)｜[^｝]*｝', r'\1', text)
        hay = surface if ev in surface else (text if ev in text else '')
        if not hay:
            continue
        # 仅核验包含 ev 的目标句段（按句号/问号/感叹号/分号/换行分句），避免前句无关问号误杀后句明确应允
        matched_clean_sent = False
        for sm in re.finditer(r'[^。；;！!？?\n]+([。；;！!？?\n]*)', hay):
            sent_full = sm.group(0)
            sent_tail = sm.group(1) or ''
            sent_body = sent_full[:len(sent_full) - len(sent_tail)].strip()
            if ev in sent_full or ev in sent_body:
                if '？' in sent_full or '?' in sent_full:
                    continue
                if sent_body.rstrip('…').endswith(('吗', '么', '呢')):
                    continue
                matched_clean_sent = True
                break
        if matched_clean_sent:
            return True
    return False


def _derive_consent_states(engine, facts, messages, present, initiated, state, grouped, yes_claims=None):
    """v2 · P1（§5.3）：为每位本轮有接触事实的女主派生唯一同意态；只写回执与结算，不落盘。

    优先级：无意识_断电 > 胁迫_重大利害 > 叫停推开 > 口头拒绝 > 明确应允 > 清醒主动 > 含混承受。
    """
    out = {}
    if not facts:
        return out
    intl = state.get('intimate') or {}
    tipsy_map = intl.get('tipsy_turns') or {}
    init_set = set(initiated or ())
    for name in save_store.HEROINES:
        if name not in present:
            continue
        if not any(r.get('heroine') == name and r.get('kind') == 'touch' for r in facts):
            continue
        aff_tags = (grouped.get('affection_events') or {}).get(name) or []
        blocked_rank = _blocked_attempt_rank(facts, name)
        panel = (state.get('panels') or {}).get(name) or {}
        sta = int(panel.get('体力', 100) or 0)
        drunk = engine.is_heavy_drunk(state, name, facts, messages)
        her_dialogue = any(m.get('kind') == 'dialogue' and m.get('speaker') == name for m in (messages or ()))
        her_action = any(r.get('initiator') == name and r.get('occurred') for r in facts)
        claimed = False
        if (drunk or sta <= 15) and not (her_dialogue or her_action):
            lbl = '无意识_断电'
        elif engine._event_tag('AFFECTION_02') in aff_tags:
            lbl = '胁迫_重大利害'
        elif _boundary_stop_rows(facts, name):
            lbl = '叫停推开'
        else:
            sig = engine.consent_dialogue_signal(messages, name)
            if sig == 'no':
                lbl = '口头拒绝'
            elif sig == 'yes':
                lbl = '明确应允'
            elif _consent_claim_ok(messages, name, (yes_claims or {}).get(name)):
                lbl = '明确应允'
                claimed = True
            elif name in init_set:
                lbl = '清醒主动'
            else:
                lbl = '含混承受'
        out[name] = {'state': lbl, 'blocked_rank': blocked_rank, **({'claimed': True} if claimed else {})}
    return out


def _derive_positive_events(engine, grouped, facts, state, round_no, notes):
    """v2 · P1（§5.4.3）：暴跌回升 与 尊重边界_修复(AFFECTION_13) 由硬事实派生，不靠副模型打标。"""
    if not facts:
        return
    aff07 = engine._event_tag('AFFECTION_07')
    aff13 = engine._event_tag('AFFECTION_13')
    c_tags = {engine._event_tag(f'SHAME_{n:02d}') for n in range(1, 5)}
    neg_tags = {engine._event_tag('AFFECTION_01'), engine._event_tag('AFFECTION_02')}
    rnd = int(round_no or 0)
    for name in save_store.HEROINES:
        slot = (state.get('npc_mind') or {}).get(name) or {}
        aff = grouped['affection_events'].setdefault(name, [])
        s_tags = set((grouped.get('shame_events') or {}).get(name) or ())
        if s_tags & c_tags or (set(aff) & neg_tags):
            continue
        rows = [r for r in facts if r.get('heroine') == name and r.get('occurred')]
        care_ok = any(r.get('kind') == 'care' and r.get('result') == 'accepted' for r in rows)
        repair_rows = [r for r in rows if r.get('kind') == 'repair']
        recover_left = int(slot.get('recover_left') or 0)
        if recover_left > 0 and (care_ok or repair_rows) and aff07 not in aff:
            aff.append(aff07)
            notes.append(dict(scope='evidence', target=name, level='info',
                              text=f'{name} 修复窗口仍然有效：由事实补记「{aff07}」（剩余 {recover_left} 轮）'))
        pending = ((slot.get('relations') or {}).get('pending') or {})
        hist = [e for e in (slot.get('aff_hist') or []) if isinstance(e, dict)]
        _cd = int(engine._event_param('AFFECTION_13', 'cooldown_rounds_03') or 3)
        cooled = any(aff13 in (e.get('tags') or []) and (rnd - _cd < int(e.get('round') or 0) <= rnd) for e in hist)
        if ('接触' in pending and any(r.get('topic') == '接触' for r in repair_rows)
                and not cooled and aff13 not in aff):
            if not any(r.get('kind') == 'touch' and r.get('occurred') for r in rows):
                aff.append(aff13)
                notes.append(dict(scope='evidence', target=name, level='positive',
                                  text=f'{name} 停手修复清除了「接触」悬案：由事实补记「{aff13}」'))


# P2-4 争议再判定：可选二次判定 hook（由调用方注入；返回 {(target, tag): 'support'|'reject'}）。
# 未注入 / 抛错 / 无结论 → 直接取轻并标 ambiguous。
SETTLEMENT_DISPUTE_ADJUDICATOR = None
_SETTLEMENT_CONSENT_PERMISSIVE = ('清醒主动', '明确应允', '含混承受')


def _settlement_disputes(engine, grouped, facts, consent_states):
    """v2 · P2-4 确定性对账：争议标签（阻止侵犯_成功 / 强逼胁迫）与事实层是否冲突。"""
    t_aff01 = engine._event_tag('AFFECTION_01')
    t_aff02 = engine._event_tag('AFFECTION_02')
    disputes = []
    for name in save_store.HEROINES:
        rows = [r for r in facts if r.get('heroine') == name]
        a_tags = list((grouped.get('affection_events') or {}).get(name) or [])
        label = str(((consent_states or {}).get(name) or {}).get('state') or '')
        her_stop = any(_is_hard_stop(r) and r.get('initiator') == name and r.get('occurred')
                       for r in rows)
        if t_aff01 in a_tags and not her_stop:
            disputes.append({'target': name, 'tag': t_aff01, 'code': 'stop_no_boundary',
                             'detail': '「%s」缺她本人叫停事实' % t_aff01})
        if t_aff02 in a_tags and label in _SETTLEMENT_CONSENT_PERMISSIVE:
            disputes.append({'target': name, 'tag': t_aff02, 'code': 'coerce_vs_consent',
                             'detail': '「%s」与同意态「%s」冲突' % (t_aff02, label)})
    return disputes


def _lighten_disputed_tag(engine, grouped, dispute):
    """取轻：把争议标签从对应组里摘掉（最低档 = 不记）。"""
    name, tag = dispute['target'], dispute['tag']
    for group in ('affection_events', 'shame_events'):
        bucket = (grouped.get(group) or {}).get(name) or []
        if tag in bucket:
            bucket.remove(tag)
            if not bucket:
                (grouped.get(group) or {}).pop(name, None)


def _resolve_settlement_disputes(engine, grouped, disputes, notes, context=None):
    """v2 · P2-4：两次一致才用；不一致 / 无二次判定 → 取轻并标 ambiguous。返回取轻条数。"""
    verdicts = None
    hook = SETTLEMENT_DISPUTE_ADJUDICATOR
    if callable(hook):
        try:
            verdicts = hook(disputes, context)
        except Exception:
            verdicts = None
    unresolved = 0
    for d in disputes:
        verdict = str(((verdicts or {}).get((d['target'], d['tag']))) or '')
        if verdict == 'support':
            d['verdict'] = 'support'
            continue
        unresolved += 1
        _lighten_disputed_tag(engine, grouped, d)
        d['verdict'] = 'ambiguous'
        d['ambiguous'] = True
        notes.append(dict(scope='evidence', target=d['target'], level='warn',
                          text='%s 争议再判定：%s → 取轻并标 ambiguous' % (d['target'], d['detail'])))
    return unresolved


_DS06_PRESSURE_RE = re.compile(
    r'压迫|掌控|霸道|俯身逼近|抵在|扣住|按住|蛊惑|磁[性沉]|低沉|诱哄|强势|气场|不容抗拒|难以抗拒|眼底发暗|失守|溃堤|彻底软'
)
_DS07_HUMILIATE_RE = re.compile(
    r'羞辱|羞愤|戳破|耻辱|羞耻|难堪|摆布|命令|屈辱|当众|嘲弄|调侃她|揭穿|叫出声|承认|'
    r'喊.{0,4}(?:名字|小叔|哥哥|弟弟|妈|母亲|嫂子|大嫂|姐姐|二姐)|不许|跪|求我|失态|发软|崩溃|亵渎|伦理|亲生儿子'
)
_DS18_SELF_RELIEF_RE = re.compile(
    r'自慰|自渎|抚慰自己|指尖探|手探进|腿间|私处.{0,8}(?:揉|按|蹭|抚|泄|潮)|独自.{0,10}(?:揉弄|抚摸|喘息|泄|高潮|摩擦|纾解|夹紧)'
)
_DS18_NEG_RE = re.compile(r'(?:没|未|并未|没有|不是|绝没)(?:自慰|自渎|碰自己|抚慰)')
_DS05_COOL_RE = re.compile(r'离开|转身|退出|分开|松开|拉远|换了|回到|走出|推门|冷静|平复|缓过|收束|整理|降温|打断|散去|结束')
_DEP01_SWALLOW_RE = re.compile(
    r'吞咽|咽下|吞下|咽了下去|吞了下去|含着.{0,8}(?:精液|浊液|热液|白浊)|'
    r'灌满.{0,6}(?:口腔|嘴里|喉咙)|射在.{0,4}(?:口中|嘴里|喉咙|舌尖)|口爆'
)
_DEP01_NEG_RE = re.compile(r'(?:没|未|并未|没有|拒绝|吐出|吐掉|躲开|别开脸).{0,6}(?:吞|咽|含|口)')
_DEP02_CHECKIN_RE = re.compile(
    r'(?:徐承邺|承邺|大哥|丈夫|老公).{0,18}(?:来电|电话|视频|语音|查岗|抽查|敲门|回宅|回来|发来|打来|新消息|消息|微信|短信|催促|门外|逼近|脚步声)'
    r'|(?:来电|视频|语音|电话|查岗|远程抽查|抽查|新消息|消息|微信|短信).{0,16}(?:徐承邺|承邺|大哥|丈夫|老公)'
    r'|(?:手机|屏幕|锁屏).{0,18}(?:亮起|震动|响起|弹出).{0,24}(?:徐承邺|承邺|大哥|丈夫|老公|视频通话|查岗|新消息)'
)
_DEP02_NEG_RE = re.compile(r'(?:并非|不是|没有|并未|未曾)(?:徐承邺|承邺|大哥|丈夫|老公).{0,8}(?:来电|电话|视频|语音|查岗|敲门|回宅|回来)')
_VIG02_PROOF_RE = re.compile(
    r'照片|录像|视频|录音|监控画面|监控录像|实锤|铁证|物证|验孕|开房记录|聊天记录|账单原件|转账记录|'
    r'吻痕照片|贴身衣物|内裤|底裤|精液|当场抓获|人赃并获|亲眼拍下|抓个正着|证据链|把柄原件|实证'
)
_VIG02_NEG_RE = re.compile(
    r'(?:没有|并未|未曾|没拿到|没拍到|没找到|没留下|并无|毫无)(?:任何)?(?:证据|实锤|铁证|物证|照片|录像|录音|把柄)|'
    r'只是猜测|空口无凭|已经?(?:删掉|删除|销毁|清空)|并未抓到'
)
_VIG_REDUCE_EVIDENCE_RE = re.compile(
    r'解释|圆场|打圆场|敷衍|糊弄|打消|转移话题|岔开|掩饰|遮掩|搪塞|撇清|辩解|说清|说清楚|蒙混|消痕|清理|收拾|藏好|'
    r'挂断|稳住|报备|打掩护|替.{0,4}瞒|合理解释|顺理成章|打发|应付过去|自然接过|装作无事|若无其事|化险为夷|压下疑心|打消疑虑'
)
_VIG_REDUCE_NEG_RE = re.compile(
    r'(?:没信|不信|并不信|并不买账|拆穿|识破|露馅|越描越黑|更加怀疑|疑心更重|冷笑不语|并未打消|半信半疑地逼问|被看穿|戳穿)'
)
_VIG_CLEANUP_RE = re.compile(r'消痕|清理|收拾|藏好|遮掩|掩饰|销毁|擦净|整理衣领|整理衣衫|换衣|洗去|删掉|删除')
_DEP07_COMPLICITY_RE = re.compile(
    r'隐瞒|瞒着|瞒过|保密|掩护|打掩护|别告诉|不要告诉|不能让.{0,6}(?:知道|看见|发现)|'
    r'露出.{0,6}马脚|不许.{0,4}马脚|别露.{0,4}马脚|穿帮|掩盖.{0,4}痕迹|掩痕|收拾干净.{0,10}(?:别|不许|防|瞒|马脚)|绑在一条船|同一条船|'
    r'反锁|锁上门|合上百叶窗|销毁|藏起|掩饰|借口|撒谎|敷衍|共谋|默契|暗中约定|私下约定|背着.{0,6}(?:承邺|大哥|别人|大家|家里)|'
    r'摘下.{0,4}婚戒|替你(?:瞒|遮|圆场)|(?:没[、，,]?没?有别人|家里就我一个|就我一个人|只有我一个|屋里没人)'
)
_DEP07_NEG_RE = re.compile(r'(?:拒绝|不会|不想|不愿|没答应|绝不).{0,6}(?:隐瞒|保密|掩护|撒谎|共谋|反锁)')
_DEP08_YIELD_RE = re.compile(
    r'半推半就|松动|软了下来|软塌|软倒|软成|软瘫|发软|放弃抵抗|放弃挣扎|不再推拒|不再挣扎|没再推开|终究没推开|'
    r'没敢.{0,8}(?:推开|抬起|躲开|挣脱|动)|(?:失了|使不出|没了).{0,10}(?:挣扎|反抗|逃避|推拒|力气)|'
    r'推拒.{0,12}(?:使不出|半分力气|无力)|锐气.{0,6}散|心里有鬼|想歪了|大惊小怪推开|动弹不得|进退失据|'
    r'乖乖.{0,8}(?:停在|任由|靠|贴|张开|仰起|受着)|停在你.{0,6}掌心|'
    r'都听你的|听你的|随你|由着你|等着你.{0,8}动作|'
    r'顺从|任由|默许|迎合|失守|呼吸发软|轻喘|低哼|妥协|退让|合理化|放任'
)
_SHAME19_FLIRT_OR_BLUSH_RE = re.compile(
    r'暧昧|撩拨|调侃|调笑|挑逗|语带双关|破冰|试探|压低声音|贴近.{0,4}耳|凑近.{0,6}(?:耳|低声|调笑)|'
    r'(?:耳尖|耳根|耳后|耳垂|耳廓|脸颊|双颊|脸上|眼尾|锁骨|脖颈|颈侧).{0,12}(?:泛红|发红|薄红|薄粉|淡粉|微红|潮红|绯红|红透|红得|滴出血|发烫|发热|染红|漫开|漫上)|'
    r'(?:泛红|薄红|薄粉|羞红|红晕|潮红|绯红)|呼吸(?:骤停|微乱|一乱|一滞|浅薄|急促|发紧|发软)|'
    r'慌忙|窘迫|羞窘|羞恼|咬(?:紧)?下?唇|抿(?:紧|了抿)?唇|心虚|神色微僵|躲闪|'
    r'视线(?:移开|躲开|避开|闪躲)|避开(?:了)?目光|垂眸(?:躲开|避开)|声线(?:微顿|微哑|发软|发颤)|'
    r'指尖(?:一紧|发烫|微颤)|心跳(?:漏拍|一乱|骤快)|口是心非|轻嗔|语气软了半拍|'
    r'别这么看我|别靠这么近|'
    r'(?:领口|肩带|裙摆|衣料|长裙).{0,10}(?:滑开|滑落|溜滑|溜下|下滑|走光|撑出|按住)|'
    r'(?:滑落|溜滑|滑开|歪开).{0,8}(?:肩带|领口|衣领|衣襟)|'
    r'横贴在胸前|春光|黑丝|高跟|腿间|曲线|弧度'
)
_SHAME19_HARD_NEG_RE = re.compile(
    r'一把推开|反手[^\n。！？]{0,4}推开|冷声喝止|冷喝|厉声|翻脸|滚出去|滚开|毫无波澜|面不改色|并未脸红|没有丝毫动容|绝不可能|别碰我|'
    r'气得[^\n。！？]{0,6}(?:发红|泛红|耳尖|发抖)|脸色一沉|神色如常地递|面无表情地递|刚从空调房|热得脸颊泛红|晒得脸红'
)
_SHAME09_WAKE_RE = re.compile(
    r'(?:醒来|苏醒|睁开眼|恢复意识|酒醒|转醒).{0,24}(?:凌乱|异样|痕迹|湿腻|酸痛|被碰|动过|不对劲|衣衫|床单|侵犯|震惊|发现)'
    r'|(?:凌乱|异样|湿腻|被碰|动过|侵犯).{0,16}(?:醒来|苏醒|酒醒|察觉|发现)'
)
_SHAME11_UNCONSCIOUS_RE = re.compile(r'昏迷|晕倒|昏睡|彻底醉倒|不省人事|失去意识|沉睡未醒|意识全无|人事不省')
_SHAME12_DEAD_RE = re.compile(r'死寂|彻底僵死|麻木|毫无反应|像木偶|彻底冷硬|死水一般|生无可恋|面如死灰')
_SHAME13_DISSOC_RE = re.compile(r'解离|眼神空洞|空洞|失焦|仿佛灵魂抽离|神游|目光涣散|木然|像隔着一层膜|抽离')
_SHAME14_REBOUND_RE = re.compile(
    r'骤然回神|猛地清醒|羞耻反弹|强烈自厌|猛地推开|一把推开|惊慌躲开|后悔|羞愤|'
    r'(?:清醒|回神|反应)过来.{0,14}(?:推开|自厌|难堪|羞耻|僵住|躲开|抽身|冷下)'
)
_SHAME20_TRACE_RE = re.compile(r'自渎痕迹|未干.{0,6}(?:水渍|痕迹|湿痕|潮湿)|撞破.{0,8}(?:自慰|自渎|私密|纾解)|撞见.{0,8}(?:自慰|自渎|抚慰|揉弄)')
_SHAME20_CAUGHT_RE = re.compile(r'撞破|撞见|推门看见|被发现|抓个正着|抓获|未干|水渍|湿痕|潮湿痕迹|镜头|监控|画面|偷看|映出|看个正着|当场|压抑的?喘息|细碎(?:的)?(?:水声|喘息)|湿润水声|监听|听筒里|窃听|拾音|湿腻轻响|急促低喘')
_DS08_TENSION_RE = re.compile(
    r'焦虑|紧张|紧绷|绷紧|僵直|僵住|发僵|一僵|僵硬|僵在|惊恐|惊骇|惊慌|惊惶|慌乱|恐慌|心慌|惶恐|忐忑|局促|不安|屈辱|'
    r'心头一凛|心头一紧|心里发紧|神色一凛|骤然一紧|漏跳|警觉|戒备|压迫|冷汗|寒颤|如坠冰窖|发紧|发沉|乱颤|猛地一颤|剧烈颤抖|'
    r'崩裂|仓促|屏息|呼吸.{0,8}(?:屏住|卡死|骤停|一滞)|喘不过气|提心吊胆|坐立难安|进退两难|'
    r'攥紧|蜷紧|扣紧|死死揪住|并得死紧|指节(?:发白|泛白)|蹙紧|紧蹙|眉心紧锁|疲惫|发倦'
)
_DS08_NEG_RE = re.compile(
    r'(?:没有|并未|未曾|完全没|毫不|并不|不再|毫无)[^\n。！？]{0,4}'
    r'(?:焦虑|紧张|紧绷|僵直|僵硬|惊恐|惊慌|慌乱|恐慌|心慌|忐忑|局促|不安|戒备|警觉|疲惫)'
)
_DS10_RESIST_RE = re.compile(
    r'挣扎|挣脱|推搡|用力推开|猛地推开|狠狠推开|一把推开|'
    r'拼命(?:推|挣|躲|退|反抗|抗拒)|死命(?:推|挣|抵|拦)|'
    r'剧烈(?:反抗|抗拒|挣扎)|激烈(?:反抗|抗拒|挣扎)|反抗|甩开|踢打|拍开|扣腕拦住|咬牙挣|死死抵住|抵在.{0,6}用力推'
)
_DS10_NEG_RE = re.compile(r'(?:没有|未曾|并未|放弃|不再|没再|无力)(?:挣扎|反抗|推搡|推开|抗拒)')
_COLLAPSE_EVIDENCE_RE = re.compile(
    r'累倒|晕倒|昏倒|昏厥|昏迷|晕厥|眼前一黑|失去意识|虚脱|体力不支|'
    r'透支(?:倒|晕|昏|瘫)|撑不住(?:倒|晕|昏|滑)|倒(?:在|下)[^\n。！？]{0,6}(?:地|床|沙发|怀)|昏睡过去'
)
_COLLAPSE_NEG_RE = re.compile(r'(?:没有|未|并未|险些|差点|几乎要?|差点儿)(?:累倒|晕倒|昏倒|昏厥|昏迷|晕厥|虚脱|倒下)')
_HOST_BIZ_EVIDENCE_RE = re.compile(
    r'情报|线索|商业|商战|账目|流水|走账|私账|公账|秘书处|背调|担保|签批|分部|报表|合同|协议|报价|标的|并购|股权|控股|股份|董事会|董事局|股东|持股|份额|资金|融资|项目|条款|方案|甲案|乙案|'
    r'风声|密件|原件|证据|筹码|底牌|把柄|亮牌|摊牌|布局|交锋|博弈|议价|拆谈|返程费|签字|签约|决议|压价|截胡|暗线|脉络|退路|资本|'
    r'画展赞助|赞助|藏家|遗产|遗嘱|继承|集团(?:并购|股权|控股|账目|财务|密件|决议|资本|资金|控制权|事务|资产|框架|内幕|暗线|利益|话语权|权力|股份|持股|估值|秘书处)|'
    r'审批|经手人|回执|发票|单据|对账|核价|查账|收购|内幕|谈判|公关|清场|压制风声|盘活|估值'
)
_HOST_BIZ_STRATEGIC_RE = re.compile(
    r'并购|股权|控股|遗嘱|继承|董事会|董事局|决议|亮牌|摊牌|底牌|筹码|大单|签字|签约|协议|翻盘|破局|拿捏|资金链|收购|战略|布局|'
    r'核心机密|走账|内幕|暗线|反客为主|彻底压制|主导权|清场|公关|压制风声|截胡|反制|博弈|掌控大局|'
    r'集团(?:并购|股权|控股|控制权|资产|资本|决议|核心|话语权|权力)'
)
_HOST_BIZ_NEG_RE = re.compile(
    r'(?:没|未|并未|不|绝口不|完全没|压根没|懒得)(?:谈|聊|提|提及|提到|涉及|管|懂|碰|问)[^\n。！？]{0,8}'
    r'(?:商业|商战|公司|账|账目|流水|合同|条款|生意|股权|并购|报价|项目|资本|协议)|'
    r'一窍不通|听不懂[^\n。！？]{0,8}(?:商业|账|合同|条款|股权|并购)'
)
_HOST_CHARM_EVIDENCE_RE = re.compile(
    r'从容|游刃有余|不疾不徐|淡定|波澜不惊|气场|压迫感|镇定|沉稳|稳住|拿捏|反客为主|掌控|进退有度|'
    r'(?:眼神|目光)[^\n。！？]{0,6}(?:侵略|锁住|逼视|灼热|深沉|沉着|危险|笃定)|'
    r'(?:声线|嗓音|语调)[^\n。！？]{0,6}(?:低哑|沉稳|从容|磁性|低沉|缓慢)|'
    r'耳根[^\n。！？]{0,4}(?:泛红|发烫|滚烫)|呼吸[^\n。！？]{0,4}(?:一滞|微乱|失律|发紧)|心跳[^\n。！？]{0,4}(?:漏拍|骤快)|'
    r'失神|动摇|移开视线|招架不住|破局|化解|化险为夷|优雅|震慑|威慑|压场|慑住|定住心神'
)
_HOST_CHARM_NEG_RE = re.compile(
    r'被她(?:喝止|冷拒|推开|打断|戳穿|识破|看穿|拆穿|甩开|冷落|敷衍)|'
    r'(?:冷声|厉声)?(?:呵斥|斥责)|(?:一眼)?(?:看穿|拆穿)|'
    r'狼狈|语塞|慌乱|手足无措|彻底冷场|摔门而去|拂袖而去|冷着脸走|'
    r'气得[^\n。！？]{0,6}(?:呼吸一滞|发抖|发红|泛红|转身)'
)


def _admit_tags(engine, tags, target, quote, facts, category, intimate, grade_out=None, moved=False, interrupted=False, scene_text='', xcy_abroad=None, messages=None, soft_sense_out=None, held_out=None, adjust_notes=None, scene_state=None, active_sensual_lv=0, has_turn_climax_or_cp=False, active_cast=None):
    """Use the original clause even if the submitted substring omits negation or subject."""
    matched = []
    fallback = False
    quote_msg_idx = _locate_quote_msg_index(messages, quote)
    for row in facts:
        if target != '系统宿主' and row['heroine'] != target:
            continue
        if not (row['evidence'] in quote or (len(quote)>=2 and quote in row['evidence'])):
            continue
        if row['result']=='duplicate':
            row = facts[row['source_order']]
        if row['occurred']:
            matched.append(row)
    # 引用句自证兜底：原匹配为空时，把 event.evidence 当徐志北的一句动作重新解析（只认 touch/sense/peak）。
    # 本轮她已真正中止叫停、该句本身对应被事实层拦截的 blocked 动作，或本拍所有接触均被拦下（如暂停期）时，不得兜底翻案。
    _blocked_rows = [r for r in facts if r.get('heroine') == target and r.get('result') == 'blocked']
    _quote_hit_blocked = any(
        (r.get('evidence') and (r['evidence'] in quote or (len(quote) >= 2 and quote in r['evidence'])))
        for r in _blocked_rows
    )
    _all_blocked_no_confirmed = bool(_blocked_rows) and not any(
        r.get('heroine') == target and r.get('occurred') and r.get('kind') in ('touch', 'sense', 'peak')
        for r in facts
    )
    _quote_has_stop_words = bool(re.search(r'停下来|停手|住手|放开我|到此为止|不要了|别再?[碰摸吻按]', quote))
    _boundary_stopped_now = bool(_stop_before(facts, target, quote_msg_idx, boundary_only=True, terminating_only=True))
    _other_heroines_in_quote = [h for h in save_store.HEROINES if h != target and h in quote]
    _quote_belongs_to_other_heroine = bool(
        target in save_store.HEROINES
        and _other_heroines_in_quote
        and target not in quote
        and not (
            quote_msg_idx is not None
            and isinstance(messages, list)
            and 0 <= quote_msg_idx < len(messages)
            and messages[quote_msg_idx].get('speaker') == target
        )
    )
    if (not matched and not interrupted and target in save_store.HEROINES
            and not _boundary_stopped_now
            and not _quote_hit_blocked
            and not _all_blocked_no_confirmed
            and not _quote_has_stop_words):
        qfacts = engine.action_facts(
            [{'kind': 'action', 'speaker': '徐志北', 'text': quote}], [target])
        matched = [r for r in qfacts
                   if r['occurred'] and r['kind'] in ('touch', 'sense', 'peak')
                   and r['heroine'] == target]
        for r in matched:
            if r['kind'] == 'touch':
                r['eligible'] = engine.permitted_contact(r, category, intimate)
        fallback = bool(matched)
    # 同幕已确认事实互证（Grade A）：副模型摘录可见的「女主生理/情动反应句」作为 evidence 时，
    # 若本幕已有未经叫停切断的已确认 touch/sense/peak 事实，则用同幕事实互证放行（不动主动破锁/射精/实泄硬门禁）。
    if (not matched and not interrupted
            and not _quote_hit_blocked
            and not _all_blocked_no_confirmed
            and not _quote_has_stop_words
            and not _CORROBORATE_NEG_REACT_RE.search(quote)):
        if (target in save_store.HEROINES
                and not _boundary_stopped_now
                and (_CORROBORATE_REACT_RE.search(quote)
                     or engine._HEROINE_REACT_STRICT_RE.search(quote)
                     or _COY_SOFT_CUE_RE.search(quote))):
            _stop_indices = [
                r.get('message_index') for r in facts
                if _is_terminating_stop(r) and r.get('heroine') == target
            ]
            _has_input_stop = any(si is None for si in _stop_indices)
            if not _has_input_stop:
                _cand = []
                for r in facts:
                    if r.get('heroine') != target or not r.get('occurred') or r.get('result') != 'confirmed':
                        continue
                    if r.get('kind') not in ('touch', 'sense', 'peak'):
                        continue
                    if quote_msg_idx is not None:
                        r_idx = r.get('message_index')
                        if r_idx is not None and int(r_idx) > int(quote_msg_idx) + 1:
                            continue
                        if r_idx is not None and any(
                            si is not None and int(r_idx) < int(si) <= int(quote_msg_idx)
                            for si in _stop_indices
                        ):
                            continue
                    elif _stop_indices:
                        continue
                    _cand.append(r)
                if _cand:
                    matched = _cand
                    fallback = False
        elif (target == '系统宿主'
              and engine._event_tag('HOST_02') in tags
              and (_CORROBORATE_REACT_RE.search(quote) or engine._HOST_AROUSAL_RE.search(quote))):
            _cand_host = []
            for r in facts:
                if r.get('kind') != 'touch' or not r.get('occurred') or r.get('result') != 'confirmed':
                    continue
                if quote_msg_idx is not None and r.get('message_index') is not None and int(r['message_index']) > int(quote_msg_idx) + 1:
                    continue
                _cand_host.append(r)
            if _cand_host:
                matched = _cand_host
                fallback = False
    touch = [r for r in matched if r['kind']=='touch']
    rank = max((r['rank'] for r in touch),default=0)
    # 同幕已确认接触的最高档位（用于偏文学化性交引文的同幕互证，不放宽日常档位与真实阻断拦截）
    _scene_confirmed_touches = [
        r for r in facts
        if (target == '系统宿主' or r.get('heroine') == target)
        and r.get('kind') == 'touch' and r.get('occurred') and r.get('result') == 'confirmed'
    ]
    _scene_confirmed_rank = max((int(r.get('rank') or 0) for r in _scene_confirmed_touches), default=0)
    _quote_clean_corrob = engine._PEAK_HARMLESS_MOD_RE.sub('', str(quote or ''))
    _scene_corrob_ok = bool(
        not interrupted and not _boundary_stopped_now and not _quote_hit_blocked
        and not _all_blocked_no_confirmed and not _quote_has_stop_words
        and not _quote_belongs_to_other_heroine and not _SHAME19_HARD_NEG_RE.search(quote)
        and not _CORROBORATE_NEG_REACT_RE.search(quote)
        and not engine._NOT_FACT.search(_quote_clean_corrob)
        and not engine._HOST_RELEASE_NEG_RE.search(_quote_clean_corrob)
        and not re.search(r'[？?]', str(quote or ''))
    )
    if rank == 0 and _scene_corrob_ok and _scene_confirmed_rank >= 3 and (category == 'C' or intimate):
        rank = _scene_confirmed_rank
    limit = 4 if category=='C' else ((2 if category=='B' else 1) if intimate else 0)
    sig_z_admit = save_store.HEROINE_SIGNATURE_ZONES.get(target)
    daily_b_sig_ok = bool(
        category == 'B' and not intimate and sig_z_admit
        and any(r.get('eligible') and r.get('zone') == sig_z_admit for r in touch)
    )
    ds_limit = max(limit, 2) if daily_b_sig_ok else limit
    _scene_has_int_rel = False
    if _scene_corrob_ok:
        _cast_rel_chk = [h for h in (active_cast or save_store.HEROINES) if h in save_store.HEROINES]
        if target in save_store.HEROINES:
            _scene_has_int_rel = bool(
                any(engine.internal_release(r) for r in _scene_confirmed_touches)
                or (hasattr(engine, 'prose_has_internal_release')
                    and engine.prose_has_internal_release(messages, target, facts=facts, quote=quote, active_cast=_cast_rel_chk))
            )
        elif target == '系统宿主':
            _scene_has_int_rel = bool(
                any(engine.internal_release(r) for r in _scene_confirmed_touches)
                or (hasattr(engine, 'prose_has_internal_release')
                    and any(engine.prose_has_internal_release(messages, h_r, facts=facts, quote=quote, active_cast=_cast_rel_chk) for h_r in _cast_rel_chk))
            )
    release = bool(any(engine.release_fact(r) for r in touch) or _scene_has_int_rel)
    levels = [engine._event_tag(f'SHAME_{n:02d}') for n in range(1,5)]
    senses = [engine._event_tag(f'DS_{n:02d}') for n in range(1,4)]
    allowed = []
    for tag in tags:
        if tag in (engine._event_tag('DS_11'),engine._event_tag('SHAME_10'),engine._event_tag('SHAME_18')):
            continue
        if tag in {engine._event_tag('DS_06'),engine._event_tag('DS_07')}:
            if not (any(r.get('eligible') for r in touch) or any(r['kind']=='sense' for r in matched)):
                continue
            if tag == engine._event_tag('DS_06') and rank < 2 and not _DS06_PRESSURE_RE.search(quote):
                continue
            if tag == engine._event_tag('DS_07') and not _DS07_HUMILIATE_RE.search(quote):
                continue
        if tag == engine._event_tag('DS_18'):
            if not ((_DS18_SELF_RELIEF_RE.search(quote) and not _DS18_NEG_RE.search(quote)) or any(r['kind']=='peak' for r in matched)):
                continue
        if tag == engine._event_tag('DS_05'):
            if not (moved or _DS05_COOL_RE.search(quote)):
                continue
        if tag in {engine._event_tag(x) for x in ('DEPRAVITY_04','DEPRAVITY_05','DEPRAVITY_06')}:
            has_matched_init = any(_active_initiative(row, target) for row in matched)
            has_scene_init = (
                not _boundary_stopped_now
                and not _quote_hit_blocked
                and not _all_blocked_no_confirmed
                and any(_active_initiative(row, target) for row in facts if row.get('heroine') == target)
            )
            if not (has_matched_init or has_scene_init):
                continue
        elif tag == engine._event_tag('DEPRAVITY_01'):
            has_oral_touch = any(r.get('zone') == 'oral' or r.get('stim') == 'oral' for r in touch)
            has_oral_release = any(
                engine.release_fact(r) and (r.get('zone') == 'oral' or r.get('stim') in ('service', 'oral') or engine._MALE_ORAL_RELEASE_RE.search(r.get('evidence') or ''))
                for r in touch
            )
            if (category != 'C'
                    or _DEP01_NEG_RE.search(quote)
                    or not ((_DEP01_SWALLOW_RE.search(quote)) or (has_oral_release and has_oral_touch))):
                continue
        elif tag == engine._event_tag('DEPRAVITY_02'):
            checkin_hay = f'{quote}\n{scene_text}' if scene_text else quote
            high_risk_ctx = bool(category == 'C' or intimate or touch or any(r['kind'] == 'peak' for r in matched))
            if not (high_risk_ctx and _DEP02_CHECKIN_RE.search(checkin_hay) and not _DEP02_NEG_RE.search(quote)):
                continue
        elif tag == engine._event_tag('DEPRAVITY_07'):
            has_complicit_fact = any(r['kind'] in ('cover', 'protect', 'disclose', 'trust', 'request') for r in matched)
            if _DEP07_NEG_RE.search(quote) or not (
                has_complicit_fact or _DEP07_COMPLICITY_RE.search(quote) or (intimate and bool(touch))
            ):
                continue
        elif tag == engine._event_tag('DEPRAVITY_08'):
            has_intimate_fact = bool(touch or any(r['kind'] in ('sense', 'peak', 'request') for r in matched))
            if not ((category == 'C' or intimate) and (has_intimate_fact or _DEP08_YIELD_RE.search(quote))):
                continue
        elif tag == engine._event_tag('DEPRAVITY_10'):
            if not ((_DS18_SELF_RELIEF_RE.search(quote) and not _DS18_NEG_RE.search(quote)) or any(r['kind'] == 'peak' for r in matched)):
                continue
        elif tag == engine._event_tag('DS_08'):
            if not ((_DS08_TENSION_RE.search(quote) and not _DS08_NEG_RE.search(quote)) or any(_is_hard_stop(r) for r in matched)):
                continue
        elif tag == engine._event_tag('DS_10'):
            if not ((_DS10_RESIST_RE.search(quote) and not _DS10_NEG_RE.search(quote)) or _boundary_stop_rows(facts, target)):
                continue
        elif tag == engine._event_tag('AFFECTION_12'):
            if (not any(_active_initiative(row, target) for row in matched)
                    and (bool(_stop_before(facts, target, quote_msg_idx, boundary_only=True))
                         or _COY_HARD_REJECT_RE.search(quote)
                         or (not touch and not any(r['kind']=='sense' for r in matched) and not _COY_SOFT_CUE_RE.search(quote)))):
                continue
        elif tag in (engine._event_tag('AFFECTION_08'),engine._event_tag('AFFECTION_09')):
            needed = 'disclose' if tag==engine._event_tag('AFFECTION_08') else 'trust'
            if target!='苏婉青' or not any(row['kind']==needed for row in matched):
                continue
        elif tag==engine._event_tag('VIGILANCE_01'):
            if not any('徐承邺' in row['observers'] and row['kind']=='witness' for row in matched):
                continue
        elif tag == engine._event_tag('VIGILANCE_02'):
            if _VIG02_NEG_RE.search(quote) or not _VIG02_PROOF_RE.search(quote):
                continue
            if xcy_abroad is True and not engine._has_external_vigilance_channel(quote):
                continue
        elif tag in (
            engine._event_tag('VIGILANCE_05'),
            engine._event_tag('VIGILANCE_06'),
            engine._event_tag('VIGILANCE_07'),
            engine._event_tag('VIGILANCE_08'),
            engine._event_tag('VIGILANCE_09'),
        ):
            if _VIG_REDUCE_NEG_RE.search(quote) or not _VIG_REDUCE_EVIDENCE_RE.search(quote):
                continue
            if xcy_abroad is True and not (engine._has_external_vigilance_channel(quote) or _VIG_CLEANUP_RE.search(quote)):
                continue
        elif tag in levels:
            if limit <= 0:
                continue
            if rank > 0:
                tier = min(rank, limit, levels.index(tag) + 1)
                allowed.append(levels[tier - 1])
                if grade_out is not None:
                    grade_out[levels[tier - 1]] = 'B' if fallback else 'A'
            elif (levels.index(tag) == 0
                  and not interrupted
                  and not _boundary_stopped_now
                  and not _quote_hit_blocked
                  and not _all_blocked_no_confirmed
                  and not _quote_has_stop_words
                  and not _SHAME19_HARD_NEG_RE.search(quote)
                  and (any(r['kind'] == 'sense' for r in matched)
                       or (not _quote_belongs_to_other_heroine
                           and (_SHAME19_FLIRT_OR_BLUSH_RE.search(quote)
                                or _DS06_PRESSURE_RE.search(quote))))):
                allowed.append(levels[0])
                if grade_out is not None:
                    grade_out[levels[0]] = 'A' if matched and not fallback else 'B'
            continue
        if tag in senses:
            ch_idx = senses.index(tag) + 1
            if not any(r.get('channel') == ch_idx for r in matched):
                pat_s = engine._PROVEN_SENSE[ch_idx - 1]
                if (
                    isinstance(soft_sense_out, set)
                    and target in save_store.HEROINES
                    and not interrupted
                    and not _boundary_stopped_now
                    and not _quote_has_stop_words
                    and not engine._SENSE_NEG_OR_HEARSAY_RE.search(quote)
                    and re.search(pat_s, quote)
                    and not (ch_idx == 2 and engine._SENSE_POLITE_SCENT_RE.search(quote)
                             and not re.search(r'体香|幽香|暗香|香氛|馨香|浴香|冷香|发香|甜香|奶香|气息|荷尔蒙', quote))
                ):
                    soft_sense_out.add(target)
                continue
        elif tag in {engine._event_tag('SHAME_05'),engine._event_tag('SHAME_06'),engine._event_tag('SHAME_07'),
                     engine._event_tag('DEPRAVITY_03'),engine._event_tag('HOST_04')}:
            if not release or limit < 4:
                continue
            if tag == engine._event_tag('SHAME_05') and not any(
                r.get('stim') == 'external'
                or engine._MALE_EXTERNAL_RELEASE_RE.search(r['evidence'])
                for r in touch
            ):
                continue
            if tag != engine._event_tag('SHAME_05') and not (any(engine.internal_release(r) for r in touch) or _scene_has_int_rel):
                continue
        elif tag in {engine._event_tag('DS_04'),engine._event_tag('HOST_02')}:
            if not rank:
                continue
            host_sig_ok = bool(
                target == '系统宿主' and category == 'B' and not intimate
                and any(r.get('eligible') for r in touch)
            )
            eff_ds_lim = max(ds_limit, 2) if host_sig_ok else ds_limit
            if not intimate and category != 'C' and rank > max(1, eff_ds_lim):
                continue
        elif tag in {engine._event_tag(f'DS_{n}') for n in (14,15,16,17)} | {engine._event_tag('DEPRAVITY_09')}:
            # 联合同幕已确认的 peak 事实（且未在 peak 之前被硬叫停切断），避免副模型引喷涌句而 peak 落在相邻句时先误降级再补回
            has_peak = any(r['kind'] == 'peak' for r in matched) or (
                not _boundary_stopped_now
                and any(r.get('kind') == 'peak' and r.get('occurred') and r.get('heroine') == target for r in facts)
            )
            org_levels = [engine._event_tag('DS_14'), engine._event_tag('DS_15'), engine._event_tag('DS_16')]
            eff_org_lim = ds_limit if tag in org_levels else limit
            _lit_clx_re = getattr(engine, '_LITERARY_CLIMAX_CUE_RE', None)
            _quote_no_mod = engine._PEAK_HARMLESS_MOD_RE.sub('', quote)
            _peak_res_re = getattr(engine, '_PEAK_RESIDUAL_PHRASE_RE', None)
            if _peak_res_re is not None:
                _quote_no_mod = _peak_res_re.sub('', _quote_no_mod)
            _has_lit_peak = bool(
                tag in (engine._event_tag('DS_17'), engine._event_tag('DEPRAVITY_09'))
                and (category == 'C' or intimate)
                and not interrupted
                and not _boundary_stopped_now
                and not engine._PEAK_NON_SEX_RE.search(_quote_no_mod)
                and not _CLIMAX_NEG_RE.search(_quote_no_mod)
                and (
                    engine._PEAK_STRICT_RE.search(_quote_no_mod)
                    or (_lit_clx_re is not None and _lit_clx_re.search(_quote_no_mod))
                )
            )
            if not eff_org_lim or not (rank or has_peak or _has_lit_peak):
                continue
            if tag in (engine._event_tag('DS_17'),engine._event_tag('DEPRAVITY_09')) and not (has_peak or _has_lit_peak):
                if tag == engine._event_tag('DS_17') and (rank > 0 or intimate or category == 'C'):
                    ds16_fb = engine._event_tag('DS_16')
                    if ds16_fb not in allowed:
                        allowed.append(ds16_fb)
                        if grade_out is not None:
                            grade_out[ds16_fb] = 'B'
                    if isinstance(held_out, set) and target in save_store.HEROINES:
                        held_out.add(target)
                    if isinstance(adjust_notes, list):
                        adjust_notes.append(dict(
                            scope='ds', target=target, level='info',
                            text=f'{target} 正文未见明确绝顶实泄证据，已将「{tag}」安全降级为「{ds16_fb}」并锁入临界悬停',
                        ))
                continue
            if tag in org_levels and not has_peak:
                eff_rank = min(rank, eff_org_lim) if rank else 1
                eff_org_tier = min(org_levels.index(tag) + 1, min(3, max(1, eff_rank)))
                clamped_tag = org_levels[eff_org_tier - 1]
                allowed.append(clamped_tag)
                if grade_out is not None:
                    grade_out[clamped_tag] = 'B' if fallback else 'A'
                continue
        elif tag == engine._event_tag('AFFECTION_03') and (
                any(r['kind']=='care' and r['heroine']==target for r in facts)
                or engine._CARE_OBJECT.search(quote)):
            _care_reassure_stripped = re.sub(
                r'不用(?:担心|怕|害怕|紧张|多想|客气|在意|见外|谢)|不必(?:担心|怕|客气|多想|在意|见外)|不要(?:担心|怕|害怕|难过|多想|哭)',
                '', quote,
            )
            _has_care_refused = any(r['kind']=='care' and r['heroine']==target and r['result']=='refused' for r in facts) or bool(engine._CARE_NO.search(_care_reassure_stripped))
            _has_care_accepted = any(r['kind']=='care' and r['result']=='accepted' for r in matched)
            _has_verbal_comfort = bool(re.search(r'安抚|安慰|宽慰|开解|轻哄|哄着|关怀|体贴|暖声|温声|细声|轻声劝', quote))
            if _has_care_refused or not (_has_care_accepted or _has_verbal_comfort):
                continue
        elif tag == engine._event_tag('SHAME_08'):
            checkin_hay_s = f'{quote}\n{scene_text}' if scene_text else quote
            high_risk_s = bool(category == 'C' or intimate or touch or any(r['kind'] == 'peak' for r in matched))
            if not (high_risk_s and _DEP02_CHECKIN_RE.search(checkin_hay_s) and not _DEP02_NEG_RE.search(quote)):
                continue
        elif tag == engine._event_tag('SHAME_09'):
            if not _SHAME09_WAKE_RE.search(quote) or re.search(r'(?:没|未|并未|没有).{0,4}(?:醒|发现|察觉)', quote):
                continue
        elif tag == engine._event_tag('SHAME_11'):
            if not _SHAME11_UNCONSCIOUS_RE.search(quote) or re.search(r'(?:没|未|并未|没有).{0,4}(?:昏|晕|醉倒|失去意识)', quote):
                continue
        elif tag == engine._event_tag('SHAME_12'):
            if not _SHAME12_DEAD_RE.search(quote):
                continue
        elif tag == engine._event_tag('SHAME_13'):
            if not _SHAME13_DISSOC_RE.search(quote):
                continue
        elif tag == engine._event_tag('SHAME_14'):
            if not _SHAME14_REBOUND_RE.search(quote):
                continue
            _ss_still_intimate = bool(isinstance(scene_state, dict) and scene_state.get('intimate_active') is True)
            if (has_turn_climax_or_cp and (_ss_still_intimate or intimate or int(active_sensual_lv or 0) >= 2)):
                if isinstance(adjust_notes, list):
                    adjust_notes.append(dict(
                        scope='shame', target=target, level='info',
                        text=f'{target} 仍处高潮/内射亲密或催情催化余韵中，短暂慌乱善后不触发「{tag}」羞耻大幅反弹',
                    ))
                continue
        elif tag == engine._event_tag('SHAME_20'):
            caught_hay = f'{quote}\n{scene_text}' if scene_text else quote
            has_self_act = bool(
                ((_DS18_SELF_RELIEF_RE.search(quote) or _SHAME20_TRACE_RE.search(quote)) and not _DS18_NEG_RE.search(quote))
                or any(r['kind'] == 'peak' for r in matched)
            )
            if not (has_self_act and _SHAME20_CAUGHT_RE.search(caught_hay)):
                continue
        elif tag == engine._event_tag('SHAME_19'):
            if _boundary_stopped_now or _SHAME19_HARD_NEG_RE.search(quote):
                continue
            if not (touch or any(r['kind'] == 'sense' for r in matched) or (not _quote_belongs_to_other_heroine and _SHAME19_FLIRT_OR_BLUSH_RE.search(quote))):
                continue
        elif tag in (engine._event_tag('HOST_09'), engine._event_tag('HOST_10'), engine._event_tag('HOST_11')):
            if _HOST_BIZ_NEG_RE.search(quote) or not _HOST_BIZ_EVIDENCE_RE.search(quote):
                continue
            if tag == engine._event_tag('HOST_11') and not _HOST_BIZ_STRATEGIC_RE.search(quote):
                downgraded_biz = engine._event_tag('HOST_09')
                allowed.append(downgraded_biz)
                if grade_out is not None:
                    grade_out[downgraded_biz] = 'B'
                continue
        elif tag == engine._event_tag('HOST_16'):
            if _HOST_CHARM_NEG_RE.search(quote) or not _HOST_CHARM_EVIDENCE_RE.search(quote):
                continue
        allowed.append(tag)
        if grade_out is not None:
            grade_out[tag] = 'B' if fallback else 'A'
    return list(dict.fromkeys(allowed))


_CLIMAX_NEG_RE = re.compile(
    r'没(?:有|能|泄|到|潮|高潮|去)|未(?:泄|到|潮|曾|能|达)|并未|'
    r'不(?:再|曾|能|会|让|许|准|肯|愿|想|要|是|敢|给|得|算)|并非|别(?:泄|射|高潮|绝顶|让)|'
    r'差点|险些|将要|快要|即将|能否|是否|接近|临近|差一|差半|几乎|边缘|前夕|之前|忍住|快.{0,3}了|悬停|寸止|假装|演技|[（(]'
)
_TIME_SKIP_CUE_RE = re.compile(
    r'半天|几小时|数小时|几个小时|一下午|一上午|一整个|大半天|转眼|不知不觉|傍晚|入夜|天黑|深夜|凌晨|次日|第二天|隔天|忙到|等到|熬到|睡了|小憩|闭目|午后|黄昏|夜深|许久|良久|过了很久|一路|奔波|会议|整天|清晨|天亮'
)
_GIFT_CLAIM_ACCEPT_RE = re.compile(r'收下|接受|接过|穿上|换上|戴上|收入|留作|欣然')
_GIFT_CLAIM_NEG_RE = re.compile(r'拒|退回|推回|未收|没收|没接|谢绝|放回|拒收|退还|暂留|婉拒')
_KS_CLAIM_KEEP_RE = re.compile(r'偷藏|收起|悄悄收|收进|揣进|留作|珍藏|带走|收藏')
_KS_CLAIM_NEG_RE = re.compile(r'没(?:有)?(?:拿|收|藏|带)|未能|放弃|归还|放回')
_CORE_EVENT_CONFLICT_SPECS = (
    ({'SHAME_06', 'SHAME_07'}, re.compile(r'内射|射进|灌进深处|中出'), re.compile(r'未|没|拒|停|止步|打断|没能|未能')),
    ({'SHAME_04', 'SHAME_05'}, re.compile(r'性交|交合|贯穿|占有|彻底沦陷|强破'), re.compile(r'未|没|拒|停|止步|打断|没能|未能')),
    ({'DEPRAVITY_04', 'DEPRAVITY_05', 'DEPRAVITY_06'}, re.compile(r'破锁|突破.{0,4}防线|主动越界失守|彻底失守'), re.compile(r'未|没|拒|停|止步|打断|没能|未能')),
    ({'DS_17'}, re.compile(r'高潮|绝顶|泄身|潮吹'), re.compile(r'未|没|悬停|差一点|临门|压住|没泄|未泄|打断')),
)


def _memory_text_contradicts_rejection(text, rejected_outcomes, engine):
    """Return list of human-readable conflict reasons if `text` asserts a rejected core event or gift succeeded."""
    txt = str(text or '').strip()
    if not txt or not isinstance(rejected_outcomes, dict):
        return []
    reasons = []
    for g in (rejected_outcomes.get('gifts') or ()):
        rec = str(g.get('recipient') or '')
        iname = str(g.get('item_name') or '')
        if not rec:
            continue
        mentions_gift = (iname and iname in txt) or bool(re.search(r'礼物|礼盒|赠予|送给|赠送', txt))
        if mentions_gift and (rec in txt or rec[1:] in txt) and _GIFT_CLAIM_ACCEPT_RE.search(txt) and not _GIFT_CLAIM_NEG_RE.search(txt):
            reasons.append(f'赠予{rec}的「{iname or "物品"}」已被后端判定未收下/拒收，记忆不得写成已收下或穿戴')
    for ks_r in (rejected_outcomes.get('keepsakes') or ()):
        ow = str(ks_r.get('owner') or '')
        kn = str(ks_r.get('name') or '')
        if not ow or not kn:
            continue
        if kn in txt and (ow in txt or ow[1:] in txt) and _KS_CLAIM_KEEP_RE.search(txt) and not _KS_CLAIM_NEG_RE.search(txt):
            reasons.append(f'珍藏「{kn}」({ow})未通过正文实证入库，记忆不得将其写成已收藏/偷藏')
    for ev_r in (rejected_outcomes.get('core_events') or ()):
        tgt = str(ev_r.get('target') or '')
        dropped_codes = set(ev_r.get('dropped_codes') or ())
        if not tgt or not dropped_codes:
            continue
        if tgt not in txt and (len(tgt) < 2 or tgt[1:] not in txt):
            continue
        for code_set, claim_re, neg_re in _CORE_EVENT_CONFLICT_SPECS:
            if (dropped_codes & code_set) and claim_re.search(txt) and not neg_re.search(txt):
                reasons.append(f'{tgt}的越档/核心事件({"、".join(ev_r.get("dropped_tags") or ())})已被后端驳回，记忆不得将其写成既成事实')
                break
    return reasons


def resolution(root,files,body,*,check_memory_consistency=False):
    value=body['resolution']
    required={'category','basis','clock','events','memory','conditions','sleep','task','items'}
    rr._keys(value,required | {'intel_used','director_echo','scene_state'},'resolution',required)
    selected=body['selection'];reservation=body['audit'].get('reservation')
    if not isinstance(reservation,dict) or reservation.get('status')!='held':
        raise rr.RoundError('缺少由正式任务写入器登记的预扣')
    cost=reservation['quote'];kind=cost['kind']
    if value['category'] not in (*COSTS,'SYSTEM'):
        raise rr.RoundError('分类只能为A/B/C或免费系统SYSTEM')
    if kind=='action':
        rr._audit_line(value['basis'],'resolution.basis',reason=True)
        if selected['option_id'] in COSTS and value['category']!=selected['option_id']:
            raise rr.RoundError('固定选项不允许模型重新定价')
        if value['category'] not in COSTS:
            raise rr.RoundError('普通自定义须判A/B/C，不得免费')
    elif value['category']!='SYSTEM':
        raise rr.RoundError('启动/道具/休息须为SYSTEM')
    rr._keys(value['clock'],{'day','time','basis'},'resolution.clock',{'day','time','basis'})
    runtime=state(root,files);start=minute(runtime['clock']) if runtime['clock'] else None
    rest=rest_intent(body.get('selection')) if kind=='rest' else None
    if kind=='rest' and rest is None:
        raise rr.RoundError('休息回合缺少休息选择')
    clock={k:value['clock'][k] for k in ('day','time')}
    if rest is not None:
        if start is None:
            raise rr.RoundError('缺少休息前的游戏时钟')
        target=start+rest['hours']*60
        clock={'day':target//1440+1,'time':f'{(target%1440)//60:02d}:{target%60:02d}'}
        value['clock']['day']=clock['day'];value['clock']['time']=clock['time']
        value['clock']['basis']=f"按玩家选择休息{rest['hours']}小时"
    end=minute(clock)
    rr._audit_line(value['clock']['basis'],'clock.basis',reason=True)
    if start is None and clock['day']!=1 and cost['kind']!='rest':
        raise rr.RoundError('首次时钟从游戏第1天初始化，不能借初始化关闭空回合')
    if start is not None and end<start:
        raise rr.RoundError('游戏时间须连续向前，不得倒流')
    if start is not None and end-start>7*1440:
        raise rr.RoundError('游戏时间须连续向前，单次不得跳过七天')
    texts='\n'.join(m['text'] for m in body['messages'])
    visible_texts='\n'.join(m['text'] for m in _visible_prose_messages(body['messages']))
    sleep=value['sleep']
    rr._keys(sleep,{'kind','start','evidence'},'sleep',{'kind','start','evidence'})
    if rest is not None:
        value['sleep']={'kind':'none','start':None,'evidence':''}
        sleep=value['sleep']
    else:
        if sleep['kind'] not in ('none','interrupted','overnight','collapse'):
            raise rr.RoundError('睡眠状态非法')
        if sleep['kind']!='none':
            rr._text(sleep['evidence'],'sleep.evidence',500)
            if not _evidence_matches(sleep['evidence'],visible_texts,allow_subtext=False):
                raise rr.RoundError('休息依据必须引用本段实际可见正文（不可仅引用未说出口心声）')
        elif sleep['start'] is not None or sleep['evidence']!='':
            raise rr.RoundError('无睡眠不应携带伪起点或依据')
        if sleep['kind'] in ('overnight','interrupted'):
            pattern = _SLEEP if sleep['kind']=='overnight' else _BREAK
            if not _rest_evidence(body['messages'],sleep['evidence'],pattern):
                raise rr.RoundError('休息依据须写明主角实际休息，整夜须有真实入睡或睡醒的叙述')
        elif sleep['kind']=='collapse':
            if (not _COLLAPSE_EVIDENCE_RE.search(sleep['evidence'])) or _COLLAPSE_NEG_RE.search(sleep['evidence']):
                raise rr.RoundError('累倒依据须写明主角实际透支晕倒或虚脱，不可凭日常或假设事件判定累倒')
            cur_host_sta_c, cur_host_vig_c = 100, 100
            if files.get(save_store.SAVE_STATE_PATH):
                try:
                    st_col, _, _ = save_store.load_bundle(root, files)
                    cur_host_sta_c = int(((st_col.get('panels') or {}).get('系统宿主') or {}).get('体力', 100) or 0)
                    hp_col = ((st_col.get('intimate') or {}).get('host_phys') or {})
                    cur_host_vig_c = int(hp_col.get('vigor', 100) if hp_col.get('vigor') is not None else 100)
                except Exception:
                    cur_host_sta_c, cur_host_vig_c = 100, 100
            elif files.get(rr.FILES[0]):
                try:
                    eng_col = rr._engine(Path(root), Path(root))
                    v_sta = eng_col._read_attr_value(files[rr.FILES[0]].decode('utf-8'), '系统宿主', '体力')
                    if v_sta is not None:
                        cur_host_sta_c = int(v_sta)
                except Exception:
                    pass
            cost_val_c = int(cost.get('total', cost.get('cost', 0)) or 0) if isinstance(cost, dict) else 0
            if (cur_host_sta_c - cost_val_c) > 30 and cur_host_vig_c > 15:
                raise rr.RoundError('当前宿主体力与耐力均充裕，不得判定透支累倒')
        if sleep['kind']=='overnight':
            raw_start=sleep['start']
            if isinstance(raw_start,str) and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',raw_start.strip()):
                sh=int(raw_start.strip()[:2])
                end_day=int(clock['day'])
                end_h=int(clock['time'][:2])
                if runtime['clock']:
                    base_day=int(runtime['clock']['day'])
                    cand={'day':base_day,'time':raw_start.strip()}
                    if minute(cand)<start:
                        cand={'day':base_day+1,'time':raw_start.strip()}
                    raw_start=cand
                else:
                    inferred_day=max(1,end_day-1) if sh>end_h else end_day
                    raw_start={'day':inferred_day,'time':raw_start.strip()}
                sleep['start']=raw_start
            begun=minute(sleep['start'])
            if ((start is not None and begun<start) or begun>=end or end-begun<360
                    or (begun//1440>=end//1440 and int(sleep['start']['time'][:2])>=6)
                    or not 5<=int(clock['time'][:2])<=12):
                raise rr.RoundError('安稳一晚须有至少六小时、跨夜至清晨的连续起止时间；短休不满恢复')
    if kind=='rest' and body.get('operation'):
        if not (rest and rest['home'] and body.get('operation')=={'code':'move_player','destination':'徐家主宅'}):
            raise rr.RoundError('休息不能附带其他操作')
    if kind=='begin' and sleep['kind']!='none':
        raise rr.RoundError('启动段不得凭空结算睡眠')
    cluster_beat_count = max(1, int(cost.get('cluster_beat_count') or 1)) if cost.get('cluster_seal') else 1
    if start is not None and rest is None and sleep['kind'] not in ('overnight', 'collapse'):
        delta_min_chk = end - start
        soft_jump_cap = min(720, 240 * min(3, cluster_beat_count))
        if delta_min_chk > 720:
            raise rr.RoundError('非跨夜/长休单幕时间推进不得超过12小时（跨夜请走整夜休息）')
        if delta_min_chk > soft_jump_cap:
            cue_haystack = f"{visible_texts}\n{body.get('input') or ''}\n{value['clock'].get('basis') or ''}"
            if not _TIME_SKIP_CUE_RE.search(cue_haystack):
                raise rr.RoundError('非跨夜单幕推进超过4小时且正文缺少明确时间过渡依据，请回调至合理耗时')
    limits=memory_policy(root)
    fact_limit = min(400, max(int(limits['fact_chars']), 160 + 60 * (cluster_beat_count - 1))) if cluster_beat_count >= 2 else int(limits['fact_chars'])
    anchor_ops_limit = min(6, 3 + cluster_beat_count // 2) if cluster_beat_count >= 2 else 3
    mem_raw_obj=value['memory']
    rr._keys(mem_raw_obj,{'fact','anchor_ops','chronicle_digest','era_digest','tags','transfers','compact'},'memory',{'fact'})
    clean_fact=memory_text(mem_raw_obj['fact'],'memory.fact',fact_limit,empty=True)
    raw_anchor_ops=mem_raw_obj.get('anchor_ops')
    parsed_anchor_ops=[]
    if raw_anchor_ops not in (None,''):
        if not isinstance(raw_anchor_ops,list) or len(raw_anchor_ops)>anchor_ops_limit:
            raise rr.RoundError(f'memory.anchor_ops须为最多{anchor_ops_limit}条的数组')
        for idx_op, aop in enumerate(raw_anchor_ops):
            if not isinstance(aop,dict):
                raise rr.RoundError(f'memory.anchor_ops[{idx_op}]须为对象')
            act=str(aop.get('op') or '').strip().lower()
            if act not in ('add','update','resolve','supersede','share'):
                raise rr.RoundError(f'memory.anchor_ops[{idx_op}].op须为add/update/resolve/supersede/share')
            if act in ('add','supersede'):
                atxt=memory_text(aop.get('text',''),f'memory.anchor_ops[{idx_op}].text',110,empty=False)
                akind=str(aop.get('kind') or 'milestone').strip()
                if akind not in save_store.ANCHOR_KINDS:
                    akind='milestone'
                aimp=aop.get('importance',3)
                if type(aimp) is not int or not 1<=aimp<=5:
                    aimp=3
                raw_rep=aop.get('replaces')
                rep_ids=[str(x).strip() for x in raw_rep if isinstance(x,str) and re.fullmatch(r'A-\d+',x.strip())][:6] if isinstance(raw_rep,list) else []
                if act=='supersede' and isinstance(aop.get('id'),str) and re.fullmatch(r'A-\d+',aop['id'].strip()):
                    if aop['id'].strip() not in rep_ids:
                        rep_ids.append(aop['id'].strip())
                raw_tk=str(aop.get('topic_key') or '').strip()[:40]
                raw_kws=save_store._clean_anchor_keywords(aop.get('keywords'))
                anote=memory_text(aop.get('note','') or '',f'memory.anchor_ops[{idx_op}].note',60,empty=True)
                parsed_anchor_ops.append({
                    'op':act,'kind':akind,'text':atxt,'importance':aimp,
                    **({'topic_key':raw_tk} if raw_tk else {}),
                    **({'keywords':raw_kws} if raw_kws else {}),
                    **({'replaces':rep_ids} if rep_ids else {}),
                    **({'note':anote} if anote else {}),
                    **({'entities':[str(x).strip() for x in aop['entities'] if isinstance(x,str) and x.strip()]} if isinstance(aop.get('entities'),list) else {}),
                    **({'known_by':[str(x).strip() for x in aop['known_by'] if isinstance(x,str) and x.strip()]} if isinstance(aop.get('known_by'),list) else {}),
                    **({'private_host':True} if aop.get('private_host') is True else {}),
                })
            elif act=='update':
                aid=str(aop.get('id') or '').strip()
                if not re.fullmatch(r'A-\d+',aid):
                    raise rr.RoundError(f'memory.anchor_ops[{idx_op}].id须为A-编号')
                atxt=memory_text(aop.get('text',''),f'memory.anchor_ops[{idx_op}].text',110,empty=False)
                upd={'op':'update','id':aid,'text':atxt}
                if type(aop.get('importance')) is int and 1<=aop['importance']<=5:
                    upd['importance']=aop['importance']
                if isinstance(aop.get('topic_key'),str) and aop['topic_key'].strip():
                    upd['topic_key']=aop['topic_key'].strip()[:40]
                raw_kws=save_store._clean_anchor_keywords(aop.get('keywords'))
                if raw_kws:
                    upd['keywords']=raw_kws
                if isinstance(aop.get('add_known_by'),list):
                    upd['add_known_by']=[str(x).strip() for x in aop['add_known_by'] if isinstance(x,str) and x.strip()]
                parsed_anchor_ops.append(upd)
            elif act=='share':
                sh_ids=[]
                if isinstance(aop.get('id'),str) and re.fullmatch(r'A-\d+',aop['id'].strip()):
                    sh_ids.append(aop['id'].strip())
                if isinstance(aop.get('ids'),list):
                    for rid in aop['ids']:
                        if isinstance(rid,str) and re.fullmatch(r'A-\d+',rid.strip()) and rid.strip() not in sh_ids:
                            sh_ids.append(rid.strip())
                if not sh_ids:
                    raise rr.RoundError(f'memory.anchor_ops[{idx_op}] share须提供至少一个A-编号')
                add_kb=[str(x).strip() for x in (aop.get('add_known_by') or []) if isinstance(x,str) and x.strip()] if isinstance(aop.get('add_known_by'),list) else []
                parsed_anchor_ops.append({'op':'share','ids':sh_ids[:8],'add_known_by':add_kb})
            else:
                aid=str(aop.get('id') or '').strip()
                if not re.fullmatch(r'A-\d+',aid):
                    raise rr.RoundError(f'memory.anchor_ops[{idx_op}].id须为A-编号')
                anote=memory_text(aop.get('note','') or '',f'memory.anchor_ops[{idx_op}].note',60,empty=True)
                parsed_anchor_ops.append({'op':'resolve','id':aid,**({'note':anote} if anote else {})})
    raw_cd=mem_raw_obj.get('chronicle_digest')
    parsed_chronicle_digest=None
    if raw_cd not in (None,''):
        if not isinstance(raw_cd,dict):
            raise rr.RoundError('memory.chronicle_digest须为对象或空字符串')
        rr._keys(raw_cd,{'public','views'},'memory.chronicle_digest')
        pub_txt=memory_text(raw_cd.get('public','') or '','memory.chronicle_digest.public',280,empty=True)
        views_raw=raw_cd.get('views')
        clean_views={}
        if views_raw not in (None,''):
            if not isinstance(views_raw,dict):
                raise rr.RoundError('memory.chronicle_digest.views须为对象')
            for vk,vv in views_raw.items():
                if vk in save_store._VALID_MEMORY_ACTORS and isinstance(vv,str) and vv.strip():
                    clean_views[vk]=memory_text(vv,f'memory.chronicle_digest.views.{vk}',140,empty=False)
        if pub_txt or clean_views:
            parsed_chronicle_digest={'public':pub_txt,'views':clean_views}
    raw_ed=mem_raw_obj.get('era_digest')
    parsed_era_digest=None
    if raw_ed not in (None,''):
        if not isinstance(raw_ed,dict):
            raise rr.RoundError('memory.era_digest须为对象或空字符串')
        rr._keys(raw_ed,{'public','views'},'memory.era_digest')
        ep_txt=memory_text(raw_ed.get('public','') or '','memory.era_digest.public',320,empty=True)
        eviews_raw=raw_ed.get('views')
        eclean_views={}
        if eviews_raw not in (None,''):
            if not isinstance(eviews_raw,dict):
                raise rr.RoundError('memory.era_digest.views须为对象')
            for vk,vv in eviews_raw.items():
                if vk in save_store._VALID_MEMORY_ACTORS and isinstance(vv,str) and vv.strip():
                    eclean_views[vk]=memory_text(vv,f'memory.era_digest.views.{vk}',180,empty=False)
        if ep_txt or eclean_views:
            parsed_era_digest={'public':ep_txt,'views':eclean_views}
    parsed_mem_tags=[str(t).strip()[:16] for t in (mem_raw_obj.get('tags') or []) if isinstance(t,str) and t.strip()][:6] if isinstance(mem_raw_obj.get('tags'),list) else []
    _protect_thoughts(body['messages'],[clean_fact,parsed_mem_tags,(parsed_chronicle_digest or {}).get('public'),
                        *(((parsed_chronicle_digest or {}).get('views') or {}).values()),
                        (parsed_era_digest or {}).get('public'),
                        *(((parsed_era_digest or {}).get('views') or {}).values()),
                        *parsed_anchor_ops,
                        body.get('decision'),body.get('handoff')])
    parsed_memory_payload={
        'fact':clean_fact,'anchor_ops':parsed_anchor_ops,'chronicle_digest':parsed_chronicle_digest,
        'era_digest':parsed_era_digest,'tags':parsed_mem_tags,
        'fact_limit':fact_limit,'anchor_ops_limit':anchor_ops_limit,
    }
    engine=rr._engine(Path(root),Path(root))
    memory_raw=files[rr.FILES[0]].decode('utf-8')
    bundle_st, _, _ = save_store.load_bundle(Path(root), files)
    intl_now = bundle_st.get('intimate') or save_store.default_intimate()
    intimate_mode = bool(intl_now.get('scene_active'))
    presence=engine.parse_presence_from_memory(memory_raw)
    origin_place=presence['徐志北']['location']
    op_res_move=body.get('operation') if isinstance(body.get('operation'),dict) and body['operation'].get('code')=='move_player' else None
    place=op_res_move.get('destination') if op_res_move else origin_place
    active_cast={n for n,info in presence.items() if n!='徐志北' and info['location']==place}
    if op_res_move and isinstance(op_res_move.get('companions'),list):
        origin_cast={n for n,info in presence.items() if n!='徐志北' and info['location']==origin_place}
        for comp in op_res_move['companions']:
            if isinstance(comp,str) and comp.strip() in origin_cast:
                active_cast.add(comp.strip())
    xcy_loc_res = save_store.effective_npc_location(bundle_st, '徐承邺')
    if xcy_loc_res in ('徐家主宅', '市中心顶层公寓') and xcy_loc_res == place:
        active_cast.add('徐承邺')
    elif xcy_loc_res == '外地' and ((place=='徐家主宅' and re.search(r'^徐承邺位置：\s*(?:徐家主宅|徐家住宅)\b',memory_raw,re.M))
            or (place=='市中心顶层公寓' and re.search(r'^徐承邺位置：\s*市中心顶层公寓\b',memory_raw,re.M))):
        active_cast.add('徐承邺')
    op_body = body.get('operation')
    remote_inspect_cast = set()
    if isinstance(op_body, dict) and op_body.get('code') == 'inspect_deployed':
        dep_list_res = (bundle_st.get('items') or {}).get('deployed') or []
        dev_res = next((d for d in dep_list_res if isinstance(d, dict) and d.get('id') == op_body.get('item_id')), None)
        is_remote_av = bool(
            dev_res and (
                save_store.device_channel(dev_res) in ('video', 'audio')
                or (
                    not dev_res.get('system_effect')
                    and dev_res.get('status') == '已部署'
                    and dev_res.get('category') == 'covert'
                    and re.search(r'摄像|镜头|监听|拾音|录音|偷拍', str(dev_res.get('name') or ''))
                )
            )
        )
        if is_remote_av:
            dev_loc_res = str(dev_res.get('location') or '')
            if dev_loc_res:
                for h_rem in save_store.HEROINES:
                    if str((presence.get(h_rem) or {}).get('location') or '') == dev_loc_res:
                        remote_inspect_cast.add(h_rem)
    grouped={key:[] if key=='host_events' else {} for key in engine._load_event_registry()['groups']}
    if not isinstance(value['events'],list) or len(value['events'])>40:
        raise rr.RoundError('事件须为最多40组的数组')
    ds09_tag=engine._event_tag('DS_09')
    ds14_tag=engine._event_tag('DS_14')
    ds15_tag=engine._event_tag('DS_15')
    ds16_tag=engine._event_tag('DS_16')
    ds17_tag=engine._event_tag('DS_17')
    consent_yes_tag=engine._event_tag('AFFECTION_14')
    _edge_hold_re=re.compile(r'临界点|临界边缘|摇摇欲坠|悬在|悬停|吊着.{0,8}呼吸|放慢半拍|不肯轻易给个痛快|差最后|险些|差点|停顿|蓄势|待发|憋住|忍住|没真泄|未泄|还没泄')
    _edge_hold_neg_re=re.compile(r'不再(?:悬停|吊着|放慢|憋着)|别(?:悬停|吊着|放慢)|不要(?:悬停|吊着|放慢)')
    _real_climax_re = getattr(engine, '_PEAK_STRICT_RE', re.compile(r'潮吹|泄身|高潮痉挛|迎向.{0,4}高潮|迎来.{0,4}高潮|攀上.{0,4}高潮|高潮迭起|高潮了|失控绝顶|彻底泄|绝顶喷'))
    _input_txt_res = str(body.get('input') or '')
    _input_edge_hold = bool(
        _edge_hold_re.search(_input_txt_res)
        and not _edge_hold_neg_re.search(_input_txt_res)
        and not _real_climax_re.search(_input_txt_res)
    )
    insomnia_targets=set()
    climax_held_targets=set()
    soft_sense_targets=set()
    scene_state = rr._validate_scene_state(
        value.get('scene_state'), active_cast, building_cast=active_cast,
        prose_text=visible_texts, player_input=str(body.get('input') or ''),
    ) if kind == 'action' else None
    after_room = _room_cast(active_cast, scene_state, intl_now, op_res_move)
    if op_res_move:
        present = list(after_room)
    else:
        # 仅当回合前房间名单已显式确认时才并入本幕参与名单；开局/跨夜/换地后 room_confirmed=False 时严禁回退整栋 active_cast 穿透隔离
        _room_known_pre = bool(intl_now.get('present_actors') or intl_now.get('room_confirmed'))
        before_room_p = [a for a in (intl_now.get('present_actors') or ()) if a in active_cast] if _room_known_pre else []
        present = [a for a in sorted(active_cast) if a in set(before_room_p) | set(after_room)]
    _cb_meta_res = (body.get('audit') or {}).get('cluster_batch') if isinstance(body.get('audit'), dict) else None
    _beat_bounds_res = []
    if isinstance(_cb_meta_res, dict) and isinstance(_cb_meta_res.get('beat_msg_counts'), list):
        _acc_b = 0
        for _cnt_b in _cb_meta_res['beat_msg_counts'][:-1]:
            if isinstance(_cnt_b, int) and _cnt_b > 0:
                _acc_b += _cnt_b
                _beat_bounds_res.append(_acc_b)
    _intimate_hint_res = bool(
        intimate_mode
        or (isinstance(scene_state, dict) and scene_state.get('intimate_active') is True)
        or (value.get('category') == 'C')
    )
    facts = engine.action_facts(
        body['messages'], present, player_input=body.get('input'),
        beat_boundaries=_beat_bounds_res or None,
        intimate_hint=_intimate_hint_res,
    ) if kind == 'action' else []
    interruption = ''
    if kind=='action':
        interruption = engine.interrupt_facts(intl_now,after_room,body['messages'],facts,bool(op_res_move),
                                              (scene_state or {}).get('sub_location'))
        if interruption and len(_split_cluster_inputs(body.get('input'))) > 1:
            later_touch = [r for r in facts if r.get('kind') == 'touch' and r.get('occurred') and r.get('result') == 'confirmed']
            if later_touch and max(int(r.get('message_index') or 0) for r in later_touch) >= max(1, len(body.get('messages') or []) - 2):
                interruption = ''
        if interruption:
            scene_state = scene_state or {}
            scene_state['intimate_active'] = False
            if interruption=='entry' or (interruption=='leave' and not scene_state.get('privacy')):
                scene_state['privacy'] = 'open_public'
    if kind=='pause':
        facts = engine.action_facts([],present,player_input='停一下')
        for row in facts:
            row['evidence']=body['input'][:80]
        _player_pause_facts('停一下',present,facts,bundle_st)
    if kind=='action':
        _relation_facts(body['messages'],present,active_cast,facts)
        _player_pause_facts(body.get('input'),present,facts,bundle_st)
        _player_contact_repair_facts(body.get('input'),body['messages'],present,facts,bundle_st)
    soft_adjustments=[]
    evidence_grades = {}
    consent_claims = {}
    admit_grades = {}
    workload_text='\n'.join(m['text'] for m in body['messages'] if m.get('kind') in ('narration','action'))
    workers, relieved=physical_work(engine,workload_text,present) if kind=='action' else (set(),set())
    tier = value['category']
    eff_priv_cl = str((scene_state or {}).get('privacy') or intl_now.get('privacy') or 'open_public')
    if (cluster_beat_count >= 2 and not intimate_mode and not interruption
            and tier in ('B', 'C')
            and eff_priv_cl != 'open_public'
            and '徐承邺' not in present
            and not any(_is_terminating_stop(r) for r in facts)):
        has_cluster_intimate_fact = any(
            r.get('kind') in ('touch', 'peak') and r.get('occurred') and r.get('result') == 'confirmed'
            and (r.get('kind') == 'peak' or int(r.get('rank') or 0) >= 2 or r.get('zone') in ('oral', 'chest', 'core'))
            for r in facts
        )
        if has_cluster_intimate_fact:
            intimate_mode = True
    for row in facts:
        if row['kind']=='touch' and row['result']=='confirmed':
            row['eligible'] = engine.permitted_contact(row,tier,intimate_mode)
    # Keep a disputed transfer out of event rewards before any lifecycle effects run.
    raw_ops = (op_body or {}).get('actions') or [op_body]
    for op in raw_ops:
        if not op or op['code']!='keepsake_action' or op.get('action_type') not in ('confront','use_intimate'):
            continue
        ks = next((k for k in intl_now['keepsakes'] if k['id']==op['keepsake_id']),None)
        if not ks or ks.get('sealed') or ks['owner'] not in present:
            raise rr.RoundError('珍藏不可用或本人不在场')
        owner = ks['owner']
        ks_tokens = _keepsake_name_tokens(ks.get('name', ''), ks.get('kind', ''))
        owner_short = owner[1:]
        present_h = [x for x in present if x in save_store.HEROINES]
        seen = False
        for m in body['messages']:
            if m.get('kind') not in ('narration', 'action'):
                continue
            stripped_ks_m = _KS_QUOTE_STRIP_RE.sub('', str(m.get('text') or ''))
            sents = [s.strip() for s in re.split(r'[。；！？\n]+', stripped_ks_m) if s.strip()]
            for i in range(len(sents)):
                win_no_q = '。'.join(sents[i:i + 2])
                if not any(tok in win_no_q for tok in ks_tokens):
                    continue
                if _KS_VERIFY_NEG_RE.search(win_no_q):
                    continue
                if (owner in win_no_q or owner_short in win_no_q or m.get('speaker') == owner or (len(present_h) == 1 and '她' in win_no_q)) and re.search(
                    r'看到|看见|看清|瞥见|认出|认得|发现|接过|接下|拿过|拿回|盯住|瞪大眼|递到.{0,4}眼前|亮出|掏出|穿回|套上|系上|缠上|递给',
                    win_no_q,
                ):
                    seen = True
                    break
            if seen:
                break
        if not seen:
            raise rr.RoundError('缺少本人实际看到或接过珍藏的依据')
    transfers = [op for op in raw_ops if op and op['code']=='transfer_item']
    inventory = {it['id']:it for it in bundle_st['items']['active']}
    uses = []
    for op in raw_ops:
        if op and op['code']=='use_item' and op['item_id'] in inventory:
            use = _target_item_result(engine,op,inventory[op['item_id']],body['messages'],present,facts)
            if use:
                uses.append(use)
    gift_outcomes = []
    batch_transfer_cands = [
        {
            'id': str(op.get('item_id') or '').strip(),
            'name': inventory.get(op['item_id'], {}).get('name', ''),
            'recipient': op.get('recipient'),
        }
        for op in transfers
    ]
    for op in transfers:
        name = inventory.get(op['item_id'],{}).get('name','')
        same_rec_cands = [c for c in batch_transfer_cands if c['recipient'] == op['recipient']]
        repeated = len(same_rec_cands) > 1
        gift_outcomes.append(_gift_outcome(
            op, scene_state, {}, body['messages'],
            item_name=name,
            require_name=repeated,
            present=present,
            candidates=same_rec_cands if repeated else None,
        ))
    rejected_keepsakes = []
    if scene_state:
        if scene_state.get('keepsake_adds'):
            raw_ks_before = list(scene_state['keepsake_adds'])
            kept_ks = _verified_keepsakes(raw_ks_before, body['messages'], present, player_location=place)
            kept_keys = {(k.get('owner'), k.get('name')) for k in kept_ks if isinstance(k, dict)}
            rejected_keepsakes = [
                {'owner': str(k.get('owner') or ''), 'name': str(k.get('name') or '')}
                for k in raw_ks_before
                if isinstance(k, dict) and (k.get('owner'), k.get('name')) not in kept_keys
            ]
            scene_state['keepsake_adds'] = kept_ks
        if 'body_acts' in scene_state:
            scene_state['body_acts'] = engine.infer_body_acts_from_prose('',{},scene_state['body_acts'],facts=facts)
        _term_stop_h = {r['heroine'] for r in facts if _is_terminating_stop(r)}
        _player_term_stop = any(_is_terminating_stop(r) and (r.get('player_pause') or r.get('message_index') is None) for r in facts)
        _active_intim_targets = {
            r['heroine'] for r in facts
            if r.get('kind') == 'touch' and r.get('occurred') and r.get('result') == 'confirmed'
            and r.get('eligible', True) and (r.get('stim') or r.get('zone'))
        } - _term_stop_h
        if _player_term_stop or (_term_stop_h and not _active_intim_targets):
            scene_state['intimate_active'] = False
        elif not intimate_mode and not any(r.get('eligible') and (r.get('stim') or r.get('zone')) for r in facts):
            scene_state.pop('intimate_active',None)
    core_code_by_tag = {
        engine._event_tag(eid): eid
        for eid in ('SHAME_03', 'SHAME_04', 'SHAME_05', 'SHAME_06', 'SHAME_07',
                    'DEPRAVITY_04', 'DEPRAVITY_05', 'DEPRAVITY_06', 'DEPRAVITY_07', 'DEPRAVITY_08',
                    'DS_17', 'AFFECTION_01')
    }
    rejected_core_events = []
    cond_scene_res = str(((value.get('conditions') or {}) if isinstance(value.get('conditions'), dict) else {}).get('scene') or '')
    prev_loc_res = str(((bundle_st.get('presence') or {}).get('徐志北') or {}).get('location') or '')
    scene_moved_res = bool((cond_scene_res and prev_loc_res and cond_scene_res != prev_loc_res) or (scene_state and scene_state.get('intimate_active') is False))
    aff_derived_only_tags = {engine._event_tag('AFFECTION_07'), engine._event_tag('AFFECTION_13')}
    dep_derived_only_tags = {engine._event_tag('DEPRAVITY_03')}
    shame_first_cp_tag = engine._event_tag('SHAME_07')
    shame_reg_cp_tag = engine._event_tag('SHAME_06')
    dep_unlock_priority_tags = {engine._event_tag(f'DEPRAVITY_{n:02d}') for n in (4, 5, 6)}
    for event in value['events']:
        rr._keys(event,{'group','target','tags','evidence'},'event',{'group','target','tags','evidence'})
        group=event['group'];target=event['target'];tags=list(event['tags'])
        if not isinstance(tags,list) or not tags or not all(isinstance(t,str) for t in tags):raise rr.RoundError('事件标签须为非空文本数组')
        if group not in grouped or (group=='host_events' and target!='系统宿主'):
            valid_grps = '/'.join(grouped.keys())
            raise rr.RoundError(
                f'事件组或宿主目标无效：group={group}, target={target}（group 须为英文事件组名：{valid_grps}，严禁把中文标签名填入 group；host_events 的 target 固定为"系统宿主"）'
            )
        if group=='vigilance_events':
            if target not in engine.VIGILANCE_TARGETS:
                valid_vig = '/'.join(engine.VIGILANCE_TARGETS)
                raise rr.RoundError(
                    f'监视事件目标无效：{target}（vigilance_events.target 只能填被徐承邺监视的对象：{valid_vig}，严禁填监视者徐承邺本人；若正文仅口头提及徐承邺且无实质警惕增减，请直接删除该条事件）'
                )
        elif group in ('depravity_events', 'shame_events', 'ds_events', 'affection_events') and target == '徐承邺':
            raise rr.RoundError(f'徐承邺为男性对手，无女主情感/羞耻/堕落/生理面板；{group} 的 target 须填在场女主姓名（沈知韫/苏婉青/徐念薇），若本幕无女主对应变化请删除该条事件')
        elif target!='系统宿主' and target not in active_cast and target not in remote_inspect_cast:
            valid_cast = '、'.join(sorted(set(active_cast) | set(remote_inspect_cast))) or '无'
            raise rr.RoundError(f'事件对象不在本段实际场内：{target}（当前合法在场角色：{valid_cast}；请核对target或删除场外人物事件）')
        if target in remote_inspect_cast and target not in present and group in ('affection_events', 'depravity_events', 'shame_events', 'ds_events'):
            remote_allowed = {
                engine._event_tag('DS_18'),
                engine._event_tag('DEPRAVITY_10'),
                engine._event_tag('SHAME_20'),
            }
            bad_remote_tags = [t for t in tags if t not in remote_allowed]
            if bad_remote_tags:
                raise rr.RoundError(f'远程监控仅允许结算自渎/暗涌类标签，严禁对不在场角色 {target} 结算直接接触事件：{bad_remote_tags}')
        rr._text(event['evidence'],'event.evidence',1200)
        require_visible = (
            group == 'vigilance_events'
            or (group == 'affection_events' and engine._event_tag('AFFECTION_01') in tags)
        )
        ev_haystack = visible_texts if require_visible else texts
        if not _evidence_matches(event['evidence'],ev_haystack,allow_subtext=not require_visible):
            if require_visible:
                raise rr.RoundError('监视或明确阻止侵犯事件必须引用本段实际可见正文（严禁以未说出口的 [T:] 心声作依据）')
            raise rr.RoundError('事件必须引用本段实际正文，不以选项或计划作已发生依据（请从 foreground_messages 的 text 中原样逐字截取子串作为 evidence）')
        # P0-4：先剥离引擎独占派生标签与非计分同意信号，再执行组内预算截断，防止挤占合法加分或破锁名额
        if group=='affection_events':
            if consent_yes_tag in tags and target in save_store.HEROINES:
                consent_claims.setdefault(target, str(event.get('evidence') or ''))
            pre_filtered = [t for t in tags if t != consent_yes_tag and t not in aff_derived_only_tags]
            dropped_derived = [t for t in tags if t in aff_derived_only_tags]
            if dropped_derived:
                soft_adjustments.append(dict(scope='evidence', target=target, level='info',
                    text=f'{target} 引擎派生标签「{"、".join(dropped_derived)}」改由事实自动结算，不占模型标签预算'))
            aff06_tag_res = engine._event_tag('AFFECTION_06')
            if aff06_tag_res in pre_filtered and target in save_store.HEROINES:
                cur_aff_res = int(((bundle_st.get('panels') or {}).get(target) or {}).get('好感', 0) or 0)
                aff06_cut_res = int(engine._event_param('AFFECTION_06', 'cur_aff_01') or 80)
                if cur_aff_res >= aff06_cut_res:
                    pre_filtered = [t for t in pre_filtered if t != aff06_tag_res]
                    soft_adjustments.append(dict(
                        scope='affection', target=target, level='info',
                        text=f'{target} 好感已达高段({cur_aff_res}≥{aff06_cut_res})，「{aff06_tag_res}」不再加分，已移出预算避免挤占有效槽位',
                    ))
            tags = pre_filtered
            if not tags:
                continue
        if group=='depravity_events':
            dropped_dep_derived = [t for t in tags if t in dep_derived_only_tags]
            if dropped_dep_derived:
                soft_adjustments.append(dict(scope='evidence', target=target, level='info',
                    text=f'{target} 引擎派生标签「{"、".join(dropped_dep_derived)}」改由首次内射自动结算，不占模型标签预算'))
                tags = [t for t in tags if t not in dep_derived_only_tags]
            if not tags:
                continue
            # 破锁标签优先置顶，避免在预算裁剪中被普通渐进标签挤掉
            tags = sorted(tags, key=lambda t: 0 if t in dep_unlock_priority_tags else 1)
        if group=='shame_events':
            if shame_first_cp_tag in tags:
                # 由首次内射自动升级 SHAME_06 → SHAME_07；剥离 SHAME_07 防占预算，若未同时报 SHAME_06 则置顶转为 SHAME_06 承接首次派生
                tags = [t for t in tags if t != shame_first_cp_tag]
                if shame_reg_cp_tag not in tags:
                    tags.insert(0, shame_reg_cp_tag)
                soft_adjustments.append(dict(scope='evidence', target=target, level='info',
                    text=f'{target} 引擎派生标签「{shame_first_cp_tag}」改由首次内射自动升级结算，不占模型标签预算'))
            # 先做 C烈度 最强互斥去重并将内外射/高危里程碑置顶，再进入预算裁剪，防冗余 C烈度 挤掉内射
            c_lv_pre = [engine._event_tag(f'SHAME_{n:02d}') for n in range(1, 5)]
            strongest_c_pre = next((t for t in reversed(c_lv_pre) if t in tags), None)
            if strongest_c_pre is not None:
                tags = [t for t in tags if t not in c_lv_pre or t == strongest_c_pre]
            shame_rel_prio = {shame_reg_cp_tag, engine._event_tag('SHAME_05')}
            shame_hi_prio = {engine._event_tag(eid) for eid in ('SHAME_08', 'SHAME_09', 'SHAME_14', 'SHAME_20')}
            tags = sorted(tags, key=lambda t: 0 if t in shame_rel_prio else (1 if t == strongest_c_pre else (2 if t in shame_hi_prio else 3)))
        # P0：先于 _admit_tags 执行临界悬停降级（DS_17 -> DS_16）与 climax_held_targets 登记，避免 DS_17 先被 has_peak 删空导致死链
        if group == 'ds_events' and target in save_store.HEROINES:
            ev_txt_clx = str(event.get('evidence') or '')
            has_peak_target = any(r['kind'] == 'peak' and r['occurred'] and r['heroine'] == target for r in facts)
            _lit_clx_res = getattr(engine, '_LITERARY_CLIMAX_CUE_RE', None)
            _ev_clx_no_mod = engine._PEAK_HARMLESS_MOD_RE.sub('', ev_txt_clx)
            _peak_res_re2 = getattr(engine, '_PEAK_RESIDUAL_PHRASE_RE', None)
            if _peak_res_re2 is not None:
                _ev_clx_no_mod = _peak_res_re2.sub('', _ev_clx_no_mod)
            _ev_clx_neg = bool(
                engine._PEAK_NON_SEX_RE.search(_ev_clx_no_mod)
                or _CLIMAX_NEG_RE.search(_ev_clx_no_mod)
            )
            has_real_clx_ev = bool(
                has_peak_target
                or (
                    not _ev_clx_neg
                    and (
                        _real_climax_re.search(_ev_clx_no_mod)
                        or (_lit_clx_res is not None and _lit_clx_res.search(_ev_clx_no_mod))
                    )
                )
            )
            ev_edge_hold = bool(
                (_edge_hold_re.search(ev_txt_clx) and not _edge_hold_neg_re.search(ev_txt_clx))
                or _input_edge_hold
            )
            if ev_edge_hold and not has_real_clx_ev:
                if ds17_tag in tags:
                    tags = [t for t in tags if t != ds17_tag]
                    if ds16_tag not in tags:
                        tags.append(ds16_tag)
                    climax_held_targets.add(target)
                elif any(t in tags for t in (ds14_tag, ds15_tag, ds16_tag)):
                    climax_held_targets.add(target)
            elif ds17_tag not in tags and not has_real_clx_ev and any(t in tags for t in (ds14_tag, ds15_tag, ds16_tag)):
                # 正文实泄为主权：全档位(含C档)未报 DS_17 且无实泄时触顶默认稳锁 99% 悬停，不越权强制代演绝顶清算
                climax_held_targets.add(target)
        ev_grades = {}
        vig_pos_res = str(((bundle_st.get('vigilance') or {}).get('位置')) or '外地').strip()
        xcy_abroad_res = (vig_pos_res in ('', '外地')) and ('徐承邺' not in active_cast)
        _soft_sense_before = set(soft_sense_targets)
        _turn_sens_lv_t = 0
        _turn_clx_or_cp_t = False
        if target in save_store.HEROINES:
            _ab_t = ((bundle_st.get('buffs') or {}).get('actors') or {}).get(target) or []
            _sub_t = str((scene_state or {}).get('sub_location') or intl_now.get('sub_location') or '')
            _zlv_t = engine.collect_sensual_zone_level(bundle_st, location=place, sub_location=_sub_t) if hasattr(engine, 'collect_sensual_zone_level') else 0
            _al_t, _ = engine.collect_passive_aura_map(bundle_st, active_cast=[target], location=place, sub_location=_sub_t) if hasattr(engine, 'collect_passive_aura_map') else ({}, {})
            _turn_sens_lv_t = int(engine._sensual_buff_level(_ab_t, aroma_active=_al_t.get(target, 0), zone_level=_zlv_t) or 0) if hasattr(engine, '_sensual_buff_level') else 0
            # 仅依据物理实证（peak / 实证内射），绝不盲信未审核原始 value['events']
            _turn_clx_or_cp_t = bool(
                any(r.get('heroine') == target and r.get('kind') == 'peak' and r.get('occurred') for r in facts)
                or (hasattr(engine, 'prose_has_internal_release') and engine.prose_has_internal_release(body['messages'], target, facts=facts, active_cast=present))
            )
        admitted = _admit_tags(
            engine, tags, target, event['evidence'], facts, tier, intimate_mode,
            grade_out=ev_grades, moved=scene_moved_res, interrupted=bool(interruption),
            scene_text=visible_texts, xcy_abroad=xcy_abroad_res, messages=body['messages'],
            soft_sense_out=soft_sense_targets if group == 'ds_events' else None,
            held_out=climax_held_targets if group == 'ds_events' else None,
            adjust_notes=soft_adjustments,
            scene_state=scene_state,
            active_sensual_lv=_turn_sens_lv_t,
            has_turn_climax_or_cp=_turn_clx_or_cp_t,
            active_cast=present,
        )
        if group=='shame_events':
            admitted = _weaken_b_grade_c(engine, admitted, ev_grades, target, soft_adjustments)
        if any(g == 'B' for g in ev_grades.values()):
            evidence_grades[target] = 'B'
        elif ev_grades and target in save_store.HEROINES and target not in evidence_grades:
            evidence_grades.setdefault(target, 'A')
        if not _evidence_matches(event['evidence'],visible_texts,allow_subtext=True):
            _has_vis_touch_t = any(
                r.get('kind') == 'touch' and r.get('occurred') and r.get('heroine') == target
                for r in facts
            )
            _strip_hidden_sh = {engine._event_tag('SHAME_19')}
            if not _has_vis_touch_t:
                _strip_hidden_sh.add(engine._event_tag('SHAME_01'))
            admitted = [t for t in admitted if t not in _strip_hidden_sh]
        if group=='affection_events' and (intl_now['afterglow_window'].get(target) or {}).get('turns'):
            # Afterglow care has a single credit path; allow gentle post-intimate wiping/tending quotes too.
            _aftercare_prose_ok = bool(re.search(
                r'安抚|安慰|宽慰|开解|轻哄|擦拭|拭净|擦净|穿好|穿戴|盖好|披肩|温存|轻吻.{0,6}(?:额|鬓|颊)|摩挲.{0,6}(?:肩|背)',
                event['evidence'],
            ))
            if any(r['kind']=='care' and r['heroine']==target for r in facts) or not _aftercare_prose_ok:
                admitted = [t for t in admitted if t!=engine._event_tag('AFFECTION_03')]
        if (group in ('affection_events','depravity_events','shame_events','ds_events') and target in save_store.HEROINES
                and target not in present and target not in remote_inspect_cast):
            admitted = []
        disputed = [g for g in gift_outcomes if not g['transferred'] and target in (g['recipient'],'系统宿主')]
        if any(g['item_name'] in event['evidence'] or re.search(r'礼物|礼盒|收下|接过|退回|拒收|赠送|送给',event['evidence']) for g in disputed):
            blocked_tags = {engine._event_tag(eid) for eid in ('AFFECTION_03','AFFECTION_06','AFFECTION_12',
                            'HOST_05','HOST_06','HOST_08','SHAME_19','DS_04')}
            admitted = [t for t in admitted if t not in blocked_tags]
        if group=='ds_events':
            evidence=event['evidence']
            visible=_evidence_matches(evidence,visible_texts,allow_subtext=False)
            if ((target in relieved or (_LABOR.search(evidence) and target not in workers))
                    and not _RESTLESS.search(evidence) and not re.search('奔波|久劳|情绪|加班',evidence)):
                admitted=[t for t in admitted if t!=ds09_tag]
            # Never grant a second night's recovery from the same sleep evidence.
            night = (visible and start is not None and end-start>=360 and sleep['kind']!='overnight'
                     and (start//1440 < end//1440 or start%1440 < 360) and 5 <= end%1440//60 <= 12
                     and _rest_evidence(body['messages'],evidence,_SLEEP,target))
            if not night:
                admitted=[t for t in admitted if t!=engine._event_tag('DS_13')]
            if (not visible or start is None or end-start<30 or sleep['kind']=='overnight'
                    or night or not _rest_evidence(body['messages'],evidence,_NAP,target)):
                admitted=[t for t in admitted if t!=engine._event_tag('DS_12')]
        if admitted != tags:
            dropped_now = [t for t in tags if t not in admitted]
            dropped_core_tags = [t for t in dropped_now if t in core_code_by_tag]
            if dropped_core_tags:
                rejected_core_events.append({
                    'group': group,
                    'target': target,
                    'dropped_tags': dropped_core_tags,
                    'dropped_codes': [core_code_by_tag[t] for t in dropped_core_tags],
                    'all_dropped': not admitted,
                })
            # 方案 A 软感官降噪：仅当本条事件实际触发了新增 soft_sense 或同通道 host_sense 时，不刷刺眼「不予结算」
            _gentle_sense_ch = {engine._event_tag('DS_01'): 1, engine._event_tag('DS_02'): 2}
            _host_sense_chs = {
                int(r.get('channel') or 0) for r in facts
                if r.get('kind') == 'host_sense' and r.get('heroine') == target
            }
            _soft_sense_absorbed = bool(
                group == 'ds_events'
                and dropped_now
                and set(dropped_now) <= set(_gentle_sense_ch.keys())
                and (
                    target in (soft_sense_targets - _soft_sense_before)
                    or all(_gentle_sense_ch[dt] in _host_sense_chs for dt in dropped_now)
                )
            )
            if not _soft_sense_absorbed:
                soft_adjustments.append(dict(scope='evidence',target=target,level='info',
                    text=f'{target} 本拍只结算有对应正文且符合档位的事件，已调整「{"、".join(tags)}」→「{"、".join(admitted) or "不予结算"}」'))
            tags = admitted
        if not tags:
            continue
        if group=='ds_events' and ds09_tag in tags and _RESTLESS.search(event['evidence']):
            insomnia_targets.add(target)
        if group=='affection_events' and consent_yes_tag in tags and target in save_store.HEROINES:
            consent_claims.setdefault(target, str(event.get('evidence') or ''))
        for t in tags:
            admit_grades[(group, target, t)] = ev_grades.get(t, 'A')
        if group=='host_events':
            for t in tags:
                if t not in grouped[group]:
                    grouped[group].append(t)
        else:
            bucket=grouped[group].setdefault(target,[])
            for t in tags:
                if t not in bucket:
                    bucket.append(t)
    # 按 (group, target) 聚合后统一执行组内预算裁剪，消除“合条 vs 拆条”导致的结算差异
    if grouped.get('host_events'):
        grouped['host_events'] = _tag_budget_trim('系统宿主', grouped['host_events'], soft_adjustments, 2)
    for _g_agg in ('affection_events', 'depravity_events', 'shame_events', 'ds_events', 'vigilance_events'):
        for _t_agg, _tlist_agg in list((grouped.get(_g_agg) or {}).items()):
            if not _tlist_agg:
                continue
            if _g_agg == 'ds_events':
                _trimmed_agg = _ds_tag_budget_trim(
                    engine, _t_agg, _tlist_agg, soft_adjustments,
                    axis_limit=2,
                    total_limit=5 if cluster_beat_count >= 3 else 4,
                    desire_limit=3 if cluster_beat_count >= 3 else 2,
                )
            else:
                _has_shame_rel_agg = (_g_agg == 'shame_events' and any(t in (shame_reg_cp_tag, engine._event_tag('SHAME_05')) for t in _tlist_agg))
                _per_g_lim = 3 if (_has_shame_rel_agg or (_g_agg in ('affection_events', 'depravity_events', 'shame_events') and cluster_beat_count >= 3)) else 2
                if _g_agg == 'depravity_events':
                    _tlist_agg = sorted(_tlist_agg, key=lambda t: 0 if t in dep_unlock_priority_tags else 1)
                elif _g_agg == 'shame_events':
                    _c_lv_a = [engine._event_tag(f'SHAME_{n:02d}') for n in range(1, 5)]
                    _strong_c_a = next((t for t in reversed(_c_lv_a) if t in _tlist_agg), None)
                    if _strong_c_a is not None:
                        _tlist_agg = [t for t in _tlist_agg if t not in _c_lv_a or t == _strong_c_a]
                    _sh_rel_p = {shame_reg_cp_tag, engine._event_tag('SHAME_05')}
                    _sh_hi_p = {engine._event_tag(eid) for eid in ('SHAME_08', 'SHAME_09', 'SHAME_14', 'SHAME_20')}
                    _tlist_agg = sorted(_tlist_agg, key=lambda t: 0 if t in _sh_rel_p else (1 if t == _strong_c_a else (2 if t in _sh_hi_p else 3)))
                _trimmed_agg = _tag_budget_trim(_t_agg, _tlist_agg, soft_adjustments, _per_g_lim)
            if _trimmed_agg:
                grouped[_g_agg][_t_agg] = _trimmed_agg
            else:
                grouped[_g_agg].pop(_t_agg, None)
    # 聚合裁剪后重算 insomnia_targets 与 evidence_grades，清除被裁掉标签的残留标记
    insomnia_targets &= {t for t, tl in (grouped.get('ds_events') or {}).items() if ds09_tag in (tl or ())}
    evidence_grades = {}
    for _g_eg, _val_eg in grouped.items():
        if _g_eg == 'host_events' or not isinstance(_val_eg, dict):
            continue
        for _t_eg, _tlist_eg in _val_eg.items():
            if not _tlist_eg or _t_eg not in save_store.HEROINES:
                continue
            _gs = [admit_grades.get((_g_eg, _t_eg, _tt), 'A') for _tt in _tlist_eg]
            if 'B' in _gs:
                evidence_grades[_t_eg] = 'B'
            elif _t_eg not in evidence_grades:
                evidence_grades[_t_eg] = 'A'
    # 若日常 A/B 回合的同拍官能道具被核验为 refused/unconfirmed 且目标无既有官能 Buff，则拦截其借道放行的日常越界标签
    if not intimate_mode and tier in ('A', 'B') and uses:
        _pre_actors_u = ((bundle_st.get('buffs') or {}).get('actors') or {})
        _failed_sensual_tgts = set()
        for _u_row in uses:
            if _u_row.get('result') not in ('refused', 'unconfirmed'):
                continue
            _utgt = str(_u_row.get('target') or '')
            if _utgt not in save_store.HEROINES:
                continue
            _pre_mods_u = {
                str(b.get('modifier') or '')
                for b in (_pre_actors_u.get(_utgt) or ())
                if isinstance(b, dict) and int(b.get('turns') or 0) > 0 and not b.get('spent')
            }
            if not (_pre_mods_u & {'remote_vibe', 'aphrodisiac_potent', 'sensory_lock', 'micro_tease'}):
                _failed_sensual_tgts.add(_utgt)
        if _failed_sensual_tgts:
            _ds04_u = engine._event_tag('DS_04')
            _sh19_u = engine._event_tag('SHAME_19')
            _aff12_u = engine._event_tag('AFFECTION_12')
            for _ft_h in _failed_sensual_tgts:
                _has_direct_flirt_t = any(
                    r.get('heroine') == _ft_h and r.get('kind') == 'touch' and r.get('occurred') and int(r.get('rank') or 0) >= 2
                    for r in facts
                )
                if not _has_direct_flirt_t:
                    if _ds04_u in (grouped['ds_events'].get(_ft_h) or ()):
                        grouped['ds_events'][_ft_h] = [t for t in grouped['ds_events'][_ft_h] if t != _ds04_u]
                        if not grouped['ds_events'][_ft_h]:
                            grouped['ds_events'].pop(_ft_h, None)
                    if tier == 'A' and _sh19_u in (grouped['shame_events'].get(_ft_h) or ()):
                        grouped['shame_events'][_ft_h] = [t for t in grouped['shame_events'][_ft_h] if t != _sh19_u]
                        if not grouped['shame_events'][_ft_h]:
                            grouped['shame_events'].pop(_ft_h, None)
                    if _aff12_u in (grouped['affection_events'].get(_ft_h) or ()) and not grouped['shame_events'].get(_ft_h):
                        grouped['affection_events'][_ft_h] = [t for t in grouped['affection_events'][_ft_h] if t != _aff12_u]
                        if not grouped['affection_events'][_ft_h]:
                            grouped['affection_events'].pop(_ft_h, None)
    # A directly observed peak survives omission of a redundant label, including during a hold.
    for row in facts:
        if row['kind']=='peak' and row['occurred'] and row['heroine'] in present:
            bucket=grouped['ds_events'].setdefault(row['heroine'],[])
            if ds17_tag not in bucket:
                bucket.append(ds17_tag)
            climax_held_targets.discard(row['heroine'])
            admit_grades[('ds_events', row['heroine'], ds17_tag)] = 'A'
    # 二段协同核验 scene_state.host_release：支持 release_fact 强证 + 已准入释放/吞精事件 + 亲密态行动/旁白文学释出句（严禁纯对话放行，时序化防事后 stop 倒杀）
    host_release_msg_idx = None
    if isinstance(scene_state, dict) and scene_state.get('host_release') is True:
        _fact_rel_rows = [r for r in facts if engine.release_fact(r)]
        _has_fact_rel = bool(_fact_rel_rows)
        if _has_fact_rel:
            _rel_f_idxs = [int(r['message_index']) for r in _fact_rel_rows if isinstance(r.get('message_index'), int)]
            if _rel_f_idxs:
                host_release_msg_idx = min(_rel_f_idxs)
        else:
            _rel_shame_tags = {engine._event_tag('SHAME_05'), engine._event_tag('SHAME_06'), engine._event_tag('SHAME_07')}
            _dep01_rel_tag = engine._event_tag('DEPRAVITY_01')
            _has_admitted_rel_tag = any(
                (set(grouped['shame_events'].get(h) or ()) & _rel_shame_tags)
                or (_dep01_rel_tag in (grouped['depravity_events'].get(h) or ()))
                for h in present if h in save_store.HEROINES
            )
            _has_stim_touch = any(
                r.get('kind') == 'touch' and r.get('result') == 'confirmed' and r.get('eligible', True)
                and r.get('stim') in ('core', 'service', 'external')
                for r in facts
            )
            _has_any_confirmed_touch = any(
                r.get('kind') == 'touch' and r.get('result') == 'confirmed' and r.get('eligible', True)
                for r in facts
            )
            _lit_rel_re = getattr(engine, '_LITERARY_HOST_RELEASE_RE', None)
            _neg_rel_re = getattr(engine, '_HOST_RELEASE_NEG_RE', None)
            _non_male_rel_re = getattr(engine, '_HOST_RELEASE_NON_MALE_RE', None)
            _has_pos_lit_rel = False
            _lit_rel_msg_idx = None
            if _lit_rel_re is not None:
                for _m_i_rel, _m_rel in enumerate(body['messages']):
                    # 仅扫描行动/旁白叙述，严禁纯口头台词放行 host_release
                    if not isinstance(_m_rel, dict) or _m_rel.get('kind') not in ('action', 'narration'):
                        continue
                    _m_txt_rel = str(_m_rel.get('text') or '')
                    for _rm in re.finditer(r'[^。；;！!？?\n]+([。；;！!？?\n]*)', _m_txt_rel):
                        _rcl_tail = _rm.group(1) or ''
                        _rcl_s = _rm.group(0)[:len(_rm.group(0)) - len(_rcl_tail)].strip()
                        if not _rcl_s or '？' in _rcl_tail or '?' in _rcl_tail:
                            continue
                        _rcl_clean = engine._PEAK_HARMLESS_MOD_RE.sub('', _rcl_s)
                        if (_lit_rel_re.search(_rcl_s)
                                and not (_neg_rel_re and _neg_rel_re.search(_rcl_clean))
                                and not engine._NOT_FACT.search(_rcl_clean)
                                and not (_non_male_rel_re and _non_male_rel_re.search(_rcl_s))):
                            _has_pos_lit_rel = True
                            _lit_rel_msg_idx = _m_i_rel
                            break
                    if _has_pos_lit_rel:
                        break
            if _lit_rel_msg_idx is None and _has_admitted_rel_tag:
                for _ev_r in (value.get('events') or ()):
                    if isinstance(_ev_r, dict) and (set(_ev_r.get('tags') or ()) & (_rel_shame_tags | {_dep01_rel_tag})):
                        _ev_r_idx = _locate_quote_msg_index(body['messages'], str(_ev_r.get('evidence') or ''))
                        if _ev_r_idx is not None:
                            _lit_rel_msg_idx = _ev_r_idx if _lit_rel_msg_idx is None else min(_lit_rel_msg_idx, _ev_r_idx)
            _hard_stops_for_rel = [
                r for r in facts
                if _is_terminating_stop(r) and r.get('occurred')
            ]
            if _lit_rel_msg_idx is not None:
                _any_stop_rel = any(
                    r.get('message_index') is None or int(r['message_index']) <= _lit_rel_msg_idx
                    for r in _hard_stops_for_rel
                )
            else:
                _any_stop_rel = bool(_hard_stops_for_rel)
            _ctx_rel_ok = bool(intimate_mode or tier == 'C') and not _any_stop_rel
            if _ctx_rel_ok and (_has_admitted_rel_tag or (_has_pos_lit_rel and (_has_stim_touch or (tier == 'C' and _has_any_confirmed_touch)))):
                host_release_msg_idx = _lit_rel_msg_idx
            else:
                scene_state.pop('host_release', None)
                soft_adjustments.append(dict(
                    scope='host_phys', target='系统宿主', level='info',
                    text='系统宿主 正文未见明确释放实证或存在寸止未射描述，已忽略 host_release 标记',
                ))
    if rejected_core_events:
        admitted_codes_by_target = {}
        for g_adm, val_adm in grouped.items():
            if g_adm == 'host_events' or not isinstance(val_adm, dict):
                continue
            for tgt_adm, tlist_adm in val_adm.items():
                aset = admitted_codes_by_target.setdefault(tgt_adm, set())
                for t_adm in (tlist_adm or ()):
                    c_adm = core_code_by_tag.get(t_adm)
                    if c_adm:
                        aset.add(c_adm)
        reconciled_rejected = []
        for ev_rec in rejected_core_events:
            tgt_rec = ev_rec.get('target') or ''
            adm_here = admitted_codes_by_target.get(tgt_rec, set())
            kept_codes = []
            kept_tags = []
            for c_drop, t_drop in zip(ev_rec.get('dropped_codes') or (), ev_rec.get('dropped_tags') or ()):
                if c_drop in adm_here:
                    continue
                if any((c_drop in cset) and bool(adm_here & cset) for cset, _, _ in _CORE_EVENT_CONFLICT_SPECS):
                    continue
                kept_codes.append(c_drop)
                kept_tags.append(t_drop)
            if kept_codes:
                reconciled_rejected.append({**ev_rec, 'dropped_codes': kept_codes, 'dropped_tags': kept_tags})
        rejected_core_events[:] = reconciled_rejected
    # 后置核验 SHAME_14：仅基于已通过准入校验的高潮/内射结果（不轻信原始未审核事件），过滤高潮/内射亲密或 L2/L3 催情当场的误报
    _sh14_post_tag = engine._event_tag('SHAME_14')
    _ds17_post_tag = engine._event_tag('DS_17')
    _cp_post_tags = {engine._event_tag('SHAME_06'), engine._event_tag('SHAME_07')}
    _ss_still_intl_post = bool(isinstance(scene_state, dict) and scene_state.get('intimate_active') is True)
    for _h14, _st14 in list(grouped['shame_events'].items()):
        if _sh14_post_tag not in _st14 or _h14 not in save_store.HEROINES:
            continue
        _admitted_clx_or_cp = bool(
            _ds17_post_tag in (grouped['ds_events'].get(_h14) or ())
            or bool(set(_st14) & _cp_post_tags)
        )
        if not _admitted_clx_or_cp:
            continue
        _ab14 = ((bundle_st.get('buffs') or {}).get('actors') or {}).get(_h14) or []
        _sub14 = str((scene_state or {}).get('sub_location') or intl_now.get('sub_location') or '')
        _zlv14 = engine.collect_sensual_zone_level(bundle_st, location=place, sub_location=_sub14) if hasattr(engine, 'collect_sensual_zone_level') else 0
        _al14, _ = engine.collect_passive_aura_map(bundle_st, active_cast=[_h14], location=place, sub_location=_sub14) if hasattr(engine, 'collect_passive_aura_map') else ({}, {})
        _slv14 = int(engine._sensual_buff_level(_ab14, aroma_active=_al14.get(_h14, 0), zone_level=_zlv14) or 0) if hasattr(engine, '_sensual_buff_level') else 0
        if _ss_still_intl_post or intimate_mode or _slv14 >= 2:
            _st14[:] = [t for t in _st14 if t != _sh14_post_tag]
            if not _st14:
                grouped['shame_events'].pop(_h14, None)
            soft_adjustments.append(dict(
                scope='shame', target=_h14, level='info',
                text=f'{_h14} 仍处高潮/内射亲密或催情催化余韵中，短暂慌乱善后不触发「{_sh14_post_tag}」羞耻大幅反弹',
            ))
    for who in sorted(workers):
        if bundle_st['panels'][who]['体力']<=15:
            raise rr.RoundError(f'{who}体力过低，不能承担高负荷劳动')
        tags=grouped['ds_events'].setdefault(who,[])
        if ds09_tag not in tags:
            tags.append(ds09_tag)
    for who,tags in list(grouped['ds_events'].items()):
        if engine._event_tag('DS_13') in tags:
            tags[:] = [t for t in tags if t!=engine._event_tag('DS_12')]
        if who in insomnia_targets or bundle_st['mechanics']['insomnia_applied'].get(who):
            tags[:] = [t for t in tags if t!=engine._event_tag('DS_13')]
        if not tags:
            grouped['ds_events'].pop(who)
    coy_eligible_set = set()
    initiated = _gate_relations(engine, grouped, facts, bundle_st, tier, intimate_mode, soft_adjustments,
                                messages=body['messages'], coy_eligible_out=coy_eligible_set)
    _cap_turn_tags(engine, grouped, admit_grades, soft_adjustments, limit=10 if cluster_beat_count >= 3 else 8)
    _derive_boundary_events(engine, grouped, facts, soft_adjustments)
    _derive_positive_events(engine, grouped, facts, bundle_st, int((bundle_st.get('runtime') or {}).get('action_index') or 0) + 1, soft_adjustments)
    consent_states = _derive_consent_states(engine, facts, body['messages'], present, initiated, bundle_st, grouped, yes_claims=consent_claims)
    settlement_disputes = _settlement_disputes(engine, grouped, facts, consent_states)
    if settlement_disputes:
        _resolve_settlement_disputes(engine, grouped, settlement_disputes, soft_adjustments,
                                     context={'messages': body['messages']})
    if kind=='action' and sleep['kind']=='none' and not op_res_move:
        _passive_facts(engine,bundle_st,body,present,facts,grouped,(scene_state or {}).get('privacy') or intl_now.get('privacy'),interruption,clock)
    # Keep one intensity per participant before lifecycle, first-time and economic effects.
    levels = [engine._event_tag(f'SHAME_{n:02d}') for n in range(1,5)]
    for who, tags in grouped['shame_events'].items():
        strongest = next((t for t in reversed(levels) if t in tags),None)
        grouped['shame_events'][who] = [t for t in tags if t not in levels or t==strongest]
    rr._validate_event_fields(Path(root),engine,grouped)
    if kind=='action':
        check_load(engine,bundle_st['panels'],facts,grouped)
    intel_used_raw=value.get('intel_used')
    intel_used=None
    if intel_used_raw not in (None,''):
        if kind!='action':
            raise rr.RoundError('免费系统操作不可消耗商业情报')
        if not isinstance(intel_used_raw,dict):
            raise rr.RoundError('intel_used须为对象或空值')
        rr._keys(intel_used_raw,{'id','target','evidence'},'intel_used',{'id','target','evidence'})
        iid=intel_used_raw['id'];itarget=intel_used_raw['target']
        rr._text(intel_used_raw['evidence'],'intel_used.evidence',500)
        if not _evidence_matches(intel_used_raw['evidence'],visible_texts,allow_subtext=False):
            raise rr.RoundError('情报使用必须引用本段实际可见正文依据（不可仅引用未说出口心声）')
        catalog=load_intel_catalog(root,optional=False)
        item_cfg=next((x for x in catalog['items'] if x['id']==iid),None)
        if item_cfg is None:
            raise rr.RoundError('商业情报ID未登记：'+str(iid))
        istate=parse_intel_block(memory_raw)
        if iid not in istate['held']:
            raise rr.RoundError('宿主当前未持有该商业情报：'+str(iid))
        if itarget not in item_cfg['effects']:
            raise rr.RoundError(f'情报 {iid} 不支持作用于目标 {itarget}')
        remote_xu_ok = (
            itarget == '徐承邺'
            and bool(re.search(r'电话|致电|通话|语音|邮件|发去|发给|传话|转告|消息|短信|微信|放风|递话|联系|约谈|截胡|亮牌', intel_used_raw['evidence']))
        )
        if itarget not in present and not remote_xu_ok:
            raise rr.RoundError('情报作用对象不在本段实际场内：'+str(itarget))
        if iid=='INTEL-002' and not _su_exposure(body['messages'],intel_used_raw['evidence']):
            raise rr.RoundError('揭穿眼线身份须引用徐志北向苏婉青当面亮明此事的可见原句')
        intel_used={'id':iid,'target':itarget,'evidence':intel_used_raw['evidence'],'item':item_cfg}
    if not isinstance(value['items'],list) or len(value['items'])>8:
        raise rr.RoundError('道具增量须为数组')
    items_raw=(files.get(rr.FILES[1]) or b'').decode('utf-8')
    effective_items,_=_filter_operation_duplicate_items(
        value['items'], body.get('operation'), items_raw=items_raw, engine=engine
    )
    if kind in ('item','pause') and ((runtime['clock'] is not None and clock!=runtime['clock']) or sleep['kind']!='none'):
        raise rr.RoundError('恢复与暂停不推进游戏时间或睡眠')
    if kind=='pause' and not is_pause(body['input'],op_body):
        raise rr.RoundError('暂停不能附带其他操作')
    if kind=='item' and (not op_body or op_body.get('code')!='use_recovery_item'
            or op_body.get('item_id')!=cost['item']['item_id'] or op_body.get('quantity',1)!=cost['item']['quantity']):
        raise rr.RoundError('恢复道具与预扣记录不符')
    if kind!='action' and (value['events'] or value['task'] is not None or effective_items or intel_used is not None):
        raise rr.RoundError('免费系统操作不可附带额外数值事件、任务、情报消耗或物品奖励')
    if engine._event_tag('HOST_15') in grouped['host_events'] and sleep['kind']!='overnight':
        raise rr.RoundError('整夜恢复事件缺少实际整夜睡眠')
    forbidden={engine._event_tag('HOST_12'),engine._event_tag('HOST_13'),engine._event_tag('HOST_14'),engine._event_tag('HOST_15'),engine._event_tag('HOST_07')}
    grouped['host_events']=[tag for tag in grouped['host_events'] if tag not in forbidden and not str(tag).startswith('兑换道具_')]
    if kind=='action':
        if not isinstance(value['conditions'],dict):
            raise rr.RoundError('普通付费行动的resolution.conditions必须是完整对象，即使只作澄清或未移动；字段为intensity/effective_progress/scene/npc/action_changed/stress_signals/breakout_triggered，无NPC仅npc为null')
        try:rr._round_conditions(value['conditions'],grouped,intimate_mode=intimate_mode)
        except rr.RoundError as exc:raise rr.RoundError('resolution.conditions字段不符：'+str(exc)) from exc
        if value['conditions']['intensity']!=value['category']:
            raise rr.RoundError('有效行动烈度须与本次实际判档一致')
    elif value['conditions'] is not None:
        raise rr.RoundError('免费操作不推进有效行动计数')
    # 前置校验任务与道具，使格式/业务校验错误可由 allow_settlement_retry 自动纠正而非落入 apply_staged 崩溃
    if value['task'] is not None:
        task=value['task'];rr._keys(task,{'title','target','attr','value','tier','item_name','item_desc'},'task',{'title','target','attr','value','tier','item_desc'})
        rr._integer(task['value'],'task.value',0 if task.get('attr')=='羞耻' else 1)
        for key in ('title','target','attr','tier','item_desc'):
            rr._text(task[key],'task.'+key,300)
            if '|' in task[key]:
                raise rr.RoundError(f'任务字段 task.{key} 不能包含竖线分隔符 |')
        if task.get('item_name') is not None and str(task.get('item_name')).strip():
            rr._text(str(task['item_name']).strip(),'task.item_name',60)
            if '|' in str(task['item_name']):
                raise rr.RoundError('任务字段 task.item_name 不能包含竖线分隔符 |')
        task_baseline_mem = memory_raw
        if isinstance(reservation, dict) and reservation.get('before_memory'):
            try:
                task_baseline_mem = base64.b64decode(reservation['before_memory'], validate=True).decode('utf-8')
            except Exception:
                task_baseline_mem = memory_raw
        task_before=engine._parse_task_block(task_baseline_mem)
        if task_before and task_before.get('current') and task_before['current'].get('status')=='进行中':
            raise rr.RoundError('已有进行中任务，不能覆盖')
        su_85_unlocked = None
        if task.get('target') == '苏婉青' and task.get('attr') == '好感':
            su_aff_tags = (grouped.get('affection_events') or {}).get('苏婉青') or []
            if (
                engine._event_tag('AFFECTION_08') in su_aff_tags
                or engine._event_tag('AFFECTION_09') in su_aff_tags
            ):
                su_85_unlocked = True
            else:
                try:
                    su_85_unlocked = bool((bundle_st.get('mechanics') or {}).get('su_affection_85_unlocked', False))
                except Exception:
                    su_85_unlocked = False
        dep_caps_pf = (bundle_st.get('mechanics') or {}).get('depravity_unlocked_caps') if isinstance(bundle_st, dict) else None
        ok_t,err_t=engine._validate_task(task,task_baseline_mem,su_85_unlocked=su_85_unlocked,depravity_unlocked_caps=dep_caps_pf)
        if not ok_t:
            raise rr.RoundError(f'任务生成被拒绝：{err_t}')
    if kind=='action' and any(t.startswith('兑换道具_') for t in grouped['host_events']):
        points_now=engine._read_attr_value(memory_raw,'系统宿主','积分') or 0
        if sum(int(t.split('_')[1]) for t in grouped['host_events'] if t.startswith('兑换道具_'))>points_now:
            raise rr.RoundError('兑换积分不足，未接受道具或扣费')
    for item in effective_items:
        rr._keys(item,{'entry','evidence'},'item',{'entry','evidence'})
        rr._text(item['evidence'],'item.evidence',500)
        if not _evidence_matches(item['evidence'],visible_texts,allow_subtext=False):raise rr.RoundError('道具变更缺可见正文依据（严禁仅引用未说出口的 [T:] 心声或潜台词）')
        entry=item['entry'];rr._keys(entry,{'id','name','type','desc','quantity','status','location','target','duration','expire_rule','usage_record','remark','action','system_effect','giftable'},'item.entry',{'name','action'})
        for field,text in entry.items():
            if field=='quantity':rr._integer(text,'item.quantity',1)
            elif field=='giftable':
                if not isinstance(text,(bool,str)):raise rr.RoundError('道具giftable须为布尔或文本')
            elif not isinstance(text,str) or '\n' in text or '\r' in text:raise rr.RoundError('道具字段须为单行文本')
        if entry['action'] not in ('add','consume','update','archive'):raise rr.RoundError('道具动作无效')
        if entry.get('system_effect') and not VALID_SYSTEM_EFFECT_RE.fullmatch(entry['system_effect']):raise rr.RoundError('道具系统效果未登记')
        if str(entry.get('system_effect','')).startswith('buff:') and parse_buff_effect_v3(entry['system_effect'])['effect_id'] in ('inactive','physiology'):
            raise rr.RoundError('道具效果与作用对象不匹配')
        if entry['action']=='update':
            raise rr.RoundError('当前正式入口不允许任意覆写已有道具字段')
        if entry['action']=='add':
            if entry.get('id'):raise rr.RoundError('新增道具ID由执行器生成，不能覆盖已有编号')
            if engine._find_item_block(items_raw,name=entry['name']):raise rr.RoundError('同名道具增发须保留已有登记字段，当前不自动改写')
        else:
            original=engine._find_item_block(items_raw,item_id=entry.get('id',''))
            if original is None:raise rr.RoundError('道具增量未指向真实活跃ID')
            original_fields=engine._parse_item_block(original['block'])
            original_name=re.search(r'【道具名称】：([^\n]+)',original['block'])[1].strip()
            if entry['name']!=original_name:raise rr.RoundError('道具名称与真实ID不一致')
            if entry['action']=='consume' and entry.get('quantity',1)>engine._int_of(original_fields['数量'],0):raise rr.RoundError('道具消耗量超过库存')
            if entry.get('system_effect') and entry['system_effect']!=original_fields.get('系统效果',''):raise rr.RoundError('不能为已有物品臆造恢复效果')
    if kind=='action' and effective_items:
        additions_pre=sum(item['entry']['action']=='add' for item in effective_items)
        if additions_pre>0:
            purchases_pre=sum(t.startswith('兑换道具_') for t in grouped['host_events'])
            tb_pre=engine._parse_task_block(memory_raw)
            had_pend_pre=bool(tb_pre and (tb_pre.get('pending_items') or tb_pre.get('pending_item')))
            was_act_pre=bool(tb_pre and tb_pre.get('current') and tb_pre['current'].get('status')=='进行中')
            could_pend_pre=had_pend_pre or was_act_pre or (value['task'] is not None)
            if not purchases_pre and not could_pend_pre:
                raise rr.RoundError('新增道具缺已接受兑换或任务待发资格')
            if additions_pre>purchases_pre+int(could_pend_pre):
                raise rr.RoundError('新增道具组数超过实际兑换或任务待发资格')
    raw_ss_pre=files.get(save_store.SAVE_STATE_PATH)
    secrets_pre=()
    if raw_ss_pre:
        try:
            secrets_pre=tuple(((json.loads(raw_ss_pre.decode('utf-8')).get('mechanics') or {}).get('secrets_unlocked')) or ())
        except Exception:
            secrets_pre=()
    director_echo=_sanitize_director_echo(
        value.get('director_echo'),
        load_world_beats(root,optional=True),
        bundle_st.get('director') if isinstance(bundle_st.get('director'), dict) else parse_director_block(memory_raw),
        is_action=(kind=='action'),
        secrets_unlocked=secrets_pre,
    )
    tier_costs=active_costs(root,files)
    prov_vig_cost=max(0,int(cost.get('provisional_vigor_used') or 0))
    wager_vig_deducted=max(0,int(cost.get('wager_vigor_cost') or 0))
    un_deducted_prov_vigor=max(0,prov_vig_cost-wager_vig_deducted)
    guard=stamina_guard_info(root,files,provisional_vigor_used=un_deducted_prov_vigor)
    # 进亲密首拍防断电保底：若本轮已切入 intimate_active 且亲密耐力 >= 阈值，当轮扣费同样享有防断电保底，避免刚入亲密即体力归零卡休整
    if (
        not guard.get('active')
        and isinstance(scene_state, dict)
        and scene_state.get('intimate_active') is True
        and int(guard.get('vigor', 0) or 0) >= int(guard.get('min_vigor', 15) or 15)
    ):
        guard = {**guard, 'active': True, 'entry_turn': True}
    if cost.get('cluster_seal'):
        beat_count = max(1, int(cost.get('cluster_beat_count') or 1))
        prov_total = max(0, int(cost.get('provisional_stamina_used') or cost.get('total') or 0))
        single_cat_cost = tier_costs.get(value['category'], prov_total)
        if beat_count == 1:
            raw_final = single_cat_cost
        elif single_cat_cost * beat_count < prov_total:
            raw_final = max(0, single_cat_cost * beat_count)
        else:
            raw_final = max(prov_total, single_cat_cost)
        guarded_final = apply_stamina_floor(cost['before'], raw_final, guard) if kind == 'action' else 0
        final_cost = min(cost['total'], max(0, guarded_final))
    else:
        final_cost=apply_stamina_floor(cost['before'],tier_costs[value['category']],guard) if kind=='action' else 0
    if final_cost>cost['total']:
        raise rr.ConflictError('实际费用超过预扣，终止本次结算')
    conditions = copy.deepcopy(value['conditions'])
    if conditions and not any(grouped.values()):
        if (uses and len(uses)==len(raw_ops) and not any(u['result']=='applied' for u in uses)) or (value['events'] and soft_adjustments and not op_body) or (
            gift_outcomes and not any(g['transferred'] for g in gift_outcomes) and len(raw_ops)==len(transfers)
        ):
            conditions['effective_progress'] = False
    rejected_outcomes = {
        'gifts': [
            {'recipient': str(g.get('recipient') or ''), 'item_name': str(g.get('item_name') or ''), 'result': str(g.get('result') or '')}
            for g in gift_outcomes if isinstance(g, dict) and not g.get('transferred')
        ],
        'keepsakes': rejected_keepsakes,
        'core_events': rejected_core_events,
    }
    if check_memory_consistency and kind == 'action':
        conflict_reasons = _memory_text_contradicts_rejection(parsed_memory_payload.get('fact', ''), rejected_outcomes, engine)
        if conflict_reasons:
            raise rr.RoundError(
                '[memory_state_conflict] 记忆事实与后端驳回结果冲突（backend_rejection_reasons：'
                + '；'.join(conflict_reasons)
                + '）；请改写 resolution.memory.fact 与 anchor_ops，严禁将已驳回的事件或拒收赠礼写成既成事实'
            )
    return {'uses':uses,'gift_outcomes':gift_outcomes,'conditions':conditions,'runtime':runtime,'cost':cost,'refund':max(0,cost['total']-final_cost),'net':final_cost,
            'events':grouped,'clock':clock,'elapsed':0 if start is None else end-start,'sleep':sleep,
            'intel_used':intel_used,'director_echo':director_echo,'active_cast':sorted(active_cast),
            'insomnia_targets':sorted(insomnia_targets),'climax_held_targets':sorted(climax_held_targets),'soft_sense_targets':sorted(soft_sense_targets),'scene_state':scene_state,
            'intimate_mode':intimate_mode,'remote_cast':sorted(remote_inspect_cast),
            'stamina_guard':guard,'memory_payload':parsed_memory_payload,'soft_adjustments':soft_adjustments,
            'effective_items':effective_items,'facts':facts,'present':present,'after_room':after_room,'host_release_msg_idx':host_release_msg_idx,'initiated':initiated,'coy_eligible':sorted(coy_eligible_set),'interruption':interruption,
            'consent':consent_states,'evidence_grades':evidence_grades,'disputes':settlement_disputes,
            'rejected_outcomes':rejected_outcomes}


def panel_values(engine,text):
    current=text.split('▶ 上回合历史快照',1)[0]
    result={}
    for name in ('系统宿主','沈知韫','徐念薇','苏婉青','徐承邺'):
        match=re.search(r'^\['+re.escape(name)+r'\]([^\n]+)',current,re.M)
        if not match:continue
        for pair in re.finditer(r'(积分|经验值|体力|魅力|商业嗅觉|好感|堕落|欲望|羞耻|高潮|内射)\s+(-?\d+)',match[1]):result[(name,pair[1])]=int(pair[2])
        preg_m=re.search(r'怀孕\s+(True|False)',match[1])
        if preg_m:result[(name,'怀孕')]=(preg_m[1]=='True')
    return result


def collect_state_deltas(st_before, st_after, *, intimate_meta=None):
    """Compare pre/post save_state for player-visible non-panel numeric deltas and auxiliary state notes.

    Intentionally excludes hidden dark-box fields (npc_mind.resentment, last_shift_kind, vigilance 发现几率).
    """
    extra_changes = []
    notes = []
    sb = st_before if isinstance(st_before, dict) else {}
    sa = st_after if isinstance(st_after, dict) else {}
    ib = sb.get('intimate') if isinstance(sb.get('intimate'), dict) else {}
    ia = sa.get('intimate') if isinstance(sa.get('intimate'), dict) else {}

    # 1. Host intimate dual-pool (亲密耐力 / 宿主欲望)
    hpb = ib.get('host_phys') if isinstance(ib.get('host_phys'), dict) else {}
    hpa = ia.get('host_phys') if isinstance(ia.get('host_phys'), dict) else {}
    for key, label, default_val in (('vigor', '亲密耐力', 100), ('desire', '宿主欲望', 0), ('climax', '射精临界', 0)):
        old_v = int(hpb.get(key, default_val) if hpb.get(key) is not None else default_val)
        new_v = int(hpa.get(key, default_val) if hpa.get(key) is not None else default_val)
        if new_v != old_v:
            extra_changes.append({
                'target': '系统宿主',
                'attribute': label,
                'before': old_v,
                'after': new_v,
                'delta': new_v - old_v,
            })
    wb = ib.get('wetness') if isinstance(ib.get('wetness'), dict) else {}
    wa = ia.get('wetness') if isinstance(ia.get('wetness'), dict) else {}
    for hname in save_store.HEROINES:
        ow = int(wb.get(hname, 0) or 0)
        nw = int(wa.get(hname, 0) or 0)
        if nw != ow:
            extra_changes.append(dict(target=hname,attribute='湿润',before=ow,after=nw,delta=nw-ow))
        if nw >= 80 and ow < 80:
            notes.append({'level': 'milestone', 'text': f'{hname}生理反应升阶：泛滥湿透'})
        elif nw >= 50 and ow < 50:
            notes.append({'level': 'info', 'text': f'{hname}生理反应升阶：明显泛水'})

    # 2. Heroine 5-zone body development (口舌/纤手/胸乳/玉足/深处开发)
    bdb = ib.get('body_dev') if isinstance(ib.get('body_dev'), dict) else {}
    bda = ia.get('body_dev') if isinstance(ia.get('body_dev'), dict) else {}
    for hname in save_store.HEROINES:
        hb = bdb.get(hname) if isinstance(bdb.get(hname), dict) else {}
        ha = bda.get(hname) if isinstance(bda.get(hname), dict) else {}
        for z in save_store.BODY_ZONES:
            old_z = int(hb.get(z, 0) or 0)
            new_z = int(ha.get(z, 0) or 0)
            if new_z != old_z:
                zlabel = save_store.BODY_ZONE_LABELS.get(z, z) + '开发'
                extra_changes.append({
                    'target': hname,
                    'attribute': zlabel,
                    'before': old_z,
                    'after': new_z,
                    'delta': new_z - old_z,
                })

    # 3. Vigilance matrix (警惕 & 发现等级 & 徐承邺行踪; strictly NO hidden 发现几率)
    vb = sb.get('vigilance') if isinstance(sb.get('vigilance'), dict) else {}
    va = sa.get('vigilance') if isinstance(sa.get('vigilance'), dict) else {}
    vtb = vb.get('目标') if isinstance(vb.get('目标'), dict) else {}
    vta = va.get('目标') if isinstance(va.get('目标'), dict) else {}
    for tname in save_store.VIGILANCE_TARGETS:
        tb = vtb.get(tname) if isinstance(vtb.get(tname), dict) else {}
        ta = vta.get(tname) if isinstance(vta.get(tname), dict) else {}
        old_vig = int(tb.get('警惕', 0) or 0)
        new_vig = int(ta.get('警惕', 0) or 0)
        if new_vig != old_vig:
            extra_changes.append({
                'target': tname,
                'attribute': '警惕',
                'before': old_vig,
                'after': new_vig,
                'delta': new_vig - old_vig,
            })
        old_disc = int(tb.get('发现', 0) or 0)
        new_disc = int(ta.get('发现', 0) or 0)
        if new_disc != old_disc:
            extra_changes.append({
                'target': tname,
                'attribute': '发现等级',
                'before': old_disc,
                'after': new_disc,
                'delta': new_disc - old_disc,
            })
    old_pos = str(vb.get('位置') or vb.get('徐承邺位置') or '').strip()
    new_pos = str(va.get('位置') or va.get('徐承邺位置') or '').strip()
    if old_pos and new_pos and old_pos != new_pos:
        notes.append({
            'kind': 'vigilance_pos',
            'level': 'warn',
            'text': f'徐承邺行踪变化：{old_pos} → {new_pos}',
        })

    # 4. Newly mounted or refreshed persistent BUFFs (Schema v3: host / zones / actors) & expired notices
    bb = save_store.normalize_buffs_state(sb.get('buffs'))
    ba = save_store.normalize_buffs_state(sa.get('buffs'))
    old_host_map = {save_store.buff_source_key(b): int(b.get('turns') or 0) for b in bb['host']}
    for b in ba['host']:
        if b['turns'] > 0 and b['turns'] > old_host_map.get(save_store.buff_source_key(b),0):
            dlbl = save_store.BUFF_DOMAIN_LABELS.get(b.get('domain', ''), '')
            notes.append({
                'kind': 'buff',
                'level': 'info',
                'text': f"宿主生效法则：[{b['name']}]（{dlbl} · 剩 {b['turns']} 回合）",
            })
    old_zone_map = {save_store.buff_source_key(b): int(b.get('turns') or 0) for b in bb['zones']}
    for b in ba['zones']:
        zk = save_store.buff_source_key(b)
        if b['turns'] > 0 and (zk not in old_zone_map or b['turns'] > old_zone_map[zk]):
            loc_tag = b.get('location') or '当前场所'
            if b.get('sub_location'):
                loc_tag = f"{loc_tag}·{b['sub_location']}"
            notes.append({
                'kind': 'buff',
                'level': 'info',
                'text': f"房间法则生效（{loc_tag}）：[{b['name']}]（剩 {b['turns']} 回合）",
            })
    for hname in save_store.HEROINES:
        old_map = {save_store.buff_source_key(b): int(b.get('turns') or 0) for b in (bb['actors'].get(hname) or [])}
        for b in (ba['actors'].get(hname) or []):
            bname = str(b['name'])
            turns = int(b.get('turns') or 0)
            if turns > 0 and turns > old_map.get(save_store.buff_source_key(b),0):
                notes.append({
                    'kind': 'buff',
                    'level': 'info',
                    'text': f'{hname} 生效状态：[{bname}]（剩 {turns} 回合）',
                })
    for eb in (sa.get('just_expired_buffs') or []):
        if isinstance(eb, dict) and eb.get('name'):
            who_tag = eb.get('target') or ('宿主' if eb.get('scope') == 'host' else '房间环境')
            notes.append({
                'kind': 'buff_expired',
                'level': 'info',
                'text': f"⌛ 状态已消退：{who_tag} · [{eb['name']}]",
            })

    # Private rolls and deadlines never enter public settlement.
    mb, ma = sb.get('mechanics') or {}, sa.get('mechanics') or {}
    dcb = mb.get('depravity_unlocked_caps') if isinstance(mb.get('depravity_unlocked_caps'), dict) else {}
    dca = ma.get('depravity_unlocked_caps') if isinstance(ma.get('depravity_unlocked_caps'), dict) else {}
    for hname in save_store.HEROINES:
        old_dc = int(dcb.get(hname, 30) or 30)
        new_dc = int(dca.get(hname, 30) or 30)
        if new_dc > old_dc:
            notes.append({
                'kind': 'depravity_unlock',
                'target': hname,
                'level': 'milestone',
                'text': f'🔓 堕落破锁：{hname} 清醒主动突破 {old_dc} → {new_dc} 阶梯锁',
            })
    mtb = mb.get('masturbation_trace') if isinstance(mb.get('masturbation_trace'), dict) else {}
    mta = ma.get('masturbation_trace') if isinstance(ma.get('masturbation_trace'), dict) else {}
    for hname in save_store.HEROINES:
        old_mt = int(mtb.get(hname, 0) or 0)
        new_mt = int(mta.get(hname, 0) or 0)
        if new_mt > old_mt:
            notes.append({
                'kind': 'masturbation_trace',
                'level': 'info',
                'text': f'{hname} 留下暗中自渎余韵（{new_mt} 轮）',
            })

    # 6. Intimate milestones, keepsakes, stealth alerts, high-risk devices, charm penalty reasons
    im = intimate_meta if isinstance(intimate_meta, dict) else {}
    for m in (im.get('dev_milestones') or []):
        if isinstance(m, dict) and m.get('heroine'):
            z_lbl = m.get('label') or save_store.BODY_ZONE_LABELS.get(m.get('zone', ''), m.get('zone', ''))
            notes.append({
                'kind': 'dev_milestone',
                'level': 'milestone',
                'text': f"{m['heroine']} {z_lbl}开发突破 Lv.{m.get('level', 1)}",
            })
    if im.get('synced_climax'):
        cm_gain = int(im.get('charm_milestone_gain') or 0)
        notes.append({
            'kind': 'synced_climax',
            'level': 'milestone',
            'text': '达成同频绝顶（主角额外魅力 +1）' if cm_gain > 0 else '达成同频绝顶',
        })
    for ks in (im.get('keepsakes_added') or []):
        if isinstance(ks, dict) and ks.get('name'):
            owner = ks.get('owner', '')
            prefix = f'{owner} · ' if owner else ''
            notes.append({
                'kind': 'keepsake',
                'level': 'milestone',
                'text': f"新增私密珍藏：{prefix}「{ks['name']}」",
            })
    for econ_txt in (im.get('economy_notes') or []):
        if isinstance(econ_txt, str) and econ_txt.strip():
            notes.append({
                'kind': 'economy_milestone',
                'level': 'milestone',
                'text': f"里程碑奖励：{econ_txt.strip()}",
            })
    pen_reasons = [str(r) for r in (im.get('charm_penalty_reasons') or []) if str(r).strip()]
    if pen_reasons:
        notes.append({
            'kind': 'charm_penalty',
            'level': 'warn',
            'text': '魅力折损原因：' + '、'.join(pen_reasons),
        })
    if im.get('stealth_alert'):
        notes.append({
            'kind': 'stealth_alert',
            'level': 'warn',
            'text': '隔墙/同席声响过高，附近人物产生警觉',
        })
    for dev in (im.get('high_risk_devices') or []):
        if isinstance(dev, dict) and dev.get('name'):
            loc_str = '·'.join(x for x in (dev.get('location'), dev.get('spot')) if x)
            loc_part = f'{loc_str}，' if loc_str else ''
            notes.append({
                'kind': 'device_risk',
                'level': 'warn',
                'text': f"装置暴露风险偏高：{dev['name']}（{loc_part}风险 {int(dev.get('detected_risk') or 0)}%）",
            })
    for sdev in (im.get('seized_devices') or []):
        if isinstance(sdev, dict) and sdev.get('name'):
            notes.append({
                'kind': 'device_seized',
                'level': 'warn',
                'text': f"监控装置已暴露没收：{sdev['name']}（{sdev.get('reason') or '已被发现拆除'}）",
            })

    # 7. Attire changes, newly added body traces, inter-heroine awareness upgrades
    atb = ib.get('attire') if isinstance(ib.get('attire'), dict) else {}
    ata = ia.get('attire') if isinstance(ia.get('attire'), dict) else {}
    trb = ib.get('traces') if isinstance(ib.get('traces'), dict) else {}
    tra = ia.get('traces') if isinstance(ia.get('traces'), dict) else {}
    for hname in save_store.HEROINES:
        old_as = str((atb.get(hname) or {}).get('state') or 'neat')
        new_as = str((ata.get(hname) or {}).get('state') or 'neat')
        if old_as != new_as:
            notes.append({
                'kind': 'attire',
                'level': 'info',
                'text': f"{hname} 衣着变化：{save_store.ATTIRE_LABELS.get(old_as, old_as)} → {save_store.ATTIRE_LABELS.get(new_as, new_as)}",
            })
        old_kinds = {str(t.get('kind') or '') for t in (trb.get(hname) or []) if isinstance(t, dict)}
        for tr in (tra.get(hname) or []):
            if isinstance(tr, dict) and tr.get('kind') and str(tr['kind']) not in old_kinds:
                desc = str(tr.get('desc') or '').strip()
                desc_part = f'（{desc}）' if desc else ''
                notes.append({
                    'kind': 'trace',
                    'level': 'info',
                    'text': f"{hname} 新增留痕：{tr['kind']}{desc_part}",
                })
    ihb = ib.get('inter_heroine') if isinstance(ib.get('inter_heroine'), dict) else {}
    iha = ia.get('inter_heroine') if isinstance(ia.get('inter_heroine'), dict) else {}
    for pair in save_store.INTER_HEROINE_PAIRS:
        old_lv = int(ihb.get(pair, 0) or 0)
        new_lv = int(iha.get(pair, 0) or 0)
        if new_lv > old_lv:
            notes.append({
                'kind': 'inter_heroine',
                'level': 'warn',
                'text': f"女主暗流升阶：{pair} → {save_store.INTER_HEROINE_LABELS.get(new_lv, str(new_lv))}",
            })

    # 8. Unrelieved desire streak & dynamic tension windows (adrenaline_window / public_mask)
    cb = sb.get('counters') if isinstance(sb.get('counters'), dict) else {}
    ca = sa.get('counters') if isinstance(sa.get('counters'), dict) else {}
    adr_b = ib.get('adrenaline_window') if isinstance(ib.get('adrenaline_window'), dict) else {}
    adr_a = ia.get('adrenaline_window') if isinstance(ia.get('adrenaline_window'), dict) else {}
    pm_b = ib.get('public_mask') if isinstance(ib.get('public_mask'), dict) else {}
    pm_a = ia.get('public_mask') if isinstance(ia.get('public_mask'), dict) else {}
    for hname in save_store.HEROINES:
        uk = f'空耗_连续未纾解_{hname}'
        old_u = int(cb.get(uk, 0) or 0)
        new_u = int(ca.get(uk, 0) or 0)
        if new_u > old_u:
            notes.append({
                'kind': 'unrelieved',
                'level': 'info',
                'text': f'{hname} 连续投入 {old_u} → {new_u} 拍，可缓一缓或换个方式',
            })
        oa = int((adr_b.get(hname) or {}).get('turns') or 0)
        na = int((adr_a.get(hname) or {}).get('turns') or 0)
        if na > oa and na > 0:
            src_key = str((adr_a.get(hname) or {}).get('source') or '')
            src_lbl = save_store.ADRENALINE_SOURCE_LABELS.get(src_key, '高压余波')
            notes.append({
                'kind': 'adrenaline',
                'level': 'positive',
                'text': f'激发转移：{hname} 刚经历{src_lbl}心跳未平（余波 {na} 轮）',
            })
        opm = int((pm_b.get(hname) or {}).get('turns') or 0)
        npm = int((pm_a.get(hname) or {}).get('turns') or 0)
        if npm > opm and npm > 0:
            notes.append({
                'kind': 'public_mask',
                'level': 'info',
                'text': f'体面面具：{hname} 重回体面场合强撑端庄反差（{npm} 轮）',
            })
    for who,credit in ((intimate_meta or {}).get('natural_recovery') or {}).items():
        if credit.get('effective'):
            notes.append(dict(kind='aftercare',level='positive',text=f"{who} 余温休息，体力 +{credit['effective']}"))
    for ac_hit in ((intimate_meta or {}).get('aftercare_triggered') or ()):
        if isinstance(ac_hit, dict) and ac_hit.get('heroine'):
            h_ac = ac_hit['heroine']
            notes.append({
                'kind': 'aftercare',
                'level': 'positive',
                'text': ac_hit['text'],
            })
    for sh_peak in ((intimate_meta or {}).get('acute_shame_peaks') or ()):
        if isinstance(sh_peak, str) and sh_peak:
            notes.append({
                'kind': 'acute_shame',
                'level': 'info',
                'text': f'🔥 羞耻反差潮涌：{sh_peak} 窘迫与燥热交织，身躯愈发敏感',
            })
    for tp_who in ((intimate_meta or {}).get('tipsy_mounted') or ()):
        if isinstance(tp_who, str) and tp_who:
            notes.append({
                'kind': 'tipsy',
                'level': 'info',
                'text': f'🍷 {tp_who} 微醺耳热，防线松软却仍保有清醒边界',
            })
    for wd_who in ((intimate_meta or {}).get('withdrawal_triggered') or ()):
        if isinstance(wd_who, str) and wd_who:
            notes.append({
                'kind': 'withdrawal',
                'level': 'positive',
                'text': f'刚才被打断了。下一拍可以问{wd_who}还想不想继续，也可以换话题。',
            })

    # 9. Bidirectional power balance (control: -100..+100)
    ctrl_b = ib.get('control') if isinstance(ib.get('control'), dict) else {}
    ctrl_a = ia.get('control') if isinstance(ia.get('control'), dict) else {}
    for hname in save_store.HEROINES:
        def_c = save_store.DEFAULT_HEROINE_CONTROL.get(hname, -30)
        oc = int(ctrl_b.get(hname, def_c) if ctrl_b.get(hname) is not None else def_c)
        nc = int(ctrl_a.get(hname, def_c) if ctrl_a.get(hname) is not None else def_c)
        if nc != oc:
            extra_changes.append({
                'target': hname,
                'attribute': '权力天平',
                'before': oc,
                'after': nc,
                'delta': nc - oc,
            })
            old_tier = save_store.control_tier_label(oc)
            new_tier = save_store.control_tier_label(nc)
            if old_tier != new_tier:
                notes.append({
                    'kind': 'power_balance',
                    'level': 'milestone' if nc > oc else 'warn',
                    'text': f'⚖️ 权力天平翻转：{hname} {old_tier} → {new_tier}（{nc:+d}）',
                })

    # 10. Heroine body-memory cues (unlocks & instant conditioned echoes)
    cues_b = ib.get('body_cues') if isinstance(ib.get('body_cues'), dict) else {}
    cues_a = ia.get('body_cues') if isinstance(ia.get('body_cues'), dict) else {}
    for hname in save_store.HEROINES:
        old_cs = set(cues_b.get(hname) or ())
        for cid in (cues_a.get(hname) or ()):
            if cid not in old_cs and cid in save_store.HEROINE_BODY_CUE_INDEX:
                cname = save_store.HEROINE_BODY_CUE_INDEX[cid]['name']
                notes.append({
                    'kind': 'body_cue_unlock',
                    'level': 'milestone',
                    'text': f'✨ 铭刻身体记忆锚点：{hname}【{cname}】（实际互动时可触发回响）',
                })
    for choice in (intimate_meta or {}).get('cue_decisions',()):
        if choice['result']=='covered':
            notes.append(dict(kind='body_cue_limit',level='info',text=f"{choice['heroine']} 本拍回响已结算，后续动作不重复计入。"))
    for credit in (intimate_meta or {}).get('body_credits',()):
        notes.append(dict(kind='body',level='info',text=credit['text']))
    for hit in ((intimate_meta or {}).get('cue_triggered') or ()):
        if isinstance(hit, dict) and hit.get('heroine') and hit.get('name'):
            notes.append({
                'kind': 'body_cue',
                'level': 'positive',
                'text': hit['text'],
            })

    return extra_changes, notes


_STATIC_CATALOG_BUFF_MODIFIERS = {
    'SHOP-013': 'blindfold',
    'SHOP-018': 'wine',
    'SHOP-020': 'restraint',
    'SHOP-022': 'aphrodisiac_potent',
    'SHOP-023': 'sensory_lock',
    'SHOP-025': 'remote_vibe',
    'SHOP-027': 'mist_rewind',
    'SHOP-038': 'scare_remedy',
    'SHOP-039': 'invisible_cocoon',
    'SHOP-043': 'micro_tease',
}


def _resolve_item_buff_modifier(item, *, effect_str=''):
    """Resolve static catalog or inherited buff modifier & washable flag for an item."""
    if not isinstance(item, dict):
        return None, False
    cat_id = str(item.get('catalog_id') or '').strip()
    mod = _STATIC_CATALOG_BUFF_MODIFIERS.get(cat_id)
    if not mod:
        raw_m = str(item.get('buff_modifier') or '').strip()
        if raw_m in save_store.VALID_BUFF_MODIFIERS:
            mod = raw_m
    washable = bool(cat_id == 'SHOP-009' or item.get('buff_washable') is True)
    if effect_str and mod:
        pb = parse_buff_effect_v3(
            effect_str,
            item_category=str(item.get('category') or ''),
            item_blob=f"{item.get('name', '')} {item.get('desc', '')}",
            usage_mode=str(item.get('usage_mode') or ''),
        )
        if pb:
            if mod in save_store.SENSORY_BUFF_MODIFIERS and (pb['domain'] != 'sensual' or pb['scope'] != 'actor'):
                mod = None
            elif mod == 'mist_rewind' and (pb['domain'] != 'mental' or pb['scope'] != 'actor'):
                mod = None
    return mod, washable


def _resolve_inherited_fusion_modifier(base_it, merged_eff):
    """Controlled modifier inheritance for AI-fused items (excludes limited-supply global remedies)."""
    if not isinstance(base_it, dict) or not str(merged_eff or '').startswith('buff:'):
        return None, False
    pb = parse_buff_effect_v3(merged_eff)
    if not pb or pb['effect_id'] in ('inactive', 'physiology'):
        return None, False
    cat_id = str(base_it.get('catalog_id') or '').strip()
    raw_mod = str(base_it.get('buff_modifier') or '').strip() or _STATIC_CATALOG_BUFF_MODIFIERS.get(cat_id, '')
    inherited_mod = None
    if raw_mod in save_store.INHERITABLE_BUFF_MODIFIERS:
        if raw_mod in save_store.SENSORY_BUFF_MODIFIERS and pb['domain'] == 'sensual' and pb['scope'] == 'actor':
            inherited_mod = raw_mod
        elif raw_mod == 'mist_rewind' and pb['domain'] == 'mental' and pb['scope'] == 'actor':
            inherited_mod = raw_mod
    inherited_wash = bool(
        (cat_id == 'SHOP-009' or base_it.get('buff_washable') is True)
        and pb['domain'] == 'sensual'
    )
    return inherited_mod, inherited_wash


def _has_free_text_active_item_use(action, state_obj):
    """Detect high-confidence free-text active item usage/gift/deploy so cluster mode falls back to immediate Stage 2."""
    text = str(action or '').strip()
    if not text or not isinstance(state_obj, dict):
        return False
    active_items = [
        it for it in ((state_obj.get('items') or {}).get('active') or [])
        if isinstance(it, dict) and save_store.usable_item(it)
        and not str(it.get('system_effect') or '').startswith('host_stamina:')
    ]
    if not active_items:
        return False
    import story_compiler as sc
    mentioned = sc.find_mentioned_items(text, active_items)
    if not mentioned:
        return False
    use_verb_re = re.compile(
        r'使用|用上|用掉|启用|启动|激活|开启|释放|触发|按下|轻捻|捻碎|捏碎|点上|点燃|翻转|倒转|'
        r'涂上|涂抹|抹上|抹在|滴入|滴在|喷上|喷在|敷上|敷在|贴上|贴在|喂她|喂下|喂给|'
        r'换上|戴上|缠上|系上|蒙上|套上|安装|布下|放置|部署|暗装|调息|运转'
    )
    give_verb_re = re.compile(r'递给|送给|赠给|交给')
    neg_re = re.compile(r'不用|不要|不想|没用|没有|并没有|并未|未曾|没给|不给|别给|没戴|不戴|别戴|暂不|别用|收起来|先不用|放回|改天再|留着')
    if not (use_verb_re.search(text) or give_verb_re.search(text)):
        return False
    # Check at least one mentioned item appears in a non-negated sentence alongside an active use verb (no blind cross-sentence fallback)
    sentences = [c.strip() for c in re.split(r'[。！？；\n]', text) if c.strip()]
    for it in mentioned:
        iname = str(it.get('name') or '').strip()
        base_n = iname.split('（')[0].strip()
        iid = str(it.get('id') or '').strip()
        m_tail_fi = re.search(r'(耳骨扣|热敷贴|暖贴|滴露|蜜露|秘露|秘油|香烛|眼罩|丝带|冰酒|凝膏|凝露|凝胶|薄片|微珠|微晶|喷雾|香囊|秘戒|药剂|沙漏|吊坠|扳指|秘录)$', base_n)
        keys = [k for k in (iid, iname, base_n, m_tail_fi.group(1) if m_tail_fi else '') if k]
        for sent in sentences:
            if not any(k in sent for k in keys):
                continue
            if neg_re.search(sent):
                continue
            if use_verb_re.search(sent):
                return True
            if give_verb_re.search(sent):
                for sub_cl in [c.strip() for c in re.split(r'[，,]', sent) if c.strip()]:
                    if any(k in sub_cl for k in keys) and give_verb_re.search(sub_cl) and not neg_re.search(sub_cl):
                        return True
    return False


def apply_staged(store,engine,stage,body,files,parsed):
    runtime=copy.deepcopy(parsed['runtime']);value=dict(body['resolution'],conditions=parsed['conditions']);kind=parsed['cost']['kind']
    memory_path=stage/rr.FILES[0]
    before=base64.b64decode(body['audit']['reservation']['before_memory'],validate=True).decode()
    st_pre,ly_pre,_=save_store.load_bundle(stage)
    st_pre_snap=copy.deepcopy(st_pre)
    # 预扣差额退还直接落盘 JSON 并同步单向渲染视图（不再单独改写 TXT）
    st_pre['panels']['系统宿主']['体力']=int(st_pre['panels']['系统宿主'].get('体力',0) or 0)+int(parsed['refund'] or 0)
    save_store.save_bundle(stage,st_pre,ly_pre)
    cost_p_top = parsed.get('cost') if isinstance(parsed, dict) else None
    seal_beat_steps = (
        max(1, int((cost_p_top or {}).get('cluster_beat_count') or 1))
        if (isinstance(cost_p_top, dict) and cost_p_top.get('cluster_seal'))
        else 1
    )
    events=parsed['events'];lifecycle=None;states=None;counts=None
    task_completed=False;task_issued=False;completed_task_info=None
    leverage_triggered=None;intel_consumed=None;schedule_moves=[]
    charm_gained_now=False;coy_chars=[];consensual_chars=[];auto_climax=[];held_climax_now=[];charm_bt_now=[]
    active_cast=parsed.get('active_cast') or []
    prologue_active_pre=bool(ly_pre.get('prologue_active'))
    intl_pre=st_pre.get('intimate') or save_store.default_intimate()
    scene_state=parsed.get('scene_state')
    op_now_all=body.get('operation')
    moved_now=bool(isinstance(op_now_all,dict) and op_now_all.get('code')=='move_player')
    present_actors = parsed['present']
    after_room_actors = parsed.get('after_room') if parsed.get('after_room') is not None else present_actors
    facts = parsed['facts']
    beat_levels = beat_buffs = None
    gifts, gift_bonuses = [], []
    gift_post_ac_bonus = {}
    skipped_uses = {(u['item_id'], u['target'], u.get('target_object', '')) for u in parsed['uses'] if u['result']!='applied'}
    def skipped(op):
        return (op.get('item_id'), op.get('target',''), op.get('target_object','')) in skipped_uses
    eff_privacy=(
        (scene_state.get('privacy') if isinstance(scene_state,dict) and scene_state.get('privacy') in save_store.PRIVACY_LEVELS else None)
        or ('open_public' if moved_now else intl_pre.get('privacy'))
        or 'open_public'
    )
    eff_sub_loc=(
        str(scene_state.get('sub_location') or '').strip()
        if isinstance(scene_state,dict) and str(scene_state.get('sub_location') or '').strip()
        else ('' if moved_now else str(intl_pre.get('sub_location') or ''))
    )
    player_loc_pre=str(((st_pre.get('presence') or {}).get('徐志北') or {}).get('location') or '')
    if moved_now and isinstance(op_now_all,dict) and str(op_now_all.get('destination') or '').strip():
        player_loc_pre=str(op_now_all['destination']).strip()
    # 记录本幕实际发生时的房间级同席知情者（隔离同栋楼未入室角色，防止私密戏泄密）
    scene_known_by=['徐志北',*present_actors] if kind!='item' else ['徐志北']
    prose_joined='\n'.join(str(m.get('text') or '') for m in _visible_prose_messages(body.get('messages') or []))
    resolved_body_acts={}
    ev_mech_notes=[]
    ev_calc_notes=[]
    if isinstance(parsed.get('soft_adjustments'), list):
        ev_calc_notes.extend(parsed['soft_adjustments'])
    use_leverage=False
    existing_charges=0
    leverage_armed=''
    intel_state={}
    intel_catalog={}
    gift_rejected_info=None
    transfer_wear_equipped=[]
    transfer_wear_deferred=[]
    gift_bonus_info=None
    gift_buff_triggered=[]
    mounted_this_turn_buff_keys=set()
    pre_mounted_gift_buffs=set()
    use_qty_cap_map={}
    seal_turn_dec = 1 if seal_beat_steps <= 1 else (2 if seal_beat_steps <= 3 else 3)
    will_overnight_now = bool((parsed.get('sleep') or {}).get('kind') == 'overnight')
    mount_pad = 0 if will_overnight_now else seal_turn_dec
    op_handled_early=False
    if kind=='action':
        # 0. 纯 JSON Schema v3 道具 Buff 挂载：按 scope 精准路由至 host / zones / actors，彻底杜绝独处丢弃与错挂女主
        op_now=body.get('operation')
        use_ops_pre = []
        if isinstance(op_now, dict):
            if op_now.get('code') == 'use_item':
                if skipped(op_now):
                    op_handled_early=True
                else:
                    use_ops_pre.append(op_now)
            elif op_now.get('code') == 'batch_item_actions':
                use_ops_pre.extend(
                    sub for sub in (op_now.get('actions') or [])
                    if isinstance(sub, dict) and sub.get('code') == 'use_item' and not skipped(sub)
                )
        if use_ops_pre:
            st_op,ly_op,_=save_store.load_bundle(stage)
            active_op_items = st_op.get('items',{}).get('active') or []
            op_dirty = False
            for u_op in use_ops_pre:
                op_item=next((it for it in active_op_items if it.get('id')==u_op.get('item_id')),None)
                eff_str=str((op_item or {}).get('system_effect') or '')
                if save_store.is_host_law_effect(eff_str):
                    if will_overnight_now:
                        continue
                    cur_day_hl = int((parsed.get('clock') or {}).get('day') or (runtime.get('clock') or {}).get('day') or 1)
                    mech_hl = st_op.setdefault('mechanics', save_store.default_mechanics())
                    last_hl_day = int(mech_hl.get('host_law_vigor_day', 0) or 0)
                    hp_hl=st_op.setdefault('intimate',save_store.default_intimate()).setdefault('host_phys',save_store.default_host_phys())
                    cur_v_hl=max(0,min(100,int(hp_hl.get('vigor',100) or 0)))
                    if cur_day_hl > last_hl_day and cur_v_hl < 100:
                        next_v_hl = min(100, cur_v_hl + 8)
                        hp_hl['vigor'] = next_v_hl
                        mech_hl['host_law_vigor_day'] = cur_day_hl
                        engine._append_calc_note(
                            ev_calc_notes, 'host_law', '系统宿主',
                            f"运转「{(op_item or {}).get('name') or '宿主法则'}」调息护体：耐力 +{next_v_hl - cur_v_hl}（每日限1次）",
                            'positive',
                        )
                        op_dirty=True
                    elif cur_day_hl <= last_hl_day:
                        engine._append_calc_note(
                            ev_calc_notes, 'host_law', '系统宿主',
                            f"今日已借宿主法则调息回耐，本次仅维持常驻法则护持（次日重置）",
                            'info',
                        )
                elif eff_str.startswith('buff:'):
                    op_target=str(u_op.get('target') or '').strip()
                    item_blob=f"{(op_item or {}).get('name','')} {(op_item or {}).get('desc','')}"
                    pb=parse_buff_effect_v3(
                        eff_str,
                        item_category=str((op_item or {}).get('category') or ''),
                        item_blob=item_blob,
                        usage_mode=str((op_item or {}).get('usage_mode') or ''),
                        target_hint=op_target,
                    )
                    if pb:
                        is_consumable_u = str((op_item or {}).get('usage_mode') or '') == 'consumable_target'
                        use_qty = max(1, min(5, int(u_op.get('quantity') or 1))) if is_consumable_u else 1
                        max_addable = max(0, 4 - int(pb['turns']))
                        eff_use_qty = min(use_qty, 1 + max_addable)
                        if eff_use_qty < int(u_op.get('quantity') or 1):
                            use_qty_cap_map[id(u_op)] = eff_use_qty
                            use_qty_cap_map[(
                                str(u_op.get('item_id') or ''),
                                str(u_op.get('target') or '').strip(),
                                str(u_op.get('target_object') or '').strip(),
                            )] = eff_use_qty
                            if is_consumable_u and eff_use_qty < use_qty:
                                engine._append_calc_note(
                                    ev_calc_notes, 'item', op_target or '系统宿主',
                                    f"「{(op_item or {}).get('name') or pb['name']}」已达 4 回合时效上限，仅消耗 {eff_use_qty} 份并保留多余库存",
                                    'info',
                                )
                        eff_turns = min(4, pb['turns'] + max(0, eff_use_qty - 1))
                        scope = pb['scope']
                        domain = pb['domain']
                        decay_mode = _resolve_buff_decay_mode(scope, domain, pb['tier'], eff_turns)
                        eff_desc_mounted = pb['desc']
                        op_target_obj = str(u_op.get('target_object') or '').strip()
                        if op_target_obj and scope in ('host', 'zone'):
                            eff_desc_mounted = f"{pb['desc']}（针对：{op_target_obj}）"[:140]
                        item_mod, item_washable = _resolve_item_buff_modifier(op_item, effect_str=eff_str)
                        base_spec = {
                            'name': pb['name'],
                            'effect_id': pb['effect_id'],
                            'washable': item_washable,
                            'modifier': item_mod,
                            'domain': domain,
                            'tier': pb['tier'],
                            'turns': eff_turns + mount_pad,
                            'decay_mode': decay_mode,
                            'source_item_id': str((op_item or {}).get('id') or ''),
                            'effect': eff_desc_mounted,
                        }
                        if scope == 'host':
                            mounted=engine.upsert_state_buff(st_op, 'host', '系统宿主', base_spec, clock=parsed['clock'])
                            if mounted is not None:
                                mounted_this_turn_buff_keys.add(('host', '系统宿主',save_store.buff_source_key(mounted)))
                            op_dirty = True
                        elif scope == 'zone':
                            z_spec = {**base_spec, 'location': player_loc_pre, 'sub_location': eff_sub_loc}
                            mounted=engine.upsert_state_buff(st_op, 'zone', player_loc_pre, z_spec, clock=parsed['clock'])
                            if mounted is not None:
                                mounted_this_turn_buff_keys.add(('zone', player_loc_pre,save_store.buff_source_key(mounted)))
                            op_dirty = True
                        else:
                            if op_target not in present_actors or op_target not in save_store.HEROINES:
                                raise rr.RoundError('人物道具缺少已核实的在场对象')
                            mounted=engine.upsert_state_buff(st_op,'actor',op_target,base_spec,clock=parsed['clock'])
                            if mounted is not None:
                                mounted_this_turn_buff_keys.add(('actor',op_target,save_store.buff_source_key(mounted)))
                            if base_spec.get('modifier') == 'scare_remedy':
                                engine.resolve_pregnancy_scare(
                                    st_op, op_target,
                                    int((parsed.get('clock') or {}).get('day') or 1),
                                    runtime['action_index'] + 1,
                                    source='remedy_item',
                                    calc_notes_out=ev_calc_notes,
                                )
                            if domain == 'medical' and str(pb.get('tier') or '').upper() in ('L2', 'L3'):
                                hp_med_op = (st_op.get('panels') or {}).get(op_target)
                                if isinstance(hp_med_op, dict):
                                    cur_med_sta = int(hp_med_op.get('体力', 100) or 0)
                                    is_preg_med = bool(hp_med_op.get('怀孕'))
                                    med_cap = 88 if is_preg_med else 100
                                    if cur_med_sta < med_cap:
                                        next_med_sta = min(med_cap, cur_med_sta + 10)
                                        hp_med_op['体力'] = next_med_sta
                                        engine._append_calc_note(
                                            ev_calc_notes, 'medical', op_target,
                                            f"{op_target} 服用「{pb['name']}」即时温润回气：体力 +{next_med_sta - cur_med_sta}",
                                            'positive',
                                        )
                                    med_day = int((parsed.get('clock') or {}).get('day') or (runtime.get('clock') or {}).get('day') or 1)
                                    med_hphase = '' if is_preg_med else str((engine.determine_cycle_detail(op_target, med_day) or {}).get('hormone_phase') or '')
                                    if (not is_preg_med) and med_hphase == '温养休整期' and engine.has_active_red_ginseng_buff(st_op, op_target):
                                        cur_med_aff = int(hp_med_op.get('好感', 50) or 0)
                                        su_unlk = bool(((st_op.get('mechanics') or {}).get('su_affection_85_unlocked')))
                                        med_aff_cap = (95 if su_unlk else 85) if op_target == '苏婉青' else 100
                                        if cur_med_aff < med_aff_cap:
                                            hp_med_op['好感'] = min(med_aff_cap, cur_med_aff + 1)
                                            engine._append_calc_note(
                                                ev_calc_notes, 'medical', op_target,
                                                f"{op_target} 温养休整期亲手喂饮「{pb['name']}」：暖流护体（免核心重度负荷），好感额外 +1",
                                                'positive',
                                            )
                            op_dirty = True
            if op_dirty:
                save_store.save_bundle(stage, st_op, ly_op)
        # 0.5 融合赠礼暗料 Buff 前置挂载（在 beat_buffs 快照前入账，确保收礼当拍即刻生效并保留 covert_source 标记）
        if isinstance(op_now, dict) and op_now.get('code') in ('transfer_item', 'batch_item_actions'):
            tr_ops_pre = [op_now] if op_now.get('code') == 'transfer_item' else [
                sub for sub in (op_now.get('actions') or [])
                if isinstance(sub, dict) and sub.get('code') == 'transfer_item'
            ]
            gift_outs_pre = list(parsed.get('gift_outcomes') or [])
            if tr_ops_pre and gift_outs_pre:
                st_gp, ly_gp, _ = save_store.load_bundle(stage)
                gp_dirty = False
                for g_idx, g_sub in enumerate(tr_ops_pre):
                    if g_idx >= len(gift_outs_pre):
                        break
                    g_out = gift_outs_pre[g_idx] or {}
                    rec_gp = str(g_sub.get('recipient') or '')
                    if rec_gp not in save_store.HEROINES:
                        continue
                    if not g_out.get('transferred'):
                        continue
                    if set(events.get('affection_events', {}).get(rec_gp, ())) & {'阻止侵犯_成功', '强逼胁迫'}:
                        continue
                    g_item_pre = next(
                        (it for it in ((st_gp.get('items') or {}).get('active') or []) if isinstance(it, dict) and it.get('id') == g_sub.get('item_id')),
                        None,
                    )
                    if not isinstance(g_item_pre, dict):
                        continue
                    # Do not pre-mount if wearable gift would fail wardrobe capacity gate
                    if save_store.infer_wardrobe_meta(g_item_pre):
                        cur_q_gp = max(1, int(g_item_pre.get('quantity', 1) or 1))
                        req_q_gp = g_sub.get('quantity')
                        give_q_gp = cur_q_gp if (req_q_gp is None or int(req_q_gp) >= cur_q_gp) else max(1, int(req_q_gp))
                        wd_box_gp = (((st_gp.get('intimate') or {}).get('wardrobe') or {}).get(rec_gp) or {})
                        if len(wd_box_gp.get('owned') or []) + give_q_gp > engine.WARDROBE_CAPACITY_LIMIT:
                            continue
                    g_eff_pre = str(g_item_pre.get('system_effect') or '').strip()
                    if not g_eff_pre.startswith('buff:'):
                        continue
                    parsed_gb_pre = parse_buff_effect_v3(
                        g_eff_pre,
                        item_category=str(g_item_pre.get('category') or ''),
                        item_blob=f"{g_item_pre.get('name', '')} {g_item_pre.get('desc', '')}",
                        usage_mode=str(g_item_pre.get('usage_mode') or 'gift'),
                        target_hint=rec_gp,
                    )
                    if parsed_gb_pre and parsed_gb_pre['scope'] == 'actor' and parsed_gb_pre['effect_id'] != 'inactive':
                        g_mod, g_wash = _resolve_item_buff_modifier(g_item_pre, effect_str=g_eff_pre)
                        mounted_gp = engine.upsert_state_buff(
                            st_gp, 'actor', rec_gp,
                            {
                                'name': parsed_gb_pre['name'],
                                'effect_id': parsed_gb_pre['effect_id'],
                                'washable': g_wash,
                                'modifier': g_mod,
                                'covert_source': True,
                                'domain': parsed_gb_pre['domain'],
                                'tier': parsed_gb_pre['tier'],
                                'turns': parsed_gb_pre['turns'] + mount_pad,
                                'decay_mode': _resolve_buff_decay_mode('actor', parsed_gb_pre['domain'], parsed_gb_pre['tier'], parsed_gb_pre['turns']),
                                'source_item_id': str(g_item_pre.get('id') or ''),
                                'effect': parsed_gb_pre['desc'],
                            },
                            clock=parsed['clock'],
                        )
                        if mounted_gp is not None:
                            mounted_this_turn_buff_keys.add(('actor', rec_gp, save_store.buff_source_key(mounted_gp)))
                            pre_mounted_gift_buffs.add((rec_gp, str(g_item_pre.get('id') or '')))
                            gp_dirty = True
                if gp_dirty:
                    save_store.save_bundle(stage, st_gp, ly_gp)
        # Lifecycle units are accepted paid actions, independently of memory rounds.
        action=runtime['action_index']+1
        st_lc_pre,ly_lc_pre,_=save_store.load_bundle(stage)
        pre_micro_states = copy.deepcopy(st_lc_pre.get('micro_states') or {})
        before_choices = copy.deepcopy(st_lc_pre['buffs'])
        proxy_verified = _advance_item_choices(st_lc_pre,present_actors,body['input'],body['messages'],ev_calc_notes)
        beat_buffs = copy.deepcopy(st_lc_pre['buffs'])
        if beat_buffs != before_choices or st_lc_pre.get('micro_states') != pre_micro_states:
            save_store.save_bundle(stage,st_lc_pre,ly_lc_pre)
            pre_micro_states = copy.deepcopy(st_lc_pre.get('micro_states') or {})
        pre_mem=memory_path.read_text(encoding='utf-8')
        intimate_body_active_lc = bool(intl_pre.get('scene_active') or (isinstance(scene_state, dict) and scene_state.get('intimate_active')))
        elapsed_hours_lc = (
            max(0, (minute(parsed['clock']) - minute(runtime['clock'])) // 60)
            if runtime.get('clock') and parsed.get('clock')
            else 0
        )
        resolved_body_acts=engine.infer_body_acts_from_prose(
            prose_joined, events, facts=facts,
            explicit_acts=(scene_state or {}).get('body_acts') if isinstance(scene_state,dict) else None,
            intimate_active=intimate_body_active_lc,
            calc_notes_out=ev_calc_notes,
        )
        # Read both equipment sources once, before this action consumes the last turn.
        aura_levels, _ = engine.collect_passive_aura_map(st_lc_pre,active_cast=present_actors,
            location=player_loc_pre,sub_location=eff_sub_loc)
        zone_sens_lv_lc = engine.collect_sensual_zone_level(st_lc_pre, location=player_loc_pre, sub_location=eff_sub_loc)
        beat_levels = {h:engine._sensual_buff_level(st_lc_pre['buffs']['actors'].get(h,[]),
                       aroma_active=aura_levels.get(h,0), zone_level=zone_sens_lv_lc) for h in present_actors if h in save_store.HEROINES}
        participants = {r['heroine'] for r in facts if r['kind']=='touch' and r.get('eligible') and r['occurred']
                        and (r.get('zone') or r.get('stim') or engine._event_tag('DS_04') in events['ds_events'].get(r['heroine'],()))}
        _last_beat_in = (_split_cluster_inputs(body.get('input')) or [str(body.get('input') or '')])[-1]
        slow_targets = participants if engine.slow_beat(_last_beat_in) else set()
        lifecycle_body={'current_round':action,'memory_deltas':{'round_conditions':value['conditions']},
                        'micro_state_changes':{},'counter_updates':{},'system_log':'',**copy.deepcopy(events)}
        derived,lifecycle,states,counts=rr._derive_lifecycle(
            engine,lifecycle_body,st_lc_pre,active_cast=present_actors,
            elapsed_hours=elapsed_hours_lc,
            action_category=value.get('category') or 'A',
            body_acts=resolved_body_acts,
        )
        events={k:derived[k] for k in events};runtime['action_index']=action
        # 魅力精进(HOST_16)严格防刷冷却：每场景最多触发 1 次（切换地点或跨夜后重置）
        host16_tag=engine._event_tag('HOST_16')
        if host16_tag and host16_tag in events.get('host_events',[]):
            if bool((st_pre.get('mechanics') or {}).get('charm_scene_used')) and not moved_now:
                events['host_events']=[t for t in events['host_events'] if t!=host16_tag]
            else:
                seen_h16=False
                dedup_h=[]
                for t in events['host_events']:
                    if t==host16_tag:
                        if seen_h16: continue
                        seen_h16=True;charm_gained_now=True
                    dedup_h.append(t)
                events['host_events']=dedup_h
        if any(t.startswith('兑换道具_') for t in events['host_events']):
            points=int((st_lc_pre.get('panels',{}).get('系统宿主') or {}).get('积分',0) or 0)
            if sum(int(t.split('_')[1]) for t in events['host_events'] if t.startswith('兑换道具_'))>points:raise rr.RoundError('兑换积分不足，未接受道具或扣费')
        task_before=copy.deepcopy(st_lc_pre.get('tasks') or {'current':None,'history':[],'pending_items':[]})
        had_pending_item=bool(task_before.get('pending_items'))
        was_active_task=bool(task_before.get('current') and task_before['current'].get('status')=='进行中')
        intel_catalog=load_intel_catalog(store.root,optional=True)
        intel_state=copy.deepcopy(st_lc_pre.get('intel') or save_store.default_state()['intel'])
        intel_dirty=False
        existing_charges=max(0,int(intel_state.get('leverage_charges',0) or 0))
        leverage_armed=intel_state['leverage_armed'] if intel_state['leverage_armed'] in intel_state['held'] else ''
        use_leverage=(existing_charges>0) or (bool(leverage_armed) and (not parsed.get('intel_used') or parsed['intel_used']['id']!=leverage_armed))
        # 1. 先结算常规事件（延迟任务结算，待 intel_used 与偏好赠礼数值生效后统一判任务完成）
        elapsed_hours_pre = (
            max(0, (minute(parsed['clock']) - minute(runtime['clock'])) // 60)
            if runtime.get('clock') and parsed.get('clock')
            else 0
        )
        allow_cool_pre = parsed['sleep']['kind'] != 'overnight'
        _ks_confront_ev = set()
        _ks_use_ev = set()
        _ops_ev_scan = (body.get('operation') or {}).get('actions') if isinstance(body.get('operation'), dict) else None
        _ops_ev_list = _ops_ev_scan if isinstance(_ops_ev_scan, list) else ([body.get('operation')] if isinstance(body.get('operation'), dict) else [])
        for _op_ev in _ops_ev_list:
            if isinstance(_op_ev, dict) and _op_ev.get('code') == 'keepsake_action':
                _ks_e_id = str(_op_ev.get('keepsake_id') or '').strip()
                _ks_e_act = str(_op_ev.get('action_type') or '').strip()
                _ks_e_obj = next((k for k in ((st_lc_pre.get('intimate') or {}).get('keepsakes') or []) if isinstance(k, dict) and k.get('id') == _ks_e_id), None)
                _ks_e_ow = str((_ks_e_obj or {}).get('owner') or '').strip()
                if _ks_e_ow in save_store.HEROINES:
                    if _ks_e_act == 'confront':
                        _ks_confront_ev.add(_ks_e_ow)
                    elif _ks_e_act == 'use_intimate':
                        _ks_use_ev.add(_ks_e_ow)
        # 远程暗镜撞破自渎(SHAME_20)转沉淀持久化暗镜留证（不在女主不知情时隔空扣长期羞耻）；当面出示留证则引爆完整 SHAME_20
        remote_spycam_sh20_hits = []
        consumed_spycam_ev_targets = []
        _sh20_tag_st = engine._event_tag('SHAME_20')
        _is_inspect_op_st = bool(isinstance(op_now_all, dict) and op_now_all.get('code') == 'inspect_deployed')
        _spy_ev_pre = ((st_lc_pre.get('mechanics') or {}).get('spycam_evidence') or {}) if isinstance(st_lc_pre.get('mechanics'), dict) else {}
        _spy_confront_re = re.compile(
            r'(?:亮出|出示|递到[^\n。！？]{0,8}眼前|点开|打开|播放|放给[^\n。！？]{0,6}看|放给[^\n。！？]{0,6}听|举起手机|把手机屏幕转|把[^\n。！？]{0,8}(?:暗镜|监控|录像|视频|录音|留证|把柄)[^\n。！？]{0,8}(?:给她|亮|放|推到))'
            r'[^\n。！？]{0,24}(?:暗镜|监控|录下|录像|私密画面|私密音频|视频|录音|留证|把柄)'
            r'|(?:暗镜|留证|私密画面|私密音频|录下的)[^\n。！？]{0,16}(?:亮出|出示|播放|击穿|当面)'
        )
        _spy_confront_neg_re = re.compile(r'没(?:有)?(?:亮出|出示|播放|给她看|给她听)|别(?:亮出|播放)|收起手机没给|暂不(?:亮出|出示)')
        if _sh20_tag_st:
            for _h_s20 in list((events.get('shame_events') or {}).keys()):
                _tlist_s20 = events['shame_events'].get(_h_s20) or []
                if _sh20_tag_st in _tlist_s20 and _is_inspect_op_st and _h_s20 not in present_actors:
                    events['shame_events'][_h_s20] = [t for t in _tlist_s20 if t != _sh20_tag_st]
                    remote_spycam_sh20_hits.append(_h_s20)
            for _h_in in present_actors:
                if _h_in in _spy_ev_pre and not (_spy_ev_pre[_h_in] or {}).get('used'):
                    _in_txt_ev = str(body.get('input') or '') + '\n' + prose_joined
                    if _spy_confront_re.search(_in_txt_ev) and not _spy_confront_neg_re.search(_in_txt_ev):
                        events.setdefault('shame_events', {}).setdefault(_h_in, [])
                        if _sh20_tag_st not in events['shame_events'][_h_in]:
                            events['shame_events'][_h_in].append(_sh20_tag_st)
                        consumed_spycam_ev_targets.append(_h_in)
        ev_meta=rr._engine_call(
            engine.apply_story_events,events,value['task'],runtime['memory_round'],
            business_leverage=use_leverage,current_day=parsed['clock']['day'],
            active_cast=present_actors,pre_event_content=pre_mem,
            insomnia_targets=parsed.get('insomnia_targets'),defer_task=True,
            privacy=eff_privacy,body_acts=resolved_body_acts,
            action_category=value.get('category'),
            effective_progress=bool((value.get('conditions') or {}).get('effective_progress')),
            action_index=action, messages=body['messages'], release_proofs=engine.release_measures(facts, state=st_lc_pre, messages=body['messages'], active_cast=present_actors),
            restart_targets=((participants - {r['heroine'] for r in facts if _is_terminating_stop(r)})
                             if not parsed['interruption'] and not moved_now and parsed['sleep']['kind']=='none'
                             and not any(_is_terminating_stop(r) and (r.get('player_pause') or r.get('message_index') is None) for r in facts)
                             else set()),
            climax_held_targets=parsed.get('climax_held_targets'),
            elapsed_hours=elapsed_hours_pre,
            allow_natural_cooling=allow_cool_pre, initiated=parsed['initiated'],
            coy_eligible=parsed.get('coy_eligible'),
            slow_targets=slow_targets, event_room=(player_loc_pre,eff_sub_loc),
            proxy_verified=proxy_verified,
            care_targets={r['heroine'] for r in facts if r['kind']=='care' and r['result']=='accepted'} - participants,
            consent=parsed.get('consent') or None,
            aff_hist={h: copy.deepcopy(((st_lc_pre.get('npc_mind') or {}).get(h) or {}).get('aff_hist') or [])
                      for h in save_store.HEROINES},
            beat_steps=seal_beat_steps,
            keepsake_confront_targets=_ks_confront_ev or None,
            keepsake_use_targets=_ks_use_ev or None,
            building_cast=active_cast,
            soft_sense_targets=parsed.get('soft_sense_targets') or None,
        )
        if isinstance(ev_meta,dict) and isinstance(ev_meta.get('normalized_events'),dict):
            events=ev_meta['normalized_events']
            for who, tags in events.get('affection_events', {}).items():
                if who not in (ev_meta.get('coy_chars') or ()) and engine._event_tag('AFFECTION_12') in tags:
                    tags.remove(engine._event_tag('AFFECTION_12'))
        ev_mech_notes = [str(n).strip() for n in ((ev_meta or {}).get('mechanics_notes') or []) if isinstance(n, str) and str(n).strip()]
        if isinstance((ev_meta or {}).get('calc_notes'), list):
            ev_calc_notes.extend(ev_meta['calc_notes'])
        coy_chars = (ev_meta or {}).get('coy_chars') or []
        consensual_chars = (ev_meta or {}).get('consensual_chars') or []
        aff_violation_drops = (ev_meta or {}).get('violation_drops') or {}
        auto_climax = (ev_meta or {}).get('auto_climax') or []
        charm_bt_now = (ev_meta or {}).get('charm_bt_heroines') or []
        held_climax_now = sorted(set(parsed.get('climax_held_targets') or ()) | set((ev_meta or {}).get('held_climax') or ()))
        if auto_climax:
            check_load(engine,st_pre_snap['panels'],facts,events)
        lev_meta=(ev_meta or {}).get('leverage_meta') or {}
        if use_leverage and lev_meta.get('applied'):
            if existing_charges>0:
                rem_charges=max(0,existing_charges-1)
                intel_state['leverage_charges']=rem_charges
                intel_dirty=True
                leverage_triggered={'intel_id':'SHIELD','intel_name':'商业杠杆护盾','targets':lev_meta.get('targets',[]),'remaining_charges':rem_charges}
            else:
                intel_state['held']=[x for x in intel_state['held'] if x!=leverage_armed]
                if leverage_armed not in intel_state['consumed']:
                    intel_state['consumed'].append(leverage_armed)
                intel_state['leverage_armed']=''
                init_rem=3 if bool({'biz_mastery','biz_leverage_plus'} & set(((st_pre.get('mechanics') or {}).get('host_skills') or []))) else 2
                intel_state['leverage_charges']=init_rem
                intel_dirty=True
                iname=next((it['name'] for it in intel_catalog['items'] if it['id']==leverage_armed),leverage_armed)
                leverage_triggered={'intel_id':leverage_armed,'intel_name':iname,'targets':lev_meta.get('targets',[]),'remaining_charges':init_rem}
        su_targeted = (
            (value.get('conditions') or {}).get('npc') == '苏婉青'
            or any(m.get('kind') == 'dialogue' and m.get('speaker') == '苏婉青' for m in body.get('messages', []))
        )
        if '苏婉青' in present_actors and value['category'] in ('A','B') and su_targeted:
            intel_state['su_ab_contacts']+=1
            intel_dirty=True
        # 2. 结算一次性商业情报亮牌（先于任务完成判定，消除任务迟 1 轮完成问题）
        if parsed.get('intel_used'):
            iu=parsed['intel_used'];iid=iu['id'];itarget=iu['target'];icfg=iu['item']
            eff=icfg['effects'][itarget]
            cur_mem=memory_path.read_text(encoding='utf-8')
            st_chk,_,_=save_store.load_bundle(stage)
            su_unlocked=bool((st_chk.get('mechanics') or {}).get('su_affection_85_unlocked'))
            patch={}
            if 'attr' in eff and 'delta' in eff:
                attr=eff['attr'];old_v=engine._read_attr_value(cur_mem,itarget,attr)
                if old_v is not None:
                    cap=(95 if su_unlocked else 85) if (itarget=='苏婉青' and attr=='好感') else 100
                    new_v=min(cap,max(0,old_v+int(eff['delta'])))
                    patch.setdefault(itarget,{})[attr]=new_v
            if 'host_bonus' in eff:
                host_panel_json = (st_chk.get('panels') or {}).get('系统宿主')
                if isinstance(host_panel_json, dict) and host_panel_json:
                    host_base = dict(host_panel_json)
                else:
                    host_base = engine._read_host_panel(str(memory_path)) or {}
                host_patch = {}
                for hk, hv in eff['host_bonus'].items():
                    nv = int(host_base.get(hk, 0) or 0) + int(hv)
                    if hk == '商业嗅觉':
                        nv = min(100, max(0, nv))
                    host_patch[hk] = nv
                if host_patch:
                    patch['系统宿主'] = host_patch
            if patch:
                st_iu,ly_iu,_=save_store.load_bundle(stage)
                _patch_state_panels(st_iu,patch)
                save_store.save_bundle(stage,st_iu,ly_iu)
            intel_state['held']=[x for x in intel_state['held'] if x!=iid]
            if iid not in intel_state['consumed']:
                intel_state['consumed'].append(iid)
            if intel_state['leverage_armed']==iid:
                intel_state['leverage_armed']=''
            intel_dirty=True
            # 按隐秘守卫注册表通用持久化解锁（覆盖 INTEL-001/002/003 等全部关联暗线）
            import story_compiler as sc
            sec_reg = sc.load_secret_guard_registry(store.root)
            reg_unlock_keys = {
                str(sec.get('unlock_key') or '').strip()
                for sec in (sec_reg.get('secrets') or {}).values()
                if isinstance(sec, dict) and str(sec.get('unlock_key') or '').strip()
            }
            if iid in reg_unlock_keys:
                st_s,ly_s,_=save_store.load_bundle(stage)
                sec_list=st_s.setdefault('mechanics',{}).setdefault('secrets_unlocked',[])
                if iid not in sec_list:
                    sec_list.append(iid)
                    save_store.save_bundle(stage,st_s,ly_s)
            intel_consumed={'id':iid,'name':icfg['name'],'target':itarget,'effect_summary':icfg['effect_summary']}
        # 2.5 先行处理道具赠予与批量道具组合（transfer_item / batch_item_actions）：
        # 双保险拒收退回留囊；若收下命中 preferred_by 结算「投其所好」好感加成（同轮同目标封顶 +3 好感 / -4 芥蒂）；
        # 若收下的融合/改制礼物自带 buff: 暗料效果，同步为接收人挂载该持久化状态。
        if isinstance(op_now,dict) and op_now.get('code')=='equip_wardrobe':
            op_handled_early=True
        if isinstance(op_now,dict) and op_now.get('code') in ('transfer_item','batch_item_actions'):
            op_handled_early=True
            op_clock=_clock_label({'clock':parsed['clock']})
            sub_ops = [op_now] if op_now.get('code')=='transfer_item' else [
                sub for sub in (op_now.get('actions') or []) if isinstance(sub, dict) and sub.get('code') in ('transfer_item', 'use_item')
            ]
            static_cat_cache=None
            aff_cap_by_rec={}
            res_cap_by_rec={}
            for sub_op in sub_ops:
                if sub_op.get('code')=='use_item':
                    if skipped(sub_op):
                        continue
                    eff_sub_op = dict(sub_op, quantity=use_qty_cap_map[id(sub_op)]) if id(sub_op) in use_qty_cap_map else sub_op
                    rr._engine_call(engine.apply_interaction_operation,eff_sub_op,clock_str=op_clock)
                    continue
                rec_name_op=str(sub_op.get('recipient') or '')
                st_cur_sub,_,_=save_store.load_bundle(stage)
                gift_item_pre=next(
                    (it for it in ((st_cur_sub.get('items') or {}).get('active') or []) if isinstance(it,dict) and it.get('id')==sub_op.get('item_id')),
                    None,
                )
                outcome = copy.deepcopy(parsed['gift_outcomes'][len(gifts)])
                if set(events.get('affection_events',{}).get(rec_name_op,())) & {'阻止侵犯_成功','强逼胁迫'}:
                    outcome.update(result='conflict' if outcome['transferred'] else 'rejected',transferred=False)
                gifts.append(outcome)
                if not outcome['transferred']:
                    if gift_rejected_info is None and outcome['result'] in ('rejected','returned','conflict'):
                        gift_rejected_info=outcome
                    continue
                accepted_op = dict(
                    sub_op,
                    wear_after=bool(outcome.get('final_worn')),
                    confirmed_worn=bool(outcome.get('final_worn')),
                    tried_on=bool(outcome.get('worn_in_scene') and not outcome.get('final_worn')),
                )
                tr_op_res = rr._engine_call(engine.apply_interaction_operation,accepted_op,clock_str=op_clock)
                if isinstance(tr_op_res, dict) and tr_op_res.get('wardrobe_full'):
                    outcome.update(result='wardrobe_full', transferred=False, equipped=False)
                    ev_mech_notes.append(str(tr_op_res.get('wardrobe_full_reason') or f'{rec_name_op}的私人衣橱已满，原件已保留在行囊'))
                    continue
                outcome.update(equipped=bool(tr_op_res.get('wardrobe_equipped')),quantity=tr_op_res.get('quantity'),
                               wardrobe_item_id=tr_op_res.get('wardrobe_item_id', ''))
                if isinstance(tr_op_res, dict) and tr_op_res.get('wardrobe_equipped'):
                    transfer_wear_equipped.append({
                        'recipient': rec_name_op,
                        'item_id': tr_op_res.get('wardrobe_item_id', ''),
                        'item_name': tr_op_res.get('item_name', ''),
                        'slot': tr_op_res.get('wardrobe_slot', ''),
                    })
                elif isinstance(tr_op_res, dict) and tr_op_res.get('wardrobe_wear_deferred'):
                    transfer_wear_deferred.append({
                        'recipient': rec_name_op,
                        'item_name': tr_op_res.get('item_name', ''),
                        'reason': tr_op_res.get('wardrobe_wear_deferred', ''),
                    })
                if rec_name_op in save_store.HEROINES and isinstance(gift_item_pre,dict):
                    g_name=str(gift_item_pre.get('name') or '')
                    pref_list=list(gift_item_pre.get('preferred_by') or [])
                    g_grade=str(gift_item_pre.get('grade') or '').strip().upper()
                    if not pref_list or not g_grade:
                        if static_cat_cache is None:
                            static_cat_cache=load_shop_catalog(store.root,optional=True)
                        cat_match=next((x for x in (static_cat_cache.get('items') or []) if x.get('name')==g_name),None)
                        if cat_match:
                            if not pref_list:
                                pref_list=list(cat_match.get('preferred_by') or [])
                            if not g_grade:
                                g_grade=str(cat_match.get('grade') or '').strip().upper()
                    if rec_name_op in pref_list:
                        is_t2_plus=(g_grade in ('T2','T3','T4'))
                        used_aff = aff_cap_by_rec.get(rec_name_op, 0)
                        used_res = res_cap_by_rec.get(rec_name_op, 0)
                        aff_add=min(2 if is_t2_plus else 1, max(0, 3 - used_aff))
                        res_drop=min(3 if is_t2_plus else 0, max(0, 4 - used_res))
                        actual_aff_delta=0
                        if aff_add > 0:
                            st_g,ly_g,_=save_store.load_bundle(stage)
                            su_unlk_g=bool((st_g.get('mechanics') or {}).get('su_affection_85_unlocked'))
                            old_aff_g=int((st_g.get('panels',{}).get(rec_name_op) or {}).get('好感',0) or 0)
                            cap_g=(95 if su_unlk_g else 85) if rec_name_op=='苏婉青' else 100
                            new_aff_g=min(cap_g,old_aff_g+aff_add)
                            actual_aff_delta=new_aff_g-old_aff_g
                            if actual_aff_delta>0:
                                st_g['panels'][rec_name_op]['好感']=new_aff_g
                                save_store.save_bundle(stage,st_g,ly_g)
                        # 黑卡私采精准礼盒专属场景钩子（终身每目录号限 1 次，防刷）
                        g_cat_id = str(gift_item_pre.get('catalog_id') or '').strip()
                        if g_cat_id in ('SHOP-005', 'SHOP-006', 'SHOP-007', 'SHOP-008'):
                            st_gh, ly_gh, _ = save_store.load_bundle(stage)
                            ft_gh = st_gh.setdefault('mechanics', {}).setdefault('first_triggers', {}).setdefault(rec_name_op, [])
                            hook_key = f'concierge_gift:{g_cat_id}'
                            if hook_key not in ft_gh:
                                ft_gh.append(hook_key)
                                intl_gh = st_gh.setdefault('intimate', save_store.default_intimate())
                                ctrl_gh = intl_gh.setdefault('control', dict(save_store.DEFAULT_HEROINE_CONTROL))
                                cur_c_gh = int(ctrl_gh.get(rec_name_op, save_store.DEFAULT_HEROINE_CONTROL.get(rec_name_op, -30)) or 0)
                                ctrl_gh[rec_name_op] = min(100, cur_c_gh + 2)
                                if g_cat_id == 'SHOP-005' and rec_name_op == '徐念薇':
                                    gift_post_ac_bonus[rec_name_op] = int(gift_post_ac_bonus.get(rec_name_op, 0)) + 4
                                    ev_calc_notes.append(dict(scope='gift', target=rec_name_op, level='positive', text='艺廊画册直击心意：徐念薇主导天平 +2、破冰微颤 +4'))
                                elif g_cat_id in ('SHOP-006', 'SHOP-007', 'SHOP-008') and rec_name_op == '沈知韫':
                                    cur_biz_gh = int((st_gh.get('panels', {}).get('系统宿主') or {}).get('商业嗅觉', 0) or 0)
                                    if cur_biz_gh < 100:
                                        st_gh['panels']['系统宿主']['商业嗅觉'] = min(100, cur_biz_gh + 2)
                                    ev_calc_notes.append(dict(scope='gift', target=rec_name_op, level='positive', text='黑卡商务礼盒见格局：商业嗅觉 +2、对沈知韫主导天平 +2'))
                                save_store.save_bundle(stage, st_gh, ly_gh)
                        aff_cap_by_rec[rec_name_op] = used_aff + actual_aff_delta
                        res_cap_by_rec[rec_name_op] = used_res + res_drop
                        bonus=dict(item_id=sub_op['item_id'],item_name=g_name,recipient=rec_name_op,grade=g_grade or 'T1',
                                   nominal_aff=2 if is_t2_plus else 1,aff_delta=actual_aff_delta,
                                   resentment_drop=res_drop,resentment_delta=0)
                        gift_bonuses.append(bonus)
                        if gift_bonus_info is None:
                            gift_bonus_info=bonus

                    g_eff=str(gift_item_pre.get('system_effect') or '').strip()
                    if g_eff.startswith('buff:'):
                        parsed_gb=parse_buff_effect_v3(
                            g_eff,
                            item_category=str(gift_item_pre.get('category') or ''),
                            item_blob=f"{g_name} {gift_item_pre.get('desc','')}",
                            usage_mode=str(gift_item_pre.get('usage_mode') or 'gift'),
                            target_hint=rec_name_op,
                        )
                        if parsed_gb and parsed_gb['scope']=='actor' and parsed_gb['effect_id']!='inactive':
                            if (rec_name_op, str(gift_item_pre.get('id') or '')) not in pre_mounted_gift_buffs:
                                st_gb,ly_gb,_=save_store.load_bundle(stage)
                                g_mod_fb, g_wash_fb = _resolve_item_buff_modifier(gift_item_pre, effect_str=g_eff)
                                mounted=engine.upsert_state_buff(
                                    st_gb, 'actor', rec_name_op,
                                    {
                                        'name': parsed_gb['name'],
                                        'effect_id': parsed_gb['effect_id'],
                                        'washable': g_wash_fb,
                                        'modifier': g_mod_fb,
                                        'covert_source': True,
                                        'domain': parsed_gb['domain'],
                                        'tier': parsed_gb['tier'],
                                        'turns': parsed_gb['turns'] + mount_pad,
                                        'decay_mode': _resolve_buff_decay_mode('actor', parsed_gb['domain'], parsed_gb['tier'], parsed_gb['turns']),
                                        'source_item_id': str(gift_item_pre.get('id') or ''),
                                        'effect': parsed_gb['desc'],
                                    },
                                    clock=parsed['clock'],
                                )
                                if mounted is not None:
                                    mounted_this_turn_buff_keys.add(('actor', rec_name_op,save_store.buff_source_key(mounted)))
                                save_store.save_bundle(stage,st_gb,ly_gb)
                            gift_buff_triggered.append({
                                'item_name':g_name or str(sub_op.get('item_id') or ''),
                                'recipient':rec_name_op,
                                'buff_name':parsed_gb['name'],
                                'turns':parsed_gb['turns'],
                                'level':parsed_gb['tier'],
                                'domain':parsed_gb['domain'],
                            })
        if any(r['kind'] in ('misunderstood','clarified','arranged','passive_cancel') for r in facts):
            ps,pm,_ = save_store.load_bundle(stage)
            _settle_passives(ps,facts,action,ev_mech_notes)
            save_store.save_bundle(stage,ps,pm)
        # 3. 统一结算任务完成与新任务挂载（纯 JSON 同步）
        post_ev_mem=memory_path.read_text(encoding='utf-8')
        task_reward=rr._engine_call(
            engine.process_task_system,value['task'],runtime['memory_round'],str(memory_path),
            sim_content=post_ev_mem,pre_event_content=pre_mem,
        )
        st_post_t,ly_post_t,_=save_store.load_bundle(stage)
        if task_reward:
            if 'social_insight' in set(((st_pre.get('mechanics') or {}).get('host_skills') or [])):
                if task_reward.get('积分'):
                    task_reward['积分']=int(round(task_reward['积分']*1.15))
                if task_reward.get('经验值'):
                    task_reward['经验值']=int(round(task_reward['经验值']*1.15))
            for rk,rv in task_reward.items():
                st_post_t['panels']['系统宿主'][rk]=int(st_post_t['panels']['系统宿主'].get(rk,0) or 0)+int(rv)
        task_after_events=st_post_t.get('tasks') or {}
        if (was_active_task and task_after_events and task_after_events.get('current')
                and task_after_events['current'].get('status')=='已完成'):
            task_completed=True
            completed_task_info=copy.deepcopy(task_after_events['current'])
        if (value['task'] is not None and task_after_events and task_after_events.get('current')
                and task_after_events['current'].get('status') in ('进行中','已完成')):
            task_issued=True
            if task_after_events['current'].get('status')=='已完成' and not was_active_task:
                task_completed=True
                completed_task_info=copy.deepcopy(task_after_events['current'])
        if task_completed and completed_task_info and completed_task_info.get('tier') in ('medium','large') and not charm_gained_now:
            cur_cm=int(st_post_t['panels']['系统宿主'].get('魅力',70) or 70)
            if cur_cm<100:
                st_post_t['panels']['系统宿主']['魅力']=min(100,cur_cm+1)
                charm_gained_now=True
        # 纯 JSON Schema v3 Buff 倒计时结算、体液锁定挂载、微状态/计数器/生命周期与商业情报落盘
        # 当本拍将紧接执行同轮跨夜衰减时，常规扣减让位给跨夜阶段避免双扣，但仍照常挂载本拍内射体液锁并免首夜立扣。
        engine.tick_state_buffs(
            st_post_t,
            shame_events=events['shame_events'],
            present_actors=present_actors,
            new_clock=parsed['clock'],
            overnight=False,
            clear_prev_expired=True,
            beat_steps=seal_beat_steps,
            skip_decay=will_overnight_now,
        )
        if will_overnight_now:
            creampie_tags_ov = {engine._event_tag('SHAME_06'), engine._event_tag('SHAME_07')}
            for _h_fl, _stags_fl in (events.get('shame_events') or {}).items():
                if _h_fl in save_store.HEROINES and (set(_stags_fl or ()) & creampie_tags_ov):
                    for _fl_b in ((st_post_t.get('buffs') or {}).get('actors') or {}).get(_h_fl) or ():
                        if isinstance(_fl_b, dict) and save_store.buff_effect_id(_fl_b) == 'fluid_lock':
                            mounted_this_turn_buff_keys.add(('actor', _h_fl, save_store.buff_source_key(_fl_b)))
        # Prevent expired cluster-beat wine buffs in beat_buffs from resurrecting tipsy_turns=3 in advance_intimate_state
        if isinstance(beat_buffs, dict) and seal_beat_steps > 1:
            _post_actors_b = (st_post_t.get('buffs') or {}).get('actors') or {}
            for _wh in save_store.HEROINES:
                _live_wine_ids = {
                    (b.get('name'), b.get('source_item_id'))
                    for b in (_post_actors_b.get(_wh) or ())
                    if isinstance(b, dict) and b.get('modifier') == 'wine' and int(b.get('turns') or 0) > 0
                }
                if isinstance((beat_buffs.get('actors') or {}).get(_wh), list):
                    beat_buffs['actors'][_wh] = [
                        b for b in beat_buffs['actors'][_wh]
                        if not (isinstance(b, dict) and b.get('modifier') == 'wine' and (b.get('name'), b.get('source_item_id')) not in _live_wine_ids)
                    ]
        # Preserve unrelieved desire across offstage/verbal turns; clear on climax/satiation/blackout/overnight, decay on >=2h gaps.
        for h in save_store.HEROINES:
            panel = st_post_t['panels'][h]
            key = '空耗_连续未纾解_'+h
            prev_u = max(0, int((st_pre_snap.get('counters') or {}).get(key, 0) or 0))
            seen = set(events['ds_events'].get(h,()))
            climax_now_u = bool(seen.intersection({engine._event_tag('DS_17'),engine._event_tag('DS_18')}) or h in auto_climax)
            satiated_u = bool(((intl_pre.get('afterglow_window') or {}).get(h) or {}).get('fluid_relief_grace'))
            if climax_now_u or satiated_u or int(panel.get('体力', 100) if panel.get('体力') is not None else 100) <= 15:
                counts[key] = 0
            elif h in participants:
                if panel['欲望'] > 70 and panel['体力'] > 15 and not elapsed_hours_pre and not moved_now:
                    counts[key] = min(2, prev_u + 1)
                elif allow_cool_pre and panel['欲望'] <= 70:
                    counts[key] = 0
                elif elapsed_hours_pre >= 2:
                    counts[key] = max(0, prev_u - 1)
                else:
                    counts[key] = prev_u
            else:
                if elapsed_hours_pre >= 2:
                    counts[key] = max(0, prev_u - 1)
                elif prev_u > 0 and int(panel.get('欲望', 0) or 0) <= 35:
                    counts[key] = max(0, prev_u - 1)
                else:
                    counts[key] = prev_u
        st_post_t['micro_states']=copy.deepcopy(states)
        st_post_t['counters']=copy.deepcopy(counts)
        st_post_t['lifecycle']=copy.deepcopy(lifecycle)
        if intel_dirty:
            st_post_t['intel']=copy.deepcopy(intel_state)
        delivered_echo_ids=body.get('audit',{}).get('delivered_echo_ids') or []
        _consume_state_echoes(st_post_t, delivered_echo_ids)
        if task_completed and completed_task_info:
            base_pts,base_exp=engine.TASK_REWARDS.get(completed_task_info.get('tier','small'),engine.TASK_REWARDS['small'])
            pts=int((task_reward or {}).get('积分') or base_pts)
            exp=int((task_reward or {}).get('经验值') or base_exp)
            summary=f"「{completed_task_info['title']}」已达成（积分+{pts}，经验+{exp}；待领奖励：{completed_task_info['item_desc']}）"
            _append_state_echo(st_post_t,'task_completed',completed_task_info['id'],summary)
        save_store.save_bundle(stage,st_post_t,ly_post_t)
        rr._engine_call(engine.process_item_timers,str(memory_path),str(stage/rr.FILES[1]),action)
        memory=memory_path.read_text(encoding='utf-8')
        effective_items = parsed.get('effective_items')
        if effective_items is None:
            effective_items, _ = _filter_operation_duplicate_items(value['items'], body.get('operation'))
        if effective_items:
            host=events['host_events'];task=st_post_t.get('tasks') or {}
            additions=sum(item['entry']['action']=='add' for item in effective_items)
            purchases=sum(t.startswith('兑换道具_') for t in host)
            pending_eligible=had_pending_item or bool(task.get('pending_items'))
            if additions>purchases+int(pending_eligible):raise rr.RoundError('新增道具组数超过实际兑换或任务待发资格')
            for item in effective_items:
                entry=item['entry']
                if entry['action']=='add' and not purchases and not pending_eligible:
                    raise rr.RoundError('新增道具缺已接受兑换或任务待发资格')
                stage_items_text=(stage/rr.FILES[1]).read_text(encoding='utf-8') if (stage/rr.FILES[1]).is_file() else ''
                if entry['action']=='add':
                    if entry.get('id'):raise rr.RoundError('新增道具ID由执行器生成，不能覆盖已有编号')
                    if engine._find_item_block(stage_items_text,name=entry['name']):raise rr.RoundError('同名道具增发须保留已有登记字段，当前不自动改写')
                if entry['action']!='add':
                    original=engine._find_item_block(stage_items_text,item_id=entry.get('id',''))
                    if original is None:raise rr.RoundError('道具增量未指向真实活跃ID')
                    original_fields=engine._parse_item_block(original['block'])
                    original_name=re.search(r'【道具名称】：([^\n]+)',original['block'])[1].strip()
                    if entry['name']!=original_name:raise rr.RoundError('道具名称与真实ID不一致')
                    if entry['action']=='update':raise rr.RoundError('当前正式入口不允许任意覆写已有道具字段')
                    if entry['action']=='consume' and entry.get('quantity',1)>engine._int_of(original_fields['数量'],0):raise rr.RoundError('道具消耗量超过库存')
                    if entry.get('system_effect') and entry['system_effect']!=original_fields.get('系统效果',''):raise rr.RoundError('不能为已有物品臆造恢复效果')
                rr._engine_call(engine.update_item_catalog,runtime['memory_round'],[entry])
            if task.get('pending_items') and additions > purchases:
                st_tp,ly_tp,_=save_store.load_bundle(stage)
                plist=list((st_tp.get('tasks') or {}).get('pending_items') or [])
                if plist: plist.pop(0)
                st_tp.setdefault('tasks',{})['pending_items']=plist
                save_store.save_bundle(stage,st_tp,ly_tp)
    if body['operation'] and kind!='item' and not op_handled_early:
        op_now=body['operation']
        if isinstance(op_now, dict) and op_now.get('code') == 'use_item':
            cap_k_main = (str(op_now.get('item_id') or ''), str(op_now.get('target') or '').strip(), str(op_now.get('target_object') or '').strip())
            if id(op_now) in use_qty_cap_map:
                op_now = dict(op_now, quantity=use_qty_cap_map[id(op_now)])
            elif cap_k_main in use_qty_cap_map:
                op_now = dict(op_now, quantity=use_qty_cap_map[cap_k_main])
        op_clock=_clock_label({'clock':parsed['clock']})
        rr._engine_call(engine.apply_interaction_operation,op_now,clock_str=op_clock)
    item_receipt=None
    if kind=='item':
        item_receipt=parsed['cost']['item']
        rr._engine_call(engine.consume_story_recovery_item,item_receipt['item_id'],item_receipt['recovery'],runtime['memory_round'],quantity=item_receipt.get('quantity',1))
        runtime['item_recovered']+=item_receipt['recovery']
    data_before=json.loads((files.get('data.json') or b'{}').decode('utf-8'))
    crossed=parsed['runtime']['clock'] is not None and parsed['clock']['day']>parsed['runtime']['clock']['day']
    weekday=derive_weekday(data_before,memory_path.read_text(encoding='utf-8'),parsed['clock'],save_state=st_pre)
    hours=0
    clock_hour_ticks=0
    if kind not in ('item','pause'):
        old_clock=runtime['clock'];new_clock=parsed['clock']
        hours=max(0,(minute(new_clock)-minute(old_clock))//60) if old_clock else 0
        clock_hour_ticks=max(0,(minute(new_clock)//60)-(minute(old_clock)//60)) if old_clock else 0
        runtime['clock']=new_clock
        cur_presence=engine.parse_presence_from_memory(memory_path.read_text(encoding='utf-8'))
        player_loc_now=cur_presence['徐志北']['location']
        # 3.9 先应用剧情明确交代的场外人物临时改地（scene_state.npc_moves，绝不瞬移同场人物）
        arrivals_state=save_store.normalize_arrivals_state((st_pre.get('arrivals') if isinstance(st_pre,dict) else None))
        npc_moves_applied=[]
        if kind=='action' and isinstance(scene_state,dict) and isinstance(scene_state.get('npc_moves'),dict):
            nm_updates={}
            now_min_nm = minute(new_clock)
            for nm_who, nm_spec in scene_state['npc_moves'].items():
                info_cur=cur_presence.get(nm_who)
                if not info_cur or info_cur.get('location')==player_loc_now:
                    continue
                dst_loc=str(nm_spec.get('location') or '').strip()
                dst_reason=str(nm_spec.get('reason') or '临时外出安排').strip()[:40]
                if dst_loc and dst_loc!=player_loc_now and info_cur.get('location')!=dst_loc:
                    nm_updates[nm_who]={'location':dst_loc,'reason':dst_reason}
                    npc_moves_applied.append({'name':nm_who,'from':info_cur.get('location'),'to':dst_loc,'reason':dst_reason})
                    if nm_who in save_store.HEROINES:
                        arrivals_state.setdefault('move_locks', {})[nm_who] = {
                            'location': dst_loc,
                            'until_min': now_min_nm + 120,
                            'reason': dst_reason,
                            'set_round': int(runtime.get('memory_round') or 1),
                        }
            if nm_updates:
                rr._engine_call(engine.update_presence, nm_updates)
        # 3.95 剧情约定到场 ETA 登记（scene_state.npc_arrivals，目的地固定为玩家当前所在地）
        _st_arr_ref = locals().get('st_post_t') if isinstance(locals().get('st_post_t'), dict) else st_pre
        if kind=='action' and isinstance(scene_state,dict) and isinstance(scene_state.get('npc_arrivals'),dict):
            for na_who, na_spec in scene_state['npc_arrivals'].items():
                cur_na_loc = save_store.effective_npc_location(_st_arr_ref, na_who)
                if not cur_na_loc or cur_na_loc==player_loc_now:
                    continue
                na_reason=str(na_spec.get('reason') or '赶赴约定').strip()[:40] or '赶赴约定'
                try:
                    na_eta_min=max(5,min(120,int(na_spec.get('eta_min'))))
                except (TypeError,ValueError):
                    continue
                pending_new=[p for p in arrivals_state['pending'] if p.get('who')!=na_who]
                pending_new.append({
                    'who':na_who,'dest':player_loc_now,
                    'eta':_clock_after_minutes(new_clock,na_eta_min),
                    'reason':na_reason,'source':'story','set_at':copy.deepcopy(new_clock),
                })
                arrivals_state['pending']=pending_new[-3:]
        # 4. 先同步离场作息日程与已登记 ETA，再结算徐承邺监视矩阵（保证 co_present 与发现几率基于最新坐标）
        gate_intl={
            'scene_active':bool(kind=='action' and participants and not parsed['interruption'] and
                                (scene_state or {}).get('intimate_active',intl_pre.get('scene_active'))),
            'privacy':eff_privacy,
        }
        blocked_arrivals_now = []
        schedule_moves=npc_moves_applied+reconcile_offstage_presence(
            engine,memory_path,new_clock,weekday,player_loc_now,
            overnight=(parsed['sleep']['kind']=='overnight'),day_crossed=crossed,
            player_moved=bool(body.get('operation') and body['operation'].get('code')=='move_player'),
            intimate=gate_intl,arrivals=arrivals_state,action_index=runtime['action_index'],
            state_for_xcy=_st_arr_ref,blocked_arrivals_out=blocked_arrivals_now,
        )
        if kind=='action' or hours:
            vig_evidences={}
            for ev_item in (value.get('events') or []):
                if isinstance(ev_item,dict) and ev_item.get('group')=='vigilance_events':
                    ev_t=str(ev_item.get('target') or '')
                    ev_s=str(ev_item.get('evidence') or '').strip()
                    if ev_t and ev_s:
                        vig_evidences[ev_t]=(vig_evidences.get(ev_t,'')+' '+ev_s).strip()
            scene_prose_all=' '.join(str(m.get('text') or '') for m in _visible_prose_messages(body.get('messages') or []))
            st_vig_now,ms_vig,_=save_store.load_bundle(stage)
            intl_vig=st_vig_now.get('intimate') or {}
            vig_privacy_now=str(eff_privacy or intl_vig.get('privacy') or '')
            if events.get('vigilance_events'):
                events['vigilance_events']=engine.filter_vigilance_events(
                    st_vig_now.get('vigilance') or {},
                    events['vigilance_events'],
                    active_cast=active_cast,
                    event_evidences=vig_evidences,
                    scene_prose=scene_prose_all,
                    scene_privacy=vig_privacy_now,
                    intel_state=st_vig_now.get('intel') or {},
                    su_stats=(st_vig_now.get('panels') or {}).get('苏婉青') or {},
                    enforce_channel_gate=True,
                )
            if kind=='action' and not moved_now and parsed['sleep']['kind']=='none':
                _record_opportunities(st_vig_now,st_pre_snap,body,present_actors,new_clock['day'],action,facts,ev_mech_notes)
                _protect_annotation(engine,st_vig_now,body,present_actors,vig_privacy_now,events.get('vigilance_events') or {},vig_evidences,new_clock['day'],action,ev_mech_notes)
                save_store.save_bundle(stage,st_vig_now,ms_vig)
            host_biz_now=int(((st_vig_now.get('panels') or {}).get('系统宿主') or {}).get('商业嗅觉',0) or 0)
            h_skills_vig_now=list((st_vig_now.get('mechanics') or {}).get('host_skills') or [])
            non_witness_vig_tags={engine._event_tag('VIGILANCE_03'),engine._event_tag('VIGILANCE_04')}
            vig_has_non_witness=any(
                t in non_witness_vig_tags
                for tlist in ((events.get('vigilance_events') or {}).values())
                for t in (tlist or ())
            )
            vig_leverage_active=bool(leverage_triggered) or (bool(use_leverage) and vig_has_non_witness)
            if vig_leverage_active and not leverage_triggered and kind=='action':
                # 纯非目击警惕压制场景：若尚未部署护盾则消耗预备情报展开护盾；若已有护盾余量则以当前护盾态势生效不重复扣减好感护盾次数
                if existing_charges<=0 and leverage_armed:
                    intel_state['held']=[x for x in intel_state.get('held',[]) if x!=leverage_armed]
                    if leverage_armed not in intel_state.get('consumed',[]):
                        intel_state.setdefault('consumed',[]).append(leverage_armed)
                    intel_state['leverage_armed']=''
                    init_rem=3 if bool({'biz_mastery','biz_leverage_plus'} & set(h_skills_vig_now)) else 2
                    intel_state['leverage_charges']=init_rem
                    iname=next((it['name'] for it in (intel_catalog.get('items') or []) if it['id']==leverage_armed),leverage_armed)
                    leverage_triggered={'intel_id':leverage_armed,'intel_name':iname,'targets':sorted((events.get('vigilance_events') or {}).keys()),'remaining_charges':init_rem}
                    st_vi,ly_vi,_=save_store.load_bundle(stage)
                    st_vi['intel']=copy.deepcopy(intel_state)
                    save_store.save_bundle(stage,st_vi,ly_vi)
                else:
                    leverage_triggered={'intel_id':'SHIELD','intel_name':'商业杠杆护盾','targets':sorted((events.get('vigilance_events') or {}).keys()),'remaining_charges':existing_charges}

            _audit_pre_vig = body.get('audit') if isinstance(body.get('audit'), dict) else {}
            _wv_now_vig = []
            if isinstance(_audit_pre_vig.get('wager_verdicts'), list):
                _wv_now_vig.extend(w for w in _audit_pre_vig['wager_verdicts'] if isinstance(w, dict))
            elif isinstance(_audit_pre_vig.get('wager_verdict'), dict):
                _wv_now_vig.append(_audit_pre_vig['wager_verdict'])
            _st_vig_for_buffs = dict(st_vig_now, buffs=beat_buffs) if isinstance(beat_buffs, dict) else st_vig_now
            vig_stealth_flags = engine.collect_stealth_buff_flags(
                _st_vig_for_buffs, active_cast=active_cast, location=player_loc_now, sub_location=eff_sub_loc,
            )
            _vig_buffs_root = save_store.normalize_buffs_state(_st_vig_for_buffs.get('buffs'))
            _mental_cands = list(_vig_buffs_root.get('host') or ())
            mental_focus_vig_now = any(
                isinstance(_mb, dict) and int(_mb.get('turns') or 0) > 0
                and not _mb.get('spent')
                and str(_mb.get('domain') or '').strip().lower() == 'mental'
                and save_store.buff_effect_id(_mb, 'host') == 'focus'
                for _mb in _mental_cands
            )
            _cs_vig = save_store.normalize_concierge_services((st_vig_now.get('shop') or {}).get('concierge_services'))
            _cr_vig = _cs_vig.get('active_clear_room') or {}
            _clear_room_vig_active = bool(int(_cr_vig.get('turns', 0) or 0) > 0 and str(_cr_vig.get('location') or '') == player_loc_now)
            vig_trace_bonus_applied = set()
            deferred_xcy_return = {}
            _intimate_locked_vig = bool(
                (intl_pre.get('scene_active') or (isinstance(scene_state, dict) and scene_state.get('intimate_active')))
                and str(eff_privacy or intl_vig.get('privacy') or '') == 'locked_private'
            )
            rr._engine_call(
                engine.process_vigilance_system,
                events['vigilance_events'],
                events['shame_events'],
                str(memory_path),
                elapsed_hours=hours,
                roll_home=kind=='action',
                active_cast=active_cast,
                ds_events=events.get('ds_events'),
                depravity_events=events.get('depravity_events'),
                event_evidences=vig_evidences,
                scene_prose=scene_prose_all,
                scene_privacy=str(eff_privacy or intl_vig.get('privacy') or ''),
                traces=intl_vig.get('traces') or {},
                intel_state=st_vig_now.get('intel') or {},
                su_stats=(st_vig_now.get('panels') or {}).get('苏婉青') or {},
                enforce_channel_gate=True,
                host_biz=host_biz_now,
                leverage_active=vig_leverage_active,
                host_skills=h_skills_vig_now,
                heroine_passives={
                    hn: int((re.search(r'(\d+)', str(((st_vig_now.get('panels') or {}).get(hn) or {}).get('被动', '0'))) or [0, 0])[1])
                    for hn in save_store.HEROINES
                },
                stealth_cover_buff=int(vig_stealth_flags.get('host_blindspot', 0) or 0),
                clear_room_active=_clear_room_vig_active,
                stealth_blindspot_map=vig_stealth_flags.get('blindspot_levels') or {},
                mental_focus_buff=mental_focus_vig_now,
                heroine_affs={
                    hn: int(((st_vig_now.get('panels') or {}).get(hn) or {}).get('好感', 0) or 0)
                    for hn in save_store.HEROINES
                },
                resentment_map={
                    hn: int(((st_vig_now.get('npc_mind') or {}).get(hn) or {}).get('resentment', 0) or 0)
                    for hn in save_store.HEROINES
                },
                su_85_unlocked=bool((st_vig_now.get('mechanics') or {}).get('su_affection_85_unlocked')),
                wager_verdicts=_wv_now_vig or None,
                vigilance_state=st_vig_now.get('vigilance'),
                room_actors=after_room_actors,
                intimate_locked=_intimate_locked_vig,
                deferred_return_out=deferred_xcy_return,
                trace_bonus_applied_out=vig_trace_bonus_applied,
                calc_notes_out=ev_calc_notes,
            )
        if kind=='action':
            st_dir,ly_dir,_=save_store.load_bundle(stage)
            _audit_dir = body.get('audit') if isinstance(body.get('audit'), dict) else {}
            st_dir['director']=advance_director_dict(
                store.root,
                st_dir.get('director'),
                location=player_loc_now,
                director_roll=_audit_dir.get('director_roll'),
                effective_progress=bool((value.get('conditions') or {}).get('effective_progress')),
                had_events=bool(any(events[g] for g in events)),
                memory_fact=(value.get('memory') or {}).get('fact',''),
                director_echo=parsed.get('director_echo'),
                active_cast=active_cast,
                new_clock=new_clock,
                day_crossed=crossed,
                beat_steps=seal_beat_steps,
                extra_director_rolls=_audit_dir.get('cluster_director_rolls'),
                save_state=st_dir,
            )
            save_store.save_bundle(stage,st_dir,ly_dir)
    if crossed or parsed['sleep']['kind']=='overnight':
        st_day,ly_day,_=save_store.load_bundle(stage)
        cur_day_num=int((parsed.get('clock') or {}).get('day') or 1)
        engine.advance_physiology(st_day,cur_day_num,max(1,runtime['action_index']))
        for _h_ov in save_store.HEROINES:
            st_day.setdefault('counters',{})['空耗_连续未纾解_'+_h_ov]=0
        save_store.save_bundle(stage,st_day,ly_day)
    st_cap_check,_,_=save_store.load_bundle(stage)
    host_law_prof_commit=save_store.compute_host_stamina_profile(
        st_cap_check,
        base_max=int(config(store.root)['resource']['maximum']),
    )
    host_sta_max_commit=int(host_law_prof_commit['stamina_max'])
    host_endure_commit=int(host_law_prof_commit['endure_level'])
    rest_choice = rest_intent(body.get('selection')) if kind=='rest' else None
    _rest_start_clk = (parsed.get('runtime') or {}).get('clock') if isinstance(parsed, dict) else None
    _rest_start_h = int(str((_rest_start_clk or {}).get('time') or '12:00')[:2])
    _rest_end_h = int(str((parsed.get('clock') or {}).get('time') or '00:00')[:2])
    rest_overnight = bool(
        rest_choice
        and int(rest_choice.get('hours') or 0) >= 6
        and (crossed or _rest_start_h < 6)
        and 5 <= _rest_end_h <= 12
    )
    if parsed['sleep']['kind']=='overnight' or rest_overnight:
        # 跨夜安稳睡眠（含跨夜长休 REST>=6h）：宿主恢复至动态体力上限；体液锁定跨夜衰减6回合；未失眠女主恢复体力(孕期上限88)、残余高潮清零、堕落<30且欲望<15时羞耻防线微幅回弹+1，并即时夹紧羞耻上限
        st_ov,ly_ov,_=save_store.load_bundle(stage)
        ins_map=st_ov['mechanics'].get('insomnia_applied') or {}
        # 1. 统一跨夜 Buff 衰减（体液锁定 -6，其余常规临时 host/zone/actor Buff 跨夜自然消退并记入 just_expired_buffs；本轮睡前新挂道具 Buff 豁免首夜秒清）
        engine.tick_state_buffs(
            st_ov,
            shame_events=None,
            present_actors=(),
            new_clock=parsed['clock'],
            overnight=True,
            clear_prev_expired=(kind != 'action'),
            preserve_overnight_keys=mounted_this_turn_buff_keys,
        )
        ov_phys_map=engine.physiology_cycle_info(int((parsed.get('clock') or {}).get('day', 1) or 1)) if hasattr(engine, 'physiology_cycle_info') else {}
        ov_patch={'系统宿主':{'体力':host_sta_max_commit}}
        for hname in save_store.HEROINES:
            ov_patch[hname]={'高潮':0}
            cur_h_sta=int(st_ov['panels'][hname]['体力'])
            cur_h_shame=int(st_ov['panels'][hname].get('羞耻',100))
            cur_h_dep=int(st_ov['panels'][hname].get('堕落',0))
            cur_h_des=int(st_ov['panels'][hname].get('欲望',0))
            is_h_preg=bool(st_ov['panels'][hname].get('怀孕'))
            st_ov['counters'][f'空耗_连续未纾解_{hname}']=0
            if cur_h_des>10:
                ov_patch[hname]['欲望']=min(cur_h_des,max(25 if cur_h_dep>=60 else 10,cur_h_des-30))
            dep_coef=0.6
            shame_cap=min(35 if is_h_preg else 100,max(0,100-int(cur_h_dep*dep_coef)))
            if not ins_map.get(hname,False):
                h_ov_hormone=str(((ov_phys_map or {}).get(hname) or {}).get('hormone_phase') or '')
                sta_gain=40+(0 if is_h_preg else engine.cycle_recovery(hname,h_ov_hormone,cur_h_sta))
                sta_cap=88 if is_h_preg else 100
                ov_patch[hname]['体力']=min(sta_cap,cur_h_sta+sta_gain) if cur_h_sta<sta_cap else cur_h_sta
                if cur_h_dep<30 and cur_h_des<15:
                    new_ov_shame = min(shame_cap,cur_h_shame+1)
                    ov_patch[hname]['羞耻']=new_ov_shame
                    if new_ov_shame > cur_h_shame:
                        ev_mech_notes.append(f'{hname} 低堕落安稳跨夜：羞耻防线微幅回稳 +1（{cur_h_shame}→{new_ov_shame}）')
            # 堕落抬升或孕期后确保羞耻立即夹紧至 shame_cap
            if '羞耻' not in ov_patch[hname] and cur_h_shame>shame_cap:
                ov_patch[hname]['羞耻']=shame_cap
            st_ov['mechanics']['insomnia_applied'][hname]=False
        for ch,ch_vals in ov_patch.items():
            for ak,av in ch_vals.items():
                st_ov['panels'][ch][ak]=av
        save_store.save_bundle(stage,st_ov,ly_ov)
        runtime['item_recovered']=0
        if rest_overnight:
            ev_mech_notes.append(f"跨夜长休（{rest_choice['hours']}小时）已完成整夜周期重置")
    # 短暂休整/打断休息（sleep.kind == 'interrupted'）解锁精力调息统筹或持有 L3 宿主续航法则时为宿主回体
    h_skills_hr=set(((st_pre.get('mechanics') or {}).get('host_skills') or []))
    if parsed['sleep']['kind']=='interrupted' and parsed['elapsed']>=30 and ('vitality_pacing' in h_skills_hr or host_endure_commit>=3):
        st_nap,ly_nap,_=save_store.load_bundle(stage)
        cur_sta_nap=int(st_nap['panels']['系统宿主'].get('体力',0) or 0)
        nap_raw=(15 if 'vitality_pacing' in h_skills_hr else 0)+(5 if host_endure_commit>=3 else 0)
        if cur_sta_nap<host_sta_max_commit and nap_raw>0:
            gain_nap=min(nap_raw,host_sta_max_commit-cur_sta_nap)
            if gain_nap>0:
                st_nap['panels']['系统宿主']['体力']=cur_sta_nap+gain_nap
                save_store.save_bundle(stage,st_nap,ly_nap)
                ev_mech_notes.append(f'短暂休整回体 +{gain_nap}')
    # 玩家选择的短时日间休息：按所选小时数每小时回 10 点体力，封顶当前体力上限（跨夜长休已走上方整夜重置）
    if rest_choice and not rest_overnight:
        st_rest,ly_rest,_=save_store.load_bundle(stage)
        cur_sta_rest=int(st_rest['panels']['系统宿主'].get('体力',0) or 0)
        gain_rest=min(rest_choice['hours']*REST_RECOVERY_PER_HOUR,host_sta_max_commit-cur_sta_rest)
        if gain_rest>0:
            st_rest['panels']['系统宿主']['体力']=cur_sta_rest+gain_rest
            save_store.save_bundle(stage,st_rest,ly_rest)
            ev_mech_notes.append(f"休息回体 +{gain_rest}（{rest_choice['hours']}小时）")
    # 非亲密跨完整整点宿主自然微缓气：+4/h（vitality_pacing 专长 +6/h，封顶 30），默认封顶 +24，不绕过整夜满血机制
    if (kind=='action' and clock_hour_ticks>=1
            and parsed['sleep']['kind'] not in ('overnight','collapse')
            and not bool(intl_pre.get('scene_active'))
            and not bool((scene_state or {}).get('intimate_active'))):
        rec_cfg=(config(store.root).get('resource') or {}).get('hourly_stamina_recovery') or {}
        has_vp_hr='vitality_pacing' in h_skills_hr
        hr_rate=int(rec_cfg.get('vitality_pacing',6) if has_vp_hr else rec_cfg.get('base',4))
        hr_cap=max(0,int((rec_cfg.get('vitality_pacing_max_per_step',30) if has_vp_hr else rec_cfg.get('max_per_step',24)) or 24))
        if host_endure_commit>=3:
            hr_cap+=5
        st_hr,ly_hr,_=save_store.load_bundle(stage)
        cur_sta_hr=int(st_hr['panels']['系统宿主'].get('体力',0) or 0)
        if cur_sta_hr<host_sta_max_commit and hr_rate>0 and hr_cap>0:
            raw_hr=clock_hour_ticks*hr_rate+(5 if host_endure_commit>=3 else 0)
            gain_hr=min(hr_cap,raw_hr,host_sta_max_commit-cur_sta_hr)
            if gain_hr>0:
                st_hr['panels']['系统宿主']['体力']=cur_sta_hr+gain_hr
                save_store.save_bundle(stage,st_hr,ly_hr)
                ev_mech_notes.append(f'跨时缓气回体 +{gain_hr}（{clock_hour_ticks}小时）')
    # Phase is decided after the scene transition, using the next available A tier.
    was_resting=runtime['phase']=='resting'
    # 最终统一同步 P3 纯 JSON 真相（save_state.json + memory_store.json）与单向可读视图
    st_final,ms_final,_=save_store.load_bundle(stage)
    if kind not in ('item','pause'):
        st_final['arrivals']=arrivals_state
    else:
        arrivals_prev=save_store.normalize_arrivals_state(st_final.get('arrivals'))
        st_final['arrivals']=arrivals_prev
    st_final['runtime'].update({k:v for k,v in runtime.items() if k!='version'})
    intimate_meta={'stealth_alert':False,'high_risk_devices':[]}
    if kind=='item':
        prev_washed_keep = list(((data_before.get('last_settlement') or {}).get('intimate_meta') or {}).get('washed_heroines') or ())
        if prev_washed_keep:
            intimate_meta['washed_heroines'] = prev_washed_keep
    if kind=='pause':
        intimate_meta['pace']='ended'
        engine.break_pace(st_final)
        for slot in st_final['mechanics']['passive_events'].values():
            slot.pop('arrangement',None)
        intl = st_final['intimate']
        intl['noise_risk'] = max(0, int(intl.get('noise_risk', 0) or 0) - 20)
        intl.update(scene_active=False,session_beats=0,session_orgasms={h:0 for h in save_store.HEROINES},
                    session_intimate_aff={h:0 for h in save_store.HEROINES},
                    session_charm_gained=False,session_econ_climax_paid=False)
        intl['host_phys'].update(session_releases=0,edging_streak=0)
        for row in facts:
            if row.get('player_pause'):
                rel = st_final['npc_mind'][row['heroine']].setdefault('relations',{})
                rel.setdefault('pending',{}).setdefault('玩家暂停',runtime['memory_round'])
    elif kind!='item':
        res_cfg=(config(store.root).get('resource') or {})
        _audit_now_int = body.get('audit') if isinstance(body.get('audit'), dict) else {}
        _dir_cats_all = []
        if isinstance(_audit_now_int.get('director_roll'), dict):
            _dir_cats_all.append(str(_audit_now_int['director_roll'].get('category') or ''))
        for _dr_item in (_audit_now_int.get('cluster_director_rolls') or _audit_now_int.get('director_rolls') or ()):
            if isinstance(_dr_item, dict):
                _dir_cats_all.append(str(_dr_item.get('category') or ''))
        dir_roll_cat = (
            'erotic_accident' if 'erotic_accident' in _dir_cats_all
            else ('high_tension' if 'high_tension' in _dir_cats_all else (_dir_cats_all[0] if _dir_cats_all else ''))
        )
        # 聚合门外延后迫近、手机静音翻扣与徐承邺早归延后作为激发转移源
        extra_adr_sources = []
        if locals().get('blocked_arrivals_now'):
            extra_adr_sources.append('imminent_door')
        try:
            import micro_interaction as _mi_adr
            _ep_file_adr = store.root / '.round-runtime/save-epoch.json'
            _cur_ep_adr = ''
            if _ep_file_adr.is_file():
                try:
                    _cur_ep_adr = str(json.loads(_ep_file_adr.read_bytes()).get('epoch') or '')
                except Exception:
                    _cur_ep_adr = ''
            _prt_adr = _mi_adr.load_phone_runtime(store.root, save_epoch=_cur_ep_adr or None)
            if _prt_adr.get('pending_mute_flip_adr'):
                extra_adr_sources.append('phone_mute_flip')
                _prt_adr['pending_mute_flip_adr'] = False
                if _cur_ep_adr:
                    _prt_adr['save_epoch'] = _cur_ep_adr
                # Stage updated phone_store so interaction_runtime.settle commits it atomically inside RoundStore 2PC WAL
                _staged_phone = stage / save_store.PHONE_STORE_PATH
                _staged_phone.parent.mkdir(parents=True, exist_ok=True)
                _prt_adr['version'] = save_store.PHONE_SCHEMA_VERSION
                _prt_adr['updated_at'] = time.time()
                rr._atomic(_staged_phone, rr._json(_prt_adr))
        except Exception:
            pass
        _def_xcy = locals().get('deferred_xcy_return') if isinstance(locals().get('deferred_xcy_return'), dict) else {}
        if _def_xcy.get('dest'):
            _arr_fin = st_final.setdefault('arrivals', save_store.default_arrivals())
            _pend_xcy = [p for p in (_arr_fin.get('pending') or []) if p.get('who') != '徐承邺']
            _pend_xcy.append({
                'who': '徐承邺',
                'dest': _def_xcy['dest'],
                'eta': _clock_after_minutes(parsed['clock'], 5),
                'reason': _def_xcy.get('reason') or '提前结束行程折返',
                'source': 'vigilance_roll',
                'set_at': copy.deepcopy(parsed['clock']),
            })
            _arr_fin['pending'] = _pend_xcy[-3:]
            if _def_xcy['dest'] == player_loc_now and 'imminent_door' not in extra_adr_sources:
                extra_adr_sources.append('imminent_door')
            ev_calc_notes.append(dict(scope='vigilance', target='徐承邺', text='门外迫近预警：徐承邺已提前折返并在门外逼近', level='warn'))
        pre_loc_snap = str((((st_pre_snap.get('presence') or {}).get('徐志北') or {}).get('location')) or '')
        prev_present_for_wd = list(intl_pre.get('present_actors') or ())
        if not prev_present_for_wd and pre_loc_snap:
            prev_present_for_wd = [
                h for h in save_store.HEROINES
                if str(((st_pre_snap.get('presence') or {}).get(h) or {}).get('location') or '') == pre_loc_snap
            ]
        _wv_now_int = []
        if isinstance(_audit_now_int.get('wager_verdicts'), list):
            _wv_now_int.extend(w for w in _audit_now_int['wager_verdicts'] if isinstance(w, dict))
        elif isinstance(_audit_now_int.get('wager_verdict'), dict):
            _wv_now_int.append(_audit_now_int['wager_verdict'])
        intimate_meta=engine.advance_intimate_state(
            st_final,
            events,
            scene_state=scene_state,
            active_cast=present_actors,
            building_cast=active_cast,
            sleep_kind=('overnight' if rest_overnight else parsed['sleep']['kind']),
            location_changed=moved_now,
            category=('REST' if (rest_choice and not rest_overnight) else value.get('category','A')),
            prose_text=prose_joined, facts=facts,
            player_input=str(body.get('input') or body.get('action') or ''),
            clock_str=_clock_label({'clock':parsed['clock']}),
            location=player_loc_now,
            elapsed_hours=hours,
            operation=op_now_all,
            vigor_costs=res_cfg.get('vigor_costs'),
            body_acts=resolved_body_acts,
            charm_gained_this_turn=charm_gained_now,
            physiology_map=engine.physiology_cycle_info(int((parsed.get('clock') or runtime.get('clock') or {}).get('day', 1) or 1)) if hasattr(engine, 'physiology_cycle_info') else None,
            director_category=dir_roll_cat,
            beat_buffs=beat_buffs, prior_panels=st_pre_snap['panels'], elapsed_minutes=parsed['elapsed'],
            prev_present_actors=prev_present_for_wd, beat_levels=beat_levels, interruption=parsed['interruption'],
            prev_washed=((data_before.get('last_settlement') or {}).get('intimate_meta') or {}).get('washed_heroines') or (),
            consent_map=parsed.get('consent') or None,
            beat_steps=seal_beat_steps,
            climax_held_targets=held_climax_now,
            climax_heroines=auto_climax,
            wager_verdicts=_wv_now_int or None,
            charm_bt_heroines=charm_bt_now or None,
            pre_micro_states=locals().get('pre_micro_states'),
            extra_adrenaline_sources=extra_adr_sources or None,
            after_room=after_room_actors,
            host_release_msg_idx=parsed.get('host_release_msg_idx'),
            calc_notes_out=ev_calc_notes,
        )
        # 落地远程暗镜留证沉淀、商业/眼线线索留证、没收通知与正面出示核销
        _spy_map_fin = st_final.setdefault('mechanics', save_store.default_mechanics()).setdefault('spycam_evidence', {})
        for _h_rem20 in locals().get('remote_spycam_sh20_hits') or ():
            _dev_id_20 = str((op_now_all or {}).get('item_id') or '')
            _dev_obj_20 = next((d for d in ((st_final.get('items') or {}).get('deployed') or ()) if isinstance(d, dict) and d.get('id') == _dev_id_20), {})
            _ch_20 = save_store.device_channel(_dev_obj_20) or 'video'
            _med_20 = '私密音频' if _ch_20 == 'audio' else '私密画面'
            _spy_map_fin[_h_rem20] = {
                'item_id': _dev_id_20,
                'location': str(_dev_obj_20.get('location') or ''),
                'spot': str(_dev_obj_20.get('spot') or '隐蔽角落'),
                'channel': _ch_20,
                'day': max(1, int((parsed.get('clock') or {}).get('day') or 1)),
                'round': max(1, int(runtime.get('memory_round') or 1)),
                'summary': f'暗镜录下{_h_rem20}私下失态{_med_20}把柄（当面出示可彻底击穿心防）',
                'used': False,
            }
            _mast_map_fin = st_final['mechanics'].setdefault('masturbation_trace', {h: 0 for h in save_store.HEROINES})
            _mast_map_fin[_h_rem20] = max(2, int(_mast_map_fin.get(_h_rem20, 0) or 0))
            ev_calc_notes.append(dict(scope='stealth', target=_h_rem20, text=f'暗镜留证已沉淀：录下{_h_rem20}私下失态{_med_20}把柄，当面出示可引爆心防击穿', level='positive'))
        for _h_use20 in locals().get('consumed_spycam_ev_targets') or ():
            _spy_map_fin.pop(_h_use20, None)
            ev_calc_notes.append(dict(scope='shame', target=_h_use20, text=f'当面亮出暗镜留证：{_h_use20}心理防线彻底失守', level='positive'))

        newly_recorded_spycam_clues = []
        if (
            kind == 'action'
            and isinstance(op_now_all, dict)
            and op_now_all.get('code') == 'inspect_deployed'
            and isinstance(scene_state, dict)
            and isinstance(scene_state.get('spycam_clues'), list)
        ):
            _dev_id_cl = str(op_now_all.get('item_id') or '')
            _dev_obj_cl = next(
                (d for d in ((st_pre_snap.get('items') or {}).get('deployed') or ()) if isinstance(d, dict) and d.get('id') == _dev_id_cl),
                None,
            ) or next(
                (d for d in ((st_final.get('items') or {}).get('deployed') or ()) if isinstance(d, dict) and d.get('id') == _dev_id_cl),
                {},
            )
            _dev_loc_cl = str(_dev_obj_cl.get('location') or '')
            _dev_spot_cl = str(_dev_obj_cl.get('spot') or '隐蔽角落')
            _dev_ch_cl = save_store.device_channel(_dev_obj_cl) or 'video'
            _intl_pre_cl = st_pre_snap.get('intimate') if isinstance(st_pre_snap.get('intimate'), dict) else {}
            _sub_pre_cl = str(_intl_pre_cl.get('sub_location') or '')
            _same_room_cl = bool(
                player_loc_now == _dev_loc_cl
                and _intl_pre_cl.get('room_confirmed')
                and engine.zone_matches_scene(_dev_obj_cl, _dev_loc_cl, _sub_pre_cl)
                and engine.spot_matches_sub_location(_dev_obj_cl.get('spot'), _sub_pre_cl)
            )
            _rem_cast_cl = set(save_store.resolve_device_remote_cast(
                st_pre_snap, st_pre_snap.get('presence') or {}, player_loc_now, _dev_obj_cl, same_room=_same_room_cl,
            ))
            _clues_list_fin = st_final['mechanics'].setdefault('spycam_clues', [])
            _opp_intel_fin = st_final['mechanics'].setdefault('host_opportunities', save_store._host_opportunities({})).setdefault('intel', {})
            _intel_box_fin = st_final.setdefault('intel', save_store.default_state()['intel'])
            _intel_done_fin = set(_intel_box_fin.get('held') or ()) | set(_intel_box_fin.get('consumed') or ())
            _visible_prose_cl = '\n'.join(str(m.get('text') or '') for m in _visible_prose_messages(body.get('messages') or []))
            for _raw_cl in scene_state['spycam_clues'][:2]:
                if not isinstance(_raw_cl, dict):
                    continue
                _ctgt = str(_raw_cl.get('target') or '').strip()
                _csum = str(_raw_cl.get('summary') or '').strip()[:90]
                _cevid = str(_raw_cl.get('evidence') or '').strip()
                if not _csum or not _cevid or not _evidence_matches(_cevid, _visible_prose_cl, allow_subtext=False):
                    if _csum:
                        ev_calc_notes.append(dict(scope='stealth', target=_ctgt or '暗镜', text=f'暗镜线索未匹配到正文可见原句，已跳过：{_csum[:28]}', level='info'))
                    continue
                _cintel = str(_raw_cl.get('intel_id') or '').strip()
                _ckind = str(_raw_cl.get('kind') or 'intel').strip()
                # 严格拆分「徐承邺商业并购漏洞（INTEL-003）」与「非情报查岗/返程动向」，严禁凭日常返程/查岗解锁 INTEL-003
                _xcy_biz_proof_ok = bool(
                    _rem_cast_cl
                    and any(tok in _cevid for tok in ('徐承邺', '承邺', '大哥', '并购', '收购'))
                    and any(tok in _cevid for tok in ('并购', '收购', '担保', '标的'))
                    and any(tok in _cevid for tok in ('漏洞', '估值', '合规', '违约', '风险', '暗账', '虚报', '背调'))
                )
                _xcy_whereabouts_ok = bool(
                    _rem_cast_cl
                    and _ctgt == '徐承邺'
                    and not _cintel
                    and any(tok in _cevid for tok in ('徐承邺', '承邺', '大哥'))
                    and any(tok in _cevid for tok in ('返程', '查岗', '回宅', '回来', '动向'))
                )
                if _cintel == 'INTEL-003':
                    if not _xcy_biz_proof_ok:
                        ev_calc_notes.append(dict(scope='stealth', target=_ctgt or '暗镜', text='暗镜线索缺少徐承邺并购漏洞实证，已跳过 INTEL-003 解锁', level='info'))
                        continue
                    _ctgt = '徐承邺'
                elif _ctgt not in _rem_cast_cl and not _xcy_whereabouts_ok:
                    ev_calc_notes.append(dict(scope='stealth', target=_ctgt or '暗镜', text=f'暗镜线索对象 {_ctgt} 不在监控范围内，已跳过', level='info'))
                    continue
                _intel_owner_map = {'INTEL-001': '沈知韫', 'INTEL-002': '苏婉青', 'INTEL-003': '徐承邺'}
                if _cintel and _intel_owner_map.get(_cintel) and _ctgt != _intel_owner_map[_cintel]:
                    _cintel = ''
                _cid = f"clue-{_cintel or _ckind}-{_ctgt}"
                _entry_cl = {
                    'id': _cid,
                    'kind': _ckind,
                    'target': _ctgt,
                    'intel_id': _cintel,
                    'location': _dev_loc_cl,
                    'spot': _dev_spot_cl,
                    'channel': _dev_ch_cl,
                    'day': max(1, int((parsed.get('clock') or {}).get('day') or 1)),
                    'round': max(1, int(runtime.get('memory_round') or 1)),
                    'summary': _csum,
                    'claimed': False,
                }
                _clues_list_fin[:] = [x for x in _clues_list_fin if not (isinstance(x, dict) and x.get('id') == _cid)]
                _clues_list_fin.append(_entry_cl)
                del _clues_list_fin[:-12]
                newly_recorded_spycam_clues.append(_entry_cl)
                if _cintel and _cintel not in _intel_done_fin:
                    _opp_intel_fin.setdefault(_cintel, action)
                    if _cintel == 'INTEL-002':
                        _intel_box_fin['su_ab_contacts'] = max(3, int(_intel_box_fin.get('su_ab_contacts') or 0))
                    ev_calc_notes.append(dict(scope='intel', target=_ctgt, text=f'暗镜截获关键线索（{_cintel}）：{_csum}（可前往商业情报面板核验入库）', level='positive'))
                else:
                    ev_calc_notes.append(dict(scope='stealth', target=_ctgt, text=f'暗镜截获异常动向：{_csum}', level='info'))

        # 将 100% 没收告警同步写入 staged 存档/phone_store.json（同进 RoundStore 2PC WAL）
        _seized_now_list = list((intimate_meta or {}).get('seized_devices') or ())
        if _seized_now_list:
            try:
                import micro_interaction as _mi_sz
                _staged_phone_sz = stage / save_store.PHONE_STORE_PATH
                _ep_file_sz = store.root / '.round-runtime/save-epoch.json'
                _cur_ep_sz = ''
                if _ep_file_sz.is_file():
                    try:
                        _cur_ep_sz = str(json.loads(_ep_file_sz.read_bytes()).get('epoch') or '')
                    except Exception:
                        _cur_ep_sz = ''
                if _staged_phone_sz.is_file():
                    _prt_sz = json.loads(_staged_phone_sz.read_text(encoding='utf-8'))
                    if _cur_ep_sz and str(_prt_sz.get('save_epoch') or '') != _cur_ep_sz:
                        _prt_sz['save_epoch'] = _cur_ep_sz
                        _prt_sz['pending_bridge'] = []
                        _prt_sz['sent_in_gap'] = 0
                        _prt_sz['pending_sends'] = 0
                        _prt_sz['pending_send_locks'] = []
                        _prt_sz['gap_anchor_id'] = ''
                        _prt_sz['meetup_gap_anchor_id'] = ''
                        _prt_sz['pending_mute_flip_adr'] = False
                else:
                    _prt_sz = _mi_sz.load_phone_runtime(store.root, save_epoch=_cur_ep_sz or None)
                _notices_sz = list(_prt_sz.get('seized_notices') or [])
                for _sd in _seized_now_list:
                    _notices_sz.append({
                        'id': str(_sd.get('id') or ''),
                        'name': str(_sd.get('name') or '隐蔽装置'),
                        'location': str(_sd.get('location') or ''),
                        'spot': str(_sd.get('spot') or ''),
                        'finder': str(_sd.get('finder') or ''),
                        'clock': str(_sd.get('clock') or ''),
                        'reason': str(_sd.get('reason') or '已被察觉拆除'),
                    })
                _prt_sz['seized_notices'] = _notices_sz[-4:]
                _prt_sz['version'] = save_store.PHONE_SCHEMA_VERSION
                _prt_sz['updated_at'] = time.time()
                _staged_phone_sz.parent.mkdir(parents=True, exist_ok=True)
                rr._atomic(_staged_phone_sz, rr._json(_prt_sz))
            except Exception:
                pass

        # 核验 Stage 2 结构化 phone_events（仅允许正文可见子串实证，零旁白误抓）
        verified_phone_events = []
        if kind == 'action' and isinstance(scene_state, dict) and isinstance(scene_state.get('phone_events'), list):
            _vis_phone_txt = '\n'.join(str(m.get('text') or '') for m in _visible_prose_messages(body.get('messages') or []))
            for _pev in scene_state['phone_events'][:2]:
                if not isinstance(_pev, dict):
                    continue
                _pevid = str(_pev.get('evidence') or '').strip()
                if not _pevid or not _evidence_matches(_pevid, _vis_phone_txt, allow_subtext=False):
                    _p_ct = str(_pev.get('contact') or '').strip()
                    if _p_ct:
                        ev_calc_notes.append(dict(scope='phone', target=_p_ct, text=f'手机消息事件（{_p_ct}）缺少正文可见依据，已跳过同步', level='info'))
                    continue
                verified_phone_events.append(dict(_pev))
        # 消费隔墙异响同栋嫌疑女主：写入导演隔墙疑心种子与暗箱心事线索
        for _off_h in (intimate_meta.get('offroom_noise_suspects') or ()):
            if _off_h in save_store.HEROINES:
                _d_off = st_final.setdefault('director', save_store.default_director())
                _sid_off = f'SEED_NOISE_SUSPECT_{_off_h}'
                _ps_off = [s for s in (_d_off.get('pending_seeds') or []) if isinstance(s, dict) and s.get('seed_id') != _sid_off]
                _ps_off.append({'seed_id': _sid_off, 'summary': f'{_off_h}隔墙听见异常压抑动静，心底暗生疑窦与窥探欲', 'age': 0})
                _d_off['pending_seeds'] = _ps_off[-3:]
                _m_off = st_final.setdefault('npc_mind', {}).setdefault(_off_h, {})
                if isinstance(_m_off, dict):
                    _m_off['preoccupation'] = '方才隔墙隐约听见异常细碎声响，心头狐疑未消、暗暗留意两人动静'[:64]
        if gift_post_ac_bonus:
            _ac_post_gh = st_final.setdefault('intimate', save_store.default_intimate()).setdefault('acute_shame', {h: 0 for h in save_store.HEROINES})
            for _gh_n, _gh_d in gift_post_ac_bonus.items():
                if _gh_n in save_store.HEROINES and int(_gh_d or 0) > 0:
                    _ac_post_gh[_gh_n] = min(100, int(_ac_post_gh.get(_gh_n, 0) or 0) + int(_gh_d))
        if kind == 'action':
            _st_post_for_sf = dict(st_final, buffs=beat_buffs) if isinstance(beat_buffs, dict) else st_final
            _post_sf = engine.collect_stealth_buff_flags(
                _st_post_for_sf, active_cast=active_cast, location=player_loc_now, sub_location=eff_sub_loc,
            )
            engine.reconcile_post_intimate_vigilance(
                st_final,
                intimate_meta,
                events,
                location=player_loc_now,
                privacy=str(st_final['intimate'].get('privacy') or eff_privacy),
                present_actors=present_actors,
                already_trace_bonus_targets=locals().get('vig_trace_bonus_applied'),
                stealth_flags=_post_sf,
                mental_focus_buff=bool(locals().get('mental_focus_vig_now', False)),
                clear_room_active=bool(locals().get('_clear_room_vig_active', False)),
                host_skills=list((st_final.get('mechanics') or {}).get('host_skills') or ()),
                calc_notes_out=ev_calc_notes,
            )
        washed_now = intimate_meta.get('washed_heroines') if isinstance(intimate_meta, dict) else None
        if washed_now and parsed['sleep']['kind'] != 'overnight' and not rest_overnight:
            t_sh06_w = engine._event_tag('SHAME_06')
            t_sh07_w = engine._event_tag('SHAME_07')
            t_ds17_w = engine._event_tag('DS_17')
            skip_cool_w = {
                h for h in save_store.HEROINES
                if (t_sh06_w in ((events.get('shame_events') or {}).get(h) or ()))
                or (t_sh07_w in ((events.get('shame_events') or {}).get(h) or ()))
                or (t_ds17_w in ((events.get('ds_events') or {}).get(h) or ()))
            }
            engine.apply_wash_buff_decay(
                st_final,
                washed_now,
                new_clock=parsed['clock'],
                skip_desire_cool_targets=skip_cool_w,
                calc_notes_out=ev_calc_notes,
            )
            for _wh_u in washed_now:
                if _wh_u in save_store.HEROINES and _wh_u not in skip_cool_w:
                    st_final.setdefault('counters', {})[f'空耗_连续未纾解_{_wh_u}'] = 0
        if parsed['sleep']['kind']=='overnight' or rest_overnight or moved_now:
            st_final.setdefault('mechanics',{})['charm_scene_used']=False
        elif charm_gained_now:
            st_final.setdefault('mechanics',{})['charm_scene_used']=True
    final=st_final['panels']['系统宿主']['体力']
    minimum=_cost_profile(config(store.root)['resource'],st_final)['minimum']
    low=final<minimum or parsed['sleep']['kind']=='collapse' or (kind=='pause' and was_resting)
    closed=not was_resting and (crossed or low) and kind not in ('pause','item')
    if closed:
        runtime['last_closed']=runtime['memory_round']
        runtime['memory_round']+=1
        runtime['closed_by']=body['request_id']
    runtime['phase']='resting' if low else 'ready'
    st_final['runtime'].update({k:runtime[k] for k in ('phase','last_closed','memory_round','closed_by')})
    wardrobe_equipped_info=None
    wardrobe_rejected_info=None
    if kind!='item' and isinstance(op_now_all,dict) and op_now_all.get('code')=='equip_wardrobe':
        rec_w=str(op_now_all.get('recipient') or '').strip()
        wid_w=str(op_now_all.get('item_id') or '').strip()
        w_item_obj=engine.find_wardrobe_owned_item(st_final, rec_w, wid_w)
        if w_item_obj:
            ss_w=scene_state if isinstance(scene_state,dict) else {}
            wear_result = _gift_outcome(op_now_all,ss_w,events,body['messages'],
                                        item_name=w_item_obj['name'],present=present_actors)
            if wear_result.get('final_worn'):
                eq_res=engine.equip_wardrobe_item(
                    st_final, rec_w, wid_w,
                    record_just_equipped=True,
                    current_round=int(runtime.get('memory_round') or 1),
                )
                wardrobe_equipped_info={
                    'recipient':rec_w,
                    'item_id':eq_res['item']['id'],
                    'item_name':eq_res['item']['name'],
                    'slot':eq_res['slot'],
                    'replaced':eq_res['replaced'],
                }
            elif wear_result.get('worn_in_scene') and not wear_result.get('final_worn'):
                # Wore it in scene, then took it off before scene end: count 1 wear, not equipped at end, aura suspended
                w_item_obj['worn_count']=int(w_item_obj.get('worn_count') or 0)+1
                w_item_obj['last_worn_round']=int(runtime.get('memory_round') or 1)
                engine.unequip_wardrobe_item_by_id(st_final, rec_w, wid_w)
            else:
                wardrobe_rejected_info={'recipient':rec_w,'item_id':wid_w,'item_name':w_item_obj['name']}
    shop_added=[]
    shop_rejected=[]
    if kind=='action':
        shop_q=detect_shop_custom_request(str(body.get('input') or body.get('action') or ''))
        if shop_q:
            raw_shop_adds=list(scene_state.get('shop_adds') or []) if isinstance(scene_state,dict) else []
            prose_shop_adds=extract_shop_adds_from_prose(body.get('messages') or value.get('messages') or [])
            if not raw_shop_adds:
                raw_shop_adds=prose_shop_adds
            elif prose_shop_adds and len(raw_shop_adds)<3:
                existing_raw_names={str(x.get('name') or '').strip().casefold() for x in raw_shop_adds if isinstance(x,dict)}
                for pit in prose_shop_adds:
                    if str(pit.get('name') or '').strip().casefold() not in existing_raw_names:
                        raw_shop_adds.append(pit)
                        existing_raw_names.add(str(pit.get('name') or '').strip().casefold())
                        if len(raw_shop_adds)>=3:
                            break
            if raw_shop_adds:
                sa_res=apply_scene_shop_adds(st_final,store.root,raw_shop_adds,query=shop_q)
                panels_shop_now=st_final.get('panels') or {}
                host_shop_now=panels_shop_now.get('系统宿主') or {}
                biz_now=int(host_shop_now.get('商业嗅觉',0) or 0)
                charm_now=int(host_shop_now.get('魅力',70) or 70)
                affs_now={h:int((panels_shop_now.get(h) or {}).get('好感',0) or 0) for h in save_store.HEROINES}
                deps_now={h:int((panels_shop_now.get(h) or {}).get('堕落',0) or 0) for h in save_store.HEROINES}
                max_dep_now=max(deps_now.values()) if deps_now else 0
                charm_disc_now=float((engine.charm_tier_info(charm_now) or {}).get('shop_discount',1.0) or 1.0)
                for it in sa_res['added']:
                    u_info=evaluate_unlock_req(
                        it.get('unlock_req'), biz_now, affs_now,
                        max_depravity=max_dep_now, host_charm=charm_now,
                    )
                    base_p=int(it['price'])
                    it_shelf=it.get('shelf') or ('concierge' if it.get('category')=='daily' else 'abyss')
                    eff_p,_tot_d,biz_d=effective_shop_price(
                        base_p, it_shelf, charm_disc=charm_disc_now, host_biz=biz_now,
                    )
                    shop_added.append({
                        'id':it['id'],'name':it['name'],'price':eff_p,'base_price':base_p,'effective_price':eff_p,
                        'charm_discount':charm_disc_now,'biz_discount':biz_d,'shelf':it_shelf,'category':it['category'],
                        'grade':it.get('grade','T1'),'grade_label':it.get('grade_label','T1 初阶'),
                        'desc':str(it.get('desc') or ''),
                        'unlocked':bool(u_info.get('unlocked',True)),
                        'unlock_text':'' if u_info.get('unlocked',True) else str(u_info.get('hint') or u_info.get('reason') or ''),
                    })
                shop_rejected=list(sa_res['rejected'])
                evicted_names=[n for n in (sa_res.get('evicted') or []) if n]
                if evicted_names:
                    shop_rejected.append(f"动态货架已达 {SHOP_DYNAMIC_LIMIT} 件上限，最早条目已自动移出：{'、'.join(evicted_names)}")
            else:
                shop_rejected=['本轮未检测到可入库的【T1~T4】定制商品条目，可重试或明确想要的道具方向']
            if isinstance(body.get('messages'), list):
                body['messages']=sanitize_shop_prose_messages(
                    body['messages'], shop_added=shop_added, shop_rejected=shop_rejected,
                )
    before_values=panel_values(engine,before)
    if kind not in ('item','pause'):
        aff_deltas={
            h: int((st_final.get('panels',{}).get(h) or {}).get('好感',0)) - int(before_values.get((h,'好感'), (st_final.get('panels',{}).get(h) or {}).get('好感',0)))
            for h in save_store.HEROINES
            if h in (st_final.get('panels') or {})
        }
        de_obj=parsed.get('director_echo') if isinstance(parsed.get('director_echo'),dict) else {}
        old_slot_mind=_clock_time_slot((st_pre_snap.get('runtime') or {}).get('clock'))
        new_slot_mind=_clock_time_slot(parsed.get('clock'))
        slot_changed_mind=bool(old_slot_mind and new_slot_mind and old_slot_mind!=new_slot_mind)
        advance_npc_mind(
            st_final,
            mind_updates=de_obj.get('mind_updates') if kind=='action' else None,
            facts=facts, source_round=runtime['memory_round'],
            hist_round=(locals().get('action') or runtime.get('action_index') or runtime['memory_round']),
            sensual_levels=locals().get('beat_levels') if kind=='action' else None,
            resting_in_afterglow=intimate_meta.get('natural_recovery',{}),
            aftercare_healed=intimate_meta.get('aftercare_healed') or (),
            moved_now=moved_now,
            climax_heroines=intimate_meta.get('climax_heroines') or (),
            just_unlocked_caps=((st_final.get('mechanics') or {}).get('just_unlocked_depravity_caps') or {}),
            active_cast=present_actors if kind=='action' else active_cast,
            overnight=(parsed['sleep']['kind']=='overnight' or rest_overnight),
            day_crossed=crossed,
            aff_deltas=aff_deltas,
            events=events if kind=='action' else None,
            coy_chars=coy_chars,
            consensual_chars=consensual_chars,
            action_category=value.get('category','A') if kind=='action' else '',
            pre_values=before_values,
            engine=engine,
            new_clock=parsed.get('clock'),
            slot_changed=slot_changed_mind,
            physiology_map=engine.physiology_cycle_info(int((parsed.get('clock') or runtime.get('clock') or {}).get('day', 1) or 1)) if hasattr(engine, 'physiology_cycle_info') else None,
            body_acts=resolved_body_acts if kind=='action' else None,
            beat_steps=seal_beat_steps,
            pre_micro_states=locals().get('pre_micro_states'),
            ih_upgraded_pairs=intimate_meta.get('ih_upgraded_pairs') or (),
            synced_climax_partners=intimate_meta.get('synced_climax_partners') or (),
            violation_drops=aff_violation_drops if kind=='action' else None,
        )
        task_reanchor_note=heal_stale_task_if_needed(st_final,cur_round=runtime['memory_round'])
        if task_reanchor_note:
            ev_mech_notes.append(task_reanchor_note)
        for bonus in gift_bonuses:
            rec_gb=bonus['recipient']
            mind_gb=st_final.setdefault('npc_mind',{}).setdefault(rec_gb,{})
            old_res_gb=max(0,int(mind_gb.get('resentment',0) or 0))
            bonus['resentment_delta']=-min(old_res_gb,bonus['resentment_drop'])
            mind_gb['resentment']=old_res_gb+bonus['resentment_delta']
            bonus['aff_balance']=st_final['panels'][rec_gb]['好感']

        sec_list_final=st_final.setdefault('mechanics',{}).setdefault('secrets_unlocked',[])
        droll_audit=(body.get('audit') or {}).get('director_roll') if isinstance(body.get('audit'),dict) else None
        if isinstance(droll_audit,dict):
            d_beat_id=str(
                droll_audit.get('event_id')
                or droll_audit.get('beat_id')
                or ((droll_audit.get('beat') or {}).get('id') if isinstance(droll_audit.get('beat'),dict) else '')
                or ''
            ).strip()
            if (d_beat_id in ('BEAT-T2-STUDIO-PAINTING-QUESTION','BEAT-T2-STUDIO-MENTOR-CALL')
                    and '徐念薇' in present_actors and _painting_clue(body['messages'])
                    and 'SECRET-XNW-PAINTING' not in sec_list_final):
                sec_list_final.append('SECRET-XNW-PAINTING')
        if kind=='action' and isinstance(scene_state,dict) and scene_state.get('unlock_secrets'):
            import story_compiler as sc
            sec_reg_b=sc.load_secret_guard_registry(store.root)
            key_to_sec={
                str(s.get('unlock_key') or '').strip(): s
                for s in (sec_reg_b.get('secrets') or {}).values()
                if isinstance(s,dict) and str(s.get('unlock_key') or '').strip()
            }
            for ukey in scene_state['unlock_secrets']:
                if not ukey or ukey.startswith('INTEL-') or ukey in sec_list_final:
                    continue
                smeta=key_to_sec.get(ukey)
                if not smeta:
                    continue
                owner=str(smeta.get('owner') or '').strip()
                owner_here=owner in present_actors
                if ukey=='SECRET-XNW-PAINTING':
                    xnw_aff=int(((st_final.get('panels') or {}).get('徐念薇') or {}).get('好感',0))
                    has_clue=_painting_clue(body['messages'])
                    if owner_here and (player_loc_now=='工作室' or xnw_aff>=70) and has_clue:
                        sec_list_final.append(ukey)
                elif owner_here and prose_joined:
                    sec_list_final.append(ukey)
        # 纯 JSON 三轨结构化记忆落盘（携带后端权威房间级 scene_known_by、遮目状态隔离与 K01 硬守卫）
        mem_payload=parsed.get('memory_payload') or {'fact':str((value.get('memory') or {}).get('fact') or ''),'anchor_ops':[],'chronicle_digest':None,'tags':[]}
        cur_sub_loc=str(((st_final.get('intimate') or {}).get('sub_location')) or '')
        cur_secrets=tuple(((st_final.get('mechanics') or {}).get('secrets_unlocked')) or ())
        actors_buffs_mem=((beat_buffs or st_final.get('buffs') or {}).get('actors') or {})
        blinded_now=[
            h for h in present_actors
            if h in save_store.HEROINES and (
                any(
                    isinstance(b,dict) and b.get('modifier')=='blindfold'
                    for b in (actors_buffs_mem.get(h) or [])
                )
                or bool({'blindfold', 'hood_muffle'} & engine.collect_equipped_wardrobe_traits(st_final, h))
            )
        ]
        # One memory fact can include several clauses. Narrow witness scope ONLY when actual wet-cloth facts occurred.
        fabric = [r for r in facts if r['kind'] in ('wet_cloth','see_cloth','dry_cloth','cover_cloth')]
        if fabric:
            covered = set(blinded_now)
            for actor in present_actors:
                if actor in save_store.HEROINES and ({'blindfold','hood_muffle'} & engine.collect_equipped_wardrobe_traits(st_pre_snap,actor)
                    or any(b.get('modifier')=='blindfold' for b in st_pre_snap['buffs']['actors'].get(actor,()))):
                    covered.add(actor)
            seen = [x for x in intimate_meta.get('cloth_seen',[]) if x['observer'] not in covered]
            intimate_meta['cloth_seen'] = seen
            owners = {r['heroine'] for r in fabric}
            audience = set(scene_known_by) if owners else {'徐志北'}
            for owner in owners:
                audience &= {'徐志北',owner} | {x['observer'] for x in seen if x['heroine']==owner}
            scene_known_by = [a for a in scene_known_by if a in audience]
        # Private results have their own audience. Ordinary memory always adds the host.
        phys_hist_final = st_final['mechanics']['physiology_history']
        phys_owners_involved = [
            owner for owner, rows in phys_hist_final.items()
            if owner in prose_joined or owner in str(mem_payload) or any(r['round']==runtime['action_index'] for r in rows)
        ]
        resolved_owners_now = {
            owner for owner in phys_owners_involved
            if any(r['round'] == runtime['action_index'] and r.get('kind') == 'resolve' for r in phys_hist_final.get(owner, ()))
        }
        if save_store.PHYS_RESULT.search(prose_joined):
            for owner in phys_owners_involved:
                if owner in resolved_owners_now:
                    scene_known_by = [v for v in scene_known_by if v in ('徐志北', owner)]
                else:
                    scene_known_by = [v for v in scene_known_by if save_store.physiology_status(st_final, owner, v) == 'confirmed']
        if save_store.PHYS_RESULT.search(str(mem_payload)):
            host_proven_all = bool(phys_owners_involved) and all(
                (owner in resolved_owners_now) or (save_store.physiology_status(st_final, owner, '徐志北') == 'confirmed')
                for owner in phys_owners_involved
            )
            if host_proven_all:
                for owner in phys_owners_involved:
                    if owner in resolved_owners_now:
                        scene_known_by = [v for v in scene_known_by if v in ('徐志北', owner)]
                    else:
                        scene_known_by = [
                            v for v in scene_known_by
                            if v == '徐志北' or save_store.physiology_status(st_final, owner, v) == 'confirmed'
                        ]
            else:
                mem_payload = dict(mem_payload)
                if save_store.PHYS_RESULT.search(mem_payload.get('fact') or ''):
                    mem_payload.update(fact='', tags=[])
                mem_payload['anchor_ops'] = [op for op in mem_payload.get('anchor_ops') or [] if not save_store.PHYS_RESULT.search(str(op))]
                if save_store.PHYS_RESULT.search(str(mem_payload.get('chronicle_digest'))):
                    mem_payload['chronicle_digest'] = None
        # P0-7 Layer A: deterministically strip Stage 2 anchor_ops contradicting rejected gifts/keepsakes/core events
        rej_out = parsed.get('rejected_outcomes') if isinstance(parsed.get('rejected_outcomes'), dict) else {}
        main_anchor_ops = list(mem_payload.get('anchor_ops') or [])
        rejected_memory_ops = []
        if rej_out and (rej_out.get('gifts') or rej_out.get('keepsakes') or rej_out.get('core_events')):
            filtered_main_ops = []
            for aop_chk in main_anchor_ops:
                if not isinstance(aop_chk, dict):
                    continue
                atxt_chk = str(aop_chk.get('text') or '')
                op_conflict = bool(_memory_text_contradicts_rejection(atxt_chk, rej_out, engine))
                if not op_conflict and rej_out.get('keepsakes') and atxt_chk:
                    for rk in rej_out['keepsakes']:
                        kname = rk.get('name') or ''
                        if kname and kname in atxt_chk and re.search(r'珍藏|收走|拿到|偷走|得手|带走', atxt_chk):
                            op_conflict = True
                            break
                if op_conflict:
                    rejected_memory_ops.append({'op': aop_chk.get('op'), 'text': atxt_chk[:80], 'reason': 'contradicts_backend_rejection'})
                else:
                    filtered_main_ops.append(aop_chk)
            main_anchor_ops = filtered_main_ops
            if _memory_text_contradicts_rejection(mem_payload.get('fact', ''), rej_out, engine):
                mem_payload = dict(mem_payload, fact='')
                ev_calc_notes.append(dict(scope='memory', target='', level='info', text='后端已拦截与驳回结果冲突的记忆写入，避免幻觉落盘'))
        if rejected_memory_ops:
            ev_calc_notes.append(dict(scope='memory', target='', level='info', text=f'后端已剔除 {len(rejected_memory_ops)} 条与驳回结果冲突的记忆锚点'))

        # P0-7 Deterministic pinned anchors for high-value state transitions (never rely solely on Stage 2 memory ops)
        det_anchor_ops = []
        just_caps_m = ((st_final.get('mechanics') or {}).get('just_unlocked_depravity_caps') or {})
        if kind == 'action' and isinstance(just_caps_m, dict):
            for h_cap, cap_v in just_caps_m.items():
                if h_cap in save_store.HEROINES and cap_v:
                    cap_to = int(cap_v.get('to') or 0) if isinstance(cap_v, dict) else (int(cap_v) if isinstance(cap_v, (int, float)) and not isinstance(cap_v, bool) else 0)
                    if cap_to > 0:
                        det_anchor_ops.append({
                            'op': 'add', 'kind': 'milestone', 'importance': 5, 'pinned': True,
                            'topic_key': f'milestone.{h_cap}.dep_cap_{cap_to}',
                            'text': f'{h_cap}心理防线突破{cap_to}阶梯锁，关系进入更深一阶',
                            'known_by': ['徐志北', h_cap], 'entities': ['徐志北', h_cap],
                            'keywords': [h_cap, f'破锁{cap_to}', '堕落'],
                        })
        for h_cp in save_store.HEROINES:
            cp_before = int(((st_pre_snap.get('panels') or {}).get(h_cp) or {}).get('内射', 0) or 0)
            cp_after = int(((st_final.get('panels') or {}).get(h_cp) or {}).get('内射', 0) or 0)
            if cp_before == 0 and cp_after > 0:
                det_anchor_ops.append({
                    'op': 'add', 'kind': 'milestone', 'importance': 5, 'pinned': True,
                    'topic_key': f'milestone.{h_cp}.first_creampie',
                    'text': f'与{h_cp}发生生涯首次内射，身心界线彻底突破',
                    'known_by': ['徐志北', h_cp], 'entities': ['徐志北', h_cp],
                    'keywords': [h_cp, '首次内射', '突破'],
                })
        seen_preg_conf = set()
        for owner_ph, rows_ph in (phys_hist_final or {}).items():
            if owner_ph not in save_store.HEROINES or not isinstance(rows_ph, list):
                continue
            for r_ph in rows_ph:
                if not isinstance(r_ph, dict) or r_ph.get('round') != runtime['action_index']:
                    continue
                if (
                    owner_ph not in seen_preg_conf
                    and r_ph.get('kind') in ('tell', 'learn')
                    and save_store.physiology_status(st_pre_snap, owner_ph, '徐志北') != 'confirmed'
                    and save_store.physiology_status(st_final, owner_ph, '徐志北') == 'confirmed'
                ):
                    seen_preg_conf.add(owner_ph)
                    kb_ph = [v for v in scene_known_by if v == '徐志北' or save_store.physiology_status(st_final, owner_ph, v) == 'confirmed']
                    if owner_ph not in kb_ph:
                        kb_ph.append(owner_ph)
                    det_anchor_ops.append({
                        'op': 'add', 'kind': 'secret', 'importance': 5, 'pinned': True,
                        'topic_key': f'milestone.{owner_ph}.preg_confirmed',
                        'text': f'{owner_ph}验孕确认阳性结果，当事知情方已明确掌握',
                        'known_by': kb_ph or ['徐志北', owner_ph], 'entities': ['徐志北', owner_ph],
                        'keywords': [owner_ph, '验孕', '确认'],
                    })
                elif r_ph.get('kind') == 'resolve':
                    det_anchor_ops.append({
                        'op': 'add', 'kind': 'milestone', 'importance': 4, 'pinned': True,
                        'topic_key': f'milestone.{owner_ph}.preg_resolved',
                        'text': f'{owner_ph}的受孕疑云已获核实排除',
                        'known_by': ['徐志北', owner_ph], 'entities': ['徐志北', owner_ph],
                        'keywords': [owner_ph, '验孕', '排除'],
                    })
        if parsed.get('intel_used'):
            iu_m = parsed['intel_used']
            iu_tgt = str(iu_m.get('target') or '')
            iu_kb = sorted({'徐志北', iu_tgt} & set(save_store._VALID_MEMORY_ACTORS)) or ['徐志北']
            det_anchor_ops.append({
                'op': 'add', 'kind': 'milestone', 'importance': 5, 'pinned': True,
                'topic_key': f"intel.used.{iu_m['id']}",
                'text': f"对{iu_tgt}亮牌动用商业情报「{iu_m['item']['name']}」({iu_m['id']})",
                'known_by': iu_kb, 'entities': iu_kb,
                'keywords': [iu_m['id'], str(iu_m['item']['name'])[:8], '亮牌'],
            })
        for h_spy in (locals().get('remote_spycam_sh20_hits') or ()):
            if h_spy in save_store.HEROINES:
                _ev_m_rec = ((st_final.get('mechanics') or {}).get('spycam_evidence') or {}).get(h_spy) or {}
                _med_lbl = '音频' if str(_ev_m_rec.get('channel') or '') == 'audio' else '影像'
                det_anchor_ops.append({
                    'op': 'add', 'kind': 'secret', 'importance': 5, 'pinned': True, 'private_host': True,
                    'topic_key': f'spycam.ev.{h_spy}',
                    'text': f'暗镜已留存{h_spy}私下失态{_med_lbl}把柄（待当面出示）',
                    'known_by': ['徐志北'], 'entities': ['徐志北', h_spy],
                    'keywords': [h_spy, '暗镜', '把柄'],
                })
        for h_spy_u in (locals().get('consumed_spycam_ev_targets') or ()):
            if h_spy_u in save_store.HEROINES:
                det_anchor_ops.append({
                    'op': 'add', 'kind': 'milestone', 'importance': 5, 'pinned': True,
                    'topic_key': f'spycam.exposed.{h_spy_u}',
                    'text': f'已向{h_spy_u}当面出示暗镜留证把柄，击穿其防线',
                    'known_by': ['徐志北', h_spy_u], 'entities': ['徐志北', h_spy_u],
                    'keywords': [h_spy_u, '暗镜', '亮牌'],
                })
        for _sc_a in (locals().get('newly_recorded_spycam_clues') or ()):
            if isinstance(_sc_a, dict) and _sc_a.get('summary'):
                _sc_tgt = str(_sc_a.get('target') or '')
                _sc_iid = str(_sc_a.get('intel_id') or '')
                det_anchor_ops.append({
                    'op': 'add', 'kind': 'clue', 'importance': 4, 'pinned': bool(_sc_iid), 'private_host': True,
                    'topic_key': f"spycam.clue.{_sc_iid or _sc_a.get('kind')}.{_sc_tgt}",
                    'text': f"暗镜截获线索：{_sc_a['summary']}"[:100],
                    'known_by': ['徐志北'], 'entities': sorted({'徐志北', _sc_tgt} & set(save_store._VALID_MEMORY_ACTORS)),
                    'keywords': [x for x in (_sc_iid, _sc_tgt, '暗镜线索') if x],
                })
        for _sz_a in ((intimate_meta or {}).get('seized_devices') or ()):
            if isinstance(_sz_a, dict) and _sz_a.get('finder'):
                _sz_f = str(_sz_a['finder'])
                _sz_kb = sorted({'徐志北', _sz_f} & set(save_store._VALID_MEMORY_ACTORS)) or ['徐志北']
                det_anchor_ops.append({
                    'op': 'add', 'kind': 'milestone', 'importance': 5, 'pinned': True,
                    'topic_key': f"spycam.seized.{_sz_a.get('id') or _sz_f}",
                    'text': f"部署于{_sz_a.get('location')}的监控装置「{_sz_a.get('name')}」已被{_sz_f}发现没收"[:100],
                    'known_by': _sz_kb, 'entities': _sz_kb,
                    'keywords': [_sz_f, '监控没收', str(_sz_a.get('location') or '')[:6]],
                })
        vig_pre_pos = str(((st_pre_snap.get('vigilance') or {}).get('位置')) or '外地').strip()
        vig_fin_pos = str(((st_final.get('vigilance') or {}).get('位置')) or '外地').strip()
        if vig_pre_pos == '外地' and vig_fin_pos not in ('', '外地'):
            det_anchor_ops.append({
                'op': 'add', 'kind': 'milestone', 'importance': 5, 'pinned': True,
                'topic_key': 'vigilance.xcy_return',
                'text': f'徐承邺已从外地折返至{vig_fin_pos}，监视压力升级',
                'known_by': list(scene_known_by), 'entities': ['徐志北', '徐承邺'],
                'keywords': ['徐承邺', '折返', vig_fin_pos[:6]],
            })
        vig_pre_tgts = ((st_pre_snap.get('vigilance') or {}).get('目标') or {})
        vig_fin_tgts = ((st_final.get('vigilance') or {}).get('目标') or {})
        for h_vg in save_store.HEROINES:
            d_pre = int(((vig_pre_tgts.get(h_vg) or {}).get('发现')) or 0)
            d_fin = int(((vig_fin_tgts.get(h_vg) or {}).get('发现')) or 0)
            if d_pre < 3 <= d_fin:
                det_anchor_ops.append({
                    'op': 'add', 'kind': 'milestone', 'importance': 5, 'pinned': True,
                    'topic_key': f'vigilance.discovery3.{h_vg}',
                    'text': f'徐承邺对徐志北与{h_vg}的异常关系发现等级升至{d_fin}级（已握实证/目击）',
                    'known_by': ['徐志北', h_vg, '徐承邺'], 'entities': ['徐志北', h_vg, '徐承邺'],
                    'keywords': ['徐承邺', h_vg, '发现升级'],
                })
        pre_secs_set = set(((st_pre_snap.get('mechanics') or {}).get('secrets_unlocked')) or ())
        if 'SECRET-XNW-PAINTING' in set(cur_secrets) - pre_secs_set:
            det_anchor_ops.append({
                'op': 'add', 'kind': 'secret', 'importance': 5, 'pinned': True,
                'topic_key': 'secret.xnw_painting',
                'text': '徐念薇画室蒙布旧画的秘密已向徐志北揭破',
                'known_by': ['徐志北', '徐念薇'], 'entities': ['徐志北', '徐念薇'],
                'keywords': ['徐念薇', '蒙布旧画', '画室'],
            })

        # P1-5: Defer body feedback & wardrobe followup anchor_ops so ALL anchors commit in ONE record_memory_turn()!
        body_ops_def, body_backfill_fn = ([], None)
        if kind == 'action':
            body_ops_def, body_backfill_fn = engine.record_body_feedback(
                st_final, ms_final, body['messages'], facts,
                present_actors, int(parsed['clock']['day']), runtime['action_index'],
                defer_anchor_ops=True,
            )
        wardrobe_prose_notes = engine.sync_wardrobe_removal_from_prose(
            st_final,
            player_input=str(body.get('input') or body.get('action') or ''),
            messages=body.get('messages'),
            active_cast=active_cast,
            present_actors=present_actors,
            keepsake_adds=(scene_state.get('keepsake_adds') if isinstance(scene_state, dict) else None),
            clock_str=_clock_label(runtime),
            location=str(((st_final.get('presence') or {}).get('徐志北') or {}).get('location') or ''),
        )
        wardrobe_ops_def, wardrobe_backfill_fn = engine.settle_wardrobe_followups(
            st_final,
            ms_final,
            messages=body.get('messages'),
            player_input=str(body.get('input') or body.get('action') or ''),
            present_actors=present_actors,
            location=player_loc_now,
            clock=parsed.get('clock') or runtime.get('clock'),
            current_round=int(runtime.get('memory_round') or 1),
            moved=moved_now,
            interrupted=bool(parsed.get('interruption')),
            gifts=gifts,
            op=op_now_all,
            defer_anchor_ops=True,
        )
        remote_parts_mem = list(parsed.get('remote_cast') or ())
        if parsed.get('intel_used') and parsed['intel_used'].get('target'):
            remote_parts_mem.append(str(parsed['intel_used']['target']))
        if vig_pre_pos == '外地' and vig_fin_pos not in ('', '外地'):
            remote_parts_mem.append('徐承邺')
        for h_vg2 in save_store.HEROINES:
            if int(((vig_pre_tgts.get(h_vg2) or {}).get('发现')) or 0) < 3 <= int(((vig_fin_tgts.get(h_vg2) or {}).get('发现')) or 0):
                remote_parts_mem.extend(['徐承邺', h_vg2])
        for _trusted_list in (det_anchor_ops, body_ops_def, wardrobe_ops_def):
            for _top in (_trusted_list or ()):
                if isinstance(_top, dict) and _top.get('op') in ('add', 'supersede') and isinstance(_top.get('known_by'), list) and _top['known_by']:
                    _top['trusted_known_by'] = True
        combined_anchor_ops = main_anchor_ops + det_anchor_ops + body_ops_def + wardrobe_ops_def
        eff_max_ops = max(int(mem_payload.get('anchor_ops_limit') or 3), len(main_anchor_ops)) + len(det_anchor_ops) + len(body_ops_def) + len(wardrobe_ops_def)
        ms_final = save_store.record_memory_turn(
            ms_final,
            fact=mem_payload.get('fact',''),
            anchor_ops=combined_anchor_ops,
            chronicle_digest=mem_payload.get('chronicle_digest'),
            era_digest=mem_payload.get('era_digest'),
            day=int((parsed.get('clock') or {}).get('day') or 1),
            time_str=str((parsed.get('clock') or {}).get('time') or ''),
            location=player_loc_now,
            sub_location=cur_sub_loc,
            known_by=scene_known_by,
            entities=scene_known_by,
            tags=mem_payload.get('tags'),
            day_crossed=crossed,
            overnight=(parsed['sleep']['kind']=='overnight' or rest_overnight),
            secrets_unlocked=cur_secrets,
            blinded_actors=blinded_now,
            remote_participants=remote_parts_mem,
            max_anchor_ops=eff_max_ops,
            current_round=int(runtime.get('memory_round') or 1),
            fact_max_chars=int(mem_payload.get('fact_limit') or 180),
        )
        if body_backfill_fn is not None:
            body_backfill_fn(ms_final)
        if wardrobe_backfill_fn is not None:
            wardrobe_backfill_fn(ms_final)
    if kind not in ('item','pause'):
        # Anti-checklist outfit announcement tracking + daily outfit rotation & proactive gifted wear on day advance
        try:
            import interaction_runtime as _ir_outfit
            _outfit_prefs = _ir_outfit.load_story_prefs(store.root)
        except Exception:
            _outfit_prefs = {'daily_outfit_rotation_enabled': True, 'heroine_auto_wear_gifted_enabled': True}
        _rot_on = bool(_outfit_prefs.get('daily_outfit_rotation_enabled', True))
        _auto_gw_on = bool(_outfit_prefs.get('heroine_auto_wear_gifted_enabled', True))
        _clk_fin = runtime.get('clock') if isinstance(runtime.get('clock'), dict) else {'day': 1, 'time': '08:00'}
        _day_fin = max(1, int(_clk_fin.get('day') or 1))
        _intl_fin = st_final.setdefault('intimate', save_store.default_intimate())
        _daily_fin = _intl_fin.setdefault('daily_outfit', save_store.default_daily_outfit())
        for _h_ann in active_cast:
            if _h_ann not in save_store.HEROINES:
                continue
            _h_loc_fin = str(((st_final.get('presence') or {}).get(_h_ann) or {}).get('location') or '')
            _res_ann = save_store.resolve_heroine_active_outfit(
                st_final, _h_ann, root=store.root, location=_h_loc_fin, clock=_clk_fin, daily_rotation_enabled=_rot_on,
            )
            if _res_ann:
                _de_ann = _daily_fin.setdefault(_h_ann, save_store.default_daily_outfit()[_h_ann])
                _de_ann['announced_key'] = _res_ann['announced_key']
                if _res_ann.get('auto_gifted_name'):
                    _de_ann['auto_gifted_announced'] = True
        save_store.reconcile_attire_outfit_context(st_final, root=store.root, clock=_clk_fin)
        _is_overnight = (parsed['sleep']['kind'] == 'overnight' or rest_overnight)
        _prose_change_ev = bool(re.search(r'换了身|换好衣服|洗完澡|沐浴后|晨起更衣|回房换|进更衣室', prose_joined or ''))
        _change_opp_map = {}
        for _h_co in save_store.HEROINES:
            if _is_overnight or moved_now or (_h_co not in present_actors) or _prose_change_ev:
                _change_opp_map[_h_co] = True
            else:
                # Continuous same-room scene crossing midnight without sleep/leaving: no instant outfit swap
                _change_opp_map[_h_co] = False
        engine.roll_daily_outfits_and_gifted_wear(
            st_final,
            root=store.root,
            day=_day_fin,
            rotation_enabled=_rot_on,
            auto_gift_wear_enabled=_auto_gw_on,
            change_opportunity=_change_opp_map,
            active_cast=active_cast,
            room_actors=after_room_actors,
        )
    ev_mech_notes.extend(settle_growth(st_final,st_pre_snap,intimate_meta,facts,body,parsed,moved_now,gifts))
    save_store.save_bundle(stage,st_final,ms_final)
    after_memory=memory_path.read_text(encoding='utf-8');after_values=panel_values(engine,after_memory)
    changes=[{'target':name,'attribute':attr,'before':old,'after':after_values[key],
              'delta':(1 if after_values[key] else -1) if isinstance(old,bool) else after_values[key]-old}
             for key,old in before_values.items() for name,attr in (key,) if key in after_values and after_values[key]!=old]
    extra_changes,state_notes=collect_state_deltas(st_pre_snap,st_final,intimate_meta=intimate_meta)
    changes.extend(extra_changes)
    for mn_txt in ev_mech_notes:
        if any(k in mn_txt for k in ('暗箱', '裂痕', '发现几率')):
            continue
        state_notes.append({'kind': 'mechanics', 'level': 'info', 'text': mn_txt})
    op_fin = body.get('operation') if isinstance(body.get('operation'), dict) else {}
    ks_act_fin = str(op_fin.get('action_type') or op_fin.get('action') or '').strip()
    if op_fin.get('code') == 'keepsake_action' and ks_act_fin in ('return_secret', 'confront', 'use_intimate'):
        ks_id_op = str(op_fin.get('keepsake_id') or '')
        ks_pre_obj = next((k for k in ((st_pre_snap.get('intimate') or {}).get('keepsakes') or []) if isinstance(k, dict) and k.get('id') == ks_id_op), None)
        ks_name_op = (ks_pre_obj or {}).get('name') or ks_id_op
        if ks_act_fin == 'return_secret':
            state_notes.append({'kind': 'keepsake_action', 'level': 'info', 'text': f"已悄悄放回私密珍藏「{ks_name_op}」（已埋下归还异样悬念种子）"})
        elif ks_act_fin == 'confront':
            state_notes.append({'kind': 'keepsake_action', 'level': 'info', 'text': f"已当面出示私密珍藏「{ks_name_op}」（失主已知情）"})
        elif ks_act_fin == 'use_intimate':
            state_notes.append({'kind': 'keepsake_action', 'level': 'positive', 'text': f"已于亲密互动中复用私密珍藏「{ks_name_op}」"})
    for use in parsed['uses']:
        if use['result']!='applied':
            if use['result']=='refused':
                reason='已拒绝'
            elif use.get('scope') in ('zone', 'host', 'host_law'):
                reason='未在正文中确认启用'
            else:
                reason='未确认对象和实际使用'
            state_notes.append(dict(kind='use_item',level='info',text=f"{use['item_name']} · {reason}，未消耗"))
    for gift in gifts:
        label={
            'unconfirmed':'交接未确认',
            'pending':'暂存，未转交',
            'rejected':'拒收',
            'returned':'退回',
            'conflict':'证据冲突，暂停交付',
            'wardrobe_full':'对方衣橱已满，未转交',
            'accepted':'收下',
            'worn':'收下',
        }.get(gift.get('result'), '未转交')
        if not gift['transferred']:
            label+='，仍在行囊中'
        elif gift['equipped']:
            label+='并穿用'
        detail=f"{gift['recipient']} · {gift['item_name']} · {label}"
        state_notes.append(dict(kind='gift',level='info',text=detail))
        engine._append_calc_note(ev_calc_notes,'gift',gift['recipient'],detail)
    if wardrobe_rejected_info:
        state_notes.append({
            'kind': 'wardrobe',
            'level': 'warn',
            'text': f"{wardrobe_rejected_info['recipient']}未确认换上「{wardrobe_rejected_info['item_name']}」，衣物仍妥善收在她的衣橱中",
        })
    if wardrobe_equipped_info:
        rep_txt = f"（替下「{'、'.join(wardrobe_equipped_info['replaced'])}」）" if wardrobe_equipped_info.get('replaced') else ''
        state_notes.append({
            'kind': 'wardrobe',
            'level': 'positive',
            'text': f"👗 {wardrobe_equipped_info['recipient']}已换上「{wardrobe_equipped_info['item_name']}」{rep_txt}",
        })
    for twe in transfer_wear_equipped:
        state_notes.append({
            'kind': 'wardrobe',
            'level': 'positive',
            'text': f"👗 {twe['recipient']}收下并已换上「{twe['item_name']}」",
        })
    for twd in transfer_wear_deferred:
        state_notes.append({
            'kind': 'wardrobe',
            'level': 'info',
            'text': f"👗 {twd['recipient']}已将「{twd['item_name']}」收进私人衣橱（待合适私密场合再换穿）",
        })
    for wpn in (wardrobe_prose_notes if 'wardrobe_prose_notes' in locals() else []):
        state_notes.append(wpn)
    for bonus in gift_bonuses:
        limit='（受上限限制）' if bonus['aff_delta']<bonus['nominal_aff'] else ''
        detail=(f"投其所好 · {bonus['recipient']} 收下「{bonus['item_name']}」好感{bonus['aff_delta']:+d}{limit}"
                f"，本拍余额{bonus['aff_balance']}" + ('，芥蒂有所缓和' if bonus['resentment_delta'] else ''))
        state_notes.append(dict(kind='gift_bonus',level='info',text=detail))
        engine._append_calc_note(ev_calc_notes,'gift_bonus',bonus['recipient'],detail)
    if gift_buff_triggered:
        for gb in gift_buff_triggered:
            state_notes.append({
                'level': 'positive',
                'text': f"✨ 融合暗料生效：「{gb['item_name']}」已悄然在{gb['recipient']}身上生效【{gb['buff_name']}】（持续 {gb['turns']} 行动）",
            })
    calc_notes_clean = []
    seen_cn = set()
    for cn in sorted(ev_calc_notes,key=lambda r: not (isinstance(r,dict) and r.get('scope') in ('body','body_cue','aftercare','gift','gift_bonus'))):
        if not isinstance(cn, dict):
            continue
        cn_txt = str(cn.get('text') or '').strip()
        if not cn_txt or any(k in cn_txt for k in ('暗箱', '裂痕(', '发现几率')):
            continue
        sig_cn = (str(cn.get('target') or ''), cn_txt)
        if sig_cn in seen_cn:
            continue
        seen_cn.add(sig_cn)
        calc_notes_clean.append({
            'scope': str(cn.get('scope') or 'mechanics'),
            'target': str(cn.get('target') or ''),
            'text': cn_txt[:140],
            'level': str(cn.get('level') or 'info'),
        })
        if len(calc_notes_clean) >= 16:
            break
    budget_cap_commit = item_budget_cap(item_budget_level(st_final))
    receipt={'request_id':body['request_id'],'kind':kind,'reserved':parsed['cost']['total'],'refunded':parsed['refund'],
             'items_changed':(files[rr.FILES[1]] or b'')!=(stage/rr.FILES[1]).read_bytes(),
             'task_after':engine._parse_task_block(after_memory),
             'task_completed':task_completed,'task_issued':task_issued,
             'stamina_max':host_sta_max_commit, 'vigor_before':parsed['cost']['vigor_before'],
             'vigor_after':st_final['intimate']['host_phys']['vigor'],
             'intimate_discount':parsed['cost']['intimate_discount'], 'endure_level':parsed['cost']['endure_level'],
             'net_cost':parsed['net'],'stamina_before':parsed['cost']['before'],'stamina_after':final,'changes':changes,
             'state_notes':state_notes,'calc_notes':calc_notes_clean,
             'events':events,'item':item_receipt,'clock':runtime['clock'],'weekday':weekday,
             'schedule_moves':schedule_moves,'leverage_triggered':leverage_triggered,'intel_consumed':intel_consumed,
             'memory_round':runtime['memory_round'],
             'closed_round':runtime['last_closed'] if closed else None,'phase':runtime['phase'],'item_budget':max(0,budget_cap_commit-runtime['item_recovered']),'item_budget_cap':budget_cap_commit,
             'sleep_completed':parsed['sleep']['kind']=='overnight','_scene_known_by':scene_known_by,
             'intimate_meta':intimate_meta,'shop_added':shop_added,'shop_rejected':shop_rejected,'gift_rejected':gift_rejected_info,
             'gift_bonus':gift_bonus_info,'gift_buff_triggered':gift_buff_triggered,
             'gift_results':gifts, 'gift_bonuses':gift_bonuses, 'target_item_results':parsed['uses'],
             'consent':parsed.get('consent') or {}, 'evidence_grades':parsed.get('evidence_grades') or {},
             'disputes':parsed.get('disputes') or [],
             'phone_events':locals().get('verified_phone_events') or [],
             'spycam_clues':locals().get('newly_recorded_spycam_clues') or [],
             'action_evidence':dict(request_id=body['request_id'],selection=body.get('selection'),
                                    operation=op_now_all, facts=facts)}
    return runtime,receipt


def category_policy(kind, option_id=None, *, intimate_mode=False):
    if kind != 'action':
        return {'mode':'system', 'required_category':'SYSTEM',
                'instruction':'本次为免费系统过渡，resolution.category只能为SYSTEM。'}
    if option_id in COSTS:
        extra = (
            ' 当前处于亲密进行态：固定A档允许依据正文实际触碰记录 C烈度_轻度 与感官互动（中/深/重度须走B/C档），'
            '固定B档允许记录 C烈度_轻度 或 C烈度_中度（深度/重度仍须走C档）。'
            if intimate_mode else
            ' 当前处于日常态：固定A/B档禁C烈度_*，但正文如实出现香艳走光/近距体香/公事探底或明确暧昧破冰时，应如实记录温和感官(刺激_视觉/嗅觉/听觉)、商业轨或心理破冰_暧昧试探。'
        )
        return {'mode':'fixed_option', 'required_category':option_id,
                'instruction':f'本次玩家已选固定{option_id}选项，resolution.category必须原样返回{option_id}（仅锁定体力收费档位，不能重定价）。事件标签须忠实依据正文事实记录，不因保守刻意留空，也不虚构未发生剧情。conditions.intensity按现有契约与category一致。{extra}'}
    return {'mode':'custom', 'required_category':None,
            'instruction':'本次为自定义行动，resolution.category按实际成立行为判A/B/C并给出依据，不得使用SYSTEM；费用由程序计算。'}


def resolution_policy(kind, option_id=None, *, intimate_mode=False):
    return {'kind':kind,'conditions_required':kind=='action','intimate_mode':bool(intimate_mode),
            'category_policy':category_policy(kind, option_id, intimate_mode=intimate_mode),
            'conditions_fields':['intensity','effective_progress','scene','npc','action_changed','stress_signals','breakout_triggered'],
            'instruction':'普通付费行动必须提交七字段conditions对象；澄清/未移动也填，按事实用false，不改字段名；无NPC仅npc为空。免费SYSTEM的conditions为空。'}


def contract(root=None,kind='action',option_id=None,*,intimate_mode=False):
    limits=memory_policy(root) if root is not None else MEMORY_DEFAULTS
    category = category_policy(kind, option_id, intimate_mode=intimate_mode)
    return {'category':category['required_category'] or 'A|B|C','basis':category['instruction'],
            'clock':{'day':1,'time':'HH:MM','basis':'实际经过的行为与时间依据，首次从剧情初始化'},
            'events':[{'group':'登记事件组','target':'本场对象或系统宿主','tags':['登记原标签'],'evidence':'本段原文子串'}],
            'memory':{'fact':f"无长期新增价值时空串；否则<={limits['fact_chars']}字符单行，仅记新因果/承诺/变化",
                      'anchor_ops':[],
                      'chronicle_digest':''},
            'conditions':{'intensity':'A|B|C','effective_progress':True,'scene':'现场地点','npc':None,'action_changed':True,'stress_signals':0,'breakout_triggered':[]} if kind=='action' else None,
            'sleep':{'kind':'none|collapse|interrupted|overnight','start':None,'evidence':''},'task':None,'items':[]}


def _is_v2_bridge_active(tasks):
    """Return True when a recent v2.x bridge plugin heartbeat is recorded, enabling lazy live.txt skipping."""
    mon = (tasks or {}).get('bridge_monitor')
    if not isinstance(mon, dict):
        return False
    ver = str(mon.get('plugin_version') or '').strip()
    if not ver.startswith('2.'):
        return False
    rec_at = mon.get('received_at')
    if not isinstance(rec_at, (int, float)):
        return False
    return (time.time() - float(rec_at)) < 600


def create(service,body,retry_key=None,resume_stage2=False,*,bypass_cluster=False,cluster_seal_meta=None,interrupt_context=None):
    service.start()
    rr._keys(body,{'request_id','base_revision','action','model_key','entry_mode','operation','save_epoch','selection','wager_id'},'提交',{'request_id','base_revision','action','entry_mode','save_epoch','selection'})
    key=body['request_id'];action=body['action'];revision=body['base_revision']
    if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',key):raise rr.RoundError('请求编号无效')
    rr._text(action,'action',2000)
    model_key=service._model_key(body);selected=body['selection'];command=body.get('operation')
    wager_id = str(body.get('wager_id') or '').strip() if body.get('wager_id') else ''
    import interaction_runtime as ir
    import scene_cluster as scluster
    import micro_interaction as mi
    import scale_wager as sw
    lazy_live_txt = False
    pending_cluster_transcript = None
    micro_beat_bridge = None
    phone_bridge = None
    wager_verdict = None
    wager_stakes = None
    skip_stage2_flag = False
    with service.store._locked():
        tasks=service._read();service._expire(tasks)
        lazy_live_txt = bool(getattr(service, '_v2_lazy_packet', False) or _is_v2_bridge_active(tasks))
        existing=tasks['jobs'].get(key)
        if existing and retry_key is None:
            if any(existing.get(k)!=body.get(k) for k in ('base_revision','action','entry_mode','save_epoch','selection','operation','model_key')):
                raise rr.ConflictError('同编号不得改动原选择')
            return {'task':service._public(existing)}
        if any(j['status'] in {'preparing','queued','generating','validating','awaiting_review','refund_pending'} for j in tasks['jobs'].values()):raise rr.ConflictError('已有行动正在处理或等待退款恢复')
        files=service.store._files()
        if service._save_epoch()!=body['save_epoch'] or rr._revision(files)!=revision:raise rr.ConflictError('存档或选择已更新，请恢复当前段落')
        cur_cluster = scluster.load_cluster(service.root, save_epoch=body['save_epoch'])
        has_cluster = bool(cur_cluster.get('beats'))
        is_cluster_seal = bool(isinstance(cluster_seal_meta, dict) and cluster_seal_meta.get('cluster_seal'))
        if not bypass_cluster and has_cluster and scluster.is_hard_operation(command):
            raise rr.ConflictError('涉及转场或道具操作，请先落印结算本场交锋 [cluster_seal_required]')
        if not bypass_cluster and has_cluster and str((selected or {}).get('option_id') or '').upper() == 'REST':
            raise rr.ConflictError('当前有未落印交锋，请先落印结算后再休息 [cluster_seal_required]')
        ir.selection(service.root,files,selected,action,command,bypass_cluster=bypass_cluster,cluster_seal=is_cluster_seal)
        cost=quote(
            service.root,files,selected,action,command,
            cluster_seal_meta=cluster_seal_meta,
            provisional_vigor_used=int(cur_cluster.get('provisional_vigor_used') or 0),
        )
        local = cost['kind'] in ('item','pause')
        if not bypass_cluster and has_cluster and (local or cost['kind'] == 'rest'):
            raise rr.ConflictError('当前有未落印交锋，请先落印结算后再执行补给、休息或暂停 [cluster_seal_required]')
        if cost['kind']=='item':
            command={'code':'use_recovery_item','item_id':cost['item']['item_id']}
            if int(cost['item'].get('quantity') or 1) > 1:
                command['quantity']=int(cost['item']['quantity'])
        if command:ir.operation(service.root,files,command,action,True)
        story_prefs = ir.load_story_prefs(service.root)
        opt_id_upper = str((selected or {}).get('option_id') or '').upper()
        cur_state_obj, _, _ = save_store.load_bundle(service.root, files)
        cur_loc = str(((cur_state_obj.get('presence') or {}).get('徐志北') or {}).get('location') or '')
        force_immediate_stage2 = bool(
            detect_shop_custom_request(action)
            or _has_free_text_active_item_use(action, cur_state_obj)
        )
        if (
            not bypass_cluster
            and not local
            and not resume_stage2
            and not command
            and not force_immediate_stage2
            and cost['kind'] == 'action'
            and opt_id_upper != 'BEGIN'
            and story_prefs.get('settlement_cadence', 'cluster') == 'cluster'
        ):
            chk = scluster.can_append_beat(
                cur_cluster,
                real_stamina=stamina(service.root, files),
                next_cost=int(cost.get('total') or 0),
                has_hard_op=bool(command),
                location=cur_loc,
            )
            if not chk['allow']:
                if chk['reason'] == 'insufficient_stamina':
                    raise rr.RoundError(chk['detail'])
                raise rr.ConflictError(chk['detail'] + ' [cluster_seal_required]')
            skip_stage2_flag = True
        if has_cluster and not bypass_cluster and not local and not skip_stage2_flag:
            raise rr.ConflictError('当前有未落印交锋，请先落印结算后再切换单回合推演 [cluster_seal_required]')
        pending_cluster_meta = None
        if has_cluster and not bypass_cluster:
            pending_cluster_transcript = scluster.build_pending_transcript_for_zone2(cur_cluster)
            pending_cluster_meta = scluster.collect_cluster_director_meta(cur_cluster)
        if not local and not bypass_cluster:
            micro_beat_bridge = mi.build_micro_bridge_for_zone2(service.root, body['save_epoch'], location=cur_loc) or None
            phone_bridge = mi.peek_phone_bridge_raw(service.root, body['save_epoch']) or None
        act_sig = ''
        if wager_id and not local:
            act_sig = rr._digest(rr._json({'action': action, 'selection': selected, 'operation': command}))[:24]
            try:
                ticket = sw.validate_wager_ticket(
                    service.root,
                    wager_id,
                    save_epoch=body['save_epoch'],
                    base_revision=revision,
                    action_sig=act_sig,
                )
            except ValueError as exc:
                raise rr.RoundError(str(exc)) from exc
            wager_verdict = {
                'wager_id': ticket['wager_id'],
                'target': ticket.get('target', ''),
                'primary': ticket['primary'],
                'primary_label': ticket['primary_label'],
                'outcome': ticket['outcome'],
                'outcome_label': ticket['outcome_label'],
                'roll_val': ticket['roll_val'],
                'directive': ticket['narrative_directive'],
                'stakes_committed': copy.deepcopy(ticket.get('stakes_committed') or {}),
            }
            wager_stakes = copy.deepcopy(ticket.get('stakes_committed') or {})
        elif isinstance(cluster_seal_meta, dict):
            if cluster_seal_meta.get('wager_stakes'):
                wager_stakes = copy.deepcopy(cluster_seal_meta['wager_stakes'])
            if cluster_seal_meta.get('wager_verdict'):
                wager_verdict = copy.deepcopy(cluster_seal_meta['wager_verdict'])
        wager_verdicts_list = None
        if isinstance(cluster_seal_meta, dict) and isinstance(cluster_seal_meta.get('wager_verdicts'), list):
            wager_verdicts_list = copy.deepcopy(cluster_seal_meta['wager_verdicts'])
        if retry_key is not None and isinstance(existing, dict):
            if not wager_verdict and isinstance(existing.get('wager_verdict'), dict):
                wager_verdict = copy.deepcopy(existing['wager_verdict'])
            if not wager_verdicts_list and isinstance(existing.get('wager_verdicts'), list):
                wager_verdicts_list = copy.deepcopy(existing['wager_verdicts'])
            if not wager_stakes and isinstance(existing.get('wager_stakes'), dict):
                wager_stakes = copy.deepcopy(existing['wager_stakes'])
            if not interrupt_context and isinstance(existing.get('interrupt_context'), dict):
                interrupt_context = copy.deepcopy(existing['interrupt_context'])
        if isinstance(cost, dict) and cost.get('cluster_seal'):
            cost['wager_vigor_cost'] = max(0, int(((wager_stakes or {}).get('vigor_cost')) or 0))
        use_stage2_resume = bool((retry_key is not None or bypass_cluster) and resume_stage2 and not local)
        if use_stage2_resume:
            cp_lookup = existing or {'request_id': key, 'save_epoch': body['save_epoch'], 'base_revision': revision}
            if ir.load_stage1_checkpoint(service, key, cp_lookup) is None:
                raise rr.RoundError('未找到可复用的前台剧情断点，请使用完整重推')
        else:
            ir.clear_stage1_checkpoint(service, key)
        previous_error=(existing or {}).get('error','') if retry_key is not None else ''
        job={**(existing or {}),'request_id':key,'base_revision':revision,'action':action,'entry_mode':ir.MODE,
             'model_key':model_key,'operation':body.get('operation'),'save_epoch':body['save_epoch'],'selection':selected,
             'current_round':state(service.root,files)['memory_round'],'status':'preparing','attempt':(existing or {}).get('attempt',0),
             'created_at':__import__('time').time(),'error':'','lease':None,'cost_preview':cost,
             'resume_stage2':use_stage2_resume,'has_stage1_checkpoint':use_stage2_resume,
             'skip_stage2':skip_stage2_flag}
        if wager_verdict:
            job['wager_verdict'] = wager_verdict
        if wager_verdicts_list:
            job['wager_verdicts'] = wager_verdicts_list
        if wager_stakes:
            job['wager_stakes'] = wager_stakes
        if interrupt_context:
            job['interrupt_context'] = copy.deepcopy(interrupt_context)
        if isinstance(cluster_seal_meta, dict):
            if cluster_seal_meta.get('cluster_seal'):
                job['cluster_seal'] = True
                job['cluster_beat_count'] = max(1, int(cluster_seal_meta.get('cluster_beat_count') or 1))
            if isinstance(cluster_seal_meta.get('cluster_batch'), dict):
                job['cluster_batch'] = copy.deepcopy(cluster_seal_meta['cluster_batch'])
            if isinstance(cluster_seal_meta.get('cluster_seal_playback'), dict):
                job['cluster_seal_playback'] = copy.deepcopy(cluster_seal_meta['cluster_seal_playback'])
            if cluster_seal_meta.get('interrupted_by_player'):
                job['interrupted_by_player'] = True
        job.pop('refund',None);job.pop('receipt',None);job.pop('generation_model',None);job.pop('review',None)
        service._blob(key,'.assembled.json').unlink(missing_ok=True)
        need_stage_undo = (
            str((selected or {}).get('option_id') or '') != 'BEGIN'
            and hasattr(service, '_stage_pending_undo')
            and (retry_key is None or not (hasattr(service, '_has_pending_undo') and service._has_pending_undo(key)))
        )
        if need_stage_undo:
            service._stage_pending_undo(
                key,
                player_input=action,
                selection=selected,
                operation=body.get('operation'),
                current_round=job['current_round'],
            )
        reserve(service,tasks,job,files,cost)
        if wager_id and not local:
            try:
                sw.consume_wager_ticket(
                    service.root,
                    wager_id,
                    save_epoch=body['save_epoch'],
                    base_revision=revision,
                    action_sig=act_sig,
                )
            except ValueError as exc:
                refund(service, tasks, job, 'failed', '天平检定票据核销失败：' + str(exc))
                raise rr.RoundError(str(exc)) from exc
    try:
        prepared={'base_revision':job['working_revision'],'current_round':job['current_round'],
                  'snapshot':{n:data.decode() if data is not None else None for n,data in held_files(service,job).items()}}
        if local:
            context={'protocol':3,'interaction_protocol':3,'entry_mode':ir.MODE,'audit':{n:rr._digest(service.store._path(n).read_bytes()) for n in ('story_progression.py','injection_core.py','txt文件/互动运行配置.json','txt文件/事件注册表.json')},'system_item':True,'command':command,'selection':selected}
        else:
            context=ir.packet(
                service,prepared,key,action,command,
                previous_error=previous_error,selected=selected,reservation=job['reservation'],
                lazy_live_txt=lazy_live_txt,
                cluster_seal_meta=cluster_seal_meta,
                cluster_director_meta=pending_cluster_meta if not bypass_cluster else None,
            )
            if pending_cluster_transcript:
                context['pending_cluster_transcript'] = pending_cluster_transcript
            if micro_beat_bridge:
                context['micro_beat_bridge'] = micro_beat_bridge
            if phone_bridge:
                context['phone_bridge'] = phone_bridge
            if interrupt_context:
                context['interrupt_context'] = copy.deepcopy(interrupt_context)
            if wager_verdict:
                context['pre_turn_verdict'] = copy.deepcopy(wager_verdict)
            if job.get('cluster_seal'):
                context['cluster_seal'] = True
                context['cluster_beat_count'] = max(1, int(job.get('cluster_beat_count') or 1))
        with service.store._locked():
            tasks=service._read();current=tasks['jobs'][key]
            if current['status']!='preparing' or current['reservation']!=job['reservation']:raise rr.ConflictError('任务已取消')
            rr._atomic(service._blob(key,'.context.json'),rr._json(context))
            if local:
                runtime=state(service.root,service.store._files())
                clock=runtime['clock'] or {'day':1,'time':'12:00'}
                if cost['kind']=='pause':
                    text='你停了下来。'
                    basis='玩家明确暂停，交还选择权。'
                else:
                    rec=cost['item']
                    text=f"使用{rec['name']} ×{rec['quantity']}，体力恢复{rec['recovery']}点，补给额度剩余{rec['remaining_budget']}点。"
                    basis='玩家使用已登记的恢复道具。'
                row=ir.segment(service.root,service.store._files())
                decision=copy.deepcopy(row['decision'])
                if cost['kind']=='pause':
                    decision=dict(prompt='已经停下，接下来怎么做？',options=[
                        dict(id='A',text='我坐下缓一缓。'),dict(id='B',text='我去倒杯水。'),
                        dict(id='C',text='我重新安排接下来的行程。')])
                result={'messages':[{'kind':'narration','speaker':'','text':text}],'decision':decision,'operation':command,'handoff':'',
                        'checks':{'intent':basis,'knowledge':'仅当前操作','action':basis,'pace':'不推进剧情时间。'},
                        'resolution':{'category':'SYSTEM','basis':basis,'clock':{**clock,'basis':'本次操作不推进剧情时间'},
                                      'events':[],'memory':{'fact':'','anchor_ops':[],'chronicle_digest':''},'conditions':None,'sleep':{'kind':'none','start':None,'evidence':''},'task':None,'items':[]}}
                audit={'required_reads_verified':True,'origin':'player_action','reservation':current['reservation'],'checks':result['checks']}
                payload={'schema_version':3,'entry_mode':ir.MODE,'request_id':key,'base_revision':current['working_revision'],'input':action,
                         'selection':selected,'audit':audit,**{k:result[k] for k in ('messages','decision','operation','handoff','resolution')}}
                rr._atomic(service._blob(key,'.assembled.json'),rr._json(payload))
                current.update(status='validating')
            else:current.update(status='queued')
            commit_tasks(service.store,service.store._files(),tasks)
        if not local:
            return {'task':service._public(current)}
        return finish(service,key)
    except Exception:
        with service.store._locked():
            tasks=service._read();current=tasks['jobs'][key]
            if current['status'] in ('preparing','queued','validating'):refund(service,tasks,current,'failed','准备或系统结算未完成，已返还预扣。')
        raise


def held_files(service,job):
    with service.store._locked():
        files=service.store._files()
        if rr._revision(files)!=job['working_revision']:raise rr.ConflictError('预扣后存档被外部修改')
        return files


def retry(service,key,body):
    body = body if isinstance(body, dict) else {}
    with service.store._locked():
        tasks=service._read();service._expire(tasks);job=tasks['jobs'].get(key)
        if not job:raise rr.RoundError('任务不存在')
        if job['status'] in ('queued','generating','validating','committed','preparing'):return {'task':service._public(job)}
        if job.get('reservation',{}).get('status')=='held':refund(service,tasks,job,'failed','重试前返还原预扣')
        request={k:job.get(k) for k in ('request_id','base_revision','action','entry_mode','operation','save_epoch','selection','model_key')}
        if 'model_key' in body and body.get('model_key') not in (None, ''):
            request['model_key']=service._model_key(body)
        wants_resume = bool(body.get('resume_stage2'))
        preserved_interrupt_ctx = copy.deepcopy(job.get('interrupt_context')) if isinstance(job.get('interrupt_context'), dict) else None
        preserved_cluster_meta = None
        if job.get('cluster_seal') or job.get('interrupted_by_player') or isinstance(job.get('cluster_batch'), dict):
            cp_q = (job.get('cost_preview') or {})
            preserved_cluster_meta = {
                'cluster_seal': bool(job.get('cluster_seal')),
                'cluster_beat_count': max(1, int(job.get('cluster_beat_count') or cp_q.get('cluster_beat_count') or 1)),
                'provisional_stamina_used': max(0, int(cp_q.get('provisional_stamina_used') or cp_q.get('total') or 0)),
                'provisional_vigor_used': max(0, int(cp_q.get('provisional_vigor_used') or 0)),
                'cluster_batch': copy.deepcopy(job.get('cluster_batch') or {}),
                'cluster_seal_playback': copy.deepcopy(job.get('cluster_seal_playback')) if isinstance(job.get('cluster_seal_playback'), dict) else None,
                'wager_stakes': copy.deepcopy(job.get('wager_stakes')) if isinstance(job.get('wager_stakes'), dict) else None,
                **({'wager_verdicts': copy.deepcopy(job['wager_verdicts'])} if isinstance(job.get('wager_verdicts'), list) and job.get('wager_verdicts') else {}),
                'interrupted_by_player': bool(job.get('interrupted_by_player')),
            }
    return create(
        service, request, retry_key=key, resume_stage2=wants_resume,
        bypass_cluster=bool(preserved_cluster_meta),
        cluster_seal_meta=preserved_cluster_meta,
        interrupt_context=preserved_interrupt_ctx,
    )


def finish(service,key):
    with service.store._locked():
        job=copy.deepcopy(service._read()['jobs'][key])
    if job['status']!='validating':return {'task':service._public(job)}
    try:
        context=rr.load_request(service._blob(key,'.context.json').read_text(encoding='utf-8'))
        payload=rr.load_request(service._blob(key,'.assembled.json').read_text(encoding='utf-8')) if context.get('system_item') else service._assemble_result(key,job)
        baseline=dict(context.get('audit',{}))
        if not context.get('system_item'):
            proof=rr.load_request(service._blob(key,'.read-audit.json').read_text(encoding='utf-8'))
            baseline.update({item['path']:item['source_sha256_at_result'] for item in proof['verified_tools'] if 'source_sha256_at_result' in item})
        receipt=service.store.submit(payload,_source_baseline=baseline)
        with service.store._locked():
            if context.get('system_item') and hasattr(service,'_promote_pending_undo'):
                service._promote_pending_undo(key)
            return {'task':service._public(service._read()['jobs'][key])}
    except rr.RoundError as error:
        with service.store._locked():
            tasks=service._read();current=tasks['jobs'][key]
            if current['status']=='validating':refund(service,tasks,current,'conflict' if isinstance(error,rr.ConflictError) else 'failed','结算未通过：'+str(error))
            return {'task':service._public(current)}
    except Exception as error:
        import traceback
        tb = traceback.format_exc()
        with service.store._locked():
            tasks=service._read();current=tasks['jobs'][key]
            if current['status']=='validating':
                refund(service,tasks,current,'failed',f'结算内部异常（{type(error).__name__}）：{error}')
            if hasattr(service, 'record_diagnostic'):
                service.record_diagnostic(key, stage='finish', status='failed', error=f'{type(error).__name__}: {error}', job=current, traceback_text=tb)
            return {'task':service._public(current)}


def cancel(service,key):
    service.start()
    import interaction_runtime as ir
    with service.store._locked():
        tasks=service._read();job=tasks['jobs'].get(key)
        if not job:raise rr.RoundError('任务不存在')
        ir.clear_stage1_checkpoint(service, key)
        if hasattr(service, '_discard_pending_undo'):
            service._discard_pending_undo(key)
        job['has_stage1_checkpoint'] = False
        job['resume_stage2'] = False
        job.pop('review', None)
        job.pop('drift_retry_guidance', None)
        if job.get('status')=='refund_pending':
            res=job.get('reservation')
            if isinstance(res,dict): res['status']='abandoned'
            job.update(status='cancelled',lease=None,error='已强制解除退款待恢复锁死（未覆盖外部存档改动）。')
            service._write(tasks)
        elif job.get('reservation'):
            refund(service,tasks,job,'cancelled','已取消，预扣全额返还。')
        elif job['status']!='committed':
            job.update(status='cancelled',lease=None,error='已取消原请求。');service._write(tasks)
        return {'task':service._public(job)}


def _clock_label(runtime):
    clock=(runtime or {}).get('clock')
    if isinstance(clock,dict) and clock.get('day') and clock.get('time'):
        return f"第{clock['day']}天 {clock['time']}"
    return '当前'


def _guard_deterministic_tx(service,body,required_keys,op_label,optional_keys=()):
    service.start()
    rr._keys(body,set(required_keys)|set(optional_keys),op_label,set(required_keys))
    key=body['request_id']
    if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',key):
        raise rr.RoundError('请求编号无效')
    payload_hash=rr._digest(rr._json({k:v for k,v in body.items() if k!='request_id'}))
    if body['save_epoch']!=service._save_epoch():
        raise rr.ConflictError('存档已切换，请刷新后再试')
    try:
        import scene_cluster as scluster
        if scluster.has_pending_beats(service.root, service._save_epoch()):
            raise rr.ConflictError('当前尚有未落印的本场交锋，请先落印结算后再执行此操作 [cluster_seal_required]')
    except rr.ConflictError:
        raise
    except Exception:
        pass
    ledger=service.store._ledger()
    previous=ledger['receipts'].get(key)
    if previous is not None:
        if previous['payload_hash']!=payload_hash:
            raise rr.ConflictError('request_id已用于不同内容，请勿复用')
        return {'replayed':True,'receipt':dict(previous['receipt'],replayed=True)}
    tasks=service._read();service._expire(tasks)
    if any(j['status'] in ACTIVE_JOB_STATUSES for j in tasks['jobs'].values()):
        raise rr.ConflictError('当前有剧情行动正在处理，请待本段结算完成后再操作')
    files=service.store._files()
    if rr._revision(files)!=body['base_revision']:
        raise rr.ConflictError('存档或积分已更新，请刷新后重试')
    import interaction_runtime as ir
    row=ir.segment(service.root,files)
    prog=ir.playback(service.root,row)
    if row is not None and not prog['completed']:
        raise rr.ConflictError('请先演播完本段剧情后再操作')
    return {'replayed':False,'key':key,'payload_hash':payload_hash,'ledger':ledger,'files':files}


def _publish_deterministic_stage(service,guard,stage,extra_receipt):
    files=guard['files'];ledger=guard['ledger'];key=guard['key']
    sequence=ledger['sequence']+1
    after={name:(stage/name).read_bytes() if (stage/name).is_file() else None for name in rr.FILES}
    data=json.loads(after['data.json'] or b'{}')
    data['state_version']=sequence
    after['data.json']=rr._json(data)
    # 原子同步 P3 save_state.json + memory_store.json + 单向渲染视图
    st_obj,ly_obj,_=save_store.load_bundle(stage,after)
    st_obj['runtime']['last_sequence']=max(int(st_obj['runtime'].get('last_sequence') or 0),sequence)
    after.update(save_store.render_bundle_bytes(st_obj,ly_obj,data_dict=data))
    revision=rr._revision(after)
    receipt={'request_id':key,'revision':revision,'state_version':sequence,'status':'committed','replayed':False,**extra_receipt}
    ledger['sequence']=sequence
    ledger['receipts'][key]={'payload_hash':guard['payload_hash'],'receipt':receipt}
    if len(ledger['receipts']) > rr.MAX_LEDGER_RECEIPTS:
        ordered_ids = sorted(
            ledger['receipts'].keys(),
            key=lambda rid: (int(((ledger['receipts'][rid].get('receipt') or {}).get('state_version')) or 0), rid),
        )
        for stale_id in ordered_ids[:-rr.MAX_LEDGER_RECEIPTS]:
            ledger['receipts'].pop(stale_id, None)
    after[rr.META]=rr._json(ledger)
    current_disk=service.store._files()
    if any(current_disk[name]!=files[name] for name in rr.FILES):
        raise rr.ConflictError('提交期间存档被其他工具改动，未写入')
    if receipt.get('kind') in ('shop_redeem', 'shop_custom_buy'):
        after[rr.SHOP_UNDO] = _shop_undo_bytes(service, files, receipt)
    elif receipt.get('kind') == 'shop_purchase_undo':
        after[rr.SHOP_UNDO] = None
    service.store._commit_files(after)
    return receipt


SHOP_UNDO_REL = rr.SHOP_UNDO


def _shop_undo_bytes(service, pre_files, receipt):
    """The before-image and purchase are published by the same RoundStore journal."""
    kind, shop_id = receipt['kind'], receipt['shop_id']
    item_name, price_paid = receipt['item_name'], receipt['price']
    evicted = receipt.get('evicted')
    import base64
    from datetime import datetime, timezone
    pre_b64 = {}
    for name in rr.FILES:
        if name == rr.META:
            continue
        raw = pre_files.get(name)
        pre_b64[name] = None if raw is None else base64.b64encode(raw).decode('ascii')
    rec = {
        'version': 1,
        'purchase_request_id': str(receipt.get('request_id') or ''),
        'save_epoch': str(service._save_epoch() or ''),
        'kind': str(kind or 'shop_redeem'),
        'shop_id': str(shop_id or ''),
        'item_name': str(item_name or ''),
        'price_paid': int(price_paid or 0),
        'evicted': list(evicted or ()),
        'pre_revision': rr._revision(pre_files),
        'post_revision': str(receipt.get('revision') or ''),
        'post_sequence': int(receipt.get('state_version') or 0),
        'pre_files_b64': pre_b64,
        'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }
    return rr._json(rec)


def clear_shop_undo_record(service):
    path = service.store._path(SHOP_UNDO_REL)
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def _decode_shop_before_image(rec):
    import base64
    pre_b64 = rec.get('pre_files_b64')
    try:
        if not isinstance(pre_b64, dict) or set(pre_b64) != set(rr.FILES):
            raise ValueError('incomplete')
        previous = {k: None if v is None else base64.b64decode(v, validate=True) for k, v in pre_b64.items()}
        if rr._revision(previous) != rec.get('pre_revision'):
            raise ValueError('revision')
    except (ValueError, TypeError) as exc:
        raise rr.RoundError('购买前快照损坏，无法安全撤销') from exc
    return previous


def get_shop_undo_status(service, *, files=None, ledger=None):
    """Return read-only availability of the single latest unused shop purchase undo."""
    path = service.store._path(SHOP_UNDO_REL)
    if not path.is_file():
        return {'available': False, 'reason': ''}
    try:
        rec = json.loads(path.read_bytes())
    except Exception:
        return {'available': False, 'reason': '最近购买撤销快照损坏，已禁用'}
    if (not isinstance(rec, dict) or not rec.get('post_revision') or rec.get('version') != 1
            or type(rec.get('price_paid')) is not int or type(rec.get('post_sequence')) is not int
            or not isinstance(rec.get('evicted'), list)):
        return {'available': False, 'reason': ''}
    cur_epoch = str(service._save_epoch() or '')
    if str(rec.get('save_epoch') or '') != cur_epoch:
        return {
            'available': False,
            'reason': '存档已切换或已撤回，旧购买撤销凭据已失效',
            'item_name': str(rec.get('item_name') or ''),
            'price_paid': int(rec.get('price_paid') or 0),
        }
    cur_files = files if files is not None else service.store._files()
    cur_rev = rr._revision(cur_files)
    cur_ledger = ledger if ledger is not None else service.store._ledger()
    cur_seq = int(cur_ledger.get('sequence') or 0)
    if cur_rev != str(rec.get('post_revision') or '') or cur_seq != int(rec.get('post_sequence') or 0):
        return {
            'available': False,
            'reason': '该笔购买之后已有新的剧情、转赠或存档改动，请先撤回相关剧情后再试',
            'item_name': str(rec.get('item_name') or ''),
            'price_paid': int(rec.get('price_paid') or 0),
            'purchase_request_id': str(rec.get('purchase_request_id') or ''),
        }
    key = rec.get('purchase_request_id')
    entry = cur_ledger.get('receipts', {}).get(key) if isinstance(key, str) else None
    paid = (entry or {}).get('receipt') or {}
    if (paid.get('kind') not in ('shop_redeem', 'shop_custom_buy')
            or any(paid.get(k) != rec.get(k) for k in ('kind', 'shop_id', 'item_name'))
            or paid.get('price') != rec['price_paid'] or paid.get('revision') != cur_rev
            or paid.get('state_version') != cur_seq or (paid.get('evicted') or []) != rec['evicted']):
        return {'available': False, 'reason': '购买记录与撤销凭据不一致，已禁用'}
    try:
        _decode_shop_before_image(rec)
    except rr.RoundError as exc:
        return {'available': False, 'reason': str(exc)}
    return {
        'available': True,
        'reason': '',
        'kind': str(rec.get('kind') or 'shop_redeem'),
        'shop_id': str(rec.get('shop_id') or ''),
        'item_name': str(rec.get('item_name') or ''),
        'price_paid': int(rec.get('price_paid') or 0),
        'evicted': list(rec.get('evicted') or ()),
        'purchase_request_id': str(rec.get('purchase_request_id') or ''),
        'created_at': str(rec.get('created_at') or ''),
    }


def undo_last_shop_purchase(service, body):
    """Atomically revert the single latest unused shop purchase (regular redeem or workshop direct buy) via RoundStore.

    - Isolated from the story undo stack (never consumes a story undo slot or rolls back unrelated story turns).
    - Restores exact pre-purchase files (points, limits, item counts, pre-merge stack, evicted shelf entries).
    """
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch'},
            '撤销最近购买', optional_keys=('purchase_request_id',),
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        status = get_shop_undo_status(service, files=guard['files'], ledger=guard['ledger'])
        if not status.get('available'):
            raise rr.RoundError(status.get('reason') or '当前没有可撤销的最近购买')
        if body.get('purchase_request_id', status['purchase_request_id']) != status['purchase_request_id']:
            raise rr.ConflictError('最近购买已变更，请刷新后核对撤销对象')
        path = service.store._path(SHOP_UNDO_REL)
        rec = json.loads(path.read_bytes())
        previous = _decode_shop_before_image(rec)
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in previous.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'shop_purchase_undo',
                'undone_request_id': str(rec.get('purchase_request_id') or ''),
                'undone_kind': str(rec.get('kind') or 'shop_redeem'),
                'shop_id': str(rec.get('shop_id') or ''),
                'item_name': str(rec.get('item_name') or ''),
                'refunded_points': int(rec.get('price_paid') or 0),
                'restored_evicted': list(rec.get('evicted') or ()),
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)


def _current_game_day(service, files, st_obj=None):
    try:
        rt = state(service.root, files) if enabled(service.root) else {}
    except Exception:
        rt = {}
    clk = rt.get('clock') if isinstance(rt.get('clock'), dict) else {}
    st_clk = ((st_obj or {}).get('runtime') or {}).get('clock') if isinstance(st_obj, dict) else {}
    day = clk.get('day') or (st_clk.get('day') if isinstance(st_clk, dict) else None) or 1
    return max(1, int(day or 1))


def _shop_daily_bought(st_obj, shop_id, cur_day):
    dr = save_store.normalize_daily_redeemed(((st_obj or {}).get('shop') or {}).get('daily_redeemed'))
    if int(dr.get('day', 0) or 0) != int(cur_day):
        return 0
    return max(0, int((dr.get('counts') or {}).get(shop_id, 0) or 0))


def redeem_shop_item(service,body):
    """Deterministic zero-stamina, zero-LLM shop redemption via single RoundStore WAL transaction."""
    with service.store._locked():
        guard=_guard_deterministic_tx(service,body,{'request_id','base_revision','save_epoch','item_id'},'商城兑换',optional_keys=('expected_price',))
        if guard['replayed']:
            return {'status':'committed','receipt':guard['receipt'],'replayed':True}
        item_id=body['item_id']
        if not isinstance(item_id,str) or not re.fullmatch(r'(?:SHOP|DYN)-\d+',item_id):
            raise rr.RoundError('商城商品ID无效')
        catalog=load_shop_catalog(service.root,optional=False)
        files=guard['files']
        st_cur,_,_=save_store.load_bundle(service.root,files)
        dyn_items=list((st_cur.get('shop') or {}).get('dynamic_catalog') or [])
        all_products=[*catalog['items'],*dyn_items]
        product=next((x for x in all_products if x.get('id')==item_id),None)
        if product is None:
            raise rr.RoundError('系统商城中未找到该商品：'+item_id)
        stage=Path(tempfile.mkdtemp(prefix='work-',dir=service.store.runtime))
        try:
            for name,raw in files.items():
                if raw is not None:
                    rr._atomic(stage/name,raw)
            engine=rr._engine(service.root,stage)
            memory_path=stage/rr.FILES[0]
            memory=memory_path.read_text(encoding='utf-8')
            um=read_shop_unlock_metrics_full(engine,memory)
            unlock_chk=evaluate_unlock_req(
                product.get('unlock_req'),um['host_biz'],um['heroine_affs'],
                max_depravity=um['max_depravity'],host_charm=um['host_charm'],
            )
            if not unlock_chk['unlocked']:
                raise rr.RoundError(unlock_chk['reason'])
            shop_state=parse_shop_echo_block(memory)
            bought=shop_state['redeemed'].get(product['id'],0)
            if product.get('max_per_save') is not None and bought>=product['max_per_save']:
                raise rr.RoundError(f"「{product['name']}」已达本档限购上限（{product['max_per_save']}次）")
            cur_day_rd = _current_game_day(service, files, st_cur)
            daily_cap = product.get('daily_limit')
            daily_bought = _shop_daily_bought(st_cur, product['id'], cur_day_rd)
            if daily_cap is not None and daily_bought >= int(daily_cap):
                raise rr.RoundError(f"「{product['name']}」今日已达限购上限（{daily_cap}次），请待次日补货")
            points=engine._read_attr_value(memory,'系统宿主','积分')
            if points is None:
                raise rr.RoundError('正式存档缺少宿主积分字段')
            panel_charm=((st_cur.get('panels') or {}).get('系统宿主') or {}).get('魅力')
            host_charm=panel_charm if panel_charm is not None else engine._read_attr_value(memory,'系统宿主','魅力')
            charm_info=engine.charm_tier_info(70 if host_charm is None else host_charm)
            charm_disc=float(charm_info.get('shop_discount',1.0))
            base_price=int(product['price'])
            prod_shelf=product.get('shelf') or ('concierge' if product.get('category')=='daily' else 'abyss')
            eff_price,total_disc,biz_disc=effective_shop_price(
                base_price,prod_shelf,charm_disc=charm_disc,host_biz=um['host_biz'],
            )
            if body.get('expected_price') is not None:
                exp_p_r = body['expected_price']
                if type(exp_p_r) is not int or exp_p_r < 0:
                    raise rr.RoundError('请重新确认实付积分')
                if exp_p_r != eff_price:
                    raise rr.ConflictError(f"商品实付价格已变动（原 {exp_p_r} → 现 {eff_price} 积分），请刷新确认后再买")
            if points<eff_price:
                raise rr.RoundError(f"当前积分不足（需要 {eff_price}，现有 {points}）")
            points_after=points-eff_price
            st_pts,ly_pts,_=save_store.load_bundle(stage)
            st_pts['panels']['系统宿主']['积分']=points_after
            save_store.save_bundle(stage,st_pts,ly_pts)
            runtime=state(service.root,files) if enabled(service.root) else {'memory_round':1,'clock':None}
            memory_round=max(1,int(runtime.get('memory_round') or 1))
            clock_str=_clock_label(runtime)
            pack_qty=max(1,int(product.get('pack_qty') or 1))
            usage_mode=save_store.infer_usage_mode(product.get('system_effect',''),bool(product.get('giftable',True)),product.get('usage_mode',''))
            location='无' if ('临时性' in product['type'] and usage_mode=='consumable_host') else '随身'
            disc_parts=[]
            if charm_disc<1.0:
                disc_parts.append(f"魅力 {int(round(charm_disc*100))}%")
            if biz_disc<1.0:
                disc_parts.append(f"买手渠道 {int(round(biz_disc*100))}%")
            disc_note=f"（{' · '.join(disc_parts)}）" if disc_parts else ""
            entry={
                'name':product['name'],
                'catalog_id':product['id'],
                'type':product['type'],
                'category':product.get('category','daily'),
                'grade':product.get('grade',''),
                'usage_mode':usage_mode,
                'desc':product['desc'],
                'quantity':pack_qty,
                'status':'仓库中',
                'location':location,
                'target':'未使用',
                'duration':product.get('duration','无'),
                'expire_rule':product.get('expire_rule','无'),
                'usage_record':f'{clock_str} - 系统商城兑换入囊（×{pack_qty}）' if pack_qty>1 else f'{clock_str} - 系统商城兑换入囊',
                'remark':f"系统商城兑换（{product['id']}）· 消耗{eff_price}积分{disc_note} · {clock_str}",
                'system_effect':product.get('system_effect',''),
                'giftable':bool(product.get('giftable',False)),
                'preferred_by':list(product.get('preferred_by') or []),
                'paid_price':max(1, int(eff_price) // max(1, int(pack_qty))),
                **({'buff_modifier': product['buff_modifier']} if product.get('buff_modifier') in save_store.VALID_BUFF_MODIFIERS else {}),
                **({'buff_washable': True} if product.get('buff_washable') is True else {}),
                **({'wardrobe':copy.deepcopy(product['wardrobe'])} if isinstance(product.get('wardrobe'),dict) else {}),
                'action':'add',
            }
            st_pre_rd, _, _ = save_store.load_bundle(stage)
            cap_before_rd = save_store.compute_host_stamina_profile(st_pre_rd)['stamina_max']
            rr._engine_call(engine.update_item_catalog,memory_round,[entry])
            st_post_rd, ly_post_rd, _ = save_store.load_bundle(stage)
            cap_after_rd = save_store.compute_host_stamina_profile(st_post_rd)['stamina_max']
            catalog_item_id = next(
                (str(it.get('id') or '') for it in (st_post_rd.get('items', {}).get('active') or []) if isinstance(it, dict) and it.get('catalog_id') == product['id'] and it.get('name') == product['name']),
                'ITEM-001',
            ) or 'ITEM-001'
            shop_box_rd = st_post_rd.setdefault('shop', {'redeemed': {}, 'recent': [], 'echoes': [], 'dynamic_catalog': [], 'next_dyn_seq': 1})
            shop_box_rd.setdefault('redeemed', {})[product['id']] = bought + 1
            if daily_cap is not None:
                dr_rd = save_store.normalize_daily_redeemed(shop_box_rd.get('daily_redeemed'))
                if int(dr_rd.get('day', 0) or 0) != cur_day_rd:
                    dr_rd = {'day': cur_day_rd, 'counts': {}}
                dr_rd['counts'][product['id']] = int(dr_rd['counts'].get(product['id'], 0) or 0) + 1
                shop_box_rd['daily_redeemed'] = dr_rd
            seq_tag=guard['ledger']['sequence']+1
            recent_row = f"{clock_str} | {product['id']} | {product['name']}×{pack_qty} | -{eff_price}积分 | {catalog_item_id}"
            rec_list = list(shop_box_rd.get('recent') or [])
            if not rec_list or rec_list[0] != recent_row:
                rec_list.insert(0, recent_row)
            shop_box_rd['recent'] = rec_list[:SHOP_RECENT_LIMIT]
            _append_state_echo(
                st_post_rd, 'shop_redeemed', f"{product['id']}@{seq_tag}",
                f"商城兑换「{product['name']}」×{pack_qty}（-{eff_price}积分{disc_note}，{catalog_item_id}）",
            )
            save_store.save_bundle(stage, st_post_rd, ly_post_rd)
            receipt=_publish_deterministic_stage(service,guard,stage,{
                'kind':'shop_redeem',
                'cap_gain':cap_after_rd-cap_before_rd, 'stamina_gain':0,
                'shop_id':product['id'],
                'item_id':catalog_item_id,
                'item_name':product['name'],
                'item_desc':product['desc'],
                'grade':product.get('grade',''),
                'shelf':prod_shelf,
                'usage_mode':usage_mode,
                'system_effect':product.get('system_effect',''),
                'preferred_by':list(product.get('preferred_by') or []),
                **({'wardrobe':copy.deepcopy(product['wardrobe'])} if isinstance(product.get('wardrobe'),dict) else {}),
                'location_label':'委托·行囊 → 随身仓库',
                'quantity':pack_qty,
                'price':eff_price,
                'base_price':base_price,
                'charm_discount':charm_disc,
                'biz_discount':biz_disc,
                'points_before':points,
                'points_after':points_after,
            })
            return {'status':'committed','receipt':receipt,'replayed':False}
        finally:
            shutil.rmtree(stage)


def delete_dynamic_shop_item(service, item_id, *, save_epoch=None, base_revision=None, request_id=None, require_epoch=False):
    """Atomically remove an AI-restocked DYN-* item from save_state.json via RoundStore WAL."""
    if not isinstance(item_id, str) or not re.fullmatch(r'DYN-\d+', item_id):
        raise rr.RoundError('仅支持移除动态进货商品（DYN-编号）')
    with service.store._locked():
        if require_epoch and not str(save_epoch or '').strip():
            raise rr.ConflictError('缺少存档代次标识（save_epoch），请刷新后再下架')
        if save_epoch and save_epoch != service._save_epoch():
            raise rr.ConflictError('存档已切换，请刷新后再试')
        tasks = service._read()
        service._expire(tasks)
        if any(j['status'] in ACTIVE_JOB_STATUSES for j in tasks['jobs'].values()):
            raise rr.ConflictError('当前有剧情行动正在处理，请待本段结算完成后再操作')
        files = service.store._files()
        import interaction_runtime as ir
        cur_seg = ir.segment(service.root, files)
        if cur_seg is not None:
            pb_cur = ir.playback(service.root, cur_seg)
            if not pb_cur.get('completed'):
                raise rr.ConflictError('请先看完当前这段演播，再进行商城下架操作')
        import scene_cluster as scluster
        if scluster.has_pending_beats(service.root, save_epoch=service._save_epoch()):
            raise rr.ConflictError('cluster_seal_required: 本场尚有未落印交锋，请先落印归档后再下架商品')
        cur_rev = rr._revision(files)
        ledger = service.store._ledger()
        req_key = str(request_id or '').strip()
        if req_key:
            payload_hash = rr._digest(rr._json({'op': 'delete_dynamic_shop', 'item_id': item_id}))
            prev_rec = (ledger.get('receipts') or {}).get(req_key)
            if isinstance(prev_rec, dict):
                if prev_rec.get('payload_hash') != payload_hash:
                    raise rr.ConflictError('重复的 request_id 但操作内容不一致')
                prev_receipt = dict(prev_rec.get('receipt') or {})
                prev_receipt['replayed'] = True
                return prev_receipt
        if base_revision and str(base_revision).strip() != cur_rev:
            raise rr.ConflictError('存档已更新，请刷新商城后再下架')
        st, ly, _ = save_store.load_bundle(service.root, files)
        dyn = list((st.get('shop') or {}).get('dynamic_catalog') or [])
        kept = [it for it in dyn if it.get('id') != item_id]
        if len(kept) == len(dyn):
            raise rr.RoundError('动态货架中未找到该商品：' + item_id)
        st['shop']['dynamic_catalog'] = kept
        if isinstance(st['shop'].get('redeemed'), dict):
            st['shop']['redeemed'].pop(item_id, None)
        sequence = ledger['sequence'] + 1
        after = dict(files)
        data = json.loads(after.get('data.json') or b'{}')
        data['state_version'] = sequence
        after['data.json'] = rr._json(data)
        st['runtime']['last_sequence'] = max(int(st['runtime'].get('last_sequence') or 0), sequence)
        after.update(save_store.render_bundle_bytes(st, ly, data_dict=data))
        revision = rr._revision(after)
        ledger['sequence'] = sequence
        res_out = {
            'kind': 'shop_dynamic_delete',
            'removed_id': item_id,
            'remaining_count': len(kept),
            'revision': revision,
            'state_version': sequence,
        }
        if req_key:
            receipts_map = ledger.setdefault('receipts', {})
            receipts_map[req_key] = {
                'payload_hash': rr._digest(rr._json({'op': 'delete_dynamic_shop', 'item_id': item_id})),
                'receipt': {**res_out, 'request_id': req_key, 'status': 'committed', 'replayed': False},
            }
            if len(receipts_map) > 120:
                sorted_keys = sorted(
                    receipts_map.keys(),
                    key=lambda rk: int(((receipts_map[rk].get('receipt') or {}).get('state_version')) or 0),
                )
                for old_k in sorted_keys[:-120]:
                    receipts_map.pop(old_k, None)
        after[rr.META] = rr._json(ledger)
        service.store._commit_files(after)
        return res_out


def claim_task_reward(service,body):
    """Deterministic zero-stamina, zero-LLM claim of the head completed task reward from pending_items queue."""
    with service.store._locked():
        guard=_guard_deterministic_tx(service,body,{'request_id','base_revision','save_epoch'},'领取委托奖励')
        if guard['replayed']:
            return {'status':'committed','receipt':guard['receipt'],'replayed':True}
        files=guard['files']
        stage=Path(tempfile.mkdtemp(prefix='work-',dir=service.store.runtime))
        try:
            for name,raw in files.items():
                if raw is not None:
                    rr._atomic(stage/name,raw)
            engine=rr._engine(service.root,stage)
            st_pre_tc, _, _ = save_store.load_bundle(stage)
            tasks_pre_tc = st_pre_tc.get('tasks') or {}
            pending_list=list(tasks_pre_tc.get('pending_items') or [])
            pending=pending_list[0] if pending_list else None
            if not pending:
                raise rr.RoundError('当前没有待领取的委托奖励道具')
            pm=re.fullmatch(r'(TASK-\d+)\s*\|\s*([^|]+?)\s*\|\s*完成回合(\d+)',pending.strip())
            if not pm:
                raise rr.RoundError('待发道具记录格式无法解析：'+str(pending))
            task_id,item_desc=pm.group(1),pm.group(2).strip()
            item_name,clean_desc=engine.normalize_task_reward_fields('',item_desc,task_id=task_id)
            runtime=state(service.root,files) if enabled(service.root) else {'memory_round':1,'clock':None}
            memory_round=max(1,int(runtime.get('memory_round') or 1))
            clock_str=_clock_label(runtime)
            # 从任务历史/当前任务解析关联女主与档位，赋予 preferred_by、grade 与对应轻量光环（告别白板奖品）
            task_target_tc = ''
            task_tier_tc = 'small'
            cur_t_tc = tasks_pre_tc.get('current')
            if isinstance(cur_t_tc, dict) and str(cur_t_tc.get('id') or '') == task_id:
                task_target_tc = str(cur_t_tc.get('target') or '').strip()
                task_tier_tc = str(cur_t_tc.get('tier') or 'small').strip()
            else:
                for h_line in (tasks_pre_tc.get('history') or []):
                    h_s = str(h_line or '').strip()
                    if h_s.startswith(task_id + ' ') or h_s.startswith(task_id + '|') or h_s.startswith(task_id + '：'):
                        for h_nm in save_store.HEROINES:
                            if h_nm in h_s:
                                task_target_tc = h_nm
                                break
                        if any(tok in h_s for tok in ('积分+80', '积分+92', '|large|', 'large')):
                            task_tier_tc = 'large'
                        elif any(tok in h_s for tok in ('积分+45', '积分+52', '|medium|', 'medium')):
                            task_tier_tc = 'medium'
                        break
            task_pref_tc = [task_target_tc] if task_target_tc in save_store.HEROINES else []
            task_grade_tc = {'small': 'T1', 'medium': 'T2', 'large': 'T3'}.get(task_tier_tc, 'T1')
            task_eff_tc = ''
            if task_tier_tc == 'large':
                task_eff_tc = 'aura:深渊誓记:L2:私密留存的深层羁绊信物，独处摩挲时显著放大心跳与顺从感官'
            elif task_tier_tc == 'medium':
                task_eff_tc = 'aura:私藏余温:L1:贴身留存的私密纪念小物，近距相伴时更易唤起羞怯心跳'
            entry={
                'name':item_name,
                'type':'永久性',
                'grade':task_grade_tc,
                'desc':clean_desc,
                'quantity':1,
                'status':'仓库中',
                'location':'随身',
                'target':'未使用',
                'duration':'无',
                'expire_rule':'无',
                'usage_record':f'{clock_str} - 委托奖励领取入囊',
                'remark':f'委托奖励（{task_id}）· {task_grade_tc} · {clock_str}',
                'system_effect':task_eff_tc,
                'giftable':True,
                'preferred_by':task_pref_tc,
                'action':'add',
            }
            rr._engine_call(engine.update_item_catalog,memory_round,[entry])
            pending_list.pop(0)
            st_tc,ly_tc,_=save_store.load_bundle(stage)
            st_tc.setdefault('tasks',{})['pending_items']=list(pending_list)
            catalog_item_id = next(
                (str(it.get('id') or '') for it in (st_tc.get('items',{}).get('active') or []) if isinstance(it, dict) and it.get('name') == item_name),
                'ITEM-001',
            ) or 'ITEM-001'
            _append_state_echo(
                st_tc,'task_reward_claimed',task_id,
                f"领取委托 {task_id} 奖励「{item_name}」（{catalog_item_id}）",
            )
            save_store.save_bundle(stage,st_tc,ly_tc)
            receipt=_publish_deterministic_stage(service,guard,stage,{
                'kind':'task_claim',
                'task_id':task_id,
                'item_id':catalog_item_id,
                'item_name':item_name,
                'remaining_pending_count':len(pending_list),
            })
            return {'status':'committed','receipt':receipt,'replayed':False}
        finally:
            shutil.rmtree(stage)


_FUSION_SYSTEM_PROMPT = """你是互动都市暗黑情感剧《深渊天平》的【道具融合炼制引擎】。
你的职责是把玩家手上的两件道具（主件 base_item + 辅件 material_item）进行真正的创意融合与改制，推演出一件全新的、可落地的融合道具。

【核心原则】
1. 禁止偷懒做机械拼接！必须真正融合两件物品的材质、机理、伪装外观或暗料逻辑，推演出贴合都市现实或都市暗黑微奇质感的新外观、新用途或新效果。
2. 允许且鼓励在允许品级上限（max_grade）内推演全新的、有戏剧张力的效果（system_effect）或新用途（usage_mode），让融合具备真正的策略与玩法价值。
3. **长期/常置物件与一次性消耗品严格区分（极重要）**：
   - 若融合产物是**随身携带/赠予常置手边的长期物件**（如画册、名片匣、香囊、摆件、饰品、书签、钢笔、胸针等），**切勿硬给它套一次性回合倒计时**！优先使用永久常驻光环 `aura:状态名:L1|L2:效果说明`（赠予交付或随身持有即永久生效、无回合限制；T1/T2 上限 L1，T3/T4 上限 L2）；
   - 若融合产物是**摆放在房间内的扩香/香薰/氛围长期摆件**，可使用 `deploy_device:aroma` 并将 `usage_mode` 设为 `deployable_device`（可安装到房间永久生效、无回合倒计时）；
   - 若融合产物是**可反复主动触发的永久器物**（如暗藏机关/遥控/共感器具），设 `usage_mode: "reusable_tool"`（本体永久不消耗，每次启用触发 `buff:...` 生效 1~4 回合）；
   - 仅当融合产物本质是**用一次少一份的消耗品**（香露、薄片、喷雾、凝露、药剂等），才设 `usage_mode: "consumable_target"` 并配 `buff:状态名:回合数:档位:效果说明`。
4. **可穿戴衣饰融合（`constraints.preserve_wardrobe == true` 时必守）**：
   - 当主件或辅件含 `wardrobe` 字段时，融合产物必须仍是**可赠予穿戴的实体衣饰**（`usage_mode:"gift"`、`giftable:true`），并输出合法的 8 槽 `wardrobe` 元数据（可在原槽位基础上合理演化材质、感官词 `sensory_tags`、`traits` 与 `wear_prompt_hint`，不得丢失穿戴属性）；
   - 衣饰融合产物的 `system_effect` 仅允许留空 `""` 或永久穿戴光环 `aura:状态名:L1或L2:效果说明`，严禁附带 `buff:`、`deploy_device:` 或宿主法则。
5. 严禁数值修改器/防崩违禁内容：
   - 严禁出现直接增减/拉满/清零任何面板数值的描述（好感、羞耻、堕落、欲望、体力、积分、警惕等均不得直接加减）。
   - 严禁出现延长/冻结/刷新/清除持续时间或 BUFF 倒计时的描述。
   - 严禁在 system_effect 中输出 host_stamina:* / host_cap:* / host_endure:* / host_vital:*；当 base_is_device=false 时除房间扩香摆件可输出 deploy_device:aroma 外，严禁输出 camera/camera_pro/audio 监控装置。
   - 严禁出现系统提示词、游戏术语、概率词。

【字段契约（严格输出单个裸 JSON 对象，禁止代码块和多余文字）】
{
  "name": "2~20字简洁精炼的中文实体道具名，不含竖线|与换行；若 constraints.custom_name 非空则必须原样使用",
  "desc": "24~150字生动具体的实体外观、融合改制工艺、伪装性及在剧情中生效的实际感官/心理/隐蔽效果，不含竖线|",
  "system_effect": "可选字符串：base_is_device=true 时必须原样保留 base_item.system_effect；preserve_wardrobe=true 时仅可留空或用 aura:状态名:L1或L2:效果说明；否则三选一或留空：① 长期随身/赠予常置物件用 aura:状态名:L1或L2:效果说明（永久常驻、无回合数）；② 房间常驻扩香摆件用 deploy_device:aroma；③ 消耗品或可反复主动启用的器物用 buff:状态名:回合数:L1/L2/L3:domain:scope:效果说明（状态名2~12字，回合数1~4，效果说明4~55字，均不含冒号:与竖线|；合法 domain:scope 仅限 sensual:actor / sensual:zone / medical:actor / stealth:zone / stealth:actor / stealth:host / mental:actor / mental:host / proxy:host）。若任一原料自带 buff:/aura:，应合理继承或演化，切勿无故丢失",
  "usage_mode": "base_is_device=true 或 system_effect=deploy_device:aroma 时为 deployable_device；preserve_wardrobe=true 时必须为 gift；否则从 gift / consumable_target / reusable_tool 中择最契合者",
  "giftable": "布尔值：usage_mode 为 gift 时必须为 true；deployable_device 时必须为 false",
  "category": "从 sensual / covert / daily 中择一",
  "grade": "从 constraints.min_grade 到 constraints.max_grade 之间择一（T1/T2/T3/T4）",
  "preferred_by": "数组，仅可包含 沈知韫 / 徐念薇 / 苏婉青 中最契合该道具表象或气质者（可为空数组）",
  "remark": "8~36字精炼融合手记，点明本次改制的协同亮点",
  "wardrobe": "仅当 constraints.preserve_wardrobe=true 时填写，完整 8 槽衣饰元数据对象（slot/occupies/layer/boldness/concealable/linked_zone/traits/sensory_tags/public_ok/wear_prompt_hint）"
}

【品级与效果强度上限】
- T1（初阶）：buff 最多 2 回合/最高 L1；aura 最高 L1（轻度感官/氛围/破冰辅助）
- T2（进阶）：buff 最多 3 回合/最高 L2；aura 最高 L1（中度微醺/暗料渗透/心防松动）
- T3（稀缺）：buff 最多 4 回合/最高 L3；aura 最高 L2（强效感官催化/常置暗涌/高阶暗查伪装）
- T4（终局）：buff 最多 4 回合/最高 L3；aura 最高 L2（终局级规则奇物与复合暗料）
"""

_FUSION_GRADE_MAX_TURNS = {'T1': 2, 'T2': 3, 'T3': 4, 'T4': 4}
_FUSION_GRADE_MAX_LEVEL = {'T1': 1, 'T2': 2, 'T3': 3, 'T4': 3}
_FUSION_GRADE_MAX_AURA = {'T1': 1, 'T2': 1, 'T3': 2, 'T4': 2}
_FUSION_RANK_TO_GRADE = {1: 'T1', 2: 'T2', 3: 'T3', 4: 'T4'}
_BUFF_MODIFIER_MIN_GRADE = {
    'sensory_lock': 'T4',
    'mist_rewind': 'T4',
    'aphrodisiac_potent': 'T3',
    'remote_vibe': 'T3',
    'restraint': 'T3',
    'blindfold': 'T2',
    'wine': 'T2',
    'micro_tease': 'T1',
}
_CONSUMABLE_ONLY_MODIFIERS = frozenset({'aphrodisiac_potent', 'mist_rewind', 'wine'})


def _extract_fusion_json(raw_text):
    if isinstance(raw_text, dict):
        return raw_text
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise rr.RoundError('模型返回为空')
    cleaned = re.sub(r'<think(?:ing)?>[\s\S]*?</think(?:ing)?>', '', raw_text, flags=re.I).strip()
    candidates = []
    for fm in re.finditer(r'```(?:json)?\s*([\s\S]*?)```', cleaned, flags=re.I):
        if fm.group(1).strip():
            candidates.append(fm.group(1).strip())
    candidates.append(cleaned)
    first_brace = cleaned.find('{')
    last_brace = cleaned.rfind('}')
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(cleaned[first_brace:last_brace + 1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            continue
    raise rr.RoundError('模型未返回合法 JSON 对象')


def _validate_ai_fusion_result(
    raw_text,
    *,
    base_it,
    mat_it,
    base_is_dev,
    base_eff,
    min_rank,
    max_rank,
    raw_custom='',
):
    """Strictly validate and clamp AI-synthesized fused item output within engine caps."""
    obj = _extract_fusion_json(raw_text)
    ai_name = _clean_single_line(obj.get('name') or '').replace('|', '').strip()
    fused_name = raw_custom or ai_name[:20]
    if len(fused_name) < 2 or len(fused_name) > 20 or '|' in fused_name:
        raise rr.RoundError('融合产物名称无效（须为 2～20 字单行文本且不含竖线）')
    fused_desc = _clean_single_line(obj.get('desc') or '').replace('|', '').strip()[:180]
    if len(fused_desc) < 10:
        raise rr.RoundError('融合产物描述过短或缺失')
    remark = _clean_single_line(obj.get('remark') or '').replace('|', '').strip()[:60]
    raw_eff = _clean_single_line(obj.get('system_effect') or '')

    forbidden_scan_text = f'{_strip_negated_clauses(f"{fused_name} {fused_desc} {remark}")} {raw_eff}'
    if SHOP_FORBIDDEN_DURATION_RE.search(forbidden_scan_text) or SHOP_FORBIDDEN_DYN_RE.search(forbidden_scan_text):
        raise rr.RoundError('融合方案触碰数值修改器或篡改时效禁区（严禁直接增减面板数值或延长/冻结时效）')

    ai_grade = str(obj.get('grade') or '').strip().upper()
    ai_rank = SHOP_GRADE_ORDER.get(ai_grade, min_rank)
    clamped_rank = max(min_rank, min(max_rank, ai_rank))
    merged_grade = _FUSION_RANK_TO_GRADE[clamped_rank]

    inherited_wd = (
        save_store.normalize_wardrobe_meta(base_it.get('wardrobe'))
        or save_store.normalize_wardrobe_meta(mat_it.get('wardrobe'))
    )
    preserve_wardrobe = bool(inherited_wd and not base_is_dev)
    fused_wd = None
    if preserve_wardrobe:
        cand_wd = save_store.normalize_wardrobe_meta(obj.get('wardrobe'))
        if cand_wd:
            if not cand_wd.get('sensory_tags') and inherited_wd.get('sensory_tags'):
                cand_wd['sensory_tags'] = list(inherited_wd['sensory_tags'])[:4]
            if not cand_wd.get('wear_prompt_hint') and inherited_wd.get('wear_prompt_hint'):
                cand_wd['wear_prompt_hint'] = str(inherited_wd['wear_prompt_hint'])[:80]
            fused_wd = cand_wd
        else:
            fused_wd = copy.deepcopy(inherited_wd)
        # Ensure fused wardrobe boldness respects grade ceiling (never escalate beyond max_rank)
        wd_req_rank = SHOP_GRADE_ORDER.get(_wardrobe_min_grade(fused_wd), 1)
        if wd_req_rank > max_rank:
            fused_wd = copy.deepcopy(inherited_wd)
            wd_req_rank = SHOP_GRADE_ORDER.get(_wardrobe_min_grade(fused_wd), 1)
        if wd_req_rank > clamped_rank:
            clamped_rank = min(max_rank, wd_req_rank)
            merged_grade = _FUSION_RANK_TO_GRADE[clamped_rank]

    if base_is_dev:
        merged_eff = base_eff
        merged_mode = 'deployable_device'
        merged_giftable = False
    else:
        if raw_eff.startswith('host_stamina:') or save_store.is_host_law_effect(raw_eff):
            raise rr.RoundError('融合道具禁止生成宿主体力恢复或宿主体能法则效果')
        if raw_eff.startswith('deploy_device:') and raw_eff != 'deploy_device:aroma':
            raise rr.RoundError('非场景监控底座禁止融合生成监控/拾音装置效果（仅允许扩香摆件 deploy_device:aroma）')
        if preserve_wardrobe and raw_eff and not raw_eff.startswith('aura:'):
            raise rr.RoundError('可穿戴衣饰融合产物仅允许留空或使用 aura: 穿戴光环，不可附带 buff 或场景装置效果')
        merged_eff = ''
        if raw_eff == 'deploy_device:aroma':
            merged_eff = 'deploy_device:aroma'
            merged_mode = 'deployable_device'
            merged_giftable = False
        else:
            if raw_eff:
                if raw_eff.startswith('aura:'):
                    parsed_a = _parse_aura_effect(raw_eff)
                    if not parsed_a:
                        raise rr.RoundError('融合生成的 aura 格式无效，须为 aura:状态名:L1|L2:效果说明')
                    aname, alevel, adesc = parsed_a
                    aname = aname.replace(':', '').replace('|', '').strip()[:12]
                    adesc = adesc.replace(':', '').replace('|', '').strip()[:55]
                    if len(aname) < 2 or len(adesc) < 4:
                        raise rr.RoundError('融合常驻光环名称（2~12字）或效果说明（4~55字）过短')
                    max_aura_lv = _FUSION_GRADE_MAX_AURA[merged_grade]
                    cur_alv = 2 if alevel == 'L2' else 1
                    eff_alv = 'L2' if min(max_aura_lv, cur_alv) >= 2 else 'L1'
                    merged_eff = f'aura:{aname}:{eff_alv}:{adesc}'
                else:
                    fusion_cat_hint = str(obj.get('category') or mat_it.get('category') or base_it.get('category') or '').strip()
                    parsed_b = parse_buff_effect_v3(
                        raw_eff,
                        item_category=fusion_cat_hint,
                        item_blob=f"{fused_name} {fused_desc} {base_it.get('name','')} {mat_it.get('name','')}",
                    )
                    if not parsed_b or parsed_b['effect_id'] in ('inactive','physiology'):
                        raise rr.RoundError('融合生成的 system_effect 格式无效，须为 buff:状态名:回合数:L1|L2|L3:domain:scope:效果说明 或 aura:状态名:L1|L2:效果说明')
                    bname = parsed_b['name'].replace(':', '').replace('|', '').strip()[:12]
                    bdesc = parsed_b['desc'].replace(':', '').replace('|', '').strip()[:55]
                    if len(bname) < 2 or len(bdesc) < 4:
                        raise rr.RoundError('融合 Buff 名称（2~12字）或效果说明（4~55字）过短')
                    max_turns = _FUSION_GRADE_MAX_TURNS[merged_grade]
                    max_lv = _FUSION_GRADE_MAX_LEVEL[merged_grade]
                    lv_map = {'L1': 1, 'L2': 2, 'L3': 3}
                    lv_inv = {1: 'L1', 2: 'L2', 3: 'L3'}
                    cur_lv = lv_map.get(parsed_b['tier'], 1)
                    eff_turns = max(1, min(max_turns, parsed_b['turns']))
                    eff_lv = lv_inv[max(1, min(max_lv, cur_lv))]
                    merged_eff = f"buff:{bname}:{eff_turns}:{eff_lv}:{parsed_b['domain']}:{parsed_b['scope']}:{bdesc}"
                if not VALID_SYSTEM_EFFECT_RE.fullmatch(merged_eff):
                    raise rr.RoundError('融合生成的 system_effect 未通过格式校验')

            if preserve_wardrobe:
                merged_mode = 'gift'
                merged_giftable = True
            else:
                raw_mode = str(obj.get('usage_mode') or '').strip()
                if raw_mode not in ('gift', 'consumable_target', 'reusable_tool'):
                    if obj.get('giftable') is True:
                        raw_mode = 'gift'
                    elif merged_eff.startswith('aura:'):
                        raw_mode = 'gift' if bool(base_it.get('giftable', False)) else 'reusable_tool'
                    elif merged_eff.startswith('buff:'):
                        raw_mode = 'gift' if bool(base_it.get('giftable', False)) else 'consumable_target'
                    else:
                        raw_mode = base_it.get('usage_mode') if base_it.get('usage_mode') in ('gift', 'consumable_target', 'reusable_tool') else 'reusable_tool'
                if merged_eff.startswith('aura:') and raw_mode == 'consumable_target':
                    raw_mode = 'reusable_tool'
                _daily_limit_src_ids = {'SHOP-022', 'SHOP-026', 'SHOP-027', 'SHOP-038', 'SHOP-039', 'SHOP-042'}
                _both_consumable = (base_it.get('usage_mode') == 'consumable_target' and mat_it.get('usage_mode') == 'consumable_target')
                _has_daily_limit_src = bool({str(base_it.get('catalog_id') or ''), str(mat_it.get('catalog_id') or '')} & _daily_limit_src_ids)
                _src_mods_fu = {str(base_it.get('buff_modifier') or ''), str(mat_it.get('buff_modifier') or '')}
                _inh_mod_fu, _ = _resolve_inherited_fusion_modifier(base_it, merged_eff)
                if _inh_mod_fu:
                    _src_mods_fu.add(_inh_mod_fu)
                _has_consumable_only_mod = bool(_src_mods_fu & _CONSUMABLE_ONLY_MODIFIERS)
                if merged_eff.startswith('buff:') and raw_mode == 'reusable_tool' and (_both_consumable or _has_daily_limit_src or _has_consumable_only_mod):
                    raw_mode = 'consumable_target'
                merged_mode = raw_mode
                if merged_mode == 'gift':
                    merged_giftable = True
                elif merged_mode == 'consumable_target':
                    merged_giftable = False
                else:
                    merged_giftable = bool(obj.get('giftable')) if type(obj.get('giftable')) is bool else False

    raw_cat = str(obj.get('category') or '').strip()
    if preserve_wardrobe:
        raw_cat = 'daily' if (fused_wd and int(fused_wd.get('boldness') or 2) <= 1 and not merged_eff) else 'sensual'
    elif raw_cat not in ('sensual', 'covert', 'daily'):
        raw_cat = 'covert' if base_is_dev else (mat_it.get('category') or base_it.get('category') or ('sensual' if merged_eff.startswith(('buff:', 'aura:')) else 'daily'))
    if raw_cat not in ('sensual', 'covert', 'daily'):
        raw_cat = 'daily'

    raw_pref = obj.get('preferred_by')
    if isinstance(raw_pref, str):
        pref_candidates = [x.strip() for x in re.split(r'[、,，/\s]+', raw_pref) if x.strip()]
    elif isinstance(raw_pref, list):
        pref_candidates = [str(x).strip() for x in raw_pref if str(x).strip()]
    else:
        pref_candidates = list(base_it.get('preferred_by') or []) + list(mat_it.get('preferred_by') or [])
    merged_pref = list(dict.fromkeys(p for p in pref_candidates if p in save_store.HEROINES))

    out_spec = {
        'name': fused_name,
        'desc': fused_desc,
        'system_effect': merged_eff,
        'usage_mode': merged_mode,
        'giftable': merged_giftable,
        'category': raw_cat,
        'grade': merged_grade,
        'preferred_by': merged_pref,
        'remark': remark,
    }
    if fused_wd:
        out_spec['wardrobe'] = fused_wd
    return out_spec


def _item_brief_for_fusion(it):
    brief = {
        'name': it.get('name', ''),
        'grade': it.get('grade', '') or 'T1',
        'category': it.get('category', '') or 'daily',
        'usage_mode': it.get('usage_mode', ''),
        'giftable': bool(it.get('giftable', False)),
        'desc': it.get('desc', ''),
        'system_effect': it.get('system_effect', ''),
        'preferred_by': list(it.get('preferred_by') or []),
    }
    if isinstance(it.get('wardrobe'), dict):
        brief['wardrobe'] = copy.deepcopy(it['wardrobe'])
    return brief


def combine_items(service, body):
    """Seamless AI-powered zero-stamina 2PC WAL backpack fusion (fail-closed: never consumes materials on LLM error)."""
    # Phase 1: Quick locked pre-validation & idempotency check (release lock before slow LLM call!)
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'base_item_id', 'material_item_id'},
            '道具融合',
            optional_keys=('custom_name', 'fusion_hint', 'fusion_model_target'),
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        base_id = str(body.get('base_item_id') or '').strip()
        mat_id = str(body.get('material_item_id') or '').strip()
        if not re.fullmatch(r'ITEM-\d+', base_id) or not re.fullmatch(r'ITEM-\d+', mat_id):
            raise rr.RoundError('待融合道具编号无效')
        if base_id == mat_id:
            raise rr.RoundError('请选择两件不同的道具进行融合')
        raw_custom = _clean_single_line(body.get('custom_name') or '')
        if raw_custom and (len(raw_custom) > 20 or '|' in raw_custom):
            raise rr.RoundError('融合命名须为 1～20 字单行文本且不含竖线')
        fusion_hint = _clean_single_line(body.get('fusion_hint') or '')
        if len(fusion_hint) > 80:
            raise rr.RoundError('融合方向提示须在 80 字以内')
        fusion_target = str(body.get('fusion_model_target') or '').strip().lower()
        if fusion_target and fusion_target not in ('secondary', 'primary'):
            raise rr.RoundError('融合模型目标仅支持 secondary（副模型）或 primary（主模型）')

        files = guard['files']
        stage_check = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage_check / name, raw)
            st_check, _, _ = save_store.load_bundle(stage_check)
            active_check = st_check['items']['active']
            base_raw = next((it for it in active_check if it.get('id') == base_id), None)
            mat_raw = next((it for it in active_check if it.get('id') == mat_id), None)
            if base_raw is None or mat_raw is None:
                raise rr.RoundError('待融合道具已不存在或不在仓库中')
            base_snap = save_store.normalize_item_dict(base_raw)
            mat_snap = save_store.normalize_item_dict(mat_raw)
        finally:
            shutil.rmtree(stage_check, ignore_errors=True)

        for label, it in (('主道具', base_snap), ('辅道具', mat_snap)):
            if it.get('status') != '仓库中' or int(it.get('quantity', 0)) < 1:
                raise rr.RoundError(f'{label}当前不可用于融合')
        base_eff = str(base_snap.get('system_effect') or '').strip()
        mat_eff = str(mat_snap.get('system_effect') or '').strip()
        if base_eff.startswith('host_stamina:') or mat_eff.startswith('host_stamina:'):
            raise rr.RoundError('宿主体力恢复剂不支持与其他道具融合，请直接使用恢复体力')
        if save_store.is_host_law_effect(base_eff) or save_store.is_host_law_effect(mat_eff):
            raise rr.RoundError('宿主体能法则奇物为随身常驻规则造物，不支持融合改制，随身持有即可永久生效')
        base_is_dev = (base_snap.get('usage_mode') == 'deployable_device' or base_eff.startswith('deploy_device:'))
        mat_is_dev = (mat_snap.get('usage_mode') == 'deployable_device' or mat_eff.startswith('deploy_device:'))
        if mat_is_dev and not base_is_dev:
            raise rr.RoundError('不可将隐蔽监控/录音等场景装置融合进随身礼物，请直接通过装置部署入口安装')
        if base_is_dev and mat_is_dev:
            raise rr.RoundError('两件场景装置不可互相融合')
        preserve_wardrobe_flag = bool(
            (not base_is_dev)
            and (
                save_store.normalize_wardrobe_meta(base_snap.get('wardrobe'))
                or save_store.normalize_wardrobe_meta(mat_snap.get('wardrobe'))
            )
        )

        # Read unlocked shop grade & currency balances inside Phase 1 lock (prevents Turn-1 free T4 escalation!)
        host_p_f1 = (st_check.get('panels') or {}).get('系统宿主') or {}
        host_biz_f1 = int(host_p_f1.get('商业嗅觉', 0) or 0)
        host_charm_f1 = int(host_p_f1.get('魅力', 70) or 70)
        host_pts_f1 = int(host_p_f1.get('积分', 0) or 0)
        host_exp_f1 = int(host_p_f1.get('经验值', 0) or 0)
        max_dep_f1 = max(
            (int(((st_check.get('panels') or {}).get(h) or {}).get('堕落', 0) or 0) for h in save_store.HEROINES),
            default=0,
        )
        unlocked_grade_f1 = host_unlocked_shop_grade(host_biz_f1, max_dep_f1, host_charm_f1)
        unlocked_rank_f1 = SHOP_GRADE_ORDER.get(unlocked_grade_f1, 1)

    # Compute grade window: at least max(input grades), NEVER exceed unlocked_rank unless inputs already exceed it
    g_b = SHOP_GRADE_ORDER.get(str(base_snap.get('grade') or '').upper(), 1)
    g_m = SHOP_GRADE_ORDER.get(str(mat_snap.get('grade') or '').upper(), 1)
    min_rank = max(1, g_b, g_m)
    unlocked_cap_rank = max(min_rank, unlocked_rank_f1)
    max_rank = min(4, unlocked_cap_rank, min_rank + 1)
    min_fee_pts, min_fee_exp = fusion_fee_for_grade(_FUSION_RANK_TO_GRADE[min_rank])
    if host_pts_f1 < min_fee_pts or host_exp_f1 < min_fee_exp:
        raise rr.RoundError(
            f"融合淬炼费用不足（{_FUSION_RANK_TO_GRADE[min_rank]} 阶需 {min_fee_pts} 积分 / {min_fee_exp} 经验，当前 {host_pts_f1} 分 / {host_exp_f1} 经，未消耗材料）"
        )
    # Clamp max_rank to what the host can actually afford so LLM does not produce an unaffordable jump
    affordable_max_rank = min_rank
    for rk in range(min_rank, max_rank + 1):
        fp_rk, fe_rk = fusion_fee_for_grade(_FUSION_RANK_TO_GRADE[rk])
        if host_pts_f1 >= fp_rk and host_exp_f1 >= fe_rk:
            affordable_max_rank = rk
    max_rank = affordable_max_rank

    # Phase 2: Unlocked seamless AI fusion call (secondary default or primary; fail-closed, retry once on schema error)
    fused_spec = None
    llm_meta = {}
    last_val_err = ''
    for attempt in (1, 2):
        user_payload = {
            'base_item': _item_brief_for_fusion(base_snap),
            'material_item': _item_brief_for_fusion(mat_snap),
            'constraints': {
                'base_is_device': base_is_dev,
                'preserve_wardrobe': preserve_wardrobe_flag,
                'min_grade': _FUSION_RANK_TO_GRADE[min_rank],
                'max_grade': _FUSION_RANK_TO_GRADE[max_rank],
                'custom_name': raw_custom,
                'fusion_hint': fusion_hint,
            },
        }
        if last_val_err:
            user_payload['previous_error'] = last_val_err
            user_payload['retry_attempt'] = attempt
        llm_res = service.call_fusion_llm(
            _FUSION_SYSTEM_PROMPT,
            json.dumps(user_payload, ensure_ascii=False),
            target=fusion_target or None,
            attempt=attempt,
        )
        llm_meta = llm_res if isinstance(llm_res, dict) else {}
        try:
            fused_spec = _validate_ai_fusion_result(
                llm_meta.get('text') or '',
                base_it=base_snap,
                mat_it=mat_snap,
                base_is_dev=base_is_dev,
                base_eff=base_eff,
                min_rank=min_rank,
                max_rank=max_rank,
                raw_custom=raw_custom,
            )
            break
        except rr.RoundError as exc:
            last_val_err = str(exc)
            if attempt >= 2:
                raise rr.RoundError(f'模型融合产物未通过规则校验：{last_val_err}（未消耗材料）') from exc

    assert fused_spec is not None

    # Phase 3: Quick locked 2PC WAL commit (re-verifies revision/epoch & inventory before consuming materials)
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'base_item_id', 'material_item_id'},
            '道具融合',
            optional_keys=('custom_name', 'fusion_hint', 'fusion_model_target'),
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            active = st_obj['items']['active']
            base_idx = next((i for i, it in enumerate(active) if it.get('id') == base_id), None)
            mat_idx = next((i for i, it in enumerate(active) if it.get('id') == mat_id), None)
            if base_idx is None or mat_idx is None:
                raise rr.RoundError('待融合道具已变动或不在仓库中，本次未消耗材料')
            base_it = save_store.normalize_item_dict(active[base_idx])
            mat_it = save_store.normalize_item_dict(active[mat_idx])
            for label, it in (('主道具', base_it), ('辅道具', mat_it)):
                if it.get('status') != '仓库中' or int(it.get('quantity', 0)) < 1:
                    raise rr.RoundError(f'{label}当前不可用于融合，本次未消耗材料')

            fused_name = fused_spec['name']
            fused_desc = fused_spec['desc']
            merged_eff = fused_spec['system_effect']
            merged_mode = fused_spec['usage_mode']
            merged_giftable = fused_spec['giftable']
            merged_cat = fused_spec['category']
            merged_grade = fused_spec['grade']
            merged_pref = fused_spec['preferred_by']
            ai_remark = fused_spec['remark']

            # Re-verify unlocked grade ceiling & deduct tiered fusion tempering fee atomically inside WAL lock
            host_p_f3 = st_obj.setdefault('panels', {}).setdefault('系统宿主', {})
            host_biz_f3 = int(host_p_f3.get('商业嗅觉', 0) or 0)
            host_charm_f3 = int(host_p_f3.get('魅力', 70) or 70)
            max_dep_f3 = max(
                (int(((st_obj.get('panels') or {}).get(h) or {}).get('堕落', 0) or 0) for h in save_store.HEROINES),
                default=0,
            )
            unlocked_rank_f3 = SHOP_GRADE_ORDER.get(host_unlocked_shop_grade(host_biz_f3, max_dep_f3, host_charm_f3), 1)
            merged_rank_f3 = SHOP_GRADE_ORDER.get(merged_grade, 1)
            if merged_rank_f3 > max(min_rank, unlocked_rank_f3):
                raise rr.RoundError(f'当前商城品级尚未解锁 {merged_grade} 阶融合（未消耗材料）')
            fee_pts_f3, fee_exp_f3 = fusion_fee_for_grade(merged_grade)
            pts_before_f3 = int(host_p_f3.get('积分', 0) or 0)
            exp_before_f3 = int(host_p_f3.get('经验值', 0) or 0)
            if pts_before_f3 < fee_pts_f3 or exp_before_f3 < fee_exp_f3:
                raise rr.RoundError(
                    f"融合淬炼费用不足（{merged_grade} 阶需 {fee_pts_f3} 积分 / {fee_exp_f3} 经验，当前 {pts_before_f3} 分 / {exp_before_f3} 经，本次未消耗材料）"
                )
            host_p_f3['积分'] = pts_before_f3 - fee_pts_f3
            host_p_f3['经验值'] = exp_before_f3 - fee_exp_f3
            fused_paid_price = fee_pts_f3 + int(base_it.get('paid_price', 0) or 0) + int(mat_it.get('paid_price', 0) or 0)
            fused_paid_price = min(fused_paid_price, int(SHOP_GRADE_META.get(merged_grade, {}).get('max_price', 180)))

            runtime = state(service.root, files) if enabled(service.root) else {'memory_round': 1, 'clock': None}
            memory_round = max(1, int(runtime.get('memory_round') or 1))
            clock_str = _clock_label(runtime)

            # Consume 1 of each source item (higher index first so pop order stays safe)
            for idx_pop in sorted([base_idx, mat_idx], reverse=True):
                src = save_store.normalize_item_dict(active[idx_pop])
                note = f'{clock_str} - 融合成「{fused_name}」消耗1份'
                if int(src.get('quantity', 1)) <= 1:
                    done = copy.deepcopy(active.pop(idx_pop))
                    done['status'] = '已消耗'
                    done['remaining_turns'] = None
                    done['remaining'] = '无'
                    done['usage_record'] = engine._merge_usage(done.get('usage_record'), note)
                    st_obj['items']['history'].insert(0, save_store.normalize_item_dict(done))
                else:
                    src['quantity'] = int(src['quantity']) - 1
                    src['usage_record'] = engine._merge_usage(src.get('usage_record'), note)
                    active[idx_pop] = src

            new_id = engine._alloc_state_item_id(st_obj['items'])
            fused_sources = list(dict.fromkeys(
                (list(base_it.get('fused_from') or [base_it['name']]))
                + (list(mat_it.get('fused_from') or [mat_it['name']]))
            ))[:4]
            remark_line = (
                f"{ai_remark}（{base_it['name']} + {mat_it['name']}）· {clock_str}"
                if ai_remark
                else f"融合改制（{base_it['name']} + {mat_it['name']}）· {clock_str}"
            )
            inherited_mod_f3, inherited_wash_f3 = _resolve_inherited_fusion_modifier(base_it, merged_eff)
            new_item = save_store.normalize_item_dict({
                'id': new_id,
                'name': fused_name,
                'type': '消耗品' if merged_mode == 'consumable_target' else '永久性',
                'category': merged_cat,
                'grade': merged_grade,
                'usage_mode': merged_mode,
                'desc': fused_desc,
                'quantity': 1,
                'obtain_round': str(memory_round),
                'status': '仓库中',
                'location': '随身',
                'target': '未使用',
                'duration': '无',
                'remaining': '无',
                'remaining_turns': None,
                'expire_rule': '无',
                'usage_record': f"{clock_str} - 由「{base_it['name']}」+「{mat_it['name']}」AI融合炼制",
                'remark': remark_line,
                'system_effect': merged_eff,
                'giftable': merged_giftable,
                'preferred_by': merged_pref,
                'fused_from': fused_sources,
                **({'buff_modifier': inherited_mod_f3} if inherited_mod_f3 else {}),
                **({'buff_washable': True} if inherited_wash_f3 else {}),
                **({'paid_price': fused_paid_price} if fused_paid_price > 0 else {}),
                **({'wardrobe': copy.deepcopy(fused_spec['wardrobe'])} if isinstance(fused_spec.get('wardrobe'), dict) else {}),
            })
            active.insert(0, new_item)
            _append_state_echo(
                st_obj, 'item_combined', new_id,
                f"将「{base_it['name']}」与「{mat_it['name']}」融合炼制为「{fused_name}」（{new_id}，-{fee_pts_f3}积分/-{fee_exp_f3}经验）",
            )
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'item_combine',
                'item_id': new_id,
                'item_name': fused_name,
                'item_desc': fused_desc,
                'grade': merged_grade,
                'usage_mode': merged_mode,
                'quantity': 1,
                'preferred_by': merged_pref,
                'location_label': '委托·行囊 → 随身仓库',
                'fused_from': fused_sources,
                'ai_remark': ai_remark,
                'base_item_id': base_id,
                'base_item_name': base_it['name'],
                'material_item_id': mat_id,
                'material_item_name': mat_it['name'],
                'system_effect': merged_eff,
                'giftable': merged_giftable,
                'fee_points': fee_pts_f3,
                'fee_exp': fee_exp_f3,
                'points_before': pts_before_f3,
                'points_after': host_p_f3['积分'],
                'exp_before': exp_before_f3,
                'exp_after': host_p_f3['经验值'],
                **({'wardrobe': copy.deepcopy(fused_spec['wardrobe'])} if isinstance(fused_spec.get('wardrobe'), dict) else {}),
                'fusion_target': str(llm_meta.get('target') or fusion_target or 'secondary'),
                'fusion_model': str(llm_meta.get('model_id') or ''),
                'fusion_protocol': str(llm_meta.get('protocol') or ''),
                'fusion_duration_ms': int(llm_meta.get('duration_ms') or 0),
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)



def rename_item(service, body):
    """Deterministic zero-stamina, zero-LLM 2PC WAL rename of an owned active backpack item (helps tidy legacy long names)."""
    with service.store._locked():
        guard=_guard_deterministic_tx(
            service,body,
            {'request_id','base_revision','save_epoch','item_id','new_name'},
            '重命名道具',
        )
        if guard['replayed']:
            return {'status':'committed','receipt':guard['receipt'],'replayed':True}
        item_id=str(body.get('item_id') or '').strip()
        if not re.fullmatch(r'ITEM-\d+',item_id):
            raise rr.RoundError('道具编号无效')
        new_name=_clean_single_line(body.get('new_name') or '')
        if not new_name or len(new_name)>20 or '|' in new_name:
            raise rr.RoundError('新道具名称须为 1～20 字单行文本且不含竖线')
        files=guard['files']
        stage=Path(tempfile.mkdtemp(prefix='work-',dir=service.store.runtime))
        try:
            for name,raw in files.items():
                if raw is not None:
                    rr._atomic(stage/name,raw)
            st_obj,layers,_=save_store.load_bundle(stage)
            active=st_obj['items']['active']
            idx=next((i for i,it in enumerate(active) if it.get('id')==item_id),None)
            if idx is None:
                raise rr.RoundError('未找到该活跃道具')
            cur_it=save_store.normalize_item_dict(active[idx])
            old_name=cur_it['name']
            cur_it['name']=new_name
            # Also clean any legacy double periods in description when tidying
            if isinstance(cur_it.get('desc'),str):
                cur_it['desc']=re.sub(r'。{2,}','。',cur_it['desc']).strip()
            active[idx]=cur_it
            save_store.save_bundle(stage,st_obj,layers)
            receipt=_publish_deterministic_stage(service,guard,stage,{
                'kind':'item_rename',
                'item_id':item_id,
                'old_name':old_name,
                'new_name':new_name,
            })
            return {'status':'committed','receipt':receipt,'replayed':False}
        finally:
            shutil.rmtree(stage)


def discard_item(service, body):
    """Deterministic zero-stamina, zero-LLM 2PC WAL discard/recycle of an owned active backpack item."""
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'item_id'},
            '清理随身道具',
            optional_keys={'quantity', 'recycle'},
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        item_id = str(body.get('item_id') or '').strip()
        if not re.fullmatch(r'ITEM-\d+', item_id):
            raise rr.RoundError('道具编号无效')
        req_qty = body.get('quantity')
        if req_qty is not None:
            rr._integer(req_qty, 'discard_item.quantity', 1)
        do_recycle = bool(body.get('recycle', False))
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            st_obj, layers, _ = save_store.load_bundle(stage)
            active = st_obj['items']['active']
            idx = next((i for i, it in enumerate(active) if it.get('id') == item_id), None)
            if idx is None:
                raise rr.RoundError('未找到该随身道具')
            cur_it = save_store.normalize_item_dict(active[idx])
            cur_qty = max(1, int(cur_it.get('quantity', 1) or 1))
            drop_qty = cur_qty if req_qty is None else min(cur_qty, max(1, int(req_qty)))
            unit_paid = max(0, int(cur_it.get('paid_price', 0) or 0))
            is_host_law_it = save_store.is_host_law_effect(str(cur_it.get('system_effect') or ''))
            refund_points = 0
            if do_recycle:
                if is_host_law_it or unit_paid <= 0:
                    raise rr.RoundError('该道具为免费/任务或法则常驻物品，无法折价回收积分（可普通清理）')
                refund_points = max(1, int(round(unit_paid * 0.35))) * drop_qty
                refund_points = min(refund_points, max(1, unit_paid * drop_qty - 1)) if unit_paid * drop_qty > 1 else 0
            runtime = state(service.root, files) if enabled(service.root) else {'clock': None}
            clock_str = _clock_label(runtime)
            stamp = (clock_str + ' - ') if clock_str else ''
            act_lbl = f"折价拆解回收×{drop_qty}（+{refund_points}积分）" if refund_points > 0 else (f"主动清理丢弃×{drop_qty}" if drop_qty > 1 else "主动清理丢弃")
            note = f"{stamp}{act_lbl}"
            prev_rec = str(cur_it.get('usage_record') or '').strip()
            merged_rec = f"{prev_rec} / {note}" if (prev_rec and prev_rec != '无') else note
            if drop_qty >= cur_qty:
                removed = copy.deepcopy(active.pop(idx))
                removed['status'] = '已回收' if refund_points > 0 else '已丢弃'
                removed['remaining_turns'] = None
                removed['remaining'] = '无'
                removed['usage_record'] = merged_rec
                st_obj['items'].setdefault('history', []).insert(0, save_store.normalize_item_dict(removed))
                rem_qty = 0
            else:
                cur_it['quantity'] = cur_qty - drop_qty
                cur_it['usage_record'] = merged_rec
                active[idx] = cur_it
                rem_qty = cur_it['quantity']
            points_before_d = int((st_obj.get('panels', {}).get('系统宿主') or {}).get('积分', 0) or 0)
            if refund_points > 0:
                st_obj['panels']['系统宿主']['积分'] = points_before_d + refund_points
            base_max = int(config(service.root)['resource']['maximum']) if enabled(service.root) else 100
            prof_after = save_store.compute_host_stamina_profile(st_obj, base_max=base_max)
            sta_max_after = int(prof_after['stamina_max'])
            cur_sta = int(st_obj['panels']['系统宿主'].get('体力', 0) or 0)
            sta_after = min(sta_max_after, cur_sta)
            st_obj['panels']['系统宿主']['体力'] = sta_after
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'item_discard',
                'item_id': item_id,
                'item_name': cur_it['name'],
                'discarded_qty': drop_qty,
                'remaining_qty': rem_qty,
                'recycled': bool(refund_points > 0),
                'refund_points': refund_points,
                'points_after': int(st_obj['panels']['系统宿主'].get('积分', 0) or 0),
                'stamina_max_after': sta_max_after,
                'stamina_after': sta_after,
            })
            if refund_points > 0:
                clear_shop_undo_record(service)
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)


def abyss_temper(service, body):
    """Deterministic zero-stamina EXP erotic sink via RoundStore 2PC WAL (focus_wager / zone_imprint / refresh_spec)."""
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'mode'},
            '深渊淬炼',
            optional_keys={'target', 'zone'},
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        mode = str(body.get('mode') or '').strip().lower()
        if mode not in ABYSS_TEMPER_COSTS:
            raise rr.RoundError('不支持的深渊淬炼方式（仅支持 focus_wager / zone_imprint / refresh_spec）')
        cost_exp = int(ABYSS_TEMPER_COSTS[mode])
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            st_obj, layers, _ = save_store.load_bundle(stage)
            host_p = st_obj.setdefault('panels', {}).setdefault('系统宿主', {})
            exp_before = int(host_p.get('经验值', 0) or 0)
            if exp_before < cost_exp:
                raise rr.RoundError(f'经验值不足（深渊淬炼需 {cost_exp}，现有 {exp_before}）')
            mech = st_obj.setdefault('mechanics', save_store.default_mechanics())
            temper = save_store.normalize_abyss_temper(mech.get('abyss_temper'))
            cur_day = _current_game_day(service, files, st_obj)
            detail_msg = ''
            target = str(body.get('target') or '').strip()
            zone = str(body.get('zone') or '').strip()
            if mode == 'focus_wager':
                if temper.get('focus_wager_ready'):
                    raise rr.RoundError('已武装「破防心智锚点」，请先在下次高张力天平博弈中消耗后再淬炼')
                temper['focus_wager_ready'] = True
                detail_msg = '武装「破防心智锚点」（下次高张力天平博弈免费 +12% 胜算）'
            elif mode == 'zone_imprint':
                if target not in save_store.HEROINES:
                    raise rr.RoundError('请指定有效的女主对象')
                if zone not in save_store.BODY_ZONES:
                    raise rr.RoundError('请指定有效的敏感部位')
                bd_val = int((((st_obj.get('intimate') or {}).get('body_dev') or {}).get(target) or {}).get(zone, 0) or 0)
                if bd_val < 50:
                    z_lbl = save_store.BODY_ZONE_LABELS.get(zone, zone)
                    raise rr.RoundError(f'{target} 的「{z_lbl}」尚未达到 Lv.2 熟稔敏区（需开发 ≥ 50，当前 {bd_val}）')
                prev_imp = (temper.get('zone_imprint') or {}).get(target)
                if isinstance(prev_imp, dict) and prev_imp.get('zone') == zone and int(prev_imp.get('turns') or 0) >= 3:
                    z_lbl = save_store.BODY_ZONE_LABELS.get(zone, zone)
                    raise rr.RoundError(f'{target} 的「{z_lbl}」已处于满时效余颤烙印状态，无需重复消耗经验重印')
                temper.setdefault('zone_imprint', {})[target] = {'zone': zone, 'turns': 3}
                z_lbl = save_store.BODY_ZONE_LABELS.get(zone, zone)
                detail_msg = f'在 {target} 的「{z_lbl}」烙下 3 回合余颤易感态（触碰湿润+6/高潮+5/瞬羞+6）'
            else:
                spec = mech.setdefault('specializations', {'owned': [], 'equipped': ''})
                owned_specs_at = list(spec.get('owned') or [])
                if not owned_specs_at:
                    raise rr.RoundError('尚未掌握任何横向实战专精，无法重燃专精')
                if not spec.get('equipped') or spec.get('equipped') not in owned_specs_at:
                    raise rr.RoundError('仅可重燃已掌握并装备的横向专精，免费试用不可通过经验复活')
                if not spec.get('locked') and not spec.get('used'):
                    raise rr.RoundError('当前横向专精尚未锁定或使用，可直接切换或启用')
                can_switch_other_at = (len(owned_specs_at) >= 2) or (not bool(spec.get('tried')))
                if not spec.get('used') and not can_switch_other_at:
                    raise rr.RoundError('仅掌握 1 项横向专精且无可切换的试用项、当前专精尚未触发，无需耗费经验重燃')
                if int(temper.get('spec_refreshed_day', 0) or 0) >= cur_day:
                    raise rr.RoundError(f'今日（第 {cur_day} 天）已重燃过本场专精，请待明日刷新')
                spec.pop('locked', None)
                if not spec.get('trial'):
                    spec.pop('used', None)
                temper['spec_refreshed_day'] = cur_day
                detail_msg = '重燃本场横向实战专精（解除锁定并允许重新选配与触发）'
            temper['count'] = int(temper.get('count', 0) or 0) + 1
            mech['abyss_temper'] = temper
            host_p['经验值'] = exp_before - cost_exp
            _append_state_echo(st_obj, 'abyss_temper', f'{mode}@{temper["count"]}', f'深渊淬炼：{detail_msg}（-{cost_exp}经验）')
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'abyss_temper',
                'mode': mode,
                'target': target,
                'zone': zone,
                'detail': detail_msg,
                'cost_exp': cost_exp,
                'exp_before': exp_before,
                'exp_after': host_p['经验值'],
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)


def dispatch_concierge_service(service, body):
    """Deterministic zero-stamina Points erotic sink: Black-Card Private Concierge services (clear_room / trace_cleanup / secret_parcel)."""
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'service_id'},
            '黑卡私享调度',
            optional_keys={'target', 'item_id', 'expected_price'},
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        sid = str(body.get('service_id') or '').strip().lower()
        svc_cfg = CONCIERGE_SERVICES.get(sid)
        if not svc_cfg:
            raise rr.RoundError('不支持的黑卡私享调度服务：' + sid)
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            host_p = st_obj.setdefault('panels', {}).setdefault('系统宿主', {})
            points_before = int(host_p.get('积分', 0) or 0)
            host_biz = int(host_p.get('商业嗅觉', 0) or 0)
            host_charm = int(host_p.get('魅力', 70) or 70)
            charm_disc = float((engine.charm_tier_info(host_charm) or {}).get('shop_discount', 1.0) or 1.0)
            eff_price, _, biz_disc = effective_shop_price(
                svc_cfg['base_price'], 'concierge', charm_disc=charm_disc, host_biz=host_biz,
            )
            if body.get('expected_price') is not None:
                exp_p = body['expected_price']
                if type(exp_p) is not int or exp_p < 0:
                    raise rr.RoundError('请重新确认实付积分')
                if exp_p != eff_price:
                    raise rr.ConflictError(f'黑卡调度实付积分已变动（原 {exp_p} → 现 {eff_price}），请刷新后再试')
            if points_before < eff_price:
                raise rr.RoundError(f"当前积分不足（「{svc_cfg['name']}」需 {eff_price}，现有 {points_before}）")
            cur_day = _current_game_day(service, files, st_obj)
            shop_box = st_obj.setdefault('shop', save_store.default_state()['shop'])
            cs = save_store.normalize_concierge_services(shop_box.get('concierge_services'))
            if int(cs.get('day', 0) or 0) != cur_day:
                cs['day'] = cur_day
                cs['used'] = {}
            used_today = int((cs.get('used') or {}).get(sid, 0) or 0)
            if used_today >= int(svc_cfg['daily_limit']):
                raise rr.RoundError(f"「{svc_cfg['name']}」今日已达调度上限（{svc_cfg['daily_limit']}次/日），请待明日刷新")

            target = str(body.get('target') or '').strip()
            item_id = str(body.get('item_id') or '').strip()
            cur_loc = str(((st_obj.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
            detail_msg = ''
            if sid == 'clear_room':
                cs['active_clear_room'] = {'day': cur_day, 'location': cur_loc, 'turns': 3}
                detail_msg = f'已在「{cur_loc}」安排黑卡清场掩护（持续 3 回合，非目击警惕×0.7、隔墙声响风险-30%）'
            elif sid == 'trace_cleanup':
                if target not in save_store.HEROINES:
                    raise rr.RoundError('请指定需要善后痕印的在场女主')
                t_loc = str(((st_obj.get('presence') or {}).get(target) or {}).get('location') or '')
                if t_loc != cur_loc:
                    raise rr.RoundError(f'{target} 当前不在你所在地点（{cur_loc}），无法当场送达善后礼盒')
                intl = st_obj.setdefault('intimate', save_store.default_intimate())
                traces_map = intl.setdefault('traces', {h: [] for h in save_store.HEROINES})
                before_n = len(traces_map.get(target) or [])
                kept_tr = [tr for tr in (traces_map.get(target) or []) if isinstance(tr, dict) and tr.get('permanent')]
                att_t = intl.setdefault('attire', {}).setdefault(target, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
                cleared_n = max(0, before_n - len(kept_tr))
                if cleared_n == 0 and str(att_t.get('state') or 'neat') == 'neat':
                    raise rr.RoundError(f'{target} 当前衣冠端庄且无待清理的可见痕印，无需消耗积分善后')
                traces_map[target] = kept_tr
                att_t['state'] = 'neat'
                save_store.sync_attire_and_wardrobe(st_obj, target, direction='from_attire', explicit_restore=True)
                detail_msg = f'已为 {target} 送达黑卡遮瑕与替换礼盒，清理 {cleared_n} 处可见痕印并恢复衣冠端庄'
            else:
                if target not in save_store.HEROINES:
                    raise rr.RoundError('请指定接收私密包裹的女主')
                if not item_id:
                    raise rr.RoundError('请从她的私人衣橱中指定要暗递预约试穿的衣饰')
                wd_it = engine.find_wardrobe_owned_item(st_obj, target, item_id)
                if not wd_it:
                    raise rr.RoundError(f'{target} 的私人衣橱中未找到指定衣饰（{item_id}）')
                wd_box = engine._get_heroine_wardrobe_box(st_obj, target)
                if wd_it['id'] in set((wd_box.get('equipped') or {}).values()):
                    raise rr.RoundError(f"{target} 当前已穿着「{wd_it['name']}」，无需重复暗递预约")
                if (cs.get('pending_parcel') or {}).get(target):
                    raise rr.RoundError(f"{target} 处已有待送达的黑卡私密包裹，请见面或换装后再安排")
                intl_p = st_obj.setdefault('intimate', save_store.default_intimate())
                daily_map_p = intl_p.setdefault('daily_outfit', save_store.default_daily_outfit())
                d_entry_p = daily_map_p.setdefault(target, save_store.default_daily_outfit()[target])
                runtime_p = state(service.root, files) if enabled(service.root) else {'memory_round': 1}
                d_entry_p['pending_wear'] = {
                    'item_id': wd_it['id'],
                    'item_name': wd_it['name'],
                    'context': 'next_change',
                    'proposed_day': max(1, int(cur_day or 1)),
                    'proposed_round': max(1, int(runtime_p.get('memory_round') or 1)),
                    'source': 'concierge',
                    'note': '黑卡丝绒礼盒暗递预约（下次换装优先考虑）',
                }
                cs.setdefault('pending_parcel', {})[target] = {
                    'item_id': wd_it['id'],
                    'item_name': str(wd_it.get('name') or '定制衣饰')[:32],
                    'day': cur_day,
                }
                detail_msg = f"已暗递黑卡丝绒礼盒至 {target} 处，预约下次换装穿戴「{wd_it['name']}」"

            cs['used'][sid] = used_today + 1
            shop_box['concierge_services'] = cs
            host_p['积分'] = points_before - eff_price
            _append_state_echo(st_obj, 'concierge_service', f'{sid}@day-{cur_day}', f"黑卡私享调度：{detail_msg}（-{eff_price}积分）")
            if isinstance(layers, dict) and isinstance(layers.get('anchors'), list):
                layers = save_store.record_memory_turn(
                    layers,
                    fact='',
                    anchor_ops=[{
                        'op': 'add', 'kind': 'clue', 'importance': 3, 'private_host': True,
                        'topic_key': f'concierge.{sid}.day{cur_day}',
                        'text': f'黑卡调度（{svc_cfg["name"]}）：{detail_msg}'[:100],
                        'known_by': ['徐志北'], 'entities': ['徐志北', *([target] if target in save_store.HEROINES else [])],
                        'keywords': [svc_cfg['name'][:8], *([target] if target in save_store.HEROINES else [cur_loc[:6]])],
                    }],
                    day=cur_day,
                    location=cur_loc,
                    known_by=['徐志北'],
                    entities=['徐志北'],
                )
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'concierge_service',
                'service_id': sid,
                'service_name': svc_cfg['name'],
                'target': target,
                'item_id': item_id,
                'detail': detail_msg,
                'price': eff_price,
                'base_price': svc_cfg['base_price'],
                'charm_discount': charm_disc,
                'biz_discount': biz_disc,
                'points_before': points_before,
                'points_after': host_p['积分'],
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)



def manage_keepsake(service, body):
    """Deterministic zero-stamina, zero-LLM 2PC WAL keepsake management: discard / seal / unseal."""
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'keepsake_id', 'action'},
            '管理私密珍藏',
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        ks_id = str(body.get('keepsake_id') or '').strip()
        if not re.fullmatch(r'KS-\d+', ks_id):
            raise rr.RoundError('私密珍藏编号无效')
        act = str(body.get('action') or '').strip().lower()
        if act not in ('discard', 'seal', 'unseal'):
            raise rr.RoundError('不支持的珍藏管理方式（仅支持 discard / seal / unseal）')
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            intl = st_obj.setdefault('intimate', save_store.default_intimate())
            ks_list = intl.setdefault('keepsakes', [])
            idx = next((i for i, it in enumerate(ks_list) if isinstance(it, dict) and it.get('id') == ks_id), None)
            if idx is None:
                raise rr.RoundError('该私密珍藏不存在或已处理')
            ks = copy.deepcopy(ks_list[idx])
            if act == 'discard':
                ks_list.pop(idx)
                sealed_after = False
            elif act == 'seal':
                ks['sealed'] = True
                ks_list[idx] = ks
                sealed_after = True
            else:
                active_ks_now = sum(1 for item in ks_list if isinstance(item, dict) and not item.get('sealed'))
                if ks.get('sealed') and active_ks_now >= save_store.KEEPSAKE_ACTIVE_LIMIT:
                    raise rr.RoundError(f'活跃珍藏盒已满 {save_store.KEEPSAKE_ACTIVE_LIMIT} 件，请先封存或清理后再解封')
                ks['sealed'] = False
                ks_list[idx] = ks
                sealed_after = False
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'keepsake_manage',
                'action': act,
                'keepsake_id': ks_id,
                'owner': str(ks.get('owner') or ''),
                'name': str(ks.get('name') or ''),
                'sealed': sealed_after,
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)



def upgrade_passive_skill(service,body):
    """Deterministic zero-stamina, zero-LLM passive Lv.0->Lv.4 EXP unlock for one heroine."""
    with service.store._locked():
        guard=_guard_deterministic_tx(service,body,{'request_id','base_revision','save_epoch','target'},'定向被动解锁')
        if guard['replayed']:
            return {'status':'committed','receipt':guard['receipt'],'replayed':True}
        target=body['target']
        if target not in PASSIVE_TARGETS:
            raise rr.RoundError('定向被动目标非法：'+str(target))
        files=guard['files']
        stage=Path(tempfile.mkdtemp(prefix='work-',dir=service.store.runtime))
        try:
            for name,raw in files.items():
                if raw is not None:
                    rr._atomic(stage/name,raw)
            engine=rr._engine(service.root,stage)
            memory_path=stage/rr.FILES[0]
            memory=memory_path.read_text(encoding='utf-8')
            st_up,ly_up,_=save_store.load_bundle(stage)
            cur_lv=int(((st_up.get('panels') or {}).get(target) or {}).get('被动', read_passive_level(memory,target)) or 0)
            levels=passive_levels(service.root)
            if cur_lv>=len(levels)-1:
                raise rr.RoundError(f'{target} 定向被动已达最高级 Lv.{cur_lv}')
            next_info=levels[cur_lv+1]
            cost_exp=next_info['cost']
            host_up_p=(st_up.get('panels') or {}).get('系统宿主') or {}
            exp_before=host_up_p.get('经验值') if '经验值' in host_up_p else engine._read_attr_value(memory,'系统宿主','经验值')
            if exp_before is None:
                raise rr.RoundError('正式存档缺少宿主经验值字段')
            exp_before=int(exp_before)
            if exp_before<cost_exp:
                raise rr.RoundError(f"当前经验值不足（解锁 {next_info['tag']} {next_info['name']} 需 {cost_exp}，现有 {exp_before}）")
            exp_after=exp_before-cost_exp
            host_patch={'经验值':exp_after}
            charm_gain=0
            target_patch={'被动':next_info['tag']}
            shame_clamped=None
            _patch_state_panels(st_up,{'系统宿主':host_patch,target:target_patch})
            if next_info['level'] >= 4:
                turn_up = max(1, int(((st_up.get('runtime') or {}).get('action_index')) or 1))
                record_achievement(st_up, 'abyss_mastery', target, 'lv4', turn_up, lv4_unlocked=True)
            _append_state_echo(
                st_up,'passive_upgraded',f"{target}@{next_info['tag']}",
                f"对{target}解锁「{next_info['name']}」（{next_info['tag']}，-{cost_exp}经验）",
            )
            save_store.save_bundle(stage,st_up,ly_up)
            receipt=_publish_deterministic_stage(service,guard,stage,{
                'kind':'passive_upgrade',
                'target':target,
                'level_before':f'Lv.{cur_lv}',
                'level_after':next_info['tag'],
                'skill_name':next_info['name'],
                'cost_exp':cost_exp,
                'exp_before':exp_before,
                'exp_after':exp_after,
                'charm_gain':charm_gain,
                'shame_clamped':shame_clamped,
            })
            return {'status':'committed','receipt':receipt,'replayed':False}
        finally:
            shutil.rmtree(stage)


def unlock_host_skill(service,body):
    """Deterministic zero-stamina, zero-LLM global host skill EXP unlock via RoundStore WAL."""
    with service.store._locked():
        guard=_guard_deterministic_tx(service,body,{'request_id','base_revision','save_epoch','skill_id'},'宿主专长解锁')
        if guard['replayed']:
            return {'status':'committed','receipt':guard['receipt'],'replayed':True}
        raw_skill_id=str(body['skill_id'] or '').strip()
        skill_id={'biz_radar':'biz_mastery','biz_leverage_plus':'biz_mastery'}.get(raw_skill_id,raw_skill_id)
        skill=next((s for s in HOST_SKILLS if s['id']==skill_id),None)
        if skill is None:
            raise rr.RoundError('未知宿主全局专长：'+raw_skill_id)
        files=guard['files']
        stage=Path(tempfile.mkdtemp(prefix='work-',dir=service.store.runtime))
        try:
            for name,raw in files.items():
                if raw is not None:
                    rr._atomic(stage/name,raw)
            engine=rr._engine(service.root,stage)
            memory_path=stage/rr.FILES[0]
            memory=memory_path.read_text(encoding='utf-8')
            st_cur,ly_cur,_=save_store.load_bundle(service.root,files)
            cur_skills=list((st_cur.get('mechanics') or {}).get('host_skills') or [])
            if skill_id in cur_skills:
                raise rr.RoundError(f"宿主专长「{skill['name']}」已解锁")
            cost_exp=int(skill['cost'])
            host_sk_p=(st_cur.get('panels') or {}).get('系统宿主') or {}
            exp_before=host_sk_p.get('经验值') if '经验值' in host_sk_p else engine._read_attr_value(memory,'系统宿主','经验值')
            if exp_before is None:
                raise rr.RoundError('正式存档缺少宿主经验值字段')
            exp_before=int(exp_before)
            if exp_before<cost_exp:
                raise rr.RoundError(f"当前经验值不足（解锁「{skill['name']}」需 {cost_exp}，现有 {exp_before}）")
            exp_after=exp_before-cost_exp
            charm_gain=0
            st_cur.setdefault('panels',{}).setdefault('系统宿主',{})['经验值']=exp_after
            _append_state_echo(
                st_cur,'host_skill_unlocked',skill_id,
                f"解锁宿主全局专长「{skill['name']}」（-{cost_exp}经验）",
            )
            cur_skills=list((st_cur.get('mechanics') or {}).get('host_skills') or [])
            if skill_id not in cur_skills:
                cur_skills.append(skill_id)
            st_cur.setdefault('mechanics',{})['host_skills']=cur_skills
            save_store.save_bundle(stage,st_cur,ly_cur)
            receipt=_publish_deterministic_stage(service,guard,stage,{
                'kind':'host_skill_unlock',
                'skill_id':skill_id,
                'skill_name':skill['name'],
                'cost_exp':cost_exp,
                'exp_before':exp_before,
                'exp_after':exp_after,
                'charm_gain':charm_gain,
            })
            return {'status':'committed','receipt':receipt,'replayed':False}
        finally:
            shutil.rmtree(stage)


def upgrade_item_budget(service, body):
    """Deterministic zero-stamina, zero-LLM item recovery budget upgrade via RoundStore WAL."""
    with service.store._locked():
        guard = _guard_deterministic_tx(service, body, {'request_id', 'base_revision', 'save_epoch'}, '道具恢复额度扩容')
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            memory = (stage / rr.FILES[0]).read_text(encoding='utf-8')
            st_cur, ly_cur, _ = save_store.load_bundle(service.root, files)
            level = item_budget_level(st_cur)
            nxt = item_budget_next(level)
            if nxt is None:
                raise rr.RoundError(f'道具恢复额度已达上限 {ITEM_BUDGET_CAP}')
            cap_before = item_budget_cap(level)
            cap_after = item_budget_cap(nxt['level'])
            cost = int(nxt['cost'])
            points_before = engine._read_attr_value(memory, '系统宿主', '积分')
            if points_before is None:
                raise rr.RoundError('正式存档缺少宿主积分字段')
            if points_before < cost:
                raise rr.RoundError(f"当前积分不足（扩容需 {cost}，现有 {points_before}）")
            points_after = points_before - cost
            st_cur.setdefault('panels', {}).setdefault('系统宿主', {})['积分'] = points_after
            st_cur.setdefault('mechanics', {})['item_budget_level'] = nxt['level']
            _append_state_echo(
                st_cur, 'item_budget_upgraded', f"Lv.{nxt['level']}",
                f"道具恢复额度上限 {cap_before} → {cap_after}（+{nxt['gain']}，{'免费' if nxt['free'] else str(cost)+'积分'}）",
            )
            save_store.save_bundle(stage, st_cur, ly_cur)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'item_budget_upgrade',
                'level_before': level,
                'level_after': nxt['level'],
                'gain': nxt['gain'],
                'cost_points': cost,
                'free': bool(nxt['free']),
                'points_before': points_before,
                'points_after': points_after,
                'cap_before': cap_before,
                'cap_after': cap_after,
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)


def acquire_intel(service,body):
    """Deterministic zero-stamina acquisition of an unlocked one-time commercial intel item."""
    with service.store._locked():
        guard=_guard_deterministic_tx(service,body,{'request_id','base_revision','save_epoch','intel_id'},'商业情报入库')
        if guard['replayed']:
            return {'status':'committed','receipt':guard['receipt'],'replayed':True}
        intel_id=body['intel_id']
        if not isinstance(intel_id,str) or not re.fullmatch(r'INTEL-\d+',intel_id):
            raise rr.RoundError('商业情报ID无效')
        catalog=load_intel_catalog(service.root,optional=False)
        item=next((x for x in catalog['items'] if x['id']==intel_id),None)
        if item is None:
            raise rr.RoundError('商业情报目录中未找到：'+intel_id)
        files=guard['files']
        stage=Path(tempfile.mkdtemp(prefix='work-',dir=service.store.runtime))
        try:
            for name,raw in files.items():
                if raw is not None:
                    rr._atomic(stage/name,raw)
            engine=rr._engine(service.root,stage)
            memory_path=stage/rr.FILES[0]
            memory=memory_path.read_text(encoding='utf-8')
            istate=parse_intel_block(memory)
            st_ai,ly_ai,_=save_store.load_bundle(stage)
            if intel_id not in st_ai['mechanics']['host_opportunities']['intel']:
                raise rr.RoundError('缺少当面核实的原始材料，暂不能入库')
            if intel_id in istate['held']:
                raise rr.RoundError(f"已持有情报「{item['name']}」")
            if intel_id in istate['consumed']:
                raise rr.RoundError(f"一次性情报「{item['name']}」已消耗作废，不可重复获取")
            biz=engine._read_attr_value(memory,'系统宿主','商业嗅觉')
            biz=0 if biz is None else biz
            if biz<item['min_biz']:
                raise rr.RoundError(f"商业嗅觉不足（需 ≥ {item['min_biz']}，当前 {biz}）")
            if istate['su_ab_contacts']<item['min_su_ab_contacts']:
                raise rr.RoundError(f"与苏婉青的A/B级接触次数不足（需 ≥ {item['min_su_ab_contacts']}，当前 {istate['su_ab_contacts']}）")
            istate['held'].append(intel_id)
            st_ai['intel'].update(istate)
            for _cl_ai in (st_ai.get('mechanics') or {}).get('spycam_clues') or ():
                if isinstance(_cl_ai, dict) and _cl_ai.get('intel_id') == intel_id:
                    _cl_ai['claimed'] = True
            _append_state_echo(
                st_ai,'intel_acquired',intel_id,
                f"整理掌握商业情报「{item['name']}」（一次性筹码）",
            )
            if isinstance(ly_ai, dict) and isinstance(ly_ai.get('anchors'), list):
                cur_day_ai = max(1, int((((st_ai.get('runtime') or {}).get('clock') or {}).get('day')) or 1))
                cur_loc_ai = str(((st_ai.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
                ly_ai = save_store.record_memory_turn(
                    ly_ai,
                    fact='',
                    anchor_ops=[{
                        'op': 'add', 'kind': 'secret', 'importance': 5, 'pinned': True, 'private_host': True,
                        'topic_key': f'intel.held.{intel_id}',
                        'text': f"徐志北暗中掌握商业情报「{item['name']}」({intel_id})，可择机亮牌博弈",
                        'known_by': ['徐志北'], 'entities': ['徐志北'],
                        'keywords': [intel_id, str(item['name'])[:8], '情报'],
                    }],
                    day=cur_day_ai,
                    location=cur_loc_ai,
                    known_by=['徐志北'],
                    entities=['徐志北'],
                )
            save_store.save_bundle(stage,st_ai,ly_ai)
            receipt=_publish_deterministic_stage(service,guard,stage,{
                'kind':'intel_acquire',
                'intel_id':intel_id,
                'intel_name':item['name'],
                'biz':biz,
            })
            return {'status':'committed','receipt':receipt,'replayed':False}
        finally:
            shutil.rmtree(stage)


def toggle_business_leverage(service,body):
    """Deterministic zero-stamina arm/disarm of Business Leverage (requires 商业嗅觉>=60 + held intel)."""
    with service.store._locked():
        guard=_guard_deterministic_tx(service,body,{'request_id','base_revision','save_epoch','action','intel_id'},'商业杠杆切换')
        if guard['replayed']:
            return {'status':'committed','receipt':guard['receipt'],'replayed':True}
        action=body['action'];intel_id=body['intel_id']
        if action not in ('arm','disarm'):
            raise rr.RoundError('商业杠杆操作须为 arm 或 disarm')
        catalog=load_intel_catalog(service.root,optional=False)
        files=guard['files']
        stage=Path(tempfile.mkdtemp(prefix='work-',dir=service.store.runtime))
        try:
            for name,raw in files.items():
                if raw is not None:
                    rr._atomic(stage/name,raw)
            engine=rr._engine(service.root,stage)
            memory_path=stage/rr.FILES[0]
            memory=memory_path.read_text(encoding='utf-8')
            istate=parse_intel_block(memory)
            biz=engine._read_attr_value(memory,'系统宿主','商业嗅觉')
            biz=0 if biz is None else biz
            st_lev,_,_=save_store.load_bundle(service.root,files)
            h_skills_lev=set(((st_lev.get('mechanics') or {}).get('host_skills') or []))
            if action=='arm':
                base_min_biz=int(catalog.get('leverage_min_biz',60))
                min_biz=min(base_min_biz,45) if bool({'biz_mastery','biz_leverage_plus'} & h_skills_lev) else base_min_biz
                if biz<min_biz:
                    raise rr.RoundError(f'启用商业杠杆需要商业嗅觉 ≥ {min_biz}（当前 {biz}）')
                if not isinstance(intel_id,str) or intel_id not in istate['held']:
                    raise rr.RoundError('所选商业情报未持有，无法预备商业杠杆')
                istate['leverage_armed']=intel_id
            else:
                istate['leverage_armed']=''
            st_bl,ly_bl,_=save_store.load_bundle(stage)
            st_bl['intel'].update(istate)
            save_store.save_bundle(stage,st_bl,ly_bl)
            iname=next((it['name'] for it in catalog['items'] if it['id']==istate['leverage_armed']),'')
            receipt=_publish_deterministic_stage(service,guard,stage,{
                'kind':'business_leverage',
                'action':action,
                'leverage_armed':istate['leverage_armed'],
                'intel_name':iname,
            })
            return {'status':'committed','receipt':receipt,'replayed':False}
        finally:
            shutil.rmtree(stage)


def suppress_vigilance_pr(service, body):
    """Deterministic zero-stamina daily capital-PR vigilance suppression unlocked at 商业嗅觉 >= 60 (45 with biz_mastery)."""
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch'},
            '资本公关压制风声',
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        catalog = load_intel_catalog(service.root, optional=True)
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            panels = st_obj.get('panels') or {}
            host_panel = panels.get('系统宿主') or {}
            biz = int(host_panel.get('商业嗅觉', 0) or 0)
            h_skills = set(((st_obj.get('mechanics') or {}).get('host_skills') or []))
            base_min_biz = int((catalog or {}).get('leverage_min_biz', 60))
            min_biz = min(base_min_biz, 45) if bool({'biz_mastery', 'biz_leverage_plus'} & h_skills) else base_min_biz
            if biz < min_biz:
                raise rr.RoundError(f'动用「资本公关 · 压制风声」需要商业嗅觉 ≥ {min_biz}（当前 {biz}）')

            runtime = state(service.root, files) if enabled(service.root) else {'clock': {'day': 1}}
            clock_obj = runtime.get('clock') if isinstance(runtime.get('clock'), dict) else {}
            cur_day = max(1, int(clock_obj.get('day') or ((st_obj.get('runtime') or {}).get('clock') or {}).get('day') or 1))
            intel = st_obj.setdefault('intel', {
                'held': [], 'consumed': [], 'su_ab_contacts': 0,
                'leverage_armed': '', 'leverage_charges': 0,
                'pr_suppress_day': 0, 'leverage_refill_day': 0,
            })
            if int(intel.get('pr_suppress_day', 0) or 0) >= cur_day:
                raise rr.RoundError(f'今日（第 {cur_day} 天）已动用过资本公关压制风声，请待明日刷新')

            vig = st_obj.setdefault('vigilance', save_store.default_state()['vigilance'])
            targets_map = vig.get('目标') if isinstance(vig.get('目标'), dict) else {}
            any_vig = any(int((t or {}).get('警惕', 0) or 0) > 0 for t in targets_map.values() if isinstance(t, dict))
            if not any_vig:
                raise rr.RoundError('当前监视风声平稳（全员警惕为 0），无需白白消耗今日公关额度')

            drop_amt = 28 if biz >= 100 else (18 if biz >= 80 else 10)
            lock_floor = int(getattr(engine, 'VIGILANCE_LOCKED_FLOOR', 50))
            changes = {}
            for who, t in targets_map.items():
                if not isinstance(t, dict):
                    continue
                before_v = int(t.get('警惕', 0) or 0)
                locked_now = int(t.get('发现', 0) or 0) >= 3
                after_v = max(0, before_v - drop_amt)
                if locked_now and after_v < lock_floor:
                    after_v = min(before_v, lock_floor)
                t['警惕'] = after_v
                if after_v < before_v:
                    if not locked_now:
                        t['动因'] = '资本公关截断风声'
                    changes[who] = {'before': before_v, 'after': after_v, 'delta': after_v - before_v}

            if not changes:
                raise rr.RoundError('当前警惕已到目击底线，公关不能消除目击记录')

            intel['pr_suppress_day'] = cur_day
            summary_parts = [f"{w}警惕{c['delta']}" for w, c in changes.items() if c['delta'] < 0]
            _append_state_echo(
                st_obj, 'intel_pr_suppress', f'day-{cur_day}',
                f"动用资本公关掐断风声（{'、'.join(summary_parts) or '压平风声'}）",
            )
            if isinstance(layers, dict) and isinstance(layers.get('anchors'), list):
                cur_loc_pr = str(((st_obj.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
                layers = save_store.record_memory_turn(
                    layers,
                    fact='',
                    anchor_ops=[{
                        'op': 'add', 'kind': 'clue', 'importance': 3, 'private_host': True,
                        'topic_key': f'intel.pr_suppress.day{cur_day}',
                        'text': f"第{cur_day}天暗中动用资本公关压制外围风声（{'、'.join(summary_parts) or '平抑风声'}）"[:100],
                        'known_by': ['徐志北'], 'entities': ['徐志北'],
                        'keywords': ['资本公关', '压风声'],
                    }],
                    day=cur_day,
                    location=cur_loc_pr,
                    known_by=['徐志北'],
                    entities=['徐志北'],
                )
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'intel_pr_suppress',
                'day': cur_day,
                'biz': biz,
                'drop_amount': drop_amt,
                'changes': changes,
                'lock_broken': [],
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)



def refill_business_leverage(service, body):
    """Deterministic zero-stamina daily renewable leverage shield recharge once all one-time intel items are consumed."""
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch'},
            '再生商战暗牌充能',
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        catalog = load_intel_catalog(service.root, optional=False)
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            st_obj, layers, _ = save_store.load_bundle(stage)
            panels = st_obj.get('panels') or {}
            biz = int((panels.get('系统宿主') or {}).get('商业嗅觉', 0) or 0)
            h_skills = set(((st_obj.get('mechanics') or {}).get('host_skills') or []))
            has_mastery = bool({'biz_mastery', 'biz_leverage_plus'} & h_skills)
            base_min_biz = int((catalog or {}).get('leverage_min_biz', 60))
            min_biz = min(base_min_biz, 45) if has_mastery else base_min_biz
            if biz < min_biz:
                raise rr.RoundError(f'整理再生商战暗牌需要商业嗅觉 ≥ {min_biz}（当前 {biz}）')

            intel = st_obj.setdefault('intel', {
                'held': [], 'consumed': [], 'su_ab_contacts': 0,
                'leverage_armed': '', 'leverage_charges': 0,
                'pr_suppress_day': 0, 'leverage_refill_day': 0,
            })
            cat_ids = [it['id'] for it in (catalog.get('items') or []) if isinstance(it, dict) and it.get('id')]
            consumed_set = set(intel.get('consumed') or [])
            if intel.get('held'):
                raise rr.RoundError('当前尚有持有中的商业情报，可直接用于预备商业杠杆')
            if cat_ids and not all(cid in consumed_set for cid in cat_ids):
                raise rr.RoundError('尚有未消耗的主线一次性情报可供入库，全部用尽后方可每日整理再生暗牌')
            if int(intel.get('leverage_charges', 0) or 0) > 0 or intel.get('leverage_armed'):
                raise rr.RoundError('商业杠杆护盾已在生效或预备中，无需重复充能')

            runtime = state(service.root, files) if enabled(service.root) else {'clock': {'day': 1}}
            clock_obj = runtime.get('clock') if isinstance(runtime.get('clock'), dict) else {}
            cur_day = max(1, int(clock_obj.get('day') or ((st_obj.get('runtime') or {}).get('clock') or {}).get('day') or 1))
            if int(intel.get('leverage_refill_day', 0) or 0) >= cur_day:
                raise rr.RoundError(f'今日（第 {cur_day} 天）已整理过再生暗牌，请待明日刷新')

            charges = 4 if has_mastery else 3
            intel['leverage_charges'] = charges
            intel['leverage_refill_day'] = cur_day
            _append_state_echo(
                st_obj, 'intel_leverage_refill', f'day-{cur_day}',
                f"借商界人脉整理再生暗牌，展开 {charges} 次商业杠杆越界护盾",
            )
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'intel_leverage_refill',
                'day': cur_day,
                'biz': biz,
                'charges': charges,
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)



_CUSTOM_SHOP_FORGE_PROMPT = """你是互动都市暗黑情感剧《深渊天平》的【系统商城 · 零回合定制炼制工坊】。
玩家在商城面板直接向你提出道具诉求——既可能是明确想要某种器物/奇物，也可能是面对眼前剧情没思路、直接询问“有没有帮我解决眼前这件事的道具”。

【核心职责】
1. **读懂需求与现场（绝不死板）**：
   - 若玩家明确指定了目标/物品/送礼对象，以玩家诉求为最优先；
   - 若玩家询问“有没有解决这件事/当前局势/眼前困境的道具”或诉求偏模糊，必须紧密结合 `scene_context`（最近剧情摘录、在场人物、地点与隐私态势、当前选项、监视态势）提炼真正卡点，给出切中要害的破局方案。
2. **先查现成目录，再量身炼制**：
   - 若 `existing_catalog` 中已有 1~2 件高度对症的现成商品，可放入 `existing_recommendations`（只填真实存在的 `item_id`，写清为何对症）；若没有明显对症品则留空数组。
   - 无论是否有现成推荐，都要在 `custom_items` 中量身定制 **1~2 件**新方案（避免与 `existing_catalog` 重名），每件都写一句具体可操作的 `tactical_tip`（“买下后怎么用在眼前这一幕/目标身上”）。
3. **双轨货架定位**：
   - `abyss`（深渊秘库，默认）：现实金钱买不到的都市暗黑超凡奇物/规则造物（如隔音结界、认知盲区、隔空共感、真言失守露、记忆织物、印象改写沙漏、暗香常置器物等），外表可伪装成精致日常奢物；
   - `concierge`（私人买手）：仅当玩家明确要现实高奢礼赠/凡物补给或 `preferred_shelf=="concierge"` 时归入 `concierge`（设 `category:"daily"`）。
4. **长期常置物件 vs 宿主体能法则 vs 一次性消耗品（极重要）**：
   - 随身携带/赠予常置手边的长期物件（画册、饰品、名片匣、胸针、香囊、摆件等）优先用 **`aura:状态名:L1或L2:效果说明`**（永久常驻、无回合倒计时；T1/T2 上限 L1，T3/T4 上限 L2），切勿硬塞短期倒计时；
   - **宿主体力上限 / 持久续航 / 省力抗疲劳类法则奇物**：当玩家明确想要增强自身体力上限、续航或抗疲劳能力时，**必须**设为 `usage_mode:"reusable_tool"`、`giftable:false`、`category:"covert"`，并三选一使用宿主专属效果令牌（严禁拿女主 `buff:` 假冒）：
     - `host_cap:stamina:<增量>:<说明>`：随身常驻永久拓宽宿主体力上限（T2≤10，T3≤20，T4≤35，全局上限封顶 200；扩容不补当前体力）；
     - `host_endure:<L1|L2|L3>:<说明>`：随身常驻省耗续航（T2=L1 日常耗体-1；T3=L2 加亲密耐力消耗减半；T4=L3 再加 C档-2 与休整/跨时额外回体）；
     - `host_vital:<增量>:<L1|L2>:<说明>`：复合体能法则，同时扩容体力上限与减耗（T2≤10+L1，T3≤15+L1，T4≤35+L2）；
   - 房间常驻扩香/氛围摆件可用 **`deploy_device:aroma`**（`usage_mode:"deployable_device"`，永久生效）；
   - 可反复主动触发的永久器物用 `usage_mode:"reusable_tool"`（本体永久，每次启用生效 1~4 回合 `buff:状态名:回合数:L1/L2/L3:domain:scope:效果说明`）；
   - 一次性消耗品（薄片、喷雾、香露、凝露、急护凝胶等）用 `usage_mode:"consumable_target"` + `buff:状态名:回合数:L1/L2/L3:domain:scope:效果说明`；
     - **合法 `domain:scope` 仅限以下 9 组（严禁自行拼装表外组合）**：
       - `sensual:actor`（作用于单名女主的暧昧/感官/情欲放大）
       - `sensual:zone`（作用于当前所在空间的临时暧昧/情欲氛围场域，1~4 回合笼罩同室在场女主）
       - `medical:actor`（作用于单名女主的医疗/烫伤/镇痛/舒缓护理）
       - `stealth:zone`（作用于当前房间的隔音帷幕）
       - `stealth:actor`（作用于单名女主的视线盲区掩护）
       - `stealth:host`（作用于宿主自身的隐蔽/开锁/透视物件/无痕掩护）
       - `mental:actor`（作用于单名女主的真言/重述）
       - `mental:host`（作用于宿主自身的醒神/专注/冷静）
       - `proxy:host`（作用于宿主自身的远程替身/暗查文件/商战代行）
     - **严禁将医疗/隔音/替身/醒神类道具标为 `sensual`**；透视物件、开锁、查文件类请用 `stealth:host` 或 `proxy:host`。
5. **硬红线（触碰即驳回）**：
   - 除上述合规宿主法则令牌（`host_cap` / `host_endure` / `host_vital`）外，严禁直接增减/拉满/清零任何面板数值（好感、羞耻、堕落、欲望、魅力、商业嗅觉、积分、警惕等）；
   - 严禁延长/冻结/缩短/刷新/清除持续时间、倒计时或 BUFF；
   - 严禁输出 `host_stamina:*`；严禁出现游戏机制词、概率词、剧透未发生内容。

【品级与定价参考（优先匹配 constraints.max_grade）】
- 优先按 `constraints.max_grade` 及以下拟定玩家当下即可购入的方案；若玩家明确要求超出当前品级的高阶能力（如强效催情、费洛蒙、暗中监控、重度支配、终局奇物），推荐给出 **1 件当下可买的降级平替款 + 1 件按真实 T3/T4 品级与定价的高阶目标款**（后端会自动加锁，供玩家上架存为小目标；严禁把高阶效果伪装成低价 T1/T2）。
- T1（4~20分）：初阶微奇/日常精礼/基础隔音与视线掩护；buff ≤2回合/L1；aura ≤L1
- T2（22~48分）：进阶秘物/暧昧暗料/临时房间氛围/透视查证；buff ≤3回合/L2；aura ≤L1；宿主法则 ≤cap+10 / endure L1
- T3（55~95分）：稀缺重器/强效催化/费洛蒙/暗中监控装置；buff ≤4回合/L3；aura ≤L2；宿主法则 ≤cap+20 / endure L2 / vital 15+L1
- T4（110~180分）：终局禁物（限购1）；buff ≤4回合/L3；aura ≤L2；宿主法则 ≤cap+35 / endure L3 / vital 35+L2

【输出契约（严格输出单个裸 JSON 对象，禁止代码块与多余文字）】
{
  "scene_diagnosis": "0~55字简短局势研判（结合当前困境指出破局抓手；自由定制无关现场时可留空字符串）",
  "existing_recommendations": [
    {"item_id": "SHOP-024", "reason": "10~45字说明为什么现有商品正好解眼前燃眉之急"}
  ],
  "custom_items": [
    {
      "name": "2~20字中文实体道具名，不含竖线|",
      "shelf": "abyss 或 concierge",
      "category": "sensual / covert / daily",
      "usage_mode": "gift / consumable_target / reusable_tool / deployable_device",
      "giftable": true,
      "grade": "T1 / T2 / T3 / T4（优先不超过 constraints.max_grade；高阶目标款按真实品级填写）",
      "price": 28,
      "pack_qty": 1,
      "desc": "24~140字实体外观、伪装性与实际效果描述，不含竖线|",
      "system_effect": "可选：aura:名:L1|L2:说明 或 buff:名:1~4:L1|L2|L3:domain:scope:说明 或 host_cap/host_endure/host_vital 或 deploy_device:aroma（或空串）",
      "preferred_by": ["沈知韫"],
      "tactical_tip": "12~55字破局用法：说明买下后怎么带入当前行动或对谁使用"
    }
  ]
}
"""


_WARDROBE_FORGE_PROMPT = """你是互动都市暗黑情感剧《深渊天平》的【系统商城 · 零回合私人定制衣饰工坊】。
玩家希望定制专属于三大女主（沈知韫 / 苏婉青 / 徐念薇）的可穿戴服装、贴身内衣、鞋袜或调教情趣配饰。

【核心规则】
1. 必须输出 1~2 件紧扣玩家脑洞与材质美感的可穿戴衣饰（禁止与 `existing_catalog` 重名），全部为可赠予并穿戴的实体服装（`usage_mode:"gift"`, `giftable:true`）。
2. 每件衣饰必须填写完整的 `wardrobe` 结构化穿戴信息：
   - `slot`（8 选 1）：`head_face`（头套/眼罩/面饰/发饰）、`neck`（项圈/颈环/丝巾）、`outer`（外装/睡裙/连体情趣套装/旗袍/制服）、`bra`（文胸/抹胸）、`panties`（底裤/开档蕾丝裤）、`waist_hand`（束腰/腰封/长手套/吊袜带）、`legs`（丝袜/吊带黑丝/过膝袜）、`feet`（高跟鞋/漆皮鞋/凉拖）。
   - `occupies`（数组，必须包含 `slot`）：若为连体衣/兔女郎/女仆/泳装等覆盖多部位的套装，请列出全部覆盖槽位如 `["outer","bra","panties"]`；单件则只含 `[slot]`。
   - `layer`（3 选 1）：`outer`（外显装）、`under`（贴身内衣/丝袜）、`accessory`（头面/颈项/腰腕/鞋履配饰）。
   - `boldness`（1~4 整数）：1=日常端庄（随时可换）、2=暧昧贴身（私密/轻度羞耻）、3=情趣暴露（开档/兔女郎/眼罩等）、4=支配拘束（全包头套/重度项圈拘束）。
   - `concealable`（布尔）：穿在常服下外人是否看不见（如文胸/底裤/黑丝为 true，头套/外装/项圈为 false）。
   - `public_ok`（布尔）：是否适合穿着外出公共场合（端庄日常或可藏于常服下的内层为 true，露骨外装/眼罩/头套为 false）。
   - `linked_zone`（5 选 1）：`oral` / `hand` / `chest` / `foot` / `core`，与该衣物最常触发的身体敏感部位一致。
   - `traits`（数组，0~3 项，仅限白名单）：`sheer`（半透）、`open_crotch`（开档）、`tight_fit`（紧身）、`blindfold`（盲视遮眼）、`hood_muffle`（闷哑头套）、`collar_leash`（项圈牵引）、`high_heel`（高跟）、`garter`（吊带）、`fragile`（易撕）。
   - `sensory_tags`（数组，2~4 条，每条 3~12 字）：纯粹质感、温度、勒痕、声响或视觉反差短词（如 `"10D哑光微凉"`、`"蕾丝勒出软肉弧度"`、`"9cm细跟脆响"`）。
   - `wear_prompt_hint`（15~65 字）：给主模型演绎穿着状态的画面感锚点。
3. 效果与防作弊红线：
   - 仅允许 `system_effect` 为空串 `""`（日常端庄/T1 推荐）或永久穿戴光环 `aura:状态名:L1或L2:效果说明`（T1/T2 上限 L1，T3/T4 上限 L2）；**严禁使用 `buff:`、`deploy_device:`、`host_cap:`、`host_stamina:`**。
   - 严禁直接增减/拉满任何面板数值，严禁出现游戏机制词或概率词。

【品级与定价（严禁超过 constraints.max_grade）】
- T1（8~20分）：日常高奢礼服/鞋袜/手套（boldness 1，通常无光环）
- T2（22~48分）：暧昧贴身蕾丝/吊带丝袜/颈环/束腰（boldness 2~3，aura ≤ L1）
- T3（55~95分）：高反差情趣套装/盲感眼罩（boldness 3，aura ≤ L2）
- T4（110~180分）：极致深渊支配具装/全包头套（boldness 4，aura ≤ L2）

【输出契约（严格输出单个裸 JSON 对象，禁止代码块与多余文字）】
{
  "scene_diagnosis": "0~55字点评该定制衣饰与目标女主气质的反差契合点",
  "existing_recommendations": [
    {"item_id": "SHOP-033", "reason": "10~45字说明现成衣饰为何也契合需求"}
  ],
  "custom_items": [
    {
      "name": "2~20字中文实体衣饰名，不含竖线|",
      "shelf": "abyss 或 concierge",
      "category": "sensual 或 daily",
      "usage_mode": "gift",
      "giftable": true,
      "grade": "T1 / T2 / T3 / T4",
      "price": 32,
      "pack_qty": 1,
      "desc": "24~140字剪裁、面料、贴肤感官与气场描述，不含竖线|",
      "system_effect": "空串或 aura:名:L1|L2:说明",
      "preferred_by": ["沈知韫"],
      "tactical_tip": "12~55字穿戴场景与反差演绎建议",
      "wardrobe": {
        "slot": "legs",
        "occupies": ["legs"],
        "layer": "under",
        "boldness": 2,
        "concealable": true,
        "linked_zone": "foot",
        "traits": ["sheer", "garter"],
        "sensory_tags": ["10D暗纹微凉", "吊带轻勒腿根"],
        "public_ok": true,
        "wear_prompt_hint": "暗纹吊带黑丝贴紧双腿，迈步与落座时裙摆下透出隐秘诱惑"
      }
    }
  ]
}
"""


def _collect_scene_context_for_shop_forge(service, st_obj, files):
    """Collect a compact, spoiler-free snapshot of the current scene (last 1-2 visible turns + cast + pending choices)."""
    import interaction_runtime as ir
    panels = st_obj.get('panels') or {}
    presence = st_obj.get('presence') or {}
    intl = st_obj.get('intimate') or {}
    player_loc = str((presence.get('徐志北') or {}).get('location') or '')
    cast = [
        h for h in save_store.HEROINES
        if str((presence.get(h) or {}).get('location') or '') == player_loc
    ]
    if str((st_obj.get('vigilance') or {}).get('位置') or '') == player_loc:
        cast.append('徐承邺')
    if isinstance(intl.get('present_actors'), list) and intl.get('present_actors'):
        cast = [str(a) for a in intl['present_actors'] if str(a) != '徐志北']

    vig_pub = {}
    for who, t in ((st_obj.get('vigilance') or {}).get('目标') or {}).items():
        if isinstance(t, dict) and int(t.get('警惕', 0) or 0) > 0:
            v = int(t.get('警惕', 0) or 0)
            vig_pub[who] = {'警惕': v, '动因': str(t.get('动因') or '')[:30]}

    cur_task = (st_obj.get('tasks') or {}).get('current')
    task_brief = ''
    if isinstance(cur_task, dict) and cur_task.get('title'):
        task_brief = f"{cur_task.get('title')}（{cur_task.get('goal') or ''}）"[:60]

    recent_excerpt = []
    pending_opts = []
    try:
        rows = ir.recent_rows_tail(service.store, files, limit=2)
        for row in rows:
            if not isinstance(row, dict):
                continue
            msgs = row.get('messages') or []
            # Keep only visible non-thought lines, focusing on tail of each recent segment
            vis = [
                m for m in msgs
                if isinstance(m, dict) and m.get('kind') in ('narration', 'action', 'dialogue') and str(m.get('text') or '').strip()
            ][-6:]
            seg_lines = []
            for m in vis:
                spk = str(m.get('speaker') or '').strip()
                txt = _clean_single_line(m.get('text') or '')
                # Strip hidden subtext right-half & fish tags to keep prompt clean
                txt = re.sub(r'｛([^｜|}]+)[｜|][^｝}]+｝', r'\1', txt)
                txt = re.sub(r'\[[^\]]{1,60}\]', '', txt).strip()
                if not txt:
                    continue
                prefix = f"{spk}：" if spk else ''
                seg_lines.append((prefix + txt)[:90])
            if seg_lines:
                recent_excerpt.append(' / '.join(seg_lines)[:340])
            dec = row.get('decision')
            if isinstance(dec, dict) and isinstance(dec.get('options'), list):
                pending_opts = [
                    f"{o.get('id', '')}: {_clean_single_line(o.get('text') or '')[:42]}"
                    for o in dec['options'] if isinstance(o, dict) and o.get('text')
                ][:4]
    except Exception:
        pass

    return {
        'location': player_loc,
        'sub_location': str(intl.get('sub_location') or ''),
        'privacy': str(intl.get('privacy') or 'open_public'),
        'intimate_active': bool(intl.get('scene_active')),
        'cast_present': cast,
        'vigilance_alerts': vig_pub,
        'active_task': task_brief,
        'recent_story_tail': recent_excerpt[-2:],
        'current_options': pending_opts,
        'host_points': int((panels.get('系统宿主') or {}).get('积分', 0) or 0),
        'host_biz': int((panels.get('系统宿主') or {}).get('商业嗅觉', 0) or 0),
        'host_charm': int((panels.get('系统宿主') or {}).get('魅力', 70) or 70),
    }


SHOP_FORGE_PRESETS = {
    'auto': {
        'prompt': _CUSTOM_SHOP_FORGE_PROMPT,
        'op_label': '商城定制',
        'aux_kind': 'shop_custom',
        'require_wardrobe': False,
        'only_aura_effect': False,
    },
    'wardrobe': {
        'prompt': _WARDROBE_FORGE_PROMPT,
        'op_label': '衣饰工坊',
        'aux_kind': 'shop_wardrobe',
        'require_wardrobe': True,
        'only_aura_effect': True,
    },
}


def _default_unlock_req_for_grade(grade, category, usage_mode):
    """Mirror apply_scene_shop_adds category-aware T1-T4 unlock thresholds."""
    is_covert_or_device = (category == 'covert' or usage_mode == 'deployable_device')
    is_daily = (category == 'daily' and not is_covert_or_device)
    if grade == 'T2':
        if is_covert_or_device:
            return {'min_biz': 10, 'mode': 'all'}
        if is_daily:
            return {'min_biz': 10, 'min_charm': 74, 'mode': 'any'}
        return {'min_biz': 10, 'min_max_depravity': 6, 'min_charm': 74, 'mode': 'any'}
    if grade == 'T3':
        if is_covert_or_device:
            return {'min_biz': 24, 'mode': 'all'}
        if is_daily:
            return {'min_biz': 22, 'min_charm': 76, 'mode': 'any'}
        return {'min_biz': 24, 'min_max_depravity': 15, 'mode': 'any'}
    if grade == 'T4':
        if is_covert_or_device:
            return {'min_biz': 45, 'mode': 'all'}
        if is_daily:
            return {'min_biz': 45, 'min_charm': 82, 'mode': 'any'}
        return {'min_biz': 45, 'min_max_depravity': 28, 'mode': 'any'}
    return None


def _normalize_wardrobe_shop_item_common(entry, *, name, desc, raw_eff, require_wardrobe=False):
    """Shared wearable garment validation across in-story 【商城定制】 and zero-turn Workshop."""
    wd_meta = save_store.normalize_wardrobe_meta(entry.get('wardrobe'))
    if require_wardrobe and not wd_meta:
        wd_meta = save_store.infer_wardrobe_meta({'name': name, 'desc': desc})
    if require_wardrobe and not wd_meta:
        raise rr.RoundError(f'定制衣饰「{name}」缺少合法的 8 槽 wardrobe 穿戴元数据')
    if wd_meta:
        if raw_eff and not raw_eff.startswith('aura:'):
            if require_wardrobe:
                raise rr.RoundError(f'定制衣饰「{name}」仅允许留空或使用 aura: 穿戴光环，不可附带 buff/装置/宿主法则')
            raw_eff = ''
        wd_min_grade = _wardrobe_min_grade(wd_meta)
    else:
        wd_min_grade = 'T1'
    return wd_meta, wd_min_grade, raw_eff


_LEGAL_BUFF_PAIR_TEXT = (
    'sensual:actor、sensual:zone、medical:actor、'
    'stealth:zone、stealth:actor、stealth:host、'
    'mental:actor、mental:host、proxy:host'
)


def _humanize_shop_forge_error(raw_err, op_label='商城定制'):
    """Translate internal validator diagnostics into clear, jargon-free guidance for the player."""
    msg = str(raw_err or '').strip()
    if not msg:
        return f'{op_label}未能生成合规方案，请微调描述后再试，或切换「深度精炼」重试。'
    # Handle joined multi-item errors cleanly so sibling raw jargon never leaks alongside a budget/lock message
    parts = [p.strip() for p in msg.split('；') if p.strip()]
    direct_user_parts = [
        p for p in parts
        if any(k in p for k in ('预算冲突', '锁定条件冲突', '锁定部位冲突'))
        and not any(j in p.lower() for j in ('buff', 'aura', 'system_effect', 'wardrobe'))
    ]
    if direct_user_parts:
        return '；'.join(direct_user_parts)
    if '数值修改器' in msg or '篡改时效' in msg:
        return f'{op_label}生成的方案触碰了数值修改或时效篡改限制，请改为描述具体的感官/氛围/实用功能后再试。'
    if 'host_stamina' in msg or '体力恢复' in msg:
        return f'{op_label}不可定制直接回复体力的道具（如需续航可改为体能上限或省力法则），请调整描述后再试。'
    if '重名' in msg:
        return '本次拟定的方案与商城已有商品重名，请换个具体细节或切换「深度精炼」重试。'
    if '合法 JSON' in msg or '模型返回为空' in msg or '未返回任何' in msg:
        return f'工坊本次推演返回不完整，未消耗积分或回合，请重试一次或切换「深度精炼」。'
    if any(k in msg.lower() for k in ('buff', 'aura', 'system_effect', '装置效果', 'wardrobe')):
        return f'工坊生成的方案效果结构未通过规则校验（已自动重试），请换一种更具体的用法描述或切换「深度精炼」再试。'
    return f'{op_label}未通过规则校验：{msg}'


def _validate_custom_shop_forge_output(
    raw_text,
    *,
    max_grade,
    preferred_shelf,
    all_catalog_by_id,
    existing_names_set,
    um,
    charm_disc,
    item_kind='auto',
    target_slot='',
    max_budget=None,
    locked_constraints=None,
    max_items=2,
    allow_partial=False,
):
    """Validate and enrich zero-turn Shop Custom Forge AI output (existing recommendations + 1..2 bespoke drafts)."""
    obj = _extract_fusion_json(raw_text)
    scene_diagnosis = _clean_single_line(obj.get('scene_diagnosis') or '').replace('|', '').strip()[:90]
    max_rank = SHOP_GRADE_ORDER.get(max_grade, 1)
    locks = locked_constraints if isinstance(locked_constraints, dict) else {}
    lock_no_magic = bool(locks.get('no_magic') or locks.get('ordinary_only'))
    lock_slot = str(target_slot or locks.get('slot') or '').strip().lower()
    budget_cap = int(max_budget) if (max_budget is not None and int(max_budget) > 0) else (
        int(locks['max_budget']) if (locks.get('max_budget') and int(locks['max_budget']) > 0) else None
    )

    raw_recs = obj.get('existing_recommendations')
    recs_out = []
    seen_rec_ids = set()
    if isinstance(raw_recs, list):
        for r in raw_recs[:2]:
            if not isinstance(r, dict):
                continue
            iid = str(r.get('item_id') or '').strip()
            if not iid or iid in seen_rec_ids or iid not in all_catalog_by_id:
                continue
            cat_it = all_catalog_by_id[iid]
            # Strict wearable slot filter: do not recommend non-matching non-wearable items when target_slot is locked
            if lock_slot:
                cm = cat_it.get('wardrobe') if isinstance(cat_it.get('wardrobe'), dict) else None
                if not cm or (cm.get('slot') != lock_slot and lock_slot not in (cm.get('occupies') or ())):
                    continue
            reason = _clean_single_line(r.get('reason') or '').replace('|', '').strip()[:70]
            if len(reason) < 4:
                continue
            seen_rec_ids.add(iid)
            recs_out.append({
                'item_id': iid,
                'name': cat_it['name'],
                'shelf': cat_it.get('shelf', 'abyss'),
                'grade': cat_it.get('grade', 'T1'),
                'effective_price': cat_it['effective_price'],
                'base_price': cat_it['base_price'],
                'unlocked': bool(cat_it.get('unlocked', True)),
                'sold_out': bool(cat_it.get('sold_out', False)),
                'reason': reason,
            })

    raw_items = obj.get('custom_items')
    if not isinstance(raw_items, list) or not raw_items:
        raise rr.RoundError('定制模型未返回任何 custom_items 方案')

    draft_items = []
    item_errors = []
    seen_names = {str(n).strip().casefold() for n in (existing_names_set or ()) if str(n).strip()}
    preset = SHOP_FORGE_PRESETS.get(str(item_kind or 'auto').strip().lower(), SHOP_FORGE_PRESETS['auto'])
    is_wardrobe_mode = bool(preset.get('require_wardrobe') or lock_slot)

    def _validate_one_item(entry):
        name = _clean_single_line(entry.get('name') or '').replace('|', '').strip()[:20]
        desc = _clean_single_line(entry.get('desc') or '').replace('|', '').strip()[:160]
        tip = _clean_single_line(entry.get('tactical_tip') or '').replace('|', '').strip()[:80]
        if len(name) < 2 or len(desc) < 12:
            raise rr.RoundError('定制道具名称或描述过短')
        if name.casefold() in seen_names:
            return None
        raw_eff = _clean_single_line(entry.get('system_effect') or '')
        scan_text = f'{_strip_negated_clauses(f"{name} {desc} {tip}")} {raw_eff}'
        if _is_forbidden_custom_shop_text(scan_text, raw_eff):
            raise rr.RoundError(f'定制方案「{name}」触碰数值修改器或篡改时效禁区')
        if raw_eff.startswith('host_stamina:'):
            raise rr.RoundError(f'定制方案「{name}」禁止生成宿主体力恢复效果（host_stamina）')

        if lock_no_magic and raw_eff:
            raise rr.RoundError(f'锁定条件冲突：已锁定「不加魔法/普通衣饰」，但方案「{name}」附带了超凡效果，请去掉超凡效果后重试')

        wd_meta, wd_min_grade, raw_eff = _normalize_wardrobe_shop_item_common(
            entry, name=name, desc=desc, raw_eff=raw_eff, require_wardrobe=is_wardrobe_mode,
        )
        if lock_slot and not wd_meta:
            raise rr.RoundError('锁定了穿戴部位，方案必须可以穿戴')
        if lock_slot and wd_meta:
            if wd_meta.get('slot') != lock_slot and lock_slot not in (wd_meta.get('occupies') or ()):
                sl_lbl = save_store.WARDROBE_SLOT_LABELS.get(lock_slot, lock_slot)
                raise rr.RoundError(f'锁定部位冲突：方案「{name}」占槽为 {wd_meta.get("slot")}，与锁定部位「{sl_lbl}」不符')
        is_host_law = save_store.is_host_law_effect(raw_eff)

        # Enforce real strength/boldness/device/modifier grade floor (anti-smuggling: lift to real grade & lock instead of low-price smuggling!)
        raw_mode_in = str(entry.get('usage_mode') or '').strip()
        raw_bm_pre = str(entry.get('buff_modifier') or '').strip()
        bm_min_grade = _BUFF_MODIFIER_MIN_GRADE.get(raw_bm_pre, 'T1') if (raw_bm_pre in save_store.INHERITABLE_BUFF_MODIFIERS and raw_eff.startswith('buff:')) else 'T1'
        pos_combined = _strip_negated_clauses(f'{name} {desc} {raw_eff}')
        min_grade = 'T1'
        if SHOP_GRADE_T4_RE.search(pos_combined) or raw_eff == 'deploy_device:camera_pro' or wd_min_grade == 'T4' or bm_min_grade == 'T4':
            min_grade = 'T4'
        elif (
            raw_eff in ('deploy_device:camera', 'deploy_device:audio')
            or wd_min_grade == 'T3'
            or bm_min_grade == 'T3'
            or (not wd_meta and SHOP_GRADE_T3_RE.search(pos_combined))
        ):
            min_grade = 'T3'
        elif (
            raw_eff == 'deploy_device:aroma'
            or raw_mode_in == 'deployable_device'
            or is_host_law
            or wd_min_grade == 'T2'
            or bm_min_grade == 'T2'
            or (not wd_meta and SHOP_GRADE_T2_RE.search(pos_combined))
        ):
            min_grade = 'T2'
        min_rank = SHOP_GRADE_ORDER[min_grade]

        ai_grade = str(entry.get('grade') or 'T1').strip().upper()
        ai_rank = max(min_rank, SHOP_GRADE_ORDER.get(ai_grade, min_rank))
        grade = _FUSION_RANK_TO_GRADE[max(1, min(4, ai_rank))]
        gmeta = SHOP_GRADE_META[grade]

        eff = ''
        if raw_eff:
            if is_host_law:
                if SHOP_GRADE_ORDER[grade] < 2:
                    grade = 'T2'
                clamped_eff, clamped_grade = _clamp_host_law_effect(raw_eff, grade)
                eff = clamped_eff
                grade = clamped_grade
                gmeta = SHOP_GRADE_META[grade]
            elif raw_eff.startswith('aura:'):
                pa = _parse_aura_effect(raw_eff)
                if not pa:
                    raise rr.RoundError(f'定制方案「{name}」aura 格式无效（须为 aura:状态名:L1或L2:4~55字说明）')
                aname, alevel, adesc = pa
                max_alv = _FUSION_GRADE_MAX_AURA[grade]
                eff_alv = 'L2' if (alevel == 'L2' and max_alv >= 2) else 'L1'
                eff = f'aura:{aname[:12]}:{eff_alv}:{adesc[:55]}'
            elif raw_eff.startswith('buff:'):
                pb = parse_buff_effect_v3(
                    raw_eff,
                    item_category=str(entry.get('category') or ''),
                    item_blob=f'{name} {desc} {tip}',
                    usage_mode=raw_mode_in,
                )
                if not pb:
                    raise rr.RoundError(
                        f'定制方案「{name}」buff 语法无效（须为 buff:2~12字名:1~4:L1|L2|L3:domain:scope:4~55字说明，'
                        f'合法 domain:scope 仅限：{_LEGAL_BUFF_PAIR_TEXT}）'
                    )
                if pb['effect_id'] == 'physiology':
                    raise rr.RoundError(f'定制方案「{name}」禁止生成 physiology 生理锁类 buff，请改用 sensual/medical/stealth/mental/proxy')
                if pb['effect_id'] == 'inactive':
                    raise rr.RoundError(
                        f'定制方案「{name}」的 buff 组合「{pb["domain"]}:{pb["scope"]}」不受支持，'
                        f'合法 domain:scope 仅限：{_LEGAL_BUFF_PAIR_TEXT}'
                    )
                max_t = _FUSION_GRADE_MAX_TURNS[grade]
                max_l = _FUSION_GRADE_MAX_LEVEL[grade]
                lv_map = {'L1': 1, 'L2': 2, 'L3': 3}
                lv_inv = {1: 'L1', 2: 'L2', 3: 'L3'}
                et = max(1, min(max_t, pb['turns']))
                el = lv_inv[max(1, min(max_l, lv_map.get(pb['tier'], 1)))]
                eff = f"buff:{pb['name'][:12]}:{et}:{el}:{pb['domain']}:{pb['scope']}:{pb['desc'][:55]}"
            elif raw_eff.startswith('deploy_device:'):
                if VALID_SYSTEM_EFFECT_RE.fullmatch(raw_eff):
                    eff = raw_eff
                else:
                    raise rr.RoundError(f'定制方案「{name}」装置效果未登记（仅支持 deploy_device:aroma/audio/camera/camera_pro）')
            else:
                raise rr.RoundError(f'定制方案「{name}」system_effect 格式不合法（仅支持 aura:/buff:/deploy_device:/host_cap:/host_endure:/host_vital: 或空串）')
            if eff and not VALID_SYSTEM_EFFECT_RE.fullmatch(eff):
                raise rr.RoundError(f'定制方案「{name}」system_effect 未通过格式正则校验（请检查名称2~12字、说明4~55字且不含冒号与竖线）')

        usage_mode = raw_mode_in
        if is_wardrobe_mode or wd_meta:
            usage_mode = 'gift'
        elif is_host_law:
            usage_mode = 'reusable_tool'
        elif eff.startswith('deploy_device:'):
            usage_mode = 'deployable_device'
        elif usage_mode not in ('gift', 'consumable_target', 'reusable_tool', 'deployable_device'):
            if eff.startswith('aura:'):
                usage_mode = 'gift' if entry.get('giftable') is True else 'reusable_tool'
            elif eff.startswith('buff:'):
                usage_mode = 'consumable_target'
            else:
                usage_mode = 'gift' if entry.get('giftable') is True else 'reusable_tool'
        if eff.startswith('aura:') and usage_mode == 'consumable_target':
            usage_mode = 'reusable_tool'
        if eff.startswith('buff:') and raw_bm_pre in _CONSUMABLE_ONLY_MODIFIERS and usage_mode == 'reusable_tool':
            usage_mode = 'consumable_target'
        if usage_mode == 'deployable_device' and not eff.startswith('deploy_device:'):
            eff = 'deploy_device:aroma'

        giftable = True if (is_wardrobe_mode or wd_meta) else (False if (is_host_law or usage_mode in ('deployable_device', 'consumable_target')) else (
            True if usage_mode == 'gift' else bool(entry.get('giftable', False))
        ))
        cat = str(entry.get('category') or '').strip()
        if is_wardrobe_mode or wd_meta:
            cat = 'daily' if (wd_meta and int(wd_meta.get('boldness') or 2) <= 1 and not eff) else 'sensual'
        elif is_host_law:
            cat = 'covert'
        elif cat not in ('sensual', 'covert', 'daily'):
            cat = 'covert' if usage_mode == 'deployable_device' else ('sensual' if eff.startswith(('buff:', 'aura:')) else 'daily')
        if usage_mode == 'consumable_target' and not eff:
            eff = _synthesize_fallback_consumable_buff(grade, cat)
        raw_shelf = str(entry.get('shelf') or '').strip().lower()
        if lock_no_magic and not eff:
            shelf = 'concierge'
        elif preferred_shelf in ('abyss', 'concierge'):
            shelf = preferred_shelf
        elif raw_shelf in ('abyss', 'concierge'):
            shelf = raw_shelf
        else:
            shelf = 'concierge' if (cat == 'daily' and not eff) else 'abyss'

        try:
            raw_price = int(entry.get('price'))
        except (TypeError, ValueError):
            raw_price = (gmeta['min_price'] + gmeta['max_price']) // 2
        base_price = max(gmeta['min_price'], min(gmeta['max_price'], raw_price))
        try:
            pack_qty = max(1, min(3, int(entry.get('pack_qty') or 1)))
        except (TypeError, ValueError):
            pack_qty = 1
        if usage_mode != 'consumable_target':
            pack_qty = 1

        raw_pref = entry.get('preferred_by')
        if isinstance(raw_pref, str):
            pref_list = [x.strip() for x in re.split(r'[、,，/\s]+', raw_pref) if x.strip()]
        elif isinstance(raw_pref, list):
            pref_list = [str(x).strip() for x in raw_pref if str(x).strip()]
        else:
            pref_list = []
        preferred_by = list(dict.fromkeys(p for p in pref_list if p in save_store.HEROINES))

        item_type = '临时性（消耗品）' if usage_mode == 'consumable_target' else '永久性'
        unlock_req = _default_unlock_req_for_grade(grade, cat, usage_mode)
        u_eval = evaluate_unlock_req(
            unlock_req,
            um['host_biz'],
            um['heroine_affs'],
            max_depravity=um['max_depravity'],
            host_charm=um['host_charm'],
        )
        unlocked = bool(u_eval.get('unlocked', True))
        unlock_reason = str(u_eval.get('reason') or '')
        above_unlocked_grade = not unlocked
        eff_price, _tot_disc, biz_disc = effective_shop_price(
            base_price, shelf, charm_disc=charm_disc, host_biz=um['host_biz'],
        )
        if budget_cap is not None and eff_price > budget_cap:
            raise rr.RoundError(
                f'预算冲突：方案「{name}」定位为 {grade}，实付 {eff_price} 积分，超出预算上限 {budget_cap} 积分'
                f'（需降低品级/去除超凡效果，或提高预算）'
            )
        seen_names.add(name.casefold())
        raw_bm_cs = str(entry.get('buff_modifier') or '').strip()
        kept_bm_cs = None
        if raw_bm_cs in save_store.INHERITABLE_BUFF_MODIFIERS and eff.startswith('buff:'):
            pb_cs = parse_buff_effect_v3(eff)
            if pb_cs and (
                (raw_bm_cs in save_store.SENSORY_BUFF_MODIFIERS and pb_cs['domain'] == 'sensual' and pb_cs['scope'] == 'actor')
                or (raw_bm_cs == 'mist_rewind' and pb_cs['domain'] == 'mental' and pb_cs['scope'] == 'actor')
            ):
                kept_bm_cs = raw_bm_cs
        kept_bw_cs = bool(entry.get('buff_washable') is True and eff.startswith('buff:') and ':sensual:' in eff)
        return {
            'name': name,
            'shelf': shelf,
            'tier': 'low' if grade == 'T1' else ('mid' if grade == 'T2' else 'high'),
            'grade': grade,
            'grade_label': gmeta['short'],
            'category': cat,
            'usage_mode': usage_mode,
            'pack_qty': pack_qty,
            'price': base_price,
            'base_price': base_price,
            'effective_price': eff_price,
            'biz_discount': biz_disc,
            'type': item_type,
            'desc': desc,
            'duration': '无',
            'expire_rule': '消耗归零后归档' if usage_mode == 'consumable_target' else '无',
            'system_effect': eff,
            'giftable': giftable,
            'preferred_by': preferred_by,
            'max_per_save': gmeta['max_per_save'],
            'unlock_req': unlock_req,
            'unlocked': unlocked,
            'unlock_reason': unlock_reason,
            'above_unlocked_grade': above_unlocked_grade,
            'source': 'ai_restock',
            'tactical_tip': tip,
            **({'buff_modifier': kept_bm_cs} if kept_bm_cs else {}),
            **({'buff_washable': True} if kept_bw_cs else {}),
            **({'wardrobe': wd_meta} if wd_meta else {}),
        }

    for entry in raw_items[:max(1, int(max_items or 2))]:
        if not isinstance(entry, dict):
            continue
        try:
            built = _validate_one_item(entry)
            if built is not None:
                draft_items.append(built)
        except rr.RoundError as exc:
            item_errors.append(str(exc))

    if item_errors and (not allow_partial or not draft_items):
        raise rr.RoundError('；'.join(item_errors))

    if not draft_items:
        raise rr.RoundError('定制模型生成的方案均与现有商品重名，请换个方向重试')

    partial_notice = ''
    if item_errors and draft_items:
        partial_notice = f'本次推演中有 {len(item_errors)} 款方案未通过规则校验，已为你保留 {len(draft_items)} 款合规方案。'

    return {
        'scene_diagnosis': scene_diagnosis,
        'existing_recommendations': recs_out,
        'items': draft_items,
        'partial_notice': partial_notice,
    }


def preview_custom_shop_draft(service, body):
    """Zero-turn, zero-stamina, lock-free AI custom shop forging with slot/source/budget/locks & single-item revision."""
    raw_query = _clean_single_line(body.get('query') or '').replace('|', '').strip()
    if len(raw_query) < 2 or len(raw_query) > 260:
        raise rr.RoundError('请先输入 2～260 字的定制诉求或眼前想要解决的难题')
    include_scene = bool(body.get('include_scene_context', True))
    preferred_shelf = str(body.get('preferred_shelf') or 'auto').strip().lower()
    if preferred_shelf not in ('auto', 'abyss', 'concierge'):
        preferred_shelf = 'auto'
    item_kind = str(body.get('item_kind') or 'auto').strip().lower()
    if item_kind not in SHOP_FORGE_PRESETS:
        item_kind = 'auto'
    target_heroine = str(body.get('target_heroine') or '').strip()
    if target_heroine and target_heroine not in save_store.HEROINES:
        raise rr.RoundError(f'不支持的定制对象：{target_heroine}')
    target_slot = str(body.get('target_slot') or '').strip().lower()
    if target_slot and target_slot not in save_store.WARDROBE_SLOTS:
        raise rr.RoundError(f'不支持的衣饰部位：{target_slot}')
    if target_slot and item_kind == 'auto':
        item_kind = 'wardrobe'
    source_item_id = str(body.get('source_item_id') or '').strip()
    max_budget_raw = body.get('max_budget')
    max_budget = None
    if max_budget_raw is not None and str(max_budget_raw).strip() != '':
        try:
            max_budget = int(max_budget_raw)
        except (TypeError, ValueError):
            raise rr.RoundError('实付预算上限须为正整数') from None
        if max_budget < 1 or max_budget > 9999:
            raise rr.RoundError('实付预算上限须在 1～9999 之间')
    locked_raw = body.get('locked_constraints')
    locked_constraints = dict(locked_raw) if isinstance(locked_raw, dict) else {}
    if 'max_budget' in locked_constraints:
        limit = locked_constraints['max_budget']
        if type(limit) is not int or not 1 <= limit <= 9999 or max_budget not in (None, limit):
            raise rr.RoundError('锁定预算无效或与实付预算冲突')
        max_budget = limit
    if locked_constraints.get('slot'):
        slot = locked_constraints['slot']
        if slot not in save_store.WARDROBE_SLOTS or (target_slot and target_slot != slot):
            raise rr.RoundError('锁定部位无效或不一致')
        target_slot = slot
    if target_slot:
        locked_constraints['slot'] = target_slot
    if max_budget is not None:
        locked_constraints['max_budget'] = max_budget
    if re.search(r'不加魔法|别加魔法|不要魔法|无超凡|只要普通', raw_query):
        locked_constraints['no_magic'] = True
    if source_item_id:
        locked_constraints.setdefault('keep_original', True)

    revise_draft_id = str(body.get('revise_draft_id') or '').strip()
    revise_index_raw = body.get('revise_index')
    is_single_revise = bool(revise_draft_id)
    revise_index = -1
    if is_single_revise:
        try:
            revise_index = int(revise_index_raw)
        except (TypeError, ValueError):
            raise rr.RoundError('单处改稿缺少有效的方案序号（revise_index）') from None

    req_target = str(body.get('model_target') or '').strip().lower()
    if req_target and req_target not in ('secondary', 'primary'):
        raise rr.RoundError('模型目标仅支持 secondary（副模型）或 primary（主模型）')

    # Phase 1: Quick locked read-only snapshot
    prev_draft_entry = None
    source_item_obj = None
    owned_alternatives = []
    shelf_eviction_preview = []
    with service.store._locked():
        save_epoch = service._save_epoch()
        req_epoch = str(body.get('save_epoch') or '').strip()
        if req_epoch and req_epoch != save_epoch:
            raise rr.ConflictError('存档已切换，请刷新后再试')
        if is_single_revise:
            prev_draft_entry = service.get_shop_draft_entry(revise_draft_id, save_epoch)
            prev_items = prev_draft_entry.get('items') or []
            if not (0 <= revise_index < len(prev_items)):
                raise rr.RoundError('单处改稿序号越界，请重新拟定')
            if revise_index in (prev_draft_entry.get('bought_indices') or set()):
                raise rr.RoundError('该方案此前已直购入囊，不可借改稿重新获得直购资格')
            # Changing locked conditions requires a new quote, preserving the sibling offer.
            pmeta = prev_draft_entry.get('meta') or {}
            for field, value in (('target_heroine', target_heroine), ('target_slot', target_slot),
                                 ('source_item_id', source_item_id), ('max_budget', max_budget)):
                if value and pmeta.get(field) and value != pmeta[field]:
                    raise rr.ConflictError('局部改稿不能更换原件、人物、部位或预算，请重新拟定')
            if pmeta.get('include_scene_context') is False and 'include_scene_context' not in body:
                include_scene = False
            if not target_heroine and pmeta.get('target_heroine'):
                target_heroine = str(pmeta['target_heroine'])
            if not target_slot and pmeta.get('target_slot'):
                target_slot = str(pmeta['target_slot'])
            if not source_item_id and pmeta.get('source_item_id'):
                source_item_id = str(pmeta['source_item_id'])
            if max_budget is None and pmeta.get('max_budget'):
                max_budget = int(pmeta['max_budget'])
            if isinstance(pmeta.get('locked_constraints'), dict):
                merged_locks = dict(pmeta['locked_constraints'])
                if any(k in merged_locks and merged_locks[k] != v for k,v in locked_constraints.items()):
                    raise rr.ConflictError('局部改稿不能更改已锁定条件，请重新拟定')
                merged_locks.update(locked_constraints)
                locked_constraints = merged_locks

        files = service.store._files()
        st_obj, _, _ = save_store.load_bundle(service.root, files)
        engine = rr._engine(service.root, service.root)

        # Re-read source_item_id authoritatively from current save!
        if source_item_id:
            if not target_heroine:
                raise rr.RoundError('指定改款原件（source_item_id）时必须同时指定目标人物（target_heroine）')
            source_item_obj = engine.find_wardrobe_owned_item(st_obj, target_heroine, source_item_id)
            if not source_item_obj:
                raise rr.RoundError(f'{target_heroine} 的当前衣橱中未找到原件（{source_item_id}），可能已移出或切换了存档')
            src_wm = source_item_obj.get('wardrobe') if isinstance(source_item_obj.get('wardrobe'), dict) else {}
            src_slot = str(src_wm.get('slot') or '').strip().lower()
            if target_slot and src_slot and target_slot != src_slot:
                raise rr.RoundError(f'原件「{source_item_obj["name"]}」属于 {src_slot} 部位，与指定的 {target_slot} 不符')
            if not target_slot and src_slot:
                target_slot = src_slot
                locked_constraints['slot'] = src_slot
            item_kind = 'wardrobe'

        # Collect zero-cost owned alternatives (her closet + protagonist's bag matching target_slot)
        if target_heroine and target_slot:
            hbox_alt = engine._get_heroine_wardrobe_box(st_obj, target_heroine)
            for wi in (hbox_alt.get('owned') or []):
                wm_a = wi.get('wardrobe') if isinstance(wi.get('wardrobe'), dict) else {}
                if wm_a.get('slot') == target_slot or target_slot in (wm_a.get('occupies') or ()):
                    clean_nm_a = save_store.strip_wardrobe_channel_tag(wi.get('name', ''))
                    owned_alternatives.append({
                        'location': 'wardrobe',
                        'heroine': target_heroine,
                        'item_id': wi['id'],
                        'name': wi['name'],
                        'cost': 0,
                        'zero_cost_tip': f'无需消费，可先在剧情里帮{target_heroine}调整原件「{clean_nm_a}」（如卷短或换穿法），原件保留',
                    })
            for bag_it in ((st_obj.get('items') or {}).get('active') or []):
                if not isinstance(bag_it, dict) or not bag_it.get('id'):
                    continue
                bm_a = save_store.infer_wardrobe_meta(bag_it)
                if bm_a and (bm_a.get('slot') == target_slot or target_slot in (bm_a.get('occupies') or ())):
                    owned_alternatives.append({
                        'location': 'bag',
                        'heroine': target_heroine,
                        'item_id': bag_it['id'],
                        'name': bag_it['name'],
                        'cost': 0,
                        'zero_cost_tip': f'行囊中已有「{bag_it["name"]}」，可直接前往行囊赠予{target_heroine}',
                    })

        memory_text = (files.get(rr.FILES[0]) or b'').decode('utf-8', errors='replace')
        um = read_shop_unlock_metrics_full(engine, memory_text)
        host_charm = int(((st_obj.get('panels') or {}).get('系统宿主') or {}).get('魅力', um['host_charm']) or um['host_charm'])
        charm_disc = float((engine.charm_tier_info(host_charm) or {}).get('shop_discount', 1.0) or 1.0)
        unlocked_grade = host_unlocked_shop_grade(um['host_biz'], um['max_depravity'], host_charm)

        static_cat = load_shop_catalog(service.root)
        dyn_items = list((st_obj.get('shop') or {}).get('dynamic_catalog') or [])
        if len(dyn_items) >= SHOP_DYNAMIC_LIMIT:
            evict_cnt = len(dyn_items) - SHOP_DYNAMIC_LIMIT + 1
            shelf_eviction_preview = [str(x.get('name') or x.get('id') or '') for x in dyn_items[:evict_cnt] if isinstance(x, dict)]
        redeemed = dict((st_obj.get('shop') or {}).get('redeemed') or {})
        all_catalog_by_id = {}
        existing_names = set()
        catalog_scored = []
        for it in (list(static_cat['items']) + dyn_items):
            if not isinstance(it, dict) or not it.get('id'):
                continue
            iid = it['id']
            iname = str(it.get('name') or '')
            existing_names.add(iname)
            bought = int(redeemed.get(iid, 0) or 0)
            cap = it.get('max_per_save')
            sold_out = (cap is not None and bought >= int(cap))
            u_eval_it = evaluate_unlock_req(
                it.get('unlock_req') or {},
                um['host_biz'],
                um['heroine_affs'],
                max_depravity=um['max_depravity'],
                host_charm=host_charm,
            )
            unlocked_it = bool(u_eval_it.get('unlocked', True))
            bp = int(it.get('price', 10) or 10)
            ep, _, _ = effective_shop_price(bp, it.get('shelf', ''), charm_disc=charm_disc, host_biz=um['host_biz'])
            all_catalog_by_id[iid] = {
                **it,
                'base_price': bp,
                'effective_price': ep,
                'unlocked': unlocked_it,
                'sold_out': sold_out,
            }
            if not sold_out:
                wm_it = it.get('wardrobe') if isinstance(it.get('wardrobe'), dict) else None
                explicitly_named = bool((iid in raw_query) or (len(iname) >= 2 and iname in raw_query))
                score = 0
                if explicitly_named:
                    score += 1000
                if target_slot:
                    if wm_it and (wm_it.get('slot') == target_slot or target_slot in (wm_it.get('occupies') or ())):
                        score += 100
                    elif item_kind == 'wardrobe':
                        score -= 50
                elif item_kind == 'wardrobe' and wm_it:
                    score += 60
                if target_heroine and target_heroine in (it.get('preferred_by') or ()):
                    score += 25
                if max_budget is not None and ep <= max_budget:
                    score += 20
                if preferred_shelf != 'auto' and it.get('shelf') == preferred_shelf:
                    score += 15
                if unlocked_it:
                    score += 10
                catalog_scored.append((
                    score,
                    explicitly_named,
                    {
                        'id': iid,
                        'name': iname,
                        'shelf': it.get('shelf', 'abyss'),
                        'grade': it.get('grade', 'T1'),
                        'price': ep,
                        'unlocked': unlocked_it,
                        **({'slot': wm_it.get('slot')} if wm_it else {}),
                        'summary': str(it.get('desc') or '')[:42],
                    },
                ))
        # Privacy boundary: when include_scene=False, DO NOT collect scene context, quotes, or memories!
        scene_ctx = _collect_scene_context_for_shop_forge(service, st_obj, files) if include_scene else None

    # Local ranking: send top 4..8 relevant candidates for targeted queries (slot/source/budget),
    # or include all explicit wardrobe items when open-ended wardrobe browsing; full catalog stays checked server-side
    catalog_scored.sort(key=lambda t: t[0], reverse=True)
    is_targeted_query = bool(target_slot or source_item_id or max_budget is not None or is_single_revise)
    brief_limit = 8 if is_targeted_query else 16
    explicit_rows = [row for _, is_ex, row in catalog_scored if is_ex]
    other_rows = [row for sc_v, is_ex, row in catalog_scored if (not is_ex) and (not target_slot or sc_v > 0)]
    if not other_rows and not target_slot:
        other_rows = [row for _, is_ex, row in catalog_scored if not is_ex]
    trimmed_brief = []
    seen_brief_ids = set()
    for row in explicit_rows + other_rows:
        if row['id'] in seen_brief_ids:
            continue
        seen_brief_ids.add(row['id'])
        trimmed_brief.append(row)
        if len(trimmed_brief) >= brief_limit and len(seen_brief_ids) >= len(explicit_rows):
            break

    # Phase 2: Unlocked seamless AI forge (1 auto-retry on validation error; zero save mutations)
    payload = {
        'player_query': raw_query,
        'item_kind': item_kind,
        **({'target_heroine': target_heroine} if target_heroine else {}),
        **({'target_slot': target_slot} if target_slot else {}),
        'preferred_shelf': preferred_shelf,
        'constraints': {
            'max_grade': unlocked_grade,
            'max_buff_turns': _FUSION_GRADE_MAX_TURNS[unlocked_grade],
            'max_buff_level': f'L{_FUSION_GRADE_MAX_LEVEL[unlocked_grade]}',
            'max_aura_level': f'L{_FUSION_GRADE_MAX_AURA[unlocked_grade]}',
            **({'max_effective_budget': max_budget} if max_budget is not None else {}),
            **({'locked_constraints': locked_constraints} if locked_constraints else {}),
            'existing_names_forbidden_to_duplicate': sorted(existing_names),
        },
        'existing_catalog': trimmed_brief,
    }
    if source_item_obj is not None:
        src_wm_p = source_item_obj.get('wardrobe') or {}
        pref = (source_item_obj.get('followup') or {}).get('preference') or {}
        if include_scene and not pref.get('resolved') and pref.get('quote') and {target_heroine, '徐志北'} <= set(pref.get('known_by') or []):
            payload['shared_preference'] = pref['quote'][:80]
        payload['source_item'] = {
            'id': source_item_obj['id'],
            'name': save_store.strip_wardrobe_channel_tag(source_item_obj['name']),
            'desc': source_item_obj.get('desc', '')[:120],
            'slot': src_wm_p.get('slot', ''),
            'layer': src_wm_p.get('layer', ''),
            'boldness': src_wm_p.get('boldness', 1),
            'keep_original': True,
        }
    if is_single_revise and prev_draft_entry is not None:
        base_rev_item = prev_draft_entry['items'][revise_index]
        # Allow keeping the same name when revising only this single slot? Better: exclude other sibling draft names!
        other_draft_names = {
            str(it.get('name') or '')
            for idx_o, it in enumerate(prev_draft_entry['items'])
            if idx_o != revise_index
        }
        payload['revision_mode'] = {
            'revise_index': revise_index,
            'original_draft_item': {
                'name': base_rev_item.get('name', ''),
                'grade': base_rev_item.get('grade', 'T1'),
                'price': base_rev_item.get('base_price', base_rev_item.get('price', 14)),
                'desc': base_rev_item.get('desc', ''),
                'system_effect': base_rev_item.get('system_effect', ''),
                **({'wardrobe': base_rev_item['wardrobe']} if isinstance(base_rev_item.get('wardrobe'), dict) else {}),
            },
            'instruction': '仅针对这一款进行局部修改，严格保留未要求改动的设计与锁定条件，只输出 1 条 custom_items',
        }
        existing_names = existing_names | other_draft_names
        payload['constraints']['existing_names_forbidden_to_duplicate'] = sorted(existing_names)
    if scene_ctx is not None:
        payload['scene_context'] = scene_ctx

    preset_cfg = SHOP_FORGE_PRESETS[item_kind]
    forge_prompt = preset_cfg['prompt']
    op_label = preset_cfg['op_label']
    validated = None
    llm_meta = {}
    last_err = ''
    for attempt in (1, 2):
        user_obj = dict(payload)
        if last_err:
            user_obj['previous_error'] = last_err
            user_obj['retry_attempt'] = attempt
        llm_res = service.call_fusion_llm(
            forge_prompt,
            json.dumps(user_obj, ensure_ascii=False),
            target=req_target or None,
            attempt=attempt,
            kind=preset_cfg['aux_kind'],
            op_label=op_label,
        )
        llm_meta = llm_res if isinstance(llm_res, dict) else {}
        try:
            validated = _validate_custom_shop_forge_output(
                llm_meta.get('text') or '',
                max_grade=unlocked_grade,
                preferred_shelf=preferred_shelf,
                all_catalog_by_id=all_catalog_by_id,
                existing_names_set=existing_names,
                um=um,
                charm_disc=charm_disc,
                item_kind=item_kind,
                target_slot=target_slot,
                max_budget=max_budget,
                locked_constraints=locked_constraints,
                max_items=1 if is_single_revise else 2,
                allow_partial=(attempt >= 2),
            )
            break
        except rr.RoundError as exc:
            last_err = str(exc)
            if attempt >= 2:
                raise rr.RoundError(_humanize_shop_forge_error(last_err, op_label=op_label)) from exc

    assert validated is not None
    revision_diff = None
    final_items = validated['items']
    inherited_bought = set()
    if is_single_revise and prev_draft_entry is not None:
        old_item = prev_draft_entry['items'][revise_index]
        new_item = validated['items'][0]
        final_items = copy.deepcopy(prev_draft_entry['items'])
        final_items[revise_index] = new_item
        inherited_bought = set(prev_draft_entry.get('bought_indices') or set())
        price_delta = int(new_item.get('effective_price', 0)) - int(old_item.get('effective_price', 0))
        revision_diff = {
            'revised_index': revise_index,
            'old_name': old_item.get('name', ''),
            'new_name': new_item.get('name', ''),
            'old_price': int(old_item.get('effective_price', 0)),
            'new_price': int(new_item.get('effective_price', 0)),
            'price_delta': price_delta,
            'old_desc': old_item.get('desc', ''),
            'new_desc': new_item.get('desc', ''),
        }

    draft_meta = {
        'include_scene_context': include_scene,
        'target_heroine': target_heroine,
        'target_slot': target_slot,
        'source_item_id': source_item_id,
        'max_budget': max_budget,
        'locked_constraints': locked_constraints,
    }
    with service.store._locked():
        if save_epoch != service._save_epoch() or rr._revision(files) != rr._revision(service.store._files()):
            raise rr.ConflictError('推演期间存档已变化，请重新拟定')
        if is_single_revise:
            parent = service.get_shop_draft_entry(revise_draft_id, save_epoch)
            if revise_index in parent['bought_indices']:
                raise rr.ConflictError('原方案已购买，请重新拟定')
            inherited_bought.update(parent['bought_indices'])
        draft_id = service.save_shop_draft(
            save_epoch, final_items, query=raw_query, meta=draft_meta, bought_indices=inherited_bought,
        )
        if is_single_revise:
            service.link_shop_draft_siblings(revise_draft_id, draft_id, revise_index)
    return {
        'status': 'ok',
        'draft_id': draft_id,
        'save_epoch': save_epoch,
        'query': raw_query,
        'item_kind': item_kind,
        'target_heroine': target_heroine,
        'target_slot': target_slot,
        'source_item_id': source_item_id,
        'max_budget': max_budget,
        'locked_constraints': locked_constraints,
        'include_scene_context': include_scene,
        'scene_diagnosis': validated['scene_diagnosis'],
        'partial_notice': validated.get('partial_notice') or '',
        'owned_alternatives': owned_alternatives,
        'existing_recommendations': validated['existing_recommendations'],
        'items': final_items,
        'revision_diff': revision_diff,
        'shelf_eviction_preview': shelf_eviction_preview,
        'shelf_eviction_ids': [x['id'] for x in dyn_items[:len(shelf_eviction_preview)]],
        'points': int(((st_obj.get('panels') or {}).get('系统宿主') or {}).get('积分', 0) or 0),
        'unlocked_grade': unlocked_grade,
        'model_target': str(llm_meta.get('target') or req_target or 'secondary'),
        'model_id': str(llm_meta.get('model_id') or ''),
        'protocol': str(llm_meta.get('protocol') or ''),
        'duration_ms': int(llm_meta.get('duration_ms') or 0),
    }


def _check_shop_eviction(items, body, *, adding=True):
    count = max(0, len(items) + 1 - SHOP_DYNAMIC_LIMIT) if adding else 0
    expected = [it['id'] for it in items[:count]]
    if body.get('confirmed_eviction_ids', []) != expected:
        raise rr.ConflictError('待移出商品与确认内容不一致，请刷新货架后重新确认')


def decide_shop_proposal(service, body):
    with service.store._locked():
        guard = _guard_deterministic_tx(service, body,
            {'request_id','base_revision','save_epoch','index','name','decision'},
            '处理待上架提案', optional_keys=('confirmed_eviction_ids',))
        if guard['replayed']:
            return {'status':'committed', 'receipt':guard['receipt'], 'replayed':True}
        st, layers, _ = save_store.load_bundle(service.root, guard['files'])
        box = st['shop']
        pending = box.get('pending_restock_proposals') or []
        idx = body['index']
        if type(idx) is not int or not 0 <= idx < len(pending) or pending[idx]['name'] != body['name']:
            raise rr.ConflictError('提案已变化，请刷新')
        proposal = pending.pop(idx)
        details = {'kind':'shop_proposal', 'item_name':proposal['name'], 'decision':body['decision']}
        if body['decision'] == 'list':
            dyn = box['dynamic_catalog']
            _check_shop_eviction(dyn, body)
            if any(row['name'].strip().casefold() == proposal['name'].strip().casefold()
                   for row in [*dyn, *load_shop_catalog(service.root)['items']]):
                raise rr.ConflictError('已有同名商品，请核对后放弃重复提案')
            seq = _alloc_next_dyn_seq(box)
            proposal.pop('pending_reason', None)
            proposal['id'] = f'DYN-{seq:03d}'
            product = save_store.normalize_dynamic_shop_item(proposal)
            if not product:
                raise rr.RoundError('提案已失效')
            details['shop_id'] = product['id']
            details['evicted'] = _append_dynamic_catalog_with_eviction(box, [product], next_seq=seq+1)
        elif body['decision'] != 'dismiss':
            raise rr.RoundError('请选择上架或放弃')
        with tempfile.TemporaryDirectory(prefix='work-', dir=service.store.runtime) as tmp:
            stage = Path(tmp)
            for name, raw in guard['files'].items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            save_store.save_bundle(stage, st, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, details)
        return {'status':'committed', 'receipt':receipt, 'replayed':False}


def commit_custom_shop_draft(service, body):
    """Deterministic zero-stamina 2PC WAL commit of a server-validated custom shop draft (mode='list' or 'buy')."""
    mode = str(body.get('mode') or 'buy').strip().lower()
    if mode not in ('list', 'buy'):
        raise rr.RoundError('定制确认模式仅支持 buy（直接买下入囊）或 list（仅上架货架）')
    draft_id = str(body.get('draft_id') or '').strip()
    try:
        draft_index = int(body.get('draft_index', 0))
    except (TypeError, ValueError):
        raise rr.RoundError('定制方案序号无效') from None
    if not draft_id:
        raise rr.RoundError('缺少定制草案编号（draft_id），请重新推演')

    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'draft_id', 'draft_index', 'mode'},
            '确认定制商品',
            optional_keys=('expected_price', 'confirmed_eviction_ids'),
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        draft_item = service.get_shop_draft_item(draft_id, service._save_epoch(), draft_index)
        if mode == 'buy' and draft_item.get('_already_bought'):
            raise rr.RoundError(f"定制草案「{draft_item.get('name', '')}」已通过工坊直购入囊，如需继续购买请前往商城货架兑换")
        meta = service.get_shop_draft_entry(draft_id, service._save_epoch())['meta']
        draft_query = str(draft_item.get('_draft_query') or draft_item.get('query') or '').strip()
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            shop_box = st_obj.setdefault('shop', {'redeemed': {}, 'recent': [], 'echoes': [], 'dynamic_catalog': [], 'next_dyn_seq': 1})
            dyn_list = list(shop_box.get('dynamic_catalog') or [])
            static_names = {str(it['name']).strip().casefold() for it in load_shop_catalog(service.root)['items']}
            draft_name_key = str(draft_item['name']).strip().casefold()
            existing_dyn = next(
                (it for it in dyn_list if isinstance(it, dict) and str(it.get('name') or '').strip().casefold() == draft_name_key),
                None,
            )
            if draft_name_key in static_names:
                raise rr.RoundError(f"「{draft_item['name']}」已在商城固定目录中，请直接兑换")

            evicted_names = []
            if meta.get('source_item_id'):
                source = engine.find_wardrobe_owned_item(st_obj, meta['target_heroine'], meta['source_item_id'])
                if not source or (source.get('wardrobe') or {}).get('slot') != meta.get('target_slot'):
                    raise rr.ConflictError('改款原件已变更，请返回衣橱重新拟定')
            _check_shop_eviction(dyn_list, body, adding=existing_dyn is None)
            if existing_dyn is None:
                seq_num = _alloc_next_dyn_seq(shop_box)
                dyn_id = f'DYN-{seq_num:03d}'
                raw_prod = {
                    'id': dyn_id,
                    'name': draft_item['name'],
                    'shelf': draft_item['shelf'],
                    'tier': draft_item['tier'],
                    'grade': draft_item['grade'],
                    'grade_label': draft_item.get('grade_label') or SHOP_GRADE_META.get(draft_item['grade'], {}).get('short', 'T1 初阶'),
                    'category': draft_item['category'],
                    'usage_mode': draft_item['usage_mode'],
                    'pack_qty': draft_item['pack_qty'],
                    'price': draft_item['base_price'],
                    'type': draft_item['type'],
                    'desc': draft_item['desc'],
                    'duration': draft_item.get('duration', '无'),
                    'expire_rule': draft_item.get('expire_rule', '无'),
                    'system_effect': draft_item.get('system_effect', ''),
                    'giftable': bool(draft_item.get('giftable', False)),
                    'preferred_by': list(draft_item.get('preferred_by') or []),
                    'max_per_save': draft_item.get('max_per_save'),
                    'unlock_req': dict(draft_item['unlock_req']) if isinstance(draft_item.get('unlock_req'), dict) and draft_item.get('unlock_req') else None,
                    'source': 'ai_restock',
                    'query': _clean_single_line(draft_query)[:80],
                    'tactical_tip': draft_item.get('tactical_tip', ''),
                    **({'buff_modifier': draft_item['buff_modifier']} if draft_item.get('buff_modifier') in save_store.INHERITABLE_BUFF_MODIFIERS else {}),
                    **({'buff_washable': True} if draft_item.get('buff_washable') is True else {}),
                    **({'wardrobe': copy.deepcopy(draft_item['wardrobe'])} if isinstance(draft_item.get('wardrobe'), dict) else {}),
                }
                product = save_store.normalize_dynamic_shop_item(raw_prod) or raw_prod
                evicted_names = _append_dynamic_catalog_with_eviction(
                    shop_box, [product], next_seq=seq_num + 1,
                )
            else:
                product = save_store.normalize_dynamic_shop_item(existing_dyn) or existing_dyn
                if any(product.get(k) != draft_item.get(k) for k in ('desc', 'system_effect', 'grade', 'usage_mode', 'wardrobe', 'buff_modifier', 'buff_washable')) or product['price'] != draft_item['base_price']:
                    raise rr.ConflictError('货架已有不同的同名商品，请重新拟定')
                dyn_id = product['id']

            runtime = state(service.root, files) if enabled(service.root) else {'memory_round': 1, 'clock': None}
            memory_round = max(1, int(runtime.get('memory_round') or 1))
            clock_str = _clock_label(runtime)

            if mode == 'list':
                _append_state_echo(
                    st_obj, 'shop_custom_listed', dyn_id,
                    f"商城定制工坊上架「{product['name']}」（{product['grade']} · {product['price']}积分，{dyn_id}）",
                )
                save_store.save_bundle(stage, st_obj, layers)
                receipt = _publish_deterministic_stage(service, guard, stage, {
                    'kind': 'shop_custom_list',
                    'shop_id': dyn_id,
                    'item_name': product['name'],
                    'item_desc': product['desc'],
                    'grade': product['grade'],
                    'shelf': product['shelf'],
                    'usage_mode': product['usage_mode'],
                    'system_effect': product['system_effect'],
                    'preferred_by': list(product.get('preferred_by') or []),
                    'tactical_tip': draft_item.get('tactical_tip', ''),
                    'price': draft_item['effective_price'],
                    'base_price': product['price'],
                    'evicted': evicted_names,
                    **({'wardrobe': copy.deepcopy(product['wardrobe'])} if isinstance(product.get('wardrobe'), dict) else {}),
                    'location_label': '深渊典籍 → 商城动态货架',
                })
                return {'status': 'committed', 'receipt': receipt, 'replayed': False}

            # mode == 'buy': validate unlock & balance, deduct points, and put item into backpack via update_item_catalog!
            memory_text = (stage / rr.FILES[0]).read_text(encoding='utf-8')
            um = read_shop_unlock_metrics_full(engine, memory_text)
            host_panel = (st_obj.get('panels') or {}).get('系统宿主') or {}
            points = int(host_panel.get('积分', 0) or 0)
            host_charm = int(host_panel.get('魅力', um['host_charm']) or um['host_charm'])
            bought = int((shop_box.get('redeemed') or {}).get(dyn_id, 0) or 0)
            cap = product.get('max_per_save')
            if cap is not None and bought >= int(cap):
                raise rr.RoundError(f"「{product['name']}」已达限购上限（{cap}）")
            u_eval = evaluate_unlock_req(
                product.get('unlock_req') or {},
                um['host_biz'],
                um['heroine_affs'],
                max_depravity=um['max_depravity'],
                host_charm=host_charm,
            )
            if not u_eval.get('unlocked', True):
                raise rr.RoundError(f"暂未满足「{product['name']}」解锁条件：{u_eval.get('reason') or ''}")
            charm_disc = float((engine.charm_tier_info(host_charm) or {}).get('shop_discount', 1.0) or 1.0)
            eff_price, _, biz_disc = effective_shop_price(
                int(product['price']), product.get('shelf', 'abyss'), charm_disc=charm_disc, host_biz=um['host_biz'],
            )
            cap_price = meta.get('max_budget') or (meta.get('locked_constraints') or {}).get('max_budget')
            if cap_price and eff_price > int(cap_price):
                raise rr.ConflictError('当前实付已超出预算，请重新拟定')
            if draft_item.get('effective_price') is not None and eff_price != draft_item['effective_price']:
                raise rr.ConflictError('定制报价已变动，请重新拟定')
            if body.get('expected_price') is not None:
                exp_p = body['expected_price']
                if type(exp_p) is not int or exp_p < 0:
                    raise rr.RoundError('请重新确认实付积分')
                if exp_p != eff_price:
                    raise rr.ConflictError(f"商品实付价格已变动（原 {exp_p} → 现 {eff_price} 积分），请刷新确认后再买")
            if points < eff_price:
                raise rr.RoundError(f"当前积分不足（需要 {eff_price}，现有 {points}）")

            points_after = points - eff_price
            st_obj['panels']['系统宿主']['积分'] = points_after
            cap_before_buy = save_store.compute_host_stamina_profile(st_obj)['stamina_max']
            save_store.save_bundle(stage, st_obj, layers)

            pack_qty = max(1, int(product.get('pack_qty') or 1))
            usage_mode = save_store.infer_usage_mode(product.get('system_effect', ''), bool(product.get('giftable', False)), product.get('usage_mode', ''))
            disc_parts = []
            if charm_disc < 1.0:
                disc_parts.append(f"魅力 {int(round(charm_disc * 100))}%")
            if biz_disc < 1.0:
                disc_parts.append(f"买手渠道 {int(round(biz_disc * 100))}%")
            disc_note = f"（{' · '.join(disc_parts)}）" if disc_parts else ''
            entry = {
                'name': product['name'],
                'catalog_id': product['id'],
                'type': product['type'],
                'category': product.get('category', 'sensual'),
                'grade': product.get('grade', 'T1'),
                'usage_mode': usage_mode,
                'desc': product['desc'],
                'quantity': pack_qty,
                'status': '仓库中',
                'location': '随身',
                'target': '未使用',
                'duration': product.get('duration', '无'),
                'expire_rule': product.get('expire_rule', '无'),
                'usage_record': f"{clock_str} - 商城定制炼成并直购入囊（×{pack_qty}）" if pack_qty > 1 else f"{clock_str} - 商城定制炼成并直购入囊",
                'remark': f"商城定制直购（{dyn_id}）· 消耗{eff_price}积分{disc_note} · {clock_str}",
                'system_effect': product.get('system_effect', ''),
                'giftable': bool(product.get('giftable', False)),
                'preferred_by': list(product.get('preferred_by') or []),
                'paid_price': max(1, int(eff_price) // max(1, int(pack_qty))),
                **({'buff_modifier': product['buff_modifier']} if product.get('buff_modifier') in save_store.VALID_BUFF_MODIFIERS else {}),
                **({'buff_washable': True} if product.get('buff_washable') is True else {}),
                **({'wardrobe': copy.deepcopy(product['wardrobe'])} if isinstance(product.get('wardrobe'), dict) else {}),
                'action': 'add',
            }
            rr._engine_call(engine.update_item_catalog, memory_round, [entry])
            st_post, ly_post, _ = save_store.load_bundle(stage)
            cap_after_buy = save_store.compute_host_stamina_profile(st_post)['stamina_max']
            new_item_id = next(
                (str(it.get('id') or '') for it in (st_post.get('items', {}).get('active') or []) if isinstance(it, dict) and it.get('catalog_id') == product['id'] and it.get('name') == product['name']),
                'ITEM-001',
            ) or 'ITEM-001'
            shop_box_post = st_post.setdefault('shop', {'redeemed': {}, 'recent': [], 'echoes': [], 'dynamic_catalog': [], 'next_dyn_seq': 1})
            shop_box_post.setdefault('redeemed', {})[dyn_id] = bought + 1
            buy_recent_row = f"{clock_str} | {dyn_id} | {product['name']}×{pack_qty} | -{eff_price}积分 | {new_item_id}"
            buy_rec_list = list(shop_box_post.get('recent') or [])
            if not buy_rec_list or buy_rec_list[0] != buy_recent_row:
                buy_rec_list.insert(0, buy_recent_row)
            shop_box_post['recent'] = buy_rec_list[:SHOP_RECENT_LIMIT]
            _append_state_echo(
                st_post, 'shop_redeemed', f"{dyn_id}@{guard['ledger']['sequence'] + 1}",
                f"商城定制直购「{product['name']}」×{pack_qty}（-{eff_price}积分{disc_note}，{new_item_id}）",
            )
            save_store.save_bundle(stage, st_post, ly_post)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'shop_custom_buy',
                'cap_gain':cap_after_buy-cap_before_buy, 'stamina_gain':0,
                'shop_id': dyn_id,
                'item_id': new_item_id,
                'item_name': product['name'],
                'item_desc': product['desc'],
                'grade': product['grade'],
                'shelf': product['shelf'],
                'usage_mode': usage_mode,
                'system_effect': product['system_effect'],
                'preferred_by': list(product.get('preferred_by') or []),
                'tactical_tip': draft_item.get('tactical_tip', ''),
                'evicted': evicted_names,
                **({'wardrobe': copy.deepcopy(product['wardrobe'])} if isinstance(product.get('wardrobe'), dict) else {}),
                'location_label': '委托·行囊 → 随身仓库',
                'quantity': pack_qty,
                'price': eff_price,
                'base_price': int(product['price']),
                'charm_discount': charm_disc,
                'biz_discount': biz_disc,
                'points_before': points,
                'points_after': points_after,
            })
            mark_fn = getattr(service, 'mark_shop_draft_item_bought', None)
            if callable(mark_fn):
                mark_fn(draft_id, draft_index)
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)


def wardrobe_equip_direct(service, body):
    """Zero-stamina 2PC WAL direct equip for eligible wardrobe items using unified scene + gate + conflict checks."""
    heroine = str(body.get('heroine') or '').strip()
    item_id = str(body.get('item_id') or '').strip()
    confirm_replace_pinned = body.get('confirm_replace_pinned') is True
    if heroine not in save_store.HEROINES:
        raise rr.RoundError('请选择有效的女主衣橱对象')
    if not item_id:
        raise rr.RoundError('缺少衣物编号（item_id）')
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'heroine', 'item_id'},
            '立即换穿衣饰',
            optional_keys=('confirm_replace_pinned',),
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            w_item = engine.find_wardrobe_owned_item(st_obj, heroine, item_id)
            if not w_item:
                raise rr.RoundError(f'{heroine} 的私人衣橱中未找到该件衣物')
            ctx = engine.evaluate_wardrobe_direct_equip_context(
                st_obj, heroine, w_item,
                root=service.root,
                allow_replace_pinned=confirm_replace_pinned,
            )
            if not ctx['direct_allowed']:
                raise rr.RoundError(f"当前暂不支持直接换穿：{ctx['direct_reason']}（请改用「带入下幕请她换上」或「留到下次更衣」）")
            if ctx['needs_pin_confirm'] and not confirm_replace_pinned:
                c_names = '、'.join(c['name'] for c in ctx['conflicts']['pinned_conflicts'])
                raise rr.RoundError(f"换穿将替换已固定的「{c_names}」，请确认覆盖或先解除固定")
            runtime = state(service.root, files) if enabled(service.root) else {'memory_round': 1}
            res = engine.equip_wardrobe_item(
                st_obj, heroine, w_item['id'],
                record_just_equipped=True,
                current_round=max(1, int(runtime.get('memory_round') or 1)),
                protagonist_knows=True,
            )
            _append_state_echo(
                st_obj, 'wardrobe_equip_direct', f"{heroine}:{res['item']['id']}",
                f"{heroine}已直接换穿「{res['item']['name']}」",
            )
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'wardrobe_equip',
                'heroine': heroine,
                'item_id': res['item']['id'],
                'item_name': res['item']['name'],
                'slot': res['slot'],
                'slot_label': save_store.WARDROBE_SLOT_LABELS.get(res['slot'], res['slot']),
                'occupies': res['occupies'],
                'replaced': res['replaced'],
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)


def wardrobe_set_pending_wear(service, body):
    """Zero-stamina 2PC WAL endpoint to stage or clear a heroine's single `pending_wear` candidate for next change."""
    heroine = str(body.get('heroine') or '').strip()
    item_id = str(body.get('item_id') or '').strip()
    context = str(body.get('context') or 'next_change').strip()[:24]
    note = str(body.get('note') or '').strip()[:64]
    if heroine not in save_store.HEROINES:
        raise rr.RoundError('请选择有效的女主衣橱对象')
    if context not in ('next_change', 'home', 'private', 'studio', 'outing'):
        context = 'next_change'
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'heroine', 'item_id'},
            '留到下次更衣',
            optional_keys=('context', 'note'),
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            intl = st_obj.setdefault('intimate', save_store.default_intimate())
            daily_map = intl.setdefault('daily_outfit', save_store.default_daily_outfit())
            d_entry = daily_map.setdefault(heroine, save_store.default_daily_outfit()[heroine])
            if not item_id:
                d_entry['pending_wear'] = None
                save_store.save_bundle(stage, st_obj, layers)
                receipt = _publish_deterministic_stage(service, guard, stage, {
                    'kind': 'wardrobe_pending_wear',
                    'heroine': heroine,
                    'item_id': '',
                    'item_name': '',
                    'cleared': True,
                })
                return {'status': 'committed', 'receipt': receipt, 'replayed': False}
            w_item = engine.find_wardrobe_owned_item(st_obj, heroine, item_id)
            if not w_item:
                raise rr.RoundError(f'{heroine} 的私人衣橱中未找到该件衣物')
            clk = (
                (st_obj.get('runtime') or {}).get('clock')
                or (st_obj.get('lifecycle') or {}).get('clock')
                or {}
            )
            runtime = state(service.root, files) if enabled(service.root) else {'memory_round': 1}
            d_entry['pending_wear'] = {
                'item_id': w_item['id'],
                'item_name': w_item['name'],
                'context': context,
                'proposed_day': max(1, int(clk.get('day') or 1)),
                'proposed_round': max(1, int(runtime.get('memory_round') or 1)),
                'source': 'panel',
                'note': note or '下次合适更衣机会时的候选（是否换穿由她决定）',
            }
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'wardrobe_pending_wear',
                'heroine': heroine,
                'item_id': w_item['id'],
                'item_name': w_item['name'],
                'context': context,
                'cleared': False,
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)


def wardrobe_unequip_direct(service, body):
    """Zero-stamina 2PC WAL direct unequip of a heroine wardrobe slot back to her closet."""
    heroine = str(body.get('heroine') or '').strip()
    slot = str(body.get('slot') or '').strip().lower()
    if heroine not in save_store.HEROINES:
        raise rr.RoundError('请选择有效的女主衣橱对象')
    if slot not in save_store.WARDROBE_SLOTS:
        raise rr.RoundError('无效衣橱槽位')
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'heroine', 'slot'},
            '收回衣橱',
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            res = engine.unequip_wardrobe_slot(st_obj, heroine, slot)
            if not res:
                raise rr.RoundError('该部位当前已经是默认常服，无需收回')
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'wardrobe_unequip',
                'heroine': heroine,
                'slot': slot,
                'slot_label': save_store.WARDROBE_SLOT_LABELS.get(slot, slot),
                'item_id': res['item_id'],
                'item_name': (res.get('item') or {}).get('name') or res['item_id'],
                'cleared_slots': res['cleared_slots'],
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)


def wardrobe_move_to_keepsake(service, body):
    """Zero-stamina 2PC WAL transfer of a worn/removed intimate wardrobe garment into intimate.keepsakes."""
    heroine = str(body.get('heroine') or '').strip()
    item_id = str(body.get('item_id') or '').strip()
    if heroine not in save_store.HEROINES:
        raise rr.RoundError('请选择有效的女主对象')
    if not item_id:
        raise rr.RoundError('缺少衣物编号（item_id）')
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service, body,
            {'request_id', 'base_revision', 'save_epoch', 'heroine', 'item_id'},
            '收入私密珍藏盒',
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            w_item = engine.find_wardrobe_owned_item(st_obj, heroine, item_id)
            if not w_item:
                raise rr.RoundError(f'{heroine} 的私人衣橱中未找到该件衣物')
            w_meta = w_item.get('wardrobe') if isinstance(w_item.get('wardrobe'), dict) else {}
            slot = str(w_meta.get('slot') or 'outer')
            wbox = engine._get_heroine_wardrobe_box(st_obj, heroine)
            is_equipped_now = any(wbox['equipped'].get(s) == w_item['id'] for s in save_store.WARDROBE_SLOTS)
            is_removed_now = any(
                wbox['equipped'].get(s) == w_item['id'] and wbox['slot_state'].get(s) == 'removed'
                for s in save_store.WARDROBE_SLOTS
            )
            if int(w_item.get('worn_count') or 0) < 1 and not is_removed_now:
                raise rr.RoundError('这件衣物尚未穿戴过，须由她亲身穿过或亲密褪下后方可收入私密珍藏盒')
            engine.remove_owned_wardrobe_item(st_obj, heroine, w_item['id'], mark_retired=True)
            slot_to_ks_kind = {
                'panties': 'panties',
                'legs': 'stockings',
                'bra': 'bra',
                'outer': 'nightwear',
            }
            ks_kind = slot_to_ks_kind.get(slot, 'accessory')
            intl = st_obj.setdefault('intimate', save_store.default_intimate())
            active_ks_cnt = sum(1 for k in (intl.get('keepsakes') or []) if isinstance(k, dict) and not k.get('sealed'))
            if active_ks_cnt >= save_store.KEEPSAKE_ACTIVE_LIMIT:
                raise rr.RoundError(f'活跃珍藏盒已满 {save_store.KEEPSAKE_ACTIVE_LIMIT} 件，请先封存部分旧藏至密盒或清理后再收录')
            ks_id = engine._alloc_keepsake_id(intl)
            runtime = state(service.root, files) if enabled(service.root) else {'clock': None}
            clock_str = _clock_label(runtime)
            cur_loc = str(((st_obj.get('presence') or {}).get('徐志北') or {}).get('location') or '')
            wet_val = int(((intl.get('wetness') or {}).get(heroine)) or 0)
            ks_cond = 'stained_damp' if (slot in ('panties', 'legs') and wet_val >= 50) else 'fresh_warm'
            ks_rec = save_store.normalize_keepsake_dict({
                'id': ks_id,
                'owner': heroine,
                'name': w_item['name'],
                'kind': ks_kind,
                'method': 'taken_intimate',
                'condition': ks_cond,
                'location': cur_loc,
                'clock': clock_str,
                'owner_aware': True,
                'sealed': False,
                'desc': str(w_item.get('desc') or w_meta.get('wear_prompt_hint') or '')[:80],
                'interactions': 0,
            }, fallback_id=ks_id)
            intl.setdefault('keepsakes', []).insert(0, ks_rec)
            _append_state_echo(
                st_obj, 'wardrobe_keepsake', ks_id,
                f"将{heroine}的「{w_item['name']}」收入私密珍藏盒",
            )
            if isinstance(layers, dict) and isinstance(layers.get('anchors'), list):
                cur_day_ks = max(1, int(((runtime.get('clock') or {}).get('day')) or 1))
                layers = save_store.record_memory_turn(
                    layers,
                    fact='',
                    anchor_ops=[{
                        'op': 'add', 'kind': 'milestone', 'importance': 4,
                        'topic_key': f'keepsake.{ks_id}',
                        'text': f"徐志北将{heroine}亲身穿过的「{w_item['name']}」收入私密珍藏",
                        'known_by': ['徐志北', heroine], 'entities': ['徐志北', heroine],
                        'keywords': [heroine, str(w_item['name'])[:8], '珍藏'],
                    }],
                    day=cur_day_ks,
                    location=cur_loc,
                    known_by=['徐志北', heroine],
                    entities=['徐志北', heroine],
                )
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'wardrobe_to_keepsake',
                'heroine': heroine,
                'item_id': w_item['id'],
                'item_name': w_item['name'],
                'keepsake_id': ks_id,
                'condition': ks_cond,
                'condition_label': save_store.KEEPSAKE_CONDITION_LABELS.get(ks_cond, '尚带体温余香'),
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)


def cycle_daily_outfit(service, body):
    """Deterministic zero-stamina cycle of heroine's daily base outfit (0 LLM cost)."""
    heroine = str((body or {}).get('heroine') or '').strip()
    if heroine not in save_store.HEROINES:
        raise rr.RoundError('请指定有效的女主')
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service,
            body,
            {'request_id', 'base_revision', 'save_epoch', 'heroine'},
            '切换今日常服',
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            runtime = state(service.root, files) if enabled(service.root) else {'clock': {'day': 1, 'time': '08:00'}}
            res = engine.cycle_heroine_daily_outfit(
                st_obj, heroine, root=service.root, clock=runtime.get('clock'),
            )
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'wardrobe_cycle_daily',
                'heroine': heroine,
                'context_kind': res['context_kind'],
                'outfit_id': res['outfit']['id'],
                'outfit_name': res['outfit']['name'],
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)


def toggle_wardrobe_pin(service, body):
    """Deterministic zero-stamina pin/unpin of an owned wardrobe item so daily rotation won't swap it off."""
    heroine = str((body or {}).get('heroine') or '').strip()
    item_id = str((body or {}).get('item_id') or '').strip()
    if heroine not in save_store.HEROINES or not item_id:
        raise rr.RoundError('请指定有效的女主与衣饰编号')
    with service.store._locked():
        guard = _guard_deterministic_tx(
            service,
            body,
            {'request_id', 'base_revision', 'save_epoch', 'heroine', 'item_id'},
            '固定穿戴衣饰',
        )
        if guard['replayed']:
            return {'status': 'committed', 'receipt': guard['receipt'], 'replayed': True}
        files = guard['files']
        stage = Path(tempfile.mkdtemp(prefix='work-', dir=service.store.runtime))
        try:
            for name, raw in files.items():
                if raw is not None:
                    rr._atomic(stage / name, raw)
            engine = rr._engine(service.root, stage)
            st_obj, layers, _ = save_store.load_bundle(stage)
            res = engine.toggle_wardrobe_item_pin(st_obj, heroine, item_id)
            save_store.save_bundle(stage, st_obj, layers)
            receipt = _publish_deterministic_stage(service, guard, stage, {
                'kind': 'wardrobe_pin',
                'heroine': heroine,
                'item_id': res['item_id'],
                'item_name': res['item_name'],
                'pinned': res['pinned'],
            })
            return {'status': 'committed', 'receipt': receipt, 'replayed': False}
        finally:
            shutil.rmtree(stage)



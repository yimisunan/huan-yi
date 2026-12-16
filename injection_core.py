# injection_core.py
# 一键注入系统永久核心（模块化后只维护此文件）
# 【纯本地注入架构升级版】接管日志物理写入与前端选项原生挂载
# 迭代历史见开发者功能/修订日志/

import copy
import hashlib
import os
import sys
import json
import re
import time
import random

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
import save_store

DATA_DIR = os.path.join(BASE_DIR, "存档")
MEMORY_FILE = os.path.join(DATA_DIR, "全局记忆库.txt")
ITEM_FILE = os.path.join(DATA_DIR, "徐志北道具图鉴.txt")
DATA_JSON_FILE = os.path.join(BASE_DIR, "data.json")


EVENT_REGISTRY_PATH = globals().get('_EVENT_REGISTRY_SOURCE', os.path.join(BASE_DIR, 'txt文件', '事件注册表.json'))
_EVENT_REGISTRY_DATA = None
_EVENT_INDEX = None


def _event_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('事件注册表含重复键: ' + key)
        result[key] = value
    return result


def _load_event_registry():
    """Read one immutable registry snapshot per isolated engine instance."""
    global _EVENT_REGISTRY_DATA, _EVENT_INDEX
    if _EVENT_REGISTRY_DATA is not None:
        return _EVENT_REGISTRY_DATA
    with open(EVENT_REGISTRY_PATH, 'r', encoding='utf-8') as handle:
        raw = handle.read()
    def bad_number(value):
        raise ValueError('事件注册表不接受非有限数字: ' + value)
    data = json.loads(raw, object_pairs_hook=_event_pairs, parse_constant=bad_number)
    groups = ('shame_events', 'depravity_events', 'ds_events', 'affection_events', 'host_events', 'vigilance_events')
    if (not isinstance(data, dict) or set(data) != {'version', 'groups'}
            or type(data['version']) is not int or data['version'] != 1
            or not isinstance(data['groups'], dict) or set(data['groups']) != set(groups)):
        raise ValueError('事件注册表结构或版本非法')
    index = {}
    for group in groups:
        entries = data['groups'][group]
        if not isinstance(entries, list) or not entries:
            raise ValueError('事件组须为非空数组: ' + group)
        tags = set()
        for entry in entries:
            fields = {'id', 'tag', 'parameters', 'parameter_usage', 'description', 'pattern', 'shared_parameters'}
            if not isinstance(entry, dict) or set(entry) != fields:
                raise ValueError('事件定义字段非法: ' + group)
            ident, tag = entry['id'], entry['tag']
            if not isinstance(ident, str) or not re.fullmatch(r'[A-Z]+_[0-9]{2}', ident) or ident in index:
                raise ValueError('事件内部ID重复或非法')
            if not isinstance(tag, str) or not tag.strip() or any(c in tag for c in '\r\n') or tag in tags:
                raise ValueError('事件标签重复或非法: ' + group)
            params, usage = entry['parameters'], entry['parameter_usage']
            if not isinstance(params, dict) or not isinstance(usage, dict) or set(params) != set(usage):
                raise ValueError('事件参数与用途不对应: ' + ident)
            for key, value in params.items():
                if not re.fullmatch(r'[a-z][a-z0-9_]*', key) or type(value) not in (int, float):
                    raise ValueError('事件参数须为具名数值: ' + ident)
                if isinstance(value, float) and (value != value or abs(value) == float('inf')):
                    raise ValueError('事件参数不可为非有限数字')
                if not isinstance(usage[key], str) or not usage[key].strip():
                    raise ValueError('事件参数缺少用途')
            if not isinstance(entry['description'], str) or not entry['description'].strip():
                raise ValueError('事件缺少说明: ' + ident)
            pattern = entry['pattern']
            if tag.endswith('_X') and pattern is None:
                raise ValueError('模板事件缺少实际提交模式')
            if pattern is not None:
                if (group != 'host_events' or not tag.endswith('_X')
                        or pattern != re.escape(tag[:-1]) + r'[1-9]\d{0,8}'):
                    raise ValueError('事件模板模式非法: ' + ident)
                re.compile(pattern)
            tags.add(tag)
            index[ident] = entry
    for entry in index.values():
        shared = entry['shared_parameters']
        if (not isinstance(shared, list) or not all(isinstance(key, str) and key in index and key != entry['id'] for key in shared)
                or len(shared) != len(set(shared))):
            raise ValueError('共享参数引用非法')
        if any(index[key]['shared_parameters'] for key in shared):
            raise ValueError('共享参数不得循环或多级转引')
    _EVENT_REGISTRY_DATA, _EVENT_INDEX = data, index
    return data


def _event_tag(ident):
    _load_event_registry()
    return _EVENT_INDEX[ident]['tag']


def _event_param(ident, key):
    _load_event_registry()
    return _EVENT_INDEX[ident]['parameters'][key]


def _event_accepts(group, tag):
    for entry in _load_event_registry()['groups'][group]:
        if entry['pattern'] is not None:
            if re.fullmatch(entry['pattern'], tag):
                return True
        elif tag == entry['tag']:
            return True
    return False


def _event_is_template(group, tag):
    return any(e['pattern'] is not None and tag == e['tag'] for e in _load_event_registry()['groups'][group])


def _render_event_table(group, include_parameters=True):
    """Generate model-visible spelling and numeric display from the loaded registry."""
    entries = _load_event_registry()['groups'][group]
    lines = ['【' + group.upper() + '】' + ' / '.join(e['tag'] for e in entries)]
    if include_parameters:
        for entry in entries:
            items = [key + '=' + str(value) + '（' + entry['parameter_usage'][key] + '）'
                     for key, value in entry['parameters'].items()]
            for ident in entry['shared_parameters']:
                shared = _EVENT_INDEX[ident]
                items.append('共享' + shared['tag'] + '的参数（同源引用）')
            details = '；'.join(items) if items else '条件/修饰标签；按既有通用规则处理'
            if entry['pattern']:
                details += '；实际提交模式=' + entry['pattern']
            lines.append('- ' + entry['tag'] + '：' + details)
    return '\n'.join(lines)


_PASSIVE_AURA_EFF_RE = re.compile(r'^aura:([^:\r\n|]{2,12}):(L[1-2]):([^:\r\n|]{4,60})$')


def parse_passive_aura_effect(eff):
    """Parse permanent carried/delivered passive aura 'aura:名:L1|L2:说明' -> (name, level_int, desc) or None."""
    m = _PASSIVE_AURA_EFF_RE.fullmatch(str(eff or '').strip())
    if not m:
        return None
    lv = 2 if m.group(2) == 'L2' else 1
    return (m.group(1).strip(), lv, m.group(3).strip())


def _aroma_level_for(aroma_targets, char_name):
    if isinstance(aroma_targets, dict):
        return max(0, min(2, int(aroma_targets.get(char_name) or 0)))
    return 1 if (aroma_targets and char_name in aroma_targets) else 0


_WEARABLE_AURA_SLOTS = (
    ('panties', re.compile(r'内裤|底裤|胖次|蕾丝裤|丁字裤|三角裤')),
    ('stockings', re.compile(r'丝袜|黑丝|白丝|肉丝|过膝袜|长筒袜|连裤袜|吊带袜')),
    ('bra', re.compile(r'文胸|胸罩|抹胸|内衣套装|蕾丝内衣')),
    ('waist', re.compile(r'腰封|束腰|腰带')),
    ('nightwear', re.compile(r'睡裙|睡衣|吊带裙|真丝裙|居家裙')),
    ('shoes', re.compile(r'高跟鞋|拖鞋|凉拖|单鞋|尖头鞋')),
)

_ROOM_TOKENS = (
    '书房', '主卧', '次卧', '卧室', '客厅', '餐厅', '餐桌', '厨房',
    '浴室', '卫生间', '洗手间', '阳台', '衣帽间', '玄关',
    '办公室', '会议室', '偏厅', '休息室', '茶室', '画室', '连廊', '走廊',
)
_ENCLOSED_PRIVATE_ROOMS = frozenset({'书房', '主卧', '次卧', '卧室', '浴室', '卫生间', '洗手间', '衣帽间', '休息室', '偏厅'})


def _extract_room_tokens(text):
    raw = str(text or '').strip()
    if not raw:
        return set()
    return {tok for tok in _ROOM_TOKENS if tok in raw}


def spot_matches_sub_location(spot, sub_location):
    """Return True when a room-level spot matches current sub_location (prevents aroma/zone leaking across rooms)."""
    sp_txt = str(spot or '').strip()
    sub_txt = str(sub_location or '').strip()
    if not sp_txt or sp_txt in ('隐蔽角落', '室内', '主区', '无'):
        return True
    sp_rooms = _extract_room_tokens(sp_txt)
    sub_rooms = _extract_room_tokens(sub_txt)
    if sp_rooms and sub_rooms:
        if sp_rooms & sub_rooms:
            return True
        if ('主卧' in sp_rooms and '卧室' in sub_rooms) or ('卧室' in sp_rooms and '主卧' in sub_rooms):
            return True
        return False
    if sp_rooms and not sub_rooms:
        if sp_rooms & _ENCLOSED_PRIVATE_ROOMS:
            return False
        return True
    if sub_txt and (sp_txt in sub_txt or sub_txt in sp_txt):
        return True
    return True


def zone_matches_scene(zone_buff, location='', sub_location=''):
    """Check whether a zone buff applies to the current (location, sub_location)."""
    if not isinstance(zone_buff, dict):
        return False
    z_loc = str(zone_buff.get('location') or '').strip()
    cur_loc = str(location or '').strip()
    if z_loc and cur_loc and z_loc != cur_loc:
        return False
    return spot_matches_sub_location(zone_buff.get('sub_location') or '', sub_location)


def wearable_aura_slot(item):
    """Identify mutually exclusive wearable slot for delivered aura items (latest worn replaces older)."""
    if not isinstance(item, dict):
        return ''
    name = str(item.get('name') or '').strip()
    if not name:
        return ''
    for slot, rx in _WEARABLE_AURA_SLOTS:
        if rx.search(name):
            return slot
    return ''


def _wearable_aura_suspended_reason(slot, attire_state):
    """Suspend wearable aura items when the heroine's attire state indicates the garment is removed."""
    st = str(attire_state or 'neat').strip()
    if not slot:
        return ''
    if st == 'nude':
        return '已褪尽衣物，穿戴光环暂歇'
    if st == 'half_undressed' and slot == 'nightwear':
        return '外层睡裙已褪，外衣光环暂歇'
    return ''


_KEEP_WARDROBE_OVERRIDE_RE = re.compile(
    r'(不许脱|别脱|不要脱|穿着出门|留着穿|一直穿着|不准摘|别摘|不许摘|带着出门|不准换回)'
)
_WARDROBE_REFUSAL_RE = re.compile(
    r'(拒绝换上|拒绝穿|才不穿|绝不穿|怎么可能穿|不肯换|不肯穿|退了回去|把.{0,12}塞回|推开.{0,10}(衣|盒|袋)|休想让我穿|不愿换上)'
)
_WARDROBE_TEAR_RE = re.compile(r'(撕破|扯破|撕烂|扯碎|撕开.{0,6}(丝袜|黑丝|蕾丝|底裤|睡裙))')
_WARDROBE_STRIP_ACCESSORY_RES = {
    'feet': re.compile(r'(脱掉.{0,6}(高跟|鞋)|脱了.{0,6}(高跟|鞋)|踢掉.{0,6}(高跟|鞋)|甩掉.{0,6}(高跟|鞋))'),
    'legs': re.compile(r'(褪下.{0,6}(丝袜|黑丝|长袜)|脱掉.{0,6}(丝袜|黑丝|长袜)|剥下.{0,6}(丝袜|黑丝))'),
    'head_face': re.compile(r'(摘下.{0,6}(眼罩|头套|面罩)|摘掉.{0,6}(眼罩|头套|面罩)|掀开.{0,6}头套)'),
    'neck': re.compile(r'(解开.{0,6}(项圈|颈环)|摘下.{0,6}(项圈|颈环)|取下.{0,6}(项圈|颈环))'),
}


def _get_heroine_wardrobe_box(state, heroine):
    intl = state.setdefault('intimate', save_store.default_intimate())
    wd = intl.setdefault('wardrobe', save_store.default_wardrobe())
    box = wd.get(heroine)
    if not isinstance(box, dict):
        box = save_store.default_wardrobe_heroine()
        wd[heroine] = box
    box.setdefault('owned', [])
    eq = box.setdefault('equipped', {})
    st = box.setdefault('slot_state', {})
    for s in save_store.WARDROBE_SLOTS:
        eq.setdefault(s, '')
        st.setdefault(s, 'intact')
    return box


def find_wardrobe_owned_item(state, heroine, item_id):
    if heroine not in save_store.HEROINES:
        return None
    target = str(item_id or '').strip()
    if not target:
        return None
    box = _get_heroine_wardrobe_box(state, heroine)
    for it in box['owned']:
        if it.get('id') == target or (it.get('source_item_id') and it.get('source_item_id') == target):
            return it
    return None


def add_owned_wardrobe_item(state, heroine, item, *, current_round=0):
    """Register a wearable item into save_state.intimate.wardrobe[heroine].owned (idempotent)."""
    if heroine not in save_store.HEROINES or not isinstance(item, dict):
        return None
    meta = save_store.infer_wardrobe_meta(item)
    if not meta:
        return None
    box = _get_heroine_wardrobe_box(state, heroine)
    owned = box['owned']
    src_id = str(item.get('id') or '').strip()
    name = str(item.get('name') or '').strip()[:32]
    if not name:
        return None
    for existing in owned:
        if (src_id and existing.get('source_item_id') == src_id) or existing.get('name') == name:
            if not existing.get('wardrobe'):
                existing['wardrobe'] = meta
            return existing
    used_ids = {x.get('id') for x in owned}
    seq = len(owned) + 1
    wid = f'WD-{src_id}' if src_id else f'WD-{seq:03d}'
    while wid in used_ids:
        seq += 1
        wid = f'WD-{seq:03d}'
    entry = save_store.normalize_wardrobe_owned_item({
        'id': wid,
        'source_item_id': src_id,
        'name': name,
        'desc': str(item.get('desc') or '').strip(),
        'system_effect': str(item.get('system_effect') or '').strip(),
        'grade': str(item.get('grade') or '').strip(),
        'wardrobe': meta,
        'worn_count': 0,
        'acquired_round': int(current_round or 0),
        'last_worn_round': 0,
    }, fallback_id=wid)
    if entry:
        owned.append(entry)
        box['owned'] = owned[-48:]
    return entry


def evaluate_wardrobe_wear_gate(state, heroine, item_or_meta, *, privacy='open_public', in_story=True):
    """Evaluate direct-equip eligibility and in-story reaction stance (boldness 1..4 x privacy x defense)."""
    if isinstance(item_or_meta, dict) and isinstance(item_or_meta.get('wardrobe'), dict):
        meta = item_or_meta['wardrobe']
        worn_count = int(item_or_meta.get('worn_count') or 0)
    elif isinstance(item_or_meta, dict):
        meta = save_store.normalize_wardrobe_meta(item_or_meta) or save_store.infer_wardrobe_meta(item_or_meta) or {}
        worn_count = int(item_or_meta.get('worn_count') or 0)
    else:
        meta = {}
        worn_count = 0
    boldness = max(1, min(4, int(meta.get('boldness') or 2)))
    layer = str(meta.get('layer') or 'outer')
    concealable = bool(meta.get('concealable', layer == 'under'))
    public_ok = bool(meta.get('public_ok', (boldness <= 1) or (layer == 'under' and concealable)))
    is_public_safe = public_ok or (layer == 'under' and concealable)

    panels = (state or {}).get('panels') if isinstance(state, dict) else {}
    hp = panels.get(heroine) if isinstance(panels, dict) and isinstance(panels.get(heroine), dict) else {}
    aff = int(hp.get('好感', 50) or 0)
    dep = int(hp.get('堕落', 0) or 0)
    pas_raw = str(hp.get('被动', '0'))
    m_pas = re.search(r'(\d+)', pas_raw)
    pas_lv = int(m_pas.group(1)) if m_pas else 0
    priv = str(privacy or 'open_public').strip()
    is_private = priv in ('locked_private', 'private_locked', 'private_unlocked')

    # 1. Direct 0-stamina equip gate
    direct_allowed = False
    direct_reason = ''
    if boldness <= 1:
        direct_allowed = True
        direct_reason = '日常端庄衣饰，随时可顺从换穿'
    elif pas_lv >= 4:
        direct_allowed = True
        direct_reason = '深渊支配已成习惯，一言即可当场换穿'
    elif worn_count >= 1 and (is_private or (is_public_safe and boldness <= 3)):
        direct_allowed = True
        direct_reason = '此前已为你穿过，当前环境可直接换穿'
    else:
        if worn_count == 0:
            direct_reason = '初次试穿需在剧情中亲手递交并试探她的反应'
        else:
            direct_reason = '当前场合不够私密，需在剧情中开口试探或回私密房间换穿'

    # 2. In-story stance for main LLM enactment
    if boldness <= 1:
        stance = 'willing'
        stance_reason = '端庄得体，会欣然或含蓄收下并换上'
    elif boldness == 2:
        if pas_lv >= 2 or dep >= 25 or (aff >= 78 and worn_count >= 1):
            stance = 'willing' if (worn_count >= 1 or dep >= 30) else 'flustered_comply'
            stance_reason = '嘴硬羞赧却会听从安排换上，衣下暗生悸动'
        elif aff >= 55 or dep >= 8:
            stance = 'flustered_comply' if (priv != 'open_public' or is_public_safe) else 'reluctant_negotiate'
            stance_reason = '耳尖发烫、稍作推辞，若顺势哄劝或避开旁人便会妥协'
        else:
            stance = 'reluctant_negotiate'
            stance_reason = '觉得过于贴身越界，需先拉近距离或私下相劝'
    elif boldness == 3:
        if priv == 'open_public' and not is_public_safe and pas_lv < 4 and dep < 45:
            stance = 'refuse'
            stance_reason = '公开场合绝不肯当众穿露骨外装，需带至私密处再提'
        elif pas_lv >= 3 or dep >= 35 or (aff >= 80 and dep >= 20):
            stance = 'willing' if (worn_count >= 1 or pas_lv >= 4) else 'flustered_comply'
            stance_reason = '满脸羞耻仍压不住内心悸动，红着眼尾妥协换上'
        elif dep >= 15 or aff >= 65:
            stance = 'reluctant_negotiate'
            stance_reason = '强烈羞愤抗拒，需在私密空间加码威逼利诱或趁势哄劝'
        else:
            stance = 'refuse'
            stance_reason = '防线尚高，会羞恼回绝这般露骨的要求'
    else:  # boldness == 4
        if priv == 'open_public' and pas_lv < 4:
            stance = 'refuse'
            stance_reason = '公开场所绝对拒绝穿戴支配拘束具装'
        elif pas_lv >= 4 or dep >= 55:
            stance = 'willing' if worn_count >= 1 else 'flustered_comply'
            stance_reason = '在深渊支配下呼吸发颤，咬唇顺从佩戴'
        elif pas_lv >= 3 or dep >= 35:
            stance = 'reluctant_negotiate'
            stance_reason = '内心剧烈震颤挣扎，需强势压迫与私密氛围才可能屈从'
        else:
            stance = 'refuse'
            stance_reason = '尺度过激，当前堕落与支配度远不足以令她屈从'

    return {
        'direct_allowed': direct_allowed,
        'story_stance': stance,
        'reason': direct_reason if not in_story else stance_reason,
        'direct_reason': direct_reason,
        'story_reason': stance_reason,
        'boldness': boldness,
        'worn_count': worn_count,
    }


def equip_wardrobe_item(state, heroine, item_id, *, record_just_equipped=True, current_round=0):
    """Equip an owned wardrobe item on heroine, resolving multi-slot occupies and returning replaced items."""
    if heroine not in save_store.HEROINES:
        raise ValueError(f'未知女主：{heroine}')
    box = _get_heroine_wardrobe_box(state, heroine)
    item = find_wardrobe_owned_item(state, heroine, item_id)
    if not item:
        raise ValueError('衣橱中未找到该件衣物')
    meta = item.get('wardrobe') if isinstance(item.get('wardrobe'), dict) else save_store.infer_wardrobe_meta(item)
    if not meta:
        raise ValueError('该物品缺少有效服装槽位信息')
    slot = meta['slot']
    occupies = list(meta.get('occupies') or [slot])
    if slot not in occupies:
        occupies.insert(0, slot)

    equipped = box['equipped']
    slot_state = box['slot_state']
    replaced_ids = []
    for occ_s in occupies:
        prev_id = str(equipped.get(occ_s) or '').strip()
        if prev_id and prev_id != item['id'] and prev_id not in replaced_ids:
            replaced_ids.append(prev_id)
    replaced_names = []
    for pid in replaced_ids:
        prev_obj = find_wardrobe_owned_item(state, heroine, pid)
        if prev_obj and prev_obj.get('name'):
            replaced_names.append(prev_obj['name'])
        for s in save_store.WARDROBE_SLOTS:
            if equipped.get(s) == pid:
                equipped[s] = ''
                slot_state[s] = 'intact'
    # Clear any old slots this same item previously occupied (if its occupies changed)
    for s in save_store.WARDROBE_SLOTS:
        if equipped.get(s) == item['id'] and s not in occupies:
            equipped[s] = ''
            slot_state[s] = 'intact'
    for occ_s in occupies:
        equipped[occ_s] = item['id']
        slot_state[occ_s] = 'intact'
    save_store.sync_attire_and_wardrobe(state, heroine, direction='from_wardrobe')

    item['worn_count'] = int(item.get('worn_count') or 0) + 1
    if current_round:
        item['last_worn_round'] = int(current_round)
    if record_just_equipped:
        intl = state.setdefault('intimate', save_store.default_intimate())
        je = intl.setdefault('just_equipped_wardrobe', [])
        je[:] = [x for x in je if not (isinstance(x, dict) and x.get('heroine') == heroine and x.get('item_id') == item['id'])]
        je.append({
            'heroine': heroine,
            'item_id': item['id'],
            'name': item['name'],
            'slot': slot,
            'boldness': int(meta.get('boldness') or 2),
            'sensory_tags': list(meta.get('sensory_tags') or [])[:4],
            'traits': list(meta.get('traits') or [])[:4],
        })
        intl['just_equipped_wardrobe'] = je[-6:]
    return {
        'item': item,
        'slot': slot,
        'occupies': occupies,
        'replaced': replaced_names,
    }


def unequip_wardrobe_slot(state, heroine, slot):
    """Unequip whichever wardrobe item occupies `slot` (clearing all its occupied slots back to default)."""
    if heroine not in save_store.HEROINES:
        raise ValueError(f'未知女主：{heroine}')
    sl = str(slot or '').strip().lower()
    if sl not in save_store.WARDROBE_SLOTS:
        raise ValueError(f'无效衣橱槽位：{slot}')
    box = _get_heroine_wardrobe_box(state, heroine)
    equipped = box['equipped']
    slot_state = box['slot_state']
    item_id = str(equipped.get(sl) or '').strip()
    if not item_id:
        return None
    item = find_wardrobe_owned_item(state, heroine, item_id)
    cleared = []
    for s in save_store.WARDROBE_SLOTS:
        if equipped.get(s) == item_id:
            equipped[s] = ''
            slot_state[s] = 'intact'
            cleared.append(s)
    save_store.sync_attire_and_wardrobe(state, heroine, direction='from_wardrobe')
    return {'item': item, 'item_id': item_id, 'cleared_slots': cleared}


def toggle_wardrobe_item_pin(state, heroine, item_id):
    """Toggle `pinned` flag on an owned wardrobe item so daily rotation won't swap it off."""
    if heroine not in save_store.HEROINES:
        raise ValueError(f'未知女主：{heroine}')
    item = find_wardrobe_owned_item(state, heroine, item_id)
    if not item:
        raise ValueError('私人衣橱中未找到该衣饰')
    item['pinned'] = not bool(item.get('pinned'))
    return {
        'heroine': heroine,
        'item_id': item['id'],
        'item_name': item['name'],
        'pinned': item['pinned'],
    }


def remove_owned_wardrobe_item(state, heroine, item_id, *, mark_retired=True):
    """Unequip and permanently remove an owned item from heroine's wardrobe (e.g. moved to keepsakes / collected in story)."""
    if heroine not in save_store.HEROINES or not isinstance(state, dict):
        return None
    item = find_wardrobe_owned_item(state, heroine, item_id)
    if not item:
        return None
    box = _get_heroine_wardrobe_box(state, heroine)
    wid = item['id']
    src_id = str(item.get('source_item_id') or '').strip()
    name = str(item.get('name') or '').strip()
    for s in save_store.WARDROBE_SLOTS:
        if box['equipped'].get(s) == wid:
            box['equipped'][s] = ''
            box['slot_state'][s] = 'intact'
    box['owned'] = [x for x in (box.get('owned') or []) if x.get('id') != wid]
    if mark_retired:
        retired = list(box.get('retired') or [])
        if src_id and src_id not in retired:
            retired.append(src_id)
        if name and name not in retired:
            retired.append(name)
        box['retired'] = retired[-96:]
    # Clean attire.gifted_items legacy mirror so it does not re-migrate
    intl = state.setdefault('intimate', save_store.default_intimate())
    att_h = (intl.get('attire') or {}).get(heroine)
    if isinstance(att_h, dict) and isinstance(att_h.get('gifted_items'), list) and name:
        att_h['gifted_items'] = [g for g in att_h['gifted_items'] if g != name]
    # Remove any pending just_equipped notice for this item
    je = intl.get('just_equipped_wardrobe')
    if isinstance(je, list):
        intl['just_equipped_wardrobe'] = [
            x for x in je if not (isinstance(x, dict) and x.get('heroine') == heroine and x.get('item_id') == wid)
        ]
    save_store.sync_attire_and_wardrobe(state, heroine, direction='from_wardrobe')
    return item


_PROSE_UNEQUIP_VERB_RE = re.compile(
    r'脱下|脱掉|褪下|褪去|摘下|取下|扯下|撕下|撕烂|撕破.{0,8}(?:褪|脱|扯|拿|收)|脱了|摘了|收回|收走|拿走'
)
_PROSE_COLLECT_RE = re.compile(
    r'收起|收好|揣进|装进|收进|珍藏|收回|收走|拿走|留作纪念|扔掉|丢掉|撕烂|撕破|破损|灌满精液|染满精液|灌注'
)
_SLOT_PROSE_KEYWORDS = {
    'legs': re.compile(r'丝袜|黑丝|白丝|连裤袜|长筒袜|渔网袜|过膝袜|袜子'),
    'panties': re.compile(r'内裤|底裤|丁字裤|三角裤'),
    'bra': re.compile(r'文胸|胸罩|内衣|抹胸'),
    'neck': re.compile(r'颈链|项圈|颈环|项链|丝巾|围巾|吊坠'),
    'waist_hand': re.compile(r'腕链|手链|手镯|手套|束腰|腰封|手铐|臂环'),
    'head_face': re.compile(r'眼罩|头套|面罩|发簪|发饰|耳环|耳坠'),
    'feet': re.compile(r'高跟|凉鞋|拖鞋|脚链|短靴|长靴|单鞋'),
    'outer': re.compile(r'睡裙|睡衣|长裙|短裙|外套|旗袍|连衣裙|西装|衬衫|包臀裙'),
}
_KEEP_SLOT_RE = {
    'feet': re.compile(r'(?:穿回|留着|留下|没脱|不脱|踩着).{0,6}(?:高跟|细高跟|鞋)'),
}


def sync_wardrobe_removal_from_prose(state, *, player_input='', active_cast=None, keepsake_adds=None, clock_str='', location=''):
    """Deterministically sync wardrobe unequip/retire when player removes or collects worn items in story prose."""
    if not isinstance(state, dict):
        return []
    text = str(player_input or '').strip()
    heroines = [h for h in (active_cast or ()) if h in save_store.HEROINES]
    if not heroines:
        return []
    notes = []
    # 1. If Stage 2 added a keepsake matching a heroine's worn/owned wardrobe item, retire it cleanly from her wardrobe
    ks_kind_to_slots = {
        'stockings': ('legs',),
        'panties': ('panties',),
        'bra': ('bra',),
        'nightwear': ('outer',),
        'accessory': ('neck', 'waist_hand', 'head_face', 'feet'),
    }
    for ks in (keepsake_adds or ()):
        if not isinstance(ks, dict):
            continue
        owner = str(ks.get('owner') or '').strip()
        if owner not in heroines:
            continue
        kname = str(ks.get('name') or '').strip()
        kkind = str(ks.get('kind') or '').strip().lower()
        eq_items = get_heroine_equipped_wardrobe_items(state, owner)
        matched = None
        for e in eq_items:
            wi = e['item']
            if (kname and (kname in wi['name'] or wi['name'] in kname)) or e['slot'] in ks_kind_to_slots.get(kkind, ()):
                matched = wi
                break
        if matched:
            remove_owned_wardrobe_item(state, owner, matched['id'], mark_retired=True)
            notes.append({'kind': 'wardrobe', 'level': 'info', 'text': f"🎀 已从{owner}衣橱移出并收入珍藏：「{matched['name']}」"})

    # 2. Explicit player removal/collect verbs in player_input
    if not text or not _PROSE_UNEQUIP_VERB_RE.search(text):
        return notes
    wants_collect = bool(_PROSE_COLLECT_RE.search(text))
    for h in heroines:
        if len(heroines) > 1 and h not in text:
            continue
        eq_items = get_heroine_equipped_wardrobe_items(state, h)
        for e in eq_items:
            wi = e['item']
            sl = e['slot']
            keep_rx = _KEEP_SLOT_RE.get(sl)
            if keep_rx and keep_rx.search(text):
                continue
            slot_rx = _SLOT_PROSE_KEYWORDS.get(sl)
            hit_name = bool(wi['name'] and wi['name'] in text)
            hit_slot = bool(slot_rx and slot_rx.search(text))
            if not (hit_name or hit_slot):
                continue
            # Check local negation right before keyword
            if re.search(r'(?:别|不要|不用|没|不许)(?:脱|摘|取|扯|收)', text):
                continue
            if wants_collect:
                remove_owned_wardrobe_item(state, h, wi['id'], mark_retired=True)
                notes.append({'kind': 'wardrobe', 'level': 'info', 'text': f"👗 已从{h}身上褪下并移出衣橱：「{wi['name']}」"})
            else:
                unequip_wardrobe_slot(state, h, sl)
                notes.append({'kind': 'wardrobe', 'level': 'info', 'text': f"👗 {h}已褪下「{wi['name']}」（收回衣橱）"})
    return notes


def _det_roll_float(seed_str):
    h = hashlib.sha256(seed_str.encode('utf-8')).digest()
    return int.from_bytes(h[:4], 'big') / float(0x100000000)


def _pick_daily_set(candidates, recent_ids, seed_str):
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    recent_set = set(recent_ids[-2:]) if recent_ids else set()
    fresh = [c for c in candidates if c.get('id') not in recent_set]
    pool = fresh if fresh else [c for c in candidates if not recent_ids or c.get('id') != recent_ids[-1]] or candidates
    idx = int(_det_roll_float(seed_str) * len(pool)) % len(pool)
    return pool[idx]


def roll_daily_outfits_and_gifted_wear(
    state,
    *,
    root=None,
    day=1,
    rotation_enabled=True,
    auto_gift_wear_enabled=True,
    force=False,
):
    """Deterministic daily outfit rotation + tasteful heroine auto-wear of gifted wardrobe items.

    Runs only when day advances (or uninitialized / force=True). Zero LLM cost; respects `pinned` items.
    """
    if not isinstance(state, dict):
        return {}
    pool = save_store.load_daily_outfit_pool(root)
    h_pools = pool.get('heroines') if isinstance(pool, dict) else {}
    if not isinstance(h_pools, dict) or not h_pools:
        return {}
    day_num = max(1, int(day or 1))
    intl = state.setdefault('intimate', save_store.default_intimate())
    daily_map = intl.setdefault('daily_outfit', save_store.default_daily_outfit())
    panels = state.get('panels') if isinstance(state.get('panels'), dict) else {}
    presence = state.get('presence') if isinstance(state.get('presence'), dict) else {}
    changed = {}

    for hname in save_store.HEROINES:
        hp = h_pools.get(hname) if isinstance(h_pools.get(hname), dict) else {}
        outer_list = list(hp.get('outer') or [])
        home_list = list(hp.get('home') or [])
        entry = daily_map.get(hname)
        if not isinstance(entry, dict):
            entry = save_store.default_daily_outfit()[hname]
            daily_map[hname] = entry

        if not rotation_enabled:
            o0 = outer_list[0]['id'] if outer_list else ''
            h0 = home_list[0]['id'] if home_list else ''
            if entry.get('outer_id') != o0 or entry.get('home_id') != h0:
                entry['outer_id'] = o0
                entry['home_id'] = h0
                entry['announced_key'] = ''
            entry['day'] = day_num
            continue

        if (not force) and int(entry.get('day') or 0) == day_num and entry.get('outer_id') and entry.get('home_id'):
            continue

        rec_out = list(entry.get('recent_outer') or [])
        rec_home = list(entry.get('recent_home') or [])
        picked_out = _pick_daily_set(outer_list, rec_out, f'daily-out:{day_num}:{hname}')
        picked_home = _pick_daily_set(home_list, rec_home, f'daily-home:{day_num}:{hname}')
        if picked_out:
            entry['outer_id'] = picked_out['id']
            rec_out = [x for x in rec_out if x != picked_out['id']] + [picked_out['id']]
            entry['recent_outer'] = rec_out[-3:]
        if picked_home:
            entry['home_id'] = picked_home['id']
            rec_home = [x for x in rec_home if x != picked_home['id']] + [picked_home['id']]
            entry['recent_home'] = rec_home[-3:]
        prev_day = int(entry.get('day') or 0)
        entry['day'] = day_num
        entry['announced_key'] = ''

        # Auto-wear gifted wardrobe item on day advance (never on uninitialized day 0 -> 1 unless explicitly owned & advancing)
        prev_auto_id = str(entry.get('auto_gifted_id') or '').strip()
        if prev_auto_id and prev_day > 0 and prev_day != day_num:
            prev_item = find_wardrobe_owned_item(state, hname, prev_auto_id)
            if prev_item and not prev_item.get('pinned'):
                p_slot = str((prev_item.get('wardrobe') or {}).get('slot') or '')
                if p_slot:
                    try:
                        unequip_wardrobe_slot(state, hname, p_slot)
                    except Exception:
                        pass
            entry['auto_gifted_id'] = ''
            entry['auto_gifted_name'] = ''
            entry['auto_gifted_announced'] = False

        if auto_gift_wear_enabled and prev_day > 0 and prev_day != day_num:
            w_box = _get_heroine_wardrobe_box(state, hname)
            owned = w_box.get('owned') or []
            equipped = w_box.get('equipped') or {}
            owned_by_id = {x.get('id'): x for x in owned if isinstance(x, dict) and x.get('id')}
            pinned_slots = {
                sl for sl, eq_id in equipped.items()
                if eq_id and bool((owned_by_id.get(eq_id) or {}).get('pinned'))
            }
            aff = int((panels.get(hname) or {}).get('好感', 0) or 0)
            loc_h = str((presence.get(hname) or {}).get('location') or '')
            home_locs = list(hp.get('home_locations') or [])
            is_home_loc = loc_h in home_locs

            eligible_daily = []
            eligible_home = []
            for wi in owned:
                if not isinstance(wi, dict) or not wi.get('id'):
                    continue
                wm = wi.get('wardrobe') if isinstance(wi.get('wardrobe'), dict) else {}
                occ = set(wm.get('occupies') or [wm.get('slot') or ''])
                if occ & pinned_slots:
                    continue
                if any(equipped.get(s) == wi['id'] for s in occ if s):
                    continue
                bold = int(wm.get('boldness') or 2)
                if bold <= 1 and wm.get('public_ok', True) and aff >= 50:
                    eligible_daily.append(wi)
                elif bold >= 2 and is_home_loc:
                    gate = evaluate_wardrobe_wear_gate(state, hname, wi, privacy='locked_private', in_story=True)
                    if gate.get('story_stance') in ('willing', 'flustered_comply'):
                        eligible_home.append(wi)

            chosen_gift = None
            roll_v = _det_roll_float(f'auto-gift:{day_num}:{hname}')
            if eligible_home and roll_v < 0.40:
                idx_g = int(_det_roll_float(f'auto-gift-pick-h:{day_num}:{hname}') * len(eligible_home)) % len(eligible_home)
                chosen_gift = eligible_home[idx_g]
            elif eligible_daily and roll_v < 0.35:
                idx_g = int(_det_roll_float(f'auto-gift-pick-d:{day_num}:{hname}') * len(eligible_daily)) % len(eligible_daily)
                chosen_gift = eligible_daily[idx_g]

            if chosen_gift is not None:
                try:
                    equip_wardrobe_item(
                        state, hname, chosen_gift['id'],
                        record_just_equipped=False,
                        current_round=int(state.get('current_round') or 0),
                    )
                    entry['auto_gifted_id'] = chosen_gift['id']
                    entry['auto_gifted_name'] = chosen_gift['name']
                    entry['auto_gifted_announced'] = False
                except Exception:
                    pass

        changed[hname] = {
            'outer_id': entry.get('outer_id', ''),
            'home_id': entry.get('home_id', ''),
            'auto_gifted_name': entry.get('auto_gifted_name', ''),
        }
    return changed


def cycle_heroine_daily_outfit(state, heroine, *, root=None, location='', clock=None):
    """Cycle heroine's daily base outfit to the next look in today's outer/home pool (0 stamina)."""
    if heroine not in save_store.HEROINES:
        raise ValueError(f'未知女主：{heroine}')
    pool = save_store.load_daily_outfit_pool(root)
    hp = ((pool.get('heroines') or {}).get(heroine) or {}) if isinstance(pool, dict) else {}
    if not location:
        location = str(((state.get('presence') or {}).get(heroine) or {}).get('location') or '')
    if clock is None:
        clock = ((state.get('lifecycle') or {}).get('clock') or {})
    ctx_kind = save_store.determine_outfit_context_kind(heroine, location, clock=clock, pool=pool)
    candidates = list(hp.get(ctx_kind) or [])
    if not candidates:
        raise ValueError('未找到该女主的常服衣橱池')
    intl = state.setdefault('intimate', save_store.default_intimate())
    daily_map = intl.setdefault('daily_outfit', save_store.default_daily_outfit())
    entry = daily_map.setdefault(heroine, save_store.default_daily_outfit()[heroine])
    cur_id = str(entry.get(f'{ctx_kind}_id') or '').strip()
    cur_idx = next((i for i, c in enumerate(candidates) if c.get('id') == cur_id), 0)
    nxt = candidates[(cur_idx + 1) % len(candidates)]
    entry[f'{ctx_kind}_id'] = nxt['id']
    rec_key = f'recent_{ctx_kind}'
    entry[rec_key] = ([x for x in (entry.get(rec_key) or []) if x != nxt['id']] + [nxt['id']])[-3:]
    entry['day'] = max(1, int((clock.get('day') if isinstance(clock, dict) else 1) or 1))
    entry['announced_key'] = ''
    return {
        'heroine': heroine,
        'context_kind': ctx_kind,
        'outfit': nxt,
    }


def get_heroine_equipped_wardrobe_items(state, heroine):
    """Return unique equipped wardrobe items for heroine in canonical WARDROBE_SLOTS order."""
    if heroine not in save_store.HEROINES or not isinstance(state, dict):
        return []
    wd = ((state.get('intimate') or {}).get('wardrobe') or {}).get(heroine)
    if not isinstance(wd, dict):
        return []
    equipped = wd.get('equipped') if isinstance(wd.get('equipped'), dict) else {}
    slot_state = wd.get('slot_state') if isinstance(wd.get('slot_state'), dict) else {}
    owned_by_id = {x.get('id'): x for x in (wd.get('owned') or ()) if isinstance(x, dict) and x.get('id')}
    seen = set()
    out = []
    state_rank = {'intact': 0, 'displaced': 1, 'torn': 2, 'removed': 3}
    for s in save_store.WARDROBE_SLOTS:
        iid = str(equipped.get(s) or '').strip()
        if not iid or iid in seen:
            continue
        item = owned_by_id.get(iid)
        if not item:
            continue
        seen.add(iid)
        meta = item.get('wardrobe') if isinstance(item.get('wardrobe'), dict) else {}
        occ = [os for os in (meta.get('occupies') or [s]) if equipped.get(os) == iid] or [s]
        states = [str(slot_state.get(os) or 'intact') for os in occ]
        # Primary state: if all removed -> removed, else worst active state
        if all(st_v == 'removed' for st_v in states):
            eff_state = 'removed'
        else:
            active_states = [st_v for st_v in states if st_v != 'removed']
            eff_state = max(active_states, key=lambda x: state_rank.get(x, 0))
        out.append({
            'item': item,
            'slot': meta.get('slot') or s,
            'occupies': occ,
            'state': eff_state,
            'slot_states': {os: str(slot_state.get(os) or 'intact') for os in occ},
        })
    return out


def collect_passive_aura_detail(state, *, active_cast=None, location=None, sub_location=None):
    """Single-source evaluator for permanent passive auras (room aroma devices with spot check,
    delivered aura keepsakes with wearable-slot exclusivity + attire suspension, and carried reusable aura tools)."""
    st = state if isinstance(state, dict) else {}
    items = st.get('items') if isinstance(st.get('items'), dict) else {}
    intl = st.get('intimate') if isinstance(st.get('intimate'), dict) else {}
    attire_map = intl.get('attire') if isinstance(intl.get('attire'), dict) else {}
    player_loc = str(location or ((st.get('presence') or {}).get('徐志北') or {}).get('location') or '')
    cur_sub_loc = str(sub_location if sub_location is not None else (intl.get('sub_location') or ''))
    heroine_cast = [c for c in (active_cast or ()) if c in save_store.HEROINES]
    candidates = heroine_cast or [
        h for h in save_store.HEROINES
        if ((st.get('presence') or {}).get(h) or {}).get('location') == player_loc
    ]
    levels = {}
    sources = {}
    effective_items = []
    suspended_items = []

    def _bump(who, lv, label):
        if who not in candidates:
            return
        if lv > levels.get(who, 0):
            levels[who] = lv
        sources.setdefault(who, [])
        if label and label not in sources[who]:
            sources[who].append(label)

    # 1. Room-deployed aroma devices -> L1 only when both location and spot/sub_location match
    if player_loc:
        for d in (items.get('deployed') or ()):
            if (
                isinstance(d, dict)
                and d.get('location') == player_loc
                and str(d.get('system_effect') or '').strip() == 'deploy_device:aroma'
            ):
                spot = str(d.get('spot') or '').strip()
                dname = str(d.get('name') or '扩香装置').strip()
                if not spot_matches_sub_location(spot, cur_sub_loc):
                    suspended_items.append({
                        'kind': 'deployed_aroma',
                        'item_id': str(d.get('id') or ''),
                        'name': dname,
                        'location': player_loc,
                        'spot': spot,
                        'reason': f'部署于「{spot}」，当前位于「{cur_sub_loc or "主区"}」不跨房生效',
                    })
                    continue
                for h in candidates:
                    _bump(h, 1, f"{dname}(同室扩香L1)")
                effective_items.append({
                    'kind': 'deployed_aroma',
                    'item_id': str(d.get('id') or ''),
                    'name': dname,
                    'aura_name': dname,
                    'level': 1,
                    'tier': 'L1',
                    'target': '',
                    'targets': list(candidates),
                    'location': player_loc,
                    'spot': spot,
                    'desc': f"安置于{player_loc}{('·' + spot) if spot else ''}，室内持续弥漫暗香，轻柔缓和戒备与感官拘谨",
                    'label': f"{dname}(同室扩香L1)",
                })

    # 1.5 Equipped 8-slot wardrobe passive auras (slot-level precision; takes precedence over legacy delivered guess)
    wardrobe_aura_keys = set()
    wardrobe_active_slots = set()
    _legacy_slot_map = {
        'panties': 'panties',
        'legs': 'stockings',
        'bra': 'bra',
        'waist_hand': 'waist',
        'outer': 'nightwear',
        'feet': 'shoes',
    }
    for who in candidates:
        for eq_entry in get_heroine_equipped_wardrobe_items(st, who):
            w_item = eq_entry['item']
            w_slot = eq_entry['slot']
            w_state = eq_entry['state']
            w_name = str(w_item.get('name') or '').strip()
            src_id = str(w_item.get('source_item_id') or '').strip()
            if src_id:
                wardrobe_aura_keys.add((who, 'id', src_id))
            if w_name:
                wardrobe_aura_keys.add((who, 'name', w_name))
            leg_slot = _legacy_slot_map.get(w_slot)
            if leg_slot:
                wardrobe_active_slots.add((who, leg_slot))
            parsed = parse_passive_aura_effect(w_item.get('system_effect'))
            if not parsed:
                continue
            aname, alv, adesc = parsed
            slot_lbl = save_store.WARDROBE_SLOT_LABELS.get(w_slot, w_slot)
            if w_state == 'removed':
                suspended_items.append({
                    'kind': 'wardrobe_aura',
                    'item_id': str(w_item.get('id') or ''),
                    'name': w_name or aname,
                    'aura_name': aname,
                    'target': who,
                    'slot': w_slot,
                    'reason': f'{slot_lbl}已褪下，穿戴光环暂歇',
                })
                continue
            _bump(who, alv, f"{w_name or aname}(穿戴L{alv})")
            effective_items.append({
                'kind': 'wardrobe_aura',
                'item_id': str(w_item.get('id') or ''),
                'name': w_name or aname,
                'aura_name': aname,
                'level': alv,
                'tier': f'L{alv}',
                'target': who,
                'targets': [who],
                'slot': w_slot,
                'desc': adesc,
                'label': f"{w_name or aname}(穿戴L{alv})",
            })

    # 2. Delivered permanent aura keepsakes -> L1/L2 for recipient (slot exclusivity + attire suspension)
    seen_wearable_slots = set(wardrobe_active_slots)
    for d in (items.get('delivered') or ()):
        if not isinstance(d, dict):
            continue
        parsed = parse_passive_aura_effect(d.get('system_effect'))
        if not parsed:
            continue
        aname, alv, adesc = parsed
        who = str(d.get('target') or '').strip()
        if who not in candidates:
            continue
        dname = str(d.get('name') or aname).strip()
        did = str(d.get('id') or '').strip()
        if (did and (who, 'id', did) in wardrobe_aura_keys) or (dname and (who, 'name', dname) in wardrobe_aura_keys):
            continue
        wslot = wearable_aura_slot(d)
        if wslot:
            slot_key = (who, wslot)
            if slot_key in seen_wearable_slots:
                continue
            seen_wearable_slots.add(slot_key)
            att_state = str((attire_map.get(who) or {}).get('state') or 'neat')
            susp_reason = _wearable_aura_suspended_reason(wslot, att_state)
            if susp_reason:
                suspended_items.append({
                    'kind': 'delivered_aura',
                    'item_id': str(d.get('id') or ''),
                    'name': dname,
                    'aura_name': aname,
                    'target': who,
                    'slot': wslot,
                    'reason': susp_reason,
                })
                continue
        _bump(who, alv, f"{dname}(常置L{alv})")
        effective_items.append({
            'kind': 'delivered_aura',
            'item_id': str(d.get('id') or ''),
            'name': dname,
            'aura_name': aname,
            'level': alv,
            'tier': f'L{alv}',
            'target': who,
            'targets': [who],
            'slot': wslot,
            'desc': adesc,
            'label': f"{dname}(常置L{alv})",
        })

    # 3. Carried permanent aura reusable tools -> L1/L2 for heroines in scene
    for a in (items.get('active') or ()):
        if not isinstance(a, dict):
            continue
        if str(a.get('status') or '仓库中') != '仓库中':
            continue
        if str(a.get('usage_mode') or '').strip() != 'reusable_tool':
            continue
        parsed = parse_passive_aura_effect(a.get('system_effect'))
        if not parsed:
            continue
        aname, alv, adesc = parsed
        tname = str(a.get('name') or aname).strip()
        for h in candidates:
            _bump(h, alv, f"{tname}(随身L{alv})")
        if candidates:
            effective_items.append({
                'kind': 'carried_aura',
                'item_id': str(a.get('id') or ''),
                'name': tname,
                'aura_name': aname,
                'level': alv,
                'tier': f'L{alv}',
                'target': '',
                'targets': list(candidates),
                'desc': adesc,
                'label': f"{tname}(随身L{alv})",
            })

    return {
        'levels': levels,
        'sources': sources,
        'items': effective_items,
        'suspended': suspended_items,
    }


def collect_passive_aura_map(state, *, active_cast=None, location=None, sub_location=None):
    """2-tuple wrapper returning (levels, sources) from collect_passive_aura_detail."""
    detail = collect_passive_aura_detail(
        state, active_cast=active_cast, location=location, sub_location=sub_location,
    )
    return detail['levels'], detail['sources']


def _sensual_buff_level(char_buffs, *, aroma_active=False):
    """Return effective sensual/arousal buff tier (0..3) strictly from domain=='sensual' buffs plus passive aura.

    Non-sensual domains (medical / stealth / proxy / mental / physiology) NEVER grant sensual arousal
    or violation mitigation bonuses.
    """
    if isinstance(aroma_active, int) and not isinstance(aroma_active, bool):
        level = max(0, min(2, int(aroma_active)))
    else:
        level = 1 if aroma_active else 0
    if not isinstance(char_buffs, list):
        return level
    tier_map = {'L1': 1, 'L2': 2, 'L3': 3}
    for b in char_buffs:
        if not isinstance(b, dict):
            continue
        if str(b.get('domain') or '').strip().lower() != 'sensual':
            continue
        if int(b.get('turns') or 0) <= 0:
            continue
        lv = tier_map.get(str(b.get('tier') or 'L1').strip().upper(), 1)
        if lv > level:
            level = lv
    return level


def _has_sensual_buff(char_buffs, *, aroma_active=False):
    """True when any active domain=='sensual' buff on the heroine (or active passive aura) amplifies arousal."""
    return _sensual_buff_level(char_buffs, aroma_active=aroma_active) >= 1


_STEALTH_SILENCE_RE = re.compile(r'静默|隔音|静界|归声|消音|无声结界')
_STEALTH_BLINDSPOT_RE = re.compile(r'盲区|偏折|遮掩|防窥|视线|认知')


def collect_stealth_buff_flags(state, *, actor_buffs_map=None, active_cast=None, location='', sub_location=''):
    """Collect active domain=='stealth' buff mechanics (zone silence & actor/host blindspot tier 0..2)."""
    st = state if isinstance(state, dict) else {}
    buffs_root = st.get('buffs') if isinstance(st.get('buffs'), dict) else {}
    intl = st.get('intimate') if isinstance(st.get('intimate'), dict) else {}
    cur_loc = str(location or ((st.get('presence') or {}).get('徐志北') or {}).get('location') or st.get('location') or '')
    cur_sub = str(sub_location if sub_location is not None else (intl.get('sub_location') or ''))
    tier_map = {'L1': 1, 'L2': 2, 'L3': 2}

    zone_silence = False
    zone_silence_level = 0
    zone_silence_names = []
    for zb in (buffs_root.get('zones') or ()):
        if not isinstance(zb, dict) or int(zb.get('turns') or 0) <= 0:
            continue
        if str(zb.get('domain') or '').strip().lower() != 'stealth':
            continue
        if not zone_matches_scene(zb, cur_loc, cur_sub):
            continue
        blob = f"{zb.get('name', '')} {zb.get('effect', '')}"
        if _STEALTH_SILENCE_RE.search(blob):
            zone_silence = True
            lv = tier_map.get(str(zb.get('tier') or 'L1').strip().upper(), 1)
            zone_silence_level = max(zone_silence_level, lv)
            if zb.get('name'):
                zone_silence_names.append(str(zb['name']))

    host_blindspot = 0
    for hb in (buffs_root.get('host') or ()):
        if not isinstance(hb, dict) or int(hb.get('turns') or 0) <= 0:
            continue
        if str(hb.get('domain') or '').strip().lower() != 'stealth':
            continue
        blob = f"{hb.get('name', '')} {hb.get('effect', '')}"
        if _STEALTH_BLINDSPOT_RE.search(blob):
            lv = tier_map.get(str(hb.get('tier') or 'L1').strip().upper(), 1)
            host_blindspot = max(host_blindspot, lv)

    actors_src = actor_buffs_map if isinstance(actor_buffs_map, dict) else (buffs_root.get('actors') or {})
    candidates = [c for c in (active_cast or save_store.HEROINES) if c in save_store.HEROINES]
    blindspot_levels = {}
    for h in candidates:
        lv = host_blindspot
        for ab in (actors_src.get(h) or ()):
            if not isinstance(ab, dict) or int(ab.get('turns') or 0) <= 0:
                continue
            if str(ab.get('domain') or '').strip().lower() != 'stealth':
                continue
            blob = f"{ab.get('name', '')} {ab.get('effect', '')}"
            if _STEALTH_BLINDSPOT_RE.search(blob):
                lv = max(lv, tier_map.get(str(ab.get('tier') or 'L1').strip().upper(), 1))
        if lv > 0:
            blindspot_levels[h] = lv

    max_blindspot = max(blindspot_levels.values(), default=host_blindspot)
    return {
        'zone_silence': zone_silence,
        'zone_silence_level': zone_silence_level,
        'zone_silence_names': zone_silence_names,
        'blindspot_levels': blindspot_levels,
        'max_blindspot_level': max_blindspot,
        'max_stealth_level': max(zone_silence_level, max_blindspot),
    }


def collect_domain_buff_bonuses(state, *, active_cast=None):
    """Collect active mechanical hooks for medical, mental, and proxy buff domains (eliminating text-only buffs)."""
    st = state if isinstance(state, dict) else {}
    buffs_root = st.get('buffs') if isinstance(st.get('buffs'), dict) else {}
    actors_map = buffs_root.get('actors') if isinstance(buffs_root.get('actors'), dict) else {}
    host_list = buffs_root.get('host') if isinstance(buffs_root.get('host'), list) else []
    zone_list = buffs_root.get('zones') if isinstance(buffs_root.get('zones'), list) else []
    candidates = [c for c in (active_cast or save_store.HEROINES) if c in save_store.HEROINES]

    medical_targets = set()
    mental_host = False
    proxy_host = False

    for hb in host_list:
        if not isinstance(hb, dict) or int(hb.get('turns') or 0) <= 0:
            continue
        dom = str(hb.get('domain') or '').strip().lower()
        if dom == 'mental':
            mental_host = True
        elif dom == 'proxy':
            proxy_host = True

    for zb in zone_list:
        if not isinstance(zb, dict) or int(zb.get('turns') or 0) <= 0:
            continue
        dom = str(zb.get('domain') or '').strip().lower()
        if dom == 'mental':
            mental_host = True

    for h in candidates:
        for ab in (actors_map.get(h) or ()):
            if not isinstance(ab, dict) or int(ab.get('turns') or 0) <= 0:
                continue
            dom = str(ab.get('domain') or '').strip().lower()
            if dom == 'medical':
                medical_targets.add(h)
            elif dom == 'mental':
                mental_host = True
            elif dom == 'proxy':
                proxy_host = True

    return {
        'medical_targets': medical_targets,
        'mental_host': mental_host,
        'proxy_host': proxy_host,
    }


def collect_equipped_wardrobe_traits(state, heroine):
    """Return active non-removed wardrobe traits for a heroine."""
    traits = set()
    for eq_entry in get_heroine_equipped_wardrobe_items(state, heroine):
        if eq_entry.get('state') == 'removed':
            continue
        w_meta = (eq_entry.get('item') or {}).get('wardrobe')
        if isinstance(w_meta, dict):
            for t in (w_meta.get('traits') or ()):
                if isinstance(t, str) and t.strip():
                    traits.add(t.strip())
    return traits


def _clock_to_total_minutes(clk):
    if not isinstance(clk, dict):
        return None
    try:
        day = max(1, int(clk.get('day') or 1))
        tm = str(clk.get('time') or '').strip()
        if ':' not in tm:
            return None
        hh, mm = tm.split(':', 1)
        return (day - 1) * 1440 + int(hh) * 60 + int(mm)
    except (ValueError, TypeError):
        return None


def _load_actor_buffs_map(memory_file, actor_buffs_map=None):
    """Read structured Schema v3 actor buffs directly from save_state.json (zero TXT regex)."""
    if isinstance(actor_buffs_map, dict):
        if 'actors' in actor_buffs_map and isinstance(actor_buffs_map['actors'], dict):
            return actor_buffs_map['actors']
        return actor_buffs_map
    try:
        stage_root = os.path.dirname(os.path.dirname(os.path.abspath(memory_file))) if memory_file else BASE_DIR
        st_obj, _, _ = save_store.load_bundle(stage_root)
        return (st_obj.get('buffs') or {}).get('actors') or {}
    except Exception:
        return {}


def _sync_stage_json_state(memory_file, updater):
    """Synchronize structured mutations directly into stage save_state.json without TXT reverse-parsing."""
    try:
        stage_root = os.path.dirname(os.path.dirname(os.path.abspath(memory_file))) if memory_file else BASE_DIR
        if not os.path.isfile(os.path.join(stage_root, save_store.SAVE_STATE_PATH)):
            return
        st_obj, ly_obj, _ = save_store.load_bundle(stage_root)
        updater(st_obj)
        save_store.save_bundle(stage_root, st_obj, ly_obj)
    except Exception:
        pass


def upsert_state_buff(state, scope, target, buff_spec, *, clock=None):
    """Mount or refresh a Schema v3 structured buff directly in state['buffs'] (no TXT regex)."""
    if not isinstance(state, dict) or not isinstance(buff_spec, dict):
        return None
    buffs = state.setdefault('buffs', save_store.default_buffs_state())
    if not isinstance(buffs.get('actors'), dict):
        buffs = save_store.normalize_buffs_state(buffs)
        state['buffs'] = buffs
    sc = scope if scope in save_store.BUFF_SCOPES else 'actor'
    spec = dict(buff_spec)
    if clock and not spec.get('created_clock'):
        spec['created_clock'] = copy.deepcopy(clock)
    if clock and not spec.get('last_tick_clock'):
        spec['last_tick_clock'] = copy.deepcopy(clock)
    norm = save_store.normalize_buff_entry(spec, scope=sc)
    if not norm:
        return None
    if sc == 'host':
        arr = buffs.setdefault('host', [])
        arr[:] = [b for b in arr if b.get('name') != norm['name']]
        arr.append(norm)
        return norm
    if sc == 'zone':
        arr = buffs.setdefault('zones', [])
        key = (norm['name'], norm.get('location', ''), norm.get('sub_location', ''))
        arr[:] = [b for b in arr if (b.get('name'), b.get('location', ''), b.get('sub_location', '')) != key]
        arr.append(norm)
        return norm
    who = str(target or '').strip()
    if who not in save_store.HEROINES:
        norm_h = save_store.normalize_buff_entry(spec, scope='host')
        if norm_h:
            arr = buffs.setdefault('host', [])
            arr[:] = [b for b in arr if b.get('name') != norm_h['name']]
            arr.append(norm_h)
        return norm_h
    arr = buffs.setdefault('actors', {}).setdefault(who, [])
    arr[:] = [b for b in arr if b.get('name') != norm['name']]
    arr.append(norm)
    return norm


def apply_wash_buff_decay(state, washed_heroines, *, new_clock=None, skip_desire_cool_targets=None, calc_notes_out=None):
    """Apply bathing/washing decay to topical washable buffs and 持续_体液锁定 (-8 turns, min floor 4),
    and cool desire one-way toward the lowered floor (only when cur_des > new_floor and no fresh creampie/climax)."""
    if not isinstance(state, dict) or not washed_heroines:
        return []
    wash_set = {h for h in washed_heroines if h in save_store.HEROINES}
    if not wash_set:
        return []
    skip_cool_set = set(skip_desire_cool_targets or ())
    buffs = save_store.normalize_buffs_state(state.get('buffs'))
    state['buffs'] = buffs
    panels = state.get('panels') if isinstance(state.get('panels'), dict) else {}
    expired_out = list(state.get('just_expired_buffs') or [])
    newly_expired = []

    for hname in sorted(wash_set):
        cur_cp = int((panels.get(hname) or {}).get('内射', 0) or 0)
        next_actor = []
        for b in buffs['actors'].get(hname) or []:
            is_fluid_lock = (b.get('name') == '持续_体液锁定' or b.get('domain') == 'physiology')
            if is_fluid_lock:
                old_t = int(b.get('turns') or 0)
                new_t = max(4, old_t - 8) if old_t > 4 else old_t
                fl_floor = fluid_lock_floor_for_turns(new_t, creampie_count=cur_cp)
                nb = dict(
                    b,
                    turns=new_t,
                    domain='physiology',
                    decay_mode='global_turn',
                    effect=f'体内精液残留与激素共振，欲望锁底>={fl_floor}',
                )
                if new_clock:
                    nb['last_tick_clock'] = copy.deepcopy(new_clock)
                next_actor.append(nb)
                if new_t < old_t:
                    des_note_part = ''
                    hp_w = panels.get(hname)
                    if hname not in skip_cool_set and isinstance(hp_w, dict):
                        cur_des_w = int(hp_w.get('欲望', 0) or 0)
                        if cur_des_w > fl_floor:
                            new_des_w = max(fl_floor, cur_des_w - 15)
                            if new_des_w < cur_des_w:
                                hp_w['欲望'] = new_des_w
                                des_note_part = f'，欲望回落 {cur_des_w}→{new_des_w}'
                    _append_calc_note(
                        calc_notes_out, 'physiology', hname,
                        f'{hname} 沐浴清洗后体液残留大幅淡化（体液锁定 {old_t}→{new_t} 轮，锁底 ≥{fl_floor}{des_note_part}）',
                        'info',
                    )
                continue
            if b.get('washable'):
                rec = {
                    'scope': 'actor',
                    'target': hname,
                    'name': b['name'],
                    'domain': b.get('domain', 'sensual'),
                    'effect': b.get('effect', ''),
                }
                if isinstance(new_clock, dict):
                    rec['expired_at'] = copy.deepcopy(new_clock)
                norm_e = save_store.normalize_expired_buff_entry(rec)
                if norm_e:
                    expired_out.append(norm_e)
                    newly_expired.append(norm_e)
                _append_calc_note(
                    calc_notes_out, 'buff', hname,
                    f'{hname} 沐浴冲净体表状态「{b["name"]}」',
                    'info',
                )
                continue
            next_actor.append(b)
        buffs['actors'][hname] = next_actor
        uk_w = f'空耗_连续未纾解_{hname}'
        ctrs_w = state.get('counters')
        if isinstance(ctrs_w, dict) and int(ctrs_w.get(uk_w, 0) or 0) > 0:
            ctrs_w[uk_w] = 0
            _append_calc_note(
                calc_notes_out, 'physiology', hname,
                f'{hname} 沐浴清洗后身心清爽，欲求积压已平复',
                'positive',
            )

    if newly_expired:
        state['just_expired_buffs'] = expired_out[-save_store.MAX_EXPIRED_BUFF_NOTICES:]
    return newly_expired


def tick_state_buffs(
    state,
    *,
    shame_events=None,
    present_actors=None,
    new_clock=None,
    overnight=False,
    clear_prev_expired=True,
    offstage_minutes_per_turn=45,
    washed_heroines=None,
    preserve_overnight_keys=None,
    calc_notes_out=None,
):
    """Pure-JSON Schema v3 buff lifecycle tick:
    - host & zone buffs decrement by 1 per action (cleared overnight unless preserved);
    - physiology buffs (持续_体液锁定) decrement by 1 per action and extra 6 overnight (bathing cuts -8, floor 4);
    - actor item buffs (presence_or_clock) decrement by 1 when present, or 1 per >=45m elapsed clock when offstage with carry_minutes;
    - expired buffs emit one-shot notices into state['just_expired_buffs'];
    - creampie events mount/refresh 24-turn 持续_体液锁定.
    """
    if not isinstance(state, dict):
        return []
    buffs = save_store.normalize_buffs_state(state.get('buffs'))
    state['buffs'] = buffs
    expired_out = [] if clear_prev_expired else list(state.get('just_expired_buffs') or [])
    present_set = set(present_actors or ())
    preserve_set = set(preserve_overnight_keys or ())
    panels = state.get('panels') if isinstance(state.get('panels'), dict) else {}
    cur_min = _clock_to_total_minutes(new_clock)

    def _record_expired(scope, target, b):
        rec = {
            'scope': scope,
            'target': target,
            'name': b['name'],
            'domain': b.get('domain', 'sensual'),
            'effect': b.get('effect', ''),
        }
        if isinstance(new_clock, dict):
            rec['expired_at'] = copy.deepcopy(new_clock)
        if scope == 'zone':
            rec['location'] = b.get('location', '')
            rec['sub_location'] = b.get('sub_location', '')
        norm_e = save_store.normalize_expired_buff_entry(rec)
        if norm_e:
            expired_out.append(norm_e)

    # 1. Host buffs
    next_host = []
    for b in buffs['host']:
        if overnight and ('host', '系统宿主', b.get('name')) in preserve_set:
            nb = dict(b)
            if new_clock:
                nb['last_tick_clock'] = copy.deepcopy(new_clock)
            next_host.append(nb)
            continue
        if overnight and b.get('decay_mode') == 'overnight_decay':
            rem = max(0, int(b.get('turns') or 0) - 2)
        else:
            rem = 0 if overnight else (int(b.get('turns') or 0) - 1)
        if rem <= 0:
            _record_expired('host', '系统宿主', b)
        else:
            nb = dict(b, turns=rem)
            if new_clock:
                nb['last_tick_clock'] = copy.deepcopy(new_clock)
            next_host.append(nb)
    buffs['host'] = next_host

    # 2. Zone buffs
    next_zones = []
    for b in buffs['zones']:
        if overnight and ('zone', b.get('location') or '', b.get('name')) in preserve_set:
            nb = dict(b)
            if new_clock:
                nb['last_tick_clock'] = copy.deepcopy(new_clock)
            next_zones.append(nb)
            continue
        if overnight and b.get('decay_mode') == 'overnight_decay':
            rem = max(0, int(b.get('turns') or 0) - 2)
        else:
            rem = 0 if overnight else (int(b.get('turns') or 0) - 1)
        if rem <= 0:
            loc_lbl = b.get('location') or '当前场所'
            if b.get('sub_location'):
                loc_lbl = f"{loc_lbl}·{b['sub_location']}"
            _record_expired('zone', loc_lbl, b)
        else:
            nb = dict(b, turns=rem)
            if new_clock:
                nb['last_tick_clock'] = copy.deepcopy(new_clock)
            next_zones.append(nb)
    buffs['zones'] = next_zones

    # 3. Actor buffs
    step_mins = max(15, int(offstage_minutes_per_turn))
    for hname in save_store.HEROINES:
        cur_cp = int((panels.get(hname) or {}).get('内射', 0) or 0)
        next_actor = []
        for b in buffs['actors'].get(hname) or []:
            old_turns = int(b.get('turns') or 0)
            is_fluid_lock = (b.get('name') == '持续_体液锁定' or b.get('domain') == 'physiology')
            if is_fluid_lock:
                dec = 6 if overnight else 1
                rem = max(0, old_turns - dec)
                if rem <= 0:
                    _record_expired('actor', hname, b)
                else:
                    fl_floor = fluid_lock_floor_for_turns(rem, creampie_count=cur_cp)
                    nb = dict(
                        b,
                        turns=rem,
                        domain='physiology',
                        decay_mode='global_turn',
                        effect=f'体内精液残留与激素共振，欲望锁底>={fl_floor}',
                    )
                    if new_clock:
                        nb['last_tick_clock'] = copy.deepcopy(new_clock)
                    next_actor.append(nb)
                continue

            if overnight:
                if ('actor', hname, b.get('name')) in preserve_set:
                    nb = dict(b)
                    nb.pop('carry_minutes', None)
                    if new_clock:
                        nb['last_tick_clock'] = copy.deepcopy(new_clock)
                    next_actor.append(nb)
                elif b.get('decay_mode') == 'overnight_decay':
                    rem_od = max(0, old_turns - 2)
                    if rem_od <= 0:
                        _record_expired('actor', hname, b)
                    else:
                        nb = dict(b, turns=rem_od)
                        nb.pop('carry_minutes', None)
                        if new_clock:
                            nb['last_tick_clock'] = copy.deepcopy(new_clock)
                        next_actor.append(nb)
                else:
                    _record_expired('actor', hname, b)
                continue

            dmode = b.get('decay_mode') or 'presence_or_clock'
            next_carry = 0
            if dmode == 'global_turn' or hname in present_set or cur_min is None:
                dec = 1
                ticked_clk = copy.deepcopy(new_clock) if new_clock else b.get('last_tick_clock')
            else:
                last_min = _clock_to_total_minutes(b.get('last_tick_clock') or b.get('created_clock'))
                if last_min is None:
                    dec = 0
                    ticked_clk = copy.deepcopy(new_clock)
                else:
                    carry = max(0, min(step_mins - 1, int(b.get('carry_minutes') or 0)))
                    total_elapsed = carry + max(0, cur_min - last_min)
                    dec = total_elapsed // step_mins
                    next_carry = total_elapsed % step_mins
                    ticked_clk = copy.deepcopy(new_clock)

            rem = max(0, old_turns - dec)
            if rem <= 0:
                _record_expired('actor', hname, b)
            else:
                nb = dict(b, turns=rem)
                if next_carry > 0:
                    nb['carry_minutes'] = next_carry
                else:
                    nb.pop('carry_minutes', None)
                if ticked_clk:
                    nb['last_tick_clock'] = ticked_clk
                next_actor.append(nb)
        buffs['actors'][hname] = next_actor

    # 4. Mount / refresh 24-turn fluid lock on creampie events
    if isinstance(shame_events, dict):
        t06 = _event_tag('SHAME_06')
        t07 = _event_tag('SHAME_07')
        for char, tags in shame_events.items():
            if char not in save_store.HEROINES or not isinstance(tags, list):
                continue
            if t06 in tags or t07 in tags:
                cur_cp = int((panels.get(char) or {}).get('内射', 0) or 0)
                fl_floor = fluid_lock_floor_for_turns(24, creampie_count=cur_cp)
                upsert_state_buff(
                    state,
                    'actor',
                    char,
                    {
                        'name': '持续_体液锁定',
                        'domain': 'physiology',
                        'tier': 'L3',
                        'turns': 24,
                        'decay_mode': 'global_turn',
                        'effect': f'体内精液残留与激素共振，欲望锁底>={fl_floor}',
                    },
                    clock=new_clock,
                )

    state['just_expired_buffs'] = expired_out[-save_store.MAX_EXPIRED_BUFF_NOTICES:]
    if washed_heroines:
        apply_wash_buff_decay(state, washed_heroines, new_clock=new_clock, calc_notes_out=calc_notes_out)
    return state['just_expired_buffs']


CHARM_TIERS = (
    {
        'tier': 0, 'min': 0, 'max': 67, 'name': '气场受挫', 'next_at': 68,
        'aff_bonus': 0, 'violation_mitigation': 0.0, 'deep_mitigation': 0.0,
        'shame_extra_drop': 0, 'orgasm_mult_bonus': 0.0, 'shop_discount': 1.0,
        'release_vigor_cost': 14, 'bt_floor': 75, 'brief': '近期失态令从容气度略显动摇',
        'summary': '气场偏弱（释放耐力-14 · 魅力突破门限75；重整至 68 恢复常态，75 起解锁高阶增益）',
    },
    {
        'tier': 1, 'min': 68, 'max': 74, 'name': '清俊克制', 'next_at': 75,
        'aff_bonus': 0, 'violation_mitigation': 0.0, 'deep_mitigation': 0.0,
        'shame_extra_drop': 0, 'orgasm_mult_bonus': 0.0, 'shop_discount': 1.0,
        'release_vigor_cost': 12, 'bt_floor': 70, 'brief': '气度沉稳克制',
        'summary': '稳健起步（升至 75 阶解锁破冰好感+1、轻中越界减罚25%、商城9折）',
    },
    {
        'tier': 2, 'min': 75, 'max': 84, 'name': '锋芒初显', 'next_at': 85,
        'aff_bonus': 1, 'violation_mitigation': 0.25, 'deep_mitigation': 0.0,
        'shame_extra_drop': 0, 'orgasm_mult_bonus': 0.0, 'shop_discount': 0.90,
        'release_vigor_cost': 11, 'bt_floor': 60, 'brief': '高魅力压场：临近压迫与目光停留具显著磁吸感，正面破冰更易松动防备',
        'summary': '正面好感+1 · 轻中越界减罚25% · 魅力突破门限60(+2欲) · 商城9折 · 释放耐力-11',
    },
    {
        'tier': 3, 'min': 85, 'max': 94, 'name': '磁吸掌控', 'next_at': 95,
        'aff_bonus': 1, 'violation_mitigation': 0.40, 'deep_mitigation': 0.0,
        'shame_extra_drop': 1, 'orgasm_mult_bonus': 0.08, 'shop_discount': 0.85,
        'release_vigor_cost': 9, 'bt_floor': 60, 'brief': '极强磁吸掌控：贴近半步即可令对方呼吸失拍，亲密节奏拿捏游刃有余',
        'summary': '正面好感+1 · 轻中越界减罚40% · C档破防额外-1羞耻 · 高潮+8% · 商城85折 · 释放耐力-9',
    },
    {
        'tier': 4, 'min': 95, 'max': 100, 'name': '深渊魅影', 'next_at': None,
        'aff_bonus': 2, 'violation_mitigation': 0.50, 'deep_mitigation': 0.20,
        'shame_extra_drop': 2, 'orgasm_mult_bonus': 0.15, 'shop_discount': 0.85,
        'release_vigor_cost': 8, 'bt_floor': 60, 'brief': '深渊魅影气场：极具压倒性荷尔蒙引力，高羞耻防线亦会在凝视与低语下先一步发软',
        'summary': '正面好感+2 · 轻中越界减罚50%/重度20% · C档额外-2羞耻 · 高潮+15% · 商城85折 · 释放耐力-8',
    },
)

BODY_DEV_LEVEL_LABELS = {0: '生涩防备', 1: '敏感初开', 2: '熟稔沉溺', 3: '彻底开发'}
MAX_BODY_ACTS_PER_TURN = 2

_BODY_ACT_PATTERNS = {
    'oral': re.compile(
        r'口交|深喉|吞精|含住[^\n。！？]{0,8}(?:舔|吮|吞|弄|鸡巴|肉棒|龟头|阳具|乳头|奶头)|'
        r'(?:舔|吮|吸|吃|含)[^\n。！？]{0,8}(?:鸡巴|肉棒|龟头|阴蒂|小穴|骚逼|嫩逼)|'
        r'唇舌[^\n。！？]{0,8}(?:侍奉|包裹|舔)|舌尖[^\n。！？]{0,6}(?:绕|舔|勾)'
    ),
    'hand': re.compile(
        r'手交|套弄|撸动|纤手[^\n。！？]{0,8}(?:握|抚|揉|侍奉)|握住[^\n。！？]{0,8}(?:上下|缓缓|揉搓|鸡巴|肉棒)|'
        r'(?:撸|套弄|揉搓|把玩)[^\n。！？]{0,8}(?:鸡巴|肉棒|龟头)|十指相扣[^\n。！？]{0,10}(?:磨|压|吻)'
    ),
    'chest': re.compile(
        r'乳交|胸推|夹住[^\n。！？]{0,8}(?:磨|蹭|耸|鸡巴|肉棒)|'
        r'(?:揉捏|揉|捏|摸|抓|掐|搓|托|捧|吮吸|含住|舔|吮|轻咬|咬)[^\n。！？]{0,8}(?:胸|胸部|乳|乳房|双乳|奶子|大奶|奶头|乳头|乳晕|峰|尖)|'
        r'(?:奶子|大奶|乳房|双乳|胸部|乳头|奶头)[^\n。！？]{0,8}(?:被揉|被捏|被摸|被抓|被掐|被吮|被舔|变形|挤出|贴|压|晃)|'
        r'锁骨[^\n。！？]{0,8}(?:舔|吮|吻痕)'
    ),
    'foot': re.compile(r'足交|黑丝[^\n。！？]{0,8}(?:踩|蹭|勾|抚|脱)|(?:玉足|足弓|足心|脚背|脚踝|脚趾)[^\n。！？]{0,10}(?:吻|舔|吮|揉|握|踩|蹭)'),
    'core': re.compile(
        r'内射|外射|素股|抽插|顶弄|指尖探入|深处撞击|整根(?:没入|进出|顶|插|操)|'
        r'(?:插入|进入|插进|顶进|捅进|操进|肏进|干进|抠进)[^\n。！？]{0,8}(?:体内|深处|花|湿热|小穴|穴口|骚逼|嫩逼|逼)|'
        r'(?:操|肏|干|插|捅|顶|抠|撞)[^\n。！？]{0,8}(?:小穴|骚逼|嫩逼|穴口|穴肉|阴蒂|逼)|'
        r'(?:鸡巴|肉棒|龟头)[^\n。！？]{0,10}(?:顶进|插进|操进|捅进|没入|抵住|进出|抽插|埋进|撞|操|肏|磨蹭)'
    ),
}

_MALE_DIRECT_STIM_SERVICE_RE = re.compile(
    r'口交|深喉|吞精|手交|套弄|撸动|乳交|胸推|足交|'
    r'(?:含住|含入|吞含|舔|吮|吮吸|握住|攥住|夹住|揉搓|撸|套弄|把玩|踩|磨蹭)[^\n。！？]{0,8}(?:鸡巴|肉棒|龟头|阳具|性器|下身|硬挺|胀痛|肉柱|分身)|'
    r'(?:鸡巴|肉棒|龟头|阳具|性器|肉柱)[^\n。！？]{0,10}(?:被含|被舔|被吮|被握|被撸|被套弄|被夹|被踩|被蹭|磨蹭|埋进(?:胸|双乳|乳沟)|抵在(?:唇|嘴|足心|脚心|胸))'
)
_MALE_DIRECT_STIM_CORE_RE = re.compile(
    r'内射|外射|素股|抽插|顶弄|深处撞击|整根(?:没入|进出|顶|插|操)|'
    r'(?:插入|进入|插进|顶进|捅进|操进|肏进|干进)[^\n。！？]{0,8}(?:体内|深处|花|湿热|小穴|穴口|骚逼|嫩逼|逼)|'
    r'(?:鸡巴|肉棒|龟头|阳具|肉柱)[^\n。！？]{0,10}(?:顶进|插进|操进|捅进|没入|抵住|进出|抽插|埋进|撞|操|肏)'
)


def detect_male_direct_stim(prose_text):
    """区分针对主角生殖器的直接刺激（侍奉/核心性交）与主角单方面亲吻/爱抚女主部位（防早泄）。"""
    text = str(prose_text or '')
    if not text.strip():
        return {'service': False, 'core': False}
    return {
        'service': bool(_MALE_DIRECT_STIM_SERVICE_RE.search(text)),
        'core': bool(_MALE_DIRECT_STIM_CORE_RE.search(text)),
    }


def charm_tier_info(charm):
    val = max(0, min(100, int(charm or 0)))
    for row in CHARM_TIERS:
        if row['min'] <= val <= row['max']:
            return dict(row, charm=val)
    return dict(CHARM_TIERS[0], charm=val)


def body_dev_level(score):
    val = max(0, min(100, int(score or 0)))
    if val >= 80:
        return 3
    if val >= 50:
        return 2
    if val >= 20:
        return 1
    return 0


def _prioritize_body_zones(heroine, zones, limit=MAX_BODY_ACTS_PER_TURN):
    clean = list(dict.fromkeys(z for z in (zones or ()) if z in save_store.BODY_ZONES))
    if len(clean) <= limit:
        return clean
    sig = save_store.HEROINE_SIGNATURE_ZONES.get(heroine)
    def _rank(z):
        if z == sig:
            return 0
        if z == 'core':
            return 1
        return 2
    return sorted(clean, key=_rank)[:limit]


def _append_calc_note(calc_notes_out, scope, target, text, level='info'):
    """Append a deduplicated structured backend calculation note for transparent settlement receipt."""
    if not isinstance(calc_notes_out, list):
        return
    clean = str(text or '').strip()
    if not clean:
        return
    entry = {
        'scope': str(scope or 'mechanics'),
        'target': str(target or ''),
        'text': clean,
        'level': str(level or 'info'),
    }
    if not any(x.get('text') == clean and x.get('target') == entry['target'] for x in calc_notes_out if isinstance(x, dict)):
        calc_notes_out.append(entry)


def infer_body_acts_from_prose(prose_text, events, explicit_acts=None, *, intimate_active=None, calc_notes_out=None):
    """Merge Stage 2 body_acts with scoped prose fallback (prefer explicit Stage 2 body_acts; disable blind guessing in daily turns)."""
    out = {}
    if isinstance(explicit_acts, dict):
        for who, zones in explicit_acts.items():
            if who in save_store.HEROINES and isinstance(zones, list):
                clean = list(dict.fromkeys(z for z in zones if z in save_store.BODY_ZONES))[:MAX_BODY_ACTS_PER_TURN]
                if clean:
                    out[who] = clean
    text = str(prose_text or '')
    if not text:
        return out
    shame_ev = (events or {}).get('shame_events') or {}
    ds_ev = (events or {}).get('ds_events') or {}
    # Narrow fallback eligibility: only mid/deep/heavy C or climax tags (or explicit intimate_active + physical/C touch)
    strong_intimate_s = {
        _event_tag('SHAME_02'), _event_tag('SHAME_03'), _event_tag('SHAME_04'),
        _event_tag('SHAME_05'), _event_tag('SHAME_06'), _event_tag('SHAME_07'),
    }
    light_intimate_s = {_event_tag('SHAME_01'), _event_tag('SHAME_08'), _event_tag('SHAME_09')}
    climax_d = {_event_tag('DS_14'), _event_tag('DS_15'), _event_tag('DS_16'), _event_tag('DS_17')}
    phys_d = {_event_tag('DS_04')}
    engaged = []
    for h in save_store.HEROINES:
        s_set = set(shame_ev.get(h) or ())
        d_set = set(ds_ev.get(h) or ())
        has_strong = bool((s_set & strong_intimate_s) or (d_set & climax_d))
        if has_strong:
            engaged.append(h)
        elif intimate_active is True and bool((s_set & light_intimate_s) or (d_set & phys_d)):
            engaged.append(h)
    if not engaged:
        return out
    detected = [z for z, pat in _BODY_ACT_PATTERNS.items() if pat.search(text)]
    if not detected:
        return out
    for h in engaged:
        if h not in out:
            if len(engaged) == 1 or h in text:
                picked = _prioritize_body_zones(h, detected, limit=MAX_BODY_ACTS_PER_TURN)
                out[h] = picked
                labels = '、'.join(save_store.BODY_ZONE_LABELS.get(z, z) for z in picked)
                _append_calc_note(calc_notes_out, 'body', h, f'{h} 亲密正文补识部位：{labels}（副模型未显式填 body_acts）', 'info')
    return out


def derive_heroine_body_cues(body_dev, existing_cues=None):
    """Deterministically unlock up to 2 conditioned body-memory cues per heroine from body_dev (Lv.2 >= 50)."""
    bd = body_dev if isinstance(body_dev, dict) else {}
    prev = existing_cues if isinstance(existing_cues, dict) else {}
    out = {}
    for hname in save_store.HEROINES:
        h_bd = bd.get(hname) if isinstance(bd.get(hname), dict) else {}
        unlocked = []
        valid_ids = {c['id'] for c in save_store.HEROINE_BODY_CUES.get(hname, ())}
        for old_id in (prev.get(hname) or ()):
            if isinstance(old_id, str) and old_id in valid_ids and old_id not in unlocked:
                unlocked.append(old_id)
        for cue in save_store.HEROINE_BODY_CUES.get(hname, ()):
            cid = cue['id']
            if cid in unlocked:
                continue
            min_dev = int(cue.get('min_dev', 50))
            if any(int(h_bd.get(z, 0) or 0) >= min_dev for z in cue.get('zones', ())):
                unlocked.append(cid)
        out[hname] = unlocked[:2]
    return out


def detect_body_cue_triggers(player_input, prose_text, unlocked_cues, active_cast, cooldown_map=None):
    """Detect whether player_input or prose_text subtly activates an unlocked heroine body cue (1-turn per-heroine cooldown)."""
    in_text = str(player_input or '')
    pr_text = str(prose_text or '')
    combined = f'{in_text}\n{pr_text}'
    if not combined.strip():
        return []
    cues_map = unlocked_cues if isinstance(unlocked_cues, dict) else {}
    cd_map = cooldown_map if isinstance(cooldown_map, dict) else {}
    triggered = []
    seen_h = set()
    for hname in (active_cast or ()):
        if hname not in save_store.HEROINES or hname in seen_h:
            continue
        seen_h.add(hname)
        if int(cd_map.get(hname, 0) or 0) > 0:
            continue
        h_unlocked = [cid for cid in (cues_map.get(hname) or ()) if cid in save_store.HEROINE_BODY_CUE_INDEX]
        if not h_unlocked:
            continue
        for cid in h_unlocked:
            meta = save_store.HEROINE_BODY_CUE_INDEX[cid]
            hit_kw = next((kw for kw in meta.get('keywords', ()) if kw and kw in combined), '')
            if hit_kw:
                triggered.append({
                    'heroine': hname,
                    'id': cid,
                    'name': meta['name'],
                    'keyword': hit_kw,
                    'from_input': hit_kw in in_text,
                })
                break
    return triggered


ACTION_ECONOMY_FLOOR = {"A": (2, 2), "B": (3, 2), "C": (4, 3)}
BODY_DEV_ECON_REWARDS = {1: (6, 5), 2: (10, 8), 3: (15, 12)}
SYNCED_CLIMAX_ECON_REWARD = (10, 8)
KEEPSAKE_NEW_ECON_REWARD = (6, 4)


def process_host_system(host_events, shame_events, memory_file, *, action_floor=None, host_skills=None, stamina_max=100, proxy_buff_active=False, calc_notes_out=None):
    """
    宿主核心引擎：三轨主次协同结算、连续守护独立入账、有效行动保底、动态体力代偿与魅力精进
    """
    if not host_events and not shame_events and not action_floor:
        return {}
    if not os.path.exists(memory_file):
        return {}
        
    with open(memory_file, "r", encoding="utf-8") as f:
        content = f.read()
        
    match_host = re.search(r"\[系统宿主\].*?积分\s*(-?\d+).*?经验值\s*(-?\d+).*?体力\s*(-?\d+).*?商业嗅觉\s*(-?\d+)", content)
    if not match_host:
        return {}
    match_charm = re.search(r"\[系统宿主\].*?魅力\s*(-?\d+)", content)
        
    cur_pts = int(match_host.group(1))
    cur_exp = int(match_host.group(2))
    cur_sta = int(match_host.group(3))
    cur_biz = int(match_host.group(4))
    cur_charm = int(match_charm.group(1)) if match_charm else 70
    
    # 1. 三轨主次协同结算 + HOST_07 连续守护独立里程碑（同经济标签单轮去重防刷）
    track1 = {"pts": 0, "exp": 0, "biz": 0, "name": "堕落侵蚀"}
    track2 = {"pts": 0, "exp": 0, "biz": 0, "name": "日常温馨"}
    track3 = {"pts": 0, "exp": 0, "biz": 0, "name": "商业权力"}
    guard_bonus = {"pts": 0, "exp": 0}
    seen_econ_tags = set()
    
    if host_events:
        for tag in host_events:
            if tag in seen_econ_tags:
                continue
            if tag == _event_tag('HOST_01'):
                seen_econ_tags.add(tag)
                track1["pts"] += _event_param('HOST_01', 'track1_pts_01'); track1["exp"] += _event_param('HOST_01', 'track1_exp_02')
            elif tag == _event_tag('HOST_02'):
                seen_econ_tags.add(tag)
                track1["pts"] += _event_param('HOST_02', 'track1_pts_01'); track1["exp"] += _event_param('HOST_02', 'track1_exp_02')
            elif tag == _event_tag('HOST_03'):
                seen_econ_tags.add(tag)
                track1["pts"] += _event_param('HOST_03', 'track1_pts_01'); track1["exp"] += _event_param('HOST_03', 'track1_exp_02')
            elif tag == _event_tag('HOST_04'):
                seen_econ_tags.add(tag)
                track1["pts"] += _event_param('HOST_04', 'track1_pts_01'); track1["exp"] += _event_param('HOST_04', 'track1_exp_02')
            elif tag == _event_tag('HOST_05'):
                seen_econ_tags.add(tag)
                track2["pts"] += _event_param('HOST_05', 'track2_pts_01'); track2["exp"] += _event_param('HOST_05', 'track2_exp_02')
            elif tag == _event_tag('HOST_06'):
                seen_econ_tags.add(tag)
                track2["pts"] += _event_param('HOST_06', 'track2_pts_01'); track2["exp"] += _event_param('HOST_06', 'track2_exp_02')
            elif tag == _event_tag('HOST_07'):
                seen_econ_tags.add(tag)
                guard_bonus["pts"] += _event_param('HOST_07', 'track2_pts_01'); guard_bonus["exp"] += _event_param('HOST_07', 'track2_exp_02')
            elif tag == _event_tag('HOST_08'):
                seen_econ_tags.add(tag)
                track2["pts"] += _event_param('HOST_08', 'track2_pts_01'); track2["exp"] += _event_param('HOST_08', 'track2_exp_02')
            elif tag == _event_tag('HOST_09'):
                seen_econ_tags.add(tag)
                track3["pts"] += _event_param('HOST_09', 'track3_pts_01'); track3["exp"] += _event_param('HOST_09', 'track3_exp_02'); track3["biz"] += _event_param('HOST_09', 'track3_biz_03')
            elif tag == _event_tag('HOST_10'):
                seen_econ_tags.add(tag)
                track3["pts"] += _event_param('HOST_10', 'track3_pts_01'); track3["exp"] += _event_param('HOST_10', 'track3_exp_02'); track3["biz"] += _event_param('HOST_10', 'track3_biz_03')
            elif tag == _event_tag('HOST_11'):
                seen_econ_tags.add(tag)
                track3["pts"] += _event_param('HOST_11', 'track3_pts_01'); track3["exp"] += _event_param('HOST_11', 'track3_exp_02'); track3["biz"] += _event_param('HOST_11', 'track3_biz_03')

    h_skills = set(host_skills or ())
    biz_radar_bonus = 0
    if bool({'biz_mastery', 'biz_radar'} & h_skills) and (track3["pts"] > 0 or track3["biz"] > 0):
        if track3["pts"] > 0:
            track3["pts"] += max(1, int(round(track3["pts"] * 0.15)))
        if track3["exp"] > 0:
            track3["exp"] += max(1, int(round(track3["exp"] * 0.15)))
        if cur_biz >= 80:
            track3["pts"] += 3
            track3["exp"] += 3
            print(" 📈 [宿主专长·商战统御] 嗅觉已满80（深局棋手），额外嗅觉自动折算为积分 +3、经验 +3，商业轨道积分/经验 +15%。")
            _append_calc_note(calc_notes_out, 'host', '系统宿主', '宿主专长·商战统御：商业轨积分/经验 +15%，并额外折算 +3分/+3经', 'positive')
        else:
            biz_radar_bonus = 2
            print(" 📈 [宿主专长·商战统御] 商业嗅觉额外 +2，商业轨道积分/经验 +15%。")
            _append_calc_note(calc_notes_out, 'host', '系统宿主', '宿主专长·商战统御：商业轨积分/经验 +15%，商业嗅觉额外 +2', 'positive')
    if proxy_buff_active and (track3["pts"] > 0 or track3["biz"] > 0):
        if track3["pts"] > 0:
            track3["pts"] += max(1, int(round(track3["pts"] * 0.15)))
        if track3["exp"] > 0:
            track3["exp"] += max(1, int(round(track3["exp"] * 0.15)))
        biz_radar_bonus += 2
        print(" ♟️ [宿主引擎·代行法则] 商业轨积分/经验 +15%，商业嗅觉额外 +2。")
        _append_calc_note(calc_notes_out, 'proxy', '系统宿主', '代行法则生效：商业轨积分/经验 +15%、商业嗅觉额外 +2', 'positive')
    tracks = sorted([track1, track2, track3], key=lambda t: (t["pts"], t["exp"]), reverse=True)
    best_track = tracks[0]
    strategist_bonus = (cur_biz >= 80)

    pts_gain = best_track["pts"]
    exp_gain = best_track["exp"]
    synergy_names = []
    for sec in tracks[1:]:
        if sec["pts"] > 0 or sec["exp"] > 0:
            pts_gain += int(round(sec["pts"] * 0.5))
            exp_gain += int(round(sec["exp"] * 0.5))
            synergy_names.append(sec["name"])

    if (pts_gain > 0 or exp_gain > 0) and strategist_bonus:
        if pts_gain > 0:
            pts_gain += max(1, int(round(pts_gain * 0.15)))
        if exp_gain > 0:
            exp_gain += max(1, int(round(exp_gain * 0.15)))
        _append_calc_note(calc_notes_out, 'host', '系统宿主', f'深局棋手(商业嗅觉{cur_biz}≥80)：三轨积分/经验 +15%', 'positive')

    floor_applied = False
    if action_floor:
        f_pts = max(0, int(action_floor[0] or 0))
        f_exp = max(0, int(action_floor[1] or 0))
        if f_pts > pts_gain or f_exp > exp_gain:
            pts_gain = max(pts_gain, f_pts)
            exp_gain = max(exp_gain, f_exp)
            floor_applied = True
            _append_calc_note(calc_notes_out, 'host', '系统宿主', f'有效推进保底：补齐至积分+{pts_gain}/经验+{exp_gain}', 'info')

    total_pts_gain = pts_gain + guard_bonus["pts"]
    total_exp_gain = exp_gain + guard_bonus["exp"]
    if total_pts_gain > 0 or total_exp_gain > 0:
        cur_pts += total_pts_gain
        cur_exp += total_exp_gain
        parts = []
        if best_track["pts"] > 0 or best_track["exp"] > 0:
            syn_note = f"+{'/'.join(synergy_names)}×50%" if synergy_names else ""
            bonus_note = "（深局棋手+15%）" if strategist_bonus else ""
            parts.append(f"【{best_track['name']}】主轨{syn_note}{bonus_note}")
            if synergy_names:
                _append_calc_note(calc_notes_out, 'host', '系统宿主', f'三轨协同：主轨【{best_track["name"]}】+ 次轨{"/".join(synergy_names)}×50%', 'info')
        if floor_applied:
            parts.append("有效推进保底")
        if guard_bonus["pts"] > 0 or guard_bonus["exp"] > 0:
            parts.append(f"连续守护独立+{guard_bonus['pts']}分/+{guard_bonus['exp']}经")
            _append_calc_note(calc_notes_out, 'host', '系统宿主', f'连续守护5回合里程碑：独立入账 +{guard_bonus["pts"]}分/+{guard_bonus["exp"]}经', 'positive')
        print(f" 🏆 [宿主引擎] 经济结算（{' / '.join(parts)}）：积分+{total_pts_gain} 经验+{total_exp_gain}")

    # 商业嗅觉独立入账（基础单轮上限 +20，biz_radar 专长 +2 独立叠加防 HOST_11 截断；满 100 溢出自动按 1:2 折算积分/1:1 折算经验）
    biz_gain = min(20, max(0, int(track3["biz"]))) + biz_radar_bonus
    if biz_gain > 0:
        if cur_biz + biz_gain > 100:
            overflow_biz = (cur_biz + biz_gain) - 100
            applied_biz = max(0, 100 - cur_biz)
            cur_biz = 100
            ov_pts = overflow_biz * 2
            ov_exp = overflow_biz
            cur_pts += ov_pts
            cur_exp += ov_exp
            print(f" 📈 [宿主引擎] 商业嗅觉满阶溢出折算：嗅觉+{applied_biz}(封顶100)，溢出 {overflow_biz} 点转积分 +{ov_pts}、经验 +{ov_exp}")
            _append_calc_note(calc_notes_out, 'host', '系统宿主', f'商业嗅觉满100溢出折算：{overflow_biz}点 → 积分+{ov_pts}/经验+{ov_exp}', 'positive')
        else:
            cur_biz += biz_gain
            print(f" 📈 [宿主引擎] 商业嗅觉独立结算 +{biz_gain}")

    # 2. 商城动态扣费、体力与魅力结算
    charm_boosted = False
    if host_events:
        for tag in host_events:
            if tag.startswith(_event_tag('HOST_12')[:-1]):
                try:
                    cost = int(tag.split("_")[1])
                    cur_pts -= cost
                    print(f" 🛒 [宿主引擎] 商城兑换，扣除 {cost} 积分。")
                except (ValueError, TypeError):
                    pass
            elif tag == _event_tag('HOST_13'): cur_sta -= _event_param('HOST_13', 'cur_sta_01')
            elif tag == _event_tag('HOST_14'): cur_sta -= _event_param('HOST_14', 'cur_sta_01')
            elif tag == _event_tag('HOST_15'): cur_sta = max(int(_event_param('HOST_15', 'cur_sta_01')), int(stamina_max or 100))
            elif tag == _event_tag('HOST_16') and not charm_boosted:
                cur_charm += _event_param('HOST_16', 'cur_charm_01')
                charm_boosted = True
                print(f" ✨ [宿主引擎] 触发【优雅掌控_魅力精进】，宿主魅力 +{ _event_param('HOST_16', 'cur_charm_01') } -> {min(100, cur_charm)}")
            
    # 3. 跨模块肾上腺素监控
    adrenaline = False
    if host_events and (_event_tag('HOST_03') in host_events or _event_tag('HOST_04') in host_events):
        adrenaline = True
    if shame_events:
        for tags in shame_events.values():
            if _event_tag('SHAME_07') in tags:
                adrenaline = True
                
    if adrenaline:
        cur_sta += 30
        print(f" 🩸 [宿主引擎] 目标防线崩塌！宿主获得肾上腺素奖励：体力 +30")
        _append_calc_note(calc_notes_out, 'host', '系统宿主', '防线崩塌/首次核爆肾上腺素：宿主体力 +30', 'positive')
        
    sta_cap = max(100, int(stamina_max or 100))
    cur_sta = min(sta_cap, max(0, cur_sta))
    cur_biz = min(100, max(0, cur_biz))
    cur_charm = min(100, max(0, cur_charm))
    
    return {
        "积分": cur_pts,
        "经验值": cur_exp,
        "体力": cur_sta,
        "魅力": cur_charm,
        "商业嗅觉": cur_biz
    }

def process_shame_system(shame_events, memory_file, *, privacy='open_public', host_charm=70, body_acts=None, aroma_targets=None, inter_heroine_active=False, shame19_last_action=None, current_action=None, shame19_used_out=None, actor_buffs_map=None, wardrobe_traits_map=None, calc_notes_out=None):
    """
    语义化规则包：羞耻系统后台自动化物理计算引擎
    将 AI 前端的打标（如 'C烈度_轻度', '首次', '内射_首次核爆' 等）转换为绝对数值计算，
    支持堕落乘数、被动 Lv.3 疲倦破防、被动 Lv.4 防线支配、高魅力破防、L3 强效催化、招牌敏感带穿透、同场修罗场破防、隐私潜行压迫加成、首杀附加、心理破冰单角色冷却、同质化免疫与堕落侵蚀上限夹紧。
    """
    if not shame_events or not os.path.exists(memory_file):
        return {}
    
    with open(memory_file, "r", encoding="utf-8") as f:
        content = f.read()
    
    computed_shame_changes = {}
    is_stealth_taboo = privacy in ('thin_wall', 'under_cover')
    charm_info = charm_tier_info(host_charm)
    acts_map = body_acts if isinstance(body_acts, dict) else {}
    parsed_buffs_all = _load_actor_buffs_map(memory_file, actor_buffs_map)
    aroma_set = set(aroma_targets or ())
    
    for char_name, tags in shame_events.items() if shame_events else []:
        if not tags or not isinstance(tags, list):
            continue
        
        # 从当前记忆库中正则读取该角色当前的 羞耻、堕落、体力、怀孕 与 被动等级
        shame_match = re.search(rf"\[{re.escape(char_name)}\].*?羞耻\s*(-?\d+)", content)
        depravity_match = re.search(rf"\[{re.escape(char_name)}\].*?堕落\s*(-?\d+)", content)
        sta_match = re.search(rf"\[{re.escape(char_name)}\].*?体力\s*(-?\d+)", content)
        preg_match = re.search(rf"\[{re.escape(char_name)}\].*?怀孕\s*(True|False)", content)
        pas_match = re.search(rf"\[{re.escape(char_name)}\].*?被动\s*Lv\.?(\d+)", content)
        
        if not shame_match:
            continue
        
        current_shame = int(shame_match.group(1))
        current_depravity = int(depravity_match.group(1)) if depravity_match else 0
        current_sta = int(sta_match.group(1)) if sta_match else 100
        is_pregnant = bool(preg_match and preg_match.group(1) == "True")
        cur_passive = int(pas_match.group(1)) if pas_match else 0
        erosion_coeff = 0.65 if cur_passive >= 4 else 0.6
        shame_cap = max(0, 100 - int(current_depravity * erosion_coeff))
        if is_pregnant or _event_tag('SHAME_10') in tags:
            shame_cap = min(shame_cap, _event_param('SHAME_10', 'shame_cap_02'))
        
        # 1. 状态锁与极值判定
        if _event_tag('SHAME_11') in tags or _event_tag('SHAME_12') in tags or _event_tag('SHAME_13') in tags:
            print(f" [羞耻引擎] {char_name} 处于冻结/死寂/解离锁状态，当回合羞耻停止下降。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 处于冻结/解离保护态，本轮羞耻不下降', 'info')
            continue
            
        if _event_tag('SHAME_14') in tags:
            rebound_val = current_shame + _event_param('SHAME_14', 'rebound_val_01')
            rebound_val = min(shame_cap, _event_param('SHAME_14', 'rebound_val_02'), max(_event_param('SHAME_14', 'rebound_val_03'), rebound_val))
            computed_shame_changes[char_name] = rebound_val
            print(f" [羞耻引擎] {char_name} 触发【耻感反弹_苏醒】，羞耻度回升至 {rebound_val} (堕落侵蚀上限 {shame_cap})。")
            continue
            
        # 2. 基础衰减分值计算（拆分 C 烈度与特殊事件，防同质化免疫误伤内射/查岗/怀孕/自渎撞破）
        c_delta = 0
        special_delta = 0
        is_first = _event_tag('SHAME_17') in tags
        
        for tag in tags:
            # A/B烈度零羞耻（日常态）；亲密进行态允许 B 档携带轻/中度亲密推进
            if tag == _event_tag('SHAME_01'): c_delta -= _event_param('SHAME_01', 'base_delta_01')
            elif tag == _event_tag('SHAME_02'): c_delta -= (_event_param('SHAME_02', 'base_delta_01') if is_first else _event_param('SHAME_02', 'base_delta_02'))
            elif tag == _event_tag('SHAME_03'): c_delta -= (_event_param('SHAME_03', 'base_delta_01') if is_first else _event_param('SHAME_03', 'base_delta_02'))
            elif tag == _event_tag('SHAME_04'): c_delta -= (_event_param('SHAME_04', 'base_delta_01') if is_first else _event_param('SHAME_04', 'base_delta_02'))
            elif tag == _event_tag('SHAME_19'):
                if current_shame > _event_param('SHAME_19', 'cur_shame_01'):
                    last_act = None
                    if isinstance(shame19_last_action, dict) and char_name in shame19_last_action:
                        try:
                            last_act = int(shame19_last_action.get(char_name))
                        except (TypeError, ValueError):
                            last_act = None
                    if (
                        current_action is not None
                        and last_act is not None
                        and (int(current_action) - last_act) <= 1
                    ):
                        print(f" [羞耻引擎] ⏳ {char_name} 心理破冰冷却中（上次动作 {last_act}，当前 {current_action}，须间隔 1 轮或升级行动）。")
                        _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 心理破冰冷却中（须间隔1轮），本轮未重复降羞', 'info')
                    else:
                        special_delta -= _event_param('SHAME_19', 'base_delta_02')
                        if cur_passive >= 1:
                            special_delta -= 1
                            print(f" [羞耻引擎] 👁️ {char_name} 触发【被动 Lv.1 洞察之瞳·破冰戳破】(羞耻{current_shame}>{_event_param('SHAME_19', 'cur_shame_01')})，试探降羞额外 -1。")
                            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 被动Lv.1洞察之瞳：心理破冰额外降羞 -1', 'positive')
                        if isinstance(shame19_used_out, dict) and current_action is not None:
                            shame19_used_out[char_name] = int(current_action)
            elif tag == _event_tag('SHAME_05'): special_delta -= _event_param('SHAME_05', 'base_delta_01')
            elif tag == _event_tag('SHAME_06'): special_delta -= _event_param('SHAME_06', 'base_delta_01')
            elif tag == _event_tag('SHAME_07'): special_delta -= _event_param('SHAME_07', 'base_delta_01')
            elif tag == _event_tag('SHAME_08'): special_delta -= _event_param('SHAME_08', 'base_delta_01')
            elif tag == _event_tag('SHAME_09'): special_delta -= _event_param('SHAME_09', 'base_delta_01')
            elif tag == _event_tag('SHAME_10'): special_delta -= _event_param('SHAME_10', 'base_delta_01')
            elif tag == _event_tag('SHAME_20'): special_delta -= _event_param('SHAME_20', 'base_delta_01')
            
        if c_delta == 0 and special_delta == 0 and _event_tag('SHAME_10') not in tags:
            continue

        # 2.5 高魅力破防、L3强效催化、招牌敏感带命中、项圈支配、修罗场撞破破防与空间隐私潜行压迫（被动 Lv.3/4 已去叠减碾压，改为权力天平博弈特权）
        if charm_info['shame_extra_drop'] > 0 and c_delta < 0:
            c_delta -= charm_info['shame_extra_drop']
            print(f" [羞耻引擎] ✨ 宿主魅力({charm_info['charm']}·{charm_info['name']})压场：羞耻防线额外 -{charm_info['shame_extra_drop']}。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'魅力{charm_info["charm"]}压场：{char_name}羞耻额外 -{charm_info["shame_extra_drop"]}', 'positive')
        buff_lv = _sensual_buff_level(parsed_buffs_all.get(char_name) or [], aroma_active=_aroma_level_for(aroma_targets, char_name))
        if buff_lv >= 3 and c_delta < 0:
            c_delta -= 1
            print(f" [羞耻引擎] 🌺 {char_name} 触发【L3 强效催化 BUFF】：深层克制松动，羞耻额外 -1。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} L3强效催化：羞耻额外 -1', 'positive')
        sig_zone = save_store.HEROINE_SIGNATURE_ZONES.get(char_name)
        char_acts = acts_map.get(char_name) or ()
        if sig_zone and sig_zone in char_acts and c_delta < 0:
            c_delta -= 1
            print(f" [羞耻引擎] 🔥 命中 {char_name} 招牌敏感带【{save_store.BODY_ZONE_LABELS.get(sig_zone, sig_zone)}】，防线额外穿透 -1。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 招牌敏感带【{save_store.BODY_ZONE_LABELS.get(sig_zone, sig_zone)}】：羞耻额外 -1', 'positive')
        if inter_heroine_active and c_delta < 0:
            c_delta -= 1
            print(f" [羞耻引擎] 👁️ {char_name} 处于【同场暗流撞破（inter_heroine≥2）】修罗场张力，羞耻额外 -1。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 修罗场暗流张力：羞耻额外 -1', 'positive')
        char_traits = set((wardrobe_traits_map or {}).get(char_name) or ())
        if 'collar_leash' in char_traits and c_delta < 0:
            c_delta -= 1
            print(f" [羞耻引擎] ⛓️ {char_name} 佩戴项圈/颈环标记，支配压迫令羞耻额外 -1。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 佩戴颈环/项圈支配压迫：羞耻额外 -1', 'positive')
        if is_stealth_taboo and c_delta < 0:
            c_delta = -max(abs(c_delta) + 1, int(round(abs(c_delta) * 1.25)))
            print(f" [羞耻引擎] 🤫 {char_name} 处于【{privacy} 禁忌潜行压迫】，羞耻降幅 ×1.25 -> {c_delta}。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 禁忌潜行压迫：羞耻降幅 ×1.25', 'positive')
            
        # 3. 堕落乘数 (堕落>60时，降幅 × 1.5) 与常规 C 烈度分级软顶（高羞耻>70收紧至 -7 保黄金拉扯窗，≤70 维持 -10）
        if current_depravity > 60:
            if c_delta < 0:
                c_delta = int(round(c_delta * 1.5))
            if special_delta < 0:
                special_delta = int(round(special_delta * 1.5))
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 堕落>60侵蚀放大：羞耻降幅 ×1.5', 'info')
        shame_soft_cap = -7 if current_shame > 70 else -10
        if c_delta < shame_soft_cap:
            print(f" [羞耻引擎] 🛡️ {char_name} 常规 C 烈度破防触发单轮软顶：{c_delta} -> {shame_soft_cap}。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 单轮C烈度降羞软顶封止在 {shame_soft_cap}', 'info')
            c_delta = shame_soft_cap
            
        # 4. 同质化递减折扣（柔化曲线：第2轮 ×0.7 / Lv.4 ×0.8，第3轮及以上 ×0.4 且保底 -1，告别归零卡死）
        if _event_tag('SHAME_15') in tags and c_delta < 0:
            imm2_mult = 0.8 if cur_passive >= 4 else float(_event_param('SHAME_15', 'base_delta_01'))
            c_delta = min(-1, int(round(c_delta * imm2_mult)))
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 连续同类C烈度(第2轮)：羞耻降幅递减 ×{imm2_mult:g}', 'info')
        elif _event_tag('SHAME_16') in tags and c_delta < 0:
            imm3_mult = float(_event_param('SHAME_16', 'base_delta_01'))
            c_delta = min(-1, int(round(c_delta * imm3_mult))) if imm3_mult > 0 else 0
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 连续同类C烈度(第3轮+)：羞耻降幅递减 ×{imm3_mult:g}（保底-1）', 'info')
            
        base_delta = c_delta + special_delta
        # 5. 计算最终羞耻并安全夹紧 (Clamping 0-shame_cap)
        new_shame = current_shame + base_delta
        new_shame = min(shame_cap, max(0, new_shame))
        computed_shame_changes[char_name] = new_shame
        print(f" [羞耻引擎] {char_name} 语义标签 {tags} 自动演算：羞耻 {current_shame} -> {new_shame} (净变动: {base_delta}, 上限: {shame_cap})")
        
    return computed_shame_changes


def process_depravity_system(depravity_events, memory_file, *, unlocked_caps=None, caps_out=None):
    """
    语义化规则包：堕落系统后台自动化物理计算引擎
    处理堕落值的常规增加，并严格执行 30/60/90 阶梯锁死机制与持久化解锁上限。
    只有接收到特定的主动破锁标签，才能跨越极值屏障。
    """
    if not depravity_events or not os.path.exists(memory_file):
        return {}
        
    with open(memory_file, "r", encoding="utf-8") as f:
        content = f.read()

    stage_root = os.path.dirname(os.path.dirname(os.path.abspath(memory_file)))
    persisted_caps = {}
    if unlocked_caps is None:
        try:
            st_obj, _, _ = save_store.load_bundle(stage_root)
            raw_caps = (st_obj.get("mechanics") or {}).get("depravity_unlocked_caps")
            if isinstance(raw_caps, dict):
                persisted_caps = {k: int(v) for k, v in raw_caps.items() if isinstance(v, (int, float, str))}
        except Exception:
            persisted_caps = {}
    elif isinstance(unlocked_caps, dict):
        persisted_caps = {k: int(v) for k, v in unlocked_caps.items() if isinstance(v, (int, float, str))}
        
    computed_changes = {}
    
    for char_name, tags in depravity_events.items() if depravity_events else []:
        if not tags or not isinstance(tags, list) or char_name == "徐承邺":
            continue
            
        match = re.search(rf"\[{re.escape(char_name)}\].*?堕落\s*(\d+)", content)
        if not match:
            continue
            
        current_dep = int(match.group(1))
        base_delta = 0
        unlocked_thresholds = []
        
        for tag in tags:
            if tag == _event_tag('DEPRAVITY_01'): base_delta += _event_param('DEPRAVITY_01', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_02'): base_delta += _event_param('DEPRAVITY_02', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_03'): base_delta += _event_param('DEPRAVITY_03', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_07'): base_delta += _event_param('DEPRAVITY_07', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_08'): base_delta += _event_param('DEPRAVITY_08', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_09'): base_delta += _event_param('DEPRAVITY_09', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_10'): base_delta += _event_param('DEPRAVITY_10', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_04'):
                base_delta += _event_param('DEPRAVITY_04', 'base_delta_01')
                unlocked_thresholds.append(_event_param('DEPRAVITY_04', 'unlocked_threshold_02'))
            elif tag == _event_tag('DEPRAVITY_05'):
                base_delta += _event_param('DEPRAVITY_05', 'base_delta_01')
                unlocked_thresholds.append(_event_param('DEPRAVITY_05', 'unlocked_threshold_02'))
            elif tag == _event_tag('DEPRAVITY_06'):
                base_delta += _event_param('DEPRAVITY_06', 'base_delta_01')
                unlocked_thresholds.append(_event_param('DEPRAVITY_06', 'unlocked_threshold_02'))
                
        if base_delta == 0 and not unlocked_thresholds:
            continue
            
        new_dep = current_dep + base_delta
        
        # 阶梯死锁核心逻辑：结合持久化解锁档位与当前值，当 current_dep >= 目标档位 或 new_dep >= 目标档位 时允许破锁升档并持久化
        saved_cap = int(persisted_caps.get(char_name, 30) or 30)
        if current_dep > 90: base_cap = 100
        elif current_dep > 60: base_cap = max(saved_cap, 90)
        elif current_dep > 30: base_cap = max(saved_cap, 60)
        else: base_cap = max(saved_cap, 30)

        cap = base_cap
        for th in unlocked_thresholds:
            if th == 30 and (current_dep >= 30 or new_dep >= 30): cap = max(cap, 60)
            elif th == 60 and (current_dep >= 60 or new_dep >= 60): cap = max(cap, 90)
            elif th == 90 and (current_dep >= 90 or new_dep >= 90): cap = 100

        if cap > saved_cap:
            persisted_caps[char_name] = cap
            if isinstance(caps_out, dict):
                caps_out[char_name] = cap
            try:
                st_obj, ly_obj, _ = save_store.load_bundle(stage_root)
                st_obj['mechanics'].setdefault('depravity_unlocked_caps', {})[char_name] = cap
                save_store.save_bundle(stage_root, st_obj, ly_obj)
            except Exception:
                pass
            print(f" [堕落引擎] 🔓 {char_name} 触发阶梯破锁，堕落上限永久解锁至 {cap}！")
            
        if new_dep > cap:
            new_dep = cap
            print(f" [堕落引擎] {char_name} 触及 {cap} 阶梯死锁阈值（未满足破锁条件），数值已被强制拦截。")
            
        new_dep = min(100, max(0, new_dep))
        computed_changes[char_name] = new_dep
        print(f" [堕落引擎] {char_name} 语义标签 {tags} 自动演算：堕落 {current_dep} -> {new_dep}")
        
    return computed_changes


CYCLE_OFFSETS = {"沈知韫": 0, "苏婉青": 3, "徐念薇": 6}

HORMONE_CYCLE_META = {
    "温养休整期": {
        "phase": "安全期",
        "short_tag": "温养微倦",
        "hint": "小腹微凉喜暖，偏好温热照料与非核心轻抚",
    },
    "卵泡清醒期": {
        "phase": "常规期",
        "short_tag": "清朗充沛",
        "hint": "精力明快、思路清朗",
    },
    "排卵高欲期": {
        "phase": "危险期",
        "short_tag": "排卵高敏",
        "hint": "身子易热发软、感官敏感且易受孕",
    },
    "黄体敏倦期": {
        "phase": "常规期",
        "short_tag": "黄体细腻",
        "hint": "胸口与心绪较敏软，更渴望贴身温存",
    },
}

HEROINE_PHYS_PROFILE = {
    "沈知韫": {
        "stamina_drain_mult": 0.90,
        "company_control_rebound": -3,
        "aftercare_aff_bonus": 1,
        "acute_shame_transfer_mult": 1.0,
        "wetness_gain_mult": 1.0,
        "coercion_resentment_mult": 1.0,
        "red_mark_extra_turns": 0,
        "red_mark_acute_shame": 0,
        "sig_orgasm_bonus": 0.0,
        "withdrawal_mult": 1.0,
    },
    "苏婉青": {
        "stamina_drain_mult": 1.0,
        "company_control_rebound": 0,
        "aftercare_aff_bonus": 0,
        "acute_shame_transfer_mult": 1.35,
        "wetness_gain_mult": 1.15,
        "coercion_resentment_mult": 1.20,
        "red_mark_extra_turns": 0,
        "red_mark_acute_shame": 0,
        "sig_orgasm_bonus": 0.0,
        "withdrawal_mult": 1.0,
    },
    "徐念薇": {
        "stamina_drain_mult": 1.0,
        "company_control_rebound": 0,
        "aftercare_aff_bonus": 0,
        "acute_shame_transfer_mult": 1.0,
        "wetness_gain_mult": 1.0,
        "coercion_resentment_mult": 1.0,
        "red_mark_extra_turns": 1,
        "red_mark_acute_shame": 8,
        "sig_orgasm_bonus": 0.04,
        "withdrawal_mult": 1.35,
    },
}

_RED_MARK_TRACE_RE = re.compile(r'(红痕|指印|吻痕|掐痕|咬痕|勒痕)')


def determine_cycle_phase(char_name, current_day=None):
    """基于游戏相对天数(10日浓缩周期+角色错位偏移)确定性推导生理周期阶段（保持 安全期/常规期/危险期 向后兼容）。"""
    if current_day is None or int(current_day or 0) <= 0:
        return "常规期"
    offset = CYCLE_OFFSETS.get(char_name, 0)
    pos = (int(current_day) + offset) % 10
    if pos in (0, 1):
        return "安全期"
    if pos in (6, 7):
        return "危险期"
    return "常规期"


def determine_cycle_detail(char_name, current_day=None):
    """10日四相HPG激素周期详表：0..1 温养休整期(安全期) → 2..5 卵泡清醒期(常规期) → 6..7 排卵高欲期(危险期) → 8..9 黄体敏倦期(常规期)。"""
    if current_day is None or int(current_day or 0) <= 0:
        return {
            "pos": -1,
            "phase": "常规期",
            "hormone_phase": "卵泡清醒期",
            "short_tag": "平稳",
            "hint": "",
        }
    offset = CYCLE_OFFSETS.get(char_name, 0)
    pos = (int(current_day) + offset) % 10
    if pos in (0, 1):
        hphase = "温养休整期"
    elif pos in (2, 3, 4, 5):
        hphase = "卵泡清醒期"
    elif pos in (6, 7):
        hphase = "排卵高欲期"
    else:
        hphase = "黄体敏倦期"
    meta = HORMONE_CYCLE_META[hphase]
    return {
        "pos": pos,
        "phase": meta["phase"],
        "hormone_phase": hphase,
        "short_tag": meta["short_tag"],
        "hint": meta["hint"],
    }


def physiology_cycle_info(current_day=None):
    """返回全体女主当日四相生理周期详情映射（保留 phase 键兼容受孕与湿润度引擎）。"""
    return {
        h: determine_cycle_detail(h, current_day)
        for h in save_store.HEROINES
    }


def fluid_lock_floor_for_turns(turns, creampie_count=0):
    """三阶体液锁定欲望底线：17~24回合锁>=78，9~16回合锁>=66，1~8回合锁>=54（累计内射>=3次末段升至58）。"""
    t = int(turns or 0)
    if t >= 17:
        return 78
    if t >= 9:
        return 66
    if t >= 1:
        return 58 if int(creampie_count or 0) >= 3 else 54
    return 0


def _compute_orgasm_mult(
    eff_des,
    cur_dep,
    *,
    host_charm=70,
    body_dev=None,
    char_name='',
    body_acts=None,
    host_desire=0,
    edging_streak=0,
    host_vigor=100,
    creampie_count=0,
    raw_org_add=0,
    acute_shame=0,
    session_orgasms=0,
):
    """Single-source orgasm accumulation multiplier shared by DS engine and pregnancy RNG."""
    des_clamped = min(100, max(0, int(eff_des or 0)))
    dep_clamped = min(100, max(0, int(cur_dep or 0)))
    charm_info = charm_tier_info(host_charm)
    bd_map = body_dev if isinstance(body_dev, dict) else {}
    char_bd = bd_map.get(char_name) if isinstance(bd_map.get(char_name), dict) else {}
    char_acts = list(body_acts or ())
    zone_candidates = char_acts if char_acts else (['core'] if int(raw_org_add or 0) >= 30 else [])
    max_z_lv = max((body_dev_level(char_bd.get(z, 0)) for z in zone_candidates), default=0)
    dev_bonus = {0: 0.0, 1: 0.05, 2: 0.12, 3: 0.22}.get(max_z_lv, 0.0)
    h_des = int(host_desire or 0)
    h_edge = int(edging_streak or 0)
    edge_bonus = 0.15 if (h_des >= 85 and h_edge >= 3) else (0.10 if h_des >= 85 else 0.0)
    h_vig = 100 if host_vigor is None else int(host_vigor)
    vigor_penalty = -0.15 if h_vig < 15 else 0.0
    creampie_bonus = 0.05 if int(creampie_count or 0) >= 3 else 0.0
    acute_shame_bonus = 0.06 if int(acute_shame or 0) >= 40 else 0.0
    s_org = max(0, int(session_orgasms or 0))
    multi_orgasm_bonus = 0.20 if s_org >= 2 else (0.12 if s_org >= 1 else 0.0)
    sig_zone_om = save_store.HEROINE_SIGNATURE_ZONES.get(char_name)
    h_prof_om = HEROINE_PHYS_PROFILE.get(char_name) or {}
    sig_orgasm_bonus = float(h_prof_om.get('sig_orgasm_bonus') or 0.0) if (sig_zone_om and sig_zone_om in zone_candidates) else 0.0
    raw_mult = (
        0.6 + 0.4 * (des_clamped / 100.0) + 0.3 * (dep_clamped / 100.0)
        + charm_info['orgasm_mult_bonus'] + dev_bonus + edge_bonus + vigor_penalty + creampie_bonus
        + acute_shame_bonus + multi_orgasm_bonus + sig_orgasm_bonus
    )
    clamped = max(0.45, min(1.50, raw_mult))
    return clamped, {
        'charm_bonus': charm_info['orgasm_mult_bonus'],
        'dev_bonus': dev_bonus,
        'edge_bonus': edge_bonus,
        'vigor_penalty': vigor_penalty,
        'creampie_bonus': creampie_bonus,
        'acute_shame_bonus': acute_shame_bonus,
        'multi_orgasm_bonus': multi_orgasm_bonus,
        'sig_orgasm_bonus': sig_orgasm_bonus,
        'raw_mult': raw_mult,
    }


def process_desire_stamina_system(
    ds_events,
    memory_file,
    *,
    creampie_chars=None,
    active_cast=None,
    host_charm=70,
    privacy='open_public',
    climax_out=None,
    body_dev=None,
    body_acts=None,
    host_desire=0,
    host_vigor=100,
    edging_streak=0,
    coy_chars=None,
    shame_events=None,
    nap_bonus=0,
    aroma_targets=None,
    intimate_active=False,
    climax_held_targets=None,
    actor_buffs_map=None,
    wardrobe_traits_map=None,
    adrenaline_chars=None,
    elapsed_hours=0,
    allow_natural_cooling=False,
    action_category='A',
    acute_shame_map=None,
    afterglow_map=None,
    session_orgasms_map=None,
    wetness_map=None,
    physiology_map=None,
    calc_notes_out=None,
):
    """
    语义化规则包：生理体力与欲望高潮后台计算引擎
    接管欲望自然渗漏、复合感官刺激、三级官能Buff与扩香光环、招牌敏感带协同、欲拒还迎禁忌拉扯悸动、刺激上限(80)、临界突破(100，含体液锁定期与魅力协同)、
    隐私潜行肾上腺素、同源高潮增速调制(含1.50x软顶/耐力见底阻尼/极限控场/内射惯性)与亲密高潮/体力确定性保底联动、
    场景切换回落、被动Lv.3消耗放大、体力消耗、三阶体液锁定、自慰暗中纾解与自动高潮清算。
    """
    if (not ds_events and not creampie_chars and not active_cast and not coy_chars and not shame_events) or not os.path.exists(memory_file):
        return {}
        
    with open(memory_file, "r", encoding="utf-8") as f:
        content = f.read()
        
    computed_changes = {}
    parsed_buffs = _load_actor_buffs_map(memory_file, actor_buffs_map)
    aroma_set = set(aroma_targets or ())
    is_stealth_taboo = privacy in ('thin_wall', 'under_cover')
    charm_info = charm_tier_info(host_charm)
    bd_map = body_dev if isinstance(body_dev, dict) else {}
    acts_map = body_acts if isinstance(body_acts, dict) else {}
    shame_map = shame_events if isinstance(shame_events, dict) else {}
    coy_set = set(coy_chars or ())
    adr_set = set(adrenaline_chars or ())
    iter_items = list((ds_events or {}).items())
    seen_chars = {c for c, _ in iter_items}
    for c_extra in (creampie_chars or ()):
        if c_extra not in seen_chars:
            iter_items.append((c_extra, []))
            seen_chars.add(c_extra)
    for c_coy in coy_set:
        if c_coy not in seen_chars:
            iter_items.append((c_coy, []))
            seen_chars.add(c_coy)
    for c_sh in shame_map.keys():
        if c_sh in save_store.HEROINES and c_sh not in seen_chars:
            iter_items.append((c_sh, []))
            seen_chars.add(c_sh)
    passive_only_chars = set()
    for c_cast in (active_cast or ()):
        if c_cast in save_store.HEROINES and c_cast not in seen_chars:
            iter_items.append((c_cast, []))
            seen_chars.add(c_cast)
            passive_only_chars.add(c_cast)

    t_sh01 = _event_tag('SHAME_01')
    t_sh02 = _event_tag('SHAME_02')
    t_sh03 = _event_tag('SHAME_03')
    t_sh04 = _event_tag('SHAME_04')
    t_sh06 = _event_tag('SHAME_06')
    t_sh07 = _event_tag('SHAME_07')
    t_sh12 = _event_tag('SHAME_12')
    active_c_shame_set = {t_sh01, t_sh02, t_sh03, t_sh04, t_sh06, t_sh07}
    
    for char_name, tags in iter_items:
        if not isinstance(tags, list):
            continue
            
        match_aff = re.search(rf"\[{re.escape(char_name)}\].*?好感\s*(-?\d+)", content)
        match_shame = re.search(rf"\[{re.escape(char_name)}\].*?羞耻\s*(-?\d+)", content)
        match_dep = re.search(rf"\[{re.escape(char_name)}\].*?堕落\s*(-?\d+)", content)
        match_des = re.search(rf"\[{re.escape(char_name)}\].*?欲望\s*(-?\d+)", content)
        match_sta = re.search(rf"\[{re.escape(char_name)}\].*?体力\s*(-?\d+)", content)
        match_org = re.search(rf"\[{re.escape(char_name)}\].*?高潮\s*(\d+)", content)
        match_cp = re.search(rf"\[{re.escape(char_name)}\].*?内射\s*(\d+)次", content)
        match_pas = re.search(rf"\[{re.escape(char_name)}\].*?被动\s*Lv\.?(\d+)", content)
        
        if not (match_aff and match_shame and match_des and match_sta):
            continue
            
        cur_aff = int(match_aff.group(1))
        cur_shame = int(match_shame.group(1))
        cur_dep = int(match_dep.group(1)) if match_dep else 0
        cur_des = int(match_des.group(1))
        cur_sta = int(match_sta.group(1))
        cur_org = int(match_org.group(1)) if match_org else 0
        cur_cp = int(match_cp.group(1)) if match_cp else 0
        cur_passive = int(match_pas.group(1)) if match_pas else 0
        drain_mult = 2 if cur_passive >= 3 else 1
        char_acts = list(acts_map.get(char_name) or ())
        char_shame_tags = set(shame_map.get(char_name) or ())
        has_active_c_shame = bool(char_shame_tags & active_c_shame_set)
        is_full_phys_stim = bool(intimate_active or has_active_c_shame or bool(char_acts))
        sig_zone = save_store.HEROINE_SIGNATURE_ZONES.get(char_name)
        sig_hit = bool(sig_zone and sig_zone in char_acts)
        is_coy = char_name in coy_set
        char_buffs = parsed_buffs.get(char_name) or []
        char_buff_lv = _sensual_buff_level(char_buffs, aroma_active=_aroma_level_for(aroma_targets, char_name))
        cur_acute = max(0, min(100, int((acute_shame_map or {}).get(char_name, 0) or 0)))
        cur_wet_ds = max(0, min(100, int((wetness_map or {}).get(char_name, 0) or 0)))
        ag_entry = (afterglow_map or {}).get(char_name) if isinstance((afterglow_map or {}).get(char_name), dict) else {}
        ag_turns = max(0, int(ag_entry.get('turns') or 0))
        ag_grace = bool(ag_turns > 0 and ag_entry.get('fluid_relief_grace'))
        prev_sorg = max(
            int((session_orgasms_map or {}).get(char_name, 0) or 0),
            int(ag_entry.get('orgasm_count') or 0),
        )
        h_phys_prof = HEROINE_PHYS_PROFILE.get(char_name) or {}
        apply_phys_prof = physiology_map is not None
        phys_entry_ds = (physiology_map or {}).get(char_name) if isinstance(physiology_map, dict) else None
        h_hormone_ds = str((phys_entry_ds or {}).get('hormone_phase') or '') if isinstance(phys_entry_ds, dict) else ''
        is_char_preg_ds = bool(re.search(rf"\[{re.escape(char_name)}\].*?怀孕\s*True", content))
        sta_prof_mult = float(h_phys_prof.get('stamina_drain_mult') or 1.0) if apply_phys_prof else 1.0

        def _scale_sta_loss(val):
            v = int(val or 0)
            if v >= 5 and sta_prof_mult < 1.0:
                return max(1, int(round(v * sta_prof_mult)))
            return v
        cast_now_list = list(active_cast or ())
        is_crowded_public_ds = (privacy == 'open_public') and (len(cast_now_list) >= 2 or '徐承邺' in cast_now_list)
        seepage_context_ok = (not allow_natural_cooling) or (not is_crowded_public_ds) or intimate_active or char_buff_lv >= 1
        seepage_gain = 3 if (cur_shame < 40 and cur_aff > 75) else (2 if (cur_shame < 55 and cur_aff > 70) else 0)
        seepage_eligible = (seepage_gain > 0) and seepage_context_ok and (cur_sta > 15) and (cur_des < 65) and (not ag_grace)
        can_cool_passive = bool(allow_natural_cooling and not intimate_active and (cur_des > 0 or cur_org > 0))
        if char_name in passive_only_chars and not seepage_eligible and not char_acts and not is_coy and not has_active_c_shame and char_buff_lv < 2 and not can_cool_passive:
            continue

        new_des = cur_des
        new_sta = cur_sta
        new_org = cur_org
        
        # 1. 引擎底层被动：好感渗漏机制（非断电、非饱足窗且欲望<65时生效，封顶65；中段<55且好感>70给+2，深段<40且好感>75给+3）
        if seepage_eligible:
            new_des = min(65, new_des + seepage_gain)
            print(f" [欲望引擎] {char_name} 触发【好感渗漏】，欲望底层暗流自动 +{seepage_gain}（封顶65）。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 好感渗漏(低羞耻+高好感)：欲望自动 +{seepage_gain}', 'info')
            
        # 2. 标签解析（被动 Lv.3 心防瓦解：焦虑/劳作 ×2，剧烈抗拒 ×1.5 防两回合瞬间断电）
        sensory_visual = 0
        sensory_smell = 0
        sensory_audio = 0
        raw_org_add = 0
        has_scene_decay = False
        has_sleep_reset = False
        has_self_relief = False
        has_active_arousal = False
        has_explicit_stamina = False
        has_phys_stim = False
        
        for tag in tags:
            # 欲望
            if tag == _event_tag('DS_01'): sensory_visual = _event_param('DS_01', 'sensory_visual_01'); has_active_arousal = True
            elif tag == _event_tag('DS_02'): sensory_smell = _event_param('DS_02', 'sensory_smell_01'); has_active_arousal = True
            elif tag == _event_tag('DS_03'): sensory_audio = _event_param('DS_03', 'sensory_audio_01'); has_active_arousal = True
            elif tag == _event_tag('DS_04'):
                if is_full_phys_stim:
                    new_des += _event_param('DS_04', 'new_des_01')
                else:
                    new_des += 4
                    print(f" [欲望引擎] 🫧 {char_name} 非亲密态单发【刺激_物理】降档为轻度暧昧触碰（欲望 +4，不计亲密体力消耗）。")
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 非亲密态单发刺激_物理：降档为轻度暧昧触碰(欲望+4)', 'info')
                has_active_arousal = True
                has_phys_stim = True
            elif tag == _event_tag('DS_05'):
                new_des -= _event_param('DS_05', 'new_des_01')
                has_scene_decay = True
            # 体力
            elif tag == _event_tag('DS_08'): new_sta -= _scale_sta_loss(_event_param('DS_08', 'new_sta_01') * drain_mult); has_explicit_stamina = True
            elif tag == _event_tag('DS_09'): new_sta -= _scale_sta_loss(_event_param('DS_09', 'new_sta_01') * drain_mult); has_explicit_stamina = True
            elif tag == _event_tag('DS_10'):
                resist_base = _event_param('DS_10', 'new_sta_01')
                resist_loss = int(round(resist_base * 1.25)) if cur_passive >= 3 else resist_base
                new_sta -= _scale_sta_loss(resist_loss)
                has_explicit_stamina = True
            elif tag == _event_tag('DS_11'): new_sta -= _scale_sta_loss(_event_param('DS_11', 'new_sta_01')); has_explicit_stamina = True
            elif tag == _event_tag('DS_12'): new_sta += (_event_param('DS_12', 'new_sta_01') + int(nap_bonus or 0)); has_explicit_stamina = True
            elif tag == _event_tag('DS_13'):
                new_sta += _event_param('DS_13', 'new_sta_01')
                has_sleep_reset = True
                has_explicit_stamina = True
            # 高潮与自慰暗中纾解
            elif tag == _event_tag('DS_14'): raw_org_add += _event_param('DS_14', 'new_org_01'); has_active_arousal = True
            elif tag == _event_tag('DS_15'): raw_org_add += _event_param('DS_15', 'new_org_01'); has_active_arousal = True
            elif tag == _event_tag('DS_16'): raw_org_add += _event_param('DS_16', 'new_org_01'); has_active_arousal = True
            elif tag == _event_tag('DS_18'): has_self_relief = True; has_explicit_stamina = True
            
        # 3. 多通道复合感官刺激（主通道全额 + 次通道 50% 协同，单回合上限 +5；羞耻 > 80 时视觉保留 +2 底线，欲拒还迎或 L1+ 官能 Buff 全额放行）
        char_traits = set((wardrobe_traits_map or {}).get(char_name) or ())
        is_blindfolded = bool({'blindfold', 'hood_muffle'} & char_traits)
        if is_blindfolded:
            sensory_visual = 0
            if sensory_audio > 0:
                sensory_audio = max(sensory_audio + 1, int(round(sensory_audio * 1.25)))
            if has_phys_stim or bool(char_acts):
                new_des += 2
                has_active_arousal = True
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 盲视/头套剥离视觉：听触感官放大(欲望额外 +2)', 'positive')
        if cur_shame > 80 and sensory_visual > 0:
            if char_buff_lv < 1 and not is_coy:
                sensory_visual = min(sensory_visual, 2)
        s_vals = sorted([sensory_visual, sensory_smell, sensory_audio], reverse=True)
        sensory_add = min(5, int(round(s_vals[0] + 0.5 * (s_vals[1] + s_vals[2]))))
        new_des += sensory_add
        if 'open_crotch' in char_traits and ('core' in char_acts or has_active_c_shame):
            new_des += 2
            has_active_arousal = True
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 隐秘开档着装：无阻隔刺激欲望额外 +2', 'positive')
        if bool({'high_heel', 'garter'} & char_traits) and 'foot' in char_acts:
            new_des += 1
            has_active_arousal = True
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 高跟/吊带黑丝协同足部触碰：欲望额外 +1', 'positive')

        # 3.2 三级官能 Buff 欲望催化（L2: +2 感官升温；L3: +8 强效催化，场景回落或睡眠回合不触发）
        if not has_scene_decay and not has_sleep_reset:
            if char_buff_lv >= 3:
                new_des += 8
                has_active_arousal = True
                print(f" [欲望引擎] 🌺 {char_name} 触发【L3 强效催化 BUFF】，欲望额外 +8。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} L3官能Buff/光环催化：欲望额外 +8', 'positive')
            elif char_buff_lv >= 2:
                new_des += 2
                has_active_arousal = True
                print(f" [欲望引擎] 🕯️ {char_name} 触发【L2 进阶催化 BUFF】，欲望额外 +2。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} L2官能Buff/光环催化：欲望额外 +2', 'positive')

        # 3.5 欲拒还迎禁忌拉扯悸动 (+3)、空间隐私潜行肾上腺素 (+2)、招牌敏感带命中 (+3) 与高魅力压迫协同 (+2)
        if is_coy:
            coy_des_add = _event_param('AFFECTION_12', 'desire_bonus_02')
            new_des += coy_des_add
            has_active_arousal = True
            print(f" [欲望引擎] 💓 {char_name} 触发【欲拒还迎·禁忌拉扯悸动】，欲望额外 +{coy_des_add}。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 欲拒还迎拉扯悸动：欲望额外 +{coy_des_add}', 'positive')
        if sig_hit:
            new_des += 3
            has_active_arousal = True
            print(f" [欲望引擎] 🔥 命中 {char_name} 招牌敏感带【{save_store.BODY_ZONE_LABELS.get(sig_zone, sig_zone)}】，欲望额外 +3。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 招牌敏感带【{save_store.BODY_ZONE_LABELS.get(sig_zone, sig_zone)}】：欲望额外 +3', 'positive')
        if is_stealth_taboo and has_active_arousal:
            new_des += 2
            print(f" [欲望引擎] 🤫 {char_name} 处于【{privacy} 偷欢潜行态】，禁忌肾上腺素驱动欲望额外 +2。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 潜行偷欢禁忌肾上腺素：欲望额外 +2', 'positive')
        if char_name in adr_set and has_active_arousal and not has_scene_decay and not has_sleep_reset:
            turn_des_gain = max(0, new_des - cur_des)
            adr_bonus = max(2, int(round(turn_des_gain * 0.20)))
            new_des += adr_bonus
            print(f" [欲望引擎] ⚡ {char_name} 处于【激发转移余波】窗口，心跳错位放大感官，欲望额外 +{adr_bonus}。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 激发转移余波：感官心跳放大，欲望额外 +{adr_bonus}', 'positive')
        if cur_acute >= 40 and has_active_arousal and not has_scene_decay and not has_sleep_reset:
            ac_raw_add = min(4, max(2, cur_acute // 20))
            ac_prof_mult = float(h_phys_prof.get('acute_shame_transfer_mult') or 1.0)
            ac_des_add = min(6, max(ac_raw_add, int(round(ac_raw_add * ac_prof_mult))))
            new_des += ac_des_add
            print(f" [欲望引擎] 🔥 {char_name} 处于【瞬时羞耻潮({cur_acute})激发转移】，羞窘灼烧放大感官，欲望额外 +{ac_des_add}。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 羞耻反差激发转移：感官灼热放大，欲望额外 +{ac_des_add}', 'positive')
        has_charm_bt = _event_tag('DS_06') in tags
        has_breakthrough = (has_charm_bt or _event_tag('DS_07') in tags)
        if has_charm_bt and int(host_charm or 70) >= 75:
            new_des += 2
            print(f" [欲望引擎] ✨ 宿主魅力({host_charm})≥75，【临界突破_魅力压迫】额外附带 +2 压迫增幅。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'魅力{host_charm}协同临界突破：{char_name}欲望额外 +2', 'positive')

        # 3.8 女主对称自然冷却（非亲密态且本轮无主动刺激/无显式回落时，按平稳互动、跨小时与生理断电自然回落欲望与未清算高潮）
        if (
            allow_natural_cooling
            and not intimate_active
            and not has_active_arousal
            and not has_scene_decay
            and not has_sleep_reset
            and not has_self_relief
            and not has_active_c_shame
            and not char_acts
            and _event_tag('DS_17') not in tags
        ):
            cat_up_cool = str(action_category or 'A').upper()
            cool_a_des = 5 if cat_up_cool == 'A' else (3 if (cat_up_cool == 'B' and new_des > 70) else 0)
            cool_h_des = min(25, max(0, int(elapsed_hours or 0)) * 5)
            cool_exh_des = 10 if cur_sta <= 15 else 0
            cool_des_total = cool_a_des + cool_h_des + cool_exh_des
            cool_org_total = (15 if cat_up_cool == 'A' else 0) + min(75, max(0, int(elapsed_hours or 0)) * 25) + (20 if cur_sta <= 15 else 0)
            dep_cool_floor = 25 if cur_dep >= 60 else 0
            if cool_des_total > 0 and new_des > dep_cool_floor:
                before_cool_des = new_des
                new_des = max(dep_cool_floor, new_des - cool_des_total)
                if new_des < before_cool_des:
                    print(f" [欲望引擎] 🍃 {char_name} 非亲密平缓自然冷却：欲望 {before_cool_des} -> {new_des}。")
            if cool_org_total > 0 and new_org > 0:
                before_cool_org = new_org
                new_org = max(0, new_org - cool_org_total)
                if new_org < before_cool_org:
                    print(f" [生理引擎] 🍃 {char_name} 非亲密自然冷却：未清算高潮 {before_cool_org}% -> {new_org}%。")
        
        # 4. 物理刺激上限拦截 (80；高湿润/招牌+L2官能/高羞耻潮允许平滑穿透至 90) 与 临界突破 (100；魅力<68门限75、常规70、魅力>=75门限60；L3强效催化额外放宽-10)
        bt_floor = int(charm_info.get('bt_floor', 70)) if has_charm_bt else 70
        if char_buff_lv >= 3:
            bt_floor = max(45, bt_floor - 10)
        if has_breakthrough and (cur_des >= bt_floor or new_des >= bt_floor):
            new_des = _event_param('DS_06', 'new_des_01')
            print(f" [欲望引擎] {char_name} 触发【临界突破】，欲望强行贯穿阈值直达 100！")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 触发临界突破：欲望贯穿80上限直达 100', 'positive')
        elif new_des > 80 and cur_des <= 80:
            smooth_plateau_ok = (cur_wet_ds >= 75) or (sig_hit and char_buff_lv >= 2) or (cur_acute >= 55)
            if smooth_plateau_ok:
                new_des = min(90, new_des)
                print(f" [欲望引擎] 🌊 {char_name} 生理唤起/反差充盈，平滑穿透 80 平台期至 {new_des}。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 生理/感官充盈平滑冲破80平台期至 {new_des}', 'positive')
            else:
                new_des = 80
                print(f" [欲望引擎] {char_name} 欲望被拦截在 80（物理刺激上限，需特定临界突破）。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 常规刺激欲望封顶 80（需临界突破贯穿至100）', 'info')
                
        # 5. 特殊状态锁判定 (直读 Schema v3 结构化体液锁定 Buff 三阶底线：17~24轮>=78，9~16轮>=66，1~8轮>=54/内射>=3次>=58；绝顶饱足窗无主动刺激时暂缓至<=52)
        lock_turns = 0
        for _cb in char_buffs:
            if isinstance(_cb, dict) and (_cb.get('name') == '持续_体液锁定' or _cb.get('domain') == 'physiology'):
                lock_turns = max(lock_turns, int(_cb.get('turns') or 0))
        fresh_creampie_now = bool(creampie_chars and char_name in creampie_chars)
        if fresh_creampie_now:
            lock_turns = max(lock_turns, 24)
        semen_floor = fluid_lock_floor_for_turns(lock_turns, creampie_count=cur_cp)
        semen_locked = semen_floor > 0
        active_re_arousal = bool(has_active_arousal or has_active_c_shame or char_acts or has_breakthrough or fresh_creampie_now)
        satiety_suspended = bool(semen_locked and ag_grace and not active_re_arousal)
        if semen_locked:
            eff_semen_floor = min(semen_floor, 52) if satiety_suspended else semen_floor
            if satiety_suspended:
                if new_des < eff_semen_floor:
                    new_des = eff_semen_floor
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 绝顶饱足余温：体液锁定暂缓至柔和暖流(≤52)', 'positive')
                print(f" [欲望引擎] 💞 {char_name} 处于【绝顶饱足余温】，体液锁定({lock_turns}回合)暂缓拉扯，维持柔和暖流 {new_des}。")
            else:
                if new_des < eff_semen_floor:
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 体液锁定(剩{lock_turns}轮)：欲望锁底 ≥{eff_semen_floor}', 'info')
                new_des = max(eff_semen_floor, new_des)
                print(f" [欲望引擎] 🔒 {char_name} 处于/触发【体液锁定({lock_turns}回合)】，欲望被强制钳制在不低于 {eff_semen_floor}。")

        # 5.2 亲密互动高潮安全兜底（已收窄：仅重度/内射与深度亲密且副模型漏打任何高潮标签时触发，普通物理触碰/轻中度不再盲加高潮）
        is_heavy_c = bool((t_sh04 in char_shame_tags) or (t_sh06 in char_shame_tags) or (t_sh07 in char_shame_tags) or (creampie_chars and char_name in creampie_chars))
        is_deep_c = (t_sh03 in char_shame_tags)
        is_mid_c = (t_sh02 in char_shame_tags)
        is_light_or_touch = bool((t_sh01 in char_shame_tags) or (has_phys_stim and is_full_phys_stim) or char_acts)
        org_fallback_src = ''
        if (
            raw_org_add == 0
            and not has_scene_decay
            and not has_sleep_reset
            and not has_self_relief
            and _event_tag('DS_17') not in tags
            and t_sh12 not in char_shame_tags
        ):
            if is_heavy_c:
                raw_org_add = 20
                org_fallback_src = '重度/内射漏标保底'
            elif is_deep_c:
                raw_org_add = 14
                org_fallback_src = '深度亲密漏标保底'

        # 5.5 共享同源高潮增速调制（含 1.50x 软顶、耐力<15 阻尼、连控>=3 加成、内射惯性、瞬时羞耻潮与 Basson 极敏连潮）
        if raw_org_add > 0:
            if ag_turns > 0 and cur_org == 0 and prev_sorg >= 1:
                multi_base = 35 if prev_sorg >= 2 else 25
                if new_org < multi_base:
                    new_org = multi_base
                    print(f" [生理引擎] ⚡ {char_name} 处于【极敏连潮余韵】，高潮直接由 {multi_base}% 余波基线起跳。")
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 极敏连潮余韵：高潮由 {multi_base}% 基线直接攀升', 'positive')
            eff_des = min(100, max(0, new_des))
            org_mult, org_det = _compute_orgasm_mult(
                eff_des,
                cur_dep,
                host_charm=host_charm,
                body_dev=bd_map,
                char_name=char_name,
                body_acts=char_acts,
                host_desire=host_desire,
                edging_streak=edging_streak,
                host_vigor=host_vigor,
                creampie_count=cur_cp,
                raw_org_add=raw_org_add,
                acute_shame=cur_acute,
                session_orgasms=prev_sorg,
            )
            mod_org_add = int(round(raw_org_add * org_mult))
            new_org += mod_org_add
            fb_note = f"[{org_fallback_src}] " if org_fallback_src else ""
            print(
                f" [生理引擎] {char_name} {fb_note}高潮累积耦合调制：原始+{raw_org_add} × {org_mult:.2f} "
                f"(欲望{eff_des}/堕落{cur_dep}/魅力+{org_det['charm_bonus']:.2f}/开发+{org_det['dev_bonus']:.2f}"
                f"/控场+{org_det['edge_bonus']:.2f}/耐力{org_det['vigor_penalty']:+.2f}/内射+{org_det['creampie_bonus']:.2f}"
                f"/连潮+{org_det['multi_orgasm_bonus']:.2f}/羞潮+{org_det['acute_shame_bonus']:.2f}) -> +{mod_org_add}"
            )
            if org_fallback_src:
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} {org_fallback_src}：原始+{raw_org_add} × {org_mult:.2f} → +{mod_org_add}高潮', 'info')
            elif abs(org_mult - 1.0) >= 0.05:
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 高潮耦合倍率 ×{org_mult:.2f}（+{raw_org_add} → +{mod_org_add}）', 'info')
        elif has_scene_decay and new_org > 0:
            new_org = max(0, new_org - _event_param('DS_05', 'new_org_02'))
            print(f" [生理引擎] {char_name} 场景切换未继续刺激，高潮余波回落至 {new_org}。")
        if has_sleep_reset and new_org > 0 and raw_org_add == 0:
            new_org = 0
            print(f" [生理引擎] {char_name} 安稳睡眠恢复，残余高潮值清零。")
            
        # 6. 高潮核爆清算 或 自慰暗中纾解（连潮阶梯耗体 15→22→28；绝顶当拍给予体液锁定1轮催乳素舒缓窗）
        triggered_climax = False
        climax_thr = _event_param('DS_17', 'new_org_01')
        held_at_edge = bool(climax_held_targets and char_name in climax_held_targets and _event_tag('DS_17') not in tags)
        if held_at_edge and new_org >= climax_thr:
            new_org = climax_thr - 1
            print(f" [生理引擎] ⚡ {char_name} 正文显式悬于临界未泄，高潮暂锁 {new_org}% 待实际绝顶清算。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 正文悬于临界未泄：高潮暂锁 {new_org}%', 'info')
        elif _event_tag('DS_17') in tags or new_org >= climax_thr:
            triggered_climax = True
            if isinstance(climax_out, set):
                climax_out.add(char_name)
            auto_hit_climax = (_event_tag('DS_17') not in tags)
            new_org = _event_param('DS_17', 'new_org_02')
            new_des = _event_param('DS_17', 'new_des_03')
            base_climax_sta = _event_param('DS_17', 'new_sta_04')
            climax_sta_cost = _scale_sta_loss(28 if prev_sorg >= 2 else (22 if prev_sorg >= 1 else base_climax_sta))
            new_sta -= climax_sta_cost
            if semen_locked:
                # 绝顶当拍催乳素瞬时饱足舒缓窗：先回落至 min(semen_floor, 52) 喘息 1 轮，次轮再由体内余温勾回锁底
                climax_relief_floor = min(semen_floor, 52)
                new_des = max(climax_relief_floor, new_des)
            chain_lbl = f'（本场第{prev_sorg + 1}次连潮）' if prev_sorg >= 1 else ''
            print(f" [生理引擎] 💥 {char_name} 触发【高潮清算{chain_lbl}】，高潮归零，欲望回落 {new_des}，体力扣除 {climax_sta_cost} -> {new_sta}。")
            if auto_hit_climax or prev_sorg >= 1:
                _append_calc_note(
                    calc_notes_out, 'ds', char_name,
                    f'{char_name} 绝顶清算{chain_lbl}：欲望暂落{new_des}、体力-{climax_sta_cost}（进入2轮余温/极敏窗）',
                    'positive',
                )
        elif has_self_relief:
            new_org = _event_param('DS_18', 'new_org_01')
            new_des = _event_param('DS_18', 'new_des_02')
            new_sta -= _event_param('DS_18', 'new_sta_03')
            if semen_locked:
                new_des = max(semen_floor, new_des)
            print(f" [生理引擎] 🌙 {char_name} 触发【自慰_暗中纾解】，高潮释放归零，欲望回落 {new_des}，体力扣除 8 -> {new_sta}。")

        # 6.5 亲密/越界体力自然消耗保底（仅当本轮未触发显式体力标签/高潮清算/自慰时按刺激烈度自然扣除，防女主连战多轮体力纹丝不动）
        if not has_explicit_stamina and not triggered_climax and not has_self_relief:
            intimate_sta_cost = 0
            if is_heavy_c:
                intimate_sta_cost = 6
            elif is_deep_c:
                intimate_sta_cost = 4
            elif is_mid_c:
                intimate_sta_cost = 3
            elif is_light_or_touch:
                intimate_sta_cost = 2
            if intimate_sta_cost > 0:
                intimate_sta_cost = _scale_sta_loss(intimate_sta_cost)
                new_sta -= intimate_sta_cost
                print(f" [生理引擎] 💦 {char_name} 亲密/肢体互动自然消耗体力 -{intimate_sta_cost} -> {max(0, new_sta)}。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 亲密肢体互动自然耗体 -{intimate_sta_cost}', 'info')
        # 6.6 温养休整期软引导：强推核心重度不锁死，仅令体能额外负荷 -5（非核心部位口/手/胸/足不受影响）
        if (not is_char_preg_ds) and h_hormone_ds == '温养休整期' and is_heavy_c and ('core' in char_acts):
            new_sta -= 5
            print(f" [生理引擎] 🫧 {char_name} 处于【温养休整期】强推核心重度，体能额外负荷 -5 -> {max(0, new_sta)}。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 温养休整期受重度核心冲击：体力额外 -5', 'warn')
            
        # 7. 极限夹紧
        new_des = min(100, max(0, new_des))
        new_sta = min(100, max(0, new_sta))
        new_org = min(100, max(0, new_org))
        
        # 8. 生理性断电监控
        if new_sta <= 15 and cur_sta > 15:
            print(f" ⚠️ [生理警告] {char_name} 体力跌破 15！触发【生理性断电】，神经传导已失效！")
            
        computed_changes[char_name] = {
            "欲望": new_des,
            "体力": new_sta,
            "高潮": new_org
        }
        
    return computed_changes


COY_AFF_FLOORS = {
    "沈知韫": 65,
    "苏婉青": 45,
    "徐念薇": 42,
}


def compute_tension_profile(
    char_name,
    *,
    cur_aff=50,
    cur_shame=100,
    cur_des=0,
    cur_dep=0,
    cur_passive=0,
    cur_sta=100,
    privacy='open_public',
    has_buff=False,
    resentment=0,
    public_mask_active=False,
    adrenaline_active=False,
    control=None,
    acute_shame=0,
    tipsy_active=False,
    withdrawal_active=False,
    hormone_phase='',
):
    """Dual-Control (SES Approach vs SIS Inhibition) tension synthesis shared by backend settlement and foreground brief."""
    aff = max(0, min(100, int(cur_aff or 0)))
    shame = max(0, min(100, int(cur_shame if cur_shame is not None else 100)))
    des = max(0, min(100, int(cur_des or 0)))
    dep = max(0, min(100, int(cur_dep or 0)))
    pas = max(0, int(cur_passive or 0))
    sta = max(0, min(100, int(cur_sta if cur_sta is not None else 100)))
    res = max(0, min(100, int(resentment or 0)))
    ac_sh = max(0, min(100, int(acute_shame or 0)))
    fatigue_soft = 10 if sta < 35 else 0
    tipsy_soft = 12 if tipsy_active else 0
    wd_soft = 8 if withdrawal_active else 0
    wd_approach = 6 if withdrawal_active else 0
    ovul_soft = 6 if str(hormone_phase or '') == '排卵高欲期' else 0
    aff_floor = max(
        20,
        COY_AFF_FLOORS.get(char_name, 60)
        - (5 if pas >= 3 else 0)
        - (5 if adrenaline_active else 0)
        - (5 if tipsy_active else 0),
    )

    raw_ctrl = save_store.DEFAULT_HEROINE_CONTROL.get(char_name, -30) if control is None else max(-100, min(100, int(control)))
    eff_ctrl = max(-100, raw_ctrl - 25) if privacy in ('open_public', 'semi_open') else raw_ctrl
    in_tug_of_war = (-20 <= eff_ctrl <= 20)

    ac_approach = min(10, ac_sh // 8) if (ac_sh >= 40 and des >= 35) else 0
    ac_inhib = min(15, ac_sh // 5) if (ac_sh >= 30 and shame >= 65) else 0
    approach = min(
        100,
        max(0, int(round(0.45 * aff + 0.35 * des + 0.20 * dep + (10 if has_buff else 0) + (5 if pas >= 2 else 0) + (8 if adrenaline_active else 0) + ac_approach + wd_approach))),
    )
    priv_mod = 12 if privacy == 'open_public' else (-8 if privacy == 'locked_private' else 0)
    mask_mod = 22 if (public_mask_active and privacy != 'locked_private') else 0
    inhibition = min(
        95 if mask_mod else 100,
        max(0, int(round(shame + priv_mod + mask_mod + ac_inhib - fatigue_soft - tipsy_soft - wd_soft - ovul_soft))),
    )
    tension = min(100, min(approach, inhibition) + (10 if in_tug_of_war else 0))
    res_block = int(_event_param('AFFECTION_12', 'resentment_block_03'))

    if res >= res_block:
        quadrant = 'resentful'
    elif aff < aff_floor and des < 30 and dep < 10 and not has_buff:
        quadrant = 'true_reject'
    elif (approach >= 45 or (aff >= aff_floor and des >= 30)) and inhibition >= 60 and tension >= 38:
        quadrant = 'coy_tension'
    elif approach >= 55 and inhibition < 60:
        quadrant = 'yielding'
    else:
        quadrant = 'neutral'

    return {
        'approach': approach,
        'inhibition': inhibition,
        'tension': tension,
        'quadrant': quadrant,
        'resentment': res,
        'aff_floor': aff_floor,
        'public_mask_active': bool(mask_mod),
        'adrenaline_active': bool(adrenaline_active),
        'acute_shame': ac_sh,
        'fatigue_softened': bool(fatigue_soft),
        'tipsy_active': bool(tipsy_active),
        'withdrawal_active': bool(withdrawal_active),
        'hormone_phase': str(hormone_phase or ''),
        'control': raw_ctrl,
        'effective_control': eff_ctrl,
        'in_tug_of_war': in_tug_of_war,
    }


def process_affection_system(
    affection_events,
    shame_events,
    memory_file,
    *,
    business_leverage=False,
    leverage_meta=None,
    su_85_unlocked=None,
    unlock_out=None,
    host_charm=None,
    resentment_map=None,
    privacy='open_public',
    active_cast=None,
    ds_events=None,
    coy_out=None,
    aroma_targets=None,
    intimate_active=False,
    host_biz=0,
    actor_buffs_map=None,
    stealth_blindspot_map=None,
    adrenaline_chars=None,
    tipsy_chars=None,
    control_map=None,
    depravity_events=None,
    consensual_out=None,
    physiology_map=None,
    calc_notes_out=None,
):
    """
    语义化规则包：好感度畸变与阻滞计算引擎
    监听 SHAME_EVENTS 中的越界行为，结合当前面板实现自动掉分、高羞耻完好防线修正、合理化闭环、
    六重安全闸欲拒还迎表里翻正、三级官能Buff与扩香光环缓和、意外撞破自渎把柄折半、高魅力破冰加成与越界缓和及被动 Lv.2 减半。
    处理苏婉青的 85 分背德天花板持久化锁死，以及商业杠杆（C烈度越界好感惩罚减半，可与被动 Lv.2 叠加）。
    """
    if not affection_events and not shame_events:
        return {}
    if not os.path.exists(memory_file):
        return {}
        
    with open(memory_file, "r", encoding="utf-8") as f:
        content = f.read()

    if host_charm is None:
        m_hc = re.search(r"\[系统宿主\].*?魅力\s*(-?\d+)", content)
        eff_host_charm = int(m_hc.group(1)) if m_hc else 70
    else:
        eff_host_charm = int(host_charm)
    charm_info = charm_tier_info(eff_host_charm)

    stage_root = os.path.dirname(os.path.dirname(os.path.abspath(memory_file)))
    persisted_su_unlocked = False
    if su_85_unlocked is None:
        try:
            st_obj, _, _ = save_store.load_bundle(stage_root)
            persisted_su_unlocked = bool((st_obj.get("mechanics") or {}).get("su_affection_85_unlocked", False))
        except Exception:
            persisted_su_unlocked = False
    else:
        persisted_su_unlocked = bool(su_85_unlocked)
        
    computed_changes = {}
    parsed_buffs_all = _load_actor_buffs_map(memory_file, actor_buffs_map)
    aroma_set = set(aroma_targets or ())
    res_map = resentment_map if isinstance(resentment_map, dict) else {}
    cast_list = list(active_cast or ())
    ds_map = ds_events if isinstance(ds_events, dict) else {}
    dep_map = depravity_events if isinstance(depravity_events, dict) else {}
    coy_tag = _event_tag('AFFECTION_12')
    coy_res_block = int(_event_param('AFFECTION_12', 'resentment_block_03'))
    adr_set = set(adrenaline_chars or ())
    tipsy_set = set(tipsy_chars or ())
    
    # 只要在好感字典或羞耻字典里出现的角色，统统拉出来接受结算
    all_chars = set(affection_events.keys() if affection_events else []).union(
                set(shame_events.keys() if shame_events else []))
                
    for char_name in all_chars:
        match_aff = re.search(rf"\[{re.escape(char_name)}\].*?好感\s*(-?\d+)", content)
        match_shame = re.search(rf"\[{re.escape(char_name)}\].*?羞耻\s*(-?\d+)", content)
        match_dep = re.search(rf"\[{re.escape(char_name)}\].*?堕落\s*(-?\d+)", content)
        match_des = re.search(rf"\[{re.escape(char_name)}\].*?欲望\s*(-?\d+)", content)
        match_sta = re.search(rf"\[{re.escape(char_name)}\].*?体力\s*(-?\d+)", content)
        match_pas = re.search(rf"\[{re.escape(char_name)}\].*?被动\s*Lv\.?(\d+)", content)
        
        if not (match_aff and match_shame):
            continue
            
        cur_aff = int(match_aff.group(1))
        cur_shame = int(match_shame.group(1))
        cur_dep = int(match_dep.group(1)) if match_dep else 0
        cur_des = int(match_des.group(1)) if match_des else 0
        cur_sta = int(match_sta.group(1)) if match_sta else 100
        cur_passive = int(match_pas.group(1)) if match_pas else 0
        cur_res = max(0, min(100, int(res_map.get(char_name, 0) or 0)))
        new_aff = cur_aff
        
        a_tags = affection_events.get(char_name, []) if affection_events else []
        s_tags = shame_events.get(char_name, []) if shame_events else []
        d_tags = ds_map.get(char_name, []) if ds_map else []
        if not isinstance(a_tags, list): a_tags = []
        if not isinstance(s_tags, list): s_tags = []
        if not isinstance(d_tags, list): d_tags = []
        char_buffs = parsed_buffs_all.get(char_name) or []
        buff_lv = _sensual_buff_level(char_buffs, aroma_active=_aroma_level_for(aroma_targets, char_name))
        has_sensual = buff_lv >= 1

        # 0. 共享基础判定上下文（供「欲拒还迎安全闸」与「合意沉沦闭环」共用）
        has_deep_heavy = (_event_tag('SHAME_03') in s_tags or _event_tag('SHAME_04') in s_tags)
        has_mid_c = (_event_tag('SHAME_02') in s_tags)
        has_any_c_shame = bool(
            has_deep_heavy or has_mid_c or (_event_tag('SHAME_01') in s_tags)
        )
        coercive_aff = {_event_tag('AFFECTION_01'), _event_tag('AFFECTION_02')}
        coercive_shame = {_event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13')}
        aff_floor = max(
            20,
            COY_AFF_FLOORS.get(char_name, 60)
            - (5 if cur_passive >= 3 else 0)
            - (5 if buff_lv >= 2 else 0)
            - (5 if char_name in adr_set else 0)
            - (5 if char_name in tipsy_set else 0),
        )
        is_crowded_public = (privacy == 'open_public') and (len(cast_list) >= 2 or '徐承邺' in cast_list)
        bs_lv = int((stealth_blindspot_map or {}).get(char_name, 0) or 0)
        public_coy_blocked = False
        if is_crowded_public:
            if has_deep_heavy:
                public_coy_blocked = True
            elif has_mid_c and bs_lv < 2:
                public_coy_blocked = True

        # 0.1 六重确定性安全硬闸：评估「欲拒还迎_嘴硬心软」是否真正满足表里翻正资格
        coy_qualified = False
        coy_pending_warn = None
        if coy_tag in a_tags:
            flirt_shame_tags = {
                _event_tag('SHAME_01'), _event_tag('SHAME_02'), _event_tag('SHAME_03'),
                _event_tag('SHAME_04'), _event_tag('SHAME_19'), _event_tag('SHAME_20'),
            }
            flirt_ds_tags = {
                _event_tag('DS_01'), _event_tag('DS_02'), _event_tag('DS_03'), _event_tag('DS_04'),
                _event_tag('DS_14'), _event_tag('DS_15'), _event_tag('DS_16'), _event_tag('DS_17'),
            }
            has_flirt_or_intimate_context = bool(
                intimate_active or (set(s_tags) & flirt_shame_tags) or (set(d_tags) & flirt_ds_tags)
            )
            # 深/重度翻正羞耻窗随堕落度分级放宽（早期 <20 严守 55，突破期 20~29 放宽至 65，破 30 锁后放宽至 75）
            deep_heavy_coy_limit = 75 if cur_dep >= 30 else (65 if cur_dep >= 20 else 55)

            block_reason = ''
            public_block_reason = ''
            if cur_res >= coy_res_block:
                block_reason = f'真实反感裂痕({cur_res}≥{coy_res_block})锁死'
                public_block_reason = '心防芥蒂较深，暂未翻正'
            elif not (cur_aff >= aff_floor or cur_des >= 20 or cur_dep >= 5 or has_sensual):
                block_reason = f'感情与生理未达准入(好感{cur_aff}<{aff_floor}且欲望{cur_des}<20)'
                public_block_reason = f'好感({cur_aff})与情动({cur_des})尚未达到翻正门槛'
            elif (has_deep_heavy and cur_shame >= deep_heavy_coy_limit) or (has_mid_c and cur_shame >= 92 and cur_des < 20 and not has_sensual):
                block_reason = f'高羞耻({cur_shame})越界烈度超窗'
                public_block_reason = f'当前羞耻({cur_shame})偏高，本轮越界烈度超出翻正窗口'
            elif (set(a_tags) & coercive_aff) or (set(s_tags) & coercive_shame) or (_event_tag('DS_10') in d_tags) or cur_sta <= 15:
                block_reason = '存在强迫/剧烈抗拒/解离或生理断电'
                public_block_reason = block_reason
            elif public_coy_blocked:
                block_reason = '公开多人场禁中深度欲拒还迎翻正'
                public_block_reason = block_reason
            elif not has_flirt_or_intimate_context:
                block_reason = '缺少明确暧昧或亲密试探语境（纯日常互动不触发欲拒还迎）'
                public_block_reason = '纯日常互动无暧昧试探语境，不触发欲拒还迎'

            if not block_reason:
                coy_qualified = True
                if isinstance(coy_out, set):
                    coy_out.add(char_name)
                if is_crowded_public and bs_lv >= 1 and (has_mid_c or _event_tag('SHAME_01') in s_tags):
                    _append_calc_note(calc_notes_out, 'stealth', char_name, f'{char_name} 视线/认知盲区(L{bs_lv})掩护：公开多人场暗触豁免拦截', 'positive')
                print(f" [好感引擎] 💞 {char_name} 通过安全闸，触发【欲拒还迎·表里翻正】：免除本轮越界扣分并转为正向心动。")
                _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 欲拒还迎安全闸通过：免除本轮越界扣分并翻正心动', 'positive')
            else:
                coy_pending_warn = (block_reason, public_block_reason)

        # 1. 越界联动下降机制 (羞耻>=90且堕落<10防线完好；Lv.4 须先将权力天平推至>=+15才可豁免完好防线，禁止无脑关刹车)
        cur_ctrl_aff = int((control_map or {}).get(char_name, save_store.DEFAULT_HEROINE_CONTROL.get(char_name, -30)))
        lv4_dominance_ready = (cur_passive >= 4 and cur_ctrl_aff >= 15)
        intact_defense = (cur_shame >= 90 and cur_dep < 10 and not lv4_dominance_ready)

        # 0.5 确定性「合意沉沦」免罚闭环：消除“彻底配合不装矜持反而失去欲拒还迎免罚通道”的倒挂
        consensual_qualified = False
        consensual_pleasure_bonus = False
        if (not coy_qualified) and has_any_c_shame and (not intact_defense):
            dep_tags = dep_map.get(char_name, [])
            if not isinstance(dep_tags, list):
                dep_tags = []
            hard_block_shame = coercive_shame | {_event_tag('SHAME_09'), _event_tag('SHAME_14')}
            has_hard_block = (
                cur_res >= coy_res_block
                or bool(set(a_tags) & coercive_aff)
                or bool(set(s_tags) & hard_block_shame)
                or (_event_tag('DS_10') in d_tags)
                or (_event_tag('DEPRAVITY_01') in dep_tags)
                or cur_sta <= 15
                or public_coy_blocked
                or not (intimate_active or privacy in ('locked_private', 'private_solo', 'semi_private', 'thin_wall', 'under_cover'))
            )
            if not has_hard_block:
                active_unlock_tags = {
                    _event_tag('DEPRAVITY_04'), _event_tag('DEPRAVITY_05'), _event_tag('DEPRAVITY_06'),
                }
                strong_surrender = bool(
                    (set(dep_tags) & active_unlock_tags)
                    or (_event_tag('DEPRAVITY_09') in dep_tags)
                    or (_event_tag('DS_17') in d_tags)
                )
                steady_surrender = bool(
                    strong_surrender
                    or (_event_tag('DEPRAVITY_08') in dep_tags)
                    or (set(d_tags) & {_event_tag('DS_15'), _event_tag('DS_16')})
                )
                if _event_tag('SHAME_04') in s_tags:
                    path_a_shame_lim = 70 if cur_dep >= 30 else 60
                elif _event_tag('SHAME_03') in s_tags:
                    path_a_shame_lim = 78 if cur_dep >= 30 else 68
                else:
                    path_a_shame_lim = 78
                path_a_ok = (cur_aff >= max(65, aff_floor) and cur_dep >= 20 and steady_surrender and cur_shame < path_a_shame_lim)
                path_b_ok = (cur_aff >= max(75, aff_floor) and cur_dep >= 15 and strong_surrender and cur_shame < 75)
                if path_a_ok or path_b_ok:
                    consensual_qualified = True
                    consensual_pleasure_bonus = strong_surrender
                    if isinstance(consensual_out, set):
                        consensual_out.add(char_name)
                    if consensual_pleasure_bonus:
                        print(f" [好感引擎] 💓 {char_name} 触发【合意沉沦·欢愉依恋】：免除本轮越界扣分并正向回馈 +1。")
                        _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 合意沉沦(绝顶/主动迎合)：免除越界扣分并触发欢愉依恋 +1', 'positive')
                    else:
                        print(f" [好感引擎] 💓 {char_name} 触发【合意沉沦·防线松动迎合】：免除本轮越界扣分。")
                        _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 合意沉沦(防线松动迎合)：免除本轮越界扣分', 'positive')

        if coy_pending_warn and not consensual_qualified:
            block_reason, public_block_reason = coy_pending_warn
            print(f" [好感引擎] 🚫 {char_name} 未通过【欲拒还迎】安全闸（{block_reason}），驳回翻正并按真实防线结算。")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 欲拒还迎未生效（{public_block_reason}），按真实防线结算', 'warn')

        violation_drop = 0
        hit_c_tier = ''
        if (not coy_qualified) and (not consensual_qualified):
            if _event_tag('SHAME_04') in s_tags:
                hit_c_tier = 'SHAME_04'
                if cur_aff > _event_param('SHAME_04', 'cur_aff_03'):
                    violation_drop -= (_event_param('SHAME_04', 'violation_drop_05') if (cur_shame < _event_param('SHAME_04', 'cur_shame_04') and not intact_defense) else _event_param('SHAME_04', 'violation_drop_06'))
                elif cur_aff >= _event_param('SHAME_04', 'cur_aff_07'): violation_drop -= _event_param('SHAME_04', 'violation_drop_08')
                else: violation_drop -= _event_param('SHAME_04', 'violation_drop_09')
            elif _event_tag('SHAME_03') in s_tags:
                hit_c_tier = 'SHAME_03'
                if cur_aff > _event_param('SHAME_03', 'cur_aff_03'):
                    violation_drop -= (_event_param('SHAME_03', 'violation_drop_05') if (cur_shame < _event_param('SHAME_03', 'cur_shame_04') and not intact_defense) else _event_param('SHAME_03', 'violation_drop_06'))
                elif cur_aff >= _event_param('SHAME_03', 'cur_aff_07'): violation_drop -= _event_param('SHAME_03', 'violation_drop_08')
                else: violation_drop -= _event_param('SHAME_03', 'violation_drop_09')
            elif _event_tag('SHAME_02') in s_tags:
                hit_c_tier = 'SHAME_02'
                if cur_aff > _event_param('SHAME_02', 'cur_aff_03'):
                    violation_drop -= (_event_param('SHAME_02', 'violation_drop_05') if (cur_shame < _event_param('SHAME_02', 'cur_shame_04') and not intact_defense) else _event_param('SHAME_02', 'violation_drop_06'))
                elif cur_aff >= _event_param('SHAME_02', 'cur_aff_07'): violation_drop -= _event_param('SHAME_02', 'violation_drop_08')
                else: violation_drop -= _event_param('SHAME_02', 'violation_drop_09')
            elif _event_tag('SHAME_01') in s_tags:
                hit_c_tier = 'SHAME_01'
                if cur_aff > _event_param('SHAME_01', 'cur_aff_02'):
                    violation_drop -= (_event_param('SHAME_01', 'violation_drop_04') if (cur_shame < _event_param('SHAME_01', 'cur_shame_03') and not intact_defense) else _event_param('SHAME_01', 'violation_drop_05'))
                elif cur_aff >= _event_param('SHAME_01', 'cur_aff_06'): violation_drop -= _event_param('SHAME_01', 'violation_drop_07')
                else: violation_drop -= _event_param('SHAME_01', 'violation_drop_08')

        raw_violation_drop = violation_drop
        if (not coy_qualified) and violation_drop == _event_param('SHAME_04', 'violation_drop_10') and bool(hit_c_tier):
            print(f" [好感引擎] 💖 {char_name} 触发【合理化闭环】！好感与羞耻达标，潜意识自我保护启动，未造成好感下降。")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 触发合理化闭环(好感与羞耻达标)：本轮越界免扣好感', 'positive')

        # 意外撞破_私密自渎（把柄在握+身体诚实情动）：当轮C烈度越界好感惩罚自动减半
        if _event_tag('SHAME_20') in s_tags and violation_drop < 0:
            halved_caught = int(violation_drop / 2)
            print(f" [好感引擎] 🔥 {char_name} 触发【意外撞破_私密自渎·身体诚实闭环】：越界好感惩罚减半 {violation_drop} -> {halved_caught}")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 撞破私密自渎把柄：越界好感惩罚减半({violation_drop}→{halved_caught})', 'positive')
            violation_drop = halved_caught

        # 官能辅助道具 BUFF / 室内扩香光环：L1/L2 缓和轻中度越界(SHAME_01/02)减半；L3 强效催化同步缓和深度越界(SHAME_03)减半
        if violation_drop < 0:
            is_light_mid_c = (_event_tag('SHAME_01') in s_tags or _event_tag('SHAME_02') in s_tags)
            is_deep_c_only = (_event_tag('SHAME_03') in s_tags and _event_tag('SHAME_04') not in s_tags)
            if (is_light_mid_c and buff_lv >= 1) or (is_deep_c_only and buff_lv >= 3):
                halved_buff = int(violation_drop / 2)
                tier_lbl = f'L{buff_lv}'
                print(f" [好感引擎] 🕯️ {char_name} 触发【官能辅助 {tier_lbl} BUFF 缓和】：越界好感惩罚减半 {violation_drop} -> {halved_buff}")
                _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 官能{tier_lbl}缓和：越界好感惩罚减半({violation_drop}→{halved_buff})', 'positive')
                violation_drop = halved_buff

        # 高魅力越界缓和（75+轻中度减罚 25%/40%/50%；95+深重度减罚 20%）
        if violation_drop < 0:
            is_deep_heavy = (_event_tag('SHAME_03') in s_tags or _event_tag('SHAME_04') in s_tags)
            mit_ratio = charm_info['deep_mitigation'] if is_deep_heavy else charm_info['violation_mitigation']
            if mit_ratio > 0:
                mitigated = int(round(violation_drop * (1.0 - mit_ratio)))
                print(f" [好感引擎] ✨ 宿主魅力({charm_info['charm']}·{charm_info['name']})缓和：越界好感惩罚减免 {int(mit_ratio * 100)}% ({violation_drop} -> {mitigated})")
                _append_calc_note(calc_notes_out, 'affection', char_name, f'魅力{charm_info["charm"]}缓和：{char_name}越界好感惩罚 -{int(mit_ratio * 100)}%({violation_drop}→{mitigated})', 'positive')
                violation_drop = mitigated

        # 被动 Lv.2（认知欺诈滤镜）：C烈度越界好感惩罚减半，与商业杠杆独立叠加
        if cur_passive >= 2 and violation_drop < 0:
            halved_passive = int(violation_drop / 2)
            print(f" [好感引擎] 👁️ {char_name} 触发【被动 Lv.2 认知欺诈滤镜】：越界好感惩罚减半 {violation_drop} -> {halved_passive}")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 被动Lv.2认知欺诈：越界好感惩罚减半({violation_drop}→{halved_passive})', 'positive')
            violation_drop = halved_passive

        # 高商业嗅觉上位者气场缓和（80+ 减罚 15%，100 继承者威压减罚 25%，与 75% 总上限护栏协同）
        eff_biz_val = int(host_biz or 0)
        if eff_biz_val >= 80 and violation_drop < 0:
            biz_mit = 0.25 if eff_biz_val >= 100 else 0.15
            mitigated_biz = int(round(violation_drop * (1.0 - biz_mit)))
            if mitigated_biz > violation_drop:
                tier_tag = '继承者威压' if eff_biz_val >= 100 else '上位者气场'
                print(f" [好感引擎] ♟️ {char_name} 触发【{tier_tag}(嗅觉{eff_biz_val})】：越界好感惩罚减免 {int(biz_mit * 100)}% ({violation_drop} -> {mitigated_biz})")
                _append_calc_note(calc_notes_out, 'affection', char_name, f'{tier_tag}(嗅觉{eff_biz_val})：{char_name}越界惩罚减免({violation_drop}→{mitigated_biz})', 'positive')
                violation_drop = mitigated_biz

        if business_leverage and violation_drop < 0:
            halved = int(violation_drop / 2)
            if leverage_meta is not None:
                leverage_meta['applied'] = True
                leverage_meta.setdefault('targets', []).append({
                    'target': char_name,
                    'before_drop': violation_drop,
                    'after_drop': halved,
                })
            print(f" [好感引擎] ⚖️ {char_name} 触发【商业杠杆】：越界好感惩罚减半 {violation_drop} -> {halved}")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'商业杠杆护盾：{char_name}越界好感惩罚减半({violation_drop}→{halved})', 'positive')
            violation_drop = halved

        # 多重减免硬护栏：轻度越界(SHAME_01)经道具/被动/魅力/杠杆准备后允许真正免罚归 0；中/深/重度保留 75% 减免上限且保底至少 -1
        if raw_violation_drop < 0 and hit_c_tier != 'SHAME_01':
            min_penalty = -max(1, int(round(abs(raw_violation_drop) * 0.25)))
            if violation_drop > min_penalty:
                print(f" [好感引擎] 🛡️ {char_name} 触发【减免上限护栏(75%/保底-1)】：{violation_drop} -> {min_penalty}（原始 {raw_violation_drop}）")
                _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 越界减免护栏(最高减75%/保底-1)：收束为 {min_penalty}', 'info')
                violation_drop = min_penalty

        # 合并「越界自动扣分 + 阻止侵犯_成功/暴力下流_雪崩」防同回合双重叠扣
        aff01_tag = _event_tag('AFFECTION_01')
        aff02_tag = _event_tag('AFFECTION_02')
        explicit_neg_merged = False
        if aff02_tag in a_tags:
            aff02_drop = -_event_param('AFFECTION_02', 'new_aff_01')
            violation_drop = min(violation_drop, aff02_drop)
            explicit_neg_merged = True
        elif aff01_tag in a_tags:
            aff01_drop = -_event_param('AFFECTION_01', 'new_aff_01')
            if violation_drop < 0:
                merged_drop = min(violation_drop, aff01_drop) - 1
                print(f" [好感引擎] ⚖️ {char_name} 越界({violation_drop})与阻止侵犯({aff01_drop})合并防重扣 -> {merged_drop}")
                violation_drop = merged_drop
            else:
                violation_drop = aff01_drop
            explicit_neg_merged = True

        new_aff += violation_drop
        
        # 2. 手动标签结算（高魅力 75+ 正面互动额外破冰加成）
        positive_gain = 0
        for tag in a_tags:
            if tag == aff01_tag:
                if not explicit_neg_merged:
                    new_aff -= _event_param('AFFECTION_01', 'new_aff_01')
            elif tag == aff02_tag:
                if not explicit_neg_merged:
                    new_aff -= _event_param('AFFECTION_02', 'new_aff_01')
            elif tag == _event_tag('AFFECTION_03'):
                g = (_event_param('AFFECTION_03', 'new_aff_02') if cur_aff < _event_param('AFFECTION_03', 'cur_aff_01') else _event_param('AFFECTION_03', 'new_aff_03'))
                new_aff += g; positive_gain += g
            elif tag == _event_tag('AFFECTION_04'):
                g = (_event_param('AFFECTION_04', 'new_aff_02') if cur_shame <= _event_param('AFFECTION_04', 'cur_shame_01') else _event_param('AFFECTION_04', 'new_aff_03'))
                new_aff += g; positive_gain += g
            elif tag == _event_tag('AFFECTION_05'):
                g = _event_param('AFFECTION_05', 'new_aff_01')
                new_aff += g; positive_gain += g
            elif tag == _event_tag('AFFECTION_06'):
                g = (_event_param('AFFECTION_06', 'new_aff_02') if cur_aff < _event_param('AFFECTION_06', 'cur_aff_01') else _event_param('AFFECTION_06', 'new_aff_03'))
                new_aff += g; positive_gain += g
            elif tag == _event_tag('AFFECTION_07'):
                g = _event_param('AFFECTION_07', 'new_aff_01')
                new_aff += g; positive_gain += g
            elif tag == _event_tag('AFFECTION_10'):
                g = (_event_param('AFFECTION_10', 'new_aff_02') if cur_aff < _event_param('AFFECTION_10', 'cur_aff_01') else _event_param('AFFECTION_10', 'new_aff_03'))
                new_aff += g; positive_gain += g
            elif tag == _event_tag('AFFECTION_11'):
                g = _event_param('AFFECTION_11', 'new_aff_01')
                new_aff += g; positive_gain += g
            elif tag == coy_tag and coy_qualified:
                g = _event_param('AFFECTION_12', 'new_aff_01')
                new_aff += g; positive_gain += g
        if consensual_pleasure_bonus:
            new_aff += 1
            positive_gain += 1
        if positive_gain > 0 and charm_info['aff_bonus'] > 0:
            new_aff += charm_info['aff_bonus']
            print(f" [好感引擎] ✨ 宿主魅力({charm_info['charm']}·{charm_info['name']})破冰加成：正面好感额外 +{charm_info['aff_bonus']}。")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'魅力{charm_info["charm"]}破冰加成：{char_name}正面好感额外 +{charm_info["aff_bonus"]}', 'positive')
        if char_name in adr_set and positive_gain > 0 and violation_drop == 0 and not (set(s_tags) & {_event_tag('SHAME_01'), _event_tag('SHAME_02'), _event_tag('SHAME_03'), _event_tag('SHAME_04')}):
            new_aff += 1
            print(f" [好感引擎] ⚡ {char_name} 处于【激发转移】余波中获温和安抚，共谋好感额外 +1。")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 激发转移共谋余温：温和安抚好感额外 +1', 'positive')
        if cur_sta < 35 and positive_gain > 0 and violation_drop == 0 and not (set(s_tags) & {_event_tag('SHAME_01'), _event_tag('SHAME_02'), _event_tag('SHAME_03'), _event_tag('SHAME_04')}):
            new_aff += 1
            print(f" [好感引擎] 🍵 {char_name} 处于【疲惫卸甲(体力{cur_sta}<35)】期获温和照料，好感额外 +1。")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 疲惫卸甲期温和照料：情感依恋额外 +1', 'positive')
        phys_aff_ent = (physiology_map or {}).get(char_name) if isinstance(physiology_map, dict) else None
        h_hormone_aff = str((phys_aff_ent or {}).get('hormone_phase') or '') if isinstance(phys_aff_ent, dict) else ''
        is_preg_aff = bool(re.search(rf"\[{re.escape(char_name)}\].*?怀孕\s*True", content))
        if (not is_preg_aff) and h_hormone_aff == '温养休整期' and positive_gain > 0 and violation_drop == 0 and not (set(s_tags) & {_event_tag('SHAME_01'), _event_tag('SHAME_02'), _event_tag('SHAME_03'), _event_tag('SHAME_04')}):
            new_aff += 1
            print(f" [好感引擎] 🫖 {char_name} 处于【温养休整期】获温热照料，好感额外 +1。")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 温养休整期获温和体贴：好感额外 +1', 'positive')
            
        # 3. 专属阻力锁：苏婉青的背德天花板（触发 AFFECTION_08/09 即永久持久化解锁至 95）
        cap = 100
        if char_name == "苏婉青":
            cap = 85
            triggered_unlock = (_event_tag('AFFECTION_08') in a_tags or _event_tag('AFFECTION_09') in a_tags)
            if triggered_unlock or persisted_su_unlocked or cur_aff > _event_param('AFFECTION_08', 'cur_aff_01'):
                cap = _event_param('AFFECTION_08', 'cap_02')
                if triggered_unlock:
                    persisted_su_unlocked = True
                    if unlock_out is not None:
                        unlock_out['su_affection_85_unlocked'] = True
                    try:
                        st_obj, ly_obj, _ = save_store.load_bundle(stage_root)
                        if not st_obj['mechanics'].get('su_affection_85_unlocked'):
                            st_obj['mechanics']['su_affection_85_unlocked'] = True
                            save_store.save_bundle(stage_root, st_obj, ly_obj)
                    except Exception:
                        pass
                    print(f" [好感引擎] 🔓 苏婉青触发【背德天花板解锁】，好感上限永久突破至 95！")
                    
        if new_aff > cap:
            new_aff = cap
            print(f" [好感引擎] {char_name} 触及好感天花板 ({cap})，数值已被拦截。")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 触及当前好感上限 ({cap})，超额增幅已封顶', 'info')
            
        new_aff = min(100, max(0, new_aff))
        
        if new_aff != cur_aff:
            computed_changes[char_name] = new_aff
            print(f" [好感引擎] {char_name} 自动演算：好感 {cur_aff} -> {new_aff}")
            
    return computed_changes


def _estimate_turn_orgasm(
    char_name,
    cur_org,
    cur_des,
    cur_dep,
    ds_events,
    *,
    host_charm=70,
    body_dev=None,
    body_acts=None,
    host_desire=0,
    edging_streak=0,
    host_vigor=100,
    creampie_count=0,
):
    """估算本轮包含 ds_events 后的真实高潮峰值（与 process_desire_stamina_system 共享 _compute_orgasm_mult）。"""
    ds_tags = (ds_events or {}).get(char_name) if isinstance(ds_events, dict) else None
    if not isinstance(ds_tags, list) or not ds_tags:
        return cur_org
    if _event_tag('DS_17') in ds_tags:
        return 100
    raw_add = 0
    eff_des = cur_des
    for tag in ds_tags:
        if tag == _event_tag('DS_04'):
            eff_des += _event_param('DS_04', 'new_des_01')
        elif tag in (_event_tag('DS_06'), _event_tag('DS_07')):
            eff_des = _event_param('DS_06', 'new_des_01')
        elif tag == _event_tag('DS_14'):
            raw_add += _event_param('DS_14', 'new_org_01')
        elif tag == _event_tag('DS_15'):
            raw_add += _event_param('DS_15', 'new_org_01')
        elif tag == _event_tag('DS_16'):
            raw_add += _event_param('DS_16', 'new_org_01')
    if raw_add <= 0:
        return cur_org
    eff_des = min(100, max(0, eff_des))
    char_acts = list((body_acts or {}).get(char_name) or ()) if isinstance(body_acts, dict) else list(body_acts or ())
    org_mult, _ = _compute_orgasm_mult(
        eff_des,
        cur_dep,
        host_charm=host_charm,
        body_dev=body_dev,
        char_name=char_name,
        body_acts=char_acts,
        host_desire=host_desire,
        edging_streak=edging_streak,
        host_vigor=host_vigor,
        creampie_count=creampie_count,
        raw_org_add=raw_add,
    )
    return min(100, cur_org + int(round(raw_add * org_mult)))


def process_pregnancy_rng(
    shame_events,
    memory_file,
    *,
    ds_events=None,
    current_day=None,
    latent_map=None,
    latent_out=None,
    host_charm=70,
    body_dev=None,
    body_acts=None,
    host_desire=0,
    edging_streak=0,
    host_vigor=100,
):
    """
    命运引擎：真·随机数受孕判定 + 10日生理周期日历 + 受孕潜伏期
    接管内射后的受孕概率结算，同源复用 _compute_orgasm_mult 判定本轮高潮清算40%加成，支持受孕潜伏期与确诊怀孕落地。
    """
    if not shame_events or not os.path.exists(memory_file):
        return {}
        
    with open(memory_file, "r", encoding="utf-8") as f:
        content = f.read()
        
    computed_preg = {}
    
    for char_name, tags in shame_events.items() if shame_events else []:
        if not tags or not isinstance(tags, list): continue
        match_preg = re.search(rf"\[{re.escape(char_name)}\].*?怀孕\s*(True|False)", content)
        if match_preg and match_preg.group(1) == "True":
            continue # 已确诊怀孕，无需再投骰子

        existing_latent = int((latent_map or {}).get(char_name, 0) or 0) if isinstance(latent_map, dict) else 0
        if _event_tag('SHAME_10') in tags:
            if existing_latent > 0 or (match_preg and match_preg.group(1) == "True"):
                computed_preg[char_name] = "True"
                if isinstance(latent_out, dict):
                    latent_out[char_name] = 0
                continue
            if _event_tag('SHAME_06') not in tags and _event_tag('SHAME_07') not in tags:
                continue

        if _event_tag('SHAME_06') not in tags and _event_tag('SHAME_07') not in tags:
            continue
            
        match_dep = re.search(rf"\[{re.escape(char_name)}\].*?堕落\s*(\d+)", content)
        match_org = re.search(rf"\[{re.escape(char_name)}\].*?高潮\s*(\d+)", content)
        match_des = re.search(rf"\[{re.escape(char_name)}\].*?欲望\s*(-?\d+)", content)
        match_cp = re.search(rf"\[{re.escape(char_name)}\].*?内射\s*(\d+)次", content)
        
        cur_dep = int(match_dep.group(1)) if match_dep else 0
        cur_org = int(match_org.group(1)) if match_org else 0
        cur_des = int(match_des.group(1)) if match_des else 0
        cur_cp = int(match_cp.group(1)) if match_cp else 0
        effective_org = _estimate_turn_orgasm(
            char_name,
            cur_org,
            cur_des,
            cur_dep,
            ds_events,
            host_charm=host_charm,
            body_dev=body_dev,
            body_acts=body_acts,
            host_desire=host_desire,
            edging_streak=edging_streak,
            host_vigor=host_vigor,
            creampie_count=cur_cp,
        )
        
        # 计算动态概率（含当轮高潮清算/峰值>=100加成）
        prob = 10
        if cur_dep > 80 or effective_org >= 100:
            prob = 40
            
        cycle_phase = determine_cycle_phase(char_name, current_day)
        if cycle_phase == "危险期" or (current_day is None and _event_tag('SHAME_18') in tags):
            prob *= _event_param('SHAME_18', 'prob_01')
        elif cycle_phase == "安全期" and current_day is not None:
            prob = max(2, int(round(prob * 0.25)))
            
        prob = min(100, prob)
        roll = random.randint(1, 100)
        
        print(f" 🎲 [命运引擎] {char_name} 触发内射！周期:{cycle_phase} 高潮峰值:{effective_org}% 堕落:{cur_dep} | 受孕概率: {prob}% | 命运暗骰: {roll}")
        
        if roll <= prob:
            if isinstance(latent_out, dict) and current_day is not None and int(current_day) > 0:
                if existing_latent > 0 and int(current_day) >= existing_latent:
                    computed_preg[char_name] = "True"
                    latent_out[char_name] = 0
                    print(f" 🚨🚨 [命运引擎] 潜伏期满并再次命中！{char_name} 正式确诊怀孕！🚨🚨")
                else:
                    target_day = existing_latent if existing_latent > 0 else (int(current_day) + 2)
                    latent_out[char_name] = target_day
                    print(f" 🌱 [命运引擎] 暗骰命中！{char_name} 已成功受孕并进入【受孕潜伏期】（预计第 {target_day} 天显露确诊）！")
            else:
                print(f" 🚨🚨 [命运引擎] 致命命中！{char_name} 确诊受孕！🚨🚨")
                computed_preg[char_name] = "True"
        else:
            print(f" 💨 [命运引擎] 未命中。{char_name} 逃过一劫。")
            
    return computed_preg



def parse_item_timers(content):
    """只读解析【道具倒计时】→ {ITEM-NNN: {'turns': int, 'name': str, 'status': str}}"""
    result = {}
    if not content or "【道具倒计时】" not in content:
        return result
    m = re.search(r"(?m)【道具倒计时】(.*?)(?=\n【|\n▲ 第一层：|\Z)", content, re.DOTALL)
    if not m:
        return result
    for raw in m.group(1).splitlines():
        ln = raw.strip()
        if not ln or ln == "（空）":
            continue
        tm = re.match(r"^(ITEM-\d+)：(\d+)回合\s*\|\s*名称：(.+?)(?:\s*\|\s*状态：(.+))?$", ln)
        if tm:
            result[tm.group(1)] = {
                "turns": int(tm.group(2)),
                "name": tm.group(3).strip(),
                "status": (tm.group(4) or "进行中").strip(),
            }
    return result


# ============ 徐承邺监视矩阵（分渠道·分人物·五阶警惕值机制） ============
VIGILANCE_TARGETS = ("沈知韫", "苏婉青", "徐念薇", "徐志北")
VIGILANCE_LOCKED_FLOOR = 50  # 目击锁定后警惕下限
VIGILANCE_EXPOSURE_TAGS = ("内射", "外射", "高潮", "C烈度", "私密自渎", "自慰_暗中纾解")  # 暴露加分触发
VIGILANCE_SPILLOVER_RATIO = 0.30  # 女主异常行迹/眼线/目击引发同场徐志北连带警惕比例
VIGILANCE_TRACE_BONUS = 3  # 合法外传异常行迹时，若目标身上仍留未清理痕迹的额外兑现增幅

VIGILANCE_PROFILE = {
    "苏婉青": {
        "role_label": "妻子 · 极敏",
        "defected_role_label": "妻子 · 反水掩护",
        "gain_mult": 1.4,       # 异常行迹 +14 / 眼线 +7
        "defected_mult": 1.0,   # 揭穿眼线(INTEL-002)且好感>=70/羞耻<=50后反水降敏
        "witness_gain": 20,     # 亲眼目击 +20
        "decay_per_hour": 1.5,  # 最慢衰减（1h:-1, 2h:-3, 3h:-4, 4h:-6）
        "home_thresholds": ((85, 0.65), (65, 0.40), (40, 0.15)),
    },
    "沈知韫": {
        "role_label": "母亲 · 伦理盲区",
        "gain_mult": 1.0,       # 异常行迹 +10 / 眼线 +5
        "witness_gain": 15,
        "decay_per_hour": 2.0,
        "home_thresholds": ((85, 0.65), (65, 0.30), (50, 0.10)),
        "ethical_blindspot_below": 45,  # <45 时先入为主疑「争家业/偏心」，不疑母子私情
    },
    "徐念薇": {
        "role_label": "二姐(承邺养妹) · 易掩护",
        "gain_mult": 0.65,      # 异常行迹 +6 / 眼线 +3
        "witness_gain": 15,     # 目击/实锤绕过日常折扣按满额结算
        "decay_per_hour": 3.0,  # 最快衰减
        "home_thresholds": ((85, 0.65), (65, 0.30), (50, 0.10)),
    },
    "徐志北": {
        "role_label": "养弟 · 连带汇聚",
        "gain_mult": 1.0,
        "witness_gain": 15,
        "decay_per_hour": 2.0,
        "home_thresholds": ((85, 0.65), (65, 0.30), (50, 0.10)),
    },
}

_VIGILANCE_CHANNEL_RE = re.compile(
    r"电话|来电|通话|视频通话|语音通话|查岗|回拨|接听|未接来电|来电显示|手机铃声|来电铃声|"
    r"微信|短信|发来消息|发消息|回消息|报备|"
    r"管家|保姆|阿姨|佣人|物业|保安|门禁|司机|助理|秘书|眼线|旁人|路人|同事|外人|访客|前台|服务员|"
    r"打听|汇报|传话|通风报信|告状|泄密|"
    r"照片|拍照|偷拍|监控|摄像头|录音|账单|刷卡|行车记录|通话记录|门禁记录|消费记录|开房记录|快递单|定位"
)


def _vigilance_return_prob(target, vigilance):
    prof = VIGILANCE_PROFILE.get(target) or VIGILANCE_PROFILE["徐志北"]
    v = int(vigilance or 0)
    for th, p in prof.get("home_thresholds", ((85, 0.65), (65, 0.30), (50, 0.10))):
        if v >= th:
            return float(p)
    return 0.0


def _compact_vigilance_reason(text, fallback=""):
    raw = str(text or "").replace("|", " ").replace("\n", " ").replace("\r", " ")
    raw = re.sub(r"\{([^|｜{}]+)[|｜][^{}]+\}", r"\1", raw)
    raw = re.sub(r"\[[^\]]{1,24}\]", "", raw)
    raw = re.sub(r"\s+", " ", raw).strip(" ，。；：、\"'“”‘’")
    if not raw:
        return str(fallback or "")[:40]
    return (raw[:34] + "…") if len(raw) > 36 else raw


def _has_external_vigilance_channel(evidence="", scene_prose="", scene_privacy=""):
    """Check whether an out-of-town vigilance increase has an observable real-world transmission channel.

    Strictly checks the cited ``evidence`` rather than scanning the entire ``scene_prose``:
    even in ``open_public`` spaces (e.g. family living room with only heroines present),
    unrelated narration transitions or internal heroine questioning must never pass as an
    external transmission channel to Xu Chengye.
    """
    ev = str(evidence or "")
    return bool(_VIGILANCE_CHANNEL_RE.search(ev))


def _vigilance_tag_block_reason(
    tag,
    target,
    *,
    xcy_abroad,
    ev_text="",
    scene_prose="",
    scene_privacy="",
    su_defected=False,
    enforce_channel_gate=False,
):
    """Return a non-empty log reason if this vigilance tag must be intercepted by perception/defection gates."""
    if tag == _event_tag('VIGILANCE_01'):
        if enforce_channel_gate and xcy_abroad:
            return f" 🔒 [监视矩阵·感知门禁] 徐承邺在外地，拦截 {target} 的「目击确认」标签。"
    elif tag == _event_tag('VIGILANCE_02'):
        if enforce_channel_gate and xcy_abroad and not _has_external_vigilance_channel(ev_text, scene_prose, scene_privacy):
            return f" 🔒 [监视矩阵·感知门禁] 徐承邺在外地且无外部传导渠道，拦截 {target} 的「证据实锤」标签。"
    elif tag == _event_tag('VIGILANCE_03'):
        if enforce_channel_gate and xcy_abroad and not _has_external_vigilance_channel(ev_text, scene_prose, scene_privacy):
            return f" 🔒 [监视矩阵·感知门禁] 徐承邺在外地且无外部传导渠道，拦截 {target} 内部「异常行迹」（不涨警惕）。"
    elif tag == _event_tag('VIGILANCE_04'):
        if su_defected and target != "苏婉青" and "苏婉青" in ev_text and not re.search(r"管家|保姆|阿姨|佣人|物业|保安|司机|助理|秘书", ev_text):
            return f" 🕶️ [监视矩阵] 苏婉青已反水掩护，拦截其作为眼线对 {target} 的汇报。"
        if enforce_channel_gate and xcy_abroad and not _has_external_vigilance_channel(ev_text, scene_prose, scene_privacy):
            if not (not su_defected and target != "苏婉青" and "苏婉青" in ev_text):
                return f" 🔒 [监视矩阵·感知门禁] 徐承邺在外地且证据无真实眼线/外传渠道，拦截 {target} 的「眼线汇报」（不涨警惕）。"
    return ""


def filter_vigilance_events(
    vig_state,
    events,
    *,
    active_cast=None,
    event_evidences=None,
    scene_prose="",
    scene_privacy="",
    intel_state=None,
    su_stats=None,
    enforce_channel_gate=True,
    log_blocked=True,
):
    """Filter out vigilance tags blocked by perception/defection gates before downstream leverage or adrenaline effects."""
    vig_pos = ""
    if isinstance(vig_state, dict):
        vig_pos = str(vig_state.get("位置") or vig_state.get("position") or "外地").strip()
    xcy_abroad = vig_pos in ("", "外地") and ("徐承邺" not in (active_cast or ()))
    su_defected = _is_su_defected(intel_state=intel_state, su_stats=su_stats)
    ev_map = event_evidences if isinstance(event_evidences, dict) else {}
    filtered = {}
    for target, tags in (events or {}).items():
        if target not in VIGILANCE_TARGETS or not isinstance(tags, list):
            continue
        ev_text = str(ev_map.get(target) or "")
        kept = []
        for tag in tags:
            reason = _vigilance_tag_block_reason(
                tag,
                target,
                xcy_abroad=xcy_abroad,
                ev_text=ev_text,
                scene_prose=scene_prose,
                scene_privacy=scene_privacy,
                su_defected=su_defected,
                enforce_channel_gate=enforce_channel_gate,
            )
            if reason:
                if log_blocked:
                    print(reason)
                continue
            kept.append(tag)
        if kept:
            filtered[target] = kept
    return filtered


def _is_su_defected(intel_state=None, su_stats=None):
    """Return True if INTEL-002 (苏婉青眼线身份) has been exposed/consumed AND Su Wanqing has high affection & low shame."""
    consumed = set((intel_state or {}).get("consumed") or [])
    if "INTEL-002" not in consumed:
        return False
    if not isinstance(su_stats, dict):
        return False
    aff = int(su_stats.get("好感", 0) or 0)
    shame = int(su_stats.get("羞耻", 100) or 100)
    return aff >= 70 and shame <= 50

# ============ 任务系统（AI生成属性型任务 · 后端判定 · 串行单任务） ============
TASK_WHITELIST = {
    "系统宿主": ["积分", "经验值", "商业嗅觉", "体力"],
    "沈知韫": ["好感"],
    "徐念薇": ["好感"],
    "苏婉青": ["好感"],
}  # 严格白名单：堕落/欲望/羞耻/高潮/怀孕/内射/被动Lv 硬禁（任务化会诱导越界剧情）
TASK_REWARDS = {"small": (20, 12), "medium": (45, 30), "large": (80, 50)}  # (积分, 经验) 固定档位
TASK_HISTORY_LIMIT = 3  # 最近完成保留条数
TASK_BLOCK_ANCHOR = "【任务状态】"


def _parse_vigilance_block(content):
    """解析【监视状态】块 → {'位置':..., '目标':{名:{警惕,发现,发现几率,动因}}}"""
    anchor = "【监视状态】"
    if anchor not in content:
        return None
    m = re.search(rf"(?m)({re.escape(anchor)}.*?)(?=\n【任务状态】|\n【道具倒计时】|\n▲ 第一层：|\Z)", content, re.DOTALL)
    if not m:
        return None
    block = m.group(1)
    pos_m = re.search(r"徐承邺位置：(.+)", block)
    pos = pos_m.group(1).strip() if pos_m else "外地"
    targets = {}
    for name in VIGILANCE_TARGETS:
        tm = re.search(
            rf"徐承邺_{re.escape(name)}：警惕\s*(\d+)\s*\|\s*发现\s*(\d+)\s*\|\s*发现几率\s*(\d+)(?:\s*\|\s*动因[：:]\s*([^\n|]+))?",
            block)
        if tm:
            targets[name] = {
                "警惕": int(tm.group(1)),
                "发现": int(tm.group(2)),
                "发现几率": int(tm.group(3)),
                "动因": (tm.group(4) or "").strip()[:48],
            }
    return {"位置": pos, "目标": targets}


def _is_exposed(target, shame_events, ds_events=None):
    """目标本回合是否有越界/私密暴露（覆盖 SHAME 与 DS 合法暴露标签）"""
    tags = []
    if isinstance(shame_events, dict) and isinstance(shame_events.get(target), list):
        tags.extend(shame_events[target])
    if isinstance(ds_events, dict) and isinstance(ds_events.get(target), list):
        tags.extend(ds_events[target])
    if not tags:
        return False
    return any(any(k in t for k in VIGILANCE_EXPOSURE_TAGS) for t in tags if isinstance(t, str))


def _apply_vigilance_tags(
    vig,
    events,
    *,
    active_cast=None,
    event_evidences=None,
    scene_prose="",
    scene_privacy="",
    traces=None,
    intel_state=None,
    su_stats=None,
    enforce_channel_gate=False,
    host_biz=0,
    leverage_active=False,
    host_skills=None,
    heroine_passives=None,
    stealth_cover_buff=0,
    mental_focus_buff=False,
    calc_notes_out=None,
):
    """按语义标签、人物敏感度、感知渠道门禁与商战反制结算警惕/发现程度；目击(发现>=3)后警惕下限锁定、降警惕标签无效。"""
    xcy_abroad = vig.get("位置", "外地") in ("", "外地") and ("徐承邺" not in (active_cast or ()))
    su_defected = _is_su_defected(intel_state=intel_state, su_stats=su_stats)
    ev_map = event_evidences if isinstance(event_evidences, dict) else {}
    traces_map = traces if isinstance(traces, dict) else {}
    counter_intel = int(host_biz or 0) >= 80
    h_skills_vig = set(host_skills or ())
    h_pas_map = heroine_passives if isinstance(heroine_passives, dict) else {}
    sb_lv = max(0, min(2, int(stealth_cover_buff or 0)))
    sb_mult = 0.50 if sb_lv >= 2 else (0.75 if sb_lv == 1 else 1.0)
    mental_vig_mult = 0.85 if mental_focus_buff else 1.0
    stealth_total_mult = max(0.35, (0.75 if 'stealth_cover' in h_skills_vig else 1.0) * sb_mult * mental_vig_mult)
    lev_suppress_budget = (14 if bool({'biz_mastery', 'biz_leverage_plus'} & h_skills_vig) else 10) if leverage_active else 0
    direct_gains = {}
    heroine_spill_sources = []

    for target, tags in (events or {}).items():
        if target not in vig["目标"] or not isinstance(tags, list):
            continue
        t = vig["目标"][target]
        locked = t["发现"] >= 3
        prof = VIGILANCE_PROFILE.get(target) or VIGILANCE_PROFILE["徐志北"]
        mult = prof["defected_mult"] if (target == "苏婉青" and su_defected) else prof["gain_mult"]
        ev_text = str(ev_map.get(target) or "")
        before_v = t["警惕"]
        turn_pos_gain = 0
        pos_reason_fallback = ""

        for tag in tags:
            block_reason = _vigilance_tag_block_reason(
                tag,
                target,
                xcy_abroad=xcy_abroad,
                ev_text=ev_text,
                scene_prose=scene_prose,
                scene_privacy=scene_privacy,
                su_defected=su_defected,
                enforce_channel_gate=enforce_channel_gate,
            )
            if block_reason:
                print(block_reason)
                continue
            if tag == _event_tag('VIGILANCE_01'):
                add = int(prof.get("witness_gain", _event_param('VIGILANCE_01', 't_01')))
                t["警惕"] += add
                t["发现"] = max(t["发现"], _event_param('VIGILANCE_01', 't_02'))
                turn_pos_gain += add
                pos_reason_fallback = "亲眼目击异常"
            elif tag == _event_tag('VIGILANCE_02'):
                t["发现"] = max(t["发现"], _event_param('VIGILANCE_02', 't_01'))
                pos_reason_fallback = pos_reason_fallback or "掌握实锤物证"
            elif tag == _event_tag('VIGILANCE_03'):
                base = _event_param('VIGILANCE_03', 't_01')
                add = max(1, int(round(base * mult * stealth_total_mult)))
                if sb_lv > 0:
                    _append_calc_note(calc_notes_out, 'stealth', target, f'{target} 隐匿法则(L{sb_lv})遮掩：异常行迹警惕增幅压制', 'positive')
                visible_traces_t = [
                    tr for tr in (traces_map.get(target) if isinstance(traces_map.get(target), list) else [])
                    if isinstance(tr, dict) and tr.get('visible', True) is not False
                ]
                if visible_traces_t:
                    add += VIGILANCE_TRACE_BONUS
                    print(f" 🔎 [监视矩阵] {target} 身上/现场仍有外露未清理痕迹，异常行迹额外兑现 +{VIGILANCE_TRACE_BONUS} 警惕。")
                if counter_intel and add > 1:
                    ci_cut = max(1, int(round(add * 0.15)))
                    add = max(1, add - ci_cut)
                    print(f" ♟️ [监视矩阵] 商业嗅觉≥80（深局棋手信息反制），{target} 异常行迹警惕减缓 -{ci_cut} -> +{add}。")
                if lev_suppress_budget > 0 and add > 0:
                    cut = min(add, lev_suppress_budget)
                    add -= cut
                    lev_suppress_budget -= cut
                    print(f" ⚖️ [监视矩阵] 商业杠杆压制当轮非目击警惕 -{cut} -> +{add}。")
                if add > 0:
                    t["警惕"] += add
                    t["发现"] = max(t["发现"], min(t["发现"] + _event_param('VIGILANCE_03', 't_02'), _event_param('VIGILANCE_03', 't_03')))
                    turn_pos_gain += add
                    pos_reason_fallback = pos_reason_fallback or "察觉异常行迹"
            elif tag == _event_tag('VIGILANCE_04'):
                base = _event_param('VIGILANCE_04', 't_01')
                add = max(1, int(round(base * mult * stealth_total_mult)))
                if sb_lv > 0:
                    _append_calc_note(calc_notes_out, 'stealth', target, f'{target} 隐匿法则(L{sb_lv})遮掩：眼线汇报警惕增幅压制', 'positive')
                if counter_intel and add > 1:
                    ci_cut = max(1, int(round(add * 0.15)))
                    add = max(1, add - ci_cut)
                    print(f" ♟️ [监视矩阵] 商业嗅觉≥80（深局棋手信息反制），{target} 眼线汇报警惕减缓 -{ci_cut} -> +{add}。")
                if lev_suppress_budget > 0 and add > 0:
                    cut = min(add, lev_suppress_budget)
                    add -= cut
                    lev_suppress_budget -= cut
                    print(f" ⚖️ [监视矩阵] 商业杠杆压制当轮眼线警惕 -{cut} -> +{add}。")
                if add > 0:
                    t["警惕"] += add
                    t["发现"] = max(t["发现"], min(t["发现"] + _event_param('VIGILANCE_04', 't_02'), _event_param('VIGILANCE_04', 't_03')))
                    turn_pos_gain += add
                    pos_reason_fallback = pos_reason_fallback or "收到眼线汇报"
            elif tag == _event_tag('VIGILANCE_05'):
                if not locked:
                    t["警惕"] -= _event_param('VIGILANCE_05', 't_01')
            elif tag == _event_tag('VIGILANCE_06'):
                if not locked:
                    t["警惕"] -= _event_param('VIGILANCE_06', 't_01')
            elif tag == _event_tag('VIGILANCE_07'):
                if not locked:
                    t["警惕"] -= _event_param('VIGILANCE_07', 't_01')
            elif tag in (_event_tag('VIGILANCE_08'), _event_tag('VIGILANCE_09')):
                if not locked:
                    t["警惕"] -= _event_param('VIGILANCE_08', 't_01')
            elif tag == _event_tag('VIGILANCE_10'):
                pass  # 时间衰减由后端每回合统一执行

        if t["发现"] >= 3 and t["警惕"] < VIGILANCE_LOCKED_FLOOR:
            t["警惕"] = VIGILANCE_LOCKED_FLOOR
        t["警惕"] = min(100, max(0, t["警惕"]))
        if turn_pos_gain > 0 or pos_reason_fallback:
            t["动因"] = _compact_vigilance_reason(ev_text, fallback=pos_reason_fallback)
        actual_gain = max(0, t["警惕"] - before_v)
        if actual_gain > 0:
            direct_gains[target] = actual_gain
            if target in ("沈知韫", "苏婉青", "徐念薇") and (active_cast is None or target in active_cast):
                heroine_spill_sources.append((target, actual_gain))

    # 30% 跨目标连带汇聚：同场女主因异常/眼线/目击涨警惕时，徐志北同步分担 30% 联动警惕
    if heroine_spill_sources and "徐志北" in vig["目标"]:
        spill_total = min(10, sum(max(1, int(round(g * VIGILANCE_SPILLOVER_RATIO))) for _, g in heroine_spill_sources))
        direct_host = direct_gains.get("徐志北", 0)
        extra_host = max(0, spill_total - direct_host)
        if extra_host > 0:
            ht = vig["目标"]["徐志北"]
            ht["警惕"] = min(100, max(0, ht["警惕"] + extra_host))
            if ht["发现"] == 0 and ht["警惕"] >= 20:
                ht["发现"] = 1
            src_names = "、".join(n for n, _ in heroine_spill_sources)
            if not ht.get("动因"):
                ht["动因"] = f"受{src_names}异常动向连带波及"
            print(f" 🔗 [监视矩阵] 养弟连带汇聚：{src_names} 引发警惕外溢，徐志北警惕 +{extra_host}（当前 {ht['警惕']}）。")


def _write_vigilance_block(vig, memory_file=None):
    """将结算后的监视状态同步写入 save_state.json 与只读【监视状态】块。"""
    target_file = memory_file or MEMORY_FILE
    _sync_stage_json_state(target_file, lambda st: st.__setitem__('vigilance', copy.deepcopy(vig)))
    if not os.path.exists(target_file):
        return
    with open(target_file, "r", encoding="utf-8") as f:
        content = f.read()
    anchor = "【监视状态】"
    m = re.search(rf"(?m)({re.escape(anchor)}.*?)(?=\n【任务状态】|\n【道具倒计时】|\n▲ 第一层：|\Z)", content, re.DOTALL)
    if not m:
        return
    lines = [anchor, f"徐承邺位置：{vig['位置']}"]
    for name in VIGILANCE_TARGETS:
        t = vig["目标"][name]
        reason = str(t.get("动因") or "").replace("|", " ").replace("\n", " ").strip()[:48]
        suffix = f" | 动因：{reason}" if reason and (t["警惕"] > 0 or t["发现"] > 0) else ""
        lines.append(f"徐承邺_{name}：警惕 {t['警惕']} | 发现 {t['发现']} | 发现几率 {t['发现几率']}{suffix}")
    block = "\n".join(lines) + "\n"
    content = content[:m.start(1)] + block + content[m.end(1):]
    with open(target_file, "w", encoding="utf-8") as f:
        f.write(content)
    print(" [√] 监视状态块已更新")


def process_vigilance_system(
    vigilance_events,
    shame_events,
    memory_file,
    *,
    elapsed_hours=None,
    roll_home=True,
    active_cast=None,
    ds_events=None,
    event_evidences=None,
    scene_prose="",
    scene_privacy="",
    traces=None,
    intel_state=None,
    su_stats=None,
    enforce_channel_gate=False,
    host_biz=0,
    leverage_active=False,
    host_skills=None,
    heroine_passives=None,
    stealth_cover_buff=0,
    mental_focus_buff=False,
    calc_notes_out=None,
):
    """
    徐承邺监视矩阵全自动结算：
    感知渠道门禁 / 分人物敏感度与伦理盲区 / 商战反制与杠杆压制 / 30% 养弟连带 / 分人物时间衰减 /
    五阶分人物回返掷骰（苏婉青40起15%·沈/徐50起10%·65起30~40%·85起65%）/ 发现几率。
    每回合常驻执行（即使 AI 未打标签也走时间衰减与回返判定）。
    """
    if not os.path.exists(memory_file):
        return {}
    with open(memory_file, "r", encoding="utf-8") as f:
        content = f.read()
    vig = _parse_vigilance_block(content)
    if not vig:
        return {}

    _apply_vigilance_tags(
        vig,
        vigilance_events or {},
        active_cast=active_cast,
        event_evidences=event_evidences,
        scene_prose=scene_prose,
        scene_privacy=scene_privacy,
        traces=traces,
        intel_state=intel_state,
        su_stats=su_stats,
        enforce_channel_gate=enforce_channel_gate,
        host_biz=host_biz,
        leverage_active=leverage_active,
        host_skills=host_skills,
        heroine_passives=heroine_passives,
        stealth_cover_buff=stealth_cover_buff,
        mental_focus_buff=mental_focus_buff,
        calc_notes_out=calc_notes_out,
    )

    # 死亡查岗衔接：查岗未抓实锤 → 该次越界目标警惕 -10（虚惊回落）
    for target, tags in (shame_events or {}).items():
        if target in vig["目标"] and isinstance(tags, list) and _event_tag('SHAME_08') in tags:
            if vig["目标"][target]["发现"] < _event_param('SHAME_08', 'vig_target_02'):
                vig["目标"][target]["警惕"] = max(_event_param('SHAME_08', 'vig_target_03'), vig["目标"][target]["警惕"] - _event_param('SHAME_08', 'vig_target_04'))

    # 分人物时间衰减：苏婉青 -1.5/h、沈知韫/徐志北 -2/h、徐念薇 -3/h；目击锁定目标不衰减
    hours = 1 if elapsed_hours is None else max(0, int(elapsed_hours))
    stealth_bonus_decay = 1.0 if 'stealth_cover' in set(host_skills or ()) else 0.0
    for name, t in vig["目标"].items():
        if t["发现"] < 3 and hours > 0 and t["警惕"] > 0:
            rate = float((VIGILANCE_PROFILE.get(name) or {}).get("decay_per_hour", 2.0)) + stealth_bonus_decay
            decay = max(1, int(rate * hours))
            t["警惕"] = max(0, t["警惕"] - decay)
        if t["警惕"] == 0 and t["发现"] < 3:
            t["发现"] = 0
            t["动因"] = ""

    # 在场集合：读取各角色真实所在
    presence = parse_presence_from_memory(content)
    at_home = {name for name, info in presence.items() if "徐家主宅" in info.get("location", "")}
    at_apt = {name for name, info in presence.items() if "市中心顶层公寓" in info.get("location", "")}

    # 五阶分人物回返掷骰：若徐承邺本段正同场对峙则保持当前在场位置，禁止中途随机瞬移回外地
    target_probs = {name: _vigilance_return_prob(name, t["警惕"]) for name, t in vig["目标"].items()}
    prob = max(target_probs.values(), default=0.0)
    on_stage_confronting = bool(active_cast and '徐承邺' in active_cast and vig.get("位置") not in ("", "外地"))
    if roll_home and not on_stage_confronting:
        if prob > 0.0 and random.random() < prob:
            su_prob = target_probs.get("苏婉青", 0.0)
            su_vig = vig["目标"].get("苏婉青", {}).get("警惕", 0)
            home_prio = max(
                ((target_probs.get(n, 0.0), vig["目标"][n]["警惕"]) for n in at_home if n in vig["目标"]),
                default=(0.0, 0),
            )
            if "苏婉青" in at_apt and su_prob > 0.0 and (su_prob, su_vig) >= home_prio:
                vig["位置"] = "市中心顶层公寓"
            else:
                vig["位置"] = "徐家主宅"
        else:
            vig["位置"] = "外地"

    # 发现几率：徐承邺在场且目标同地才可能发现（兼容历史存档「徐家住宅」）
    vig_loc = "徐家主宅" if vig["位置"] == "徐家住宅" else vig["位置"]
    co_present = at_home if vig_loc == "徐家主宅" else (at_apt if vig_loc == "市中心顶层公寓" else set())
    for name, t in vig["目标"].items():
        if vig_loc in ("徐家主宅", "市中心顶层公寓") and name in co_present:
            expo = 30 if _is_exposed(name, shame_events, ds_events=ds_events) else 0
            t["发现几率"] = min(100, 20 + t["警惕"] // 2 + expo)
        else:
            t["发现几率"] = 0

    _write_vigilance_block(vig, memory_file=memory_file)
    summary = {"徐承邺位置": vig["位置"]}
    for name, t in vig["目标"].items():
        summary[f"徐承邺_{name}"] = f"警惕 {t['警惕']} | 发现 {t['发现']} | 发现几率 {t['发现几率']}"
    print(f" [监视矩阵] 徐承邺回返判定：概率 {prob:.0%} → 位置 {vig['位置']} · {summary}")
    return summary


# ============ 任务系统：AI生成属性型任务 · 后端判定 · 串行单任务 ============

def _parse_task_block(content):
    """解析【任务状态】块 → {'current':..., 'history':[...], 'pending_item':..., 'pending_items':[...]}；无块返回 None"""
    anchor = TASK_BLOCK_ANCHOR
    if anchor not in content:
        return None
    m = re.search(rf"(?m)({re.escape(anchor)}.*?)(?=\n【|\n▲ 第一层：|\Z)", content, re.DOTALL)
    if not m:
        return None
    block = m.group(1)
    state = {"current": None, "history": [], "pending_item": None, "pending_items": []}

    # 当前任务：TASK-003 | 标题 | 目标·属性·值 | 档位 | 道具描述 | 状态 | 发布回合N [| 完成回合M]
    cm = re.search(
        r"当前任务：TASK-(\d+) \| ([^|]+) \| ([^|·]+)·([^|·]+)·(\d+) \| (\w+) \| ([^|]+) \| (\S+) \|发布回合(\d+)(?: \|完成回合(\d+))?",
        block,
    )
    if cm:
        state["current"] = {
            "id": f"TASK-{int(cm.group(1)):03d}",
            "title": cm.group(2).strip(),
            "target": cm.group(3).strip(),
            "attr": cm.group(4).strip(),
            "value": int(cm.group(5)),
            "tier": cm.group(6).strip(),
            "item_desc": cm.group(7).strip(),
            "status": cm.group(8).strip(),
            "issue_round": int(cm.group(9)),
            "complete_round": int(cm.group(10)) if cm.group(10) else None,
        }

    # 最近完成：空格缩进行（TASK-NNN | 标题 | 描述 | 完成于回合N | 奖励...）
    hm = re.search(r"最近完成：\n((?: TASK-\d+ \| [^\n]+\n?)*)", block)
    if hm and hm.group(1).strip():
        state["history"] = [ln.strip() for ln in hm.group(1).strip().splitlines() if ln.strip()]

    # 待发道具：兼容单行「待发道具：TASK-NNN | ...」与多行队列「待发道具：\n TASK-NNN | ...」
    pending_hits = re.findall(r"(?:待发道具：|\n )TASK-(\d+) \| ([^|\n]+) \|完成回合(\d+)", block)
    pending_items = list(dict.fromkeys(
        f"TASK-{int(tid):03d} | {desc.strip()} |完成回合{int(rnd)}"
        for tid, desc, rnd in pending_hits
    ))
    state["pending_items"] = pending_items
    state["pending_item"] = pending_items[0] if pending_items else None
    return state


def _write_task_block(state, memory_file=None):
    """将结算后的任务状态写回【任务状态】块（支持待发道具队列，防未领取奖励被覆写）"""
    target_file = memory_file or MEMORY_FILE
    with open(target_file, "r", encoding="utf-8") as f:
        content = f.read()
    anchor = TASK_BLOCK_ANCHOR
    m = re.search(rf"(?m)({re.escape(anchor)}.*?)(?=\n【|\n▲ 第一层：|\Z)", content, re.DOTALL)
    if not m:
        return
    lines = [anchor]
    cur = state.get("current")
    if cur:
        line = (f"当前任务：{cur['id']} | {cur['title']} | {cur['target']}·{cur['attr']}·{cur['value']} "
                f"| {cur['tier']} | {cur['item_desc']} | {cur['status']} |发布回合{cur['issue_round']}")
        if cur.get("complete_round"):
            line += f" |完成回合{cur['complete_round']}"
        lines.append(line)
    else:
        lines.append("当前任务：（无）")
    if state.get("history"):
        lines.append("最近完成：")
        for h in state["history"]:
            lines.append(" " + h)
    else:
        lines.append("最近完成：（空）")
    if "pending_items" in state and isinstance(state["pending_items"], list):
        pending_items = [str(x).strip() for x in state["pending_items"] if str(x).strip()]
        # 兼容旧调用方仅通过 state["pending_item"] = None 弹出队首的行为
        if state.get("pending_item") is None and len(pending_items) == 1:
            pending_items = []
        elif state.get("pending_item") and state["pending_item"] not in pending_items:
            pending_items.insert(0, str(state["pending_item"]).strip())
    else:
        pending_items = [str(state["pending_item"]).strip()] if state.get("pending_item") else []
    pending_items = list(dict.fromkeys(pending_items))
    state["pending_items"] = pending_items
    state["pending_item"] = pending_items[0] if pending_items else None
    if not pending_items:
        lines.append("待发道具：（无）")
    elif len(pending_items) == 1:
        lines.append("待发道具：" + pending_items[0])
    else:
        lines.append("待发道具：")
        for pitem in pending_items:
            lines.append(" " + pitem)
    block = "\n".join(lines) + "\n"
    content = content[:m.start(1)] + block + content[m.end(1):]
    with open(target_file, "w", encoding="utf-8") as f:
        f.write(content)
    task_json = {
        'current': copy.deepcopy(state.get('current')),
        'history': list(state.get('history') or [])[:TASK_HISTORY_LIMIT],
        'pending_items': list(pending_items),
    }
    _sync_stage_json_state(target_file, lambda st: st.__setitem__('tasks', task_json))
    print(" [√] 任务状态块已更新")


def _read_attr_value(content, target, attr):
    """读面板最新区目标属性当前值；读不到返回 None"""
    if target == "系统宿主":
        m = re.search(rf"\[系统宿主\].*?{re.escape(attr)}\s*(-?\d+)", content)
    else:
        m = re.search(rf"\[{re.escape(target)}\].*?{re.escape(attr)}\s*(-?\d+)", content)
    return int(m.group(1)) if m else None


def _read_host_panel(memory_file):
    """读宿主面板绝对值 → {'积分','经验值','体力','商业嗅觉'}；兼容文件路径与已读取正文，读不到返回 None"""
    if not memory_file:
        return None
    if isinstance(memory_file, str) and "[系统宿主]" in memory_file and "\n" in memory_file:
        content = memory_file
    elif os.path.exists(memory_file):
        with open(memory_file, "r", encoding="utf-8") as f:
            content = f.read()
    else:
        return None
    m = re.search(r"\[系统宿主\].*?积分\s*(-?\d+).*?经验值\s*(-?\d+).*?体力\s*(-?\d+).*?商业嗅觉\s*(-?\d+)", content)
    if not m:
        return None
    return {
        "积分": int(m.group(1)),
        "经验值": int(m.group(2)),
        "体力": int(m.group(3)),
        "商业嗅觉": int(m.group(4)),
    }


def _simulate_panel(content, panel_changes):
    """用本回合 panel_changes 在内存中模拟面板最新值（不写文件），供任务判定使用。
    使任务判定基准 = 面板最终显示值（本回合结算后），而非上回合持久化旧值。"""
    if not panel_changes or not isinstance(panel_changes, dict):
        return content
    for char, changes in panel_changes.items():
        if not isinstance(changes, dict):
            continue
        for key, value in changes.items():
            pattern = rf"(\[{re.escape(char)}\].*?{re.escape(key)}\s*)(-?\d+|False|True|Lv\.\d+|\d+%)"
            content = re.sub(pattern, rf"\g<1>{value}", content, count=1)
    return content


def _task_attr_cap(target, attr, cur_val=None, *, memory_file=None, su_85_unlocked=None):
    """返回任务目标属性当前可达到的硬上限；无上限返回 None。"""
    if attr in ("体力", "商业嗅觉"):
        return 100
    if attr == "好感":
        if target == "苏婉青":
            su_base_cap = int(_event_param('AFFECTION_08', 'cur_aff_01'))
            su_unlock_cap = int(_event_param('AFFECTION_08', 'cap_02'))
            unlocked = False
            if su_85_unlocked is not None:
                unlocked = bool(su_85_unlocked)
            elif memory_file:
                try:
                    stage_root = os.path.dirname(os.path.dirname(os.path.abspath(memory_file)))
                    st_obj, _, _ = save_store.load_bundle(stage_root)
                    unlocked = bool((st_obj.get("mechanics") or {}).get("su_affection_85_unlocked", False))
                except Exception:
                    unlocked = False
            if unlocked or (cur_val is not None and cur_val > su_base_cap):
                return su_unlock_cap
            return su_base_cap
        return 100
    return None


_TASK_SCENE_LEAD_RE = re.compile(
    r'^(?:(?:厨房|客厅|卧室|书房|玄关|餐厅|阳台|浴室|车里|画室|办公室|茶几|餐桌|桌面|台面|灶台|灶边|桌角|床头|沙发|地上|柜子|窗台|门边|角落|抽屉|衣柜|托盘)'
    r'[^，。；！？、]{0,12}?(?:多出来的?|放着的?|摆着的?|留着的?|落下的?|搁着的?|上的?|里的?|角的?|边的?))+'
)
_TASK_QUANTIFIER_LEAD_RE = re.compile(
    r'^(?:那|这)?(?:一?[只个块张瓶盒包袋把支枚条件事份对副束罐碟碗杯盏串卷册本幅件]+)(?:[^，。；！？、]{0,10}?的)?'
)


def normalize_task_reward_fields(raw_name='', raw_desc='', task_id='TASK-001'):
    """Deterministically normalize task reward into (concise physical item_name, clean item_desc without double periods)."""
    rn = re.sub(r'[\r\n]+', ' ', str(raw_name or '')).strip()
    rd = re.sub(r'[\r\n]+', ' ', str(raw_desc or '')).strip()
    # Support packed 'name::desc' or 'name｜desc' format inside pending_items queue
    if not rn and ('::' in rd or '｜' in rd):
        sep = '::' if '::' in rd else '｜'
        p1, p2 = rd.split(sep, 1)
        if p1.strip() and p2.strip():
            rn, rd = p1.strip(), p2.strip()
    # Strip trailing punctuation so we never produce double periods like "。。"
    rd_clean = re.sub(r'[。！？；，,.;!?\s]+$', '', rd).strip()
    rn_clean = re.sub(r'^[「『《【"\']|[」』》】"\']$', '', re.sub(r'[。！？；，,.;!?\s]+$', '', rn)).strip()

    def _extract_short_noun(text):
        s = re.sub(r'[。！？；，,.;!?\s]+$', '', str(text or '')).strip()
        if not s:
            return ''
        # Take first clause if multi-clause observation
        parts = [p.strip() for p in re.split(r'[，。；！？,.;!?]+', s) if p.strip()]
        head = parts[0] if parts else s
        # Strip leading scene-observation prefixes like "厨房台面上多出来的一只..." / "灶台角那只..."
        stripped = _TASK_SCENE_LEAD_RE.sub('', head).strip()
        if stripped:
            head = stripped
        # If still long or starts with classifier+modifier ("一只印着灶号的小素纸包"), strip classifier phrase
        if len(head) > 10 or re.match(r'^(?:那|这)?一?[只个块张瓶盒包袋把支枚条份]', head):
            q_strip = _TASK_QUANTIFIER_LEAD_RE.sub('', head).strip()
            if len(q_strip) >= 2:
                head = q_strip
        # If second clause names concrete contents inside a generic container ("里头裹着两小块试蒸的米糕")
        if len(parts) >= 2 and head in ('纸包', '小纸包', '小素纸包', '素纸包', '礼盒', '小盒', '木盒', '布袋', '小袋', '罐子', '瓷罐'):
            m_inner = re.search(r'(?:裹着|装着|盛着|放着|夹着|系着)(?:一?[两三几小大块颗枚片粒份支把条个只]+)?(?:[^，。]{0,6}?的)?([\u4e00-\u9fff]{2,6})', parts[1])
            if m_inner:
                core = m_inner.group(1).strip()
                if core and core not in head:
                    head = f'{core}{head[-2:]}' if len(core) + 2 <= 10 else core
        head = re.sub(r'^(?:一只|一个|一块|一张|一瓶|一盒|一包|一袋|那只|那个|这只|这个|里头的|里面的)', '', head).strip()
        if len(head) > 12:
            if '的' in head:
                tail = head.rsplit('的', 1)[-1].strip()
                if 2 <= len(tail) <= 12:
                    head = tail
            if len(head) > 12:
                head = head[:12].rstrip('的，。、')
        return head

    if not rn_clean or len(rn_clean) > 12 or re.search(r'[，。；！？,]', rn_clean) or _TASK_SCENE_LEAD_RE.search(rn_clean):
        candidate = _extract_short_noun(rn_clean or rd_clean)
        name = candidate if len(candidate) >= 2 else (rn_clean[:12] or rd_clean[:12] or f'{task_id}小物')
    else:
        name = rn_clean

    if not rd_clean or rd_clean == name:
        desc = f'质感细致的{name}，可随身留用或赠予在场人物。'
    else:
        desc = f'{rd_clean}。'
    return name, desc


def _validate_task(task_issue, content, *, baseline_content=None, memory_file=None, su_85_unlocked=None):
    """校验新任务：白名单 / 目标>当前且不超过属性当前上限 / tier合法 / title与item_desc非空。返回 (ok, err)"""
    if not isinstance(task_issue, dict):
        return False, "task_issue 非字典"
    title = str(task_issue.get("title") or "").strip()
    target = str(task_issue.get("target") or "").strip()
    attr = str(task_issue.get("attr") or "").strip()
    tier = str(task_issue.get("tier") or "").strip()
    item_name = str(task_issue.get("item_name") or "").strip()
    item_desc = str(task_issue.get("item_desc") or "").strip()
    if not title:
        return False, "title 为空"
    if target not in TASK_WHITELIST:
        return False, f"目标 {target} 不在白名单"
    if attr not in TASK_WHITELIST[target]:
        return False, f"属性 {attr} 不在 {target} 白名单"
    if tier not in TASK_REWARDS:
        return False, f"档位 {tier} 非法（small/medium/large）"
    if not item_desc and not item_name:
        return False, "item_desc 为空"
    try:
        value = int(task_issue.get("value"))
    except (TypeError, ValueError):
        return False, "value 非整数"
    if value <= 0:
        return False, "value 必须为正整数"
    ref_content = baseline_content if baseline_content is not None else content
    cur_val = _read_attr_value(ref_content, target, attr)
    if cur_val is None:
        return False, f"读取不到 {target} 的 {attr} 当前值"
    if value <= cur_val:
        return False, f"目标值 {value} 必须大于当前值 {cur_val}"
    cap = _task_attr_cap(target, attr, cur_val, memory_file=memory_file, su_85_unlocked=su_85_unlocked)
    if cap is not None and value > cap:
        return False, f"目标值 {value} 超出 {target}·{attr} 当前上限 {cap}"
    return True, None


def _next_task_id(state):
    """生成下一个 TASK-ID（当前 + 历史 + 待领队列最大值 +1）"""
    nums = []
    if state.get("current"):
        m = re.search(r"TASK-(\d+)", state["current"]["id"])
        if m:
            nums.append(int(m.group(1)))
    for h in state.get("history") or []:
        m = re.search(r"TASK-(\d+)", h)
        if m:
            nums.append(int(m.group(1)))
    for p in state.get("pending_items") or []:
        m = re.search(r"TASK-(\d+)", p)
        if m:
            nums.append(int(m.group(1)))
    return f"TASK-{max(nums) + 1 if nums else 1:03d}"


def process_task_system(task_issue, current_round, memory_file, sim_content=None, *, pre_event_content=None):
    """
    任务系统：每回合常驻结算（参照监视矩阵）。
    1) 当前任务进行中 → 读面板目标属性（sim_content 为本回合结算后的模拟面板，缺省读文件持久化值）
       → 达标则标记已完成、结算积分/经验（返回增量）、写最近完成并追加至待发道具队列。
    2) 无进行中任务且 task_issue 非空 → 校验（白名单/目标>基线当前/单任务互斥）→ 挂载新任务，
       严格保留尚未领取的 pending_items 队列（绝不清空未领奖励）。
    返回积分/经验增量 dict（无结算返回 {}）。
    """
    if not os.path.exists(memory_file):
        return {}
    if sim_content is not None:
        content = sim_content
    else:
        with open(memory_file, "r", encoding="utf-8") as f:
            content = f.read()
    state = _parse_task_block(content)
    if state is None:
        return {}
    delta = {}

    # 1. 当前任务判定（常驻，与是否提交 task_issue 无关）
    cur = state.get("current")
    has_active = bool(cur and cur.get("status") == "进行中")
    if has_active:
        cur_val = _read_attr_value(content, cur["target"], cur["attr"])
        if cur_val is not None and cur_val >= cur["value"]:
            points, exp = TASK_REWARDS.get(cur["tier"], TASK_REWARDS["small"])
            cur["status"] = "已完成"
            cur["complete_round"] = current_round
            hist = (f"{cur['id']} | {cur['title']} | {cur['target']}{cur['attr']}达到{cur['value']}"
                    f" |完成于回合{current_round} |奖励积分+{points}经验+{exp}道具×1")
            state["history"].insert(0, hist)
            state["history"] = state["history"][:TASK_HISTORY_LIMIT]
            pending_line = f"{cur['id']} | {cur['item_desc']} |完成回合{current_round}"
            if pending_line not in state["pending_items"]:
                state["pending_items"].append(pending_line)
            state["pending_item"] = state["pending_items"][0]
            delta = {"积分": points, "经验值": exp}
            print(f" 🎯 [任务系统] {cur['id']}「{cur['title']}」完成！积分+{points} 经验+{exp}，待发道具已入队")

    # 2. 新任务挂载（无进行中任务且 AI 提交 task_issue；已完成任务可被替换，且绝不清空未领 pending_items）
    if has_active and task_issue:
        raise ValueError("已有进行中任务，不能覆盖")
    if not has_active and task_issue:
        ok, err = _validate_task(task_issue, content, baseline_content=pre_event_content, memory_file=memory_file)
        if ok:
            next_tid = _next_task_id(state)
            raw_in = str(task_issue.get("item_name") or "").strip()
            raw_id = str(task_issue.get("item_desc") or "").strip()
            eff_target = str(task_issue["target"]).strip()
            eff_attr = str(task_issue["attr"]).strip()
            eff_val = int(task_issue["value"])
            if eff_attr == "好感":
                ref_for_step = pre_event_content if pre_event_content is not None else content
                cur_aff_v = _read_attr_value(ref_for_step, eff_target, "好感")
                cap_v = _task_attr_cap(eff_target, "好感", cur_aff_v, memory_file=memory_file)
                if cur_aff_v is not None and cap_v is not None:
                    min_step = 4 if cur_aff_v >= 85 else 5
                    prev_hist = (state.get("history") or [""])[0]
                    if cur_aff_v >= 90 and f"| {eff_target}好感达到" in str(prev_hist):
                        min_step += 2
                    min_target = min(cap_v, cur_aff_v + min_step)
                    if eff_val < min_target:
                        eff_val = min_target
            clean_name, clean_desc = normalize_task_reward_fields(raw_in, raw_id, task_id=next_tid)
            packed_item_desc = f"{clean_name}::{clean_desc[:-1]}" if clean_desc.endswith("。") else f"{clean_name}::{clean_desc}"
            state["current"] = {
                "id": next_tid,
                "title": str(task_issue["title"]).strip(),
                "target": eff_target,
                "attr": eff_attr,
                "value": eff_val,
                "tier": str(task_issue["tier"]).strip(),
                "item_desc": packed_item_desc if raw_in else (packed_item_desc if (len(raw_id) > 12 or re.search(r'[，。；！？,]', raw_id)) else clean_name),
                "status": "进行中",
                "issue_round": current_round,
                "complete_round": None,
            }
            # 若挂接目标按 pre_event 合法但本幕事件已正好超过，顺带直接判定完成
            post_val = _read_attr_value(content, state["current"]["target"], state["current"]["attr"])
            if pre_event_content is not None and post_val is not None and post_val >= state["current"]["value"]:
                c2 = state["current"]
                points, exp = TASK_REWARDS.get(c2["tier"], TASK_REWARDS["small"])
                c2["status"] = "已完成"
                c2["complete_round"] = current_round
                hist = (f"{c2['id']} | {c2['title']} | {c2['target']}{c2['attr']}达到{c2['value']}"
                        f" |完成于回合{current_round} |奖励积分+{points}经验+{exp}道具×1")
                state["history"].insert(0, hist)
                state["history"] = state["history"][:TASK_HISTORY_LIMIT]
                pending_line = f"{c2['id']} | {c2['item_desc']} |完成回合{current_round}"
                if pending_line not in state["pending_items"]:
                    state["pending_items"].append(pending_line)
                state["pending_item"] = state["pending_items"][0]
                delta = {"积分": delta.get("积分", 0) + points, "经验值": delta.get("经验值", 0) + exp}
            t = state["current"]
            print(f" 📌 [任务系统] 新任务挂载：{t['id']}「{t['title']}」（{t['target']}·{t['attr']}≥{t['value']}）")
        else:
            raise ValueError(f"任务生成被拒绝：{err}")

    _write_task_block(state, memory_file=memory_file)
    return delta


# 人物所在默认锚点（防闪现；与法典卷三驻地表一致）
DEFAULT_PRESENCE = {
    "沈知韫": ("徐家主宅", "常住"),
    "徐念薇": ("大学", "工作日在大学"),
    "苏婉青": ("市中心顶层公寓", "常住"),
    "徐志北": ("徐家主宅", "常住"),
}


def _format_presence_block(presence_map):
    """presence_map: {角色名: (地点, 事由)} — 仅事实行，不写教学文案"""
    lines = ["【人物所在】"]
    for name in ("沈知韫", "徐念薇", "苏婉青", "徐志北"):
        loc, reason = presence_map.get(name, DEFAULT_PRESENCE[name])
        lines.append(f"{name}：{loc} | 事由：{reason}")
    return "\n".join(lines) + "\n"


def parse_presence_from_memory(content=None):
    """读取记忆库【人物所在】，返回 {角色: {location, reason}}。缺块则用默认。"""
    result = {
        n: {"location": loc, "reason": reason}
        for n, (loc, reason) in DEFAULT_PRESENCE.items()
    }
    if content is None:
        if not os.path.exists(MEMORY_FILE):
            return result
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            content = f.read()
    m = re.search(
        r"【人物所在】[^\n]*\n(.*?)(?=\n【当前激活微状态】|\n▶ 上回合历史快照|\n={5,}|\n【当前持久化)",
        content,
        re.DOTALL,
    )
    if not m:
        return result
    block = m.group(1)
    for name in result.keys():
        lm = re.search(
            rf"{re.escape(name)}：\s*([^|\n]+?)\s*\|\s*事由：\s*([^\n]+)",
            block,
        )
        if lm:
            result[name] = {
                "location": lm.group(1).strip(),
                "reason": lm.group(2).strip(),
            }
    return result


def ensure_presence_block(content):
    """若记忆库缺少【人物所在】区块，插入到【当前激活微状态】之前。"""
    if "【人物所在】" in content:
        return content
    block = _format_presence_block(dict(DEFAULT_PRESENCE))
    anchor = "【当前激活微状态】"
    if anchor in content:
        return content.replace(anchor, block + "\n" + anchor, 1)
    # 兜底：插在最新数值块后
    m = re.search(r"(▶ 当前最新数值\n.*?\n)(\n+)", content, re.DOTALL)
    if m:
        return content[: m.end(1)] + "\n" + block + "\n" + content[m.end(1) :]
    return block + "\n" + content


def update_presence(presence_changes):
    """
    更新【人物所在】。
    presence_changes 支持：
      {"苏婉青": {"location": "徐家主宅", "reason": "周五请安"}}
      {"苏婉青": "市中心顶层公寓|回公寓"}
      {"苏婉青": "市中心顶层公寓"}
    未点名的角色原样继承。空 dict 时仅确保区块存在。
    """
    if not os.path.exists(MEMORY_FILE):
        return

    with open(MEMORY_FILE, "r", encoding="utf-8") as f:
        content = f.read()

    content = ensure_presence_block(content)
    current = parse_presence_from_memory(content)
    presence_map = {
        n: (current[n]["location"], current[n]["reason"]) for n in DEFAULT_PRESENCE
    }

    if presence_changes and isinstance(presence_changes, dict):
        for name, val in presence_changes.items():
            if name not in DEFAULT_PRESENCE:
                # 允许扩展角色，但不强制进默认四人表
                continue
            if isinstance(val, dict):
                loc = str(val.get("location") or val.get("loc") or presence_map[name][0]).strip()
                reason = str(val.get("reason") or val.get("事由") or "剧情移动").strip()
            else:
                s = str(val).strip()
                if "|" in s:
                    loc, reason = [x.strip() for x in s.split("|", 1)]
                elif "｜" in s:
                    loc, reason = [x.strip() for x in s.split("｜", 1)]
                else:
                    loc, reason = s, "剧情移动"
            if not loc:
                continue
            presence_map[name] = (loc, reason or "剧情移动")
            print(f" [所在] {name} → {loc}（{reason}）")

    new_block = _format_presence_block(presence_map)
    # 整段替换【人物所在】…到下一主区块之前
    pattern = re.compile(
        r"【人物所在】[^\n]*\n.*?(?=\n【当前激活微状态】|\n▶ 上回合历史快照|\n={5,}|\n【当前持久化)",
        re.DOTALL,
    )
    if pattern.search(content):
        content = pattern.sub(new_block.rstrip() + "\n", content, count=1)
    else:
        content = ensure_presence_block(content)

    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        f.write(content)
    pres_json = {
        n: {'location': loc, 'reason': reason}
        for n, (loc, reason) in presence_map.items()
    }
    _sync_stage_json_state(MEMORY_FILE, lambda st: st.__setitem__('presence', pres_json))
    print(" [√] 人物所在锚点已同步")


class MemoryTransitionValidationError(ValueError):
    """记忆层转移前置校验失败，禁止继续执行注入。"""
    pass


_MEMORY_LAYER_PREFIXES = (
    ("L1", "▲ 第一层：", 3),
    ("L2", "▲ 第二层：", 10),
    ("L3", "▲ 第三层：", 10),
    ("L4", "▲ 第四层：", None),
)
_MEMORY_ITEM_RE = re.compile(
    r"(【\d+(?:-\d+)?】[^\r\n]*(?:\r?\n(?!(?:【\d|▲)).*)*)"
)
_MEMORY_LABEL_RE = re.compile(r"^\s*【(\d+)(?:-(\d+))?】")
_MEMORY_EMPTY_MARKERS = frozenset({
    "", "（空）", "(空)", "（当前为空）", "(当前为空)",
    "...", "…", "无", "none", "None",
})
_MEMORY_EMPTY_MARKERS_CASEFOLD = frozenset(
    marker.casefold() for marker in _MEMORY_EMPTY_MARKERS
)


def _memory_transition_error(message):
    raise MemoryTransitionValidationError(
        "[记忆层校验失败] " + str(message)
    )


def _parse_memory_layer_items(content):
    """只读解析 L1-L4，返回 {L1: [...], ...}；结构异常时抛错。"""
    if not isinstance(content, str):
        _memory_transition_error("记忆库内容不是文本。")

    matches_by_layer = {}
    for label, prefix, _cap in _MEMORY_LAYER_PREFIXES:
        matches = list(re.finditer(
            rf"(?m)^[ \t]*{re.escape(prefix)}[^\r\n]*$",
            content,
        ))
        if len(matches) != 1:
            _memory_transition_error(
                f"{label}锚点数量异常：应为1，实际为{len(matches)}。"
            )
        matches_by_layer[label] = matches[0]

    ordered = [
        matches_by_layer[label].start()
        for label, _prefix, _cap in _MEMORY_LAYER_PREFIXES
    ]
    if any(left >= right for left, right in zip(ordered, ordered[1:])):
        _memory_transition_error("L1-L4锚点顺序异常。")

    layers = {}
    for index, (label, _prefix, _cap) in enumerate(_MEMORY_LAYER_PREFIXES):
        start = matches_by_layer[label].end()
        if index + 1 < len(_MEMORY_LAYER_PREFIXES):
            end = matches_by_layer[
                _MEMORY_LAYER_PREFIXES[index + 1][0]
            ].start()
        else:
            end = len(content)

        body = content[start:end]
        item_matches = list(_MEMORY_ITEM_RE.finditer(body))
        residual = _MEMORY_ITEM_RE.sub("", body).strip()
        if residual and residual.casefold() not in _MEMORY_EMPTY_MARKERS_CASEFOLD:
            _memory_transition_error(
                f"{label}包含无法识别的非条目内容：{residual[:80]}"
            )

        items = []
        for item_match in item_matches:
            item = item_match.group(1).strip()
            label_match = _MEMORY_LABEL_RE.match(item)
            if not label_match:
                _memory_transition_error(
                    f"{label}存在非法条目标记：{item[:80]}"
                )
            start_round = int(label_match.group(1))
            end_round = int(label_match.group(2) or start_round)
            if start_round > end_round:
                _memory_transition_error(
                    f"{label}存在逆序回合范围：{item[:80]}"
                )
            items.append(item)
        layers[label] = items

    return layers


def _memory_item_range(item):
    """返回条目首部的 (起始回合, 结束回合)。"""
    match = _MEMORY_LABEL_RE.match(str(item or ""))
    if not match:
        _memory_transition_error(
            f"无法读取记忆条目回合范围：{str(item)[:80]}"
        )
    return int(match.group(1)), int(match.group(2) or match.group(1))


def _memory_layer_range(items, layer_label):
    if not items:
        _memory_transition_error(
            f"{layer_label}为空，无法校验待转移摘要来源范围。"
        )
    first_start, _first_end = _memory_item_range(items[0])
    _last_start, last_end = _memory_item_range(items[-1])
    return first_start, last_end


def _validate_memory_summary(summary, source_items, source_label):
    """校验摘要非空、非占位；若带首部范围则必须匹配源层。"""
    value = str(summary or "").strip()
    value_casefold = value.casefold()
    if not value or value_casefold in _MEMORY_EMPTY_MARKERS_CASEFOLD:
        _memory_transition_error(
            f"{source_label}转移摘要为空或为占位值。"
        )
    if "xxxxxxxxx" in value_casefold:
        _memory_transition_error(
            f"{source_label}转移摘要包含占位内容。"
        )

    expected = _memory_layer_range(source_items, source_label)
    explicit = _MEMORY_LABEL_RE.match(value)
    if value.startswith("【") and explicit is None:
        _memory_transition_error(
            f"{source_label}转移摘要的显式回合范围格式非法。"
        )
    summary_body = value[explicit.end():].strip() if explicit else value
    summary_body_casefold = summary_body.casefold()
    if not summary_body or summary_body_casefold in _MEMORY_EMPTY_MARKERS_CASEFOLD:
        _memory_transition_error(
            f"{source_label}转移摘要为空或为占位值。"
        )
    if "xxxxxxxxx" in summary_body_casefold:
        _memory_transition_error(
            f"{source_label}转移摘要包含占位内容。"
        )
    if explicit:
        actual = (
            int(explicit.group(1)),
            int(explicit.group(2) or explicit.group(1)),
        )
        if actual != expected:
            _memory_transition_error(
                f"{source_label}转移摘要范围 "
                f"{actual[0]}-{actual[1]} 与源条目范围 "
                f"{expected[0]}-{expected[1]} 不一致。"
            )
    return value


def _memory_delta_text(memory_deltas, field_name):
    value = memory_deltas.get(field_name, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        _memory_transition_error(
            f"{field_name}必须是字符串，实际为{type(value).__name__}。"
        )
    return value.strip()


def validate_memory_transition_preflight(
    current_round, memory_deltas, memory_file=None
):
    """
    只读校验本回合记忆层转移，成功返回诊断信息，失败抛异常。
    不写入记忆库，不修改 memory_deltas，也不触发其他引擎。
    """
    if memory_file is None:
        memory_file = MEMORY_FILE
    if not os.path.exists(memory_file):
        _memory_transition_error(
            f"找不到记忆库文件：{memory_file}"
        )
    if memory_deltas is None:
        memory_deltas = {}
    if not isinstance(memory_deltas, dict):
        _memory_transition_error(
            f"memory_deltas必须是字典，实际为{type(memory_deltas).__name__}。"
        )

    with open(memory_file, "r", encoding="utf-8") as handle:
        content = handle.read()
    layers = _parse_memory_layer_items(content)

    for label, _prefix, cap in _MEMORY_LAYER_PREFIXES:
        if cap is not None and len(layers[label]) > cap:
            _memory_transition_error(
                f"{label}已有{len(layers[label])}条，超过容量{cap}。"
            )

    primary_round = _memory_delta_text(memory_deltas, "l1_new_round")
    legacy_round = _memory_delta_text(memory_deltas, "new_round_detail")
    if primary_round and legacy_round and primary_round != legacy_round:
        _memory_transition_error(
            "l1_new_round与new_round_detail同时存在且内容冲突。"
        )
    new_round = primary_round or legacy_round

    l1_summary = _memory_delta_text(
        memory_deltas, "l1_to_l2_condensed"
    )
    l2_summary = _memory_delta_text(
        memory_deltas, "l2_to_l3_summary"
    )
    l3_summary = _memory_delta_text(
        memory_deltas, "l3_to_l4_summary"
    )

    l1_items = layers["L1"]
    l2_items = layers["L2"]
    l3_items = layers["L3"]
    round_prefix = f"【{current_round}】"
    same_round_indices = [
        index for index, item in enumerate(l1_items)
        if item.startswith(round_prefix)
    ]
    if len(same_round_indices) > 1:
        _memory_transition_error(
            f"L1存在重复的当前回合条目：{round_prefix}。"
        )
    same_round_index = (
        same_round_indices[0] if same_round_indices else None
    )
    adds_l1 = bool(new_round) and same_round_index is None

    l1_transfer = bool(l1_summary)
    if l1_transfer:
        if not adds_l1 or len(l1_items) != 3:
            _memory_transition_error(
                "提交L1→L2摘要时，本回合没有产生合法的L1新增转移。"
            )
        l1_summary = _validate_memory_summary(
            l1_summary, l1_items[:1], "L1"
        )
    elif adds_l1 and len(l1_items) == 3:
        _memory_transition_error(
            "本回合新增L1将使第一层超过3条，但缺少l1_to_l2_condensed。"
        )

    l2_transfer = bool(l2_summary)
    if l2_transfer:
        if len(l2_items) != 10:
            _memory_transition_error(
                f"提交L2→L3摘要时，L2有{len(l2_items)}条，必须为10条。"
            )
        l2_summary = _validate_memory_summary(
            l2_summary, l2_items, "L2"
        )

    l3_transfer = bool(l3_summary)
    if l3_transfer:
        if len(l3_items) != 10:
            _memory_transition_error(
                f"提交L3→L4摘要时，L3有{len(l3_items)}条，必须为10条。"
            )
        l3_summary = _validate_memory_summary(
            l3_summary, l3_items, "L3"
        )

    staged_l1 = list(l1_items)
    staged_l2 = list(l2_items)
    staged_l3 = list(l3_items)

    if l3_transfer:
        staged_l3 = []
    if l2_transfer:
        staged_l2 = []
        staged_l3.append(l2_summary)
    if l1_transfer:
        staged_l1.pop(0)
        staged_l2.append(l1_summary)

    if l1_transfer and len(staged_l2) > 10:
        _memory_transition_error(
            f"模拟L1→L2后第二层将有{len(staged_l2)}条，"
            "但缺少l2_to_l3_summary。"
        )
    if l2_transfer and len(staged_l3) > 10:
        _memory_transition_error(
            f"模拟L2→L3后第三层将有{len(staged_l3)}条，"
            "但缺少l3_to_l4_summary。"
        )

    if new_round:
        if same_round_index is None:
            staged_l1.append(f"【{current_round}】{new_round}")
        else:
            staged_l1[same_round_index] = (
                f"【{current_round}】{new_round}"
            )

    if len(staged_l1) > 3:
        _memory_transition_error(
            f"模拟写入后L1将有{len(staged_l1)}条，未完成合法转移。"
        )
    if len(staged_l2) > 10:
        _memory_transition_error(
            f"模拟写入后L2将有{len(staged_l2)}条，未完成合法转移。"
        )
    if len(staged_l3) > 10:
        _memory_transition_error(
            f"模拟写入后L3将有{len(staged_l3)}条，未完成合法转移。"
        )

    return {
        "l1_count": len(l1_items),
        "l2_count": len(l2_items),
        "l3_count": len(l3_items),
        "l4_count": len(layers["L4"]),
        "adds_l1": adds_l1,
        "same_round_overwrite": (
            same_round_index is not None and bool(new_round)
        ),
        "l1_transfer": l1_transfer,
        "l2_transfer": l2_transfer,
        "l3_transfer": l3_transfer,
        "staged_l1_count": len(staged_l1),
        "staged_l2_count": len(staged_l2),
        "staged_l3_count": len(staged_l3),
    }
def update_global_memory(current_round, memory_deltas, panel_changes):
    """
    混合异步记忆引擎
    接管了所有的物理切片与移动，彻底解放AI前台的重复复读。
    """
    validate_memory_transition_preflight(current_round, memory_deltas)

    if not os.path.exists(MEMORY_FILE):
        return


    with open(MEMORY_FILE, "r", encoding="utf-8") as f:
        content = f.read()

    # 1. 更新面板数值 (历史快照备份)
    if panel_changes:
        # Step 1: Extract latest stats and update them
        match = re.search(r"(▶ 当前最新数值\n)(.*?)(\n+(?:【当前激活微状态】|={10,}))", content, re.DOTALL)
        if match:
            latest_stats = match.group(2)
            new_latest_stats = latest_stats
            for char, changes in panel_changes.items():
                for key, value in changes.items():
                    pattern = rf"(\[{re.escape(char)}\].*?{re.escape(key)}\s*)(-?\d+|False|True|Lv\.\d+|\d+%)"
                    new_latest_stats = re.sub(pattern, rf"\g<1>{value}", new_latest_stats)
            
            # Update the latest stats block
            content = content[:match.start(2)] + new_latest_stats + content[match.end(2):]
            
            # Step 2: Push the old latest stats down to history snapshot EXACTLY ONCE
            # Find the history block and overwrite ONLY the stats part
            hist_match = re.search(r"(▶ 上回合历史快照[^\n]*\n)(.*?)(\n+(?:={10,}|【当前持久化状态与BUFF】))", content, re.DOTALL)
            if hist_match:
                content = content[:hist_match.start(2)] + latest_stats + content[hist_match.end(2):]

    # 2. 混合异步记忆引擎处理
    if not memory_deltas:
        memory_deltas = {}
        
    l1_start = content.find("▲ 第一层：")
    l2_start = content.find("▲ 第二层：")
    l3_start = content.find("▲ 第三层：")
    l4_start = content.find("▲ 第四层：")
    
    l1_text = content[l1_start:l2_start] if l1_start != -1 and l2_start != -1 else ""
    l2_text = content[l2_start:l3_start] if l2_start != -1 and l3_start != -1 else ""
    l3_text = content[l3_start:l4_start] if l3_start != -1 and l4_start != -1 else ""
    l4_text = content[l4_start:] if l4_start != -1 else ""

    def extract_items(layer_text):
        items = re.findall(r"(【\d+(?:-\d+)?】[^\n]*(?:\n(?!(?:【\d|▲)).*)*)", layer_text)
        # 过滤掉模板中的范例内容
        return [item.strip() for item in items if "xxxxxxxxx" not in item]
        
    l1_items = extract_items(l1_text)
    l2_items = extract_items(l2_text)
    l3_items = extract_items(l3_text)
    l4_items = extract_items(l4_text)

    # A. 触发式宏观总结打包
    l3_summary = memory_deltas.get("l3_to_l4_summary", "").strip()
    if l3_summary:
        if l3_items and not l3_summary.startswith("【"):
            match_start = re.search(r"【(\d+)", l3_items[0])
            match_end = re.search(r"-(\d+)】", l3_items[-1])
            if not match_end:
                match_end = re.search(r"【(\d+)】", l3_items[-1])
            if match_start and match_end:
                l3_summary = f"【{match_start.group(1)}-{match_end.group(1)}】{l3_summary}"
        l3_items = [] # 清空
        l4_items.append(l3_summary)
        print(" 📦 [记忆引擎] 触发【深渊纪元浓缩】，已清空第三层，推入第四层！")
        
    l2_summary = memory_deltas.get("l2_to_l3_summary", "").strip()
    if l2_summary:
        if l2_items and not l2_summary.startswith("【"):
            match_start = re.search(r"【(\d+)】", l2_items[0])
            match_end = re.search(r"【(\d+)】", l2_items[-1])
            if match_start and match_end:
                l2_summary = f"【{match_start.group(1)}-{match_end.group(1)}】{l2_summary}"
        l2_items = [] # 清空
        l3_items.append(l2_summary)
        print(" 📦 [记忆引擎] 触发【近期事实打包】，已清空第二层，推入第三层！")

    # B. L1 -> L2 手动降维 (由AI判断并提供精简文本)
    l1_to_l2 = memory_deltas.get("l1_to_l2_condensed", "").strip()
    if l1_to_l2:
        if len(l1_items) != 3:
            _memory_transition_error(
                f"L1转移前条目数异常：应为3，实际为{len(l1_items)}。"
            )
        prefix = ""
        match = re.search(r"^(【\d+】)", l1_items[0])
        if match:
            prefix = match.group(1)
        l1_items.pop(0) # 合法L1->L2转移，摘要已通过预检

        if prefix and not l1_to_l2.startswith("【"):
            l1_to_l2 = f"{prefix}{l1_to_l2}"

        l2_items.append(l1_to_l2)
        print(" 🔪 [记忆引擎] L1->L2 切片触发，已将AI提取的精简记录推入第二层！")

    # C. 增量写入第一层（自动剥离历史遗留的序幕隐藏标记，绝不滞留 L1）
    new_round = save_store.strip_prologue_marker(memory_deltas.get("l1_new_round", "").strip())
    if not new_round:
        new_round = save_store.strip_prologue_marker(memory_deltas.get("new_round_detail", "").strip()) # 兼容旧版Key
        
    is_overwrite = False
    if new_round:
        round_prefix = f"【{current_round}】"
        replaced = False
        for i in range(len(l1_items)):
            if l1_items[i].startswith(round_prefix):
                l1_items[i] = f"{round_prefix}{new_round}"
                replaced = True
                is_overwrite = True
                print(f" ⚠️ [防重叠机制] 检测到【第 {current_round} 回合】的存档已存在！已为您执行同回合覆盖更新。")
                break
        
        if not replaced:
            l1_items.append(f"{round_prefix}{new_round}")

    # 构造前硬检查：任何未合法转移的超容量都必须报错。
    for layer_name, items, capacity in (
        ("L1", l1_items, 3),
        ("L2", l2_items, 10),
        ("L3", l3_items, 10),
    ):
        if len(items) > capacity:
            _memory_transition_error(
                f"构造前{layer_name}有{len(items)}条，超过容量{capacity}。"
            )

    def build_layer(header, items, empty_msg="（空）"):
        res = header + "\n"
        if not items:
            res += empty_msg + "\n\n"
        else:
            res += "\n\n".join(items) + "\n\n"
        return res

    new_l1 = build_layer("▲ 第一层：【即时运存区】", l1_items)
    new_l2 = build_layer("▲ 第二层：【回想运存区】", l2_items)
    new_l3 = build_layer("▲ 第三层：【近期事实缓存区】", l3_items)
    new_l4 = build_layer("▲ 第四层：【深渊纪元浓缩区】", l4_items)

    new_tail = new_l1 + new_l2 + new_l3 + new_l4
    content = content[:l1_start] + new_tail
    
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        f.write(content)
    # 若 P3 记忆存储已存在，同步更新 memory_store.json（清除 prologue_active），同时保留本轮写入的 L1-L4 文本
    if os.path.exists(os.path.join(BASE_DIR, save_store.MEMORY_LAYERS_PATH)):
        try:
            st_obj, ly_obj, _ = save_store.load_bundle(BASE_DIR)
            ly_obj = save_store.set_layer_strings(
                ly_obj,
                {"L1": l1_items, "L2": l2_items, "L3": l3_items, "L4": l4_items},
                prologue_active=False if new_round else ly_obj.get("prologue_active", False),
            )
            if new_round and isinstance(ly_obj, dict) and 'episodes' in ly_obj:
                ly_obj = save_store.record_memory_turn(
                    ly_obj,
                    fact=new_round,
                    day=max(1, int(current_round or 1)),
                    location=str((st_obj.get('presence') or {}).get('徐志北', {}).get('location') or ''),
                    day_crossed=True,
                )
            st_obj['runtime']['last_closed'] = max(int(st_obj['runtime'].get('last_closed') or 0), int(current_round or 0))
            save_store.save_bundle(BASE_DIR, st_obj, ly_obj)
            # Only preserve legacy L1-L4 MEMORY_FILE verbatim when L2/L3/L4 legacy layers are populated
            if l2_items or l3_items or l4_items:
                with open(MEMORY_FILE, "w", encoding="utf-8") as f:
                    f.write(content)
                st_obj.setdefault('rendered_sha256', {})['memory_txt'] = save_store._sha256_bytes(content.encode('utf-8'))
                save_store._atomic_write_bytes(os.path.join(BASE_DIR, save_store.SAVE_STATE_PATH), save_store._json_bytes(st_obj))
        except Exception:
            pass
        
    if is_overwrite:
        print(f" [√] 存档/全局记忆库.txt 异步引擎更新完成（回合 {current_round} - 本次为同回合覆盖更新）")
    else:
        print(f" [√] 存档/全局记忆库.txt 异步引擎更新完成（回合 {current_round}）")


# ============ 道具图鉴引擎（V3.0：save_store 单一真相 / 活跃·已部署·已交付·历史四区分离 / giftable） ============
ITEM_ANCHOR_DEPLOYED = "▼ 已部署装置区 ▼"
ITEM_ANCHOR_DELIVERED = "▼ 已交付道具区 ▼"
ITEM_ANCHOR_HISTORY = "▼ 已过期/已消耗道具历史区 ▼"
_ITEM_BLOCK_RE = re.compile(r"【道具名称】：(?P<name>[^\n]+)\n(?P<body>[\s\S]*?)(?=\n\n【道具名称】|\n\n(?:=+|▼)|\Z)")


def _active_item_zone(content):
    """活跃道具区 = 文件头部到已部署/已交付/历史区锚点之间（不含已部署、已交付与历史区）。"""
    stops = [
        idx for idx in (
            content.find(ITEM_ANCHOR_DEPLOYED),
            content.find(ITEM_ANCHOR_DELIVERED),
            content.find(ITEM_ANCHOR_HISTORY),
        ) if idx != -1
    ]
    return content[:min(stops)] if stops else content


def _find_item_block(content, name=None, item_id=None):
    """在活跃区按名称或 ID 定位条目块，返回 {start, end, block} 或 None。"""
    zone = _active_item_zone(content)
    for m in _ITEM_BLOCK_RE.finditer(zone):
        if name is not None and m.group("name").strip() == name:
            return {"start": m.start(), "end": m.end(), "block": m.group(0)}
        if item_id is not None:
            idm = re.search(r"【道具ID】：(ITEM-\d+)", m.group("body"))
            if idm and idm.group(1) == item_id:
                return {"start": m.start(), "end": m.end(), "block": m.group(0)}
    return None


def _parse_item_block(block):
    """解析单条道具记录 → {字段: 值}。"""
    item = {}
    for key in ("道具ID", "品级", "类型", "分类", "使用模式", "描述", "数量", "获得回合", "当前状态", "位置",
                "安装点位", "隐蔽部署", "部署时间", "暴露风险", "使用对象", "偏好对象", "时效", "剩余时效", "过期规则",
                "使用记录", "备注", "系统效果", "可赠予"):
        m = re.search(rf"【{key}】：([^\n]*)", block)
        item[key] = m.group(1).strip() if m else ""
    return item


def _int_of(raw, default=1):
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return default


def _normalize_item(item, current_round):
    """将传入条目规整为完整记录字段；desc/remark 空行归一；remaining 缺省取时效。"""
    item_name = str(item.get('name', '未命名道具')).strip() or '未命名道具'
    duration_raw = str(item.get('duration', '无')).strip()
    turns = _int_of(duration_raw, 0)
    has_timer = "临时性" in str(item.get('type', '')) and turns > 0
    remaining = str(item.get('remaining', '')).strip()
    if not remaining or remaining in ("无", "后台接管", "交由记忆库后台接管倒计时"):
        remaining = str(turns) + "回合" if has_timer else "无"

    def flat(v):
        return str(v).replace("\n", " ").replace("\r", " ").strip()

    sys_eff = flat(item.get('system_effect', ''))
    gift_raw = item.get('giftable')
    if type(gift_raw) is bool:
        giftable = gift_raw
    elif isinstance(gift_raw, str) and gift_raw.strip():
        giftable = gift_raw.strip() not in ('否', 'false', 'False', '0', '不可赠予')
    else:
        giftable = not bool(sys_eff)
    usage_mode = save_store.infer_usage_mode(sys_eff, giftable, item.get('usage_mode', ''))

    raw_pref = item.get('preferred_by')
    if isinstance(raw_pref, str):
        pref_list = [x.strip() for x in re.split(r'[、,，/\s]+', raw_pref) if x.strip() in save_store.HEROINES]
    elif isinstance(raw_pref, (list, tuple)):
        pref_list = [str(x).strip() for x in raw_pref if str(x).strip() in save_store.HEROINES]
    else:
        pref_list = []
    raw_grade = str(item.get('grade') or '').strip().upper()
    grade = raw_grade if raw_grade in ('T1', 'T2', 'T3', 'T4') else ''

    return {
        "id": str(item.get('id', '')).strip(),
        "name": item_name,
        "type": str(item.get('type', '临时性（消耗品）')).strip() or '临时性（消耗品）',
        "category": flat(item.get('category', '')),
        "grade": grade,
        "usage_mode": usage_mode,
        "desc": flat(item.get('desc', '')),
        "quantity": max(1, _int_of(item.get('quantity', 1), 1)),
        "obtain_round": str(item.get('obtain_round', current_round)).strip(),
        "status": str(item.get('status', '仓库中')).strip() or '仓库中',
        "location": flat(item.get('location', '无')) or '无',
        "spot": flat(item.get('spot', '')),
        "hidden": bool(item.get('hidden', True)),
        "installed_clock": flat(item.get('installed_clock', '')),
        "target": flat(item.get('target', '未使用')) or '未使用',
        "duration": duration_raw or '无',
        "remaining": remaining,
        "remaining_turns": turns if has_timer else None,
        "expire_rule": flat(item.get('expire_rule', '时效归零后立即完全失效')) or '时效归零后立即完全失效',
        "usage_record": flat(item.get('usage_record', f'回合{current_round} - 已记录')) or f'回合{current_round} - 已记录',
        "remark": flat(item.get('remark', '')),
        "system_effect": sys_eff,
        "giftable": giftable,
        "preferred_by": list(dict.fromkeys(pref_list)),
        **({"wardrobe": save_store.normalize_wardrobe_meta(item.get('wardrobe'))} if save_store.normalize_wardrobe_meta(item.get('wardrobe')) else {}),
        "_timer": has_timer,
        "_turns": turns if has_timer else 0,
    }


def _merge_usage(old_usage, addition):
    old_u = str(old_usage or "").strip()
    if not old_u or old_u == "无":
        return addition
    if addition in old_u:
        return old_u
    return f"{old_u} / {addition}"


def update_item_catalog(current_round, new_item_entries):
    """
    道具图鉴引擎（V3.0）：以 save_store 为唯一真相，严格隔离活跃区/已部署区/已交付区/历史区；
    - add 仅堆叠活跃区「仓库中」同名条目，绝不覆盖已交付赠礼或已部署装置；
    - update 局部合并，严格保留未传的描述/备注/系统效果/使用记录/可赠予/使用模式字段；
    - 同步单向渲染徐志北道具图鉴.txt 与全局记忆库.txt【道具倒计时】。
    """
    if not new_item_entries:
        return {}
    if not os.path.exists(ITEM_FILE) and not os.path.exists(os.path.join(BASE_DIR, save_store.SAVE_STATE_PATH)):
        return {}
    if os.path.exists(ITEM_FILE):
        with open(ITEM_FILE, "r", encoding="utf-8") as f:
            raw_item_txt = f.read()
        if ITEM_ANCHOR_HISTORY not in raw_item_txt:
            raise RuntimeError("道具引擎：找不到历史区锚点！写入失败（已中止注入并触发全局回滚）。")

    state, layers, _ = save_store.load_bundle(BASE_DIR)
    items_box = state["items"]
    active = items_box["active"]
    history = items_box["history"]
    summary = {"added": [], "updated": [], "consumed": [], "archived": []}

    def _find_active_idx(item_name=None, item_id="", *, only_in_storage=False):
        if item_id:
            for idx, it in enumerate(active):
                if it.get("id") == item_id:
                    return idx
            return None
        for idx, it in enumerate(active):
            if it.get("name") == item_name:
                if only_in_storage and it.get("status") != "仓库中":
                    continue
                return idx
        return None

    def _alloc_id(explicit_id):
        if explicit_id and re.fullmatch(r"ITEM-\d+", explicit_id):
            num = int(explicit_id.split("-")[1])
            items_box["next_seq"] = max(int(items_box.get("next_seq", 1)), num + 1)
            return explicit_id
        seq = int(items_box.get("next_seq", 1))
        existing_nums = [
            int(it["id"].split("-")[1])
            for bucket in (
                items_box["active"],
                items_box.get("deployed", []),
                items_box["delivered"],
                items_box["history"],
            )
            for it in bucket
            if re.fullmatch(r"ITEM-\d+", str(it.get("id") or ""))
        ]
        seq = max(seq, (max(existing_nums) + 1) if existing_nums else 1)
        items_box["next_seq"] = seq + 1
        return f"ITEM-{seq:03d}"

    for item in new_item_entries:
        item_name = str(item.get("name", "未命名道具")).strip() or "未命名道具"
        action = str(item.get("action", "add")).strip() or "add"
        item_id = str(item.get("id", "")).strip()
        norm = _normalize_item(item, current_round)

        if action == "consume":
            idx = _find_active_idx(item_name=item_name, item_id=item_id)
            if idx is None:
                print(f" [道具引擎] 消耗失败：活跃区找不到道具「{item_name}」（ID：{item_id or '无'}）")
                continue
            cur = active[idx]
            new_q = int(cur.get("quantity", 1)) - norm["quantity"]
            if new_q <= 0:
                cur = copy.deepcopy(active.pop(idx))
                cur["status"] = "已消耗"
                cur["remaining_turns"] = None
                cur["remaining"] = "无"
                cur["usage_record"] = _merge_usage(cur.get("usage_record"), f"回合{current_round} - 消耗")
                history.insert(0, cur)
                summary["consumed"].append(item_name)
            else:
                cur["quantity"] = new_q
                cur["usage_record"] = _merge_usage(cur.get("usage_record"), f"回合{current_round} - 消耗{norm['quantity']}份")
                summary["updated"].append(item_name)
            continue

        if action == "archive":
            idx = _find_active_idx(item_name=item_name, item_id=item_id)
            if idx is None:
                print(f" [道具引擎] 归档失败：活跃区找不到道具「{item_name}」（ID：{item_id or '无'}）")
                continue
            cur = copy.deepcopy(active.pop(idx))
            cur["status"] = "已归档"
            cur["remaining_turns"] = None
            cur["remaining"] = "无"
            cur["usage_record"] = _merge_usage(cur.get("usage_record"), f"回合{current_round} - 手动归档")
            history.insert(0, cur)
            summary["archived"].append(item_name)
            continue

        if action == "update":
            idx = _find_active_idx(item_name=item_name, item_id=item_id)
            if idx is not None:
                cur = active[idx]
                # 局部合并：仅覆盖调用方显式传入的字段，绝不抹除原有描述/备注/系统效果/使用记录
                explicit_map = {
                    "type": "type", "desc": "desc", "status": "status", "location": "location",
                    "target": "target", "duration": "duration", "remaining": "remaining",
                    "expire_rule": "expire_rule", "usage_record": "usage_record",
                    "remark": "remark", "system_effect": "system_effect", "giftable": "giftable",
                }
                for raw_k, dst_k in explicit_map.items():
                    if raw_k in item and item[raw_k] not in (None, ""):
                        cur[dst_k] = norm[dst_k]
                if "quantity" in item and item["quantity"] is not None:
                    cur["quantity"] = norm["quantity"]
                if "duration" in item and norm["_timer"]:
                    cur["remaining_turns"] = norm["_turns"]
                    cur["remaining"] = f"{norm['_turns']}回合"
                active[idx] = save_store.normalize_item_dict(cur)
                summary["updated"].append(item_name)
                print(f" 🎒 [道具引擎] 已局部更新道具：{item_name}（{cur['id']}）")
                continue

        # action == 'add'（或 update 未命中时退化新增）：仅堆叠活跃区「仓库中」同名条目，绝不覆盖已交付道具
        idx = _find_active_idx(item_name=item_name, item_id=item_id, only_in_storage=(action == "add" and not item_id))
        if idx is not None:
            cur = active[idx]
            cur["quantity"] = int(cur.get("quantity", 1)) + norm["quantity"]
            if norm["_timer"] and cur.get("remaining_turns") is None:
                cur["remaining_turns"] = norm["_turns"]
                cur["remaining"] = f"{norm['_turns']}回合"
            active[idx] = save_store.normalize_item_dict(cur)
            summary["updated"].append(item_name)
            print(f" 🎒 [道具引擎] 已堆叠仓库道具：{item_name}（{cur['id']}，数量 {cur['quantity']}）")
        else:
            new_id = _alloc_id(item_id)
            rec = save_store.normalize_item_dict({
                **{k: v for k, v in norm.items() if not k.startswith("_")},
                "id": new_id,
                "remaining_turns": norm["_turns"] if norm["_timer"] else None,
            })
            active.append(rec)
            summary["added"].append(item_name)
            print(f" 🎁 [道具引擎] 已新增道具条目：{item_name}（{new_id}，数量 {rec['quantity']}）")

    save_store.save_bundle(BASE_DIR, state, layers)
    return summary


def process_item_timers(memory_file, item_file, current_round):
    """
    道具倒计时结算（V3.0）：统一从 save_store.items.active 递减 remaining_turns；
    归零道具自动移入 items.history（status='已过期'），并同步渲染两份可读视图。
    """
    if not os.path.exists(memory_file) and not os.path.exists(item_file):
        return {}
    stage_root = os.path.dirname(os.path.dirname(os.path.abspath(memory_file)))
    state, layers, _ = save_store.load_bundle(stage_root)
    active = state["items"]["active"]
    history = state["items"]["history"]
    expired = []
    kept = []
    changed = False
    for it in active:
        rem = it.get("remaining_turns")
        if rem is None:
            kept.append(it)
            continue
        changed = True
        rem = int(rem) - 1
        if rem <= 0:
            expired_item = copy.deepcopy(it)
            expired_item["status"] = "已过期"
            expired_item["remaining_turns"] = None
            expired_item["remaining"] = "无"
            expired_item["usage_record"] = _merge_usage(
                expired_item.get("usage_record"),
                f"回合{current_round} - 时效耗尽自动归档",
            )
            history.insert(0, expired_item)
            expired.append(it["name"])
            print(f" ⌛ [道具引擎] {it['name']}（{it['id']}）时效归零，自动失效归档。")
        else:
            it["remaining_turns"] = rem
            it["remaining"] = f"{rem}回合"
            kept.append(it)
    state["items"]["active"] = kept
    if changed:
        save_store.save_bundle(stage_root, state, layers)
    return {"expired": expired}


def update_npc_roster(current_round, new_npc_entries):
    """兼容保留空操作：次要NPC名册已移除，配角线头统一由四层记忆与活体世界导演承载。"""
    return None


# 【ENI 改造：绝对路径日志生成器】
# SYSTEM_LOG 方案A：强制模板节名（与常驻主规则一致）
_SYSLOG_REQUIRED_HEADERS = (
    "【SYSTEM_LOG】",
    "【应查】",
    "【实查】",
    "【豁免】",
    "【V1验收】",
    "【事件打标】",
    "【记忆/所在】",
)

# 最小键集适配世界书迁移——narrative.pace 已迁世界书，最小从四键降为三键
# 每回 must_keys 不可豁免、且必须出现在 must 与 query 中
_SYSLOG_MIN_MUST_KEYS = frozenset({
    "state.memory",
    "contract.inject",
    "gate.V1",
})

# 禁止写入 skip 的 key（红线）
_SYSLOG_NO_SKIP_KEYS = _SYSLOG_MIN_MUST_KEYS


def _parse_syslog_key_line(system_log, field_name):
    """
    从 SYSTEM_LOG 中解析 must_keys: / query_keys: 行。
    支持半角/全角冒号；值为逗号或中文逗号/空白分隔的 key 列表。
    """
    if not system_log:
        return None
    # 匹配 field_name: k1, k2 或 field_name：k1，k2
    pat = re.compile(
        rf"(?m)^\s*{re.escape(field_name)}\s*[:：]\s*(.*?)\s*$"
    )
    m = pat.search(system_log)
    if not m:
        return None
    raw = m.group(1).strip()
    if not raw or raw in ("...", "…", "无", "none", "None"):
        return set()
    # 去掉可能的括号包裹
    raw = raw.strip("[]（）()")
    parts = re.split(r"[,，;；\s]+", raw)
    keys = set()
    for p in parts:
        k = p.strip().strip("`\"'")
        # 去除世界书 [世] 后缀，确保 must_keys ⊆ query_keys 字符串比较一致
        if k.endswith("[世]") or k.endswith("[世"):
            k = k[:-3] if k.endswith("[世]") else k.rstrip("[世")
        if k:
            keys.add(k)
    return keys


def _parse_syslog_skip_keys(system_log):
    """
    解析【豁免】节中的 skip 行。
    合法：skip: 无
    或：skip: key=理由, key2=理由
    返回被声明豁免的 key 集合（不含「无」）。
    """
    if not system_log:
        return set()
    m = re.search(r"(?m)^\s*skip\s*[:：]\s*(.+?)\s*$", system_log)
    if not m:
        return set()
    raw = m.group(1).strip()
    if raw in ("无", "none", "None", "...", "…", ""):
        return set()
    skipped = set()
    for part in re.split(r"[,，;；]+", raw):
        part = part.strip()
        if not part:
            continue
        # key=理由 或 仅 key
        if "=" in part:
            k = part.split("=", 1)[0].strip()
        elif "：" in part:
            k = part.split("：", 1)[0].strip()
        elif ":" in part:
            k = part.split(":", 1)[0].strip()
        else:
            k = part
        k = k.strip().strip("`\"'")
        if k and k not in ("无",):
            skipped.add(k)
    return skipped


class SystemLogValidationError(ValueError):
    """SYSTEM_LOG 方案A校验失败，应中止注入且不污染存档。"""
    pass


def validate_system_log_scheme_a(system_log):
    """
    方案A：校验常驻主规则强制 SYSTEM_LOG 模板。
    - 必要标题节存在
    - must_keys / query_keys 可解析且 query 非空
    - 最小三键 ⊆ must_keys ⊆ query_keys
    - 最小三键不得出现在 skip 豁免中
    成功返回 {"must_keys": set, "query_keys": set}
    失败 raise SystemLogValidationError
    """
    errors = []
    text = system_log if isinstance(system_log, str) else ""

    if not text.strip():
        raise SystemLogValidationError(
            "[SYSTEM_LOG] FAIL: system_log 为空（强制模板缺失）"
        )

    for h in _SYSLOG_REQUIRED_HEADERS:
        if h not in text:
            errors.append(f"缺节 {h}")

    must_keys = _parse_syslog_key_line(text, "must_keys")
    query_keys = _parse_syslog_key_line(text, "query_keys")

    if must_keys is None:
        errors.append("无法解析 must_keys: 行（【应查】）")
        must_keys = set()
    if query_keys is None:
        errors.append("无法解析 query_keys: 行（【实查】）")
        query_keys = set()

    if not query_keys:
        errors.append("query_keys 为空（禁止空实查）")

    missing_min_in_must = _SYSLOG_MIN_MUST_KEYS - must_keys
    if missing_min_in_must:
        errors.append(
            "must_keys 缺少最小三键: " + ", ".join(sorted(missing_min_in_must))
        )

    missing_in_query = must_keys - query_keys
    if missing_in_query:
        errors.append(
            "query_keys 未覆盖 must_keys: " + ", ".join(sorted(missing_in_query))
        )

    skipped = _parse_syslog_skip_keys(text)
    bad_skip = skipped & _SYSLOG_NO_SKIP_KEYS
    if bad_skip:
        errors.append(
            "禁止豁免红线 key: " + ", ".join(sorted(bad_skip))
        )

    # 仅校验明确、唯一的通过声明；语义是否正确仍需独立复核。
    for label in ("V1-A", "V1-B", "V1-C", "V1-D"):
        rows = re.findall(rf"(?m)^\s*{label}\s*[:：]\s*(.*)$", text)
        if len(rows) != 1 or not re.fullmatch(r"通过\s*[—–-]\s*\S.*", rows[0]):
            errors.append(f"【V1验收】{label}须唯一且为通过 — 具体依据")

    if errors:
        msg = "[SYSTEM_LOG] FAIL: " + " | ".join(errors)
        raise SystemLogValidationError(msg)

    print(
        f" [√] SYSTEM_LOG 方案A通过：must={len(must_keys)} query={len(query_keys)} "
        f"keys={', '.join(sorted(query_keys)[:12])}"
        + ("…" if len(query_keys) > 12 else "")
    )
    return {"must_keys": must_keys, "query_keys": query_keys}


def write_system_log(current_round, system_log):
    if not system_log: return
        
    log_dir = os.path.join(BASE_DIR, "日志")
        
    if not os.path.exists(log_dir):
        os.makedirs(log_dir)
        
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    log_filename = f"Round_{current_round}_推演日志_{timestamp}.txt"
    log_path = os.path.join(log_dir, log_filename)
    
    try:
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("=" * 50 + "\n")
            f.write(f"【深渊天平引擎 - 回合 {current_round} 推演快照】\n")
            f.write(f"生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write("=" * 50 + "\n\n")
            f.write(system_log)
        print(f" [√] 战术推演日志已隐秘写入绝对路径: {log_path}")
    except Exception as e:
        raise OSError(f"日志写入失败: {e}") from e


_SCENE_STAMP_RE = re.compile(
    r"^\s*\[([^\[\]]+)\]\s*(.*)$",
    re.DOTALL,
)


_SCENE_OUTFIT_RE = re.compile(r"^\s*[\[【]\s*(居家|外出)\s*[\]】]\s*(.*)$", re.DOTALL)


def _split_scene_outfit_marker(text: str):
    """拆出 header 前缀服饰标记：[居家]/[外出]，返回 (marker, clean_text)。"""
    raw = (text or "").strip()
    m = _SCENE_OUTFIT_RE.match(raw)
    if not m:
        return "", raw
    return m.group(1).strip(), (m.group(2) or "").strip()


def _looks_like_scene_stamp(stamp: str) -> bool:
    """判断方括号内容是否为场景时间戳（而非普通中括号备注）。"""
    if not stamp:
        return False
    _marker, s = _split_scene_outfit_marker(stamp)
    s = s.strip()
    if re.search(r"月|日|周|星期|\d{1,2}\s*[:：点时]", s):
        return True
    if re.search(r"楼|室|厅|房|宅|园|公寓|别墅|画室|书房|餐厅|玄关|卧室|客厅|厨房|浴室", s):
        return True
    if ("," in s or "，" in s) and len(s) <= 40:
        return True
    return False


def _parse_scene_title_from_stamp(stamp: str) -> str:
    """从场景戳提炼顶栏短标题：地点 · 时间。"""
    _marker, clean_stamp = _split_scene_outfit_marker(stamp)
    core = (clean_stamp or "").strip().strip("[]")
    parts = [p.strip() for p in re.split(r"[,，、|/]", core) if p.strip()]
    place = ""
    time_bit = ""
    for p in parts:
        if re.search(r"[楼房厅室宅园廊厨卧浴车]|主宅|公寓|别墅|书房|餐厅|玄关|花园|客厅|卧室|画室", p):
            place = p
        if re.search(r"\d{1,2}\s*[:：点时]\s*\d{0,2}|清晨|黎明|上午|中午|午后|傍晚|黄昏|深夜|午夜|凌晨|夜晚|早上|晚上", p):
            time_bit = p.replace("：", ":")
    if not place and len(parts) >= 3:
        place = parts[-2]
    if not place:
        place = "徐宅"
    if not time_bit:
        for p in parts:
            if re.search(r"周|星期", p):
                time_bit = p
                break
    return f"{place} · {time_bit}" if time_bit else f"{place} · 此刻"


def _normalize_story_headers(story_nodes):
    """
    场景戳规范化：
    1) 已有 type=header → 保留（text 仅保留戳本体，去掉外层[]亦可）
    2) 旧格式 narration「[日期,周几,地点,时间] 正文」→ 拆成 header + narration
    3) 返回 (nodes, scene_title)
    """
    processed = []
    scene_title = "徐宅 · 此刻"
    for node in story_nodes or []:
        ntype = node.get("type")
        text = node.get("text") or ""

        if ntype == "header":
            stamp = text.strip()
            marker, marker_body = _split_scene_outfit_marker(stamp)
            body_for_match = marker_body if marker else stamp
            m = _SCENE_STAMP_RE.match(body_for_match)
            if m and _looks_like_scene_stamp(m.group(1)):
                clean_stamp = m.group(1).strip()
            else:
                clean_stamp = body_for_match.strip("[]").strip()
            stamp = f"[{marker}] {clean_stamp}" if marker else clean_stamp
            processed.append({"type": "header", "text": stamp})
            scene_title = _parse_scene_title_from_stamp(clean_stamp)
            continue

        if ntype == "narration":
            marker, marker_body = _split_scene_outfit_marker(text)
            text_for_match = marker_body if marker else text
            m = _SCENE_STAMP_RE.match(text_for_match)
            if m and _looks_like_scene_stamp(m.group(1)):
                clean_stamp = m.group(1).strip()
                stamp = f"[{marker}] {clean_stamp}" if marker else clean_stamp
                body = (m.group(2) or "").strip()
                processed.append({"type": "header", "text": stamp})
                scene_title = _parse_scene_title_from_stamp(clean_stamp)
                if body:
                    # 保留原节点其它键（一般没有），正文独立成旁白
                    body_node = {k: v for k, v in node.items() if k != "text"}
                    body_node["type"] = "narration"
                    body_node["text"] = body
                    processed.append(body_node)
                continue

        processed.append(node)
    return processed, scene_title


# 【ENI 改造：JSON 生成器升级，支持注入选项】
def generate_data_json(current_round, story_nodes, options_text="", presence=None):
    # 先规范化 header，再挂选项，保证场景戳不被长句切分打散
    story_nodes, scene_title = _normalize_story_headers(list(story_nodes or []))

    if options_text:
        # 【ENI补丁】剥离模板注释行（# 开头），防止「[X. badge]」示例被前端 regex 当成选项渲染成幽灵卡
        _clean_options = "\n".join(
            ln for ln in str(options_text).splitlines()
            if not ln.strip().startswith("#")
        ).strip()
        options_node = {
            "type": "narration",
            "text": f"【系统推演：当前可选行动】\n{_clean_options}"
        }
        story_nodes.append(options_node)

    if presence is None:
        presence = parse_presence_from_memory()

    game_state = {
        "round": current_round,
        "sceneTitle": scene_title,
        "storyNodes": story_nodes,
        "presence": presence,
    }
    output_path = DATA_JSON_FILE
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(game_state, f, ensure_ascii=False, indent=2)
    print(f" [√] data.json 已生成（场景标题: {scene_title} · 含人物所在）")


def _normalize_deterministic_events(state, events, *, current_day=None, active_cast=None, insomnia_targets=None):
    """后端确定性派生跨回合规则（小憩限次/失眠不叠加/首次首杀/同质化免疫），防止跨新窗失忆或重复刷奖。"""
    norm = copy.deepcopy(events) if isinstance(events, dict) else {}
    for g in ('shame_events', 'depravity_events', 'ds_events', 'affection_events', 'vigilance_events'):
        norm.setdefault(g, {})
    norm.setdefault('host_events', [])
    mech = state.setdefault('mechanics', save_store.default_mechanics())
    notes = []

    tag_c1 = _event_tag('SHAME_01')
    tag_c2 = _event_tag('SHAME_02')
    tag_c3 = _event_tag('SHAME_03')
    tag_c4 = _event_tag('SHAME_04')
    tag_cp_reg = _event_tag('SHAME_06')
    tag_cp_first = _event_tag('SHAME_07')
    tag_imm2 = _event_tag('SHAME_15')
    tag_imm3 = _event_tag('SHAME_16')
    tag_first = _event_tag('SHAME_17')
    tag_dep_first = _event_tag('DEPRAVITY_03')
    tag_host_first = _event_tag('HOST_04')
    tag_aff_first = _event_tag('AFFECTION_04')
    tag_aff_rep = _event_tag('AFFECTION_05')
    tag_ds_labor = _event_tag('DS_09')
    tag_ds_nap = _event_tag('DS_12')

    insomnia_set = set(insomnia_targets or ())
    cast_set = set(active_cast) if active_cast is not None else None
    any_first_creampie = False
    any_repeat_creampie = False

    def _dedup(seq):
        return list(dict.fromkeys(seq))

    for char in save_store.HEROINES:
        firsts = set(mech['first_triggers'].get(char) or [])
        s_tags = list(norm['shame_events'].get(char) or [])
        d_tags = list(norm['depravity_events'].get(char) or [])
        a_tags = list(norm['affection_events'].get(char) or [])
        ds_tags = list(norm['ds_events'].get(char) or [])

        # 1. 小憩单日最多1次
        if current_day and tag_ds_nap in ds_tags:
            if int(mech['nap_last_day'].get(char, 0) or 0) == int(current_day):
                ds_tags = [t for t in ds_tags if t != tag_ds_nap]
                notes.append(f'{char}:同日小憩上限拦截')
            else:
                mech['nap_last_day'][char] = int(current_day)

        # 2. 失眠不可叠加（同一夜只扣一次消耗_日常劳作）
        if char in insomnia_set and tag_ds_labor in ds_tags:
            if mech['insomnia_applied'].get(char, False):
                ds_tags = [t for t in ds_tags if t != tag_ds_labor]
                notes.append(f'{char}:同夜失眠不叠加拦截')
            else:
                mech['insomnia_applied'][char] = True

        # 3. 内射首次核爆 vs 常规（严格 per-save 一次性；首次自动派生 SHAME_07 + DEPRAVITY_03 + HOST_04）
        has_cp = (tag_cp_reg in s_tags) or (tag_cp_first in s_tags) or (tag_dep_first in d_tags)
        if has_cp:
            if '内射' not in firsts:
                s_tags = [tag_cp_first if t == tag_cp_reg else t for t in s_tags]
                if tag_cp_first not in s_tags:
                    s_tags.append(tag_cp_first)
                if tag_dep_first not in d_tags:
                    d_tags.append(tag_dep_first)
                firsts.add('内射')
                any_first_creampie = True
                notes.append(f'{char}:首次内射自动派生内射_首次核爆(羞耻+堕落+宿主)')
            else:
                any_repeat_creampie = True
                if tag_cp_first in s_tags:
                    s_tags = [tag_cp_reg if t == tag_cp_first else t for t in s_tags]
                    notes.append(f'{char}:已触发过内射首次核爆，降级为内射_常规')
                if tag_dep_first in d_tags:
                    d_tags = [t for t in d_tags if t != tag_dep_first]

        # 4. 深度操控首次 vs 重复
        if tag_aff_first in a_tags or tag_aff_rep in a_tags:
            if '深度操控' not in firsts:
                a_tags = [tag_aff_first if t == tag_aff_rep else t for t in a_tags]
                firsts.add('深度操控')
            else:
                if tag_aff_first in a_tags:
                    a_tags = [tag_aff_rep if t == tag_aff_first else t for t in a_tags]
                    notes.append(f'{char}:深度操控已非首次，自动转为深度操控_重复')

        # 5. C烈度首次修饰 + 同质化免疫（回合2 ×0.5 / 回合3 ×0）完全由后端自动派生
        s_tags = [t for t in s_tags if t not in (tag_first, tag_imm2, tag_imm3)]
        c_hit_first = False
        for ctag, ckey in ((tag_c2, 'C_中度'), (tag_c3, 'C_深度'), (tag_c4, 'C_重度')):
            if ctag in s_tags and ckey not in firsts:
                firsts.add(ckey)
                c_hit_first = True
        if c_hit_first:
            s_tags.append(tag_first)

        primary_tier = ''
        for ctag, ckey in ((tag_c4, 'C_重度'), (tag_c3, 'C_深度'), (tag_c2, 'C_中度'), (tag_c1, 'C_轻度')):
            if ctag in s_tags:
                primary_tier = ckey
                break
        streak = mech['c_streak'].setdefault(char, {'tier': '', 'count': 0})
        if primary_tier:
            if streak.get('tier') == primary_tier:
                streak['count'] = int(streak.get('count', 0)) + 1
            else:
                streak['tier'] = primary_tier
                streak['count'] = 1
            if streak['count'] == 2:
                s_tags.append(tag_imm2)
                notes.append(f'{char}:{primary_tier}连续第2轮触发同质化递减×0.7')
            elif streak['count'] >= 3:
                s_tags.append(tag_imm3)
                notes.append(f'{char}:{primary_tier}连续第{streak["count"]}轮触发同质化递减×0.4(保底-1)')
        elif cast_set is None or char in cast_set:
            streak['tier'] = ''
            streak['count'] = 0

        mech['first_triggers'][char] = sorted(firsts)
        if s_tags:
            norm['shame_events'][char] = _dedup(s_tags)
        elif char in norm['shame_events']:
            del norm['shame_events'][char]
        if d_tags:
            norm['depravity_events'][char] = _dedup(d_tags)
        elif char in norm['depravity_events']:
            del norm['depravity_events'][char]
        if a_tags:
            norm['affection_events'][char] = _dedup(a_tags)
        elif char in norm['affection_events']:
            del norm['affection_events'][char]
        if ds_tags:
            norm['ds_events'][char] = _dedup(ds_tags)
        elif char in norm['ds_events']:
            del norm['ds_events'][char]

    if any_first_creampie and tag_host_first not in norm['host_events']:
        norm['host_events'].append(tag_host_first)
    elif any_repeat_creampie and not any_first_creampie and tag_host_first in norm['host_events']:
        norm['host_events'] = [t for t in norm['host_events'] if t != tag_host_first]
        notes.append('系统宿主:已非首次内射，拦截重复侵蚀_首次核爆')

    return norm, notes


# 【ENI 改造：终极执行函数，接管 log 与 options】
def _execute_injection_internal(current_round, story_nodes, memory_deltas, panel_changes,
                      npc_entries=None, item_entries=None,
                      system_log="", options_text="", micro_state_changes=None,
                      shame_events=None, depravity_events=None, ds_events=None,
                      affection_events=None, host_events=None, presence_changes=None,
                  counter_updates=None, vigilance_events=None, task_issue=None):
    if npc_entries is None: npc_entries = []
    if item_entries is None: item_entries = []
    if micro_state_changes is None: micro_state_changes = {}
    if shame_events is None: shame_events = {}
    if depravity_events is None: depravity_events = {}
    if ds_events is None: ds_events = {}
    if affection_events is None: affection_events = {}
    if host_events is None: host_events = []
    if presence_changes is None: presence_changes = {}
    if counter_updates is None: counter_updates = {}
    if vigilance_events is None: vigilance_events = {}

    print("=" * 70)
    print(f" [引擎] 开始执行全本地一键注入（回合 {current_round}）")
    print("=" * 70)

    # 方案A：SYSTEM_LOG 强制模板校验（失败则整单中止，由外层回滚）
    validate_system_log_scheme_a(system_log)

    # 致命拦截：检查回合数是否重复
    # 例外：L1 仅有序幕锚点【1】（prologue_active 或旧隐藏标记）时，允许正式第1回合覆盖写入
    if os.path.exists(MEMORY_FILE):
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            check_content = f.read()
        l1_start = check_content.find("▲ 第一层：")
        l2_start = check_content.find("▲ 第二层：")
        l1_text = check_content[l1_start:l2_start] if l1_start != -1 and l2_start != -1 else ""
        l1_real_items = re.findall(r"【\d+】[^\n]*", l1_text)
        l1_real_items = [item for item in l1_real_items if "xxxxxxxxx" not in item and "范例" not in item]
        hit = [item for item in l1_real_items if item.startswith(f"【{current_round}】")]
        if hit:
            prologue_mark = "【系统隐藏标记：以上为新游戏序幕锚点，剧情从此刻正式开始计算】"
            _, ly_chk, _ = save_store.load_bundle(BASE_DIR)
            is_prologue_only = (
                current_round == 1
                and len(l1_real_items) == 1
                and (bool(ly_chk.get("prologue_active")) or prologue_mark in l1_text)
            )
            if is_prologue_only:
                print(" ⚠️ [序幕覆盖] 检测到仅有序幕锚点【1】，允许正式第1回合覆盖写入。")
            else:
                print(f"\n 🛑 [致命拦截] 引擎检测到【第 {current_round} 回合】的存档已存在！")
                raise ValueError("当前回合已存在，禁止重复结算")

    write_system_log(current_round, system_log)

    # 语义化规则包：后台引擎自动物理计算与覆写（内存流水线：堕落 -> 羞耻 -> 好感 -> 欲望体力高潮 -> 宿主）
    with open(MEMORY_FILE, "r", encoding="utf-8") as f:
        _orig_mem_content = f.read()

    def _sync_pipeline_mem():
        if panel_changes:
            with open(MEMORY_FILE, "w", encoding="utf-8") as _wf:
                _wf.write(_simulate_panel(_orig_mem_content, panel_changes))

    _creampie_chars = set()
    if depravity_events:
        computed_dep = process_depravity_system(depravity_events, MEMORY_FILE)
        for char, new_val in computed_dep.items():
            panel_changes.setdefault(char, {})["堕落"] = new_val
        _sync_pipeline_mem()

    if shame_events:
        computed_pregnancy = process_pregnancy_rng(shame_events, MEMORY_FILE, ds_events=ds_events)
        for char, is_preg in computed_pregnancy.items():
            panel_changes.setdefault(char, {})["怀孕"] = is_preg
        # 补齐旧入口内射次数累加（与 apply_story_events 保持一致）
        creampie_tags = {_event_tag('SHAME_06'), _event_tag('SHAME_07')}
        for char, tags in shame_events.items():
            inc = sum(1 for t in (tags or []) if t in creampie_tags)
            if inc > 0:
                _creampie_chars.add(char)
                m_cnt = re.search(rf"\[{re.escape(char)}\].*?内射\s*(\d+)次", _orig_mem_content)
                cur_cnt = int(m_cnt.group(1)) if m_cnt else 0
                panel_changes.setdefault(char, {})["内射"] = cur_cnt + inc
        computed_shame = process_shame_system(shame_events, MEMORY_FILE)
        for char, new_val in computed_shame.items():
            panel_changes.setdefault(char, {})["羞耻"] = new_val
        _sync_pipeline_mem()

    if affection_events or shame_events:
        computed_aff = process_affection_system(
            affection_events, shame_events, MEMORY_FILE,
            ds_events=ds_events, depravity_events=depravity_events,
        )
        for char, new_val in computed_aff.items():
            panel_changes.setdefault(char, {})["好感"] = new_val
        _sync_pipeline_mem()

    if ds_events or shame_events:
        computed_ds = process_desire_stamina_system(
            ds_events, MEMORY_FILE, creampie_chars=_creampie_chars, shame_events=shame_events,
        )
        for char, stats in computed_ds.items():
            panel_changes.setdefault(char, {})["欲望"] = stats["欲望"]
            panel_changes[char]["体力"] = stats["体力"]
            panel_changes[char]["高潮"] = stats["高潮"]
        _sync_pipeline_mem()

    # 宿主核心引擎：三轨竞标结算 + 商城扣费 + 体力代偿 + 肾上腺素
    _has_shame_adrenaline = bool(
        shame_events and any(
            _event_tag('SHAME_07') in (tags or ())
            for tags in shame_events.values()
            if isinstance(tags, (list, tuple, set))
        )
    )
    if host_events or _has_shame_adrenaline:
        _sta_max_legacy = 100
        try:
            _st_leg, _, _ = save_store.load_bundle(BASE_DIR)
            _sta_max_legacy = save_store.compute_host_stamina_profile(_st_leg)['stamina_max']
        except Exception:
            pass
        host_result = process_host_system(host_events, shame_events, MEMORY_FILE, stamina_max=_sta_max_legacy)
        if host_result:
            panel_changes["系统宿主"] = host_result
            _sync_pipeline_mem()

    # 还原流水线前的 MEMORY_FILE 供 update_global_memory 推送真实「上回合历史快照」
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        f.write(_orig_mem_content)

    # 任务系统：判定完成 + 生成新任务（判定基准 = 本回合结算后的模拟面板，与面板显示一致；奖励独立叠加）
    sim_content = None
    if panel_changes:
        sim_content = _simulate_panel(_orig_mem_content, panel_changes)
    task_delta = process_task_system(task_issue, current_round, MEMORY_FILE, sim_content=sim_content)
    if task_delta:
        base = panel_changes.get("系统宿主")
        if not base:
            base = _read_host_panel(MEMORY_FILE) or {"积分": 0, "经验值": 0, "体力": 100, "商业嗅觉": 0}
        base["积分"] = base.get("积分", 0) + task_delta.get("积分", 0)
        base["经验值"] = base.get("经验值", 0) + task_delta.get("经验值", 0)
        panel_changes["系统宿主"] = base
        print(f" 📊 [任务系统] 宿主面板已并入任务奖励：积分+{task_delta.get('积分', 0)} 经验+{task_delta.get('经验值', 0)}")

    update_global_memory(current_round, memory_deltas, panel_changes)
    def _apply_internal_json(st_i):
        tick_state_buffs(st_i, shame_events=shame_events, present_actors=list(save_store.HEROINES), clear_prev_expired=True)
        if isinstance(micro_state_changes, dict):
            for ch_m, st_m in micro_state_changes.items():
                if ch_m in st_i.get('micro_states', {}) and isinstance(st_m, dict):
                    for mk, mv in st_m.items():
                        if mk in save_store.MICRO_STATES:
                            st_i['micro_states'][ch_m][mk] = bool(mv)
        if isinstance(counter_updates, dict):
            for ck, cv in counter_updates.items():
                if isinstance(ck, str) and ck:
                    st_i.setdefault('counters', {})[ck] = max(0, int(cv or 0))
    _sync_stage_json_state(MEMORY_FILE, _apply_internal_json)
    process_vigilance_system(vigilance_events, shame_events, MEMORY_FILE, ds_events=ds_events)
    if not presence_changes and isinstance(memory_deltas, dict):
        presence_changes = memory_deltas.get("presence") or memory_deltas.get("presence_changes") or {}
    update_presence(presence_changes if isinstance(presence_changes, dict) else {})
    update_item_catalog(current_round, item_entries)
    process_item_timers(MEMORY_FILE, ITEM_FILE, current_round)
    update_npc_roster(current_round, npc_entries)
    
    # 拆场景戳为 header；不再执行过时的 120 字硬切分（契约上限已为 4000 字）
    normalized_nodes, _scene_title = _normalize_story_headers(list(story_nodes or []))
    presence_snapshot = parse_presence_from_memory()
    generate_data_json(current_round, normalized_nodes, options_text, presence=presence_snapshot)

    print("=" * 70)
    print(" [完成] 本回合存档已全部更新，可以直接游玩！")
    print("=" * 70)


def apply_story_events(events, task_issue, memory_round, *, business_leverage=False,
                       current_day=None, active_cast=None, pre_event_content=None,
                       insomnia_targets=None, defer_task=False, privacy=None, body_acts=None,
                       action_category=None, effective_progress=False, host_skills=None,
                       action_index=None, climax_held_targets=None,
                       elapsed_hours=0, allow_natural_cooling=False,
                       physiology_map=None):
    """Settle accepted event tags with deterministic cross-window mechanics persistence (in-memory pipeline: depravity -> shame -> affection -> ds -> host)."""
    state, layers, _ = save_store.load_bundle(BASE_DIR)
    intl_now = state.get('intimate') or {}
    intimate_active_now = bool(intl_now.get('scene_active'))
    shame19_last_map = dict((state.get('mechanics') or {}).get('shame19_last_action') or {})
    shame19_used_out = {}
    eff_privacy = str(privacy or intl_now.get('privacy') or 'open_public')
    host_charm = int(((state.get('panels') or {}).get('系统宿主') or {}).get('魅力', 70) or 70)
    body_dev_now = intl_now.get('body_dev') if isinstance(intl_now.get('body_dev'), dict) else {}
    hp_now = intl_now.get('host_phys') if isinstance(intl_now.get('host_phys'), dict) else {}
    eff_host_skills = list(host_skills) if host_skills is not None else list((state.get('mechanics') or {}).get('host_skills') or [])
    host_desire_now = int(hp_now.get('desire', 0) or 0)
    host_vigor_now = int(hp_now.get('vigor', 100) if hp_now.get('vigor') is not None else 100)
    edging_streak_now = int(hp_now.get('edging_streak', 0) or 0)
    norm_events, mech_notes = _normalize_deterministic_events(
        state, events, current_day=current_day, active_cast=active_cast, insomnia_targets=insomnia_targets,
    )
    save_store.save_bundle(BASE_DIR, state, layers)

    with open(MEMORY_FILE, encoding='utf-8') as handle:
        content = handle.read()
    pre_baseline = pre_event_content if pre_event_content is not None else content
    panels = {}
    calc_notes = []
    leverage_meta = {'applied': False, 'targets': []}
    unlock_out = {}
    dep_caps_out = {}
    latent_out = {}
    masturbation_out = {}
    creampie_chars = set()

    def _flush_sim():
        nonlocal content
        content = _simulate_panel(content, panels)
        with open(MEMORY_FILE, 'w', encoding='utf-8') as _h:
            _h.write(content)

    # 0. 检查已到期的受孕潜伏期（跨入或超过确诊目标日自动转为可确诊/面板怀孕=True，并同步羞耻崩解与<=35封顶）
    existing_latent_map = dict((state.get('mechanics') or {}).get('pregnancy_latent_until') or {})
    if current_day is not None and int(current_day) > 0:
        for hname, lday in existing_latent_map.items():
            if int(lday or 0) > 0 and int(current_day) >= int(lday):
                if not state['panels'].get(hname, {}).get('怀孕'):
                    panels.setdefault(hname, {})['怀孕'] = 'True'
                    if _event_tag('SHAME_10') not in ((norm_events.get('shame_events') or {}).get(hname) or ()):
                        cur_shame = _read_attr_value(content, hname, '羞耻')
                        if cur_shame is not None:
                            panels.setdefault(hname, {})['羞耻'] = min(35, max(0, cur_shame - 30))
                latent_out[hname] = 0
        if panels:
            _flush_sim()

    if norm_events['depravity_events']:
        dep_updates = process_depravity_system(
            norm_events['depravity_events'], MEMORY_FILE,
            unlocked_caps=state['mechanics'].get('depravity_unlocked_caps'),
            caps_out=dep_caps_out,
        )
        for who, val in dep_updates.items():
            panels.setdefault(who, {})['堕落'] = val
            # 堕落抬升后即使本轮无羞耻事件，亦立即夹紧羞耻至最新堕落侵蚀上限
            cur_sh = _read_attr_value(content, who, '羞耻')
            pas_m = re.search(rf"\[{re.escape(who)}\].*?被动\s*Lv\.?(\d+)", content)
            preg_m = re.search(rf"\[{re.escape(who)}\].*?怀孕\s*(True|False)", content)
            cur_pas = int(pas_m.group(1)) if pas_m else 0
            is_preg = bool((preg_m and preg_m.group(1) == 'True') or panels.get(who, {}).get('怀孕') == 'True')
            erosion_c = 0.65 if cur_pas >= 4 else 0.6
            new_cap = min(35 if is_preg else 100, max(0, 100 - int(val * erosion_c)))
            if cur_sh is not None and cur_sh > new_cap:
                panels.setdefault(who, {})['羞耻'] = new_cap
        for who, dtags in norm_events['depravity_events'].items():
            if _event_tag('DEPRAVITY_10') in (dtags or ()):
                masturbation_out[who] = 2
        _flush_sim()

    shame = norm_events['shame_events']
    if shame:
        creampie_tags = {_event_tag('SHAME_06'), _event_tag('SHAME_07')}
        shame10_tag = _event_tag('SHAME_10')
        for who in list(shame.keys()):
            wtags = list(shame.get(who) or [])
            if shame10_tag in wtags:
                has_preg_basis = (
                    bool(state['panels'].get(who, {}).get('怀孕'))
                    or panels.get(who, {}).get('怀孕') == 'True'
                    or int(existing_latent_map.get(who, 0) or 0) > 0
                    or bool(creampie_tags & set(wtags))
                )
                if not has_preg_basis:
                    wtags = [t for t in wtags if t != shame10_tag]
                    if wtags:
                        shame[who] = wtags
                    else:
                        shame.pop(who, None)
        for who, val in process_pregnancy_rng(
            shame, MEMORY_FILE, ds_events=norm_events['ds_events'],
            current_day=current_day, latent_map=existing_latent_map, latent_out=latent_out,
            host_charm=host_charm, body_dev=body_dev_now, body_acts=body_acts,
            host_desire=host_desire_now, edging_streak=edging_streak_now, host_vigor=host_vigor_now,
        ).items():
            panels.setdefault(who, {})['怀孕'] = val
        for who, tags in shame.items():
            inc = sum(1 for t in (tags or []) if t in creampie_tags)
            if inc > 0:
                creampie_chars.add(who)
                m_cnt = re.search(rf"\[{re.escape(who)}\].*?内射\s*(\d+)次", content)
                cur_cnt = int(m_cnt.group(1)) if m_cnt else 0
                panels.setdefault(who, {})['内射'] = cur_cnt + inc
            if _event_tag('SHAME_20') in (tags or ()):
                masturbation_out[who] = 2
    player_loc_ev = str(((state.get('presence') or {}).get('徐志北') or {}).get('location') or '')
    sub_loc_ev = str(intl_now.get('sub_location') or '')
    heroine_cast = [c for c in (active_cast or ()) if c in save_store.HEROINES]
    actor_buffs_ev = ((state.get('buffs') or {}).get('actors') or {})
    aroma_targets, aura_sources = collect_passive_aura_map(
        state, active_cast=heroine_cast, location=player_loc_ev, sub_location=sub_loc_ev,
    )
    if aroma_targets:
        src_desc = '；'.join(
            f"{who}({'/'.join(aura_sources.get(who) or [f'L{lv}'])})"
            for who, lv in sorted(aroma_targets.items())
        )
        mech_notes.append(f"🕯️ 长期常驻光环生效（{player_loc_ev or '当前现场'}）：{src_desc}")

    ih_map_ev = ((state.get('intimate') or {}).get('inter_heroine') or {})
    inter_heroine_active = len(heroine_cast) >= 2 and any(
        int(ih_map_ev.get(f'{a}->{b}', 0) or 0) >= 2
        for a in heroine_cast for b in heroine_cast if a != b
    )
    stealth_flags_ev = collect_stealth_buff_flags(
        state, actor_buffs_map=actor_buffs_ev, active_cast=heroine_cast,
        location=player_loc_ev, sub_location=sub_loc_ev,
    )
    wardrobe_traits_ev = {
        h: collect_equipped_wardrobe_traits(state, h)
        for h in save_store.HEROINES
    }
    adr_map_ev = (intl_now.get('adrenaline_window') if isinstance(intl_now.get('adrenaline_window'), dict) else {})
    adrenaline_active_chars = {
        h for h in save_store.HEROINES
        if int((adr_map_ev.get(h) or {}).get('turns') or 0) > 0
    }
    tipsy_map_ev = (intl_now.get('tipsy_turns') if isinstance(intl_now.get('tipsy_turns'), dict) else {})
    tipsy_active_chars = {
        h for h in save_store.HEROINES
        if int(tipsy_map_ev.get(h, 0) or 0) > 0
    }
    domain_bonuses_ev = collect_domain_buff_bonuses(state, active_cast=heroine_cast)
    eff_phys_map = physiology_map if isinstance(physiology_map, dict) else (
        physiology_cycle_info(current_day) if current_day is not None and int(current_day or 0) > 0 else None
    )

    if shame:
        for who, val in process_shame_system(
            shame, MEMORY_FILE, privacy=eff_privacy, host_charm=host_charm, body_acts=body_acts,
            aroma_targets=aroma_targets, inter_heroine_active=inter_heroine_active,
            shame19_last_action=shame19_last_map, current_action=action_index,
            shame19_used_out=shame19_used_out, actor_buffs_map=actor_buffs_ev,
            wardrobe_traits_map=wardrobe_traits_ev,
            calc_notes_out=calc_notes,
        ).items():
            panels.setdefault(who, {})['羞耻'] = val
        _flush_sim()

    resentment_map = {
        h: int(((state.get('npc_mind') or {}).get(h) or {}).get('resentment', 0) or 0)
        for h in save_store.HEROINES
    }
    coy_chars = set()
    consensual_chars = set()
    if shame or norm_events['affection_events']:
        host_biz_aff = max(
            int(((state.get('panels') or {}).get('系统宿主') or {}).get('商业嗅觉', 0) or 0),
            int((panels.get('系统宿主') or {}).get('商业嗅觉', 0) or 0),
        )
        for who, val in process_affection_system(
            norm_events['affection_events'], shame, MEMORY_FILE,
            business_leverage=business_leverage, leverage_meta=leverage_meta,
            su_85_unlocked=bool(state['mechanics'].get('su_affection_85_unlocked')),
            unlock_out=unlock_out, host_charm=host_charm,
            resentment_map=resentment_map, privacy=eff_privacy,
            active_cast=active_cast, ds_events=norm_events['ds_events'],
            coy_out=coy_chars, aroma_targets=aroma_targets,
            intimate_active=intimate_active_now,
            host_biz=host_biz_aff, actor_buffs_map=actor_buffs_ev,
            stealth_blindspot_map=stealth_flags_ev['blindspot_levels'],
            adrenaline_chars=adrenaline_active_chars,
            tipsy_chars=tipsy_active_chars,
            control_map=(intl_now.get('control') if isinstance(intl_now.get('control'), dict) else None),
            depravity_events=norm_events['depravity_events'],
            consensual_out=consensual_chars,
            physiology_map=eff_phys_map,
            calc_notes_out=calc_notes,
        ).items():
            panels.setdefault(who, {})['好感'] = val
        _flush_sim()

    # 温暖日常好感完全交由副模型依剧情如实判标（已移除后端静默暗补 +1）
    auto_climax = set()
    acute_shame_ev = intl_now.get('acute_shame') if isinstance(intl_now.get('acute_shame'), dict) else {}
    afterglow_ev = intl_now.get('afterglow_window') if isinstance(intl_now.get('afterglow_window'), dict) else {}
    session_orgasms_ev = intl_now.get('session_orgasms') if isinstance(intl_now.get('session_orgasms'), dict) else {}
    wetness_ev = intl_now.get('wetness') if isinstance(intl_now.get('wetness'), dict) else {}
    if norm_events['ds_events'] or creampie_chars or heroine_cast or coy_chars or shame:
        for who, values in process_desire_stamina_system(
            norm_events['ds_events'], MEMORY_FILE, creampie_chars=creampie_chars,
            active_cast=heroine_cast, host_charm=host_charm, privacy=eff_privacy,
            climax_out=auto_climax, body_dev=body_dev_now, body_acts=body_acts,
            nap_bonus=0,
            host_desire=host_desire_now, host_vigor=host_vigor_now, edging_streak=edging_streak_now,
            coy_chars=coy_chars, shame_events=shame, aroma_targets=aroma_targets,
            intimate_active=intimate_active_now,
            climax_held_targets=climax_held_targets,
            actor_buffs_map=actor_buffs_ev,
            wardrobe_traits_map=wardrobe_traits_ev,
            adrenaline_chars=adrenaline_active_chars,
            elapsed_hours=elapsed_hours,
            allow_natural_cooling=allow_natural_cooling,
            action_category=action_category or 'A',
            acute_shame_map=acute_shame_ev,
            afterglow_map=afterglow_ev,
            session_orgasms_map=session_orgasms_ev,
            wetness_map=wetness_ev,
            physiology_map=eff_phys_map,
            calc_notes_out=calc_notes,
        ).items():
            panels.setdefault(who, {}).update({k: values[k] for k in ('欲望', '体力', '高潮')})
        climax_tag = _event_tag('DS_17')
        for who in auto_climax:
            dlist = norm_events['ds_events'].setdefault(who, [])
            if climax_tag not in dlist:
                dlist.append(climax_tag)
        for who, dstags in (norm_events['ds_events'] or {}).items():
            if _event_tag('DS_18') in (dstags or ()):
                masturbation_out[who] = 2
        _flush_sim()

    # 生理断电/虚脱温和照料回体：非越界 A 档且本轮无任何羞耻/消耗标签时，对体力<=25的在场女主温和回体+5（上限30）
    if action_category == 'A' and heroine_cast:
        drain_ds_tags = {
            _event_tag('DS_08'), _event_tag('DS_09'), _event_tag('DS_10'),
            _event_tag('DS_11'), _event_tag('DS_17'), _event_tag('DS_18'),
        }
        care_changed = False
        for who in heroine_cast:
            if shame.get(who):
                continue
            if set((norm_events.get('ds_events') or {}).get(who) or ()) & drain_ds_tags:
                continue
            cur_sta_val = _read_attr_value(content, who, '体力')
            if cur_sta_val is not None and cur_sta_val <= 25:
                next_sta = min(30, cur_sta_val + 5)
                if next_sta > cur_sta_val:
                    panels.setdefault(who, {})['体力'] = next_sta
                    care_changed = True
                    print(f" 🍵 [生理引擎] {who} 处于虚脱期(体力{cur_sta_val}≤25)，温和照料缓气回体 -> {next_sta}。")
        if care_changed:
            _flush_sim()

    # medical 域 Buff 持续护理回体（非消耗回合每轮自然 +3，加速走出断电/虚脱）
    if domain_bonuses_ev['medical_targets']:
        med_drain_tags = {
            _event_tag('DS_08'), _event_tag('DS_09'), _event_tag('DS_10'),
            _event_tag('DS_11'), _event_tag('DS_17'), _event_tag('DS_18'),
        }
        med_changed = False
        for who in sorted(domain_bonuses_ev['medical_targets']):
            if set((norm_events.get('ds_events') or {}).get(who) or ()) & med_drain_tags:
                continue
            cur_sta_m = _read_attr_value(content, who, '体力')
            if cur_sta_m is not None and cur_sta_m < 100:
                next_sta_m = min(100, cur_sta_m + 3)
                if next_sta_m > cur_sta_m:
                    panels.setdefault(who, {})['体力'] = next_sta_m
                    med_changed = True
                    _append_calc_note(calc_notes, 'medical', who, f'{who} 医疗/舒缓护理生效：体力持续回复 +{next_sta_m - cur_sta_m}', 'positive')
        if med_changed:
            _flush_sim()

    # 欲拒还迎（AFFECTION_12）自动联动轨道 1 初阶（侵蚀_认知撕裂），避免嘴硬心软试探回合白打
    if coy_chars:
        track1_tags = {
            _event_tag('HOST_01'), _event_tag('HOST_02'),
            _event_tag('HOST_03'), _event_tag('HOST_04'),
        }
        if not any(t in track1_tags for t in norm_events['host_events']):
            norm_events['host_events'].append(_event_tag('HOST_01'))

    has_non_host_event = bool(
        norm_events['depravity_events']
        or shame
        or norm_events['affection_events']
        or norm_events['ds_events']
        or norm_events.get('vigilance_events')
    )
    action_floor = (
        ACTION_ECONOMY_FLOOR.get(str(action_category or '').upper())
        if (effective_progress or has_non_host_event)
        else None
    )

    if norm_events['host_events'] or shame or action_floor:
        host_sta_max_now = save_store.compute_host_stamina_profile(state)['stamina_max']
        host = process_host_system(
            norm_events['host_events'], shame, MEMORY_FILE,
            action_floor=action_floor,
            host_skills=eff_host_skills,
            stamina_max=host_sta_max_now,
            proxy_buff_active=domain_bonuses_ev['proxy_host'],
            calc_notes_out=calc_notes,
        )
        if host:
            panels.setdefault('系统宿主', {}).update(host)
            _flush_sim()

    # 维护自慰痕迹自然递减与新增覆盖
    prev_mast = dict((state.get('mechanics') or {}).get('masturbation_trace') or {})
    new_mast = {}
    for hname in save_store.HEROINES:
        if hname in masturbation_out:
            new_mast[hname] = masturbation_out[hname]
        else:
            new_mast[hname] = max(0, int(prev_mast.get(hname, 0) or 0) - 1)
    mast_changed = (new_mast != prev_mast)

    if panels or unlock_out.get('su_affection_85_unlocked') or dep_caps_out or latent_out or mast_changed or shame19_used_out:
        st2, ly2, _ = save_store.load_bundle(BASE_DIR)
        for p_who, p_vals in panels.items():
            if p_who not in st2.get('panels', {}) or not isinstance(p_vals, dict):
                continue
            for p_k, p_v in p_vals.items():
                if p_k == '怀孕':
                    st2['panels'][p_who][p_k] = (p_v is True or str(p_v).strip() == 'True')
                elif p_k == '被动':
                    m_lv = re.search(r'(\d+)', str(p_v))
                    if m_lv:
                        st2['panels'][p_who][p_k] = int(m_lv.group(1))
                elif p_k in st2['panels'][p_who]:
                    st2['panels'][p_who][p_k] = int(p_v)
        if unlock_out.get('su_affection_85_unlocked'):
            st2['mechanics']['su_affection_85_unlocked'] = True
        if dep_caps_out:
            st2['mechanics'].setdefault('depravity_unlocked_caps', {}).update(dep_caps_out)
        if latent_out:
            st2['mechanics'].setdefault('pregnancy_latent_until', {}).update(latent_out)
        if mast_changed:
            st2['mechanics']['masturbation_trace'] = new_mast
        if shame19_used_out:
            st2['mechanics'].setdefault('shame19_last_action', {}).update(shame19_used_out)
        save_store.save_bundle(BASE_DIR, st2, ly2)
    if not defer_task:
        reward = process_task_system(
            task_issue, memory_round, MEMORY_FILE, sim_content=content, pre_event_content=pre_baseline,
        )
        if reward:
            st3, ly3, _ = save_store.load_bundle(BASE_DIR)
            for key, val in reward.items():
                st3['panels']['系统宿主'][key] = int(st3['panels']['系统宿主'].get(key, 0) or 0) + int(val)
            save_store.save_bundle(BASE_DIR, st3, ly3)
    return {
        'leverage_meta': leverage_meta,
        'normalized_events': norm_events,
        'mechanics_notes': mech_notes,
        'calc_notes': calc_notes,
        'auto_climax': sorted(auto_climax),
        'coy_chars': sorted(coy_chars),
        'consensual_chars': sorted(consensual_chars),
    }


def consume_story_recovery_item(item_id, recovery, memory_round, quantity=1):
    """Consume quantity held registered recovery items via save_store; append usage even for a remaining stack and replenish vigor."""
    state, layers, _ = save_store.load_bundle(BASE_DIR)
    active = state['items']['active']
    idx = next((i for i, it in enumerate(active) if it.get('id') == item_id), None)
    if idx is None:
        raise ValueError('恢复道具已不存在')
    item = active[idx]
    cur_qty = int(item.get('quantity', 0) or 0)
    use_qty = max(1, int(quantity or 1))
    if item.get('status') != '仓库中' or cur_qty < use_qty:
        raise ValueError('恢复道具库存不合法')
    cur_sta = int(state['panels']['系统宿主']['体力'])
    host_sta_max = save_store.compute_host_stamina_profile(state)['stamina_max']
    if recovery <= 0 or cur_sta + recovery > host_sta_max:
        raise ValueError('实际恢复量无效')
    vigor_gain = min(50, (15 if recovery <= 10 else 25) + max(0, use_qty - 1) * 10)
    usage = f'游戏回合{memory_round} - 使用{use_qty}份，宿主体力恢复{recovery}（亲密耐力+{vigor_gain}）'
    if cur_qty <= use_qty:
        done = copy.deepcopy(active.pop(idx))
        done['status'] = '已消耗'
        done['remaining_turns'] = None
        done['remaining'] = '无'
        done['usage_record'] = _merge_usage(done.get('usage_record'), usage)
        state['items']['history'].insert(0, done)
    else:
        item['quantity'] = cur_qty - use_qty
        item['usage_record'] = _merge_usage(item.get('usage_record'), usage)
    state['panels']['系统宿主']['体力'] = cur_sta + recovery
    hp = state.setdefault('intimate', save_store.default_intimate()).setdefault('host_phys', save_store.default_host_phys())
    hp['vigor'] = min(100, int(hp.get('vigor', 100) or 0) + vigor_gain)
    save_store.save_bundle(BASE_DIR, state, layers)


def _alloc_state_item_id(items_box):
    seq = int(items_box.get('next_seq', 1))
    existing_nums = [
        int(it['id'].split('-')[1])
        for bucket in (
            items_box.get('active', []),
            items_box.get('deployed', []),
            items_box.get('delivered', []),
            items_box.get('history', []),
        )
        for it in bucket
        if re.fullmatch(r'ITEM-\d+', str(it.get('id') or ''))
    ]
    seq = max(seq, (max(existing_nums) + 1) if existing_nums else 1)
    items_box['next_seq'] = seq + 1
    return f'ITEM-{seq:03d}'


def apply_interaction_operation(operation, *, clock_str=''):
    """Apply a prevalidated operation inside a RoundStore staging directory. Returns optional metadata dict."""
    code = operation['code']
    stamp = (clock_str.strip() + ' - ') if isinstance(clock_str, str) and clock_str.strip() else ''
    if code == 'batch_item_actions':
        results = []
        for sub_op in (operation.get('actions') or []):
            if isinstance(sub_op, dict) and sub_op.get('code') in ('transfer_item', 'use_item'):
                results.append(apply_interaction_operation(sub_op, clock_str=clock_str))
        return {'code': code, 'results': results}
    if code == 'move_player':
        dest = operation['destination']
        updates = {'徐志北': {'location': dest, 'reason': '玩家明确前往'}}
        comps = list(dict.fromkeys(
            str(c).strip() for c in (operation.get('companions') or ())
            if isinstance(c, str) and str(c).strip() and str(c).strip() != '徐志北'
        ))
        for comp in comps:
            updates[comp] = {'location': dest, 'reason': f'与徐志北同行至{dest}'}
        update_presence(updates)
        out = {'code': code, 'destination': dest}
        if comps:
            out['companions'] = comps
        return out
    if code == 'transfer_item':
        state, layers, _ = save_store.load_bundle(BASE_DIR)
        active = state['items']['active']
        idx = next((i for i, it in enumerate(active) if it.get('id') == operation['item_id']), None)
        if idx is None:
            raise ValueError('交付道具已不存在')
        item = active[idx]
        if item.get('giftable') is False:
            raise ValueError('该道具为个人消耗/不可转赠物品，不能交付给他人')
        cur_qty = max(1, int(item.get('quantity', 1)))
        req_qty = operation.get('quantity')
        give_qty = cur_qty if (req_qty is None or int(req_qty) >= cur_qty) else max(1, int(req_qty))
        place = state['presence']['徐志北']['location']
        if give_qty < cur_qty:
            item['quantity'] = cur_qty - give_qty
            item['usage_record'] = _merge_usage(item.get('usage_record'), f"{stamp}赠予{operation['recipient']}×{give_qty}")
            delivered = copy.deepcopy(item)
            delivered['id'] = _alloc_state_item_id(state['items'])
            delivered['quantity'] = give_qty
        else:
            delivered = copy.deepcopy(active.pop(idx))
        delivered['status'] = '已交付'
        delivered['target'] = operation['recipient']
        delivered['location'] = place
        delivered['remaining_turns'] = None
        delivered['remaining'] = '无'
        note_str = f"{stamp}已交付给{operation['recipient']}（×{give_qty}）" if req_qty is not None else f"{stamp}已整组交付给{operation['recipient']}"
        delivered['usage_record'] = _merge_usage(delivered.get('usage_record'), note_str)
        norm_deliv = save_store.normalize_item_dict(delivered)
        state['items']['delivered'].insert(0, norm_deliv)
        # 赠予可穿戴衣物同步登记至该女主 8 槽私人衣橱（并向下兼容保留 attire.gifted_items）
        rec_name = operation['recipient']
        wd_added = None
        wd_equipped = False
        wd_slot = ''
        wd_wear_deferred = ''
        if rec_name in save_store.HEROINES:
            wd_added = add_owned_wardrobe_item(
                state,
                rec_name,
                norm_deliv,
                current_round=int(state.get('current_round') or 0),
            )
            if wd_added or norm_deliv.get('category') == 'sensual' or re.search(r'丝袜|睡裙|内衣|情趣|吊带|蕾丝', str(norm_deliv.get('name', ''))):
                intl_blk = state.setdefault('intimate', save_store.default_intimate())
                att_map = intl_blk.setdefault('attire', {}).setdefault(rec_name, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
                glist = att_map.setdefault('gifted_items', [])
                if norm_deliv['name'] not in glist:
                    glist.append(norm_deliv['name'])
            if wd_added and bool(operation.get('wear_after')):
                cur_priv = str(((state.get('intimate') or {}).get('privacy')) or 'open_public')
                gate_w = evaluate_wardrobe_wear_gate(state, rec_name, wd_added, privacy=cur_priv, in_story=True)
                if gate_w.get('story_stance') in ('willing', 'flustered_comply'):
                    eq_r = equip_wardrobe_item(
                        state,
                        rec_name,
                        wd_added['id'],
                        record_just_equipped=True,
                        current_round=int(state.get('current_round') or 0),
                    )
                    wd_equipped = True
                    wd_slot = eq_r.get('slot') or ''
                else:
                    wd_wear_deferred = str(gate_w.get('story_reason') or '当前场合或防线暂不宜当场换穿，已收进她的私人衣橱')
        save_store.save_bundle(BASE_DIR, state, layers)
        return {
            'code': code,
            'item_id': operation['item_id'],
            'item_name': delivered['name'],
            'quantity': give_qty,
            'recipient': operation['recipient'],
            'wardrobe_added': bool(wd_added),
            'wardrobe_item_id': wd_added['id'] if wd_added else '',
            'wardrobe_equipped': wd_equipped,
            'wardrobe_slot': wd_slot,
            'wardrobe_wear_deferred': wd_wear_deferred,
        }
    if code == 'equip_wardrobe':
        state, layers, _ = save_store.load_bundle(BASE_DIR)
        rec_name = str(operation.get('recipient') or '').strip()
        wid = str(operation.get('item_id') or '').strip()
        if rec_name not in save_store.HEROINES:
            raise ValueError('请指定有效的女主穿戴对象')
        res = equip_wardrobe_item(
            state,
            rec_name,
            wid,
            record_just_equipped=True,
            current_round=int(state.get('current_round') or 0),
        )
        save_store.save_bundle(BASE_DIR, state, layers)
        return {
            'code': code,
            'recipient': rec_name,
            'item_id': res['item']['id'],
            'item_name': res['item']['name'],
            'slot': res['slot'],
            'occupies': res['occupies'],
            'replaced': res['replaced'],
        }
    if code == 'use_item':
        state, layers, _ = save_store.load_bundle(BASE_DIR)
        active = state['items']['active']
        idx = next((i for i, it in enumerate(active) if it.get('id') == operation['item_id']), None)
        if idx is None:
            raise ValueError('待使用道具已不存在')
        item = save_store.normalize_item_dict(active[idx])
        cur_qty = int(item.get('quantity', 0) or 0)
        if item.get('status') != '仓库中' or cur_qty < 1:
            raise ValueError('该道具当前不可使用')
        mode = item.get('usage_mode', 'gift')
        target = str(operation.get('target') or '').strip()
        if save_store.is_host_law_effect(item.get('system_effect', '')):
            target = '徐志北'
        target_label = target or '当前场景'
        is_consumable = (mode == 'consumable_target') or (mode == 'consumable_host') or ('消耗品' in str(item.get('type', '')) and mode != 'reusable_tool')
        req_qty = operation.get('quantity')
        use_qty = max(1, min(cur_qty, int(req_qty))) if (is_consumable and req_qty is not None) else 1
        usage_note = f"{stamp}对{target_label}使用{use_qty}份" if is_consumable else f"{stamp}在行动中使用（对象：{target_label}）"
        if is_consumable:
            if cur_qty <= use_qty:
                done = copy.deepcopy(active.pop(idx))
                done['status'] = '已消耗'
                done['target'] = target or done.get('target', '未使用')
                done['remaining_turns'] = None
                done['remaining'] = '无'
                done['usage_record'] = _merge_usage(done.get('usage_record'), usage_note)
                state['items']['history'].insert(0, save_store.normalize_item_dict(done))
            else:
                item['quantity'] = cur_qty - use_qty
                item['usage_record'] = _merge_usage(item.get('usage_record'), usage_note)
                active[idx] = item
        else:
            item['usage_record'] = _merge_usage(item.get('usage_record'), usage_note)
            active[idx] = item
        save_store.save_bundle(BASE_DIR, state, layers)
        return {
            'code': code,
            'item_id': item['id'],
            'item_name': item['name'],
            'usage_mode': mode,
            'target': target,
            'quantity': use_qty,
            'system_effect': item.get('system_effect', ''),
        }
    if code == 'deploy_item':
        state, layers, _ = save_store.load_bundle(BASE_DIR)
        active = state['items']['active']
        deployed = state['items'].setdefault('deployed', [])
        idx = next((i for i, it in enumerate(active) if it.get('id') == operation['item_id']), None)
        if idx is None:
            raise ValueError('待部署装置已不存在')
        item = save_store.normalize_item_dict(active[idx])
        if item.get('usage_mode') != 'deployable_device' and not str(item.get('system_effect', '')).startswith('deploy_device:'):
            raise ValueError('该道具不是可部署的场景装置')
        place = state['presence']['徐志北']['location']
        spot = str(operation.get('spot') or '隐蔽角落').strip() or '隐蔽角落'
        hidden = bool(operation.get('hidden', True))
        cur_qty = int(item.get('quantity', 1))
        if cur_qty > 1:
            item['quantity'] = cur_qty - 1
            item['usage_record'] = _merge_usage(item.get('usage_record'), f"{stamp}分出1台部署于{place}·{spot}")
            active[idx] = item
            dev = copy.deepcopy(item)
            dev['id'] = _alloc_state_item_id(state['items'])
            dev['quantity'] = 1
        else:
            dev = copy.deepcopy(active.pop(idx))
            dev['quantity'] = 1
        witnesses_here = [
            n for n, info in (state.get('presence') or {}).items()
            if n != '徐志北' and (info or {}).get('location') == place
        ]
        dev['status'] = '已部署'
        dev['location'] = place
        dev['spot'] = spot
        dev['hidden'] = hidden
        dev['installed_clock'] = clock_str.strip() if isinstance(clock_str, str) else ''
        dev_eff = str(dev.get('system_effect') or '').strip()
        is_camera_pro = (dev_eff == 'deploy_device:camera_pro' or '全息安防中控' in str(dev.get('name') or ''))
        host_biz_dev = int(((state.get('panels') or {}).get('系统宿主') or {}).get('商业嗅觉', 0) or 0)
        if hidden and witnesses_here:
            if is_camera_pro:
                dev['detected_risk'] = 2 if host_biz_dev >= 80 else (3 if host_biz_dev >= 60 else 4)
            else:
                dev['detected_risk'] = 6 if host_biz_dev >= 80 else (8 if host_biz_dev >= 60 else 12)
        else:
            dev['detected_risk'] = 0
        dev['usage_record'] = _merge_usage(dev.get('usage_record'), f"{stamp}{'暗中' if hidden else '公开'}部署于{place}·{spot}")
        deployed.insert(0, save_store.normalize_item_dict(dev))
        save_store.save_bundle(BASE_DIR, state, layers)
        return {'code': code, 'item_id': dev['id'], 'item_name': dev['name'], 'location': place, 'spot': spot, 'hidden': hidden, 'detected_risk': dev['detected_risk']}
    if code == 'retrieve_item':
        state, layers, _ = save_store.load_bundle(BASE_DIR)
        deployed = state['items'].setdefault('deployed', [])
        idx = next((i for i, it in enumerate(deployed) if it.get('id') == operation['item_id']), None)
        if idx is None:
            raise ValueError('已部署装置不存在或已被回收')
        dev = save_store.normalize_item_dict(deployed[idx])
        place = state['presence']['徐志北']['location']
        if dev.get('location') != place:
            raise ValueError(f"须身处装置所在地（{dev.get('location')}）才能拆除回收")
        rec = copy.deepcopy(deployed.pop(idx))
        old_spot = rec.get('spot') or '原位'
        rec['status'] = '仓库中'
        rec['location'] = '随身'
        rec['spot'] = ''
        rec['installed_clock'] = ''
        rec['detected_risk'] = 0
        rec['usage_record'] = _merge_usage(rec.get('usage_record'), f"{stamp}从{place}·{old_spot}拆除回收")
        state['items']['active'].append(save_store.normalize_item_dict(rec))
        save_store.save_bundle(BASE_DIR, state, layers)
        return {'code': code, 'item_id': rec['id'], 'item_name': rec['name'], 'location': place}
    if code == 'inspect_deployed':
        state, layers, _ = save_store.load_bundle(BASE_DIR)
        deployed = state['items'].setdefault('deployed', [])
        idx = next((i for i, it in enumerate(deployed) if it.get('id') == operation['item_id']), None)
        if idx is None:
            raise ValueError('要查看的已部署装置不存在')
        dev = save_store.normalize_item_dict(deployed[idx])
        dev_eff = str(dev.get('system_effect') or '').strip()
        is_aroma_dev = (dev_eff == 'deploy_device:aroma')
        is_camera_pro = (dev_eff == 'deploy_device:camera_pro' or '全息安防中控' in str(dev.get('name') or ''))
        if dev.get('hidden', True) and not is_aroma_dev:
            h_skills_op = set(((state.get('mechanics') or {}).get('host_skills') or []))
            host_biz_op = int(((state.get('panels') or {}).get('系统宿主') or {}).get('商业嗅觉', 0) or 0)
            if is_camera_pro:
                risk_step = 0 if ('stealth_cover' in h_skills_op or host_biz_op >= 80) else 1
            else:
                risk_step = 3 if 'stealth_cover' in h_skills_op else 5
                if host_biz_op >= 80:
                    risk_step = max(1, risk_step - 1)
            dev['detected_risk'] = min(100, int(dev.get('detected_risk') or 0) + risk_step)
        inspect_verb = '查验扩香状态' if is_aroma_dev else '远程回看'
        dev['usage_record'] = _merge_usage(dev.get('usage_record'), f"{stamp}{inspect_verb}({dev.get('location')}·{dev.get('spot') or '隐蔽处'})")
        deployed[idx] = dev
        save_store.save_bundle(BASE_DIR, state, layers)
        return {'code': code, 'item_id': dev['id'], 'item_name': dev['name'], 'location': dev.get('location', ''), 'spot': dev.get('spot', ''), 'detected_risk': dev['detected_risk']}
    if code == 'keepsake_action':
        state, layers, _ = save_store.load_bundle(BASE_DIR)
        intl = state.setdefault('intimate', save_store.default_intimate())
        ks_list = intl.setdefault('keepsakes', [])
        ks_id = str(operation.get('keepsake_id') or '').strip()
        act_type = str(operation.get('action_type') or '').strip()
        idx = next((i for i, it in enumerate(ks_list) if isinstance(it, dict) and it.get('id') == ks_id), None)
        if idx is None:
            raise ValueError('该私密珍藏物品不存在或已归还')
        if act_type not in save_store.KEEPSAKE_ACTIONS:
            raise ValueError('不支持的私密珍藏互动方式')
        ks = copy.deepcopy(ks_list[idx])
        hp = intl.setdefault('host_phys', save_store.default_host_phys())
        if act_type == 'return_secret':
            ks_list.pop(idx)
        else:
            ks['interactions'] = int(ks.get('interactions') or 0) + 1
            if act_type == 'sniff_play':
                hp['desire'] = min(100, int(hp.get('desire', 0) or 0) + 18)
            elif act_type == 'confront':
                ks['owner_aware'] = True
            elif act_type == 'use_intimate':
                ks['owner_aware'] = True
                if ks.get('condition') == 'faded':
                    ks['condition'] = 'stained_damp'
            ks_list[idx] = ks
        save_store.save_bundle(BASE_DIR, state, layers)
        return {
            'code': code,
            'keepsake_id': ks_id,
            'action_type': act_type,
            'owner': ks.get('owner', ''),
            'name': ks.get('name', ''),
            'owner_aware': bool(ks.get('owner_aware')),
        }
    raise ValueError('不支持的正式互动操作')


_WASH_OFF_TRACE_KINDS = frozenset({'潮红', '腿软潮红', '汗息', '衣领凌乱', '衣衫凌乱', '衣着凌乱', '发丝凌乱', '头发凌乱', '妆容微乱', '裙摆凌乱', '极敏余韵', '体液残留', '水痕', '湿润水痕', '香气混杂'})
_TIDY_TRACE_KINDS = frozenset({'衣领凌乱', '衣衫凌乱', '衣着凌乱', '发丝凌乱', '头发凌乱', '妆容微乱', '裙摆凌乱'})
_ATTIRE_TIDY_RE = re.compile(
    r'整理[^\n。！？]{0,8}(?:衣|领|裙|衫|服|袖|肩带|着装|衣襟|衣摆|发丝|头发)|'
    r'(?:拉平|拉好|拉齐|拉正|拉上|拉拢|抚平|理平|理好|理顺|拢好|遮好)[^\n。！？]{0,8}(?:衣|领|裙|衫|服|袖|肩带|衣襟|睡裙|浴袍|开衫|发丝|头发)|'
    r'(?:扣好|扣上|扣齐|系好|系上|拉上拉链)[^\n。！？]{0,8}(?:扣|纽扣|衬衫|腰带|衣带|丝带|衣领|裙)|'
    r'换(?:上|了|好|身|件|回)[^\n。！？]{0,10}(?:衣|裙|睡衣|睡裙|家居服|礼服|衬衫|干净|套)|'
    r'穿(?:好|回|上|齐|妥)[^\n。！？]{0,8}(?:衣|裙|裤|衫|服|内衣|睡衣|睡裙|外衣|外套)|'
    r'穿戴整齐|整理妥当|收拾妥当|衣冠整洁|把衣服穿好|把衣领理平|帮她(?:整理|换衣|穿好|扣好|拉好)'
)
_WASH_CLEAN_RE = re.compile(
    r'洗澡|沐浴|淋浴|冲洗|冲了个澡|洗了个澡|洗漱|擦净|擦干|擦拭干净|湿巾擦|热毛巾擦|擦去[^\n。！？]{0,6}(?:汗|湿|水|痕|液)|洗去[^\n。！？]{0,6}(?:汗|湿|味|黏)'
)
_NEW_UNDRESS_RE = re.compile(r'脱衣|脱掉|褪下|褪去|扒开|扯开|扯破|撕破|撕裂|剥光')
_TIPSY_TRIGGER_RE = re.compile(
    r'微醺|小酌|酒意|醉意|举杯|碰杯|饮酒|'
    r'(?:喝|饮|抿|酌|灌|倒|端起|浅尝|品尝)[^\n。！？，；]{0,6}(?:红酒|冰酒|香槟|威士忌|清酒|果酒|酒液|一口酒|半杯酒|一杯酒|两杯酒)'
)
_TIPSY_NEG_RE = re.compile(
    r'(?:不|没|拒绝|忌|戒|别|莫|不用|没碰|未碰)[^\n。！？，；]{0,4}(?:喝酒|饮酒|碰酒|沾酒|红酒|冰酒|香槟|威士忌)|'
    r'(?:撤下|拿走|收走|倒掉)[^\n。！？，；]{0,6}(?:红酒|冰酒|香槟|威士忌|酒杯|酒)|'
    r'酒精(?:棉|消毒|擦拭)'
)
_SOBER_UP_RE = re.compile(r'醒酒|解酒|浓茶|黑咖啡|冰水洗脸|冷水扑脸')


def _alloc_keepsake_id(intl):
    seq = int(intl.get('next_keepsake_seq', 1) or 1)
    existing = [
        int(it['id'].split('-')[1])
        for it in (intl.get('keepsakes') or [])
        if isinstance(it, dict) and re.fullmatch(r'KS-\d+', str(it.get('id') or ''))
    ]
    seq = max(seq, (max(existing) + 1) if existing else 1)
    intl['next_keepsake_seq'] = seq + 1
    return f'KS-{seq:03d}'


def advance_intimate_state(state, events, *, scene_state=None, active_cast=None, building_cast=None,
                           sleep_kind='none', location_changed=False, category='A', host_charm=None,
                           prose_text='', player_input='', clock_str='', location='', elapsed_hours=0,
                           operation=None, vigor_costs=None, body_acts=None,
                           charm_gained_this_turn=False,
                           physiology_map=None, director_category='',
                           prev_present_actors=None, calc_notes_out=None):
    """Deterministically advance save_state['intimate'] (privacy/stealth/attire/traces/inter_heroine/host_phys/body_dev/keepsakes/session beats & device risk)."""
    intl = state.setdefault('intimate', save_store.default_intimate())
    intl.setdefault('wardrobe', save_store.default_wardrobe())
    # 一次性初穿高光队列在完成当幕后清零（若本幕新穿戴，会在后续 apply_staged 中重新写入供下一幕消费）
    intl['just_equipped_wardrobe'] = []
    hp = intl.setdefault('host_phys', save_store.default_host_phys())
    bd = intl.setdefault('body_dev', save_store.default_body_dev())
    ks_list = intl.setdefault('keepsakes', [])
    for hname in save_store.HEROINES:
        bd.setdefault(hname, {z: 0 for z in save_store.BODY_ZONES})
        for z in save_store.BODY_ZONES:
            bd[hname].setdefault(z, 0)

    shame_ev = (events or {}).get('shame_events') or {}
    ds_ev = (events or {}).get('ds_events') or {}
    host_ev = (events or {}).get('host_events') or []
    eff_charm = int(host_charm if host_charm is not None else (((state.get('panels') or {}).get('系统宿主') or {}).get('魅力', 70) or 70))
    charm_info = charm_tier_info(eff_charm)
    was_scene_active = bool(intl.get('scene_active'))

    def _upsert_trace(hname, kind, desc, turns, visible=True):
        arr = intl.setdefault('traces', {}).setdefault(hname, [])
        for existing in arr:
            if existing.get('kind') == kind:
                existing['desc'] = desc[:80]
                existing['turns'] = max(int(existing.get('turns') or 0), int(turns))
                existing['visible'] = bool(visible)
                return
        arr.append({'kind': kind[:24], 'desc': desc[:80], 'turns': int(turns), 'visible': bool(visible)})
        intl['traces'][hname] = arr[-6:]

    # 1. 自然递减旧痕迹
    for hname in save_store.HEROINES:
        kept = []
        for tr in (intl.get('traces') or {}).get(hname) or []:
            rem = int(tr.get('turns') or 0) - 1
            if sleep_kind == 'overnight':
                if tr.get('kind') in _WASH_OFF_TRACE_KINDS:
                    rem = 0
                else:
                    rem = max(0, rem - 2)
            if rem > 0:
                kept.append({**tr, 'turns': rem})
        intl.setdefault('traces', {})[hname] = kept

    # 2. 跨地点或整夜睡眠重置场内亲密会话与隐私（先快照转场前同室人物供撤离空虚精确判定）
    prev_present_set = (
        set(prev_present_actors)
        if prev_present_actors is not None
        else set(intl.get('present_actors') or ())
    )
    if sleep_kind == 'overnight':
        intl['scene_active'] = False
        intl['session_beats'] = 0
        intl['session_orgasms'] = {h: 0 for h in save_store.HEROINES}
        intl['session_charm_gained'] = False
        intl['session_econ_climax_paid'] = False
        hp['session_releases'] = 0
        intl['noise_risk'] = 0
        intl['privacy'] = 'open_public'
        intl['sub_location'] = ''
        intl['present_actors'] = []
        for hname in save_store.HEROINES:
            att = intl.setdefault('attire', {}).setdefault(hname, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
            att['state'] = 'neat'
            wbox = _get_heroine_wardrobe_box(state, hname)
            for s in save_store.WARDROBE_SLOTS:
                wbox['slot_state'][s] = 'intact'
        for dev in (state.get('items', {}).get('deployed') or []):
            if isinstance(dev, dict) and int(dev.get('detected_risk') or 0) > 0:
                dev['detected_risk'] = max(0, int(dev['detected_risk']) - 3)
        for ks in ks_list:
            if isinstance(ks, dict) and ks.get('condition') == 'fresh_warm':
                ks['condition'] = 'faded'
    elif location_changed:
        intl['scene_active'] = False
        intl['session_beats'] = 0
        intl['session_orgasms'] = {h: 0 for h in save_store.HEROINES}
        intl['session_charm_gained'] = False
        intl['session_econ_climax_paid'] = False
        hp['session_releases'] = 0
        intl['noise_risk'] = 0
        intl['privacy'] = 'open_public'
        intl['sub_location'] = ''
        intl['present_actors'] = []
        keep_override = bool(_KEEP_WARDROBE_OVERRIDE_RE.search(str(player_input or '')))
        for hname in save_store.HEROINES:
            att = intl.setdefault('attire', {}).setdefault(hname, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
            if att.get('state') in ('disheveled', 'half_undressed', 'nude'):
                att['state'] = 'neat'
            wbox = _get_heroine_wardrobe_box(state, hname)
            for s in save_store.WARDROBE_SLOTS:
                if wbox['slot_state'].get(s) != 'torn':
                    wbox['slot_state'][s] = 'intact'
            if not keep_override:
                # 跨地换场防穿帮护栏：非私密外出时自动收起高尺度外显情趣装，保留贴身可遮掩内层
                for eq_entry in list(get_heroine_equipped_wardrobe_items(state, hname)):
                    w_item = eq_entry['item']
                    w_meta = w_item.get('wardrobe') if isinstance(w_item.get('wardrobe'), dict) else {}
                    b_lv = int(w_meta.get('boldness') or 1)
                    layer = str(w_meta.get('layer') or 'outer')
                    concealable = bool(w_meta.get('concealable', layer == 'under'))
                    public_ok = bool(w_meta.get('public_ok', False))
                    if b_lv >= 3 and not public_ok and layer != 'under' and not concealable:
                        unequip_wardrobe_slot(state, hname, eq_entry['slot'])
                        _append_calc_note(
                            calc_notes_out, 'wardrobe', hname,
                            f"{hname} 换场外出前已将外显装「{w_item['name']}」收起换回常服（贴身内层保留）",
                            'neutral',
                        )
            tr_arr = (intl.get('traces') or {}).get(hname) or []
            if tr_arr:
                intl['traces'][hname] = [t for t in tr_arr if str((t or {}).get('kind') or '') not in _TIDY_TRACE_KINDS]

    # 3. 依据本轮事件判定亲密进行态、宿主释放、肾上腺素与自动身体余韵痕迹
    intimate_shame_tags = {_event_tag('SHAME_02'), _event_tag('SHAME_03'), _event_tag('SHAME_04'), _event_tag('SHAME_06'), _event_tag('SHAME_07')}
    ds04_tag = _event_tag('DS_04')
    intimate_ds_core_tags = {_event_tag('DS_06'), _event_tag('DS_07'), _event_tag('DS_14'), _event_tag('DS_15'), _event_tag('DS_16'), _event_tag('DS_17')}
    intimate_ds_tags = intimate_ds_core_tags | {ds04_tag}
    climax_tag = _event_tag('DS_17')
    creampie_tags = {_event_tag('SHAME_06'), _event_tag('SHAME_07')}
    release_shame_tags = {_event_tag('SHAME_05'), _event_tag('SHAME_06'), _event_tag('SHAME_07')}
    charm_backlash_shame_tags = {_event_tag('SHAME_09'), _event_tag('SHAME_14')}
    charm_caught_vig_tags = {_event_tag('VIGILANCE_01'), _event_tag('VIGILANCE_02')}
    vig_ev = (events or {}).get('vigilance_events') or {}
    high_noise_shame = {_event_tag('SHAME_03'), _event_tag('SHAME_04')}
    sensory_ds_tags = {_event_tag('DS_01'), _event_tag('DS_02'), _event_tag('DS_03')}

    triggered_intimate = False
    ds04_hit = False
    has_heavy_sex = False
    has_deep_intimate = False
    has_mid_intimate = False
    climax_hit = False
    host_released = False
    shame_backlash_hit = False
    vig_caught_hit = any(
        bool(set(vtags or ()) & charm_caught_vig_tags)
        for vtags in vig_ev.values()
        if isinstance(vtags, list)
    )
    adrenaline_vigor = bool(_event_tag('HOST_03') in host_ev or _event_tag('HOST_04') in host_ev)
    max_shame_noise = 0
    max_desire_c_gain = 0
    sensory_hit = False
    heroine_c_intensity = {}
    for hname in save_store.HEROINES:
        stags = set(shame_ev.get(hname) or ())
        dtags = set(ds_ev.get(hname) or ())
        if (stags & intimate_shame_tags) or (dtags & intimate_ds_core_tags):
            triggered_intimate = True
        if ds04_tag in dtags:
            ds04_hit = True
        if stags & release_shame_tags:
            host_released = True
        if stags & charm_backlash_shame_tags:
            shame_backlash_hit = True
        if _event_tag('SHAME_07') in stags:
            adrenaline_vigor = True
        if (dtags & sensory_ds_tags) or (_event_tag('SHAME_20') in stags):
            sensory_hit = True
        if _event_tag('SHAME_04') in stags or (stags & creampie_tags):
            max_desire_c_gain = max(max_desire_c_gain, 22)
            heroine_c_intensity[hname] = 'heavy'
            has_heavy_sex = True
        elif _event_tag('SHAME_03') in stags:
            max_desire_c_gain = max(max_desire_c_gain, 16)
            heroine_c_intensity[hname] = 'deep'
            has_deep_intimate = True
        elif _event_tag('SHAME_02') in stags:
            max_desire_c_gain = max(max_desire_c_gain, 10)
            heroine_c_intensity[hname] = 'mid'
            has_mid_intimate = True
        elif _event_tag('SHAME_01') in stags:
            max_desire_c_gain = max(max_desire_c_gain, 5)
            heroine_c_intensity[hname] = 'light'
        elif ds04_tag in dtags:
            max_desire_c_gain = max(max_desire_c_gain, 5 if (was_scene_active or triggered_intimate) else 3)
            heroine_c_intensity[hname] = 'light'
        if stags & high_noise_shame:
            max_shame_noise = max(max_shame_noise, 20)
        elif _event_tag('SHAME_02') in stags:
            max_shame_noise = max(max_shame_noise, 10)
        if climax_tag in dtags:
            climax_hit = True
            intl.setdefault('session_orgasms', {})[hname] = int(intl.get('session_orgasms', {}).get(hname, 0) or 0) + 1
            _upsert_trace(hname, '极敏余韵', '绝顶后神经仍处于高敏酥麻状态，轻触易再失守', 3, visible=False)
            _upsert_trace(hname, '腿软潮红', '眼尾与锁骨尚留潮红，呼吸微促步履发软', 3, visible=True)
        if stags & creampie_tags:
            _upsert_trace(hname, '体液残留', '体内温热未散，起身走动时偶有湿滑失守感', 6, visible=False)

    # 4. 合并 Stage 2 校验后的 scene_state 增量
    ss = scene_state if isinstance(scene_state, dict) else {}
    if ss.get('host_release') is True:
        host_released = True
    if ss.get('privacy') in save_store.PRIVACY_LEVELS:
        intl['privacy'] = ss['privacy']
    if isinstance(ss.get('sub_location'), str) and ss['sub_location'].strip():
        intl['sub_location'] = ss['sub_location'].strip()[:48]
    if isinstance(ss.get('present_actors'), list):
        valid_pool = set(active_cast or ()) | set(building_cast or ())
        cleaned_pa = [a for a in ss['present_actors'] if isinstance(a, str) and (not valid_pool or a in valid_pool)]
        if cleaned_pa or not valid_pool:
            intl['present_actors'] = list(dict.fromkeys(cleaned_pa))
    neat_restored_heroines = set()
    washed_heroines = set()
    explicit_non_neat_heroines = set()
    if isinstance(ss.get('attire_updates'), dict):
        for hname, patch in ss['attire_updates'].items():
            if hname not in save_store.HEROINES or not isinstance(patch, dict):
                continue
            att = intl.setdefault('attire', {}).setdefault(hname, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
            if isinstance(patch.get('outfit'), str) and patch['outfit'].strip():
                att['outfit'] = patch['outfit'].strip()[:64]
            if patch.get('state') in save_store.ATTIRE_STATES:
                att['state'] = patch['state']
                if patch['state'] == 'neat':
                    neat_restored_heroines.add(hname)
                else:
                    explicit_non_neat_heroines.add(hname)
    if isinstance(ss.get('trace_clears'), dict):
        for hname, kinds in ss['trace_clears'].items():
            if hname not in save_store.HEROINES or not isinstance(kinds, list):
                continue
            clear_set = {str(k or '').strip() for k in kinds if str(k or '').strip()}
            if clear_set:
                arr = (intl.get('traces') or {}).get(hname) or []
                intl.setdefault('traces', {})[hname] = [
                    t for t in arr if str((t or {}).get('kind') or '').strip() not in clear_set
                ]
    # 4.2 确定性整理衣着 / 换衣 / 擦洗沐浴兜底（防止副模型漏填 attire_updates=neat 导致衣着凌乱与发丝/衣领痕迹卡死）
    tidy_probe = '\n'.join(part for part in (str(player_input or ''), str(prose_text or '')) if part)
    tidy_hit = bool(tidy_probe and _ATTIRE_TIDY_RE.search(tidy_probe))
    wash_hit = bool(tidy_probe and _WASH_CLEAN_RE.search(tidy_probe))
    fresh_undress = bool((has_deep_intimate or has_heavy_sex) and prose_text and _NEW_UNDRESS_RE.search(prose_text))
    if (tidy_hit or wash_hit or neat_restored_heroines) and sleep_kind != 'overnight':
        room_heroines = [h for h in (active_cast or intl.get('present_actors') or ()) if h in save_store.HEROINES]
        if not room_heroines:
            room_heroines = [h for h in (building_cast or ()) if h in save_store.HEROINES]
        named_in_tidy = [h for h in room_heroines if h in tidy_probe]
        target_pool = named_in_tidy if (len(room_heroines) > 1 and named_in_tidy) else room_heroines
        for hname in target_pool:
            att = intl.setdefault('attire', {}).setdefault(hname, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
            old_st = str(att.get('state') or 'neat')
            if wash_hit and hname not in explicit_non_neat_heroines and not fresh_undress:
                washed_heroines.add(hname)
                if old_st in ('wet', 'disheveled', 'half_undressed', 'nude'):
                    att['state'] = 'neat'
                    neat_restored_heroines.add(hname)
                    _append_calc_note(
                        calc_notes_out, 'attire', hname,
                        f"{hname} 洗漱/擦净恢复衣着：{save_store.ATTIRE_LABELS.get(old_st, old_st)} → 衣着整洁",
                        'positive',
                    )
            elif tidy_hit and hname not in explicit_non_neat_heroines and not fresh_undress:
                if old_st != 'neat':
                    att['state'] = 'neat'
                    neat_restored_heroines.add(hname)
                    _append_calc_note(
                        calc_notes_out, 'attire', hname,
                        f"{hname} 已整理/更换衣物：{save_store.ATTIRE_LABELS.get(old_st, old_st)} → 衣着整洁",
                        'positive',
                    )
                else:
                    neat_restored_heroines.add(hname)
        for hname in (neat_restored_heroines | washed_heroines):
            arr = (intl.get('traces') or {}).get(hname) or []
            if not arr:
                continue
            drop_kinds = _WASH_OFF_TRACE_KINDS if hname in washed_heroines else _TIDY_TRACE_KINDS
            removed_k = [str(t.get('kind') or '') for t in arr if str((t or {}).get('kind') or '') in drop_kinds]
            if removed_k:
                intl['traces'][hname] = [t for t in arr if str((t or {}).get('kind') or '') not in drop_kinds]
                _append_calc_note(
                    calc_notes_out, 'attire', hname,
                    f"{hname} 同步清除可整理痕迹：{'、'.join(dict.fromkeys(removed_k))}",
                    'info',
                )
    red_mark_acute_bonus = {}
    if isinstance(ss.get('trace_adds'), dict):
        for hname, items in ss['trace_adds'].items():
            if hname not in save_store.HEROINES or not isinstance(items, list):
                continue
            h_tr_prof = HEROINE_PHYS_PROFILE.get(hname) or {}
            extra_tr_turns = int(h_tr_prof.get('red_mark_extra_turns') or 0)
            extra_tr_ac = int(h_tr_prof.get('red_mark_acute_shame') or 0)
            for tr in items[:2]:
                if isinstance(tr, dict) and str(tr.get('kind') or '').strip():
                    tkind = str(tr['kind']).strip()
                    tdesc = str(tr.get('desc') or tkind).strip()
                    is_red_mark = bool(_RED_MARK_TRACE_RE.search(tkind) or _RED_MARK_TRACE_RE.search(tdesc))
                    base_tr_turns = max(1, min(12, int(tr.get('turns') or 4)))
                    final_tr_turns = min(12, base_tr_turns + (extra_tr_turns if is_red_mark else 0))
                    if is_red_mark and extra_tr_ac > 0:
                        red_mark_acute_bonus[hname] = max(red_mark_acute_bonus.get(hname, 0), extra_tr_ac)
                    _upsert_trace(
                        hname,
                        tkind,
                        tdesc,
                        final_tr_turns,
                        visible=bool(tr.get('visible', True)),
                    )
    if isinstance(ss.get('inter_heroine_deltas'), dict):
        ih = intl.setdefault('inter_heroine', {p: 0 for p in save_store.INTER_HEROINE_PAIRS})
        for pair, delta in ss['inter_heroine_deltas'].items():
            if pair in save_store.INTER_HEROINE_PAIRS and isinstance(delta, int):
                step = max(-1, min(1, delta))
                ih[pair] = max(0, min(3, int(ih.get(pair, 0) or 0) + step))

    # 4.5 身体开发度与招牌敏感带成长（轻中 +4 / 深重 +8，招牌 ×1.35 -> +5/+11，单轮至多结算 2 个重点部位）
    # 注意：女主部位开发与「主角生殖器受直接侍奉刺激」彻底解耦，避免主角单方面亲吻/揉胸/抚足导致早泄
    resolved_body_acts = body_acts if isinstance(body_acts, dict) else infer_body_acts_from_prose(
        prose_text, events, explicit_acts=ss.get('body_acts')
    )
    male_stim = detect_male_direct_stim(prose_text)
    male_service_hit = bool(male_stim.get('service'))
    dev_milestones = []
    dev_econ_milestones = []
    leveled_this_turn = []
    max_service_dev_lv = 0
    for hname, zones in resolved_body_acts.items():
        if hname not in save_store.HEROINES or not isinstance(zones, list):
            continue
        tier_hit = heroine_c_intensity.get(hname, 'light')
        base_gain = 8 if tier_hit in ('deep', 'heavy') else 4
        sig_zone = save_store.HEROINE_SIGNATURE_ZONES.get(hname)
        focus_zones = list(dict.fromkeys(z for z in zones if z in save_store.BODY_ZONES))[:MAX_BODY_ACTS_PER_TURN]
        h_wd_traits = collect_equipped_wardrobe_traits(state, hname)
        h_phys_bd = (physiology_map or {}).get(hname) if isinstance(physiology_map, dict) else None
        h_hormone_bd = str((h_phys_bd or {}).get('hormone_phase') or '') if isinstance(h_phys_bd, dict) else ''
        for z in focus_zones:
            old_val = int(bd[hname].get(z, 0) or 0)
            old_lv = body_dev_level(old_val)
            h_pas_str = str(((state.get('panels') or {}).get(hname) or {}).get('被动', '0'))
            h_pas_lv = int((re.search(r'(\d+)', h_pas_str) or [0, 0])[1])
            heel_mult = 1.15 if (z == 'foot' and bool({'high_heel', 'garter'} & h_wd_traits)) else 1.0
            luteal_chest_mult = 1.15 if (z == 'chest' and h_hormone_bd == '黄体敏倦期') else 1.0
            base_pre_mult = base_gain * (1.35 if z == sig_zone else 1.0) * (1.15 if h_pas_lv >= 3 else 1.0)
            gain = int(round(base_pre_mult * heel_mult * luteal_chest_mult))
            if (heel_mult > 1.0 or luteal_chest_mult > 1.0) and gain == int(round(base_pre_mult)):
                gain += 1
            new_val = min(100, old_val + gain)
            bd[hname][z] = new_val
            new_lv = body_dev_level(new_val)
            if new_lv > old_lv:
                z_label = save_store.BODY_ZONE_LABELS.get(z, z)
                leveled_this_turn.append({
                    'heroine': hname,
                    'zone': z,
                    'label': z_label,
                    'old_level': old_lv,
                    'new_level': new_lv,
                    'score': new_val,
                })
                for crossed_lv in range(old_lv + 1, new_lv + 1):
                    if crossed_lv in BODY_DEV_ECON_REWARDS:
                        dev_econ_milestones.append({'heroine': hname, 'zone': z, 'label': z_label, 'level': crossed_lv})
                if new_lv >= 2:
                    dev_milestones.append({'heroine': hname, 'zone': z, 'label': z_label, 'level': new_lv})
            if z in ('oral', 'hand', 'chest', 'foot'):
                max_service_dev_lv = max(max_service_dev_lv, new_lv)
    intl['just_leveled_body_dev'] = leveled_this_turn[:4]
    service_desire_bonus = min(6, 3 + max_service_dev_lv) if male_service_hit else 0

    # 4.6 私密贴身收藏登记与更新（keepsake_adds / keepsake_updates）
    keepsakes_added = []
    new_keepsakes_created = []
    if isinstance(ss.get('keepsake_adds'), list):
        for raw_ks in ss['keepsake_adds'][:3]:
            if not isinstance(raw_ks, dict):
                continue
            owner = str(raw_ks.get('owner') or '').strip()
            kname = str(raw_ks.get('name') or '').strip()[:32]
            if owner not in save_store.HEROINES or not kname:
                continue
            existing = next(
                (k for k in ks_list if isinstance(k, dict) and k.get('owner') == owner and k.get('name') == kname),
                None,
            )
            if existing is not None:
                if raw_ks.get('condition') in save_store.KEEPSAKE_CONDITIONS:
                    existing['condition'] = raw_ks['condition']
                m_raw = 'taken_intimate' if raw_ks.get('method') == 'kept_after' else raw_ks.get('method')
                if m_raw in save_store.KEEPSAKE_METHODS:
                    existing['method'] = m_raw
                if isinstance(raw_ks.get('desc'), str) and raw_ks['desc'].strip():
                    existing['desc'] = raw_ks['desc'].strip()[:80]
                if clock_str:
                    existing['clock'] = str(clock_str).strip()[:24]
                keepsakes_added.append(copy.deepcopy(existing))
            else:
                new_id = _alloc_keepsake_id(intl)
                merged = dict(raw_ks)
                merged['id'] = new_id
                if not merged.get('location') and location:
                    merged['location'] = str(location).strip()[:24]
                if not merged.get('clock') and clock_str:
                    merged['clock'] = str(clock_str).strip()[:24]
                norm_k = save_store.normalize_keepsake_dict(merged, fallback_id=new_id)
                if norm_k:
                    ks_list.insert(0, norm_k)
                    if len(ks_list) > 24:
                        del ks_list[24:]
                    keepsakes_added.append(copy.deepcopy(norm_k))
                    new_keepsakes_created.append(copy.deepcopy(norm_k))
    if isinstance(ss.get('keepsake_updates'), list):
        for upd in ss['keepsake_updates'][:4]:
            if not isinstance(upd, dict):
                continue
            kid = str(upd.get('id') or '').strip()
            target_k = next((k for k in ks_list if isinstance(k, dict) and k.get('id') == kid), None)
            if target_k is None:
                continue
            if 'owner_aware' in upd and type(upd['owner_aware']) is bool:
                target_k['owner_aware'] = upd['owner_aware']
            if upd.get('condition') in save_store.KEEPSAKE_CONDITIONS:
                target_k['condition'] = upd['condition']

    # 5. 更新亲密进行态与慢燃拍数（日常 A/B 档仅单独 DS_04 且无实质部位互动时不误拉入亲密场）
    if ds04_hit and (was_scene_active or str(category or '').upper() == 'C' or any(resolved_body_acts.values())):
        triggered_intimate = True
    if sleep_kind != 'overnight' and not location_changed:
        explicit_active = ss.get('intimate_active') if 'intimate_active' in ss and type(ss.get('intimate_active')) is bool else None
        if triggered_intimate or explicit_active is True:
            intl['scene_active'] = True
            intl['session_beats'] = int(intl.get('session_beats', 0) or 0) + 1
        elif explicit_active is False:
            intl['scene_active'] = False
            intl['session_beats'] = 0
            intl['session_orgasms'] = {h: 0 for h in save_store.HEROINES}
            intl['session_charm_gained'] = False
            intl['session_econ_climax_paid'] = False
            intl['noise_risk'] = max(0, int(intl.get('noise_risk', 0) or 0) - 25)
        elif intl.get('scene_active'):
            # 维持亲密中进行（如 A 档喘息/调情缓拍）
            intl['session_beats'] = int(intl.get('session_beats', 0) or 0) + 1

    # 5.5 宿主欲望（Desire）与亲密耐力（Vigor）双池推进、同频共振与魅力增减平衡
    cur_h_des = max(0, min(100, int(hp.get('desire', 0) or 0)))
    # 5.45 女主确定性生理湿润度（wetness 0-100，联动欲望/部位开发/生理周期/官能Buff/衣着浸湿/痕迹）
    wet_map = intl.setdefault('wetness', {h: 0 for h in save_store.HEROINES})
    phys_info = physiology_map if isinstance(physiology_map, dict) else {}
    panels_now = state.get('panels') if isinstance(state.get('panels'), dict) else {}
    buffs_all = ((state.get('buffs') or {}).get('actors') or {}) if isinstance(state.get('buffs'), dict) else {}
    attire_map = intl.setdefault('attire', {h: {'outfit': 'default', 'state': 'neat', 'gifted_items': []} for h in save_store.HEROINES})
    in_room_set = set(active_cast or intl.get('present_actors') or ())
    # 4.9 单源双向同步衣着与 8 槽 slot_state：保留鞋袜/眼罩/项圈除非明确摘脱
    prose_str = str(prose_text or '')
    tear_hit = bool(prose_str and _WARDROBE_TEAR_RE.search(prose_str))
    for hname in (in_room_set & set(save_store.HEROINES)):
        wbox = _get_heroine_wardrobe_box(state, hname)
        eq_map = wbox['equipped']
        st_map = wbox['slot_state']
        if hname in neat_restored_heroines:
            attire_map.setdefault(hname, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})['state'] = 'neat'
        save_store.sync_attire_and_wardrobe(
            state, hname, direction='from_attire', deep_or_heavy=bool(has_deep_intimate or has_heavy_sex),
        )
        # 显式摘脱鞋袜/眼罩/项圈才置 removed，默认保留以强化反差与穿戴光环
        if prose_str:
            for acc_s, acc_rx in _WARDROBE_STRIP_ACCESSORY_RES.items():
                if eq_map.get(acc_s) and acc_rx.search(prose_str):
                    st_map[acc_s] = 'removed'
            if tear_hit:
                for t_slot in ('legs', 'panties', 'bra', 'outer'):
                    tid = eq_map.get(t_slot)
                    if not tid:
                        continue
                    t_item = find_wardrobe_owned_item(state, hname, tid)
                    t_traits = ((t_item or {}).get('wardrobe') or {}).get('traits') or []
                    if 'fragile' in t_traits or 'sheer' in t_traits:
                        st_map[t_slot] = 'torn'
                        break
    acts_by_h = resolved_body_acts if isinstance(resolved_body_acts, dict) else (body_acts if isinstance(body_acts, dict) else {})
    climax_h_set = {h for h, tags in ds_ev.items() if climax_tag in (tags or ())}
    cur_loc_w = str(location or ((state.get('presence') or {}).get('徐志北') or {}).get('location') or '')
    cur_sub_w = str(intl.get('sub_location') or '')
    aura_levels_w, _ = collect_passive_aura_map(state, active_cast=list(in_room_set), location=cur_loc_w, sub_location=cur_sub_w)
    onstage_max_wet = 0
    for hname in save_store.HEROINES:
        cur_w = max(0, min(100, int(wet_map.get(hname, 0) or 0)))
        h_pan = panels_now.get(hname) if isinstance(panels_now.get(hname), dict) else {}
        h_des_now = max(0, min(100, int(h_pan.get('欲望', 0) or 0)))
        h_buffs = buffs_all.get(hname) or []
        has_fluid_lock = any(isinstance(b, dict) and '体液锁定' in str(b.get('name') or '') for b in h_buffs)
        in_room = hname in in_room_set
        sens_buff_lv = _sensual_buff_level(h_buffs, aroma_active=(aura_levels_w.get(hname, 0) if in_room else 0))
        if sleep_kind == 'overnight':
            cur_w = 20 if has_fluid_lock else 0
        else:
            h_acts = list(acts_by_h.get(hname) or [])
            h_ds_active = any(t in intimate_ds_core_tags for t in (ds_ev.get(hname) or ())) or (
                ds04_tag in (ds_ev.get(hname) or ()) and (intl.get('scene_active') or triggered_intimate or bool(h_acts))
            )
            h_core_dev = int((bd.get(hname) or {}).get('core', 0) or 0)
            p_raw = phys_info.get(hname)
            p_phase = str((p_raw.get('hormone_phase') or p_raw.get('phase')) if isinstance(p_raw, dict) else (p_raw or ''))
            fertile_mult = 1.30 if any(k in p_phase for k in ('危险', '排卵')) else 1.0
            wet_prof_mult = float((HEROINE_PHYS_PROFILE.get(hname) or {}).get('wetness_gain_mult') or 1.0)
            if hname in washed_heroines:
                cur_w = 20 if has_fluid_lock else 0
            elif in_room and (intl.get('scene_active') or triggered_intimate or h_acts or h_ds_active or sens_buff_lv >= 2):
                w_gain = 0
                if h_des_now >= 25:
                    w_gain += max(3, int((h_des_now - 20) * 0.22))
                if 'core' in h_acts:
                    w_gain += 18 + (6 if h_core_dev >= 50 else (3 if h_core_dev >= 20 else 0))
                elif h_acts:
                    w_gain += 8
                if sens_buff_lv >= 3:
                    w_gain += 12
                elif sens_buff_lv >= 2:
                    w_gain += 8
                elif sens_buff_lv >= 1:
                    w_gain += 5
                if hname in climax_h_set:
                    w_gain += 22
                pas_h_w = int((re.search(r'(\d+)', str(h_pan.get('被动', '0'))) or [0, 0])[1])
                w_gain = int(round(w_gain * fertile_mult * wet_prof_mult * (1.20 if pas_h_w >= 3 else 1.0)))
                if hname in neat_restored_heroines and not (has_deep_intimate or has_heavy_sex or hname in climax_h_set or 'core' in h_acts):
                    floor_w = 35 if has_fluid_lock else 0
                    cur_w = max(floor_w, min(64, cur_w - 25))
                else:
                    cur_w = min(100, cur_w + w_gain)
                    if has_fluid_lock:
                        cur_w = max(cur_w, 35)
                if cur_w >= 70 and hname not in neat_restored_heroines:
                    att_slot = attire_map.setdefault(hname, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
                    if att_slot.get('state') in ('neat', 'disheveled', ''):
                        att_slot['state'] = 'wet'
                if cur_w >= 75 and hname not in neat_restored_heroines:
                    _upsert_trace(hname, '湿润水痕', '贴身衣物与大腿内侧明显洇湿拉丝', 3, visible=False)
            elif not intl.get('scene_active') and not triggered_intimate and not h_acts and not h_ds_active:
                floor_w = 20 if has_fluid_lock else 0
                cur_w = max(floor_w, cur_w - (30 if hname in neat_restored_heroines else 15))
        wet_map[hname] = cur_w
        if hname in in_room_set and cur_w > onstage_max_wet:
            onstage_max_wet = cur_w

    # 5.5 主角三池分工（欲火 desire / 射精临界 climax / 耐力 vigor + 不应期 refractory）
    cur_h_vig = max(0, min(100, int(hp.get('vigor', 100) or 0)))
    cur_h_climax = max(0, min(100, int(hp.get('climax', 0) or 0)))
    cur_h_ref = max(0, min(2, int(hp.get('refractory', 0) or 0)))
    vc = vigor_costs if isinstance(vigor_costs, dict) else {'A': 2, 'B': 4, 'C': 7, 'release': 12}
    op_code = (operation or {}).get('code') if isinstance(operation, dict) else ''
    synced_climax = False
    if sleep_kind == 'overnight':
        hp['vigor'] = 100
        hp['desire'] = 25 if cur_h_des >= 70 else 0
        hp['climax'] = 0
        hp['refractory'] = 0
        hp['edging_streak'] = 0
        hp['session_releases'] = 0
    else:
        des_gain = max_desire_c_gain + (3 if sensory_hit else 0) + service_desire_bonus
        if keepsakes_added and any(k.get('method') == 'stolen' for k in keepsakes_added):
            des_gain += 10
        if des_gain > 0:
            cur_h_des = min(100, cur_h_des + des_gain)
        elif location_changed and not intl.get('scene_active'):
            cur_h_des = max(0, cur_h_des - 15)
        elif not intl.get('scene_active') and op_code != 'keepsake_action':
            if int(elapsed_hours or 0) >= 2:
                cur_h_des = max(0, cur_h_des - min(30, int(elapsed_hours) * 5))
            elif category == 'A':
                cur_h_des = max(0, cur_h_des - 6)

        # 仅针对主角下身的实质性刺激（核心性交/对方口手胸足直接侍奉）显著推进射精临界 climax；
        # 单方面亲吻或爱抚女主胸/足/锁骨高欲下仅微幅抬升且封顶 25/40，彻底根除「早泄男」体感。
        has_core_act = any('core' in (zs or ()) for zs in acts_by_h.values()) or bool(male_stim.get('core'))
        base_climax_gain = 0
        climax_cap = 100
        if has_heavy_sex:
            base_climax_gain = 14 + (2 if has_core_act else 0) + min(3, service_desire_bonus // 2)
        elif has_core_act:
            base_climax_gain = 12 + min(2, service_desire_bonus // 2)
        elif male_service_hit:
            base_climax_gain = min(12, 8 + min(4, service_desire_bonus))
        elif has_deep_intimate and intl.get('scene_active') and cur_h_des >= 60 and cur_h_climax < 40:
            base_climax_gain = 2
            climax_cap = 40
        elif has_mid_intimate and intl.get('scene_active') and cur_h_des >= 50 and cur_h_climax < 25:
            base_climax_gain = 1
            climax_cap = 25

        if base_climax_gain > 0:
            if has_heavy_sex or has_core_act:
                if onstage_max_wet >= 80:
                    base_climax_gain += 3
                elif onstage_max_wet >= 50:
                    base_climax_gain += 1
            des_mult = 0.90 + (cur_h_des / 400.0)
            ref_mult = 0.5 if cur_h_ref > 0 else 1.0
            delta_climax = max(1, int(round(base_climax_gain * des_mult * ref_mult)))
            cur_h_climax = min(climax_cap, cur_h_climax + delta_climax)
        elif (
            intl.get('scene_active')
            and str(category or '').upper() == 'A'
            and not has_heavy_sex
            and not has_deep_intimate
            and not has_core_act
            and not male_service_hit
        ):
            cur_h_climax = max(0, cur_h_climax - 12)
        elif not intl.get('scene_active'):
            cur_h_climax = max(0, cur_h_climax - 40)

        # 亲密进行态按档位温和消耗独立耐力（与日间体力彻底解耦；宿主续航法则 L2+ 消耗减半；mental 心神专注再减 1 保底 1）
        host_law_prof = save_store.compute_host_stamina_profile(state)
        endure_lv_now = int(host_law_prof.get('endure_level', 0) or 0)
        dom_bonuses_int = collect_domain_buff_bonuses(state, active_cast=list(in_room_set))
        if intl.get('scene_active') or was_scene_active or triggered_intimate:
            tier_v_drain = int(vc.get(str(category or 'A'), 2) or 2)
            if endure_lv_now >= 2 and tier_v_drain > 1:
                tier_v_drain = max(1, (tier_v_drain + 1) // 2)
            if dom_bonuses_int['mental_host'] and tier_v_drain > 1:
                tier_v_drain = max(1, tier_v_drain - 1)
            cur_h_vig = max(0, cur_h_vig - tier_v_drain)
        elif int(elapsed_hours or 0) > 0:
            h_skills_int = set(((state.get('mechanics') or {}).get('host_skills') or []))
            vig_rec_rate = 12 if 'vitality_pacing' in h_skills_int else 8
            if endure_lv_now >= 3:
                vig_rec_rate += 4
            cur_h_vig = min(100, cur_h_vig + int(elapsed_hours) * vig_rec_rate)

        if adrenaline_vigor:
            cur_h_vig = min(100, cur_h_vig + 25)

        if host_released:
            any_lv4_present = any(
                int((re.search(r'(\d+)', str((panels_now.get(hn) or {}).get('被动', '0'))) or [0, 0])[1]) >= 4
                for hn in in_room_set if hn in save_store.HEROINES
            )
            sync_climax_floor = 65 if any_lv4_present else 75
            if (cur_h_climax >= sync_climax_floor or cur_h_des >= 85) and climax_hit:
                synced_climax = True
            prev_rel = int(hp.get('release_count', 0) or 0)
            prev_session_rel = int(hp.get('session_releases', 0) or 0)
            h_skills_rel = set(((state.get('mechanics') or {}).get('host_skills') or []))
            has_vp_rel = 'vitality_pacing' in h_skills_rel
            rel_cost = int(charm_info.get('release_vigor_cost', vc.get('release', 12)))
            if has_vp_rel:
                rel_cost = max(4, rel_cost - 2)
            if intl.get('scene_active') and prev_session_rel >= 1 and not has_vp_rel:
                rel_cost += 3
            cur_h_vig = max(0, cur_h_vig - rel_cost)
            cur_h_des = 20 if intl.get('scene_active') else 10
            cur_h_climax = 0
            raw_ref = 2 if (intl.get('scene_active') and prev_session_rel >= 1) else 1
            cur_h_ref = 1 if has_vp_rel else raw_ref
            hp['release_count'] = prev_rel + 1
            hp['session_releases'] = prev_session_rel + 1 if intl.get('scene_active') else 0
            hp['edging_streak'] = 0
        else:
            if not intl.get('scene_active'):
                hp['session_releases'] = 0
            if cur_h_ref > 0:
                cur_h_ref = max(0, cur_h_ref - 1)
            # 严格分工：仅射精临界 climax>=80 驱动连蓄控场 edging_streak，常态 desire 不再重复触发
            if cur_h_climax >= 80:
                next_edge = min(20, int(hp.get('edging_streak', 0) or 0) + 1)
                hp['edging_streak'] = next_edge
                if cur_h_climax >= 100:
                    cur_h_vig = max(0, cur_h_vig - 4)
                elif next_edge >= 3:
                    cur_h_vig = max(0, cur_h_vig - 2)
            else:
                hp['edging_streak'] = 0

        hp['desire'] = max(0, min(100, cur_h_des))
        hp['climax'] = max(0, min(100, cur_h_climax))
        hp['refractory'] = max(0, min(2, cur_h_ref))
        hp['vigor'] = max(0, min(100, cur_h_vig))

    # 5.6 魅力增减平衡结算：
    # - 增长防刷：部位首破 Lv.2/3（不可重复里程碑）或 同频共振绝顶（每场亲密会话限 1 次），与 HOST_16 合并单轮严格 <= +1，上限 100；
    # - 合理消减（保底 60、单轮封顶 -2）：被徐承邺当场目击/实锤(-2)、女主严重耻感反弹/苏醒反噬(-1)、力竭累倒(-1)、
    #   或对高羞耻低堕落女主过早亮出偷藏贴身物遭反感(-1)。
    charm_milestone_gain = 0
    already_gained_charm = bool(charm_gained_this_turn or (_event_tag('HOST_16') in host_ev))
    sync_charm_eligible = bool(synced_climax and not intl.get('session_charm_gained'))
    if (dev_milestones or sync_charm_eligible) and eff_charm < 100 and not already_gained_charm:
        charm_milestone_gain = 1
        if sync_charm_eligible:
            intl['session_charm_gained'] = True

    charm_penalty = 0
    charm_penalty_reasons = []
    if vig_caught_hit:
        charm_penalty += 2
        charm_penalty_reasons.append('目击实锤失态')
    if shame_backlash_hit:
        charm_penalty += 1
        charm_penalty_reasons.append('防线反噬失控')
    if sleep_kind == 'collapse':
        charm_penalty += 1
        charm_penalty_reasons.append('体能透支累倒')
    if op_code == 'keepsake_action' and (operation or {}).get('action_type') == 'confront':
        ks_id = str((operation or {}).get('keepsake_id') or '').strip()
        ks_obj = next((k for k in ks_list if isinstance(k, dict) and k.get('id') == ks_id), None)
        owner = (ks_obj or {}).get('owner', '')
        owner_p = (state.get('panels') or {}).get(owner) or {}
        if owner in save_store.HEROINES and int(owner_p.get('羞耻', 100) or 0) >= 75 and int(owner_p.get('堕落', 0) or 0) < 15:
            charm_penalty += 1
            charm_penalty_reasons.append('过早亮出私藏遭反感')
    charm_penalty = min(2, charm_penalty)

    host_panel = state.setdefault('panels', {}).setdefault('系统宿主', {})
    cur_charm_panel = int(host_panel.get('魅力', eff_charm) or eff_charm)
    net_charm_delta = charm_milestone_gain - charm_penalty
    if net_charm_delta > 0:
        host_panel['魅力'] = min(100, cur_charm_panel + net_charm_delta)
    elif net_charm_delta < 0:
        floor_c = min(cur_charm_panel, 60)
        host_panel['魅力'] = max(floor_c, cur_charm_panel + net_charm_delta)

    # 5.7 高光互动里程碑经济红利（部位首破 Lv.1/2/3、同频绝顶每场限1次、全新贴身珍藏单轮限1件）
    econ_pts_bonus = 0
    econ_exp_bonus = 0
    economy_notes = []
    for dm in dev_econ_milestones:
        rew = BODY_DEV_ECON_REWARDS.get(int(dm.get('level') or 0))
        if rew:
            p_add, e_add = rew
            econ_pts_bonus += p_add
            econ_exp_bonus += e_add
            economy_notes.append(
                f"{dm['heroine']} {dm['label']}首破 Lv.{dm['level']}（积分+{p_add}、经验+{e_add}）"
            )
    if synced_climax and not intl.get('session_econ_climax_paid'):
        intl['session_econ_climax_paid'] = True
        p_add, e_add = SYNCED_CLIMAX_ECON_REWARD
        econ_pts_bonus += p_add
        econ_exp_bonus += e_add
        economy_notes.append(f"达成同频绝顶（积分+{p_add}、经验+{e_add}）")
    if new_keepsakes_created:
        ks0 = new_keepsakes_created[0]
        p_add, e_add = KEEPSAKE_NEW_ECON_REWARD
        econ_pts_bonus += p_add
        econ_exp_bonus += e_add
        owner_p = f"{ks0.get('owner', '')} · " if ks0.get('owner') else ''
        economy_notes.append(f"首次珍藏 {owner_p}「{ks0.get('name', '')}」（积分+{p_add}、经验+{e_add}）")
    if econ_pts_bonus > 0 or econ_exp_bonus > 0:
        host_panel['积分'] = int(host_panel.get('积分', 0) or 0) + econ_pts_bonus
        host_panel['经验值'] = int(host_panel.get('经验值', 0) or 0) + econ_exp_bonus

    # 6. 隔墙/同席潜行声响暴露风险与同栋楼女主疑心联动
    stealth_alert = False
    stealth_flags_noise = collect_stealth_buff_flags(
        state, active_cast=active_cast, location=cur_loc_w, sub_location=cur_sub_w,
    )
    if intl.get('privacy') in ('thin_wall', 'under_cover'):
        noise_add = (35 if climax_hit else 0) + max_shame_noise
        if noise_add > 0 and stealth_flags_noise['zone_silence']:
            sil_names = '、'.join(stealth_flags_noise['zone_silence_names'][:2]) or '静默结界'
            noise_add = min(8, int(round(noise_add * 0.15))) if climax_hit else 0
            _append_calc_note(calc_notes_out, 'stealth', '', f'{sil_names}生效：隔墙/偷欢声响暴露已压制', 'positive')
        elif noise_add > 0 and 'stealth_cover' in set(((state.get('mechanics') or {}).get('host_skills') or [])):
            noise_add = max(1, int(round(noise_add * 0.75)))
        if noise_add > 0:
            intl['noise_risk'] = min(100, int(intl.get('noise_risk', 0) or 0) + noise_add)
        else:
            intl['noise_risk'] = max(0, int(intl.get('noise_risk', 0) or 0) - 10)
        present_set = set(intl.get('present_actors') or (active_cast or ()))
        offroom_heroines = [h for h in (building_cast or ()) if h in save_store.HEROINES and h not in present_set]
        inroom_heroines = [h for h in present_set if h in save_store.HEROINES]
        ih = intl.setdefault('inter_heroine', {p: 0 for p in save_store.INTER_HEROINE_PAIRS})
        has_ih_lv2 = any(
            int(ih.get(f'{a}->{b}', 0) or 0) >= 2
            for a in (offroom_heroines + inroom_heroines)
            for b in inroom_heroines
            if a != b
        )
        noise_threshold = 50 if has_ih_lv2 else 60
        if intl['noise_risk'] >= noise_threshold:
            stealth_alert = True
            for listener in offroom_heroines:
                for target in inroom_heroines:
                    pair = f'{listener}->{target}'
                    if pair in ih and ih[pair] < 2:
                        ih[pair] = min(2, ih[pair] + 1)
    else:
        intl['noise_risk'] = max(0, int(intl.get('noise_risk', 0) or 0) - 15)

    high_risk_devices = [
        {'id': d.get('id'), 'name': d.get('name'), 'location': d.get('location'), 'spot': d.get('spot'), 'detected_risk': int(d.get('detected_risk') or 0)}
        for d in (state.get('items', {}).get('deployed') or [])
        if isinstance(d, dict) and int(d.get('detected_risk') or 0) >= 60
    ]

    # 7. 禁忌激发转移（adrenaline_window, 2轮）与事后公开体面面具（public_mask, 3轮）
    adr_map = intl.setdefault('adrenaline_window', {h: {'turns': 0, 'source': ''} for h in save_store.HEROINES})
    pm_map = intl.setdefault('public_mask', {h: {'turns': 0, 'reason': ''} for h in save_store.HEROINES})
    adr_active_before = {
        h for h in save_store.HEROINES
        if int((adr_map.get(h) or {}).get('turns') or 0) > 0
    }
    for hname in save_store.HEROINES:
        ae = adr_map.setdefault(hname, {'turns': 0, 'source': ''})
        if sleep_kind == 'overnight':
            ae['turns'] = 0
            ae['source'] = ''
        elif int(ae.get('turns') or 0) > 0:
            ae['turns'] = max(0, int(ae['turns']) - 1)
            if ae['turns'] == 0:
                ae['source'] = ''
        pe = pm_map.setdefault(hname, {'turns': 0, 'reason': ''})
        if int(pe.get('turns') or 0) > 0:
            pe['turns'] = max(0, int(pe['turns']) - 1)
            if pe['turns'] == 0:
                pe['reason'] = ''

    # 温和安抚/共谋在激发转移窗口内额外消解真实裂痕 -3
    if str(category or 'A').upper() in ('A', 'B') and adr_active_before:
        mind_all = state.setdefault('npc_mind', save_store.default_npc_mind())
        for hname in (in_room_set & adr_active_before):
            if shame_ev.get(hname):
                continue
            ms = mind_all.get(hname)
            if isinstance(ms, dict) and int(ms.get('resentment') or 0) > 0:
                old_r = int(ms['resentment'])
                ms['resentment'] = max(0, old_r - 3)
                _append_calc_note(calc_notes_out, 'mind', hname, f'{hname} 激发转移期温和安抚：暗盒裂痕额外缓和 -3', 'positive')

    # 触发源挂载激发转移（商战交锋 / 查岗擦肩 / 突发香艳意外 / 潜行高压）
    biz_host_tags = {_event_tag('HOST_09'), _event_tag('HOST_10'), _event_tag('HOST_11')}
    vig_close_tags = {_event_tag('VIGILANCE_03'), _event_tag('VIGILANCE_04')}
    has_biz_clash = any(t in biz_host_tags for t in host_ev)
    has_vig_close = (
        any(_event_tag('SHAME_08') in (shame_ev.get(h) or ()) for h in save_store.HEROINES)
        or (not vig_caught_hit and any(bool(set(vtags or ()) & vig_close_tags) for vtags in vig_ev.values() if isinstance(vtags, list)))
    )
    has_erotic_dir = str(director_category or '').strip() in ('erotic_accident', 'high_tension')
    has_stealth_thrill = (
        intl.get('privacy') in ('thin_wall', 'under_cover')
        and (int(intl.get('noise_risk', 0) or 0) >= 35 or stealth_alert)
    )
    adr_source = ''
    if has_vig_close:
        adr_source = 'vigilance_close_call'
    elif has_biz_clash:
        adr_source = 'biz_clash'
    elif has_erotic_dir:
        adr_source = 'erotic_accident'
    elif has_stealth_thrill:
        adr_source = 'stealth_thrill'

    adrenaline_mounted = []
    if adr_source and sleep_kind != 'overnight':
        for hname in (in_room_set & set(save_store.HEROINES)):
            adr_map[hname] = {'turns': 2, 'source': adr_source}
            adrenaline_mounted.append({'heroine': hname, 'source': adr_source})

    # 事后体面面具：进私密锁门立刻卸下；亲密结束/跨夜/换场回公开半公开场合则自动戴上3轮
    priv_after = str(intl.get('privacy') or 'open_public')
    exited_intimate = bool(was_scene_active and not intl.get('scene_active'))
    public_mask_mounted = []
    for hname in save_store.HEROINES:
        if hname in in_room_set and priv_after == 'locked_private':
            pm_map[hname] = {'turns': 0, 'reason': ''}
            continue
        if priv_after in ('open_public', 'semi_open', 'thin_wall') and (exited_intimate or sleep_kind == 'overnight' or location_changed):
            h_pan = panels_now.get(hname) if isinstance(panels_now.get(hname), dict) else {}
            h_dep = int(h_pan.get('堕落', 0) or 0)
            h_shame = int(h_pan.get('羞耻', 100) or 100)
            had_intimate_history = bool(
                (hname in in_room_set and (exited_intimate or bool(shame_ev.get(hname))))
                or bool((intl.get('traces') or {}).get(hname))
                or (h_dep >= 10 and h_shame < 70)
            )
            if had_intimate_history and (hname in in_room_set or sleep_kind == 'overnight' or location_changed):
                pm_map[hname] = {'turns': 3, 'reason': 'aftermath_reunion'}
                public_mask_mounted.append({'heroine': hname, 'reason': 'aftermath_reunion'})

    # 7.2 Basson 绝顶后催产素余温 / 极敏连潮窗（afterglow_window, 基础2轮/温柔安抚可续1轮）与 瞬时羞耻潮（acute_shame, 0..100）
    ag_map = intl.setdefault(
        'afterglow_window',
        {h: {'turns': 0, 'orgasm_count': 0, 'fluid_relief_grace': False, 'aftercare_extended': False} for h in save_store.HEROINES},
    )
    ac_map = intl.setdefault('acute_shame', {h: 0 for h in save_store.HEROINES})
    aftercare_triggered = []
    acute_shame_peaks = []
    aff_ev_ag = (events or {}).get('affection_events') or {}
    reject_aff_set = {_event_tag('AFFECTION_01'), _event_tag('AFFECTION_02')}
    drain_ag_ds_set = {_event_tag('DS_10'), _event_tag('DS_17'), _event_tag('DS_18')}
    arousal_ag_ds_set = {
        _event_tag('DS_01'), _event_tag('DS_02'), _event_tag('DS_03'), _event_tag('DS_04'),
        _event_tag('DS_06'), _event_tag('DS_07'), _event_tag('DS_14'), _event_tag('DS_15'), _event_tag('DS_16'),
    }
    su_unlocked_ag = bool((state.get('mechanics') or {}).get('su_affection_85_unlocked'))
    if sleep_kind == 'overnight':
        for hname in save_store.HEROINES:
            ag_map[hname] = {'turns': 0, 'orgasm_count': 0, 'fluid_relief_grace': False, 'aftercare_extended': False}
            ac_map[hname] = 0
    else:
        mind_all_ag = state.setdefault('npc_mind', save_store.default_npc_mind())
        for hname in save_store.HEROINES:
            ag_slot = ag_map.setdefault(
                hname, {'turns': 0, 'orgasm_count': 0, 'fluid_relief_grace': False, 'aftercare_extended': False},
            )
            prev_ag_turns = max(0, int(ag_slot.get('turns') or 0))
            h_s_tags_ag = set(shame_ev.get(hname) or ())
            h_a_tags_ag = set(aff_ev_ag.get(hname) or ())
            h_d_tags_ag = set(ds_ev.get(hname) or ())
            h_acts_ag = list((body_acts or {}).get(hname) or ()) if isinstance(body_acts, dict) else []
            re_arousal_ag = bool(
                (hname in heroine_c_intensity)
                or (h_d_tags_ag & arousal_ag_ds_set)
                or bool(h_acts_ag)
            )
            aftercare_hit = bool(
                prev_ag_turns > 0
                and hname in in_room_set
                and str(category or 'A').upper() in ('A', 'B')
                and not h_s_tags_ag
                and not (h_a_tags_ag & reject_aff_set)
                and not (h_d_tags_ag & drain_ag_ds_set)
                and not re_arousal_ag
            )
            # 路线 A：绝顶余温期内温柔安抚（A/B 档、无越界/拒绝/消耗/主动再挑逗）触发催产素情感绑定并可延缓回潮 1 轮
            if aftercare_hit:
                hp_ag = panels_now.get(hname)
                aff_added_ag = 0
                sta_added_ag = 0
                res_healed_ag = 0
                if isinstance(hp_ag, dict):
                    cur_aff_ag = int(hp_ag.get('好感', 0) or 0)
                    cap_ag = (95 if (su_unlocked_ag or cur_aff_ag > 85) else 85) if hname == '苏婉青' else 100
                    ag_aff_step = 1 + int((HEROINE_PHYS_PROFILE.get(hname) or {}).get('aftercare_aff_bonus') or 0)
                    if cur_aff_ag < cap_ag:
                        hp_ag['好感'] = min(cap_ag, cur_aff_ag + ag_aff_step)
                        aff_added_ag = hp_ag['好感'] - cur_aff_ag
                    cur_sta_ag = int(hp_ag.get('体力', 100) or 0)
                    if cur_sta_ag < 100:
                        hp_ag['体力'] = min(100, cur_sta_ag + 6)
                        sta_added_ag = hp_ag['体力'] - cur_sta_ag
                    cur_des_ag = int(hp_ag.get('欲望', 0) or 0)
                    if cur_des_ag > 52:
                        hp_ag['欲望'] = max(45, cur_des_ag - 10)
                ms_ag = mind_all_ag.get(hname)
                if isinstance(ms_ag, dict) and int(ms_ag.get('resentment') or 0) > 0:
                    old_r_ag = int(ms_ag['resentment'])
                    ms_ag['resentment'] = max(0, old_r_ag - 10)
                    res_healed_ag = old_r_ag - ms_ag['resentment']
                ctrs_ag = state.get('counters')
                if isinstance(ctrs_ag, dict):
                    ctrs_ag[f'空耗_连续未纾解_{hname}'] = 0
                aftercare_triggered.append({
                    'heroine': hname,
                    'aff_delta': aff_added_ag,
                    'sta_delta': sta_added_ag,
                    'res_healed': res_healed_ag,
                })
                _append_calc_note(
                    calc_notes_out, 'aftercare', hname,
                    f'{hname} 绝顶后催产素余温遇温柔安抚：情感依恋加深，身心缓和回神',
                    'positive',
                )
            # 递减旧余温窗，并在本轮高潮时刷新为 2 轮；温柔安抚可延长 1 轮（单次高潮限 1 次）且保留饱足暂缓，主动追击则立刻破窗转入连潮
            if hname in climax_h_set:
                ag_map[hname] = {
                    'turns': 2,
                    'orgasm_count': max(1, int((intl.get('session_orgasms') or {}).get(hname, 1) or 1)),
                    'fluid_relief_grace': True,
                    'aftercare_extended': False,
                }
            elif prev_ag_turns > 0:
                was_ext = bool(ag_slot.get('aftercare_extended', False))
                if aftercare_hit:
                    rem_ag = min(3, prev_ag_turns) if not was_ext else max(0, prev_ag_turns - 1)
                    ext_next = True
                    grace_next = bool(rem_ag > 0)
                elif re_arousal_ag:
                    rem_ag = max(0, prev_ag_turns - 1)
                    ext_next = was_ext
                    grace_next = False
                else:
                    rem_ag = max(0, prev_ag_turns - 1)
                    ext_next = was_ext
                    grace_next = bool(ag_slot.get('fluid_relief_grace', False)) if rem_ag > 0 else False
                ag_map[hname] = {
                    'turns': rem_ag,
                    'orgasm_count': int(ag_slot.get('orgasm_count') or 0) if (rem_ag > 0 or intl.get('scene_active')) else 0,
                    'fluid_relief_grace': grace_next,
                    'aftercare_extended': ext_next if rem_ag > 0 else False,
                }

            # 瞬时羞耻潮 acute_shame 推进（与长期心防解耦，保障后期高堕落依然保有强烈羞耻反差）
            cur_ac = max(0, min(100, int(ac_map.get(hname, 0) or 0)))
            ac_gain = 0
            if hname in in_room_set:
                if priv_after in ('thin_wall', 'under_cover') and (hname in heroine_c_intensity or hname in climax_h_set):
                    ac_gain += 28
                elif priv_after in ('open_public', 'semi_open') and hname in heroine_c_intensity:
                    ac_gain += 32
                h_wd_tr_ac = collect_equipped_wardrobe_traits(state, hname)
                if bool({'open_crotch', 'collar_leash'} & h_wd_tr_ac) and hname in heroine_c_intensity:
                    ac_gain += 18
                if hname in climax_h_set or (int(wet_map.get(hname, 0) or 0) >= 75 and priv_after != 'locked_private'):
                    ac_gain += 20
                if _event_tag('SHAME_20') in h_s_tags_ag:
                    ac_gain += 35
                elif op_code == 'keepsake_action' and (operation or {}).get('action_type') == 'confront':
                    ks_id_ac = str((operation or {}).get('keepsake_id') or '').strip()
                    ks_ac_obj = next((k for k in ks_list if isinstance(k, dict) and k.get('id') == ks_id_ac), None)
                    if (ks_ac_obj or {}).get('owner') == hname:
                        ac_gain += 35
                if red_mark_acute_bonus.get(hname):
                    ac_gain += int(red_mark_acute_bonus[hname])
            if ac_gain > 0:
                new_ac = min(100, cur_ac + ac_gain)
                if new_ac >= 50 and cur_ac < 50:
                    acute_shame_peaks.append(hname)
            else:
                ac_decay = 20 if (hname in in_room_set and priv_after == 'locked_private' and str(category or 'A').upper() in ('A', 'B')) else 15
                new_ac = max(0, cur_ac - ac_decay)
            ac_map[hname] = new_ac

    # 7.3 水下自然生理态：微醺松防（tipsy_turns）与 撤离空虚（withdrawal_tracker）
    tipsy_map = intl.setdefault('tipsy_turns', {h: 0 for h in save_store.HEROINES})
    wd_tr_map = intl.setdefault('withdrawal_tracker', {h: {'armed': False, 'turns': 0} for h in save_store.HEROINES})
    tipsy_mounted = []
    withdrawal_triggered = []
    drink_probe = '\n'.join(part for part in (str(player_input or ''), str(prose_text or '')) if part)
    in_room_h_tp = [h for h in save_store.HEROINES if h in in_room_set]
    drink_targets = set()
    sober_targets = set()
    if drink_probe and in_room_h_tp:
        for cl in (c.strip() for c in re.split(r'[\n。！？；]+', drink_probe) if c.strip()):
            cl_named = [h for h in in_room_h_tp if h in cl]
            if _SOBER_UP_RE.search(cl):
                if len(in_room_h_tp) == 1:
                    sober_targets.add(in_room_h_tp[0])
                elif cl_named:
                    sober_targets.update(cl_named)
            elif _TIPSY_TRIGGER_RE.search(cl) and not _TIPSY_NEG_RE.search(cl):
                if len(in_room_h_tp) == 1:
                    drink_targets.add(in_room_h_tp[0])
                elif cl_named:
                    drink_targets.update(cl_named)
                elif re.search(r'举杯|碰杯|一起喝|共饮|各自端起', cl):
                    drink_targets.update(in_room_h_tp)
    if sleep_kind == 'overnight':
        for hname in save_store.HEROINES:
            tipsy_map[hname] = 0
            wd_tr_map[hname] = {'armed': False, 'turns': 0}
    else:
        for hname in save_store.HEROINES:
            # 微醺松防
            cur_tp = max(0, min(3, int(tipsy_map.get(hname, 0) or 0)))
            has_wine_buff = any(
                isinstance(b, dict) and '微醺' in str(b.get('name') or '') and int(b.get('turns') or 0) > 0
                for b in (buffs_all.get(hname) or ())
            )
            if hname in sober_targets:
                tipsy_map[hname] = 0
            elif hname in in_room_set and (has_wine_buff or hname in drink_targets):
                next_tp = 3 if has_wine_buff else max(cur_tp, 2)
                if cur_tp == 0 and next_tp > 0:
                    tipsy_mounted.append(hname)
                tipsy_map[hname] = next_tp
            elif cur_tp > 0:
                tipsy_map[hname] = max(0, cur_tp - 1)

            # 撤离空虚：仅针对转场前确实同室且高欲/高张力被悬在半空的女主蓄力；下次重逢自动引爆空虚反噬
            wd_slot = wd_tr_map.setdefault(hname, {'armed': False, 'turns': 0})
            was_armed = bool(wd_slot.get('armed', False))
            cur_wt = max(0, min(2, int(wd_slot.get('turns') or 0)))
            h_pan_wd = panels_now.get(hname) if isinstance(panels_now.get(hname), dict) else {}
            h_des_wd = int(h_pan_wd.get('欲望', 0) or 0)
            just_armed = False
            if hname in climax_h_set:
                wd_tr_map[hname] = {'armed': False, 'turns': 0}
                continue
            # 1) 重逢引爆（此前已蓄力且本轮在场）
            if was_armed and hname in in_room_set:
                wd_tr_map[hname] = {'armed': False, 'turns': 2}
                wd_mult_h = float((HEROINE_PHYS_PROFILE.get(hname) or {}).get('withdrawal_mult') or 1.0)
                wd_des_add = max(10, int(round(10 * wd_mult_h)))
                if isinstance(h_pan_wd, dict):
                    h_pan_wd['欲望'] = min(100, h_des_wd + wd_des_add)
                withdrawal_triggered.append(hname)
                _append_calc_note(
                    calc_notes_out, 'physiology', hname,
                    f'{hname} 撤离空虚反噬：重逢瞬间积压的空虚与燥意回涌（欲望+{wd_des_add}）',
                    'positive',
                )
                continue
            # 2) 高欲/高张力被悬在半空时蓄力（玩家切地点离开原本同室的她，或亲密中途克制收手未绝顶）
            left_behind = bool(
                location_changed
                and (hname in prev_present_set)
                and (hname not in in_room_set)
                and (h_des_wd >= 60 or hname in adr_active_before)
            )
            restrained_exit = bool(exited_intimate and hname in in_room_set and (h_des_wd >= 60 or was_scene_active))
            if (left_behind or restrained_exit) and cur_wt == 0:
                wd_tr_map[hname] = {'armed': True, 'turns': 0}
                just_armed = True
            if not just_armed and cur_wt > 0:
                wd_tr_map[hname] = {'armed': False, 'turns': max(0, cur_wt - 1)}

    # 7.5 双向权力天平（control: -100 ~ +100，商战/破绽/控场/把柄撬动，反噬/失态/真拒回调；Lv.3 心防瓦解 ×1.35 / proxy ×1.25 / 疲惫卸甲 ×1.20）
    dom_bonuses_ctrl = collect_domain_buff_bonuses(state, active_cast=list(in_room_set))
    ctrl_map = intl.setdefault('control', dict(save_store.DEFAULT_HEROINE_CONTROL))
    aff_ev = (events or {}).get('affection_events') or {}
    biz_ctrl_gain = 0
    if _event_tag('HOST_11') in host_ev:
        biz_ctrl_gain = 12
    elif _event_tag('HOST_10') in host_ev:
        biz_ctrl_gain = 8
    elif _event_tag('HOST_09') in host_ev:
        biz_ctrl_gain = 4
    coy_tag_ctrl = _event_tag('AFFECTION_12')
    aff01_ctrl = _event_tag('AFFECTION_01')
    aff02_ctrl = _event_tag('AFFECTION_02')
    dev_ms_heroines = {m.get('heroine') for m in dev_milestones if isinstance(m, dict)}
    for hname in (in_room_set & set(save_store.HEROINES)):
        cur_c = int(ctrl_map.get(hname, save_store.DEFAULT_HEROINE_CONTROL[hname]))
        pos_d = biz_ctrl_gain
        neg_d = 0
        h_s_tags = set(shame_ev.get(hname) or ())
        h_a_tags = set(aff_ev.get(hname) or ())
        if coy_tag_ctrl in h_a_tags:
            pos_d += 3
        sig_z_c = save_store.HEROINE_SIGNATURE_ZONES.get(hname)
        if sig_z_c and sig_z_c in (acts_by_h.get(hname) or ()):
            pos_d += 4
        if hname in dev_ms_heroines:
            pos_d += 6
        if hname in climax_h_set or int(hp.get('edging_streak', 0) or 0) >= 2:
            pos_d += 5
        if _event_tag('SHAME_20') in h_s_tags:
            pos_d += 8
        if 'collar_leash' in collect_equipped_wardrobe_traits(state, hname) and bool(h_s_tags):
            pos_d += 2
        h_pas_c = int((re.search(r'(\d+)', str(((panels_now.get(hname) or {}).get('被动', '0')))) or [0, 0])[1])
        h_sta_c = int((panels_now.get(hname) or {}).get('体力', 100) or 0)
        ctrl_boost = 1.0
        if h_pas_c >= 3:
            ctrl_boost *= 1.35
        if dom_bonuses_ctrl['proxy_host']:
            ctrl_boost *= 1.25
        if h_sta_c < 35:
            ctrl_boost *= 1.20
        if pos_d > 0 and ctrl_boost > 1.0:
            pos_d = max(pos_d + 1, int(round(pos_d * ctrl_boost)))
        if aff02_ctrl in h_a_tags:
            neg_d += 12
        elif aff01_ctrl in h_a_tags:
            neg_d += 8
        if bool(h_s_tags & charm_backlash_shame_tags):
            neg_d += 10
        if vig_caught_hit or charm_penalty > 0:
            neg_d += 8
        if sleep_kind == 'collapse':
            neg_d += 6
        net_c = max(-15, min(15, pos_d - neg_d))
        if net_c == 0 and not intl.get('scene_active') and int(elapsed_hours or 0) >= 1 and str(location or '') == '公司':
            comp_reb = int((HEROINE_PHYS_PROFILE.get(hname) or {}).get('company_control_rebound') or 0)
            if comp_reb < 0 and cur_c > -45:
                next_reb_c = max(-45, cur_c + comp_reb)
                if next_reb_c != cur_c:
                    ctrl_map[hname] = next_reb_c
                    _append_calc_note(
                        calc_notes_out, 'control', hname,
                        f'{hname} 职场主位气场回拢：权力天平微回调 {cur_c:+d} → {next_reb_c:+d}',
                        'info',
                    )
        if net_c != 0:
            new_c = max(-100, min(100, cur_c + net_c))
            ctrl_map[hname] = new_c
            _append_calc_note(
                calc_notes_out, 'control', hname,
                f'{hname} 权力天平偏移：{cur_c:+d} → {new_c:+d}（{save_store.control_tier_label(new_c)}）',
                'positive' if net_c > 0 else 'warn',
            )

    # 7.6 女主身体记忆锚点（body_cues）自动铭刻与日常条件反射隐秘回响（每女主 1 轮冷却）
    prev_cues_map = intl.get('body_cues') if isinstance(intl.get('body_cues'), dict) else {}
    new_cues_map = derive_heroine_body_cues(bd, prev_cues_map)
    intl['body_cues'] = new_cues_map
    body_cues_unlocked = []
    for hname in save_store.HEROINES:
        old_set = set(prev_cues_map.get(hname) or ())
        for cid in new_cues_map.get(hname) or ():
            if cid not in old_set and cid in save_store.HEROINE_BODY_CUE_INDEX:
                c_meta = save_store.HEROINE_BODY_CUE_INDEX[cid]
                body_cues_unlocked.append({'heroine': hname, 'id': cid, 'name': c_meta['name']})
                _append_calc_note(
                    calc_notes_out, 'body_cue_unlock', hname,
                    f'✨ 铭刻身体记忆锚点：{hname}【{c_meta["name"]}】（日常提及即可拨动隐秘生理回响）',
                    'milestone',
                )
    cd_map = intl.setdefault('body_cue_cooldown', {h: 0 for h in save_store.HEROINES})
    in_room_heroines = [h for h in save_store.HEROINES if h in in_room_set]
    cue_triggered = detect_body_cue_triggers(
        player_input, prose_text, new_cues_map, in_room_heroines, cooldown_map=cd_map,
    )
    triggered_heroines = {item['heroine'] for item in cue_triggered}
    for hname in in_room_heroines:
        if hname not in triggered_heroines:
            cd_map[hname] = max(0, int(cd_map.get(hname, 0) or 0) - 1)
    wet_map_cue = intl.setdefault('wetness', {h: 0 for h in save_store.HEROINES})
    for hit in cue_triggered:
        hname = hit['heroine']
        cd_map[hname] = 1
        hp_panel = state.setdefault('panels', {}).setdefault(hname, {})
        cur_des_c = int(hp_panel.get('欲望', 0) or 0)
        hp_panel['欲望'] = min(100, cur_des_c + 5)
        wet_map_cue[hname] = min(100, int(wet_map_cue.get(hname, 0) or 0) + 6)
        ctrl_map[hname] = min(100, int(ctrl_map.get(hname, save_store.DEFAULT_HEROINE_CONTROL[hname])) + 3)
        _append_calc_note(
            calc_notes_out, 'body_cue', hname,
            f'⚡ 身体记忆回响：{hname}【{hit["name"]}】被精准拨动（欲望+5、湿润+6、天平+3）',
            'positive',
        )

    return {
        'stealth_alert': stealth_alert,
        'high_risk_devices': high_risk_devices,
        'dev_milestones': dev_milestones,
        'synced_climax': synced_climax,
        'charm_milestone_gain': charm_milestone_gain,
        'charm_penalty': charm_penalty,
        'charm_penalty_reasons': charm_penalty_reasons,
        'keepsakes_added': keepsakes_added,
        'body_acts_used': resolved_body_acts,
        'economy_notes': economy_notes,
        'economy_bonus': {'pts': econ_pts_bonus, 'exp': econ_exp_bonus},
        'adrenaline_mounted': adrenaline_mounted,
        'public_mask_mounted': public_mask_mounted,
        'body_cues_unlocked': body_cues_unlocked,
        'cue_triggered': cue_triggered,
        'washed_heroines': sorted(washed_heroines),
        'aftercare_triggered': aftercare_triggered,
        'acute_shame_peaks': acute_shame_peaks,
        'tipsy_mounted': tipsy_mounted,
        'withdrawal_triggered': withdrawal_triggered,
    }


def execute_injection(current_round, story_nodes, memory_deltas, panel_changes,
                      npc_entries=None, item_entries=None,
                      system_log="", options_text="", micro_state_changes=None,
                      shame_events=None, depravity_events=None, ds_events=None,
                      affection_events=None, host_events=None, presence_changes=None,
                      counter_updates=None, vigilance_events=None, task_issue=None,
                      *, request_id=None, base_revision=None, allow_panel_override=False):
    """兼容原Python入口，统一交由固定执行器校验、去重和可恢复提交。"""
    from round_runtime import submit_legacy
    body = {
        "current_round": current_round, "story_nodes": story_nodes,
        "memory_deltas": memory_deltas, "panel_changes": panel_changes,
        "npc_entries": [] if npc_entries is None else npc_entries,
        "item_entries": [] if item_entries is None else item_entries,
        "system_log": system_log, "options_text": options_text,
        "micro_state_changes": {} if micro_state_changes is None else micro_state_changes,
        "shame_events": {} if shame_events is None else shame_events,
        "depravity_events": {} if depravity_events is None else depravity_events,
        "ds_events": {} if ds_events is None else ds_events,
        "affection_events": {} if affection_events is None else affection_events,
        "host_events": [] if host_events is None else host_events,
        "presence_changes": {} if presence_changes is None else presence_changes,
        "counter_updates": {} if counter_updates is None else counter_updates,
        "vigilance_events": {} if vigilance_events is None else vigilance_events,
        "task_issue": task_issue,
    }
    receipt = submit_legacy(BASE_DIR, body, request_id=request_id,
                            base_revision=base_revision,
                            allow_panel_override=allow_panel_override)
    status = "已提交，重复请求未再结算" if receipt["replayed"] else "提交完成"
    print(f" [回合 {current_round}] {status}；状态版本 {receipt['state_version']}")
    return receipt

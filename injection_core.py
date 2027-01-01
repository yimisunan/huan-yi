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
    entries = [e for e in _load_event_registry()['groups'][group] if e['id'] not in ('SHAME_10','SHAME_18','AFFECTION_13')]
    lines = ['【' + group.upper() + '】' + ' / '.join(e['tag'] for e in entries)]
    if include_parameters:
        for entry in entries:
            items = [key + '=' + str(value) + '（' + entry['parameter_usage'][key] + '）'
                     for key, value in entry['parameters'].items() if not key.startswith('v2_')]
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


def _strip_loc_prefix(loc, sub):
    s = str(sub or '').strip()
    l = str(loc or '').strip()
    if l and s.startswith(l):
        rest = s[len(l):].lstrip('·•・ -:/：')
        if rest:
            return rest
    return s


def zone_matches_scene(zone_buff, location='', sub_location=''):
    """Check whether a zone buff applies to the current (location, sub_location)."""
    if not isinstance(zone_buff, dict):
        return False
    z_loc = str(zone_buff.get('location') or '').strip()
    cur_loc = str(location or '').strip()
    if not z_loc or z_loc != cur_loc:
        return False
    z_sub = _strip_loc_prefix(z_loc, zone_buff.get('sub_location') or zone_buff.get('spot') or '')
    cur_sub = _strip_loc_prefix(cur_loc, sub_location)
    if not z_sub:
        return True
    if z_sub == cur_sub:
        return True
    return spot_matches_sub_location(z_sub, cur_sub)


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


WARDROBE_CAPACITY_LIMIT = 48


def check_wardrobe_capacity(state, heroine, *, adding=1):
    """Check whether heroine's wardrobe can accept `adding` new item(s) without exceeding 48 items."""
    if not isinstance(state, dict) or heroine not in save_store.HEROINES:
        return {'ok': True, 'count': 0, 'limit': WARDROBE_CAPACITY_LIMIT, 'remaining': WARDROBE_CAPACITY_LIMIT}
    box = _get_heroine_wardrobe_box(state, heroine)
    count = len(box.get('owned') or [])
    rem = max(0, WARDROBE_CAPACITY_LIMIT - count)
    return {
        'ok': (count + max(0, int(adding))) <= WARDROBE_CAPACITY_LIMIT,
        'count': count,
        'limit': WARDROBE_CAPACITY_LIMIT,
        'remaining': rem,
    }


def add_owned_wardrobe_item(state, heroine, item, *, current_round=0, enforce_capacity=False):
    """Register a wearable item into save_state.intimate.wardrobe[heroine].owned.

    Identifies duplicates by instance/source_item_id first; distinct source_item_ids with the same name
    are preserved as separate instances across save/reload. Never silently deletes older items past 48.
    """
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
        if src_id and existing.get('source_item_id') == src_id:
            if not existing.get('wardrobe'):
                existing['wardrobe'] = meta
            return existing
        if (not src_id) and (not existing.get('source_item_id')) and existing.get('name') == name:
            if not existing.get('wardrobe'):
                existing['wardrobe'] = meta
            return existing
    if enforce_capacity and len(owned) >= WARDROBE_CAPACITY_LIMIT:
        raise ValueError(f'{heroine}的私人衣橱已满（{len(owned)}/{WARDROBE_CAPACITY_LIMIT} 件），请先整理衣橱再收新衣')
    used_ids = {x.get('id') for x in owned}
    seq = len(owned) + 1
    wid = f'WD-{src_id}' if src_id else f'WD-{seq:03d}'
    while wid in used_ids:
        seq += 1
        wid = f'WD-{seq:03d}'
    entry = save_store.normalize_wardrobe_owned_item({
        'id': wid,
        'source_item_id': src_id,
        'catalog_id': item.get('catalog_id',''),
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
    return entry


def clear_stale_wardrobe_notices(state, heroine, *, item_ids=None, slots=None):
    """Synchronously prune stale just_equipped_wardrobe / auto_gifted / pending_wear hints."""
    if not isinstance(state, dict) or heroine not in save_store.HEROINES:
        return
    intl = state.setdefault('intimate', save_store.default_intimate())
    box = _get_heroine_wardrobe_box(state, heroine)
    eq_map = box.get('equipped') or {}
    st_map = box.get('slot_state') or {}
    active_ids = {
        str(eq_map.get(s) or '').strip()
        for s in save_store.WARDROBE_SLOTS
        if str(eq_map.get(s) or '').strip() and str(st_map.get(s) or 'intact') != 'removed'
    }
    owned_ids = {
        str(x.get('id') or '').strip()
        for x in (box.get('owned') or [])
        if isinstance(x, dict) and x.get('id')
    }
    drop_ids = {str(x).strip() for x in (item_ids or ()) if str(x).strip()}
    drop_slots = {str(s).strip().lower() for s in (slots or ()) if str(s).strip()}

    je = intl.get('just_equipped_wardrobe')
    if isinstance(je, list):
        kept_je = []
        for entry in je:
            if not isinstance(entry, dict):
                continue
            if entry.get('heroine') != heroine:
                kept_je.append(entry)
                continue
            eid = str(entry.get('item_id') or '').strip()
            eslot = str(entry.get('slot') or '').strip().lower()
            if eid and eid in drop_ids:
                continue
            if eslot and eslot in drop_slots and (not eid or eid not in active_ids):
                continue
            if eid and eid not in active_ids:
                continue
            kept_je.append(entry)
        intl['just_equipped_wardrobe'] = kept_je

    daily_map = intl.get('daily_outfit')
    if isinstance(daily_map, dict) and isinstance(daily_map.get(heroine), dict):
        d_entry = daily_map[heroine]
        ag_id = str(d_entry.get('auto_gifted_id') or '').strip()
        ag_name = str(d_entry.get('auto_gifted_name') or '').strip()
        if ag_id and (ag_id in drop_ids or ag_id not in active_ids):
            d_entry['auto_gifted_id'] = ''
            d_entry['auto_gifted_name'] = ''
            d_entry['auto_gifted_announced'] = False
        elif (not ag_id) and ag_name:
            # Legacy entry without id: verify name is still actively equipped
            still_on = any(
                (find_wardrobe_owned_item(state, heroine, wid) or {}).get('name') == ag_name
                for wid in active_ids
            )
            if not still_on:
                d_entry['auto_gifted_name'] = ''
                d_entry['auto_gifted_announced'] = False
        pw = d_entry.get('pending_wear')
        if isinstance(pw, dict):
            pw_id = str(pw.get('item_id') or '').strip()
            if (not pw_id) or (pw_id not in owned_ids) or (pw_id in drop_ids and pw_id not in owned_ids):
                d_entry['pending_wear'] = None


def check_wardrobe_equip_conflicts(state, heroine, item_or_id):
    """Preview multi-slot replacements and pinned conflicts without mutating state."""
    if not isinstance(state, dict) or heroine not in save_store.HEROINES:
        return {'slot': '', 'occupies': [], 'replaced_ids': [], 'replaced_names': [], 'pinned_conflicts': []}
    item = item_or_id if isinstance(item_or_id, dict) else find_wardrobe_owned_item(state, heroine, item_or_id)
    if not item:
        return {'slot': '', 'occupies': [], 'replaced_ids': [], 'replaced_names': [], 'pinned_conflicts': []}
    meta = item.get('wardrobe') if isinstance(item.get('wardrobe'), dict) else (save_store.infer_wardrobe_meta(item) or {})
    slot = str(meta.get('slot') or '').strip().lower()
    occupies = [s for s in (meta.get('occupies') or ([slot] if slot else [])) if s in save_store.WARDROBE_SLOTS]
    if slot and slot not in occupies:
        occupies.insert(0, slot)
    box = _get_heroine_wardrobe_box(state, heroine)
    equipped = box.get('equipped') or {}
    wid = str(item.get('id') or '').strip()
    replaced_ids = []
    replaced_names = []
    pinned_conflicts = []
    for occ_s in occupies:
        prev_id = str(equipped.get(occ_s) or '').strip()
        if not prev_id or prev_id == wid or prev_id in replaced_ids:
            continue
        replaced_ids.append(prev_id)
        prev_obj = find_wardrobe_owned_item(state, heroine, prev_id)
        pname = str((prev_obj or {}).get('name') or prev_id)
        replaced_names.append(pname)
        if prev_obj and bool(prev_obj.get('pinned')):
            pinned_conflicts.append({
                'item_id': prev_id,
                'name': pname,
                'slot': str(((prev_obj.get('wardrobe') or {}).get('slot')) or occ_s),
            })
    return {
        'slot': slot,
        'occupies': occupies,
        'replaced_ids': replaced_ids,
        'replaced_names': replaced_names,
        'pinned_conflicts': pinned_conflicts,
    }


def evaluate_heroine_wear_scene(
    state,
    heroine,
    *,
    root=None,
    privacy=None,
    active_cast=None,
    room_actors=None,
):
    """Per-heroine location, room presence, privacy, and changing-gap evaluation.

    Never assumes home location implies locked_private; keeps privacy bound to the target heroine.
    """
    presence = (state or {}).get('presence') if isinstance(state, dict) else {}
    intl = (state or {}).get('intimate') if isinstance(state, dict) else {}
    if not isinstance(presence, dict):
        presence = {}
    if not isinstance(intl, dict):
        intl = {}
    pool = save_store.load_daily_outfit_pool(root)
    hp = ((pool.get('heroines') or {}).get(heroine) or {}) if isinstance(pool, dict) else {}
    home_locs = list(hp.get('home_locations') or [])

    h_loc = str((presence.get(heroine) or {}).get('location') or '').strip()
    p_loc = str((presence.get('徐志北') or {}).get('location') or '').strip()
    same_location = bool(h_loc and p_loc and h_loc == p_loc)
    is_home_loc = bool(h_loc and h_loc in home_locs)

    room_confirmed = bool(intl.get('room_confirmed'))
    present_raw = intl.get('present_actors') if isinstance(intl.get('present_actors'), list) else None
    raw_priv = str(privacy if privacy is not None else (intl.get('privacy') or 'open_public')).strip() or 'open_public'

    if not same_location:
        in_player_room = False
        others_in_room = []
        others_at_h_loc = [
            p for p, info in presence.items()
            if p not in ('徐志北', heroine) and isinstance(info, dict) and str(info.get('location') or '').strip() == h_loc
        ] if h_loc else []
        effective_privacy = 'open_public'
        is_private_with_player = False
        offscreen_home_alone = bool(is_home_loc and not others_at_h_loc)
    else:
        # A confirmed empty room overrides the broad location cast.
        actors = list(room_actors if room_actors is not None else (active_cast or []))
        if room_confirmed or present_raw:
            actors = list(present_raw or [])
        elif room_actors is None and active_cast is None:
            actors = [p for p, info in presence.items() if isinstance(info, dict) and info.get('location') == h_loc]
        in_player_room = heroine in actors
        others_in_room = [a for a in actors if a not in ('徐志北', heroine)]
        others_at_h_loc = [
            p for p, info in presence.items()
            if p not in ('徐志北', heroine) and isinstance(info, dict) and str(info.get('location') or '').strip() == h_loc
        ] if h_loc else []
        priv_private_flag = raw_priv in ('locked_private', 'private_locked', 'private_unlocked')
        if not in_player_room:
            effective_privacy = 'open_public'
            is_private_with_player = False
            offscreen_home_alone = bool(is_home_loc and not others_at_h_loc)
        else:
            # If other actors are confirmed in the same room, cannot be truly private
            if others_in_room or not room_confirmed:
                effective_privacy = 'open_public' if priv_private_flag else raw_priv
                is_private_with_player = False
            else:
                effective_privacy = raw_priv
                is_private_with_player = priv_private_flag
            offscreen_home_alone = False

    return {
        'heroine': heroine,
        'heroine_location': h_loc,
        'player_location': p_loc,
        'same_location': same_location,
        'in_player_room': in_player_room,
        'room_confirmed': room_confirmed,
        'others_in_room': others_in_room,
        'is_home_loc': is_home_loc,
        'raw_privacy': raw_priv,
        'effective_privacy': effective_privacy,
        'is_private_with_player': is_private_with_player,
        'offscreen_home_alone': offscreen_home_alone,
    }


def has_explicit_rewear_arrangement(state, heroine, item_or_id, *, scene_ctx=None):
    """Return True ONLY when this specific item instance has an active, unrevoked, context-matching explicit rewear arrangement."""
    if not isinstance(state, dict) or heroine not in save_store.HEROINES:
        return False
    item = item_or_id if isinstance(item_or_id, dict) else find_wardrobe_owned_item(state, heroine, item_or_id)
    if not isinstance(item, dict):
        return False
    fu = item.get('followup') if isinstance(item.get('followup'), dict) else {}
    arr = fu.get('arrangement') if isinstance(fu.get('arrangement'), dict) else None
    if not arr or not bool(arr.get('explicit_rewear')) or bool(arr.get('interrupted')):
        return False
    ctx_req = str(arr.get('context') or 'private').strip()
    if not _shared_clothing_quote(arr, heroine):
        return False
    if scene_ctx is None:
        scene_ctx = evaluate_heroine_wear_scene(state, heroine)
    if not scene_ctx.get('in_player_room') or not scene_ctx.get('room_confirmed'):
        return False
    if ctx_req in ('private', 'after_guests'):
        return bool(scene_ctx.get('is_private_with_player'))
    if ctx_req == 'home':
        return bool(scene_ctx.get('is_home_loc'))
    if ctx_req == 'studio':
        h_loc = str(scene_ctx.get('heroine_location') or '')
        sub = str(((state.get('intimate') or {}).get('sub_location')) or '')
        return h_loc == '工作室' or '画室' in sub
    return ctx_req == 'next_change' and bool(scene_ctx.get('is_private_with_player'))


def _shared_clothing_quote(note, heroine):
    return bool(note and note.get('quote') and {heroine, '徐志北'} <= set(note.get('known_by') or ()))


def evaluate_wardrobe_direct_equip_context(
    state,
    heroine,
    item_or_meta,
    *,
    root=None,
    privacy=None,
    active_cast=None,
    room_actors=None,
    explicit_arrangement=None,
    allow_replace_pinned=False,
):
    """Unified scene + item gate + conflict evaluator for snapshot UI and wardrobe_equip_direct."""
    scene_ctx = evaluate_heroine_wear_scene(
        state, heroine, root=root, privacy=privacy, active_cast=active_cast, room_actors=room_actors,
    )
    if explicit_arrangement is None:
        explicit_arrangement = has_explicit_rewear_arrangement(state, heroine, item_or_meta, scene_ctx=scene_ctx)
    gate = evaluate_wardrobe_wear_gate(
        state, heroine, item_or_meta,
        privacy=scene_ctx['effective_privacy'],
        in_story=False,
        explicit_arrangement=bool(explicit_arrangement),
    )
    meta = (
        item_or_meta.get('wardrobe')
        if isinstance(item_or_meta, dict) and isinstance(item_or_meta.get('wardrobe'), dict)
        else (save_store.normalize_wardrobe_meta(item_or_meta) or save_store.infer_wardrobe_meta(item_or_meta) or {})
    )
    slot = str(meta.get('slot') or '').strip().lower()
    occupies = list(meta.get('occupies') or ([slot] if slot else []))
    boldness = int(gate.get('boldness') or 2)
    is_full_outfit = (slot == 'outer') or (len(occupies) > 1)
    conflicts = check_wardrobe_equip_conflicts(state, heroine, item_or_meta)

    direct_allowed = bool(gate['direct_allowed'])
    direct_reason = str(gate.get('direct_reason') or '')
    can_schedule_pending = False

    if not scene_ctx['in_player_room']:
        direct_allowed = False
        direct_reason = f'{heroine}当前不在你身边，暂无法直接换穿'
        can_schedule_pending = True
    elif (is_full_outfit or boldness >= 2) and not scene_ctx['is_private_with_player']:
        direct_allowed = False
        direct_reason = '当前缺少已确认的私下更衣空当，可留到下次更衣或在剧情中另寻空间'
        can_schedule_pending = True
    elif (not direct_allowed) and (not scene_ctx['is_private_with_player']):
        can_schedule_pending = True

    if direct_allowed and conflicts['pinned_conflicts'] and not allow_replace_pinned:
        conflict_names = '、'.join(c['name'] for c in conflicts['pinned_conflicts'])
        direct_reason = f"该换穿将替换已固定的「{conflict_names}」，请先确认覆盖或解除固定"

    return {
        **gate,
        'direct_allowed': direct_allowed,
        'direct_reason': direct_reason,
        'scene': scene_ctx,
        'conflicts': conflicts,
        'needs_pin_confirm': bool(conflicts['pinned_conflicts']),
        'can_schedule_pending': can_schedule_pending or (not direct_allowed),
    }


def evaluate_wardrobe_wear_gate(
    state,
    heroine,
    item_or_meta,
    *,
    privacy='open_public',
    in_story=True,
    explicit_arrangement=False,
):
    """Evaluate direct-equip eligibility and in-story reaction stance (boldness 1..4 x privacy x defense).

    Passive Lv.4 alone NEVER bypasses first-wear (`worn_count == 0`) for boldness >= 2 items.
    """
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
    host_p = panels.get('系统宿主') if isinstance(panels, dict) and isinstance(panels.get('系统宿主'), dict) else {}
    intl_w = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    aff = int(hp.get('好感', 50) or 0)
    dep = int(hp.get('堕落', 0) or 0)
    des = int(hp.get('欲望', 0) or 0)
    shame = int(hp.get('羞耻', 100) if hp.get('羞耻') is not None else 100)
    _raw_pas_w = hp.get('被动', 0)
    if isinstance(_raw_pas_w, int):
        hp_pas = _raw_pas_w
    else:
        _mp_w = re.search(r'(\d+)', str(_raw_pas_w or 0))
        hp_pas = int(_mp_w.group(1)) if _mp_w else 0
    host_charm_w = int(host_p.get('魅力', 70) if host_p.get('魅力') is not None else 70)
    priv = str(privacy or 'open_public').strip()
    is_private = priv in ('locked_private', 'private_locked', 'private_unlocked')
    ctrl_map_w = intl_w.get('control') if isinstance(intl_w.get('control'), dict) else {}
    raw_ctrl_w = int(ctrl_map_w.get(heroine, save_store.DEFAULT_HEROINE_CONTROL.get(heroine, -30)) or 0)
    _pub_pen_w = 18 if 'social_insight' in set((((state or {}).get('mechanics') or {}).get('host_skills') or ())) else 25
    eff_ctrl_w = max(-100, raw_ctrl_w - _pub_pen_w) if priv in ('open_public', 'semi_open') else raw_ctrl_w
    high_aura_dom = (host_charm_w >= 85 or eff_ctrl_w >= 45)

    # 1. Direct 0-stamina equip gate
    direct_allowed = False
    direct_reason = ''
    if boldness <= 1:
        direct_allowed = True
        direct_reason = '日常衣饰可直接换穿'
    elif worn_count < 1:
        direct_reason = '初次试穿需在剧情中亲手递交并试探她的反应'
    elif not explicit_arrangement:
        direct_reason = '尚未约好这次复穿，可带入下一幕询问她'
    elif is_private:
        direct_allowed = True
        direct_reason = '已有明确复穿安排，当前场合可直接换穿'
    else:
        direct_reason = '当前场合不够私密，可在剧情中询问'

    # 2. In-story stance for main LLM enactment
    if boldness <= 1:
        stance = 'willing'
        stance_reason = '日常衣饰，收下与试穿视现场气氛与本人反应而定'
    elif boldness == 2:
        if dep >= 25 or (aff >= 78 and worn_count >= 1) or (shame <= 35 and worn_count >= 1 and (priv != 'open_public' or is_public_safe)):
            stance = 'willing' if (worn_count >= 1 or dep >= 30) else 'flustered_comply'
            stance_reason = '防线已有所松动，私下试探下大概率耳热半推半就'
        elif shame >= 92 and dep < 10 and aff < 65 and des < 60:
            stance = 'reluctant_negotiate'
            stance_reason = '羞耻高墙仍紧，觉得过于贴身越界，需先拉近距离或软化心防'
        elif aff >= 55 or dep >= 8 or (shame <= 55 and (priv != 'open_public' or is_public_safe)):
            stance = 'flustered_comply' if (priv != 'open_public' or is_public_safe) else 'reluctant_negotiate'
            stance_reason = '面皮渐松但仍顾忌场合，私密氛围下易耳热半推半就'
        elif des >= 60 and aff >= 45 and (priv != 'open_public' or is_public_safe):
            stance = 'flustered_comply'
            stance_reason = '高欲燥热令防线微松，私下试探下耳热半推半就'
        elif (high_aura_dom or hp_pas >= 3) and priv != 'open_public' and aff >= 45 and not (shame >= 90 and dep < 10):
            stance = 'willing' if worn_count >= 1 else 'flustered_comply'
            stance_reason = (
                '心防已显瓦解且在你的主导压迫下难以抗拒，私密氛围中耳热失神、顺从换上'
                if (worn_count >= 1 and hp_pas >= 3 and not high_aura_dom) else (
                    '在你的磁吸气场与主导压迫下难以抗拒，私密氛围中耳热失神、顺从换上'
                    if worn_count >= 1 else '在你的侵略目光与心防松动下心神微乱，私下试探下易耳热半推半就'
                )
            )
        else:
            stance = 'reluctant_negotiate'
            stance_reason = '觉得过于贴身越界，需先拉近距离或私下相劝'
    elif boldness == 3:
        if priv == 'open_public' and not is_public_safe and dep < 45:
            stance = 'refuse'
            stance_reason = '公开场合绝不肯当众穿露骨外装，需带至私密处再提'
        elif shame >= 90 and dep < 10:
            stance = 'refuse'
            stance_reason = '羞耻高墙尚在死守，会羞恼回绝这般露骨的要求'
        elif dep >= 35 or (aff >= 80 and dep >= 20) or (aff >= 85 and dep >= 15):
            stance = 'willing' if (worn_count >= 1) else 'flustered_comply'
            stance_reason = '私密独处下理智挣扎与羞耻拉扯并存，易在步步紧逼中松口'
        elif priv != 'open_public' and shame <= 40 and (aff >= 55 or dep >= 15):
            stance = 'flustered_comply'
            stance_reason = '长期羞耻防线已大幅松动，私密独处下虽仍面薄，却已难彻底回绝'
        elif dep >= 15 or aff >= 65:
            if priv != 'open_public' and worn_count >= 1 and host_charm_w >= 95 and eff_ctrl_w >= 45 and dep >= 25:
                stance = 'willing'
                stance_reason = '深渊魅影气场叠加绝对主导节奏，私密独处下她耳热失守、温顺承接复穿'
            elif priv != 'open_public' and (des >= 70 or (worn_count >= 1 and (high_aura_dom or (hp_pas >= 3 and (dep >= 20 or aff >= 65))))):
                stance = 'flustered_comply'
                stance_reason = (
                    '心防瓦解后私密复穿虽羞耻难抑，却在你的目光压迫下无力彻底推拒'
                    if (worn_count >= 1 and hp_pas >= 3 and not high_aura_dom and des < 70) else (
                        '在你强势主导与磁吸注视压迫下，私密复穿虽羞耻难抑却无力彻底推拒'
                        if (worn_count >= 1 and high_aura_dom and des < 70)
                        else '高欲动摇理智防线，私密独处下羞耻拉扯却难彻底回绝'
                    )
                )
            else:
                stance = 'reluctant_negotiate'
                stance_reason = '防线仍在拉扯，面对直白要求会羞恼推拒或拖延'
        else:
            stance = 'refuse'
            stance_reason = '防线尚高，会羞恼回绝这般露骨的要求'
    else:  # boldness == 4
        if priv == 'open_public':
            stance = 'refuse'
            stance_reason = '公开场所绝对拒绝穿戴支配拘束具装'
        elif dep >= 55 or (aff >= 90 and dep >= 45):
            stance = 'willing' if worn_count >= 1 else 'flustered_comply'
            stance_reason = '防线已深陷动摇，私密施压与禁忌张力下会羞耻失守穿戴'
        elif dep >= 35:
            stance = 'reluctant_negotiate'
            stance_reason = '羞耻防线仍在死守，暂难接受此等尺度'
        else:
            stance = 'refuse'
            stance_reason = '尺度过大，拒绝佩戴'

    return {
        'direct_allowed': direct_allowed,
        'story_stance': stance,
        'reason': direct_reason if not in_story else stance_reason,
        'direct_reason': direct_reason,
        'story_reason': stance_reason,
        'boldness': boldness,
        'worn_count': worn_count,
    }


def equip_wardrobe_item(state, heroine, item_id, *, record_just_equipped=True, current_round=0, protagonist_knows=False):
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
    if all(equipped.get(sl) == item['id'] and slot_state.get(sl) != 'removed' for sl in occupies):
        return {'item':item, 'slot':slot, 'occupies':occupies, 'replaced':[], 'replaced_ids':[]}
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
    clear_stale_wardrobe_notices(state, heroine, item_ids=replaced_ids, slots=occupies)
    # If pending_wear pointed to this exact item, clear it since it is now worn
    daily_h = ((state.get('intimate') or {}).get('daily_outfit') or {}).get(heroine)
    if isinstance(daily_h, dict) and isinstance(daily_h.get('pending_wear'), dict):
        if str(daily_h['pending_wear'].get('item_id') or '') == item['id']:
            daily_h['pending_wear'] = None

    followup = item.get('followup') or {}
    if followup.get('arrangement'):
        followup['arrangement']['interrupted'] = True
    if protagonist_knows:
        fu_pk = item.setdefault('followup', {})
        rev_pk = fu_pk.setdefault('reveal', {
            'protagonist_knows_worn': False, 'source_revealed': False,
            'touch_occurred': False, 'declined_discuss': False, 'day': 0, 'round': int(current_round or 0),
        })
        rev_pk['protagonist_knows_worn'] = True
        rev_pk['source_revealed'] = True
        if current_round:
            rev_pk['round'] = int(current_round)
    item['worn_count'] = int(item.get('worn_count') or 0) + 1
    if current_round:
        item['last_worn_round'] = int(current_round)
    if record_just_equipped:
        intl = state.setdefault('intimate', save_store.default_intimate())
        je = intl.setdefault('just_equipped_wardrobe', [])
        je[:] = [
            x for x in je
            if not (isinstance(x, dict) and x.get('heroine') == heroine and (x.get('item_id') == item['id'] or x.get('item_id') in replaced_ids))
        ]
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
        'replaced_ids': replaced_ids,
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
    clear_stale_wardrobe_notices(state, heroine, item_ids=[item_id], slots=cleared)
    return {'item': item, 'item_id': item_id, 'cleared_slots': cleared}


def unequip_wardrobe_item_by_id(state, heroine, item_id):
    """Unequip a specific wardrobe item instance by ID without disturbing any other item occupying its slot."""
    if heroine not in save_store.HEROINES:
        raise ValueError(f'未知女主：{heroine}')
    wid = str(item_id or '').strip()
    if not wid:
        return None
    box = _get_heroine_wardrobe_box(state, heroine)
    equipped = box['equipped']
    slot_state = box['slot_state']
    cleared = []
    for s in save_store.WARDROBE_SLOTS:
        if equipped.get(s) == wid:
            equipped[s] = ''
            slot_state[s] = 'intact'
            cleared.append(s)
    if not cleared:
        clear_stale_wardrobe_notices(state, heroine, item_ids=[wid])
        return None
    item = find_wardrobe_owned_item(state, heroine, wid)
    save_store.sync_attire_and_wardrobe(state, heroine, direction='from_wardrobe')
    clear_stale_wardrobe_notices(state, heroine, item_ids=[wid], slots=cleared)
    return {'item': item, 'item_id': wid, 'cleared_slots': cleared}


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
    # Remove any pending just_equipped / auto_gifted / pending_wear notices for this item
    save_store.sync_attire_and_wardrobe(state, heroine, direction='from_wardrobe')
    clear_stale_wardrobe_notices(state, heroine, item_ids=[wid])
    return item


_PROSE_UNEQUIP_VERB_RE = re.compile(
    r'脱下|脱掉|褪下|褪去|摘下|取下|扯下|撕下|撕烂|撕破.{0,8}(?:褪|脱|扯|拿|收)|脱了|摘了|收回|收走|拿走|偷藏|顺走|偷偷带走|悄悄带走|(?:揣进|装进|收进|藏进)(?:口袋|衣袋|袖袋|衣兜|兜|怀里)'
)
_PROSE_COLLECT_RE = re.compile(
    r'收起|收好|揣进|偷藏|装进|收进|顺走|偷偷带走|悄悄带走|藏进|珍藏|收回|收走|拿走|留作纪念|扔掉|丢掉|撕烂|撕破|破损|灌满精液|染满精液|灌注'
)
_SLOT_PROSE_KEYWORDS = {
    'legs': re.compile(r'丝袜|黑丝|白丝|连裤袜|长筒袜|渔网袜|过膝袜|袜子'),
    'panties': re.compile(r'内裤|底裤|丁字裤|三角裤'),
    'bra': re.compile(r'文胸|胸罩|内衣|抹胸'),
    'neck': re.compile(r'颈链|项圈|颈环|项链|丝巾|围巾|吊坠|颈带'),
    'waist_hand': re.compile(r'腕链|手链|手镯|长手套|短手套|手套|束腰|腰封|手铐|臂环'),
    'head_face': re.compile(r'眼罩|头套|面罩|发簪|发饰|耳环|耳坠'),
    'feet': re.compile(r'高跟|凉鞋|拖鞋|脚链|短靴|长靴|单鞋'),
    'outer': re.compile(r'睡裙|睡衣|长裙|短裙|外套|旗袍|连衣裙|西装|衬衫|包臀裙|兔女郎|套装'),
}
_KEEP_SLOT_RE = {
    'feet': re.compile(r'(?:穿回|留着|留下|没脱|不脱|踩着).{0,6}(?:高跟|细高跟|鞋)'),
}

_GARMENT_SHORT_NOUN_TERMS = (
    '长手套', '短手套', '手套', '睡裙', '睡衣', '丝袜', '黑丝', '白丝', '连裤袜', '长筒袜', '渔网袜', '过膝袜',
    '兔女郎', '情趣套装', '旗袍', '连衣裙', '外套', '西装', '衬衫', '长裙', '短裙', '睡袍', '披袍',
    '颈环', '项圈', '颈链', '颈带', '项链', '吊坠', '丝巾',
    '眼罩', '头套', '面罩', '发簪', '耳环', '耳坠',
    '底裤', '内裤', '丁字裤', '文胸', '胸罩', '内衣', '抹胸',
    '腕链', '手链', '手镯', '手串', '木珠', '佛珠', '沉香', '腰封', '束腰', '袖扣',
    '高跟鞋', '高跟', '单鞋', '短靴', '脚链', '手帕', '画册', '茶包', '茶匙', '银匙',
    '戒指', '秘戒', '玉佩', '香囊', '折扇', '钢笔', '胸针', '发夹', '发卡', '书签', '围巾', '披肩', '摆件', '茶具', '香炉',
)
_SHORT_NOUN_GENERIC_SKIP = frozenset({
    '套装', '礼盒', '礼物', '礼品', '物品', '东西', '道具', '专属', '高定', '定制', '无痕', '滴剂', '薄片', '原装',
})
_OTHER_GARMENT_NOUN_RE = re.compile(
    r'外套|大衣|西装|风衣|披肩|披袍|睡袍|开衫|衬衫|裙子|长裙|短裙|裤子|袜子|丝袜|睡裙|手套|眼罩|头套|颈环|项圈|高跟鞋|鞋|内衣|内裤|杯|水|茶|文件|电话|话筒|报价|画稿|纸巾'
)
_ANAPHORA_ITEM_RE = re.compile(r'(?:这|那)(?:件|条|副|双|只|个|款)|它|这东西|那东西')
_DIFF_ITEM_REF_RE = re.compile(r'另一(?:件|条|副|双|只|套|个)|别的|其他(?:那|一)|原本那|原来那|旧的那|自己原本')
_NON_FACTUAL_CLAUSE_RE = re.compile(
    r'(?:想|正想|要不要|计划|考虑|试图|将会|即将|能不能|愿意|想让她|想帮她).{0,6}(?:穿上|换上|戴上|脱下|取下|摘下|收下|接过)|'
    r'昨天|上次|曾经|以前|如果|假如|要是|准备|打算|想要|将要|正要|明天|明晚|改天|下次|回头|等会儿|待会儿|晚点|一会儿|'
    r'回忆|想起|说过|提起|听说|传闻|以为|想象|仿佛|似乎|差点|险些|本想|希望|要她|让她|会收下|将收下|帮我换|给我换|我想|请你|能否|可以吗|[?？]'
)
_GIFT_TEMP_HOLD_RE = re.compile(r'替(?:我|你|他|她)拿|帮(?:我|你|他|她)拿|代拿|先拿着|帮忙拿一下|暂拿')
_GIFT_RETURN_RE = re.compile(r'退还|退回|还给|推了?回|推还|塞回|原封不动.{0,4}推')
_GIFT_PENDING_RE = re.compile(r'暂存|暂留|暂放|暂时|代管|代收|保管|先放|先搁|先存|留在手边|暂且|回头再说|先留在这|先搁这')
_GIFT_REJECT_RE = re.compile(r'拒收|拒绝.{0,6}(?:礼|收|接|拿|换|穿)|不(?:愿|能|肯|想|会|要)?收|不(?:愿|肯|想)?接|没(?:有)?(?:接|收)|未(?:接|收)|拿回去|收回去|别拿|不要这|谢绝')
_GIFT_ACCEPT_RE = re.compile(r'收下|收了|接过|接下|接住|接了过[去来]|接了下来|收了下来|揣进|放进(?:包|抽屉|衣柜)|收入(?:包|怀中)|收进')
_GIFT_RETURN_NEG_RE = re.compile(r'(?:没|未|不|并未|不曾)(?:有|曾)?[^，。；]{0,6}(?:退|推|还|塞)')
_GIFT_RETURN_MOTION_RE = re.compile(r'退回(?:了)?(?:半步|一步|两步|几步|数步|原位|原处|座位|椅|身后|门外|门口|门边|楼梯|屋|房间|客厅|餐厅|车)')
_GIFT_ITEM_REF_RE = re.compile(r'东西|礼物|礼盒|礼品|盒子|袋子|包装|它|这(?:份|本|个|件)|那(?:份|本|个|件)')
_GIFT_WEAR_VERB_RE = re.compile(r'穿上|换上|戴上|套上|穿好|系上|佩戴上|穿了上去|换了上去|戴了上去')
_GIFT_NEG_WEAR_RE = re.compile(r'(?:不|没|没能|没有|未|拒绝|别|不要|不用|不肯|不愿|不想|懒得|等会儿再|回头再|明天再).{0,4}(?:穿|戴|换|套|系)')
_GIFT_REMOVE_VERB_RE = re.compile(r'脱下|脱掉|褪下|褪去|摘下|取下|扯下|撕下|脱了|摘了')
_GIFT_NEG_REMOVE_RE = re.compile(r'(?:不|没|没有|没能|未|拒绝|别|不要|不用|不肯|不愿|不许).{0,4}(?:脱|摘|取|扯|拿走|收走|交出)')
_GIFT_HOLD_REFUSE_RE = re.compile(r'按住(?:盒子|礼盒|袋子|包装|它|衣|裙|袜|手套)|护住|攥紧|压住(?:盒子|礼盒)|先放这儿?|留在这儿?|别拿走|不给(?:你)?拿|没让(?:他|你|徐志北)拿')

_LEASH_ATTACH_RE = re.compile(
    r'(?:扣上|系上|接上|挂上|牵起|拉着|握着|攥着|拽着|牵着).{0,8}(?:牵引带|牵引绳|牵引链|牵引|皮链|细链|链条|项圈链|颈环链)|'
    r'(?:牵引带|牵引绳|牵引链).{0,8}(?:扣在|挂在|系在|接在|连在|拽紧|拉紧|绷紧)'
)
_LEASH_DETACH_RE = re.compile(
    r'(?:解开|松开|卸下|摘下|取下|放开|收起).{0,8}(?:牵引带|牵引绳|牵引链|牵引|皮链|细链|链条|锁扣)|'
    r'(?:牵引带|牵引绳|牵引链).{0,8}(?:解开|卸下|取下|松开|垂落一旁|收起)'
)


def detect_collar_leash_tether(heroine, *, text='', history=None):
    """Return True ONLY when current turn text or immediately preceding same-scene beat shows active tether attachment.

    Detaching terminates immediately. Never creates permanent tether state across scenes.
    """
    chunks = []
    if isinstance(history, list) and history:
        last_item = history[-1]
        if isinstance(last_item, dict):
            chunks.append(str(last_item.get('text') or ''))
        elif isinstance(last_item, str):
            chunks.append(last_item)
    if text:
        chunks.append(str(text))
    combined = '\n'.join(c for c in chunks if c)
    if not combined:
        return False
    # Evaluate ordered attach/detach matches; latest match wins
    tethered = False
    for clause in re.split(r'[，,。；;！!\n]', combined):
        cl = clause.strip()
        if not cl:
            continue
        if any(other in cl or other[1:] in cl for other in save_store.HEROINES if other != heroine):
            continue
        if _NON_FACTUAL_CLAUSE_RE.search(cl) or re.search(r'(?:想|未|不|没|别|试图|能否).{0,5}(?:扣|系|接|挂|拉|牵|解开)', cl):
            continue
        if _LEASH_DETACH_RE.search(cl):
            tethered = False
        elif _LEASH_ATTACH_RE.search(cl):
            if not re.search(r'(?:没|未|不|别|不要)(?:扣|系|接|挂|拉|牵)', cl):
                tethered = True
    return tethered


def _candidate_short_nouns(name):
    base = save_store.strip_wardrobe_channel_tag(name)
    found = []
    for term in _GARMENT_SHORT_NOUN_TERMS:
        if term in base and term not in found:
            found.append(term)
    # 兼容非衣橱礼赠的常见 2 字尾词（受 noun_owners 唯一性约束保护，多礼同赠绝不串号；中文中心语在词尾，不取修饰前缀）
    clean_base = re.sub(r'[（(][^）)]*[）)]', '', base).strip()
    if len(clean_base) >= 4:
        seg = clean_base[-2:]
        if re.fullmatch(r'[\u4e00-\u9fff]{2}', seg) and seg not in _SHORT_NOUN_GENERIC_SKIP and seg not in found:
            found.append(seg)
    return found


def parse_garment_prose_events(
    messages,
    *,
    target_heroine='',
    candidates=None,
    present=None,
    require_name=False,
    player_input='',
):
    """Shared ordered clause-level prose event parser for gifting, trying on, wearing, and removal.

    candidates: list of dicts `{id, name, slot?, source_item_id?, recipient?}`
    Returns dict keyed by candidate id (and ordered `events` list), preserving `message_index` and raw quote.
    Never assigns the same clause evidence to two different candidates.
    """
    cand_list = []
    for idx_c, c in enumerate(candidates or ()):
        if not isinstance(c, dict):
            continue
        cid = str(c.get('id') or f'C-{idx_c}').strip()
        cname = str(c.get('name') or '').strip()
        base_name = save_store.strip_wardrobe_channel_tag(cname)
        cand_list.append({
            'id': cid,
            'source_item_id': str(c.get('source_item_id') or '').strip(),
            'name': cname,
            'base_name': base_name,
            'slot': str(c.get('slot') or '').strip().lower(),
            'recipient': str(c.get('recipient') or target_heroine or '').strip(),
            'short_nouns': _candidate_short_nouns(cname),
        })

    # Precompute which short nouns uniquely identify a candidate for the same recipient
    noun_owners = {}
    for c in cand_list:
        for n in c['short_nouns']:
            noun_owners.setdefault((c['recipient'], n), []).append(c['id'])

    states = {
        c['id']: {
            'id': c['id'],
            'name': c['name'],
            'recipient': c['recipient'],
            'evidence': [],
            'accepted': False,
            'returned': False,
            'rejected': False,
            'pending': False,
            'worn_in_scene': False,
            'final_worn': False,
            'wear_declined': False,
            'removed_in_scene': False,
            'collected_in_scene': False,
            'remove_refused': False,
        }
        for c in cand_list
    }
    claimed_clauses = {}  # (msg_idx, clause_idx, event_kind) -> cid
    all_events = []

    def _abbrev_name_in_clause(base_name, clause):
        # 书面简称：保留前三字与末字，中间至多省去四字（「商业简报摘录夹」→「商业简报夹」）
        if len(base_name) < 5:
            return False
        return bool(re.search(re.escape(base_name[:3]) + r'.{0,4}' + re.escape(base_name[-1]), clause))

    def _match_candidate(clause, who, last_bound_id, *, allow_anaphora=True, event_kind=''):
        """Resolve which candidate this clause refers to, respecting priority and ambiguity guards."""
        if not cand_list:
            return None
        pool = [c for c in cand_list if (not who or not c['recipient'] or c['recipient'] == who)]
        if not pool:
            return None
        if _DIFF_ITEM_REF_RE.search(clause):
            return None
        # Priority 1: explicit item_id / source_item_id
        id_hits = [c for c in pool if any(ref and re.search(r'(?<![A-Za-z0-9_-])' + re.escape(ref) + r'(?![A-Za-z0-9_-])', clause)
                                          for ref in (c['id'], c['source_item_id']))]
        if id_hits:
            return id_hits[0] if len(id_hits) == 1 else None
        # Priority 2: exact full name or stripped base name
        exact_hits = [
            c for c in pool
            if (c['name'] and c['name'] in clause) or (len(c['base_name']) >= 2 and c['base_name'] in clause)
            or _abbrev_name_in_clause(c['base_name'], clause)
        ]
        if len(exact_hits) == 1:
            return exact_hits[0]
        if len(exact_hits) > 1:
            # Prefer longest name match
            exact_hits.sort(key=lambda x: len(x['base_name']), reverse=True)
            if len(exact_hits[0]['base_name']) > len(exact_hits[1]['base_name']):
                return exact_hits[0]
            return None
        # Priority 3: unique short noun (longest match first)
        noun_hits = []
        for c in pool:
            for n in sorted(c['short_nouns'], key=len, reverse=True):
                if n in clause:
                    owners = noun_owners.get((c['recipient'], n), [])
                    if len(owners) == 1:
                        noun_hits.append((len(n), c))
                    else:
                        # Ambiguous short noun across multiple candidates for same heroine!
                        return None
                    break
        if noun_hits:
            noun_hits.sort(key=lambda x: x[0], reverse=True)
            if len(noun_hits) == 1 or noun_hits[0][0] > noun_hits[1][0]:
                return noun_hits[0][1]
            return None
        # If the clause explicitly names a DIFFERENT garment/object (e.g., "脱下外套"), DO NOT fall back to anaphora!
        if _OTHER_GARMENT_NOUN_RE.search(clause):
            return None
        # Priority 4: anaphora / bare verb when unambiguous
        if not allow_anaphora:
            return None
        if last_bound_id:
            lb = next((c for c in pool if c['id'] == last_bound_id), None)
            if lb and (_ANAPHORA_ITEM_RE.search(clause) or re.search(r'(?:穿上|换上|戴上|套上|穿好|脱下|脱掉|摘下|取下|收下|接过)了?[。！!]*$', clause)):
                return lb
        if require_name or len(pool) > 1:
            return None
        single = pool[0]
        if _ANAPHORA_ITEM_RE.search(clause):
            return single
        if event_kind == 'wear' and re.search(r'(?:穿上|换上|戴上|套上|穿好|系上|佩戴上)了?[。！!]*$', clause):
            return single
        if event_kind == 'accept' and re.search(
            r'礼物|礼盒|袋子|盒子|礼品|包装|包裹|木珠|手串|饰品|小物|'
            r'(?:收下|接过|接下)了?[。！!]*$|(?:收下|接过)它|接过来|接了过[去来]|接了下来|收了下来|'
            r'(?:稳妥|小心|轻轻)?(?:收进|收入|放入|放进)(?:掌心|手心|包|手包|内袋|抽屉|怀中)',
            clause,
        ):
            return single
        if event_kind in ('reject', 'return', 'pending', 'remove_refused', 'wear_declined'):
            return single
        return None

    for msg_idx, m in enumerate(messages or ()):
        if not isinstance(m, dict):
            continue
        kind = m.get('kind')
        if kind not in ('action', 'narration', 'dialogue'):
            continue
        speaker = str(m.get('speaker') or '').strip()
        raw_full = re.sub(r'｛([^｜｝]*)｜[^｝]*｝', r'\1', str(m.get('text') or ''))
        # Keep dialogue text for dialogue messages; for action/narration, also extract embedded quotes for refusal/pending check
        embedded_quotes = re.findall(r'“([^”]*)”|「([^」]*)」', raw_full) if kind != 'dialogue' else []
        embedded_quote_texts = [q1 or q2 for q1, q2 in embedded_quotes if (q1 or q2)]
        body_text = raw_full if kind == 'dialogue' else re.sub(r'“[^”]*”|「[^」]*」|\[[^\]]*\]', '', raw_full)

        subject = speaker
        last_bound_id = ''
        clauses = [p.strip() for p in re.split(r'[，,。；;！!\n]', body_text) if p.strip()]
        for c_idx, part in enumerate(clauses):
            names = [h for h in (*save_store.HEROINES, '徐志北', '徐承邺') if h in part or h[1:] in part]
            if kind != 'dialogue' and names:
                first_actor = min(names, key=lambda h: part.index(h[1:]))
                if not subject or not re.search(r'^(?:她|自己|从|把|向|替|给|将|接过|递给|推回|退还|还给|又|再|便|却|就|随即|转身)', part):
                    subject = first_actor
            if kind != 'dialogue' and part.startswith('她'):
                if target_heroine:
                    subject = target_heroine
                elif present is not None and len(present) == 1:
                    subject = present[0]
            if not subject and present is not None and len(present) == 1 and (part.startswith('她') or not names):
                subject = present[0]
            if target_heroine and subject != target_heroine:
                # Player-initiated physical removal/collection in narration/action still counts ONLY if target is present and not refused
                if not (kind != 'dialogue' and subject == '徐志北' and target_heroine in (present or (target_heroine,))):
                    continue
            if present is not None and target_heroine and target_heroine not in present:
                continue

            actor_who = target_heroine or subject
            if not target_heroine and subject == '徐志北':
                named_h = [h for h in save_store.HEROINES if h in part or h[1:] in part]
                if len(named_h) == 1:
                    actor_who = named_h[0]
                elif present is not None and len(present) == 1:
                    actor_who = present[0]
            is_non_factual = bool(_NON_FACTUAL_CLAUSE_RE.search(part))

            # Refusal / hold-back / pending / return checks (allowed in dialogue AND narration/action)
            if _GIFT_HOLD_REFUSE_RE.search(part) or (not is_non_factual and _GIFT_NEG_REMOVE_RE.search(part)):
                cand = _match_candidate(part, actor_who, last_bound_id, event_kind='remove_refused')
                if cand:
                    st_c = states[cand['id']]
                    st_c['remove_refused'] = True
                    st_c['evidence'].append({'message_index': msg_idx, 'clause_index': c_idx, 'quote': part[:160], 'event': 'remove_refused'})
                    all_events.append({'message_index': msg_idx, 'clause_index': c_idx, 'item_id': cand['id'], 'event': 'remove_refused', 'quote': part[:160]})
                    last_bound_id = cand['id']
                continue

            if _GIFT_TEMP_HOLD_RE.search(part):
                # Only treat as unaccepted temp-hold if she has NOT already accepted/worn the gift and is not asking protagonist to hold a piece for her
                if not re.search(r'(?:递给你|交给你|替(?:她|我)拿|帮(?:她|我)拿)', part):
                    cand = _match_candidate(part, actor_who, last_bound_id, event_kind='pending')
                    if cand and not (states[cand['id']]['accepted'] or states[cand['id']]['worn_in_scene']):
                        st_c = states[cand['id']]
                        st_c['pending'] = True
                        st_c['evidence'].append({'message_index': msg_idx, 'clause_index': c_idx, 'quote': part[:160], 'event': 'pending'})
                        all_events.append({'message_index': msg_idx, 'clause_index': c_idx, 'item_id': cand['id'], 'event': 'pending', 'quote': part[:160]})
                        last_bound_id = cand['id']
                continue

            if _GIFT_NEG_WEAR_RE.search(part):
                cand = _match_candidate(part, actor_who, last_bound_id, event_kind='wear_declined')
                if cand:
                    st_c = states[cand['id']]
                    st_c['wear_declined'] = True
                    st_c['evidence'].append({'message_index': msg_idx, 'clause_index': c_idx, 'quote': part[:160], 'event': 'wear_declined'})
                    all_events.append({'message_index': msg_idx, 'clause_index': c_idx, 'item_id': cand['id'], 'event': 'wear_declined', 'quote': part[:160]})
                    last_bound_id = cand['id']
                continue

            if _GIFT_REJECT_RE.search(part):
                if not is_non_factual:
                    cand = _match_candidate(part, actor_who, last_bound_id, event_kind='reject')
                    if cand:
                        st_c = states[cand['id']]
                        st_c['rejected'] = True
                        st_c['evidence'].append({'message_index': msg_idx, 'clause_index': c_idx, 'quote': part[:160], 'event': 'rejected'})
                        all_events.append({'message_index': msg_idx, 'clause_index': c_idx, 'item_id': cand['id'], 'event': 'rejected', 'quote': part[:160]})
                        last_bound_id = cand['id']
                continue

            if _GIFT_RETURN_RE.search(part) and not _GIFT_RETURN_NEG_RE.search(part.replace('原封不动', '')):
                # 「退回半步」等位移不是退礼；送礼人自己的动作须点明物品指代才算退回
                if not is_non_factual and not _GIFT_RETURN_MOTION_RE.search(part) \
                        and not (subject == '徐志北' and not _GIFT_ITEM_REF_RE.search(part)
                                 and not any(c['name'] and c['name'] in part for c in cand_list)):
                    cand = _match_candidate(part, actor_who, last_bound_id, event_kind='return')
                    if cand:
                        st_c = states[cand['id']]
                        st_c['returned'] = True
                        st_c['evidence'].append({'message_index': msg_idx, 'clause_index': c_idx, 'quote': part[:160], 'event': 'returned'})
                        all_events.append({'message_index': msg_idx, 'clause_index': c_idx, 'item_id': cand['id'], 'event': 'returned', 'quote': part[:160]})
                        last_bound_id = cand['id']
                continue

            if _GIFT_PENDING_RE.search(part):
                if not re.search(r'昨天|上次|曾经|如果|假如|[?？]', part):
                    cand = _match_candidate(part, actor_who, last_bound_id, event_kind='pending')
                    if cand:
                        st_c = states[cand['id']]
                        st_c['pending'] = True
                        st_c['evidence'].append({'message_index': msg_idx, 'clause_index': c_idx, 'quote': part[:160], 'event': 'pending'})
                        all_events.append({'message_index': msg_idx, 'clause_index': c_idx, 'item_id': cand['id'], 'event': 'pending', 'quote': part[:160]})
                        last_bound_id = cand['id']
                continue

            # Dialogue cannot complete physical wear/accept/remove actions
            if kind == 'dialogue' or is_non_factual:
                continue
            if re.search(r'看见|听见|目睹|谈及|说起|提到|答应|告诉|提醒|声称|(?:看着|望着|看向|盯着|注视|催促|劝|要求|请|让)(?:她|他|.{0,4}(?:知韫|婉青|念薇|志北|承邺))', part):
                continue

            # Physical wear action (subject must be the heroine herself, or she puts it on)
            if _GIFT_WEAR_VERB_RE.search(part) and (not target_heroine or subject == target_heroine):
                cand = _match_candidate(part, actor_who, last_bound_id, event_kind='wear')
                ckey = (msg_idx, c_idx, 'wear')
                if cand and ckey not in claimed_clauses:
                    claimed_clauses[ckey] = cand['id']
                    st_c = states[cand['id']]
                    st_c['accepted'] = True
                    st_c['worn_in_scene'] = True
                    st_c['final_worn'] = True
                    st_c['evidence'].append({'message_index': msg_idx, 'clause_index': c_idx, 'quote': part[:160], 'event': 'worn'})
                    all_events.append({'message_index': msg_idx, 'clause_index': c_idx, 'item_id': cand['id'], 'event': 'worn', 'quote': part[:160]})
                    last_bound_id = cand['id']
                continue

            # Physical removal / collect action
            if _GIFT_REMOVE_VERB_RE.search(part) or _PROSE_UNEQUIP_VERB_RE.search(part):
                cand = _match_candidate(part, actor_who, last_bound_id, allow_anaphora=bool(last_bound_id or _ANAPHORA_ITEM_RE.search(part)), event_kind='remove')
                ckey = (msg_idx, c_idx, 'remove')
                if cand and ckey not in claimed_clauses:
                    keep_rx = _KEEP_SLOT_RE.get(cand['slot'])
                    if not (keep_rx and keep_rx.search(part)):
                        claimed_clauses[ckey] = cand['id']
                        st_c = states[cand['id']]
                        st_c['final_worn'] = False
                        st_c['removed_in_scene'] = True
                        if _PROSE_COLLECT_RE.search(part):
                            st_c['collected_in_scene'] = True
                        ev_name = 'collected' if st_c['collected_in_scene'] else 'removed'
                        st_c['evidence'].append({'message_index': msg_idx, 'clause_index': c_idx, 'quote': part[:160], 'event': ev_name})
                        all_events.append({'message_index': msg_idx, 'clause_index': c_idx, 'item_id': cand['id'], 'event': ev_name, 'quote': part[:160]})
                        last_bound_id = cand['id']
                continue

            # Physical accept action
            if _GIFT_ACCEPT_RE.search(part) and (not target_heroine or subject == target_heroine):
                cand = _match_candidate(part, actor_who, last_bound_id, event_kind='accept')
                ckey = (msg_idx, c_idx, 'accept')
                if cand and ckey not in claimed_clauses:
                    claimed_clauses[ckey] = cand['id']
                    st_c = states[cand['id']]
                    st_c['accepted'] = True
                    st_c['evidence'].append({'message_index': msg_idx, 'clause_index': c_idx, 'quote': part[:160], 'event': 'accepted'})
                    all_events.append({'message_index': msg_idx, 'clause_index': c_idx, 'item_id': cand['id'], 'event': 'accepted', 'quote': part[:160]})
                    last_bound_id = cand['id']
                continue

        # Also inspect embedded quotes inside narration/action for explicit hold/refusal (e.g. 她按住盒子说“先放这儿”)
        if embedded_quote_texts and (not target_heroine or subject == target_heroine or speaker == target_heroine):
            actor_q = target_heroine or subject or speaker
            for qtxt in embedded_quote_texts:
                if _GIFT_HOLD_REFUSE_RE.search(qtxt) or _GIFT_NEG_REMOVE_RE.search(qtxt):
                    cand = _match_candidate(qtxt, actor_q, last_bound_id, event_kind='remove_refused')
                    if cand:
                        states[cand['id']]['remove_refused'] = True
                        states[cand['id']]['evidence'].append({'message_index': msg_idx, 'clause_index': -1, 'quote': qtxt[:160], 'event': 'remove_refused'})
                elif _GIFT_PENDING_RE.search(qtxt) or _GIFT_TEMP_HOLD_RE.search(qtxt):
                    cand = _match_candidate(qtxt, actor_q, last_bound_id, event_kind='pending')
                    if cand:
                        states[cand['id']]['pending'] = True
                        states[cand['id']]['evidence'].append({'message_index': msg_idx, 'clause_index': -1, 'quote': qtxt[:160], 'event': 'pending'})
                elif _GIFT_REJECT_RE.search(qtxt):
                    cand = _match_candidate(qtxt, actor_q, last_bound_id, event_kind='reject')
                    if cand:
                        states[cand['id']]['rejected'] = True
                        states[cand['id']]['evidence'].append({'message_index': msg_idx, 'clause_index': -1, 'quote': qtxt[:160], 'event': 'rejected'})

    return {'items': states, 'events': all_events}


def sync_wardrobe_removal_from_prose(
    state,
    *,
    player_input='',
    messages=None,
    active_cast=None,
    present_actors=None,
    keepsake_adds=None,
    clock_str='',
    location='',
):
    """Deterministically sync wardrobe unequip/retire using actual prose outcomes (never player request alone when messages exist)."""
    if not isinstance(state, dict):
        return []
    cast_scope = present_actors if present_actors is not None else active_cast
    heroines = [h for h in (cast_scope or ()) if h in save_store.HEROINES]
    if not heroines:
        return []
    notes = []

    # Build candidates from currently equipped wardrobe items for heroines in room
    all_cands = []
    eq_by_id = {}
    for h in heroines:
        for e in get_heroine_equipped_wardrobe_items(state, h):
            wi = e['item']
            if wi['id'] in eq_by_id:
                continue
            eq_by_id[wi['id']] = (h, e['slot'], wi)
            all_cands.append({
                'id': wi['id'],
                'source_item_id': str(wi.get('source_item_id') or ''),
                'name': wi['name'],
                'slot': e['slot'],
                'recipient': h,
            })

    # Parse actual prose events if messages are provided
    prose_parsed = None
    if messages is not None:
        prose_parsed = parse_garment_prose_events(
            messages,
            candidates=all_cands,
            present=heroines,
            require_name=False,
            player_input=player_input,
        )

    # 1. If Stage 2 added a keepsake matching a heroine's worn wardrobe item, verify unambiguously before retiring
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
        kbase = save_store.strip_wardrobe_channel_tag(kname)
        kkind = str(ks.get('kind') or '').strip().lower()
        eq_items = get_heroine_equipped_wardrobe_items(state, owner)
        # Deduplicate multi-slot items
        dedup_eq = []
        seen_eq_ids = set()
        for e in eq_items:
            wid = e['item']['id']
            if wid not in seen_eq_ids:
                seen_eq_ids.add(wid)
                dedup_eq.append(e)
        # Priority 1: exact / base name match
        name_matches = []
        for e in dedup_eq:
            wi = e['item']
            wbase = save_store.strip_wardrobe_channel_tag(wi['name'])
            if kname and (kname in wi['name'] or wi['name'] in kname or (kbase and (kbase in wbase or wbase in kbase))):
                name_matches.append(wi)
        matched = None
        matched_via_slot_fallback = False
        if len(name_matches) == 1:
            matched = name_matches[0]
        elif not name_matches:
            # Priority 2: slot match ONLY when unambiguous (strictly 1 equipped item in those slots)
            allowed_slots = ks_kind_to_slots.get(kkind, ())
            slot_matches = [e['item'] for e in dedup_eq if e['slot'] in allowed_slots]
            if len(slot_matches) == 1:
                matched = slot_matches[0]
                matched_via_slot_fallback = True
        if matched:
            # Respect explicit prose refusal if messages are present; for slot fallback also require prose removal/collection evidence
            if prose_parsed is not None:
                st_m = (prose_parsed.get('items') or {}).get(matched['id']) or {}
                if st_m.get('remove_refused') or st_m.get('rejected') or st_m.get('pending'):
                    continue
                if matched_via_slot_fallback and not (st_m.get('removed_in_scene') or st_m.get('collected_in_scene')):
                    continue
            remove_owned_wardrobe_item(state, owner, matched['id'], mark_retired=True)
            notes.append({'kind': 'wardrobe', 'level': 'info', 'text': f"🎀 已从{owner}衣橱移出并收入珍藏：「{matched['name']}」"})

    # 2. When actual turn messages exist, ONLY sync removal/collection proven by prose messages (never player request alone!)
    if prose_parsed is not None:
        for wid, st_w in (prose_parsed.get('items') or {}).items():
            if wid not in eq_by_id:
                continue
            h, sl, wi = eq_by_id[wid]
            # Still exists in wardrobe?
            if not find_wardrobe_owned_item(state, h, wid):
                continue
            if st_w.get('remove_refused') or st_w.get('pending'):
                continue
            if not st_w.get('removed_in_scene'):
                continue
            if st_w.get('final_worn'):
                continue
            if st_w.get('collected_in_scene'):
                remove_owned_wardrobe_item(state, h, wid, mark_retired=True)
                notes.append({'kind': 'wardrobe', 'level': 'info', 'text': f"👗 已从{h}身上褪下并移出衣橱：「{wi['name']}」"})
            else:
                unequip_wardrobe_item_by_id(state, h, wid)
                notes.append({'kind': 'wardrobe', 'level': 'info', 'text': f"👗 {h}已褪下「{wi['name']}」（收回衣橱）"})
        return notes

    # 3. Legacy direct call without messages (e.g. isolated unit test passing narration in player_input)
    text = str(player_input or '').strip()
    if not text or not _PROSE_UNEQUIP_VERB_RE.search(text):
        return notes
    if _NON_FACTUAL_CLAUSE_RE.search(text) or _GIFT_HOLD_REFUSE_RE.search(text) or _GIFT_NEG_REMOVE_RE.search(text):
        return notes
    wants_collect = bool(_PROSE_COLLECT_RE.search(text))
    for h in heroines:
        if len(heroines) > 1 and h not in text:
            continue
        eq_items = get_heroine_equipped_wardrobe_items(state, h)
        seen_ids = set()
        for e in eq_items:
            wi = e['item']
            if wi['id'] in seen_ids:
                continue
            seen_ids.add(wi['id'])
            sl = e['slot']
            keep_rx = _KEEP_SLOT_RE.get(sl)
            if keep_rx and keep_rx.search(text):
                continue
            slot_rx = _SLOT_PROSE_KEYWORDS.get(sl)
            hit_name = bool(wi['name'] and (wi['name'] in text or save_store.strip_wardrobe_channel_tag(wi['name']) in text))
            hit_slot = bool(slot_rx and slot_rx.search(text))
            if not (hit_name or hit_slot):
                continue
            if re.search(r'(?:别|不要|不用|没|不许)(?:脱|摘|取|扯|收)', text):
                continue
            if wants_collect:
                remove_owned_wardrobe_item(state, h, wi['id'], mark_retired=True)
                notes.append({'kind': 'wardrobe', 'level': 'info', 'text': f"👗 已从{h}身上褪下并移出衣橱：「{wi['name']}」"})
            else:
                unequip_wardrobe_item_by_id(state, h, wi['id'])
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
    change_opportunity=True,
    active_cast=None,
    room_actors=None,
):
    """Deterministic daily outfit rotation + tasteful heroine auto-wear of gifted wardrobe items.

    - `rotation_enabled` and `auto_gift_wear_enabled` operate independently.
    - Separates candidate selection from applying on an actual changing opportunity (`change_opportunity`).
    - Cleaning yesterday's auto-gifted item verifies actual equipped ID & pinned flag (never unequips a newer item B).
    - Never completes background first-wear (`worn_count == 0`) for boldness >= 2 items, and never assumes home == locked_private.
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
    changed = {}

    for hname in save_store.HEROINES:
        hp = h_pools.get(hname) if isinstance(h_pools.get(hname), dict) else {}
        outer_list = list(hp.get('outer') or [])
        home_list = list(hp.get('home') or [])
        entry = daily_map.get(hname)
        if not isinstance(entry, dict):
            entry = save_store.default_daily_outfit()[hname]
            daily_map[hname] = entry

        if isinstance(change_opportunity, dict):
            can_change = bool(change_opportunity.get(hname, True))
        else:
            can_change = bool(change_opportunity)

        prev_day = int(entry.get('day') or 0)
        applied_day = int(entry.get('applied_day') or prev_day)
        day_advanced = bool(prev_day > 0 and prev_day != day_num)
        needs_apply = bool(force or applied_day != day_num or not (entry.get('outer_id') and entry.get('home_id')))

        # 1) Candidate selection & base daily outfit rotation (independent of auto_gift_wear_enabled)
        if not rotation_enabled:
            o0 = outer_list[0]['id'] if outer_list else ''
            h0 = home_list[0]['id'] if home_list else ''
            if can_change and (entry.get('outer_id') != o0 or entry.get('home_id') != h0):
                entry['outer_id'] = o0
                entry['home_id'] = h0
                entry['announced_key'] = ''
            entry['candidate_day'] = 0
            entry['candidate_outer_id'] = ''
            entry['candidate_home_id'] = ''
        elif needs_apply:
            # Compute deterministic candidates for `day_num` if not yet computed for this day
            if force or int(entry.get('candidate_day') or 0) != day_num or not (entry.get('candidate_outer_id') and entry.get('candidate_home_id')):
                rec_out = list(entry.get('recent_outer') or [])
                rec_home = list(entry.get('recent_home') or [])
                picked_out = _pick_daily_set(outer_list, rec_out, f'daily-out:{day_num}:{hname}')
                picked_home = _pick_daily_set(home_list, rec_home, f'daily-home:{day_num}:{hname}')
                entry['candidate_day'] = day_num
                entry['candidate_outer_id'] = picked_out['id'] if picked_out else ''
                entry['candidate_home_id'] = picked_home['id'] if picked_home else ''

            # Only actually switch outfit when this heroine has a valid changing opportunity (or initializing from day 0)
            if can_change or prev_day == 0:
                cand_out = str(entry.get('candidate_outer_id') or '').strip()
                cand_home = str(entry.get('candidate_home_id') or '').strip()
                if cand_out:
                    entry['outer_id'] = cand_out
                    rec_out = [x for x in (entry.get('recent_outer') or []) if x != cand_out] + [cand_out]
                    entry['recent_outer'] = rec_out[-3:]
                if cand_home:
                    entry['home_id'] = cand_home
                    rec_home = [x for x in (entry.get('recent_home') or []) if x != cand_home] + [cand_home]
                    entry['recent_home'] = rec_home[-3:]
                entry['candidate_day'] = 0
                entry['candidate_outer_id'] = ''
                entry['candidate_home_id'] = ''
                entry['announced_key'] = ''

        # If heroine has NO changing opportunity right now (e.g., continuous midnight scene),
        # keep applied_day & day at previous day so she WILL still change at the next valid opportunity!
        if (not can_change) and prev_day > 0 and prev_day != day_num:
            changed[hname] = {
                'outer_id': entry.get('outer_id', ''),
                'home_id': entry.get('home_id', ''),
                'auto_gifted_name': entry.get('auto_gifted_name', ''),
                'deferred': True,
            }
            continue

        # Already settled for this day (and not forced)
        if (not force) and applied_day == day_num and prev_day == day_num and entry.get('outer_id') and entry.get('home_id'):
            changed[hname] = {
                'outer_id': entry.get('outer_id', ''),
                'home_id': entry.get('home_id', ''),
                'auto_gifted_name': entry.get('auto_gifted_name', ''),
                'deferred': False,
            }
            continue

        entry['day'] = day_num
        entry['applied_day'] = day_num

        # 2) Clean yesterday's auto-gifted item safely (independent of rotation_enabled!)
        prev_auto_id = str(entry.get('auto_gifted_id') or '').strip()
        if prev_auto_id and (day_advanced or applied_day != day_num):
            w_box_prev = _get_heroine_wardrobe_box(state, hname)
            eq_prev = w_box_prev.get('equipped') or {}
            prev_still_equipped = any(eq_prev.get(s) == prev_auto_id for s in save_store.WARDROBE_SLOTS)
            prev_item = find_wardrobe_owned_item(state, hname, prev_auto_id)
            if prev_still_equipped and prev_item and not bool(prev_item.get('pinned')):
                # Unequip ONLY this exact item instance (never disturbing another item B in the same slot!)
                unequip_wardrobe_item_by_id(state, hname, prev_auto_id)
            # Always clear ephemeral auto_gifted markers (if A was replaced by B or pinned by player, B/A stays intact!)
            entry['auto_gifted_id'] = ''
            entry['auto_gifted_name'] = ''
            entry['auto_gifted_announced'] = False
        elif prev_auto_id:
            clear_stale_wardrobe_notices(state, hname)

        # 3) Independent proactive gifted wear on day advance with valid changing opportunity
        if auto_gift_wear_enabled and prev_day > 0 and (day_advanced or applied_day != day_num):
            w_box = _get_heroine_wardrobe_box(state, hname)
            owned = w_box.get('owned') or []
            equipped = w_box.get('equipped') or {}
            owned_by_id = {x.get('id'): x for x in owned if isinstance(x, dict) and x.get('id')}
            pinned_slots = {
                sl for sl, eq_id in equipped.items()
                if eq_id and bool((owned_by_id.get(eq_id) or {}).get('pinned'))
            }
            aff = int((panels.get(hname) or {}).get('好感', 0) or 0)
            scene_ctx = evaluate_heroine_wear_scene(
                state, hname, root=root, active_cast=active_cast, room_actors=room_actors,
            )
            # Determine actual privacy for this heroine (NEVER assume home_loc == locked_private!)
            if scene_ctx['in_player_room']:
                h_priv = scene_ctx['effective_privacy']
                can_wear_private = scene_ctx['is_private_with_player']
            else:
                h_priv = 'open_public'
                can_wear_private = False

            eligible_daily = []
            eligible_sensitive = []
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
                layer = str(wm.get('layer') or 'outer')
                concealable = bool(wm.get('concealable', layer == 'under'))
                public_ok = bool(wm.get('public_ok', bold <= 1 or (layer == 'under' and concealable)))
                worn_cnt = int(wi.get('worn_count') or 0)

                pw = entry.get('pending_wear') or {}
                is_concierge_pw = bool(pw.get('item_id') == wi['id'] and pw.get('source') == 'concierge')
                if pw.get('item_id') == wi['id'] and not is_concierge_pw and not has_explicit_rewear_arrangement(state, hname, wi, scene_ctx=scene_ctx):
                    continue
                if bold <= 1 and public_ok and (aff >= 50 or is_concierge_pw):
                    eligible_daily.append(wi)
                elif bold >= 2:
                    # Rule: background calendar NEVER completes first-wear of boldness >= 2 items unless concierge secret_parcel explicitly booked private wear!
                    if not is_concierge_pw and (worn_cnt < 1 or not can_wear_private or not has_explicit_rewear_arrangement(state, hname, wi, scene_ctx=scene_ctx)):
                        continue
                    if is_concierge_pw and not (can_wear_private or (public_ok and not scene_ctx['in_player_room'])):
                        continue
                    # Sensitive outer / non-public items require actual privacy (never open_public banquet!)
                    if (not public_ok) and (not can_wear_private):
                        continue
                    # Concealable under-layer in public still needs a changing opportunity & not mid-public-room
                    if scene_ctx['in_player_room'] and not can_wear_private:
                        continue
                    gate = evaluate_wardrobe_wear_gate(state, hname, wi, privacy=h_priv, in_story=True)
                    if is_concierge_pw or gate.get('story_stance') in ('willing', 'flustered_comply'):
                        eligible_sensitive.append(wi)

            # Separate "whether to pick a gift today" from "which eligible gift to pick"
            all_eligible = []
            if eligible_sensitive:
                all_eligible.extend(eligible_sensitive)
            if eligible_daily:
                all_eligible.extend(eligible_daily)

            chosen_gift = None
            if all_eligible:
                threshold = 0.40 if eligible_sensitive else 0.35
                roll_v = _det_roll_float(f'auto-gift:{day_num}:{hname}')
                if roll_v < threshold:
                    # Prioritize pending_wear candidate if eligible, else deterministic pick across combined eligible list
                    pw = entry.get('pending_wear') if isinstance(entry.get('pending_wear'), dict) else None
                    pw_id = str((pw or {}).get('item_id') or '').strip()
                    pw_match = next((x for x in all_eligible if x.get('id') == pw_id), None) if pw_id else None
                    if pw_match is not None:
                        chosen_gift = pw_match
                    else:
                        idx_g = int(_det_roll_float(f'auto-gift-pick:{day_num}:{hname}') * len(all_eligible)) % len(all_eligible)
                        chosen_gift = all_eligible[idx_g]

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
            'deferred': False,
        }
    return changed


def _extract_quoted_clauses(msg):
    kind = msg.get('kind')
    raw = re.sub(r'｛([^｜｝]*)｜[^｝]*｝', r'\1', str(msg.get('text') or '')).strip()
    if not raw:
        return []
    if kind == 'dialogue':
        return [raw]
    qs = []
    for q1, q2 in re.findall(r'“([^”]*)”|「([^」]*)」', raw):
        q = (q1 or q2).strip()
        if q:
            qs.append(q)
    return qs


_WF_PREF_RE = re.compile(
    r'(?:腕口|袖口|手套|长手套|肩带|细带|裙摆|裙长|衣长|领口|腰身|尺寸|这截|长的那截|这副|这条|这件).{0,10}(?:太长|有点长|长了|碍事|太紧|偏紧|偏长|太短|有点滑|滑下来|不方便|不好握笔|改短|短到腕骨|短一截)|'
    r'(?:保留.{0,8}改短|短到腕骨|腕口太长|肩带有点长|长的那截碍事|替我往上调一格)'
)
_WF_PREF_REVOKE_RE = re.compile(
    r'(?:不用改了|不用另做|不用折腾|算了.{0,8}(?:原|这样|不改|不用)|原来的(?:挺好|就行|刚刚好)|不用做短款|以后别提改|改主意了)'
)
_WF_SELF_ADJUST_RE = re.compile(
    r'(?:卷短|卷起|折短|折起|挽起|挽短).{0,8}(?:手套|腕口|袖口|一截)|(?:手套|腕口|袖口).{0,8}(?:卷短|卷起|折短|挽起)'
)
_WF_TEMP_HOLD_GIVE_RE = re.compile(
    r'(?:把(?:右手|左手|一只|那只|单只).{0,8}递给(?:你|徐志北)|递给(?:你|徐志北).{0,8}(?:一只|右手|左手|手套)|替(?:我|她)拿一下|先帮(?:我|她)拿着)'
)
_WF_TEMP_HOLD_RETURN_RE = re.compile(
    r'(?:还给(?:了)?她|递还给(?:了)?|接回(?:了)?(?:手套|右手|左手|那只)|戴回(?:了)?(?:手套|右手|左手|那只)|收回(?:了)?那只)'
)
_WF_ARR_DEFER_RE = re.compile(
    r'(?:等人(?:都)?走了.{0,6}(?:叫你|找你|再换|再穿)|(?:散会后|等只剩我们).{0,8}(?:叫你|找你|再换|再穿|给你看)|下次(?:在画室|到画室|独处|见面).{0,8}(?:再戴|再穿|再换|给你看)|今晚.{0,6}(?:再换|再穿|叫你))'
)
_WF_ARR_EXPLICIT_RE = re.compile(
    r'(?:下次(?:在画室|到画室|独处).{0,8}(?:我(?:就)?戴|我(?:就)?穿|直接穿|再戴这|再穿这)|等人(?:都)?走了.{0,8}(?:我换上|我穿给你看|我直接换))'
)
_WF_ARR_REVOKE_RE = re.compile(
    r'(?:不(?:想|愿|再)?(?:穿|换|戴)(?:这|那|了)|今晚不换了|不换了|算了.{0,6}(?:改天|下次不|别穿|不戴)|以后(?:别|不)提.{0,6}(?:穿|戴|换)|取消.{0,4}(?:约定|安排))'
)
_WF_REVEAL_CONFIRM_RE = re.compile(
    r'(?:就是你送(?:我)?的|穿(?:了|着|的(?:是)?)你送(?:我)?的|是你送(?:我)?的那双|我穿的那双是你送的)'
)


def _confirmed_wear_disclosure(quote):
    # A question followed by an answer is common. Only the affirmative sentence counts.
    for sentence in re.findall(r'[^。！？!?；;\n]+[。！？!?；;]?', quote):
        if (_WF_REVEAL_CONFIRM_RE.search(sentence) and not _NON_FACTUAL_CLAUSE_RE.search(sentence)
                and not re.search(r'不|没|未|别|猜|难道|哪有|并非|假装|也许|可能|吗|么|若是', sentence)):
            return True
    return False


_WF_REVEAL_DECLINE_RE = re.compile(
    r'(?:别在桌子底下找答案|你有别的意见就记在末页|现在谈正事|别问了|不谈这个|穿哪双我自己挑|少打听)'
)
_WF_TOUCH_CONTACT_RE = re.compile(
    r'(?:指尖.{0,10}(?:脚踝|小腿|丝袜|丝料|手腕|指节|肩带)|碰到.{0,8}(?:脚踝|小腿|裤脚|丝袜|丝料)|轻抚.{0,6}(?:脚踝|丝袜|丝料)|隔着.{0,6}(?:丝料|薄纱|真丝|黑丝))'
)
_WF_ROBE_COVER_RE = re.compile(r'睡袍.{0,8}(?:系着|披着|裹着|拢回|合拢)|披着.{0,4}睡袍|把.{0,4}袍领.{0,6}(?:拨开|拢回|系紧)')
_WF_STRAP_OPEN_RE = re.compile(r'肩带有点长|细带滑下来|替我往上调一格|帮我调.{0,4}肩带')
_WF_INTERRUPT_RE = re.compile(r'敲门|门外.{0,6}(?:脚步|声音|人|响)|有人来|推门|打断|拢回袍领|系回袍领|退开')


def _match_owned_item_for_followup(owned_list, text_blob, *, prefer_equipped_ids=None, op_item_id=''):
    if not owned_list:
        return None
    if op_item_id:
        hit = next((x for x in owned_list if x.get('id') == op_item_id or x.get('source_item_id') == op_item_id), None)
        if hit:
            return hit
    eq_set = set(prefer_equipped_ids or ())
    scored = []
    for wi in owned_list:
        if not isinstance(wi, dict) or not wi.get('id'):
            continue
        name = str(wi.get('name') or '')
        base = save_store.strip_wardrobe_channel_tag(name)
        score = 0
        if name and name in text_blob:
            score = 100
        elif base and len(base) >= 2 and base in text_blob:
            score = 90
        else:
            for noun in _candidate_short_nouns(name):
                if noun in text_blob:
                    score = max(score, 50 + len(noun))
            sl = str(((wi.get('wardrobe') or {}).get('slot')) or '')
            if score == 0:
                if sl == 'waist_hand' and re.search(r'腕口|手套|长手套|短手套|指节|右手|左手', text_blob):
                    score = 40
                elif sl == 'legs' and re.search(r'丝袜|黑丝|脚踝|裙摆|这双|那双|丝料', text_blob):
                    score = 40
                elif sl == 'outer' and re.search(r'睡裙|肩带|细带|真丝|这条|那条', text_blob):
                    score = 40
        if score > 0:
            if wi['id'] in eq_set and re.search(r'身上|正穿|正戴|穿着的|戴着的', text_blob):
                score += 5
            scored.append((score, wi))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    # Require unambiguous winner when top two have identical score on different items
    if len(scored) >= 2 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]


def settle_wardrobe_followups(
    state,
    mem_store,
    *,
    messages=None,
    player_input='',
    present_actors=None,
    location='',
    clock=None,
    current_round=1,
    moved=False,
    interrupted=False,
    gifts=None,
    op=None,
    defer_anchor_ops=False,
):
    """Settle grounded per-instance wardrobe follow-ups (preference, arrangement, reveal, temp_hold, overlay).

    - Uses existing `record_memory_turn` with `topic_key` & `known_by` (never pollutes RELATION_TOPICS).
    - Never creates shared memory from purchase alone, `preferred_by`, player guess, or passive Lv.
    - Immediately invalidates revoked/interrupted cues and clears ephemeral overlays on departure/interruption.
    - When `defer_anchor_ops=True`, returns `(anchor_ops_batch, backfill_fn)` so caller merges into a single `record_memory_turn()`.
    """
    if not isinstance(state, dict):
        return ([], lambda _ms: None) if defer_anchor_ops else mem_store
    present = [h for h in (present_actors or ()) if h in save_store.HEROINES]
    clk = clock if isinstance(clock, dict) else ((state.get('lifecycle') or {}).get('clock') or {})
    day_num = max(1, int(clk.get('day') or 1))
    time_str = str(clk.get('time') or '')
    msgs = list(messages or ())
    full_prose = '\n'.join(str(m.get('text') or '') for m in msgs if isinstance(m, dict))
    scene_interrupted = bool(interrupted or _WF_INTERRUPT_RE.search(full_prose))
    anchor_ops_batch = []
    known_by_batch = ['徐志北'] + list(present)

    # Clear ephemeral scene_overlay / touch_occurred on departure or interruption across all heroines
    for h in save_store.HEROINES:
        box = _get_heroine_wardrobe_box(state, h)
        eq_ids = {
            str(box['equipped'].get(s) or '').strip()
            for s in save_store.WARDROBE_SLOTS
            if str(box['equipped'].get(s) or '').strip() and str(box['slot_state'].get(s) or 'intact') != 'removed'
        }
        in_scene_now = h in present
        for wi in (box.get('owned') or ()):
            if not isinstance(wi, dict):
                continue
            fu = wi.get('followup')
            if not isinstance(fu, dict):
                continue
            if moved or scene_interrupted or (not in_scene_now) or (wi['id'] not in eq_ids):
                if 'scene_overlay' in fu:
                    fu.pop('scene_overlay', None)
                if isinstance(fu.get('reveal'), dict) and fu['reveal'].get('touch_occurred'):
                    fu['reveal']['touch_occurred'] = False
            if (scene_interrupted and in_scene_now) or moved or not in_scene_now:
                if isinstance(fu.get('scene_overlay'), dict):
                    fu['scene_overlay']['strap_adjust_open'] = False
                if isinstance(fu.get('arrangement'), dict) and ((scene_interrupted and in_scene_now) or fu['arrangement'].get('context') == 'after_guests'):
                    fu['arrangement']['interrupted'] = True
            if not fu:
                wi.pop('followup', None)

    if not present or not msgs:
        return ([], lambda _ms: None) if defer_anchor_ops else mem_store

    # Mark protagonist_knows_worn when protagonist witnessed wear during this turn's gift / equip_wardrobe
    op_dict = op if isinstance(op, dict) else {}
    op_item_id = str(op_dict.get('item_id') or '').strip()
    for g in (gifts or ()):
        if not isinstance(g, dict):
            continue
        rec = str(g.get('recipient') or '').strip()
        if rec in present and g.get('transferred') and (g.get('final_worn') or g.get('worn_in_scene')):
            box_g = _get_heroine_wardrobe_box(state, rec)
            matches = [x for x in box_g['owned'] if x.get('id') == g.get('wardrobe_item_id') or (not g.get('wardrobe_item_id') and x.get('source_item_id') == g.get('item_id'))]
            if not matches:
                matches = [x for x in box_g['owned'] if x.get('name') == g.get('item_name')]
            hit_g = matches[0] if len(matches) == 1 else None
            if hit_g is not None:
                fu = hit_g.setdefault('followup', {})
                rev = fu.setdefault('reveal', {
                    'protagonist_knows_worn': False, 'source_revealed': False,
                    'touch_occurred': False, 'declined_discuss': False, 'day': day_num, 'round': current_round,
                })
                rev['protagonist_knows_worn'] = True
                rev['source_revealed'] = True
                rev['day'] = day_num
                rev['round'] = current_round

    if op_dict.get('code') == 'equip_wardrobe':
        rec_e = str(op_dict.get('recipient') or '').strip()
        if rec_e in present:
            hit_e = find_wardrobe_owned_item(state, rec_e, op_item_id)
            if hit_e:
                box_e = _get_heroine_wardrobe_box(state, rec_e)
                if hit_e['id'] in set(box_e['equipped'].values()):
                    fu = hit_e.setdefault('followup', {})
                    rev = fu.setdefault('reveal', {
                        'protagonist_knows_worn': False, 'source_revealed': False,
                        'touch_occurred': False, 'declined_discuss': False, 'day': day_num, 'round': current_round,
                    })
                    rev['protagonist_knows_worn'] = True
                    rev['source_revealed'] = True
                    rev['day'] = day_num
                    rev['round'] = current_round

    # Process each present heroine's owned garments against ordered messages
    for h in present:
        box = _get_heroine_wardrobe_box(state, h)
        owned = box.get('owned') or []
        if not owned:
            continue
        eq_ids = {
            str(box['equipped'].get(s) or '').strip()
            for s in save_store.WARDROBE_SLOTS
            if str(box['equipped'].get(s) or '').strip() and str(box['slot_state'].get(s) or 'intact') != 'removed'
        }
        daily_h = ((state.get('intimate') or {}).get('daily_outfit') or {}).get(h)

        # Combine heroine's spoken quotes & narration/action lines
        heroine_quotes = []
        action_lines = []
        for m in msgs:
            if not isinstance(m, dict):
                continue
            mk = m.get('kind')
            spkr = str(m.get('speaker') or '').strip()
            txt = re.sub(r'｛([^｜｝]*)｜[^｝]*｝', r'\1', str(m.get('text') or '')).strip()
            if not txt:
                continue
            if mk == 'dialogue' and spkr == h:
                heroine_quotes.append(txt)
            elif mk in ('action', 'narration'):
                named = [a for a in (*save_store.HEROINES, '徐志北', '徐承邺') if a in txt or a[1:] in txt]
                if spkr and spkr not in (h, '徐志北'):
                    continue
                if not spkr and ((named and h not in named and named != ['徐志北']) or (not named and len(present) > 1)):
                    continue
                if not _NON_FACTUAL_CLAUSE_RE.search(re.sub(r'“[^”]*”|「[^」]*」', '', txt)):
                    action_lines.append((spkr, txt))
                if spkr == h or (not spkr and (named == [h] or (not named and len(present) == 1))):
                    heroine_quotes.extend(_extract_quoted_clauses(m))

        combined_quotes = ' '.join(heroine_quotes)
        combined_actions = ' '.join(t for _, t in action_lines)
        combined_all = f"{combined_quotes} {combined_actions}".strip()
        if not combined_all:
            continue

        given = [x['wardrobe_item_id'] for x in (gifts or ()) if x.get('recipient') == h and x.get('transferred') and x.get('wardrobe_item_id')]
        active_item = given[0] if len(given) == 1 else (op_item_id if op_dict.get('recipient') == h else '')
        target_item = _match_owned_item_for_followup(
            owned, combined_all, prefer_equipped_ids=eq_ids, op_item_id=active_item,
        )
        # Fallback 1: natural Chinese dialogue often omits garment noun that was named in player_input
        if target_item is None and player_input:
            target_item = _match_owned_item_for_followup(
                owned, f"{combined_all} {player_input}", prefer_equipped_ids=eq_ids, op_item_id=active_item,
            )
        # Fallback 2: if heroine has a single temp_hold or active preference/arrangement, match return/revoke against it
        if target_item is None:
            with_fu = [x for x in owned if isinstance(x.get('followup'), dict) and x['followup']]
            if len(with_fu) == 1 and (_WF_ARR_REVOKE_RE.search(combined_quotes)
                    or _WF_PREF_REVOKE_RE.search(combined_quotes)
                    or _WF_TEMP_HOLD_RETURN_RE.search(combined_actions)
                    or _WF_REVEAL_DECLINE_RE.search(combined_quotes)):
                target_item = with_fu[0]
        if target_item is None:
            continue

        wid = target_item['id']
        clean_nm = save_store.strip_wardrobe_channel_tag(target_item['name'])
        fu = target_item.setdefault('followup', {})

        # A) Temporary hold give / return (e.g. Xu Nianwei handing right-hand glove to hold)
        if _WF_TEMP_HOLD_RETURN_RE.search(combined_actions) and 'temp_hold' in fu:
            fu.pop('temp_hold', None)
        elif _WF_TEMP_HOLD_GIVE_RE.search(combined_all):
            part_m = re.search(r'(?:右手|左手|一只|那只)(?:手套)?', combined_all)
            part_label = (part_m.group(0) if part_m else f'一只{clean_nm}')
            if '手套' not in part_label and '手套' in clean_nm:
                part_label = part_label + '手套'
            fu['temp_hold'] = {
                'holder': '徐志北',
                'part': part_label[:24],
                'location': str(location or '')[:24],
                'day': day_num,
                'round': current_round,
            }

        # B) Spoken preference & revoke / self-adjust
        for q in heroine_quotes:
            if _WF_PREF_REVOKE_RE.search(q):
                old_pref = fu.pop('preference', None)
                if isinstance(old_pref, dict) and old_pref.get('anchor_id'):
                    anchor_ops_batch.append({
                        'op': 'resolve',
                        'id': old_pref['anchor_id'],
                        'note': f'{h}改口撤销此前关于{clean_nm}的改款偏好',
                    })
                elif old_pref:
                    anchor_ops_batch.append({
                        'op': 'add',
                        'kind': 'milestone',
                        'topic_key': f'wardrobe.{h}.{wid}.pref',
                        'text': f'{h}改口称{clean_nm}不必改动',
                        'known_by': ['徐志北', h],
                        'entities': ['徐志北', h],
                        'importance': 2,
                    })
            elif _WF_PREF_RE.search(q):
                tkey = f'wardrobe.{h}.{wid}.pref'
                pkind = 'shorten' if re.search(r'太长|有点长|长了|改短|短到腕骨|短一截', q) else 'adjust'
                fu['preference'] = {
                    'quote': q[:80],
                    'kind': pkind,
                    'known_by': ['徐志北', h],
                    'day': day_num,
                    'round': current_round,
                    'location': str(location or '')[:24],
                    'anchor_id': '',
                    'resolved': False,
                    'self_adjusted': False,
                }
                anchor_ops_batch.append({
                    'op': 'add',
                    'kind': 'milestone',
                    'topic_key': tkey,
                    'text': f'{h}当面对徐志北提到「{clean_nm}」：{q[:60]}',
                    'known_by': ['徐志北', h],
                    'entities': ['徐志北', h],
                    'keywords': [clean_nm[:8], '改款', '衣饰'],
                    'importance': 3,
                })

        if _WF_SELF_ADJUST_RE.search(combined_actions):
            if isinstance(fu.get('preference'), dict):
                fu['preference']['resolved'] = True
                fu['preference']['self_adjusted'] = True

        # C) Deferred invitation / explicit rewear arrangement & revoke
        for q in heroine_quotes:
            if _WF_ARR_REVOKE_RE.search(q):
                old_arr = fu.pop('arrangement', None)
                if isinstance(old_arr, dict) and old_arr.get('anchor_id'):
                    anchor_ops_batch.append({
                        'op': 'resolve',
                        'id': old_arr['anchor_id'],
                        'note': f'{h}改口取消关于{clean_nm}的复穿约定',
                    })
                if isinstance(daily_h, dict) and isinstance(daily_h.get('pending_wear'), dict):
                    if daily_h['pending_wear'].get('item_id') == wid:
                        daily_h['pending_wear'] = None
            elif _WF_ARR_DEFER_RE.search(q) or _WF_ARR_EXPLICIT_RE.search(q):
                tkey_a = f'wardrobe.{h}.{wid}.arr'
                if '画室' in q:
                    ctx_a = 'studio'
                elif '等人' in q or '散会' in q or '只剩我们' in q:
                    ctx_a = 'after_guests'
                elif '独处' in q:
                    ctx_a = 'private'
                else:
                    ctx_a = 'next_change'
                is_explicit = bool(_WF_ARR_EXPLICIT_RE.search(q)) and not re.search(r'不|别|没|[?？]', q) and not scene_interrupted
                fu['arrangement'] = {
                    'quote': q[:80],
                    'context': ctx_a,
                    'explicit_rewear': is_explicit,
                    'known_by': ['徐志北', h],
                    'day': day_num,
                    'round': current_round,
                    'location': str(location or '')[:24],
                    'anchor_id': '',
                    'interrupted': False,
                }
                anchor_ops_batch.append({
                    'op': 'add',
                    'kind': 'promise',
                    'topic_key': tkey_a,
                    'text': f'{h}关于「{clean_nm}」的约定：{q[:60]}',
                    'known_by': ['徐志北', h],
                    'entities': ['徐志北', h],
                    'keywords': [clean_nm[:8], '约定'],
                    'importance': 3,
                })

        # D) Reveal / decline discuss / real physical touch (for concealable / hidden-effect garments like SHOP-011)
        rev = fu.get('reveal') if isinstance(fu.get('reveal'), dict) else None
        for q in heroine_quotes:
            if _confirmed_wear_disclosure(q) and wid in eq_ids:
                rev = fu.setdefault('reveal', {
                    'protagonist_knows_worn': False, 'source_revealed': False,
                    'touch_occurred': False, 'declined_discuss': False, 'day': day_num, 'round': current_round,
                })
                rev['protagonist_knows_worn'] = True
                rev['source_revealed'] = True
                rev['declined_discuss'] = False
                rev['day'] = day_num
                rev['round'] = current_round
                anchor_ops_batch.append({
                    'op': 'add',
                    'kind': 'milestone',
                    'topic_key': f'wardrobe.{h}.{wid}.rev',
                    'text': f'{h}向徐志北确认自己正穿着他送的「{clean_nm}」',
                    'known_by': ['徐志北', h],
                    'entities': ['徐志北', h],
                    'keywords': [clean_nm[:8], '揭晓'],
                    'importance': 3,
                })
            elif _WF_REVEAL_DECLINE_RE.search(q):
                rev = fu.setdefault('reveal', {
                    'protagonist_knows_worn': False, 'source_revealed': False,
                    'touch_occurred': False, 'declined_discuss': False, 'day': day_num, 'round': current_round,
                })
                rev['declined_discuss'] = True
                rev['day'] = day_num
                rev['round'] = current_round

        contact = any(_WF_TOUCH_CONTACT_RE.search(line) and re.search(r'碰到|触到|触及|轻抚|贴住|摩挲|按在|停在|划过|摸到|握住', line)
                      and not re.search(r'(?:没有|没|未|不曾|差点|险些|想|试图|打算|准备|还没).{0,6}(?:碰|触|抚|贴|按|停|划|摸|握)', line)
                      for line in re.split(r'[。！？；\n\s]+', combined_actions) if line)
        if wid in eq_ids and contact and not scene_interrupted:
            rev = fu.setdefault('reveal', {
                'protagonist_knows_worn': False, 'source_revealed': False,
                'touch_occurred': False, 'declined_discuss': False, 'day': day_num, 'round': current_round,
            })
            rev['touch_occurred'] = True
            rev['day'] = day_num
            rev['round'] = current_round

        # E) Temporary robe cover & strap adjustment (Su Wanqing nightgown + bathrobe without extra permanent outer slot)
        has_robe = bool(_WF_ROBE_COVER_RE.search(combined_actions))
        has_strap = any(_WF_STRAP_OPEN_RE.search(q) and re.search(r'帮我|替我|请你|你来', q) and not re.search(r'不要|不用|别|不必', q) for q in heroine_quotes)
        if (has_robe or has_strap) and wid in eq_ids and not scene_interrupted:
            ov = fu.setdefault('scene_overlay', {
                'robe_cover': False, 'strap_adjust_open': False,
                'location': str(location or '')[:24], 'day': day_num, 'round': current_round,
            })
            if has_robe:
                ov['robe_cover'] = True
            if has_strap:
                ov['strap_adjust_open'] = True
            ov['location'] = str(location or '')[:24]
            ov['day'] = day_num
            ov['round'] = current_round
        elif scene_interrupted and isinstance(fu.get('scene_overlay'), dict):
            fu['scene_overlay']['strap_adjust_open'] = False

        # Cancel pending_wear if heroine explicitly refused wearing it in this turn
        if isinstance(daily_h, dict) and isinstance(daily_h.get('pending_wear'), dict):
            if daily_h['pending_wear'].get('item_id') == wid:
                if any(_GIFT_NEG_WEAR_RE.search(q) or _GIFT_REJECT_RE.search(q) for q in heroine_quotes):
                    daily_h['pending_wear'] = None

        if not fu:
            target_item.pop('followup', None)

    def _backfill_wardrobe_anchors(ms_target):
        if not isinstance(ms_target, dict):
            return
        anchors_by_tkey = {
            str(a.get('topic_key') or ''): str(a.get('id') or '')
            for a in (ms_target.get('anchors') or ())
            if isinstance(a, dict) and a.get('topic_key') and a.get('id')
        }
        for h in present:
            box = _get_heroine_wardrobe_box(state, h)
            for wi in (box.get('owned') or ()):
                fu = wi.get('followup')
                if not isinstance(fu, dict):
                    continue
                wid = wi.get('id') or ''
                if isinstance(fu.get('preference'), dict):
                    aid = anchors_by_tkey.get(f'wardrobe.{h}.{wid}.pref')
                    if aid:
                        fu['preference']['anchor_id'] = aid
                if isinstance(fu.get('arrangement'), dict):
                    aid = anchors_by_tkey.get(f'wardrobe.{h}.{wid}.arr')
                    if aid:
                        fu['arrangement']['anchor_id'] = aid

    if defer_anchor_ops:
        return (anchor_ops_batch, _backfill_wardrobe_anchors)

    # Record structured anchors into memory_store (reusing existing record_memory_turn & known_by!)
    if anchor_ops_batch and isinstance(mem_store, dict):
        mem_store = save_store.record_memory_turn(
            mem_store,
            fact='',
            anchor_ops=anchor_ops_batch,
            day=day_num,
            time_str=time_str,
            location=location,
            sub_location=str(((state.get('intimate') or {}).get('sub_location')) or ''),
            known_by=known_by_batch,
            entities=known_by_batch,
            max_anchor_ops=max(3, len(anchor_ops_batch)),
        )
        _backfill_wardrobe_anchors(mem_store)
    return mem_store


def build_heroine_wardrobe_cue(state, heroine, *, root=None, active_cast=None, room_actors=None):
    """Build at most 1 grounded, missable action cue for heroine's wardrobe panel (never uses `pinned` or `preferred_by`)."""
    if not isinstance(state, dict) or heroine not in save_store.HEROINES:
        return None
    scene_ctx = evaluate_heroine_wear_scene(
        state, heroine, root=root, active_cast=active_cast, room_actors=room_actors,
    )
    if not scene_ctx['in_player_room']:
        return None
    box = _get_heroine_wardrobe_box(state, heroine)
    owned = box.get('owned') or []
    eq_ids = {
        str(box['equipped'].get(s) or '').strip()
        for s in save_store.WARDROBE_SLOTS
        if str(box['equipped'].get(s) or '').strip() and str(box['slot_state'].get(s) or 'intact') != 'removed'
    }
    # Priority 1: Active temporary hold (e.g. holding one glove)
    for wi in owned:
        fu = wi.get('followup') if isinstance(wi.get('followup'), dict) else {}
        th = fu.get('temp_hold') if isinstance(fu.get('temp_hold'), dict) else None
        if th and th.get('part'):
            part = th['part']
            pref = fu.get('preference') if isinstance(fu.get('preference'), dict) else None
            wm = wi.get('wardrobe') or {}
            return {
                'kind': 'temp_hold',
                'item_id': wi['id'],
                'item_name': wi['name'],
                'slot': str(wm.get('slot') or ''),
                'quote': str((pref or {}).get('quote') or ''),
                'primary_action': {
                    'label': f'把{part}还给她',
                    'snippet': f'（把替{heroine}拿着的{part}递还给她，问她要不要帮忙戴好）',
                },
                'secondary_action': (
                    {
                        'kind': 'alter_in_shop',
                        'label': '照她的意思改短' if (pref or {}).get('kind') == 'shorten' else '照这件改',
                        'heroine': heroine,
                        'slot': str(wm.get('slot') or ''),
                        'source_item_id': wi['id'],
                        'reason_quote': str(pref.get('quote') or ''),
                    }
                    if _shared_clothing_quote(pref, heroine) and not pref.get('resolved') else None
                ),
            }
    # Priority 2: Ephemeral in-scene strap adjustment (cleared immediately on knock/interruption/departure)
    for wi in owned:
        if wi['id'] not in eq_ids:
            continue
        fu = wi.get('followup') if isinstance(wi.get('followup'), dict) else {}
        ov = fu.get('scene_overlay') if isinstance(fu.get('scene_overlay'), dict) else None
        if ov and ov.get('strap_adjust_open'):
            return {
                'kind': 'adjust_strap',
                'item_id': wi['id'],
                'item_name': wi['name'],
                'slot': str(((wi.get('wardrobe') or {}).get('slot')) or ''),
                'quote': '她让你替她把肩带往上调一格。',
                'primary_action': {
                    'label': '替她把肩带往上调一格',
                    'snippet': f'（替{heroine}把滑落的细肩带往上调一格，保持披袍遮挡，等她自己决定下一步）',
                },
                'secondary_action': None,
            }
    # Priority 3: Spoken fit/modification preference (offers both zero-cost adjustment & workshop alter)
    for wi in owned:
        fu = wi.get('followup') if isinstance(wi.get('followup'), dict) else {}
        pref = fu.get('preference') if isinstance(fu.get('preference'), dict) else None
        if _shared_clothing_quote(pref, heroine) and not pref.get('resolved'):
            wm = wi.get('wardrobe') or {}
            clean_nm = save_store.strip_wardrobe_channel_tag(wi['name'])
            short_n = (_candidate_short_nouns(clean_nm) or [clean_nm])[0]
            return {
                'kind': 'preference',
                'item_id': wi['id'],
                'item_name': wi['name'],
                'slot': str(wm.get('slot') or ''),
                'quote': pref['quote'],
                'primary_action': {
                    'label': f'帮她卷短原{short_n}' if pref.get('kind') == 'shorten' else f'帮她调整{short_n}',
                    'snippet': f'（顺着她之前说过的「{pref["quote"]}」，问{heroine}要不要帮忙把原来的{short_n}卷短试试）',
                },
                'secondary_action': {
                    'kind': 'alter_in_shop',
                    'label': '照她的意思改短' if pref.get('kind') == 'shorten' else '照这件改',
                    'heroine': heroine,
                    'slot': str(wm.get('slot') or ''),
                    'source_item_id': wi['id'],
                    'reason_quote': pref['quote'],
                },
            }
    # Priority 4: Grounded deferred invitation matching current scene (e.g. guests left -> private alone)
    for wi in owned:
        fu = wi.get('followup') if isinstance(wi.get('followup'), dict) else {}
        arr = fu.get('arrangement') if isinstance(fu.get('arrangement'), dict) else None
        if _shared_clothing_quote(arr, heroine) and not arr.get('interrupted'):
            ctx_req = str(arr.get('context') or 'private')
            matches_now = (
                (ctx_req in ('private', 'after_guests') and scene_ctx['is_private_with_player'])
                or (ctx_req == 'studio' and (scene_ctx['heroine_location'] == '工作室' or '画室' in str((state.get('intimate') or {}).get('sub_location') or '')))
                or (ctx_req == 'home' and scene_ctx['is_home_loc'])
            )
            if matches_now and wi['id'] not in eq_ids:
                clean_nm = save_store.strip_wardrobe_channel_tag(wi['name'])
                return {
                    'kind': 'arrangement',
                    'item_id': wi['id'],
                    'item_name': wi['name'],
                    'slot': str(((wi.get('wardrobe') or {}).get('slot')) or ''),
                    'quote': arr['quote'],
                    'primary_action': {
                        'label': f'提起之前的约定（{clean_nm[:8]}）',
                        'snippet': f'（顺着她先前说过的「{arr["quote"]}」，轻声问{heroine}现在方不方便试试那件{clean_nm}，一切由她决定）',
                    },
                    'secondary_action': None,
                }
    candidate = (((state.get('intimate') or {}).get('daily_outfit') or {}).get(heroine) or {}).get('pending_wear') or {}
    if candidate and scene_ctx['is_private_with_player']:
        wi = next((w for w in owned if w['id'] == candidate.get('item_id') and w['id'] not in eq_ids), None)
        context = candidate.get('context', 'next_change')
        if wi and (context in ('next_change','private') or (context == 'home' and scene_ctx['is_home_loc'])
                   or (context == 'outing' and not scene_ctx['is_home_loc'])
                   or (context == 'studio' and scene_ctx['heroine_location'] == '工作室')):
            name = save_store.strip_wardrobe_channel_tag(wi['name'])
            return {'kind':'pending_wear', 'item_id':wi['id'], 'item_name':name, 'quote':'',
                    'primary_action':{'label':'问她现在想不想试穿', 'snippet':f'（问{heroine}现在想不想试试「{name}」，等她回答）'},
                    'secondary_action':None}
    # Priority 5: Private after-meeting follow-up for concealed worn gift (only when unrevealed & not declined)
    if scene_ctx['is_private_with_player']:
        for wi in owned:
            if wi['id'] not in eq_ids:
                continue
            wm = wi.get('wardrobe') or {}
            fu = wi.get('followup') if isinstance(wi.get('followup'), dict) else {}
            rev = fu.get('reveal') if isinstance(fu.get('reveal'), dict) else {}
            is_concealed = (str(wm.get('layer') or '') == 'under' or bool(wm.get('concealable'))) and int(wm.get('boldness') or 1) >= 2
            if is_concealed and rev.get('source_revealed') and not rev.get('protagonist_knows_worn') and not rev.get('declined_discuss'):
                return {
                    'kind': 'private_ask',
                    'item_id': wi['id'],
                    'item_name': wi['name'],
                    'slot': str(wm.get('slot') or ''),
                    'quote': '',
                    'primary_action': {
                        'label': '散场后轻声问她',
                        'snippet': f'（屋里只剩两人后，轻声问{heroine}现在能不能问刚才那件礼物，由她决定是否回答）',
                    },
                    'secondary_action': None,
                }
    return None


def build_zone2_wardrobe_followup(state, heroines, *, text='', operation_context=None, root=None):
    """Build compact, spoiler-free Zone 2 garment follow-up context for BOTH dual_stream_v2 and single_prefix_v2.

    Returns '' (0 chars!) on unrelated turns. Target <= 120 Chinese chars on single-heroine relevant turns.
    """
    if not isinstance(state, dict) or not heroines:
        return ''
    txt = str(text or '').strip()
    op_ctx = operation_context if isinstance(operation_context, dict) else {}
    op_kind = str(op_ctx.get('kind') or '')
    op_item = op_ctx.get('item') if isinstance(op_ctx.get('item'), dict) else {}
    op_rec = str(op_ctx.get('recipient') or '')

    lines = []
    for h in heroines:
        if h not in save_store.HEROINES or not evaluate_heroine_wear_scene(state, h, root=root)['in_player_room']:
            continue
        box = _get_heroine_wardrobe_box(state, h)
        owned = box.get('owned') or []
        if not owned:
            continue
        eq_ids = {
            str(box['equipped'].get(s) or '').strip()
            for s in save_store.WARDROBE_SLOTS
            if str(box['equipped'].get(s) or '').strip() and str(box['slot_state'].get(s) or 'intact') != 'removed'
        }
        # Special case: protagonist is presenting a newly purchased/altered garment while an original of same slot is in closet
        if op_kind == 'transfer_item' and op_rec == h and op_item.get('name'):
            new_name = save_store.strip_wardrobe_channel_tag(op_item.get('name', ''))
            new_meta = save_store.infer_wardrobe_meta(op_item) or {}
            new_slot = str(new_meta.get('slot') or '')
            kinds = set(_candidate_short_nouns(new_name))
            previous = [x for x in owned if new_slot and (x.get('wardrobe') or {}).get('slot') == new_slot
                        and x['name'] != op_item.get('name') and kinds.intersection(_candidate_short_nouns(x['name']))]
            orig_same = previous[0] if len(previous) == 1 else None
            if orig_same is not None:
                orig_fu = orig_same.get('followup') if isinstance(orig_same.get('followup'), dict) else {}
                orig_pref = orig_fu.get('preference') if isinstance(orig_fu.get('preference'), dict) else None
                quote_bit = f"她此前说过「{orig_pref['quote'][:24]}」。" if _shared_clothing_quote(orig_pref, h) and not orig_pref.get('resolved') else ''
                lines.append(f"{h}｜你拿出的是另购的「{new_name[:36]}」，她尚未收下。原件仍在衣橱。{quote_bit}可写她自行对比两件。")
                continue

        # Check each owned item for turn relevance
        for wi in owned:
            fu = wi.get('followup') if isinstance(wi.get('followup'), dict) else {}
            if not fu:
                continue
            wm = wi.get('wardrobe') or {}
            clean_nm = save_store.strip_wardrobe_channel_tag(wi['name'])
            nouns = _candidate_short_nouns(clean_nm)
            is_equipped = wi['id'] in eq_ids
            # Only append a follow-up on an item-related turn.
            text_mentions = bool(
                txt and (
                    clean_nm in txt
                    or any(n in txt for n in nouns)
                    or (str(wm.get('slot') or '') == 'waist_hand' and re.search(r'手套|腕口|卷短|改短|(?:右手|左手)那只', txt))
                    or (str(wm.get('slot') or '') == 'legs' and re.search(r'丝袜|黑丝|脚踝|那双|送你的|送的', txt))
                    or (str(wm.get('slot') or '') == 'outer' and re.search(r'睡裙|肩带|睡袍|那条', txt))
                )
            )
            op_targets = (op_kind == 'equip_wardrobe' and op_rec == h and str(op_item.get('id') or '') == wi['id'])
            has_live_hold = bool(isinstance(fu.get('temp_hold'), dict) and fu['temp_hold'].get('part'))
            if not (text_mentions or op_targets):
                continue

            bits = []
            # 1) Temp hold
            if has_live_hold:
                bits.append(f"{fu['temp_hold']['part']}暂由徐志北代拿，整副所有权仍在{h}衣橱")
            # 2) Active preference (never emitted after revoke!)
            pref = fu.get('preference') if isinstance(fu.get('preference'), dict) else None
            if _shared_clothing_quote(pref, h):
                if pref.get('self_adjusted'):
                    bits.append(f"她已自行将原「{clean_nm}」调整穿戴，并未另购新款")
                elif not pref.get('resolved'):
                    bits.append(f"{h}当面对你说过「{pref['quote'][:28]}」，原件仍在衣橱")
            # 3) Active arrangement
            arr = fu.get('arrangement') if isinstance(fu.get('arrangement'), dict) else None
            if _shared_clothing_quote(arr, h) and not arr.get('interrupted'):
                bits.append(f"先前约定「{arr['quote'][:28]}」")
            # 4) Reveal & touch epistemic guard (no spoilers!)
            rev = fu.get('reveal') if isinstance(fu.get('reveal'), dict) else None
            is_concealed = (str(wm.get('layer') or '') == 'under' or bool(wm.get('concealable'))) and int(wm.get('boldness') or 1) >= 2
            if is_equipped and is_concealed:
                if rev and rev.get('declined_discuss'):
                    bits.append('她此前已避谈此物，不再追问')
                elif rev and rev.get('protagonist_knows_worn'):
                    if rev.get('touch_occurred'):
                        bits.append('双方知情且已发生触碰，织物回温仅当事人可感，旁人不可见')
                    else:
                        bits.append('她已确认穿着，未发生触碰不写回温体验')
                else:
                    bits.append('她确实穿着此物，但徐志北尚未确认来源，由她决定是否揭晓，未触碰不写回温')
            # 5) Temporary robe occlusion
            ov = fu.get('scene_overlay') if isinstance(fu.get('scene_overlay'), dict) else None
            if is_equipped and ov:
                if ov.get('robe_cover'):
                    bits.append('外披睡袍仍遮挡，未发生脱衣')
                if ov.get('strap_adjust_open'):
                    bits.append('她正请徐志北调肩带，若被打断则立刻中止')

            if bits:
                # Keep the visibility constraint even when several earlier notes compete for space.
                bits.sort(key=lambda bit: 0 if any(word in bit for word in ('揭晓','触碰','避谈','遮挡','打断')) else 1)
                line = f'{h}｜'
                for bit in bits:
                    if '「' in bit and '「' in line:
                        continue
                    if len(line) + len(bit) + 1 <= 120:
                        line += bit + '。'
                if line.endswith('。'):
                    lines.append(line)
                break  # At most 1 garment follow-up block per heroine per turn to respect budget!

    return '\n'.join(lines)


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
    # Clear temporary opening/story attire override so cycling daily outfit takes effect immediately
    attire_map = intl.setdefault('attire', save_store.default_intimate()['attire'])
    att_slot = attire_map.get(heroine)
    if isinstance(att_slot, dict):
        att_slot['outfit'] = 'default'
        att_slot.pop('outfit_ctx', None)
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
    candidates = heroine_cast if active_cast is not None else [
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
                and save_store.device_channel(d) == 'status'
                and str(d.get('location') or '').strip() == player_loc
                and candidates
            ):
                spot = str(d.get('spot') or d.get('sub_location') or '').strip()
                dname = str(d.get('name') or '扩香装置').strip()
                if not spot_matches_sub_location(_strip_loc_prefix(player_loc, spot), _strip_loc_prefix(player_loc, cur_sub_loc)):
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
        if not isinstance(d, dict) or d.get('remaining_turns')==0 or d.get('status','已交付')!='已交付':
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
        if (did and (who, 'id', did) in wardrobe_aura_keys) or (not did and dname and (who, 'name', dname) in wardrobe_aura_keys):
            continue
        wardrobe_meta = save_store.infer_wardrobe_meta(d)
        if wardrobe_meta:
            suspended_items.append(dict(kind='delivered_aura',item_id=did,name=dname,aura_name=aname,target=who,
                                        slot=wardrobe_meta.get('slot',''),reason='已收下，尚未穿用'))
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
        if not save_store.usable_item(a):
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


def collect_sensual_zone_level(state, *, location='', sub_location=''):
    """Return highest active sensual:zone buff tier (0..3) matching current location/sub_location."""
    st = state if isinstance(state, dict) else {}
    buffs_root = st.get('buffs') if isinstance(st.get('buffs'), dict) else {}
    intl = st.get('intimate') if isinstance(st.get('intimate'), dict) else {}
    cur_loc = str(location or ((st.get('presence') or {}).get('徐志北') or {}).get('location') or st.get('location') or '')
    cur_sub = str(sub_location if sub_location is not None else (intl.get('sub_location') or ''))
    tier_map = {'L1': 1, 'L2': 2, 'L3': 3}
    level = 0
    for zb in (buffs_root.get('zones') or ()):
        if not isinstance(zb, dict) or int(zb.get('turns') or 0) <= 0:
            continue
        if save_store.buff_effect_id(zb, 'zone') != 'sensory':
            continue
        if not zone_matches_scene(zb, cur_loc, cur_sub):
            continue
        lv = tier_map.get(str(zb.get('tier') or 'L1').strip().upper(), 1)
        if lv > level:
            level = lv
    return level


def _sensual_buff_level(char_buffs, *, aroma_active=False, zone_level=0):
    """Return effective sensual/arousal buff tier (0..3) strictly from domain=='sensual' buffs plus passive aura/zone.

    Non-sensual domains (medical / stealth / proxy / mental / physiology) NEVER grant sensual arousal
    or violation mitigation bonuses.
    """
    if isinstance(aroma_active, int) and not isinstance(aroma_active, bool):
        level = max(0, min(2, int(aroma_active)))
    else:
        level = 1 if aroma_active else 0
    z_lv = max(0, min(3, int(zone_level or 0))) if not isinstance(zone_level, bool) else (1 if zone_level else 0)
    if z_lv > level:
        level = z_lv
    if not isinstance(char_buffs, list):
        return level
    tier_map = {'L1': 1, 'L2': 2, 'L3': 3}
    for b in char_buffs:
        if not isinstance(b, dict):
            continue
        if save_store.buff_effect_id(b) != 'sensory':
            continue
        if int(b.get('turns') or 0) <= 0:
            continue
        lv = tier_map.get(str(b.get('tier') or 'L1').strip().upper(), 1)
        if lv > level:
            level = lv
    return level


def _has_sensual_buff(char_buffs, *, aroma_active=False, zone_level=0):
    """True when any active domain=='sensual' buff on the heroine (or active passive aura/zone) amplifies arousal."""
    return _sensual_buff_level(char_buffs, aroma_active=aroma_active, zone_level=zone_level) >= 1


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
        if save_store.buff_effect_id(zb, 'zone') == 'silence':
            zone_silence = True
            lv = tier_map.get(str(zb.get('tier') or 'L1').strip().upper(), 1)
            zone_silence_level = max(zone_silence_level, lv)
            if zb.get('name'):
                zone_silence_names.append(str(zb['name']))

    host_blindspot = 0
    for hb in (buffs_root.get('host') or ()):
        if not isinstance(hb, dict) or int(hb.get('turns') or 0) <= 0:
            continue
        if str(hb.get('modifier') or '').strip() == 'invisible_cocoon' or str(hb.get('effect_id') or '').strip() == 'invisible_cocoon':
            continue
        if str(hb.get('domain') or '').strip().lower() != 'stealth':
            continue
        if save_store.buff_effect_id(hb, 'host') == 'blindspot':
            lv = tier_map.get(str(hb.get('tier') or 'L1').strip().upper(), 1)
            host_blindspot = max(host_blindspot, lv)

    actors_src = actor_buffs_map if isinstance(actor_buffs_map, dict) else (buffs_root.get('actors') or {})
    candidates = [c for c in (save_store.HEROINES if active_cast is None else active_cast) if c in save_store.HEROINES]
    blindspot_levels = {}
    for h in candidates:
        lv = host_blindspot
        for ab in (actors_src.get(h) or ()):
            if not isinstance(ab, dict) or int(ab.get('turns') or 0) <= 0:
                continue
            if str(ab.get('domain') or '').strip().lower() != 'stealth':
                continue
            if save_store.buff_effect_id(ab, 'actor') == 'blindspot':
                lv = max(lv, tier_map.get(str(ab.get('tier') or 'L1').strip().upper(), 1))
        if lv > 0:
            blindspot_levels[h] = lv

    max_blindspot = max(blindspot_levels.values(), default=host_blindspot)
    return {
        'zone_silence': zone_silence,
        'zone_silence_level': zone_silence_level,
        'zone_silence_names': zone_silence_names,
        'host_blindspot': host_blindspot,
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
    tier_rank = {'L1': 1, 'L2': 2, 'L3': 3}
    def active(rows, effect, scope='actor'):
        return any(isinstance(b,dict) and int(b.get('turns',0))>0 and save_store.buff_effect_id(b,scope)==effect
                   for b in rows)
    def max_lv(rows, effect, scope='actor'):
        best = 0
        for b in rows:
            if isinstance(b, dict) and int(b.get('turns', 0) or 0) > 0 and save_store.buff_effect_id(b, scope) == effect:
                best = max(best, tier_rank.get(str(b.get('tier') or 'L1').strip().upper(), 1))
        return best
    candidates = save_store.HEROINES if active_cast is None else active_cast
    med_levels = {}
    for h in candidates:
        if h in save_store.HEROINES:
            lv = max_lv(actors_map.get(h, ()), 'care')
            if lv > 0:
                med_levels[h] = lv
    return {
        'medical_targets': set(med_levels.keys()),
        'medical_levels': med_levels,
        'mental_host': active(host_list,'focus','host'),
        'proxy_host': active(host_list,'errand','host'),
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


def collect_equipped_linked_zones(state, heroine):
    """Return {zone: item_name} for equipped non-removed owned wardrobe items declaring wardrobe.linked_zone."""
    linked = {}
    for eq_entry in get_heroine_equipped_wardrobe_items(state, heroine):
        if eq_entry.get('state') == 'removed':
            continue
        item = eq_entry.get('item') or {}
        w_meta = item.get('wardrobe')
        if not isinstance(w_meta, dict):
            continue
        lz = str(w_meta.get('linked_zone') or '').strip()
        if lz in save_store.BODY_ZONES and lz not in linked:
            linked[lz] = str(item.get('name') or '定制衣饰').strip()[:24]
    return linked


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
    if not isinstance(state, dict) or not isinstance(buff_spec, dict) or scope not in save_store.BUFF_SCOPES:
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
    elif sc == 'zone' and norm.get('location'):
        arr = buffs.setdefault('zones', [])
    elif sc == 'actor' and target in save_store.HEROINES:
        arr = buffs['actors'].setdefault(target, [])
    else:
        return None
    key = save_store.buff_source_key(norm)
    for i, old in enumerate(arr):
        if save_store.buff_source_key(old) == key:
            if old['turns'] > norm['turns']:
                return old
            arr[i] = norm
            return norm
    arr.append(norm)
    return norm


def apply_wash_buff_decay(state, washed_heroines, *, new_clock=None, skip_desire_cool_targets=None, calc_notes_out=None):
    """Wash topical buffs and shorten the restart window without editing desire."""
    if not isinstance(state, dict) or not washed_heroines:
        return []
    wash_set = {h for h in washed_heroines if h in save_store.HEROINES}
    if not wash_set:
        return []
    buffs = save_store.normalize_buffs_state(state.get('buffs'))
    state['buffs'] = buffs
    panels = state.get('panels') if isinstance(state.get('panels'), dict) else {}
    expired_out = list(state.get('just_expired_buffs') or [])
    newly_expired = []

    for hname in sorted(wash_set):
        cur_cp = int((panels.get(hname) or {}).get('内射', 0) or 0)
        next_actor = []
        for b in buffs['actors'].get(hname) or []:
            is_fluid_lock = save_store.is_fluid_lock(b)
            if is_fluid_lock:
                old_t = int(b.get('turns') or 0)
                new_t = max(4, old_t - 8) if old_t > 4 else old_t
                fl_floor = fluid_lock_floor_for_turns(new_t, creampie_count=cur_cp)
                nb = dict(
                    b,
                    turns=new_t,
                    domain='physiology',
                    decay_mode='global_turn',
                    effect=f'仅有效重启拍倍率输入下限 {fl_floor}',
                )
                if new_clock:
                    nb['last_tick_clock'] = copy.deepcopy(new_clock)
                next_actor.append(nb)
                if new_t < old_t:
                    _append_calc_note(
                        calc_notes_out, 'physiology', hname,
                        f'{hname} 沐浴清洗后体液残留大幅淡化（体液锁定 {old_t}→{new_t} 轮，重启输入下限 {fl_floor}）',
                        'info',
                    )
                continue
            if b.get('washable'):
                rec = {
                    'scope': 'actor',
                    'target': hname,
                    'name': b['name'],
                    'domain': b.get('domain', 'sensual'),
                    'tier': str(b.get('tier') or 'L1').strip().upper(),
                    'effect': b.get('effect', ''),
                    'reason': 'washed',
                }
                if b.get('modifier'):
                    rec['modifier'] = b['modifier']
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
                f'{hname} 沐浴后连续投入计数清零',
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
    beat_steps=1,
    skip_decay=False,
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
    # For multi-beat scene-cluster seals, gently scale turn decay (1->1, 2-3->2, 4-6->3) without erasing short buffs prematurely.
    raw_steps = max(1, int(beat_steps or 1))
    turn_dec = 1 if raw_steps <= 1 else (2 if raw_steps <= 3 else 3)

    def _record_expired(scope, target, b, reason='natural'):
        rec = {
            'scope': scope,
            'target': target,
            'name': b['name'],
            'domain': b.get('domain', 'sensual'),
            'tier': str(b.get('tier') or 'L1').strip().upper(),
            'effect': b.get('effect', ''),
            'reason': 'overnight' if overnight else reason,
        }
        if b.get('modifier'):
            rec['modifier'] = b['modifier']
        if isinstance(new_clock, dict):
            rec['expired_at'] = copy.deepcopy(new_clock)
        if scope == 'zone':
            rec['location'] = b.get('location', '')
            rec['sub_location'] = b.get('sub_location', '')
        norm_e = save_store.normalize_expired_buff_entry(rec)
        if norm_e:
            expired_out.append(norm_e)

    if not (skip_decay and not overnight):
        # 1. Host buffs
        next_host = []
        for b in buffs['host']:
            if overnight and ('host', '系统宿主', save_store.buff_source_key(b)) in preserve_set:
                nb = dict(b)
                if new_clock:
                    nb['last_tick_clock'] = copy.deepcopy(new_clock)
                next_host.append(nb)
                continue
            if overnight and b.get('decay_mode') == 'overnight_decay':
                rem = max(0, int(b.get('turns') or 0) - 2)
            else:
                rem = 0 if overnight else (int(b.get('turns') or 0) - turn_dec)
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
            if overnight and ('zone', b.get('location') or '', save_store.buff_source_key(b)) in preserve_set:
                nb = dict(b)
                if new_clock:
                    nb['last_tick_clock'] = copy.deepcopy(new_clock)
                next_zones.append(nb)
                continue
            if overnight and b.get('decay_mode') == 'overnight_decay':
                rem = max(0, int(b.get('turns') or 0) - 2)
            else:
                rem = 0 if overnight else (int(b.get('turns') or 0) - turn_dec)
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
                is_fluid_lock = save_store.is_fluid_lock(b)
                if is_fluid_lock:
                    if overnight and ('actor', hname, save_store.buff_source_key(b)) in preserve_set:
                        nb = dict(b)
                        if new_clock:
                            nb['last_tick_clock'] = copy.deepcopy(new_clock)
                        next_actor.append(nb)
                        continue
                    dec = 6 if overnight else turn_dec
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
                            effect=f'仅有效重启拍倍率输入下限 {fl_floor}',
                        )
                        if new_clock:
                            nb['last_tick_clock'] = copy.deepcopy(new_clock)
                        next_actor.append(nb)
                    continue

                if overnight:
                    if ('actor', hname, save_store.buff_source_key(b)) in preserve_set:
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
                next_carry = int(b.get('carry_minutes') or 0)
                if dmode == 'global_turn' or hname in present_set or cur_min is None:
                    dec = turn_dec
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
                        'name': '持续_体液锁定', 'effect_id': 'fluid_lock',
                        'domain': 'physiology',
                        'tier': 'L3',
                        'turns': 24,
                        'decay_mode': 'global_turn',
                        'effect': f'仅有效重启拍倍率输入下限 {fl_floor}',
                    },
                    clock=new_clock,
                )

    state['just_expired_buffs'] = expired_out[-save_store.MAX_EXPIRED_BUFF_NOTICES:]
    if washed_heroines:
        apply_wash_buff_decay(state, washed_heroines, new_clock=new_clock, calc_notes_out=calc_notes_out)
    return state['just_expired_buffs']


CHARM_TIERS = tuple(
    dict(tier=i, min=lo, max=hi, name=name, next_at=hi+1 if hi<100 else None,
         aff_bonus=0, violation_mitigation=0.0, deep_mitigation=0.0, shame_extra_drop=sh_drop,
         orgasm_mult_bonus=org_bonus, shop_discount=disc, release_vigor_cost=12, bt_floor=bt_fl,
         brief=brief, summary=brief + (f' · 商城{disc:.0%}原价' if disc<1 else ''))
    for i,(lo,hi,name,disc,sh_drop,org_bonus,bt_fl,brief) in enumerate((
        (0,67,'朴素直接',1.0,0,0.0,70,'直接表达，听她的答复'),
        (68,74,'清俊克制',1.0,0,0.0,70,'从容地询问她的想法'),
        (75,84,'锋芒初显',0.90,0,0.03,65,'近距压迫渐显（高潮倍率+3% · 破欲门槛65 · 中断话题可重提）'),
        (85,94,'磁吸掌控',0.85,1,0.06,60,'磁吸气场压阵（高潮+6% · 降羞-1 · 破欲60 · 气场筹码/私密试探/澄清误会）'),
        (95,100,'深渊魅影',0.85,1,0.09,55,'深渊级侵略磁力（高潮+9% · 降羞-1 · 破欲55 · 令她择姿 · 满值可存常用表达）'),
    )))

BODY_DEV_LEVEL_LABELS = {0: '生涩防备', 1: '敏感初开', 2: '熟稔沉溺', 3: '彻底开发'}
MAX_BODY_ACTS_PER_TURN = 2

_BODY_ACT_PATTERNS = {
    'oral': re.compile(
        r'口交|深喉|吞精|含住[^\n。！？]{0,8}(?:舔|吮|吞|弄|鸡巴|肉棒|龟头|阳具|乳头|奶头)|'
        r'(?:舔|吮|吸|吃|含)[^\n。！？]{0,8}(?:鸡巴|肉棒|龟头|阴蒂|小穴|骚逼|嫩逼|花穴|花心|阴唇|蜜穴|肉穴)|'
        r'唇舌[^\n。！？]{0,8}(?:侍奉|包裹|舔)|舌尖[^\n。！？]{0,6}(?:绕|舔|勾)'
    ),
    'hand': re.compile(
        r'手交|套弄|撸动|纤手[^\n。！？]{0,8}(?:握|抚|揉|侍奉)|握住[^\n。！？]{0,8}(?:上下|缓缓|揉搓|鸡巴|肉棒)|'
        r'(?:撸|套弄|揉搓|把玩)[^\n。！？]{0,8}(?:鸡巴|肉棒|龟头)|十指相扣[^\n。！？]{0,10}(?:磨|压|吻)|'
        r'(?:摩挲|揉按|推揉|轻揉|揉捏|轻捏|轻吻|吮|舔|扣紧|穿入|划过|滑过|滑抚)[^\n。！？]{0,8}(?:手腕|腕骨|腕间|手背|指缝|指间|指节|指腹|掌心|手心|纤手|玉手|十指)'
    ),
    'chest': re.compile(
        r'乳交|胸推|夹住[^\n。！？]{0,8}(?:磨|蹭|耸|鸡巴|肉棒)|'
        r'(?:揉捏|揉按|推揉|轻揉|揉|捏|摸|抓|掐|搓|托|捧|覆上|滑过|滑抚|摩挲|吮吸|含住|舔|吮|轻咬|咬)[^\n。！？]{0,8}(?:胸口|胸前|胸|胸部|胸脯|酥胸|乳|乳沟|乳房|双乳|奶子|大奶|奶头|奶肉|乳肉|乳头|乳晕|乳尖|奶尖|峰|尖)|'
        r'(?:奶子|大奶|奶肉|乳肉|乳房|双乳|胸部|胸脯|酥胸|胸口|乳头|奶头|乳尖|奶尖)[^\n。！？]{0,8}(?:被揉|被捏|被摸|被抓|被掐|被吮|被舔|变形|挤出|贴|压|晃)|'
        r'锁骨[^\n。！？]{0,8}(?:舔|吮|吻痕)'
    ),
    'foot': re.compile(
        r'足交|黑丝[^\n。！？]{0,8}(?:踩|蹭|勾|抚|脱)|'
        r'(?:玉足|赤足|右足|左足|双足|纤足|秀足|美足|柔足|右脚|左脚|双脚|赤脚|光脚|足弓|足心|足底|脚心|脚底|脚背|足背|脚面|足面|脚踝|足踝|脚腕|脚尖|足尖|脚趾|趾腹|趾缝|脚跟|足跟|脚后跟|后跟|小腿|腿肚)[^\n。！？]{0,12}(?:吻|舔|吮|揉|推揉|揉按|轻揉|慢揉|旋揉|一旋|捏|轻捏|压|轻压|按压|握|托|捧|踩|蹭|滑过|滑抚|摩挲|磨蹭|刮)|'
        r'(?:吻|舔|吮|揉|揉按|推揉|轻揉|慢揉|旋揉|一旋|捏|轻捏|轻压|按压|托住|托进|托起|覆上|滑过|滑抚|摩挲|磨蹭|蹭过|轻蹭|刮摩|刮蹭)[^\n。！？]{0,10}(?:玉足|赤足|右足|左足|双足|纤足|秀足|美足|柔足|右脚|左脚|双脚|赤脚|光脚|足弓|足心|足底|脚心|脚底|脚背|足背|脚面|足面|脚踝|足踝|脚腕|脚尖|足尖|脚趾|趾腹|趾缝|脚跟|足跟|脚后跟|后跟)'
    ),
    'core': re.compile(
        r'内射|中出|外射|素股|抽插|顶弄|深凿|指尖探入|深处撞击|整根(?:没入|进出|顶|插|操)|'
        r'(?:贯通|贯穿)[^\n。！？]{0,14}(?:小穴|穴口|穴内|穴里|穴壁|穴肉|花心|花穴|花径|宫口|蜜穴|肉穴|淫穴|骚穴|骚逼|嫩逼|逼|体内|深处)|'
        r'(?:射进|射入|射在|射满|灌进|灌入|灌满|倾泻进|倾泻入|注入|涌入)[^\n，,。！？；;]{0,18}(?:子宫|花心|花穴|花径|小穴|穴口|穴内|穴里|穴心|宫口|嫩逼|骚逼|蜜穴|肉穴|淫穴|骚穴)|'
        r'(?:精液|浓精|白浊|精关|浊液|浊流|精水|肉棒|龟头|鸡巴|柱身|最后一滴)[^\n。！？]{0,24}(?:射进|射入|射在|射满|灌进|灌入|灌满|倾泻进|倾泻入|注入|涌入)[^\n，,。！？；;]{0,18}(?:体内|深处|里面|里头|泥泞)|'
        r'(?:射进|射入|射在|射满)[^\n，,。！？；;]{0,10}(?:她|沈知韫|知韫|苏婉青|婉青|徐念薇|念薇|女人|母亲|妈|大嫂|嫂子|二姐)[^\n，,。！？；;]{0,8}(?:体内|深处|里面|里头)|'
        r'(?:插入|插进|顶进|捅进|操进|肏进|干进|抠进)[^\n。！？]{0,8}(?:体内|深处|花穴|花径|花心|花瓣|湿热|小穴|穴口|骚逼|嫩逼|逼|蜜穴|肉穴|淫穴|骚穴|穴里|穴内|穴壁|阴唇|花唇|阴户|阴道|宫口|逼缝|逼口|逼里|逼肉)|'
        r'进入(?![^\n。！？]{0,8}(?:花园|花房|花店|花坛|走廊|通道|大厅|客厅|房间|画室|卧室|书房|公司|院子|电梯|会议室|办公室|商场|楼))[^\n。！？]{0,8}(?:体内|花穴|花径|花心|湿热|小穴|穴口|宫口|骚逼|嫩逼|逼|(?:她|身体|腿间|私处)[^\n。！？]{0,4}深处)|'
        r'(?:操|肏|干|插|捅|顶|抠|撞|撞在|撞上|撞实|顶死|抵死|狠顶|猛顶|重顶|抽送|冲撞|顶撞|刺入|挺入|塞入)[^\n。！？]{0,12}(?:小穴|骚逼|嫩逼|穴口|穴肉|阴蒂|逼|花心|花穴|花径|宫口|蜜穴|肉穴|淫穴|骚穴|穴里|穴内|穴壁|阴唇|花唇|阴户|阴道)|'
        r'(?:鸡巴|肉棒|龟头)[^\n。！？]{0,10}(?:顶进|插进|操进|捅进|没入|抵住|进出|抽插|埋进|撞|操|肏|磨蹭)'
    ),
}

_MALE_DIRECT_STIM_SERVICE_RE = re.compile(
    r'口交|深喉|吞精|手交|套弄|撸动|乳交|胸推|足交|'
    r'(?:含住|含入|吞含|舔|吮|吮吸|握住|攥住|夹住|揉搓|撸|套弄|把玩|踩|磨蹭)[^\n。！？]{0,8}(?:鸡巴|肉棒|龟头|阳具|性器|下身|硬挺|胀痛|肉柱|分身)|'
    r'(?:鸡巴|肉棒|龟头|阳具|性器|肉柱)[^\n。！？]{0,10}(?:被含|被舔|被吮|被握|被撸|被套弄|被夹|被踩|被蹭|磨蹭|埋进(?:胸|双乳|乳沟)|抵在(?:唇|嘴|足心|脚心|胸))'
)
_MALE_DIRECT_STIM_CORE_RE = re.compile(
    r'内射|中出|外射|'
    r'(?:射进|射入|射在|射满|灌进|灌入|灌满|倾泻进|倾泻入|注入|涌入)[^\n，,。！？；;]{0,18}(?:子宫|花心|花穴|花径|小穴|穴口|穴内|穴里|穴心|宫口|嫩逼|骚逼|蜜穴|肉穴|淫穴|骚穴)|'
    r'(?:精液|浓精|白浊|精关|浊液|浊流|精水|肉棒|龟头|鸡巴|柱身|最后一滴)[^\n。！？]{0,24}(?:射进|射入|射在|射满|灌进|灌入|灌满|倾泻进|倾泻入|注入|涌入)[^\n，,。！？；;]{0,18}(?:体内|深处|里面|里头|泥泞)|'
    r'(?:射进|射入|射在|射满)[^\n，,。！？；;]{0,10}(?:她|沈知韫|知韫|苏婉青|婉青|徐念薇|念薇|女人|母亲|妈|大嫂|嫂子|二姐)[^\n，,。！？；;]{0,8}(?:体内|深处|里面|里头)|'
    r'素股|抽插|顶弄|深凿|深处撞击|整根(?:没入|进出|顶|插|操)|'
    r'(?:贯通|贯穿)[^\n。！？]{0,14}(?:小穴|穴口|穴内|穴里|穴壁|穴肉|花心|花穴|花径|宫口|蜜穴|肉穴|淫穴|骚穴|骚逼|嫩逼|逼|体内|深处)|'
    r'(?:插入|插进|顶进|捅进|操进|肏进|干进)[^\n。！？]{0,8}(?:体内|深处|花穴|花径|花心|花瓣|湿热|小穴|穴口|宫口|骚逼|嫩逼|逼)|'
    r'进入(?![^\n。！？]{0,8}(?:花园|花房|花店|花坛|走廊|通道|大厅|客厅|房间|画室|卧室|书房|公司|院子|电梯|会议室|办公室|商场|楼))[^\n。！？]{0,8}(?:体内|花穴|花径|花心|湿热|小穴|穴口|宫口|骚逼|嫩逼|逼|(?:她|身体|腿间|私处)[^\n。！？]{0,4}深处)|'
    r'(?:鸡巴|肉棒|龟头|阳具|肉柱)[^\n。！？]{0,10}(?:顶进|插进|操进|捅进|没入|抵住|进出|抽插|埋进|撞|操|肏)|'
    r'(?:顶到|顶住|顶入|顶进|顶死|抵死|狠顶|猛顶|重顶|顶|插了进|插在|插到|探入|探进|探上|探到|探向|抵进|刺入|挺入|挺进|没入|塞入|塞进|埋进|捣进|戳进|狠操|猛操|狠插|猛插|狂插|操弄|抽送|捅到|撞击|撞在|撞上|撞实|冲撞|顶撞)'
    r'(?![^\n。！？]{0,8}(?:裤袋|衣袋|口袋|袖袋|皮包|手包|背包|公文包|抽屉|箱子|柜子|衣柜|走廊|花园|巷子|房门|门缝|夜色|阴影|雾气|人群|记忆|脑海|心底|内心|眼底|眸底))'
    r'[^\n。！？]{0,14}(?:小穴|穴口|穴内|穴里|穴壁|穴肉|花心|花穴|花径|宫口|蜜穴|肉穴|淫穴|骚穴|骚逼|嫩逼|逼|阴唇|花唇|阴户|阴道|体内|深处)'
)
_NON_PENILE_CORE_TOOL_RE = re.compile(r'手指|指尖|指腹|食指|中指|无名指|舌尖|舌头|唇舌|按摩棒|震动棒|跳蛋|假阳具|情趣棒|道具|玩具')
_EXPLICIT_PENILE_RE = re.compile(r'鸡巴|肉棒|龟头|阳具|肉柱|分身|整根|内射|中出|外射|射进|射入|射在|射满|灌进|灌入|灌满|倾泻进|倾泻入|精液|浓精|白浊|素股')
_MALE_ORAL_RELEASE_RE = re.compile(
    r'口爆|(?:射进了?|射入了?|射在了?|灌进|灌入|灌满|倾泻进|倾泻入|涌入)[^\n。！？]{0,10}(?:口腔|口中|嘴里|喉咙|舌尖|唇间)'
)
_MALE_EXTERNAL_RELEASE_RE = re.compile(
    r'(?:外射|射在了?|射了.{0,4}一身|射满|喷洒在了?|浇洒在了?|浇在了?|洒在了?|溅洒在了?|溅在了?)[^\n。！？]{0,16}'
    r'(?:腿根|大腿|腿间|腿侧|小腹|腹部|肚脐|胸口|双乳|乳沟|胸脯|酥胸|后背|腰间|腰侧|臀|翘臀|脸颊|脸上|唇瓣|嘴角|手心|丝袜|裙摆|体外|外面|'
    r'双脚|赤足|玉足|纤足|秀足|美足|足背|脚背|足弓|脚面|脚趾|趾头|趾缝|脚心|足底|脚踝|脚上|足上)'
)
_LITERARY_HOST_RELEASE_RE = re.compile(
    r'内射|中出|外射|口爆|射出|射进|射入|射在|喷洒在|浇洒在|浇在|洒在|射满|交了底|交出底|'
    r'精关[^\n，,。；;！!]{0,6}(?:决堤|失守|骤松|溃堤)|'
    r'(?:精液|白浊|滚烫热流|滚烫浊液|浓精|炽热浊流|热流)[^\n。！？]{0,14}(?:喷涌|喷出|喷射|激射|射出|射入|射进|倾泻|涌入|灌进|灌入|灌满|尽数|洒落|浇洒|浇在|洒在)|'
    r'(?:徐志北|志北|你|我|他|肉棒|龟头|分身|下身)[^\n。！？]{0,16}(?:释放了|缴械|(?:尽数|悉数|彻底)[^\n。！？]{0,6}(?:倾泻|释放|释出|交出))'
)
_HOST_RELEASE_NON_MALE_RE = re.compile(
    r'(?:情绪|压力|委屈|眼泪|泪水|压抑|紧张|恐惧|郁气)[^\n。！？]{0,8}(?:释放|倾泻|缴械)|'
    r'(?:她|沈知韫|知韫|苏婉青|婉青|徐念薇|念薇)[^\n，。！？]{0,10}(?:彻底|骤然|失控)?(?:释放了?|缴械)'
)
_HOST_RELEASE_NEG_RE = re.compile(
    r'忍住(?:没|不|了)?|强忍|憋住|生生忍下|'
    r'没(?:有|敢|能|来得及)?(?:射|释放|内射|中出|外射|口爆|倾泻|灌进|灌入|灌满|注入|涌入)|'
    r'未(?:射|释放|内射|中出|外射|口爆|倾泻|灌进|灌入|灌满|注入|涌入)|'
    r'并未[^\n，,。！？]{0,6}(?:射|释放|内射|中出|外射|口爆|倾泻|灌进|灌入|灌满|注入|涌入)|'
    r'(?:不敢|不能|不要|别|绝不(?:会)?|不)[^\n，,。！？]{0,4}(?:射|释放|内射|中出|外射|口爆|倾泻|灌进|灌入|灌满|注入|涌入)|'
    r'将要|差点|险些|快要|准备|之前|即将|想要|下次|差一点|差半步|避免|悬停|寸止|严禁代打'
)
_PEAK_HARMLESS_MOD_RE = re.compile(
    r'再也不能(?:忍耐|控制|克制|按捺|自持)|不能自已|再也忍不住|忍不住|再也绷不住|绷不住|撑不住|扛不住|兜不住|藏不住|受不住|禁不住|'
    r'不受控制地?|控制不住地?|情不自禁地?|不由自主地?|抑不住地?|止不住地?|停不下来|不停地?|不自觉地?|不顾一切地?|不顾|'
    r'毫不犹豫地?|毫不|不由得|不禁|被.{0,8}淹没|淹没|没入|'
    r'仿佛(?:失控|坠入|浸在|被.{0,6})[^，,。；;！!\n]{0,8}(?:般|似的)'
)
_PEAK_NON_SEX_RE = re.compile(
    r'泄了(?:气|底|劲|密|秘|露|嘴|漏|火)|'
    r'(?:泄出|喷涌而出)[^\n，,。；;！!]{0,14}(?:情绪|叹息|轻叹|笑意|委屈|软意|破绽|秘密|真话|哭声|哽咽|冷气|暖气|热气|灯光|光影|香气|香味|茶香|酒气|泪|水汽)|'
    r'(?:情绪|叹息|委屈|泪水|眼泪|灯光|香气|热气)[^\n，,。；;！!]{0,8}(?:泄出|喷涌而出)'
)
_PEAK_RESIDUAL_PHRASE_RE = re.compile(
    r'(?:刚|刚刚|刚才|方才|先前|此前|之前|早先|残余|残留|余留|混着|裹着|夹着)[^\n，,。；;！!]{0,8}(?:泄出|泄过|喷出|涌出)(?:来)?的[^\n，,。；;！!]{0,8}(?:爱液|淫水|花液|蜜液|热液|春水|潮水|清液|白浊)'
    r'|(?:刚|刚刚|刚才|方才|先前|此前|之前|早先)(?:那次|那场|一场|接连)?(?:高潮|绝顶|潮吹|泄身)(?:后|之后|的余韵|余韵|留下|残留|带来|抽干)'
)
_PEAK_STRICT_RE = re.compile(
    r'迎向.{0,4}高潮|迎来.{0,4}高潮|攀上.{0,4}高潮|高潮迭起|'
    r'泄出(?:了)?[^\n，,。；;！!]{0,8}(?:高潮|绝顶)|'
    r'(?:达到|到达|攀上|迎来|失控|彻底)绝顶|绝顶了|绝顶喷|高潮痉挛|高潮了|潮吹|泄身|彻底泄(?:身|了|出)?|'
    r'(?:到达|攀上|登临|冲上).{0,4}顶峰|彻底登顶|失控登顶|'
    r'(?:浑身|娇躯|小穴|花穴|腿根).{0,8}(?:骤然|猛地|失控).{0,6}(?:痉挛|绷直|抽搐).{0,10}(?:瘫软|泻出|涌出|喷出|失神)|'
    r'(?:失控|颤抖着?|痉挛着?|绷直着?|高潮|绝顶|花心|小穴|穴口|蜜穴|花穴|嫩逼|骚逼|下身|腿心|阴蒂|股间).{0,12}(?:喷水|喷涌而出|喷涌决堤|外涌喷溅|泄出|泄了(?!气|底|劲|密|秘|露|嘴|漏|火))|'
    r'(?:喷水|喷涌而出|喷涌决堤|外涌喷溅|泄出).{0,8}(?:爱液|淫水|花液|蜜液|热液|春水|潮水|清液|白浊)|'
    r'(?:爱液|淫水|花液|蜜液|热液|春水|潮水|滚烫洪流|洪流)[^\n，,。；;！!]{0,14}(?:外涌|喷溅|喷涌|决堤|涌出|喷出|泄出)|'
    r'(?:彻底|失控|真的|终于还是|一下子|猛地|颤着)泄了(?!气|底|劲|密|秘|露|嘴|漏|火)'
)
_LITERARY_CLIMAX_CUE_RE = re.compile(
    r'(?:弓起|反弓|绷直|绷紧).{0,10}(?:脊背|腰背|腰肢|娇躯|身子).{0,18}(?:颤抖|痉挛|抽搐|失神|瘫软|长吟|呜咽|失声)|'
    r'(?:脊背|腰背|腰肢|娇躯|身子)[^\n，,。；;！!]{0,10}(?:剧烈|猛地|高高|骤然)?(?:弓起|反弓|绷直).{0,18}(?:颤抖|痉挛|抽搐|失神|瘫软|高潮|绝顶|泄出|喷涌)|'
    r'(?:喉间|喉咙|唇间).{0,8}(?:溢出|逸出|破碎).{0,8}(?:长吟|泣音|哭腔|低吟|娇吟).{0,14}(?:瘫软|脱力|失神|痉挛|抽搐)|'
    r'(?:意识|理智|眼前).{0,8}(?:一片空白|彻底白|轰然炸开|炸成白光|彻底溃散|崩塌)|'
    r'(?:灭顶|席卷全身|冲垮理智).{0,8}(?:快感|浪潮|颤栗|余韵|高潮)|'
    r'(?:彻底|骤然|失控).{0,6}(?:缴械|溃堤|崩堤|失守).{0,10}(?:瘫软|抽搐|痉挛|泛潮|涌出)'
)
_PEAK_CONCESSIVE_RE = re.compile(
    r'(?:却|但|仍|还是|终究|最终|依然)[^\n。！？]{0,24}'
    r'(?:迎向.{0,4}高潮|迎来.{0,4}高潮|攀上.{0,4}高潮|高潮迭起|高潮痉挛|高潮了|'
    r'(?:达到|到达|攀上|迎来|失控|彻底)绝顶|绝顶了|潮吹|泄身|彻底泄(?:身|了|出)?|'
    r'(?:喷水|喷涌而出|泄出).{0,8}(?:爱液|淫水|花液|蜜液|热液|春水|潮水|清液|白浊)|'
    r'(?:失控|彻底|颤着)泄了(?!气|底|劲|密|秘|露|嘴|漏|火)|'
    r'内射|外射|射进|射在|射出|释放了)'
)


_HOST = '徐志北'
_ACTOR_NAMES = {alias: name for name in (*save_store.HEROINES, _HOST, '徐承邺') for alias in (name, name[1:])}
_ACTOR_NAMES.update({'我': _HOST, '你': _HOST, '母亲': '沈知韫', '妈妈': '沈知韫', '二姐': '徐念薇', '大嫂': '苏婉青'})
_PERSON = re.compile('|'.join(map(re.escape, _ACTOR_NAMES)) + '|她|自己')
_NOT_FACT = re.compile(
    r'没有|没曾|没能|没敢|没再|没去|没碰|没摸|没吻|没按|未曾|从未|并未|还未|尚未|未[碰摸吻按伸触]|'
    r'不曾|不再|并不|不会|不敢|不能|不要|拒绝|别[碰摸吻按动]|差点|险些|想要|想去|想象|想起|想[碰摸吻按伸]|'
    r'试图|打算|准备|计划|正要|将要|就要|要是|如果|假如|假设|倘若|或许|可能|仿佛|似乎|好像|本来|'
    r'昨天|昨晚|上次|当年|从前|以前|曾经|那天|回忆|记得|梦里|转述|听说|提到|提起|说过|说起|据说|描述|'
    r'照片|画中|画上|画像|录像|视频|电影|小说|选项|台词|剧本|草稿|念出|[？?]')
_STOP = re.compile(r'(?<!不)(?:停一下|停下来|停下|停手|住手|到此为止|不要了|叫停|喊停|说停|别继续|别再?[碰摸吻按]|放开我|抽回|撤回|推开|甩开|松开手|收回手|躲开|避开|^停[吧啊呀了！!。]*$)')
_CONTACT = re.compile(
    r'把手放在|手指落在|掌心贴在|吻在|轻压|轻柔地按|轻轻按|十指相扣|交扣|扣住|扣紧|捏住|轻捏|捏了捏|按住|轻按|按压|揉按|推揉|揉捏|揉搓|轻揉|慢揉|旋揉|一旋|揉了揉|握住|牵住|牵起|攥住|'
    r'轻触|碰到|碰了碰|触及|触碰|碰触|抚过|抚上|抚摸|轻抚|滑过|滑抚|摩挲|磨蹭|轻蹭|蹭过|擦过|擦拭|掠过|划过|刮过|捻揉|打着圈|'
    r'轻咬|吻上|吻住|亲吻|亲了亲|吻了吻|舔舐|吮吸|含住|贴上|贴到|贴住|贴紧|紧贴|覆上|覆在|理了理|勾了勾|'
    r'碾压|碾磨|碾过|研磨|刮磨|刮蹭|刮擦|搅弄|搅动|翻搅|揉磨|打转|画圈|抽送|抽插|抽动|顶到|顶住|顶进|顶入|顶撞|探入|探进|插入|插进|送进|刺入|挺入|挺送|没入|塞入|抵住|抵着|抵上|压住|贴着|勾舔|卷吮|舔吻|舔弄|含吮|吮吻|吸吮|吞吐|套弄|撸动|摩擦|蹭磨|揉弄|抓揉|撞击|冲撞|冲刺|耸动|挺腰|夹住|夹紧|绞紧|裹紧|狠操|操弄|操干|猛插|抽干|掐住|捧住|托住|托进|托起|抵在|顶在|探上|探到|探向|戳进|戳到|捣进|捣弄|伸进|伸入|挺进|塞进|埋进|'
    r'抱住|拥抱|搂住|揽住|贴耳低语|低唤|亲|吻|咬|舔|吮|蹭|摸|碰|触到|按|揉|抚|捏|握紧')
_PART = re.compile(
    r'大腿内侧|大腿根|大腿|腿根|腿心|腿间|小腿|腿肚|脚腕|脚后跟|脚跟|足跟|后跟|脚底|足底|脚踝|足踝|踝骨|踝关节|足弓|足尖|脚尖|脚背|足背|脚面|足面|脚趾|趾腹|趾缝|足心|脚心|玉足|赤足|右足|左足|双足|纤足|秀足|美足|柔足|右脚|左脚|双脚|赤脚|光脚|脚丫|小脚|鞋尖|'
    r'耳后|耳垂|耳廓|耳根|耳尖|耳畔|后颈|颈后|颈侧|脖颈|颈窝|围裙系带|喉头|喉咙|锁骨窝|锁骨|肩带|领口|胸口|胸部|胸乳|胸脯|酥胸|乳沟|乳肉|奶肉|乳尖|奶尖|奶头|奶子|大奶|乳房|双乳|乳头|乳晕|'
    r'唇瓣|嘴角|唇角|嘴唇|双唇|唇边|下巴|唇|手腕|腕骨|腕间|腕部|指腹|指尖|指节|指根|指缝|指间|手心|掌心|手背|手指|十指相扣|'
    r'花心|花穴|花径|宫口|蜜穴|肉穴|淫穴|骚穴|骚逼|嫩逼|逼缝|逼口|逼里|逼肉|阴唇|花唇|阴户|阴道口|阴道|穴里|穴内|穴心|穴壁|穴肉|穴口|阴蒂|小穴|'
    r'腰侧|腰间|腰肢|纤腰|腰窝|脸颊|肩头|肩膀|背部|后背|小腹|肚脐|鬓角|臀肉|臀瓣|臀缝|臀尖|翘臀|臀|屁股')
_CUE_PARTS = {
    'shen_foot_echo': r'脚踝|足踝|踝骨|踝关节|足弓|足尖|脚尖|脚背|足背|脚面|足面|脚趾|趾腹|趾缝|足心|脚心|足底|脚底|脚后跟|脚跟|足跟|后跟|玉足|赤足|右足|左足|双足|纤足|秀足|美足|柔足|右脚|左脚|双脚|赤脚|光脚|脚丫|小脚|鞋尖',
    'shen_ear_whisper': r'耳后|后颈|耳垂|颈后|贴耳低语',
    'xu_wrist_interlace': r'手腕|腕骨|腕间|腕部|指缝|指间|十指相扣',
    'xu_nape_press': r'后颈|颈后|耳垂|脖颈|颈窝|围裙系带',
    'su_collarbone_breath': r'锁骨|肩带|胸口|领口',
    'su_lip_finger': r'唇瓣|嘴角|唇角|嘴唇|双唇|唇边|下巴|唇',
}
_CARE_ACCEPT = re.compile(r'喝下|喝了|抿了|接过|接下|盖上|披上|靠上|躺下|点头|接受|任由|由着|同意|好啊|谢谢|^好[。！!]?$')
_CARE_OFFER = re.compile(r'递[来上给过了]|端[来给过了]|喂[给了到]|盖[好上了]|披[好上了]|擦[掉去干了]|拭[去干了]|扶[着住她]|揉[按了]|热敷|按摩|垫[好上了]')
_CARE_OBJECT = re.compile(r'水|茶|汤|毯|被|毛巾|外套|枕|汗|肩背|酸痛|酸胀|热敷|按摩|休息|躺下|坐下')
_CARE_PHYSICAL_OFFER = re.compile(
    r'(?:揽进|抱进|拥入|轻拥|轻轻抱|搂进|圈进)[^\n，。！？]{0,4}怀|'
    r'轻吻[^\n，。！？]{0,6}(?:额头|眉心|眼角|发顶|鬓角)|'
    r'(?:顺着|轻抚|轻拍|安抚地拍|缓缓抚)[^\n，。！？]{0,6}(?:脊背|后背|背|肩头|肩膀)|'
    r'替她(?:整理|理顺|拨开|拢好)[^\n，。！？]{0,6}(?:长发|发丝|碎发|鬓发)'
)
_CARE_PHYSICAL_ACCEPT = re.compile(
    r'依偎|靠进[^\n，。！？]{0,4}怀|蜷进[^\n，。！？]{0,4}怀|埋进[^\n，。！？]{0,4}(?:怀|胸口|颈窝)|'
    r'闭(?:上|着)眼(?:缓|歇|轻喘|靠|任)|顺从地靠|软软地靠|往.{0,3}怀里靠|静静靠着|缓过气|安静下来|微松了口气'
)
_CARE_NO = re.compile(r'婉拒|不用|不必|不要|拒绝|没接|没喝|不喝|推开|摇头|自己来|放着吧')
_PROVEN_SENSE = (
    r'目光(?:停|落|黏|定|盯)在?'
    r'|(?:视线|目光|余光|眼神)(?:无意间|不受控制地|下意识|直直|缓缓|顺着|悄然|避无可避地)?(?:扫过|掠过|落在|停在|黏在|撞上|定在|盯住|滑过).{0,16}(?:锁骨|腰线|腿|胸|乳|沟|黑丝|丝袜|裙摆|裙沿|颈|肩|脚踝|足弓|曲线|白腻|腻白|领口|安全带|轮廓)'
    r'|扫过.{0,6}(?:锁骨|腰线|腿|胸|黑丝|裙摆|颈侧)'
    r'|看得.{0,6}(?:脸热|心跳|失神|发紧|口干|发干|喉结)|看红了脸|撞见|走光|看见.{0,8}(?:裸露|春光)|半敞'
    r'|(?:上胸|乳沟|胸乳|双乳|乳肉|奶子|雪白沟壑|白腻|腻白|雪白春光|春光|脚踝|足弓|肩窝|嫩肉|丰腴弧线).{0,24}(?:晃进|落进|露进|映进|闯进|直白露|直白落|毫无遮拦|敞露|展露|无所遁形|托出|撑开|撑得紧绷|绷紧)'
    r'|(?:领口|肩带|衣襟|开衫|针织|真丝|蕾丝|衣料).{0,18}(?:滑开|滑落|溜滑|歪|塌开|斜斜敞着|敞开|绷紧|撑得紧绷|撑开|发鼓).{0,26}(?:锁骨|肩窝|上胸|胸前|胸口|胸乳|双乳|乳沟|乳肉|雪白|奶白|白腻|腻白|春光|弧度|弧线|轮廓|起伏)'
    r'|(?:真丝|针织|开衫|蕾丝|衣料|领口|肩带).{0,16}(?:胸前|胸口|双乳|胸乳|丰腴|饱满).{0,12}(?:绷紧|紧绷|撑得|托出|勾勒)'
    r'|(?:裤管|裤脚|裙摆|裙沿|衣摆).{0,12}(?:滑落|滑开|撩起|卷起|掀起|露出.{0,4}).{0,14}(?:小腿|脚踝|足踝|足弓|大腿|膝|白腻|瓷白|雪白)',
    r'闻到|嗅到'
    r'|(?:体香|幽香|暗香|香氛|馨香|香气|浴香|冷香|发香|甜香|奶香).{0,18}(?:鼻|扑面|扑在|扑来|萦绕|袭来|钻进|漫开|漾开|拂过|交织|弥漫|散开|压来|掠过)'
    r'|(?:迎面|扑面|拂过鼻端|掠过鼻端|钻进鼻尖|漫去|压过来).{0,12}(?:体香|幽香|暗香|香氛|馨香|浴香|冷香|发香|甜香|奶香)'
    r'|(?:男人气息|男性气息|阳刚气息|温热气息|湿暖气息|清冽温热|清冽少年气|少年气|清冽气息|青涩气息|炙热气息|滚烫气息|荷尔蒙).{0,18}(?:压过来|漫去|扑在|扑面|交织|袭来|萦绕|拂过|扫过|裹挟|涌来|漫开|飘来|钻进)'
    r'|贴(?:近|在).{0,4}(?:颈|锁骨|发间).{0,8}(?:嗅|闻|气息)|气息.{0,5}鼻',
    r'(?:听见|听到).{0,14}(?:低语|轻语|呢喃|喘息|轻喘|低喘|娇喘|呻吟|水声|心跳|耳畔|耳边|耳膜|嗓音|声线|压低|暗哑|沙哑|吐息|呼气)'
    r'|(?:落进|钻进|传进|撞进)耳[畔边侧膜]'
    r'|(?:贴着|凑到|俯身).{0,8}耳[畔边侧]?.{0,10}(?:低语|轻语|呢喃|喘息|吐气|呼气|唤)|低语.{0,6}耳|耳[畔边侧].{0,8}(?:喘息|低语|轻语|呢喃|吐息|呼气|热气)|温热.{0,4}(?:喘息|呼吸|吐息).{0,6}(?:耳|颈|喉结|下颌)',
)
_SENSE_REACTION_RE = re.compile(
    r'裸露|春光|走光|心跳(?:加快|加速|漏拍|骤快|紊乱|乱了|沉跳)?|脸热|耳热|脸红|'
    r'(?:耳根|耳尖|耳垂|脸颊|双颊|脸上|眼尾|颈窝|锁骨).{0,8}(?:一红|红了|泛红|发红|薄红|微红|淡粉|薄粉|泛粉|发粉|潮红|绯红|红透|红得|染红|滚烫|发烫)|'
    r'(?:热血|热意|红晕|绯红|潮红|薄红|滚烫).{0,8}(?:冲上|涌上|爬上|漫上|烧上|泛上).{0,8}(?:双颊|脸颊|耳根|耳尖|耳垂|眼尾|颈侧|锁骨)|'
    r'泛红|潮红|绯红|羞红|失神|发烫|酥麻|一颤|微颤|轻颤|'
    r'(?:呼吸|气息).{0,4}(?:一滞|一乱|微乱|乱了|微促|急促|卡住|卡在|发紧|发重|发软)|'
    r'胸口.{0,6}(?:急促|剧烈)起伏|'
    r'(?:后背|背脊|脊背|浑身|身子).{0,8}(?:沁出|渗出|泛起|窜起|涌起).{0,6}(?:薄热|细汗|热意|电流|酥麻)|'
    r'双腿.{0,12}并拢|脚趾.{0,10}蜷紧|烘软|软了骨头|指尖微蜷|喘息|滚烫|燥热'
)
_HEROINE_REACT_STRICT_RE = re.compile(
    r'脸热|耳热|脸红|'
    r'(?:耳根|耳尖|耳垂|脸颊|双颊|脸上|眼尾|颈窝|锁骨).{0,8}(?:一红|红了|泛红|发红|薄红|微红|淡粉|薄粉|泛粉|发粉|潮红|绯红|红透|红得|染红|滚烫|发烫)|'
    r'(?:热血|热意|红晕|绯红|潮红|薄红|滚烫).{0,8}(?:冲上|涌上|爬上|漫上|烧上|泛上).{0,8}(?:双颊|脸颊|耳根|耳尖|耳垂|眼尾|颈侧|锁骨)|'
    r'泛红|潮红|绯红|羞红|失神|酥麻|一颤|微颤|轻颤|剧颤|骤颤|猛颤|泪珠|眼泪|泪水|泛泪|'
    r'(?:呼吸|气息).{0,4}(?:一滞|一乱|微乱|乱了|微促|急促|卡住|卡在|发软)|'
    r'胸口.{0,6}(?:急促|剧烈)起伏|'
    r'(?:后背|背脊|脊背).{0,8}(?:沁出|渗出|泛起).{0,6}(?:薄热|细汗|热意)|'
    r'双腿.{0,12}并拢|脚趾.{0,10}蜷紧|烘软|软了骨头|指尖微蜷|喘息'
)
_HOST_AROUSAL_RE = re.compile(
    r'(?:小腹|下腹|腹底).{0,14}(?:燥热|燥意|发烫|滚烫|发紧|发胀|发硬|滞胀|滞意|灼热|火热|窜起|涌起|一紧|一热|一滚|绷紧|绷得|发沉)'
    r'|(?:燥热|燥意|滚烫|灼热|滞意|滞胀|冲动).{0,10}(?:小腹|下腹|腹底|直冲脑门|窜起|涌起)'
    r'|喉结.{0,6}(?:滚|动|发干|微紧)|喉间发紧'
    r'|眸色(?:微|骤)暗|眼底(?:发|一)暗'
    r'|心口.{0,4}(?:一紧|沉跳|猛跳|发烫)'
    r'|呼吸.{0,4}(?:重了半拍|沉了半拍|一重|一滞|微沉|骤沉|发沉)|气息(?:一|微)沉'
    r'|血脉偾张|理智.{0,4}(?:绷紧|发紧|差点绷断)|压(?:不太)?住.{0,6}(?:燥热|冲动|火气|燥意)|压下.{0,4}燥意'
    r'|(?:胯下|腿间|裤裆|阳物|肉棒).{0,8}(?:发硬|发胀|硬起|顶起|滚烫|绷紧)'
)
_HOST_AROUSAL_NON_SEX_RE = re.compile(
    r'痛经|经期|生理期|胃痛|肚子痛|腹痛|吃坏|着凉|冷饮|气得|怒火|生病|发烧|受伤|伤口|中暑|紧张得胃'
)
_HOST_CLAUSE_STRIP_RE = re.compile(
    r'(?:让你|令你|叫你|使你|你|我|徐志北|志北)[^\n，,。；;！!]{0,18}'
    r'(?:小腹|下腹|腹底|喉结|心口|呼吸|发烫|滚烫|燥热|燥意|滞意|滞胀|发紧|发胀|发沉)'
    r'[^\n，,。；;！!]{0,16}'
)
_SENSE_POLITE_SCENT_RE = re.compile(r'茶香|饭香|菜香|咖啡香|墨香|书香|递茶|递水|沏茶|泡茶|端茶|倒水')
_SENSE_NEG_OR_HEARSAY_RE = re.compile(
    r'提到|闻说|听说|打听|回想|想象|谈论|别人|她的朋友|照片|画中|画上|说(?:起|道|到|过|着)|'
    r'(?:没|未|并未|不曾|并不)(?:脸热|脸红|耳热|耳根红|心跳|发烫|一颤|呼吸一滞|在意|动容|反应)|'
    r'心跳平稳|呼吸平稳'
)
_SENSE_CALM_MASK_RE = re.compile(r'神色如常|神色平静|毫无波澜|面不改色')


def _person_refs(text, cast, speaker=''):
    refs = []
    for match in _PERSON.finditer(text):
        word = match[0]
        if word == '她':
            who = next((h for _, h in reversed(refs) if h in cast), '')
            who = who or (speaker if speaker in cast else cast[0] if len(cast) == 1 else '')
        elif word == '自己':
            who = refs[0][1] if refs else speaker
        else:
            who = _ACTOR_NAMES[word]
        refs.append((match.start(), who))
    return refs


_HEROINE_ACTIVE_CROSS_RE = re.compile(
    r'(?:(?:反手|顺手|起身|主动)?(?:锁上门|反锁|落锁|关上门)[^\n，,。；;！!]{0,16}(?:解开|褪下|滑下|脱下|摘下|贴近|贴进|扑进|靠进|吻|抱|搂|环住|跨坐|坐进))|'
    r'(?:(?:主动|亲自|自己|抬手|指尖|缓缓|径直)(?:解开|解下|褪下|拉下|拨开|滑下|脱下|掀开)(?:了)?(?:(?:真丝|蕾丝|贴身|居家|吊带)?(?:肩带|睡裙|睡衣|浴袍|裙摆|裙带|衣襟|丝袜|内衣)|(?:衬衫|外衣|扣子|纽扣)[^\n，,。；;！!]{0,8}(?:贴|靠|露|滑|跨|吻|抱|胸|肩|怀)))|'
    r'(?:(?:主动|率先|反过来|俯身|径直|干脆)?(?:跨坐|坐进|贴进|扑进|环住|搂住|勾住)(?:了|在|到)?[^\n，,。；;！!]{0,8}(?:徐志北|志北|我|你|他)(?:的)?(?:腿上|怀里|身上|胸口|脖颈|脖子|腰))'
)


def _contact_details(text, speaker, cast):
    """Resolve anatomy owners locally. A byline can supply a subject, never a missing object."""
    refs = _person_refs(text, cast, speaker)
    verb = _CONTACT.search(text)
    service = _MALE_DIRECT_STIM_SERVICE_RE.search(text)
    core = _MALE_DIRECT_STIM_CORE_RE.search(text)
    oral_rel = _MALE_ORAL_RELEASE_RE.search(text) if not core else None
    ext_rel = _MALE_EXTERNAL_RELEASE_RE.search(text) if not (core or oral_rel) else None
    raw_active_cross = _HEROINE_ACTIVE_CROSS_RE.search(text)
    active_cross = None
    active_cross_subject = ''
    if raw_active_cross:
        _ac_before = [(i, h) for i, h in refs if i < raw_active_cross.start()]
        _ac_subj = _ac_before[-1][1] if _ac_before else speaker
        _ac_other_male = any(h not in (*cast, _HOST) for _, h in refs) or bool(re.search(r'徐承邺|承邺|大哥|丈夫', text))
        _ac_host_partner = (not _ac_other_male) and (
            any(h == _HOST for _, h in refs)
            or bool(re.search(
                r'(?:徐志北|志北|你|我|他)(?:的)?(?:怀|身|胸|腿|脖|腰|手|唇|面前|眼前|跟前)'
                r'|(?:朝|向|贴近|贴进|扑进|靠进|吻|抱|搂|环住|勾住|压向|跨坐|坐进)[^\n，,。；;！!]{0,6}(?:徐志北|志北|你|我|他)',
                text,
            ))
        )
        if _ac_subj in cast and _ac_host_partner:
            active_cross = raw_active_cross
            active_cross_subject = _ac_subj
    if not (verb or service or core or oral_rel or ext_rel or active_cross):
        return
    start = min(m.start() for m in (verb, service, core, oral_rel, ext_rel, active_cross) if m)
    before = [(i, h) for i, h in refs if i < start]
    subject = before[0][1] if before else speaker
    if active_cross and start == active_cross.start():
        subject = active_cross_subject
    if speaker == _HOST and before and re.search(r'(?:给|替|帮|对|朝|向|与|同|和|把|将|顺着|沿着|贴着|隔着|托着|捧着|握着|捏着|按着|抵着|对着|朝着|向着|在)$', text[:before[0][0]]):
        subject = speaker
    passive = re.search(r'被(徐志北|志北|我|你|沈知韫|苏婉青|徐念薇)', text[:start])
    if passive:
        subject = _ACTOR_NAMES[passive[1]]
    if re.search(r'亲手|亲自|亲眼|亲口|亲耳|亲身|按照|按时|握手|吻痕|触感|触觉|接触面|触发|摸索',text[start:]) and verb and verb[0] in ('亲','按','吻','触','摸'):
        return
    pre_ctx = _PEAK_HARMLESS_MOD_RE.sub(
        '',
        re.sub(r'不轻不重|不疾不徐|不紧不慢|不急不缓|不徐不疾|不偏不倚|不松不紧|不温不火|不动声色|不着痕迹|毫不停歇|不容拒绝|不容抗拒', '', text[:start]),
    )
    if re.search(r'(?:不|没|未|别|禁止|拒绝|避免|放弃|试着|想象|想要|想|要|将要|即将|等会儿|待会儿|明天|曾|上一回|本想|原本|能否|是否|要不要|打算|回想|想起|打消).{0,6}$', pre_ctx):
        return
    if re.search(r'没有|并未|未曾|没能|不曾|还没|如果|假如|曾经|说过|提起|讲述|转述|想到|梦见|谈到|想要|打算|差点|险些|看上去像|计划|说要|声称|记起',text):
        return
    if subject not in (*cast, _HOST) or re.search(r'看着|看见|望着|注视|目光|视线|指着|以为|好奇|担心|问道|说道|建议|提醒|示意|要求|听到|文字|写下|听闻|记起|说|谈论|聊起|举例|推测|盼着|期待|描绘', text[:start]):
        return
    # A service requires a present partner and a real target, not a quoted name of an act.
    if service or core or oral_rel or ext_rel:
        names = {h for _, h in refs if h in cast}
        if subject in cast:
            names.add(subject)
        if not names and len(cast) == 1 and subject == _HOST:
            names = {cast[0]}
        if len(names) != 1 or any(h not in (*cast, _HOST) for _, h in refs):
            return
        partner = next(iter(names))
        if service and not core and not oral_rel and not ext_rel and subject != partner:
            return
        if service and not core and not oral_rel and not ext_rel and not any(h == _HOST for _, h in refs) and not re.search(r'他[的那]|为他|替他', text):
            return
        if (core or oral_rel or ext_rel) and subject != _HOST and not any(h == _HOST for _, h in refs) and '他' not in text:
            return
        if core and _NON_PENILE_CORE_TOOL_RE.search(text) and not _EXPLICIT_PENILE_RE.search(text):
            # 指交/舌舔/情趣玩具刺激女主核心：保留女主 core 开发与 rank=3，但不计入主角阴茎 core 射精刺激
            yield subject, partner, 'core', 'core', '', 3
            return
        if oral_rel and not core:
            yield subject, partner, 'oral', 'oral', 'service', 4
            return
        if ext_rel and not core:
            ext_zone = next((z for z, p in _BODY_ACT_PATTERNS.items() if p.search(text)), '')
            yield subject, partner, ext_zone, ext_zone, 'external', 3
            return
        zone = 'core' if core else next((z for z,p in _BODY_ACT_PATTERNS.items() if p.search(text)), '')
        yield subject, partner, zone, zone, 'core' if core else 'service', 4 if core else 3
        return
    if not (verb or active_cross):
        return
    # Keep ordinary hand-holding out of body-zone credit and require a partner for self-directed verbs.
    _heroine_guard_veto = bool(
        subject in cast
        and re.search(r'制止|阻止|拦住|推开|挣脱|躲开|避开|拒绝|不许|别碰|扶稳|搀扶|站稳|支撑|把脉|包扎|涂药|擦汗|失足|没站稳|跌进|撞进', text)
    )
    _heroine_explicit_kiss = bool(
        subject in cast and not _heroine_guard_veto
        and re.search(
            r'(?:(?:主动|率先|反过来|踮脚|俯身|仰头|勾住.{0,8}|拽着.{0,8}|拉住.{0,8}|捧住.{0,8}|反手.{0,10})?(?:轻吻|深吻|热吻|吮吻|吻住|吻上|吻了|亲吻|亲上|覆上|贴上)(?:了)?(?:徐志北|志北|我|你|他)的?(?:双唇|嘴唇|唇瓣|唇角|嘴角|唇)'
            r'|(?:踮脚|俯身|主动|率先|反过来)(?:凑上前|贴上来|仰起脸).{0,6}(?:深吻|轻吻|吻住|吻上|吻了|亲上))',
            text,
        )
    )
    if subject in cast and active_cross and not _heroine_guard_veto:
        if _heroine_explicit_kiss:
            yield subject, subject, '亲吻', 'oral', 'reciprocal', 2
            return
        yield subject, subject, '贴近', 'chest', 'reciprocal', 2
        return
    if not verb:
        return
    if subject in cast and (
        (any(person not in (*cast, _HOST) for _, person in refs) and not any(person == _HOST for _, person in refs))
        or (not any(person == _HOST for _, person in refs) and not re.search('他(?:的|身|掌|手|唇|怀|腿|胸|领)', text))
    ):
        return
    if subject in cast and not _heroine_guard_veto:
        if re.search(r'主动(?:牵住|握住|牵起|扣住)(?:了)?(?:徐志北|志北|我|你|他)的?(?:手|手腕|手指|手背|十指)', text):
            yield subject, subject, '手', '', 'reciprocal', 1
            return
        if _heroine_explicit_kiss:
            yield subject, subject, '亲吻', 'oral', 'reciprocal', 2
            return
        if re.search(
            r'(?:牵起|握住|抓起|引着|拉过|按住)(?:了)?(?:徐志北|志北|我|你|他)的手.{0,10}(?:按向|按在|覆上|贴上|放向|放在|探向|探入|滑进)'
            r'|(?:俯身|主动|率先|反过来)?(?:跨坐|坐进|压向|压上)(?:了|在|到)?(?:徐志北|志北|我|你|他)的?(?:腿上|怀里|身上|胸口)',
            text,
        ):
            yield subject, subject, '贴近', 'chest', 'reciprocal', 2
            return
    parts = list(_PART.finditer(text))
    if not parts and re.search(r'亲吻|拥抱|搂住|抱住|贴耳低语|十指相扣', text):
        parts = [verb]
    _host_tool_hand_words = {'手心', '掌心', '手背', '手指', '指腹', '指尖', '指节', '指根', '手腕'}
    _has_non_hand_part = any(p[0] not in _host_tool_hand_words for p in parts)
    _oral_erotic_v = bool(re.search(r'吻|亲了亲|亲吻|吮|舔|轻咬|咬|含|摩挲|轻吹|吐息|贴耳低语|热气|气音', text))
    _intimate_erotic_v = bool(re.search(
        r'吻|亲了亲|亲吻|吮|舔|轻咬|爱抚|摩挲|磨蹭|揉捏|揉按|抓揉|揉弄|抠弄|探入|探进|含住|缠绵|挑逗|'
        r'抽插|抽送|抽动|顶弄|顶撞|撞击|冲撞|碾过|碾压|研磨|碾磨|刺入|挺入|没入|插入|耸动|挺腰|摩擦|按揉|掐|贴磨',
        text,
    ))
    for part in parts:
        tail = text[part.end():]
        if re.match(r'(?:上|边|旁|处|附近|旁边|边上|外侧)?的?(?:高跟|黑丝|[红白黑皮布长短凉]鞋|鞋|袜|手表|表带|饰品|项链|手链|衣|纽扣|画|照片|伤口|绷带|纱布|药膏|水杯|纸|笔|杯|标签|支架|布料|丝带)', tail):
            continue
        if (part.start() < start
                and not re.search(r'被|让|给|主动|贴|蹭|压|抵|扣|相扣|按|吻|握|抚|揉|托|捧|捏|滑|旋|掐|覆|牵|攥', text[part.start():])
                and not re.search(r'[把将][^，,。；;！!]{0,12}$', text[:part.start()])):
            continue
        # 防主角手掌/手指作为施力工具被错归为女主 hand 开发
        if subject == _HOST and part[0] in _host_tool_hand_words:
            _pre10 = text[max(0, part.start() - 10):part.start()]
            _pre6 = text[max(0, part.start() - 6):part.start()]
            _post12 = text[part.end():min(len(text), part.end() + 12)]
            _heroine_poss = bool(re.search(r'(?:她|自己|沈知韫|苏婉青|徐念薇|知韫|婉青|念薇)的?(?:修长|纤细|冷白|柔软|微凉|白皙|细腻|细滑|戴着婚戒的)?$', _pre10))
            _heroine_after_hand = bool(re.search(r'(?:她|沈知韫|苏婉青|徐念薇|知韫|婉青|念薇)', text[part.end():]))
            _obj_held_in_self_hand = bool(
                re.search(r'(?:扣在|握在|拢在|藏在|攥在|捏在|托在|夹在|放在|落在)$', _pre6)
                and not re.search(r'(?:唇印|吻印|红印|指印)', text[:part.start()])
                and not re.search(r'(?:牵过|握住|拉过|托起)(?:她|沈知韫|苏婉青|徐念薇|知韫|婉青|念薇)的手', text[:part.start()])
                and re.search(
                    r'玉印|方印|墨玉印|印章|方匣|玉匣|神匣|秘匣|玉佩|墨玉|杯|瓶|盒|手机|纸|钥匙|薄片|晶胶|晶囊|微晶|'
                    r'手串|扳指|吊坠|香囊|毛巾|茶托|折页|单据|钢笔|文件|木珠|茶匙|折扇|怀表|香炉|书签|戒指|秘戒|银匙|画册',
                    text[:part.start()],
                )
            )
            if not _heroine_poss and (
                _has_non_hand_part
                or _heroine_after_hand
                or _obj_held_in_self_hand
                or re.search(r'(?:用|以|伸出|抬起|将|把|借)?(?:自己|我|你|徐志北|志北)的?$', _pre6)
                or re.match(r'(?:用力|缓缓|轻轻|轻柔地?|温柔地?|慢慢|稳稳|顺手|隔着|隔衣|隔布|直接|顺势|反复|重重|狠狠|细细|不轻不重地?|不疾不徐地?|微微|略微|悄然|地){0,3}(?:按|轻按|贴|揉|轻揉|推揉|揉按|捏|轻捏|摸|抚|轻抚|搓|掐|擦|划|滑|探|游走|摩挲|磨蹭|压|轻压|抵|托|捧|扣|抓|搅|刮|碾|戳|伸|覆|蹭|旋|一旋|画圈|打转)', _post12)
                or re.search(r'杯壁|杯身|茶杯|瓷杯|门框|桌沿|棱角|扶手|靠垫|抱枕|方向盘|手机|水杯|纸袋|门把手', text[part.end():])
            ):
                continue
        owners = [(i,h) for i,h in refs if i < part.start()]
        owner = owners[-1][1] if owners else ''
        if part[0] == verb[0] and refs:
            owner = refs[-1][1]
        # 单女主场景：徐志北动作子句里没写“她/名字”的身体部位，默认归属唯一在场女主（排除主角自己/工具部位）
        if (not owner or (
            owner == _HOST
            and part[0] not in _host_tool_hand_words
            and not re.search(r'(?:用|以)(?:自己|我|你|徐志北|志北)?的?$', text[max(0, part.start() - 6):part.start()])
            and not re.search(r'(?:自己|我|你|徐志北|志北)的$', text[max(0, part.start() - 6):part.start()])
            and not re.search(r'自己的[^\n，,。；;！!]{0,6}$', text[max(0, part.start() - 10):part.start()])
        )) and len(cast) == 1 and subject == _HOST:
            owner = cast[0]
        if (owner == _HOST and subject in cast and not _heroine_guard_veto and part[0] in ('唇','双唇','嘴唇','唇瓣','唇角','嘴角')
                and re.search(r'(?:主动|率先|反过来|踮脚|俯身|仰头|反手)?.{0,6}(?:轻吻|吻住|吻上|吻了?|亲吻|覆上)(?:了)?(?:徐志北|志北|我|你|他)的?(?:双唇|嘴唇|唇瓣|唇角|嘴角|唇)', text)):
            yield subject, subject, '亲吻', 'oral', 'reciprocal', 2
            continue
        if owner == _HOST and subject in cast and part[0] == '十指相扣':
            owner = subject
        elif owner == _HOST and subject in cast and not _heroine_guard_veto and re.search(r'主动.{0,6}(?:扣住|握住|牵住|十指相扣)',text) and part[0] in ('手腕','手指','手背'):
            yield subject, subject, '十指相扣' if '十指相扣' in text else part[0], '', 'reciprocal', 1
            continue
        if owner not in cast:
            continue
        if subject != _HOST and subject != owner:
            continue
        if subject == owner and not re.search(r'他|你|志北|我|十指相扣', text):
            continue
        if part.start() >= verb.end() and (part.start()-verb.end() > 18 or re.search(r'看|说|盯|问|旁边|旁的|边的|画着|发现',text[verb.end():part.start()])):
            continue
        if re.search(r'着.{0,4}(?:旁边|旁的)|拿起|杯子|玻璃|柜子|衣架|鞋柜|手表|画框|搭扣|手镯', text[verb.end():part.start()]):
            continue
        if re.search(r'量脉|把脉|诊脉|检查|包扎|上药|涂药|搀扶|扶稳|扶她|扶着|扶起|站稳|支撑|支架|试脉|不小心|无意碰|碰巧|测脉|擦汗|擦去|理顺', text):
            continue
        zone = ''
        key = part[0]
        if re.fullmatch(_CUE_PARTS['shen_foot_echo'],key):
            zone = 'foot'
        elif re.fullmatch(_CUE_PARTS['xu_wrist_interlace']+'|手心|掌心|手指|手背|指腹|指尖|指节|指根',key):
            zone = 'hand'
        elif re.fullmatch(r'胸部|胸乳|乳房|双乳|乳头|乳晕|胸口|锁骨|乳肉|奶肉|乳尖|奶头|奶尖|奶子|大奶|胸脯|酥胸|乳沟|锁骨窝',key):
            zone = 'chest'
        elif re.fullmatch(r'腰窝|腰肢|纤腰', key) and _intimate_erotic_v:
            zone = 'chest'
        elif re.fullmatch(r'嘴唇|双唇|唇|唇瓣|唇角|嘴角',key):
            zone = 'oral'
        elif re.fullmatch(r'耳垂|耳后|耳廓|耳根|耳尖|耳畔|后颈|颈后|颈侧|脖颈|颈窝', key) and _oral_erotic_v:
            zone = 'oral'
        elif key == '脸颊' and re.search(r'深吻|热吻|吻住|亲吻|缠吻|舌吻', text):
            zone = 'oral'
        elif re.fullmatch(r'小穴|阴蒂|穴口|穴里|穴内|穴心|穴壁|穴肉|花心|花穴|蜜穴|肉穴|淫穴|骚穴|骚逼|嫩逼|逼缝|逼口|逼里|逼肉|阴唇|花唇|阴户|阴道',key):
            zone = 'core'
        elif re.fullmatch(r'大腿内侧|腿根|腿心|腿间|翘臀|臀瓣|臀肉|臀缝', key) and _intimate_erotic_v:
            zone = 'core'
        intimate = bool(
            zone == 'core'
            or re.search(
                r'吻|亲了亲|吮|舔|轻咬|爱抚|摩挲|磨蹭|揉捏|揉按|推揉|轻揉|慢揉|旋揉|一旋|按揉|抓揉|揉弄|揉搓|揉了揉|'
                r'轻捏|捏住|捏了捏|轻压|按压|滑过|滑抚|蹭过|轻蹭|刮摩|刮蹭|画圈|打转|紧贴|托住|托进|托起|覆上|覆在|抵上|掐住|'
                r'含住|缠绵|挑逗|十指相扣|抽插|抽送|抽动|顶弄|顶撞|撞击|冲撞|碾过|碾压|研磨|碾磨|刺入|挺入|没入|插入|耸动|挺腰|摩擦',
                text,
            )
            or any(p.search(text) for p in _BODY_ACT_PATTERNS.values())
        )
        _has_tier2_verb = bool(re.search(r'吻住|吻上|亲吻|深吻|热吻|拥吻|揉按|推揉|揉捏|按揉|抓揉|揉弄|揉搓|旋揉|摩挲|磨蹭|爱抚|缠绵|挑逗|碾|刮摩|抽插|抽送|顶弄|撞击', text))
        _deep_core_part = bool(re.fullmatch(
            r'小穴|阴蒂|穴口|穴里|穴内|穴心|穴壁|穴肉|花心|花穴|花径|宫口|蜜穴|肉穴|淫穴|骚穴|骚逼|嫩逼|逼缝|逼口|逼里|逼肉|阴唇|花唇|阴户|阴道口|阴道',
            key,
        ))
        _deep_oral_chest_part = bool(
            zone in ('core', 'chest')
            or re.fullmatch(r'乳头|乳晕|乳尖|奶头|奶尖|乳房|双乳|胸部|胸乳|胸脯|酥胸|奶子|大奶|乳肉|奶肉', key)
        )
        _explicit_bare_chest = bool(
            zone == 'chest'
            and re.fullmatch(r'乳房|双乳|乳头|乳晕|乳尖|奶头|奶尖|奶子|大奶|乳肉|奶肉|胸脯|酥胸|胸部|胸乳', key)
            and re.search(r'裸露|赤裸|毫无遮拦|直接探进|敞松|敞开|衣襟|覆上|覆在|揉|攥|握|捏|托|罩住', text)
        )
        _has_suck_lick = bool(re.search(r'吮吸|舔舐|含住', text))
        rank = (
            3 if (_deep_core_part or (_has_suck_lick and _deep_oral_chest_part))
            else 2 if (intimate and (_has_tier2_verb or _has_suck_lick or _explicit_bare_chest or not re.search(r'轻吻|轻轻吻|轻抚|轻压|轻捏|轻揉|轻蹭|蹭过|滑过|滑抚|托住|托进|托起|紧贴|覆上|覆在|十指相扣', text)))
            else 1
        )
        yield subject, owner, key, zone if intimate else '', '', rank


_INTIMATE_COY_PLEA_RE = re.compile(
    r'(?:moaning|panting|breathless|shaky breath|soft gasp|choked|husky|'
    r'哈啊|唔嗯|嗯啊|太深了|好胀|受不了|受不住|要到了|顶到最里头|快放妈起来|放妈起来|念薇快回来了|老周快|别总蹭|轻一点|慢点动)',
    re.I,
)
_HARD_REFUSAL_STOP_RE = re.compile(
    r'滚开|滚出去|恶心|放开我|别碰我|住手|绝不可能|不许再碰|冷着脸|脸色一沉|冷声|厉声|一把推开|用力推开|狠狠推开|甩开|'
    r'认真摇(?:了)?摇头|偏过脸|推拒着起身|挣脱起身|退到门边|'
    r'(?<!放弃)(?<!无力)(?<!不再)(?<!没了)(?<!失去)(?:挣扎|反抗)|强行|按住双手|哭喊|求你停|狠狠咬|打了他一巴掌|扇了一巴掌|很痛|好疼|弄疼'
)
_LATER_YIELD_RE = re.compile(
    r'双臂环紧|环住你的脖颈|放弃挣扎|贴进你颈侧|迎合|软塌|顺从|依偎|抱紧你|靠进你怀|任由'
)
_BEAT_RECONCILE_RE = re.compile(
    r'主动(?:靠过来|靠近|贴近|挽住|牵住|握住|抱住|环住|吻|亲|拉过|坐进|依偎)|'
    r'冷静下来.{0,12}(?:靠|挽|牵|握|抱|吻)|主动示好|软下(?:态度|神色).{0,8}(?:靠|牵|抱)'
)


def is_hard_stop(row) -> bool:
    """True for real stop facts that are neither soft coy pleas nor superseded by a later reconciled cluster beat."""
    return bool(
        isinstance(row, dict)
        and row.get('kind') == 'stop'
        and not row.get('soft_coy_stop')
        and not row.get('superseded_by_beat')
    )


def is_terminating_stop(row) -> bool:
    """True for stop facts that genuinely terminate/block subsequent physical contact (excludes ongoing resisted intimacy)."""
    return bool(is_hard_stop(row) and not row.get('resisted_ongoing'))


def action_facts(messages, active_cast, *, player_input='', beat_boundaries=None, intimate_hint=False):
    """Ordered transaction-local facts. Offsets refer to message text, never to the decision or a model tag."""
    cast = sorted(set(active_cast or ()) & set(save_store.HEROINES))
    result, seen, stopped, pending = [], {}, set(), {}
    hard_boundary_stopped = set()
    _beat_boundary_set = {int(b) for b in (beat_boundaries or ()) if isinstance(b, int) and b > 0}
    cur_beat_idx = 0
    _player_paused_global = False
    _in_deep_intimate = bool(intimate_hint)
    recent_host_stim = None
    recent_heroine_stim = {}
    seen_host_sense = set()
    seen_sense_global = set()
    exclusions = []
    for fragment in re.split(r'[，,。；;！!\n]',str(player_input or '')):
        if re.search(r'(?:不|没|未|别|禁止|拒绝|避免)(?:会|再|有|要|去|想|敢)?(?:触|碰|亲|吻|摸|按|靠|揉|握|抚|蹭|伸手|接触)',fragment):
            specific = {h for _,h in _person_refs(fragment,cast) if h in cast}
            exclusions.append((specific or set(cast),set(_PART.findall(fragment))))
    if re.search(r'^(?:我|请)?(?:先)?(?:停一下|停下来|停下|暂停|停手|停止|住手|别继续|到此为止|不要了|结束互动|停)(?=$|接触|亲吻|拥抱|动作|互动|休息|[吧，。！! ,）)])', str(player_input or '').strip(' （(')):
        _player_paused_global = True
        stopped.update(cast)
        hard_boundary_stopped.update(cast)
        for who in cast:
            result.append(dict(order=len(result),message_index=None,offset=0,evidence=str(player_input)[:80],
                               kind='stop',heroine=who,initiator=_HOST,target=who,region='',observers=[],
                               occurred=True,result='stopped',beat_index=0))
    msg_list = list(messages or ())
    for index, msg in enumerate(msg_list):
        if index in _beat_boundary_set and not _player_paused_global:
            cur_beat_idx += 1
            # 跨拍边界仅自动解除非硬边界的局部抽身，硬边界（boundary=True）须在新拍见本人明确和解/主动示好才解除
            stopped.intersection_update(hard_boundary_stopped)
            recent_host_stim = None
            recent_heroine_stim.clear()
        kind = msg.get('kind')
        if (cur_beat_idx > 0 and not _player_paused_global
                and kind in ('action', 'narration')
                and msg.get('speaker') in hard_boundary_stopped):
            _rec_who = msg.get('speaker')
            _rec_txt = str(msg.get('text') or '')
            if _BEAT_RECONCILE_RE.search(_rec_txt) and not _HARD_REFUSAL_STOP_RE.search(_rec_txt):
                stopped.discard(_rec_who)
                hard_boundary_stopped.discard(_rec_who)
                for _prev_r in result:
                    if (_prev_r.get('kind') == 'stop' and _prev_r.get('heroine') == _rec_who
                            and not _prev_r.get('soft_coy_stop')
                            and int(_prev_r.get('beat_index', 0) or 0) < cur_beat_idx):
                        _prev_r['superseded_by_beat'] = cur_beat_idx
        if kind == 'thought':
            # 主角内心独白严禁生成任何 NPC 接触/羞耻/目击事实，仅可在紧邻可见春光/体香后佐证主角自身生理躁动 (host_sense)
            if (msg.get('speaker') == _HOST
                    and recent_host_stim is not None
                    and index - recent_host_stim[0] <= 2
                    and recent_host_stim[1] not in stopped):
                t_txt = str(msg.get('text') or '')
                if (_HOST_AROUSAL_RE.search(t_txt)
                        and not _HOST_AROUSAL_NON_SEX_RE.search(t_txt)
                        and not re.search(r'如果|假如|假设|要是|回忆|昨天|上次|照片|画中', t_txt)):
                    hs_key = (recent_host_stim[1], recent_host_stim[2])
                    if hs_key not in seen_host_sense:
                        seen_host_sense.add(hs_key)
                        result.append(dict(
                            order=len(result), message_index=index, offset=0,
                            evidence=recent_host_stim[3][:160],
                            kind='host_sense', heroine=recent_host_stim[1], initiator=_HOST,
                            target=recent_host_stim[1], region='', observers=[],
                            occurred=True, result='confirmed', channel=recent_host_stim[2],
                        ))
            continue
        if kind not in ('action', 'narration', 'dialogue'):
            continue
        speaker = msg.get('speaker') if kind != 'narration' else ''
        text = str(msg.get('text') or '')
        clean = re.sub(r'｛([^｜｝]*)｜[^｝]*｝',lambda m: m[1].ljust(len(m[0])),text)
        if kind == 'dialogue':
            clean = re.sub(r'[“”「」"]', ' ', clean)
        else:
            def _preserve_quoted_boundary(m):
                inner = m.group(1) or m.group(2) or m.group(3) or ''
                if re.search(r'停一下|停下来|停下|停手|住手|别碰我?|别再?[碰摸吻按]|不要了|不要碰|放开我|到此为止|喊停|叫停', inner):
                    return (' ' + inner).ljust(len(m.group(0)))[:len(m.group(0))]
                return ' ' * len(m.group(0))
            clean = re.sub(r'“([^”]*)”|「([^」]*)」|"([^"]*)"', _preserve_quoted_boundary, clean)
            clean = re.sub(r'《[^》]*》|\[[^\]]*\]|<[^>]*>',lambda m:' '*len(m[0]),clean)
        hypothetical = False
        prior_actor = ''
        prior_owner = ''
        clean = re.sub(r'(?<=[踝颈唇腕垂指手腿骨角部])(?=但|却|而没|然后|接着|随后|(?:后|就|才|随即|立即|便|立刻){0,3}(?:停下|停手|松开|收回))', '\x1e', clean)
        clause_matches = [m for m in re.finditer(r'[^，,。；;！!\n\x1e]+', clean) if m[0].strip()]
        # Group clauses into sentences so sense cues can corroborate physiological reactions in the same or adjacent sentence.
        # Keep non-_NOT_FACT clauses per sentence separately so negated/hypothetical subclauses never leak into cross-comma sense matching.
        sent_texts = []
        sent_fact_texts = []
        clause_sent_idx = []
        cur_sent_parts = []
        cur_fact_parts = []
        for ci_s, m_s in enumerate(clause_matches):
            if ci_s > 0:
                gap_s = clean[clause_matches[ci_s - 1].end():m_s.start()]
                if any(sep in gap_s for sep in '。；;！!\n'):
                    sent_texts.append('，'.join(cur_sent_parts))
                    sent_fact_texts.append('，'.join(cur_fact_parts))
                    cur_sent_parts = []
                    cur_fact_parts = []
            clause_sent_idx.append(len(sent_texts))
            cl_s = m_s[0].strip()
            cur_sent_parts.append(cl_s)
            if not _NOT_FACT.search(_PEAK_HARMLESS_MOD_RE.sub('', cl_s)):
                cur_fact_parts.append(cl_s)
        if cur_sent_parts:
            sent_texts.append('，'.join(cur_sent_parts))
            sent_fact_texts.append('，'.join(cur_fact_parts))
        seen_sense_msg = set()
        for ci, match in enumerate(clause_matches):
            clause = match[0].strip()
            if not clause:
                continue
            if match.start() == 0 or clean[match.start()-1] in '。；;！!\n' or re.match(r'但|然而|随后|实际上|事实上',clause):
                hypothetical = False
            hypothetical |= bool(re.search(r'如果|假如|假设|要是|倘若|回想起|回忆起|昨天|上次|当年|梦里|想象',clause))
            continuing = match.start()>0 and clean[match.start()-1] in '，,\x1e'
            if not continuing:
                prior_actor = prior_owner = ''
            observed = re.match(r'^(沈知韫|苏婉青|徐念薇)(?:亲眼)?(?:看见|目睹|看到了)(?=徐志北|我|你)',clause)
            action_text = clause[observed.end():] if observed else clause
            if prior_owner and re.match(r'^(?:随后|又|再|然后|接着|转而|只|却|但|轻|仍|我|他|你)',action_text) and not action_text.startswith('她'):
                action_text = action_text.replace('她的',prior_owner+'的')
            acting = speaker or prior_actor
            refs = _person_refs(action_text,cast,acting)
            subject = refs[0][1] if refs else acting
            if refs and refs[0][0]==0 and subject:
                prior_actor = subject
            if kind == 'dialogue':
                subject = speaker
            observers = [h for h in cast if re.search(re.escape(h)+r'(?:也|亲眼)?(?:看见|目睹|看到了)',clause)]
            def record(action, who, by, outcome, **more):
                row = dict(order=len(result), message_index=index, offset=match.start()-clean[:match.start()].count('\x1e'), evidence=clause[:160],
                           kind=action, heroine=who, initiator=by, target=who, region='', observers=observers,
                           occurred=outcome in ('confirmed','accepted','stopped','refused'), result=outcome, **more)
                result.append(row)
                return row
            if hypothetical:
                continue
            # Explicit correction withdraws the disputed fact, not an earlier completed action followed by a stop.
            if re.search(r'其实|事实上|更正|根本|实际并|并没有|并未|从未',clause) and _NOT_FACT.search(clause):
                for old in result:
                    if old['kind']=='touch' and old['heroine'] in {h for _,h in refs} and old['region'] in clause:
                        old.update(result='conflict',occurred=False)
                continue
            everyday = re.search(
                r'推开(?:了)?[^\n，,。；;！!]{0,12}(?:门|窗|帘|椅子|茶盏|茶杯|杯子|碗|文件|文件夹|箱子|抽屉|纸袋|盒子|书|餐盘)'
                r'|(?:门|窗|木门|房门|车门|玻璃门|门扉|纱帘|文件|文件夹|茶盏|茶杯|杯子|椅子)[^\n，,。；;！!]{0,16}(?:被[^\n，,。；;！!]{0,8})?推开'
                r'|(?:避开|躲开)(?:了)?[^\n，,。；;！!]{0,16}(?:灯光|台灯|光圈|光晕|光线|强光|亮光|暗处|阴影|角落|桌角|茶几|家具|障碍|玻璃|镜头|摄像头|反光|路人|视线|目光|眼神|对视|直视|注视|人群|人流|耳目|监控|秘书|佣人|保姆|宾客|记者|晚高峰|早高峰|高峰|车流|拥堵|争斗|纷争|是非|雨|风|凉意|冷风|水渍|伤口|伤处|肿处|脚踝|足踝|痛处|话题|问题|锋芒|热气|吐息|呼气|喘息|气息)'
                r'|撤回(?:了)?[^\n，,。；;！!]{0,8}(?:消息|报价|短信|文件|方案|申请)'
                r'|(?:收回手|松开手)(?:指)?(?:重新|起身|改为|转而|去|拿|把|关|开|端|翻|靠|落|搭|放|插|揣|垂|顺势|理|拨|拂|替|擦|扶|整|抚|勾|托|揽|抱)'
                r'|(?:听话地|顺着[^\n，,。；;！!]{0,8}|暂且|先)[^\n，,。；;！!]{0,6}(?:松开手|收回手)'
                r'|(?:轻|轻轻|微微|略微|稍稍|暂且)?推开(?:了)?(?:半寸|几分|些许|一点|一点点|少许)[^\n，,。；;！!他你我手腕臂徐志北]{0,6}(?:喘口气|换口气|换气|缓口气|看他|望向他|对视)'
                r'|(?:极有分寸地|克制地|自然地|顺势|礼貌地|规矩地)[^\n，,。；;！!]{0,4}(?:收回手(?:指)?|松开手|避开)'
                r'|(?:刻意|特意|规矩地|礼貌地|小心|注意)[^\n，,。；;！!]{0,4}避开(?:了)?[^\n，,。；;！!]{0,12}(?:肩|肌肤|皮肤|胸|领口|手指|手背|指尖|指背|触碰|碰)'
                r'|停下(?:了)?[^\n，,。；;！!]{0,8}(?:脚步|车|工作|手里的活|动作去|话头)',
                clause,
            )
            # Separating a hand from a load says nothing about willingness to touch.
            stop_text = re.sub(r'(?:抽回|收回)(?:了)?(?:原本)?(?:承重|托着画框|撑着支架|扶着画框)的(?:那只)?手|(?:把|将)(?:原本)?(?:承重|托着画框|撑着支架|扶着画框)的(?:那只)?手(?:抽回|收回)', '', clause)
            stop_neg = bool(re.search(
                r'没(?:有)?(?:停|推开|躲开|避开|抽回|收回|挣开|挣脱|松开|甩开|反抗|拒绝)|未(?:推开|躲开|避开|抽回|收回|挣开|拒绝)|并未(?:推开|躲开|避开|抽回|拒绝)|不曾(?:推开|躲开|避开|拒绝)|'
                r'别停|不要停|说过|差点|险些|想起|假设|回忆|曾经|转述|听说|提到|'
                r'(?:哪有|哪会|怎么会|哪舍得|岂会|不会让|休想让)[^\n，,。；;！!]{0,12}(?:停|推开|躲开|抽回)|'
                r'(?:按|揉|摸|弄|抱|亲)了?(?:两下|一下|一会儿|几下|完)就(?:赶紧|快)?(?:停手|停下|松手|收手)|'
                r'(?:刚才|方才|此前|先前)[^\n，,。；;！!]{0,10}(?:推开|避开|躲开|抽回|撤回)的',
                clause,
            )) or (
                not re.search(r'别碰|住手|停手|放开我|喊停|叫停', clause)
                and bool(re.search(
                    r'(?:原本|本想|本来想|本要|刚想|正想|想要|正要|就要)[^\n，,。；;！!]{0,14}(?:抽回|撤回|推开|躲开|避开|收回|甩开|松开|停下)|'
                    r'(?<!不)想(?:把|将)?[^\n，,。；;！!]{0,12}(?:抽回|撤回|推开|躲开|避开|收回|甩开|松开|停下)|'
                    r'(?:抽不回|缩不回|推不开|躲不开|甩不开|挣不开|使不出[^\n，,。；;！!]{0,6}(?:劲|力)|软得[^\n，,。；;！!]{0,12}(?:抽回|使不出|动不了|无力))|'
                    r'(?:舍不得|没能|未能|终究没|根本没|却没|反倒没)[^\n，,。；;！!]{0,10}(?:抽回|撤回|推开|躲开|避开|收回|甩开|停下)',
                    clause,
                ))
            )
            forceful_push = bool(re.search(r'(?:一把|用力|猛地|狠狠|骤然|冷声|厉声|使劲|猛然)[^\n，,。；;！!]{0,4}推开', clause))
            _host_non_terminate_act = bool(
                kind != 'dialogue'
                and (subject == _HOST or speaker == _HOST)
                and subject not in cast
                and not forceful_push
                and not re.search(r'彻底停手|彻底停下|停下动作(?:退开|起身|收手)|就此停手|到此为止|结束互动|喊停|叫停|放开我|别碰我', clause)
                and re.search(r'避开|躲开|松开手|收回手|抽回|撤回', clause)
            )
            _host_dialogue_tease_stop = bool(
                kind == 'dialogue'
                and speaker == _HOST
                and not re.search(r'^(?:我|先)?(?:停一下|停下来|停手|住手|到此为止|不继续)', clause)
            )
            if (_STOP.search(stop_text)
                    and not _host_non_terminate_act
                    and not _host_dialogue_tease_stop
                    and (not everyday or forceful_push or re.search('别碰|住手|停手|放开我|喊停|叫停',clause))
                    and not stop_neg):
                targets = [subject] if subject in cast else cast
                raw_boundary = bool(re.search(r'停一下$|停下来?$|停手|住手|到此为止$|不要了$|叫停|喊停|说停|别继续$|别再?[碰摸吻按]|放开我|^停[吧啊呀了！!。]*$',clause))
                # 区分：1) 真实物理中止/疲惫叫停(hard terminate); 2) 亲密娇喘软求饶(soft_coy_stop);
                #       3) 物理持续压制/抽插进行中的抗拒(resisted_ongoing：物理事实照实记录，态度/好感层独立结算)。
                _other_h_coy = [oh for oh in save_store.HEROINES if oh != subject] if subject in cast else []
                _sub_short = subject[1:] if subject in cast else ''
                _later_sub_lines = []
                _later_action_lines = []
                _later_all_host_lines = []
                for m2 in msg_list[index + 1:]:
                    if not isinstance(m2, dict) or m2.get('kind') not in ('action', 'narration', 'dialogue'):
                        continue
                    t2 = str(m2.get('text') or '')
                    spk2 = m2.get('speaker')
                    if subject in cast:
                        has_sub2 = (spk2 == subject) or (subject in t2) or (_sub_short in t2)
                        has_other2 = (spk2 in _other_h_coy) or any((oh in t2 or oh[1:] in t2) for oh in _other_h_coy)
                        if has_sub2 or (len(cast) == 1 and not has_other2):
                            _later_sub_lines.append(t2)
                        if spk2 == _HOST and (has_sub2 or (len(cast) == 1 and not has_other2)):
                            _later_all_host_lines.append(t2)
                        if m2.get('kind') in ('action', 'narration'):
                            t2_noq = re.sub(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"', ' ', t2)
                            # 双女主场若同时提及他名且本句为 subject 旁观他名，不把对另一人的亲密动作错归给 subject
                            if has_other2 and has_sub2 and re.search(rf'(?:{re.escape(subject)}|{re.escape(_sub_short)})[^\n，,。！？]{{0,8}}(?:冷眼)?(?:看着|盯着|站在一旁|退到一旁|别过脸)', t2_noq):
                                continue
                            if (has_sub2 and not has_other2) or (len(cast) == 1 and not has_other2):
                                _later_action_lines.append(t2_noq)
                _later_prose = '\n'.join(_later_sub_lines)
                _later_prose_no_neg_push = re.sub(r'(?:没能|未能|推不开|根本没|终究没|想|想要|本想|试图)[^\n，,。！？]{0,4}推开', '', _later_prose)
                _is_physical_break_or_fatigue = bool(
                    forceful_push
                    or re.search(
                        r'到此为止|滚出去|滚开|绝不可能|歇一会儿|休息一下|真的累|累得受不了|很痛|好疼|弄疼|'
                        r'退到门边|挣脱起身|推拒着起身|冷着脸起身|转身离开|甩开.{0,4}退开|按住你的手背认真摇|认真摇(?:了)?摇头',
                        text, re.I,
                    )
                    or re.search(
                        r'一把推开|用力推开|狠狠推开|推开(?:徐志北|志北|你|他|我)|推开.{0,8}(?:起身|退|门边|走)|冷着脸起身|退到门边|向后退开|退开.{0,4}步|后退.{0,4}步|冷着脸.{0,12}(?:拉起|遮住|拢紧|起身|退)|挣脱起身|推拒着起身|转身离开|按住你的手背认真摇|认真摇(?:了)?摇头',
                        _later_prose_no_neg_push,
                    )
                )
                # 仅以非对白、非否定、非遮衣整理后的实质性爱抚/性交动作判定肉体是否客观持续
                _later_substantive_intimate = False
                for _act_blob in _later_action_lines:
                    for _act_cl in re.split(r'[，,。；;！!\n]+', _act_blob):
                        _ac = _act_cl.strip()
                        if not _ac:
                            continue
                        _ac_clean = _PEAK_HARMLESS_MOD_RE.sub('', _ac)
                        if _NOT_FACT.search(_ac_clean):
                            continue
                        if re.search(r'遮住|盖住|拉好|拉起|整理|扣上|披上|合拢|退开|后退|挡住|护住', _ac):
                            continue
                        if re.search(
                            r'抽插|顶弄|顶撞|冲撞|深凿|贯通|没入|插入|插进|顶入|顶进|内射|中出|射进|射入|灌进|灌入|灌满|高潮|绝顶|痉挛|深吻|热吻|'
                            r'(?:揉捏|揉弄|吮吸|含吮|舔舐|吻上|吻住)[^\n，,。！？]{0,10}(?:胸|乳|奶|唇|小穴|穴|阴蒂|玉足|赤足|脚趾|足弓)',
                            _ac,
                        ):
                            _later_substantive_intimate = True
                            break
                    if _later_substantive_intimate:
                        break
                _is_coy_plea_stop = False
                if (
                    kind == 'dialogue'
                    and subject in cast
                    and _in_deep_intimate
                    and not _is_physical_break_or_fatigue
                    and not _HARD_REFUSAL_STOP_RE.search(text)
                    and not re.search(r'放开我|别碰我|停手|住手|别继续|求你停|别再碰|停下来吧', text, re.I)
                    and _INTIMATE_COY_PLEA_RE.search(text)
                ):
                    _later_hard_rej = bool(
                        _HARD_REFUSAL_STOP_RE.search(_later_prose)
                        or any(_HARD_REFUSAL_STOP_RE.search(ht) for ht in _later_all_host_lines)
                    )
                    _later_yield = bool(_LATER_YIELD_RE.search(_later_prose))
                    if not _later_hard_rej and (_later_yield or _later_substantive_intimate or re.search(r'哈啊|唔嗯|嗯啊|太深了|好胀|顶到最里头|moaning|panting|breathless', text, re.I)):
                        _is_coy_plea_stop = True
                # 亲密进行中肉体持续压制的口头抗拒/无力推拒（物理事实照实结算，态度与好感仍按边界抗拒处理）
                _is_resisted_ongoing = bool(
                    not _is_coy_plea_stop
                    and not _is_physical_break_or_fatigue
                    and subject in cast
                    and _in_deep_intimate
                    and _later_substantive_intimate
                    and not re.search(r'被拦下|没能碰到|只好收手|停了下来|立刻松手|退出去', _later_prose)
                )
                for who in targets:
                    if _is_coy_plea_stop:
                        record('stop', who, subject, 'stopped', boundary=False, soft_coy_stop=True, beat_index=cur_beat_idx)
                    elif _is_resisted_ongoing:
                        record('stop', who, subject, 'stopped', boundary=raw_boundary, resisted_ongoing=True, beat_index=cur_beat_idx)
                    else:
                        stopped.add(who)
                        if raw_boundary:
                            hard_boundary_stopped.add(who)
                        # Physical withdrawal is immediate. Persist a pause only for explicit personal boundaries.
                        record('stop',who,subject,'stopped',boundary=raw_boundary,beat_index=cur_beat_idx)
                if not _is_coy_plea_stop and not _is_resisted_ongoing:
                    recent_host_stim = None
                    for who_s in targets:
                        recent_heroine_stim.pop(who_s, None)
                continue
            care_no_neg = bool(re.search(r'(?:没|没有|未|并未|不曾|并不)(?:拒绝|婉拒|推辞|推开|躲开)|没说不要|不是不要', clause))
            if subject in cast and _CARE_NO.search(clause) and not care_no_neg and not _NOT_FACT.search(clause) and (subject in pending or _CARE_OBJECT.search(clause)):
                pending.pop(subject,None)
                record('care',subject,subject,'refused')
                continue
            if kind == 'dialogue':
                if (subject in pending and not _NOT_FACT.search(clause) and _CARE_ACCEPT.search(clause)
                        and index - pending[subject]['message_index'] <= 2):
                    offer = pending.pop(subject)
                    record('care', subject, _HOST, 'accepted', offer_order=offer['order'])
                continue
            _clause_no_mod = _PEAK_HARMLESS_MOD_RE.sub('', clause)
            if _NOT_FACT.search(_clause_no_mod):
                _conc_m = _PEAK_CONCESSIVE_RE.search(_clause_no_mod)
                if _conc_m and not re.search(r'没|未|差点|险些|快要|将要|几乎|假如|如果|假设|仿佛|好像|似乎|回忆|记得|转述|听说|[？?]', _conc_m.group(0)):
                    clause = _conc_m.group(0)
                    _clause_no_mod = _PEAK_HARMLESS_MOD_RE.sub('', clause)
                    action_text = clause
                else:
                    continue
            _phys_care_offer = bool(_CARE_PHYSICAL_OFFER.search(clause))
            if ((_CARE_OBJECT.search(clause) and _CARE_OFFER.search(clause)) or _phys_care_offer) and subject == _HOST:
                recipients = {h for _,h in refs if h in cast}
                if not recipients and _phys_care_offer and len(cast) == 1 and '她' in clause:
                    recipients = {cast[0]}
                if len(recipients) == 1:
                    who = recipients.pop()
                    pending[who] = record('care',who,_HOST,'offered',physical=_phys_care_offer)
            _care_accept_who = subject if subject in pending else (
                next(iter(pending)) if (len(pending) == 1 and len(cast) == 1 and '她' in clause and _CARE_PHYSICAL_ACCEPT.search(clause)) else ''
            )
            if (_care_accept_who and (
                    (_CARE_ACCEPT.search(clause) and (_CARE_OBJECT.search(clause) or re.search('喝|抿|接受|任由|由着|躺下',clause)))
                    or _CARE_PHYSICAL_ACCEPT.search(clause)
                )
                    and index-pending[_care_accept_who]['message_index'] <= 2):
                offer = pending.pop(_care_accept_who)
                record('care',_care_accept_who,_HOST,'accepted', offer_order=offer['order'])
            named = {h for _,h in refs if h in cast}
            if not named and acting in cast:
                named.add(acting)
            if not named and len(cast) == 1 and subject != _HOST and ('她' in clean or cast[0] in clean):
                named.add(cast[0])
            if len(named)==1 and not re.search(r'说|问|想|提到|看见|听到|准备|担心|提醒|建议|转述|是否|计划|没|未|别|不愿|拒绝',_clause_no_mod):
                owner = next(iter(named))
                if (not re.search('擦干|吹干|遮住|盖住|挡住|遮好|藏起|换下|换掉|晾干|水痕.{0,3}干了',clause)
                        and re.search(r'(?:裙摆|裤脚|裤腿|衣袖|袖口|外套|衬衣|衬衫|衣料|内裤|内衣|底裤|裙子|裙面).{0,8}(?:洇湿|湿透|湿了|湿痕|水痕|浸湿)',clause)):
                    exposed = not re.search(r'内裤|内衣|底裤|遮住|遮挡|盖住|藏在|挡住|衣下',clause)
                    record('wet_cloth',owner,subject,'confirmed',visible=exposed)
                if re.search(r'(?:遮住|盖住|挡住|遮好|藏起).{0,8}(?:水痕|湿痕|裙摆|衣料|衣袖|袖口)|'
                             r'(?:水痕|湿痕|裙摆|衣料|衣袖|袖口).{0,8}(?:遮住|盖住|挡住|遮好|藏起)',clause):
                    record('cover_cloth',owner,subject,'confirmed')
                if re.search(r'换掉|换下|换了件|换上干|擦干|吹干|晾干|水痕.{0,3}干了',clause) and re.search(r'衣|裙|裤|衫|水痕|湿痕|袖',clause):
                    record('dry_cloth',owner,subject,'confirmed')
                clean_kind = _classify_clean_clause(clause, clean, subject, owner)
                if clean_kind == 'wash':
                    record('wash', owner, subject, 'confirmed', wash_exit=False)
                elif clean_kind == 'wash_exit':
                    record('wash', owner, subject, 'confirmed', wash_exit=True)
                elif clean_kind == 'local_wipe':
                    record('local_wipe', owner, subject, 'confirmed')
                for label,pat in (('tidy',_ATTIRE_TIDY_RE),
                                  ('sober',_SOBER_UP_RE),('drink',_TIPSY_TRIGGER_RE),('tear',_WARDROBE_TEAR_RE)):
                    if not pat.search(clause):
                        continue
                    if label=='drink' and (_TIPSY_NEG_RE.search(clause) or not re.search('喝|饮|抿|酌|灌|浅尝|品尝',clause)):
                        continue
                    if label in ('drink','sober') and subject!=owner:
                        continue
                    if label == 'tidy' and subject == _HOST and not re.search(r'(?:替|帮|为)(?:她|' + re.escape(owner) + r'|' + re.escape(owner[1:]) + r')', clause):
                        continue
                    record(label,owner,subject,'confirmed')
                if any(rx.search(clause) for rx in _WARDROBE_STRIP_ACCESSORY_RES.values()):
                    record('strip',owner,subject,'confirmed')
            if observers and re.search('水痕|湿痕',clause) and not re.search('遮|挡|内衣|底裤|内裤|藏|没|未|屏幕|照片',clause):
                for owner in named-set(observers):
                    record('see_cloth',owner,subject,'confirmed')
            _peak_owner = subject if (subject in cast and not (named - {subject})) else (
                next(iter(named)) if (subject == _HOST and len(named) == 1) else ''
            )
            if _peak_owner and _peak_owner not in stopped and not re.search('提到|闻说|打听|说|回想|想象|谈论|别人|她的朋友|照片',_clause_no_mod):
                _peak_check_clause = _PEAK_RESIDUAL_PHRASE_RE.sub('', _clause_no_mod)
                if (not _PEAK_NON_SEX_RE.search(_peak_check_clause)
                        and not re.search(r'没|未|不|将|快要|即将|能否|是否|接近|临近|差一|差半|几乎|边缘|前夕|之前|忍住|快.{0,3}了|以为|担心|期待|看见|看着|听到|目睹|形容|表演|假装|演技|聪明|[（(]',_peak_check_clause)
                        and _PEAK_STRICT_RE.search(_peak_check_clause)):
                    record('peak',_peak_owner,subject or _peak_owner,'confirmed')
            # 轻感官刺激（视/嗅/听）：
            # 1) 女主感官受激 (kind='sense')：允许同句、同条消息相邻一句或紧邻消息互证女主生理反应，严防否定、转述、假设与日常茶饭礼仪误判；
            # 2) 主角单侧感官悸动 (kind='host_sense')：主角目睹在场女主春光/体香并伴随明确下腹燥热/喉结滚动等生理反应时独立入账宿主欲火，不虚涨毫不知情女主的欲望。
            cur_sidx = clause_sent_idx[ci]
            same_sent = sent_texts[cur_sidx] if cur_sidx < len(sent_texts) else clause
            same_fact_sent = sent_fact_texts[cur_sidx] if cur_sidx < len(sent_fact_texts) else clause
            adj_sents = [same_fact_sent] if same_fact_sent else []
            for off_s in (-1, 1):
                nb_idx = cur_sidx + off_s
                if 0 <= nb_idx < len(sent_fact_texts):
                    nb_txt = sent_fact_texts[nb_idx]
                    nb_raw = sent_texts[nb_idx]
                    if nb_txt and not _SENSE_NEG_OR_HEARSAY_RE.search(nb_raw) and not re.search(r'如果|假如|假设|要是|倘若|回想起|回忆起|昨天|上次|当年|梦里|想象|[？?]', nb_raw):
                        adj_sents.append(nb_txt)
            sense_window = '。'.join(adj_sents)
            _same_has_calm_only = bool(
                _SENSE_CALM_MASK_RE.search(same_sent)
                and not _HEROINE_REACT_STRICT_RE.search(_HOST_CLAUSE_STRIP_RE.sub('', same_fact_sent))
                and not _HOST_AROUSAL_RE.search(same_fact_sent)
            )
            if same_fact_sent and not _SENSE_NEG_OR_HEARSAY_RE.search(same_sent) and not _same_has_calm_only:
                sense_targets = [subject] if subject in cast else []
                if not sense_targets:
                    win_refs = [h for _, h in _person_refs(sense_window, cast, acting) if h in cast]
                    sense_targets = list(dict.fromkeys(win_refs))
                if not sense_targets and len(cast) == 1:
                    sense_targets = [cast[0]]
                sense_targets = [h for h in sense_targets if h not in stopped]
                if sense_targets:
                    # 同一句按非否定子句拼接匹配通道（防止跨逗号视觉句被截断，也防止险些/否定子句渗入）
                    for channel, pattern in enumerate(_PROVEN_SENSE, 1):
                        m_ch_cl = re.search(pattern, clause)
                        m_ch_sent = m_ch_cl or re.search(pattern, same_fact_sent)
                        if not m_ch_sent:
                            continue
                        if not m_ch_cl:
                            if ci > 0 and clause_sent_idx[ci - 1] == cur_sidx:
                                continue
                        if channel == 2 and _SENSE_POLITE_SCENT_RE.search(same_sent) and not re.search(
                            r'体香|幽香|暗香|香氛|馨香|浴香|冷香|发香|甜香|奶香|男人气息|男性气息|阳刚气息|清冽少年气|少年气|清冽气息|青涩气息|炙热气息|滚烫气息|荷尔蒙', same_fact_sent
                        ):
                            continue
                        ev_span = m_ch_sent.group(0)
                        recent_host_stim = (index, sense_targets[0], channel, ev_span[:160])
                        for st_who in sense_targets:
                            recent_heroine_stim[st_who] = (index, channel, ev_span[:160], subject or _HOST)
                        if _HOST_AROUSAL_RE.search(sense_window) and not _HOST_AROUSAL_NON_SEX_RE.search(sense_window):
                            hs_key = (sense_targets[0], channel)
                            if hs_key not in seen_host_sense:
                                seen_host_sense.add(hs_key)
                                record('host_sense', sense_targets[0], _HOST, 'confirmed', channel=channel)
                        # 女主侧 sense：先剥离明确归属主角的生理反应子句，再验证剩余文本中是否存在女主生理反应
                        has_heroine_react = False
                        for seg_r in adj_sents:
                            seg_no_host = _HOST_CLAUSE_STRIP_RE.sub('', seg_r)
                            if _SENSE_CALM_MASK_RE.search(seg_no_host) and not _HEROINE_REACT_STRICT_RE.search(seg_no_host):
                                continue
                            if _HEROINE_REACT_STRICT_RE.search(seg_no_host):
                                has_heroine_react = True
                                break
                            if _SENSE_REACTION_RE.search(seg_no_host) and not _HOST_AROUSAL_RE.search(seg_r):
                                has_heroine_react = True
                                break
                        if not has_heroine_react:
                            continue
                        for st_who in sense_targets:
                            skey = (st_who, channel)
                            if skey not in seen_sense_msg:
                                seen_sense_msg.add(skey)
                                seen_sense_global.add(skey)
                                row_s = record('sense', st_who, subject or _HOST, 'confirmed', channel=channel)
                                row_s['evidence'] = ev_span[:160]
            # 跨紧邻可见消息闭环（1）：前 1~2 条可见消息中女主走光/体香，本条紧邻消息中女主明确羞窘/生理反应
            if not _SENSE_NEG_OR_HEARSAY_RE.search(same_sent):
                _cl_no_host = _HOST_CLAUSE_STRIP_RE.sub('', clause)
                if _HEROINE_REACT_STRICT_RE.search(_cl_no_host) and not (_SENSE_CALM_MASK_RE.search(_cl_no_host) and not _HEROINE_REACT_STRICT_RE.search(_cl_no_host)):
                    react_targets = [subject] if subject in cast else ([h for _, h in refs if h in cast] or ([cast[0]] if len(cast) == 1 else []))
                    for r_who in react_targets:
                        if r_who in stopped or r_who not in recent_heroine_stim:
                            continue
                        prev_idx, prev_ch, prev_ev, prev_by = recent_heroine_stim[r_who]
                        if 0 < index - prev_idx <= 3 and (r_who, prev_ch) not in seen_sense_global:
                            seen_sense_global.add((r_who, prev_ch))
                            result.append(dict(
                                order=len(result), message_index=prev_idx, offset=0,
                                evidence=prev_ev[:160], kind='sense', heroine=r_who,
                                initiator=prev_by, target=r_who, region='', observers=observers,
                                occurred=True, result='confirmed', channel=prev_ch,
                            ))
            # 跨紧邻可见消息闭环（2）：前 1~2 条可见消息出现春光/体香，本条紧邻主角动作句出现明确下腹燥热/喉结滚动
            if (recent_host_stim is not None
                    and index - recent_host_stim[0] <= 2
                    and recent_host_stim[1] not in stopped
                    and (subject == _HOST or speaker == _HOST or re.search(r'(?:你|我|徐志北|志北)[^\n，,。；;！!]{0,10}(?:小腹|下腹|腹底|心口|喉结|呼吸|胯下)', clause))
                    and _HOST_AROUSAL_RE.search(clause)
                    and not _HOST_AROUSAL_NON_SEX_RE.search(same_sent)
                    and not _SENSE_NEG_OR_HEARSAY_RE.search(same_sent)):
                hs_key = (recent_host_stim[1], recent_host_stim[2])
                if hs_key not in seen_host_sense:
                    seen_host_sense.add(hs_key)
                    record('host_sense', recent_host_stim[1], _HOST, 'confirmed', channel=recent_host_stim[2])
            for by, who, part, zone, stim, rank in _contact_details(action_text,acting,cast):
                prior_actor, prior_owner = by, who
                region_key = next((cid for cid,pattern in _CUE_PARTS.items() if re.fullmatch(pattern,part)),part)
                key = (by,who,region_key,stim, bool(re.search('内射|中出|外射|射进|射入|射在|射满|灌进|灌入|灌满|倾泻进|倾泻入',clause)))
                outcome = 'blocked' if who in stopped else 'confirmed'
                if by == _HOST and any(who in people and (not parts or part in parts) for people,parts in exclusions):
                    outcome = 'conflict'
                if outcome == 'confirmed' and key in seen and not re.search(r'又|再一次|再次|接着|随后|第二次|然后|转而',clause):
                    outcome = 'duplicate'
                row = record('touch',who,by,outcome,zone=zone,stim=stim,rank=rank)
                row.update(region=part,target=_HOST if stim in ('service','reciprocal') else who)
                if outcome == 'duplicate':
                    row['source_order'] = seen[key]
                    primary = result[seen[key]]
                    if row['rank'] > primary['rank'] or (zone and not primary['zone']):
                        primary.update(zone=zone,rank=rank)
                elif outcome == 'confirmed':
                    seen[key] = row['order']
                    if rank >= 3 or zone == 'core' or stim in ('core', 'service', 'external'):
                        _in_deep_intimate = True
    return result


def permitted_contact(row, category, intimate):
    if category=='C':
        return True
    if intimate and category in ('A','B') and row['rank'] <= (2 if category=='B' else 1):
        return True
    if category == 'B' and not intimate:
        sig_z = save_store.HEROINE_SIGNATURE_ZONES.get(row.get('heroine'))
        if row.get('rank', 99) == 2 and sig_z and row.get('zone') == sig_z:
            return True
    return False


def _prose_facts(text, cast=None):
    return action_facts([dict(kind='narration',text=text)],save_store.HEROINES if cast is None else cast)


def detect_male_direct_stim(prose_text, *, facts=None):
    rows = _prose_facts(prose_text) if facts is None else facts
    return {k:any(r.get('stim') == k and r['result']=='confirmed' and r.get('eligible',True) for r in rows) for k in ('service','core')}


def charm_tier_info(charm):
    val = max(0, min(100, int(charm or 0)))
    for row in CHARM_TIERS:
        if row['min'] <= val <= row['max']:
            return dict(row, charm=val, can_save=val==100, next_at=100 if 95<=val<100 else row["next_at"])
    return dict(CHARM_TIERS[0], charm=val)


def compute_breakthrough_floors(host_charm=70, cur_dep=0):
    """Single-source desire breakthrough floors: returns (charm_bt_floor, humil_bt_floor)."""
    charm_info = charm_tier_info(host_charm)
    charm_fl = int(charm_info.get('bt_floor', 70))
    humil_fl = 70
    if int(cur_dep or 0) >= 90:
        charm_fl = max(50, charm_fl - 5)
        humil_fl = max(50, humil_fl - 5)
    return charm_fl, humil_fl


def _safe_panel_int(panel, key, default=0):
    if not isinstance(panel, dict) or key not in panel or panel[key] is None:
        return default
    raw = panel[key]
    if isinstance(raw, bool):
        return default
    if isinstance(raw, (int, float)):
        return int(raw)
    m = re.search(r'-?\d+', str(raw))
    return int(m.group(0)) if m else default


def evaluate_heroine_defense_state(state, heroine):
    """Single-source heroine defense evaluation shared by micro_beat & phone (fail-closed on missing/malformed state)."""
    raw_panels = (state or {}).get('panels') if isinstance(state, dict) else None
    tp = {}
    if isinstance(raw_panels, dict):
        cand = raw_panels.get(heroine)
        if isinstance(cand, dict):
            tp = cand
    elif isinstance(raw_panels, list):
        for line in raw_panels:
            if isinstance(line, str) and line.lstrip().startswith(f'[{heroine}]'):
                for k in ('羞耻', '堕落', '好感', '欲望'):
                    km = re.search(rf'{k}\s*(-?\d+)', line)
                    if km:
                        tp[k] = int(km.group(1))
                pm_line = re.search(r'被动\s*Lv\.?(\d+)', line)
                if pm_line:
                    tp['被动'] = int(pm_line.group(1))
                break
    raw_npc_mind = (state or {}).get('npc_mind') if isinstance(state, dict) else None
    mind = raw_npc_mind.get(heroine) if isinstance(raw_npc_mind, dict) and isinstance(raw_npc_mind.get(heroine), dict) else {}
    shame_v = _safe_panel_int(tp, '羞耻', 100)
    dep_v = _safe_panel_int(tp, '堕落', 0)
    aff_v = _safe_panel_int(tp, '好感', 0)
    des_v = _safe_panel_int(tp, '欲望', 0)
    pas_v = _safe_panel_int(tp, '被动', 0)
    res_v = _safe_panel_int(mind, 'resentment', 0)
    if res_v >= 30 or (shame_v >= 90 and dep_v < 10):
        tier = 'intact'
    elif (
        dep_v >= 30
        or shame_v < 55
        or (pas_v >= 4 and shame_v < 65)
        or (dep_v >= 15 and aff_v >= 70 and shame_v < 70)
    ):
        tier = 'broken'
    elif (
        dep_v >= 12
        or shame_v < 75
        or des_v >= 45
        or (pas_v >= 3 and shame_v < 75)
        or (aff_v >= 60 and shame_v < 80)
    ):
        tier = 'loosening'
    else:
        tier = 'intact'
    hint_map = {
        'broken': '防线已松动（仍须严守人设称谓与未解锁暗线）',
        'loosening': '心防已显松动（仍守表面礼数与未解锁暗线，但对私下试探易现耳热破绽）',
        'intact': '未破防（防线完好，守礼法分寸，禁越界暧昧或主动交底）',
    }
    return {
        'tier': tier,
        'defense_intact': tier == 'intact',
        'micro_hint': hint_map[tier],
    }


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


def infer_body_acts_from_prose(prose_text, events, explicit_acts=None, *, intimate_active=None, calc_notes_out=None, facts=None, limit=MAX_BODY_ACTS_PER_TURN):
    """The model may prioritize proven regions but cannot create or transfer them."""
    rows = _prose_facts(prose_text) if facts is None else facts
    out = {}
    eff_limit = max(1, int(limit or MAX_BODY_ACTS_PER_TURN))
    for who in save_store.HEROINES:
        zones = [r['zone'] for r in rows if r['kind']=='touch' and r['result']=='confirmed' and r.get('eligible',True)
                 and r['heroine']==who and r['zone']]
        if not zones:
            continue
        suggested = (explicit_acts or {}).get(who, ()) if isinstance(explicit_acts,dict) else ()
        ordered = [z for z in suggested if z in zones] + zones
        out[who] = _prioritize_body_zones(who, ordered, limit=eff_limit)
    return out


# Each zone has its own invitation. Only a witnessed response can become a preference.
_BODY_METHODS = {
    '沈知韫': dict(
        oral='贴近唇边放慢喘息，逼她在欲拒还迎间自己开口接上',
        hand='扣住她微凉指节贴上滚烫体温，看她是否肯顺势反握',
        chest='顺着贴身衣料边缘轻压摩挲，试探她强撑威仪下的起伏轻颤',
        foot='托起她纤细脚踝缓慢沿着足弓揉按，听她咬紧齿关压不住的轻喘',
        core='放慢进退悬在深处边缘，让她自己决定要不要贴紧沉沦',
    ),
    '徐念薇': dict(
        oral='趁她冷眼微怔时贴近耳垂与唇角轻磨，听清冽声线渐渐失稳',
        hand='十指穿入她冷白指缝扣紧腕骨，感受她倔强绷直又微微发烫的脉搏',
        chest='拂开颈侧碎发顺着锁骨滑入衣襟边缘，逼她清醒看着自己失守',
        foot='捏住她微凉脚踝缓缓摩挲小腿线条，看清冷眼尾一点点漫开绯红',
        core='压着呼吸试探深处最敏锐的节奏，让她清醒着说清想要轻还是重',
    ),
    '苏婉青': dict(
        oral='指腹轻擦过她湿软微张的唇瓣，留出半寸距离诱她自己仰头贴近',
        hand='牵起她戴着婚戒的手轻轻摩挲指腹，感受她偷情般的羞怯轻颤',
        chest='贴近她温软起伏的锁骨与胸口缓缓打转，听她压着气音软声求饶',
        foot='托住她圆润脚踝与柔白脚背轻柔摩挲，试探她腿根藏不住的发软',
        core='贴紧她温热深处缓慢换着轻重试探，等她在软颤里自己吐露贪恋',
    ),
}
_FEEDBACK_PARTS = dict(oral=r'嘴唇|双唇|唇角|亲吻|接吻|口舌|耳垂|耳后', hand=r'手腕|腕骨|掌心|手势|手背|手指|十指|牵手',
    chest=r'胸口|胸前|锁骨|肩带|胸部|腰窝', foot=r'脚踝|足尖|足弓|脚背|脚尖|脚心|小腿|足部', core=r'深处|里面的节奏|进入的深浅|里面')
_RETRACT_METHOD = re.compile(r'改主意|不再喜欢|不喜欢|不想再|不想这样|别再|不要再|换个方式|换个办法|取消约定|撤回约定|以前的约定作废|以后不要|不舒服')
_ACCEPT_METHOD = re.compile(
    r'^(?:(?:嗯|好|行|那|其实|那就|好吧|可以)[，,、…\.\s]*)?(?:我)?(?:更?喜欢|愿意|想沿用|同意|希望|想用|下次也|以后也|就用|就按)'
    r'|(?:挺|很|好|真)舒服|这样(?:很|挺|真)?(?:好|舒服|可以)|(?:再|就)(?:轻|慢|重)一点(?:挺|很|好)?舒服'
)
_ACCEPT_BLOCK_RE = re.compile(
    r'不想|不愿|不要(?:了|这样|碰|摸|按|继续|来|再|$|[，,。！!])|没|未|不喜欢|不再|不能|除非|也许|可能|但是|不过|并不|不确定'
)


def record_body_feedback(state, memory, messages, facts, cast, day, turn, *, defer_anchor_ops=False):
    """Use public words by the participant. Keep at most two short references per zone."""
    intl = state['intimate']
    book = intl['body_feedback']
    stopped = {r['heroine'] for r in facts if is_terminating_stop(r)}
    deferred_ops = []
    deferred_accepts = []
    _bf_disqualify_re = re.compile(r'转述|听说|如果|假如|要是|曾经|昨天|说过|台词|以为|她说|他说')
    _bf_pivot_neg_re = re.compile(r'(?:不过|但是|可是|然而).{0,14}(?:不想|不要|不愿|不喜欢|算了|作废|不算数)')
    for i, m in enumerate(messages):
        h = m.get('speaker')
        if m.get('kind') != 'dialogue' or h not in cast or h not in book:
            continue
        raw_t = str(m.get('text') or '')
        # 先剥离声演方括号指令、Drama3 XML 标签与 ｛表层｜潜台词｝ 潜台词侧，避免自然台词因带声演标记被误截断
        clean_t = re.sub(r'｛([^｜｝]*)｜[^｝]*｝', r'\1', raw_t)
        clean_t = re.sub(r'\[[^\]\r\n]{1,120}\]|<[^>]{1,64}>', '', clean_t)
        clean_t = re.sub(r'\s+', ' ', clean_t).strip('“”「」 \n')
        if not clean_t:
            continue
        # 整条对白级隔离：含转述/假设/他名时跳过整条；保留句末问号防反问绕过；含撤回/否定转折时禁从同条录入 accept
        if _bf_disqualify_re.search(clean_t) or any(other in clean_t for other in save_store.HEROINES if other != h):
            continue
        msg_has_retract = bool(_RETRACT_METHOD.search(clean_t) or _bf_pivot_neg_re.search(clean_t))
        if len(clean_t) <= 64:
            cand_segments = [clean_t]
        else:
            cand_segments = [
                seg.strip('“”「」 \n')
                for seg in re.findall(r'[^。！？!；;\n]+[。！？!；;\n]*', clean_t)
                if 2 <= len(seg.strip('“”「」 \n')) <= 64
            ]
        for text in cand_segments:
            if not text or len(text) > 64 or save_store.PHYS_RESULT.search(text) or re.search(r'[?？“”「」]', text):
                continue
            revoked = bool(_RETRACT_METHOD.search(text))
            zones = [z for z, p in _FEEDBACK_PARTS.items() if re.search(p, text)]
            nearby = {r.get('zone') for r in facts if r['kind'] == 'touch' and r['result'] == 'confirmed' and r.get('eligible', True)
                      and r['heroine'] == h and r['message_index'] == i - 1 and r.get('zone')}
            if not zones and len(nearby) == 1 and (revoked or re.search('这样|刚才|轻一点|慢一点|快一点|停一停', text)):
                zones = list(nearby)
            if not zones and revoked and re.search('这样|之前|以前|约定|改主意|作废|不算数', text):
                zones = [
                    z for z, slot in book[h].items()
                    if slot.get('anchor_id') or any(x[1] == f'body.{h}.{z}' for x in deferred_accepts)
                ]
            if not zones or (not revoked and (len(zones) != 1 or h in stopped or msg_has_retract or not re.search('喜欢|舒服|愿意|调整|松|轻|重|慢|快|就按|就用|想用|希望|下次|以后|同意|换|这样', text))):
                continue
            for z in zones:
                slot = book[h].setdefault(z, {'history': []})
                row = dict(round=turn, message_index=i, text=text)
                if row in slot['history']:
                    continue
                slot['history'] = (slot['history'] + [row])[-2:]
                accept = not revoked and not msg_has_retract and bool(_ACCEPT_METHOD.search(text)) and not _ACCEPT_BLOCK_RE.search(text)
                if not (accept or revoked):
                    continue
                tkey_bf = f'body.{h}.{z}'
                aid = slot.pop('anchor_id', '')
                if revoked:
                    slot['withdrawn'] = True
                    if defer_anchor_ops:
                        prior_replaces = []
                        kept_ops = []
                        for dop in deferred_ops:
                            if isinstance(dop, dict) and dop.get('topic_key') == tkey_bf and dop.get('op') in ('add', 'supersede'):
                                for rid in (dop.get('replaces') or ()):
                                    if rid and rid not in prior_replaces:
                                        prior_replaces.append(rid)
                                continue
                            kept_ops.append(dop)
                        deferred_ops[:] = kept_ops
                        deferred_accepts[:] = [x for x in deferred_accepts if x[1] != tkey_bf]
                        res_id = aid or (prior_replaces[0] if prior_replaces else '')
                        ops = [dict(op='resolve', id=res_id, note='本人改意')] if res_id else []
                    else:
                        ops = [dict(op='resolve', id=aid, note='本人改意')] if aid else []
                else:
                    slot.pop('withdrawn', None)
                    ops = [dict(op='supersede' if aid else 'add', replaces=[aid] if aid else [], kind='secret',
                        topic_key=tkey_bf, text=f'{h}曾说「{text}」', known_by=[_HOST, h], importance=3,
                        trusted_known_by=True)]
                if ops:
                    if defer_anchor_ops:
                        deferred_ops.extend(ops)
                        if accept:
                            deferred_accepts.append((slot, ops[0]['topic_key'], text))
                    else:
                        memory = save_store.record_memory_turn(memory, anchor_ops=ops, day=day, known_by=[_HOST, h])
                        if accept:
                            a = next((a for a in memory['anchors'] if a['topic_key'] == ops[0]['topic_key']), None)
                            if a:
                                slot['anchor_id'] = a['id']
                                slot['preference'] = text
                if revoked:
                    slot.pop('preference', None)
    if defer_anchor_ops:
        def _backfill_body(ms_target):
            if isinstance(ms_target, dict):
                anchors = ms_target.get('anchors') or ()
                for slot_b, tkey_b, txt_b in deferred_accepts:
                    a = next((x for x in anchors if isinstance(x, dict) and x.get('topic_key') == tkey_b), None)
                    if a and a.get('id'):
                        slot_b['anchor_id'] = a['id']
                        slot_b['preference'] = txt_b
                save_store.sync_body_preferences(intl, ms_target)
        return (deferred_ops, _backfill_body)
    save_store.sync_body_preferences(intl, memory)
    return memory


def body_learning(intl, h, passive, available):
    view = {}
    for z,label in save_store.BODY_ZONE_LABELS.items():
        score = intl['body_dev'][h][z]
        slot = intl['body_feedback'][h].get(z,{})
        count = 2 if passive>=1 or score>=50 else int(score>=20)
        history = slot.get('history',[])[-count:] if count else []
        result = view[z] = dict(history=history)
        if not available or slot.get('withdrawn') or (intl['withdrawal_tracker'].get(h) or {}).get('turns'):
            continue
        method = _BODY_METHODS[h][z]
        preference = slot.get('preference') if slot.get('anchor_id') else ''
        if score==100 and preference:
            title = '请她带或改法'
            action = f'提起她说过的「{preference}」，问她是否愿意自己带着我来，或一起换个办法。可以试试{method}'
        elif score>=80 or (passive>=3 and preference):
            title = '沿用并微调' if preference else '商量微调'
            prior = f'提起她说的「{preference}」，' if preference else ''
            action = f'{prior}问她这次能不能只调一个地方，试试{method}，等她回答'
        elif score>=20:
            title = '对照两次' if len(history)>1 else '问问她'
            action = f'询问她这次想怎么调整，提议{method}'
        else:
            continue
        if score==100 and preference:
            result['agreed_method'] = preference
        result.update(label=title, snippet=f'（向{h}{action}）')
    return view


def _cue_allowed(intl, name, cue):
    return not any(intl.get('body_feedback',{}).get(name,{}).get(z,{}).get('withdrawn') for z in cue['zones'])


def _record_cue_sources(intl, touches, room, turn):
    for r in touches:
        h = r['heroine']
        if h not in room or r['initiator'] not in (h,_HOST) or r.get('target') != h or (not r.get('eligible',True) and r['rank']>1):
            continue
        if r['region'] in ('鞋尖','围裙系带','肩带','领口','下巴'):
            continue
        for cue in save_store.HEROINE_BODY_CUES[h]:
            if re.fullmatch(_CUE_PARTS[cue['id']],r['region']):
                intl['cue_sources'][h].setdefault(cue['id'],dict(round=turn,message_index=r['message_index'],initiator=r['initiator']))


def derive_heroine_body_cues(body_dev, existing_cues=None, sources=None):
    out = {h:[] for h in save_store.HEROINES}
    for h, cues in save_store.HEROINE_BODY_CUES.items():
        for c in cues:
            if c['id'] in (sources or {}).get(h,{}) and (c['id'] in (existing_cues or {}).get(h,[]) or
                    any(body_dev.get(h,{}).get(z,0)>=c['min_dev'] for z in c['zones'])):
                out[h].append(c['id'])
    return out


def detect_body_cue_triggers(player_input, prose_text, unlocked_cues, active_cast, cooldown_map=None, *, facts=None):
    rows = _prose_facts(prose_text,active_cast) if facts is None else facts
    triggered, used = [], set()
    for row in rows:
        who = row['heroine']
        if row['kind'] != 'touch' or row['result'] != 'confirmed' or who in used or who not in (active_cast or ()):
            continue
        if row.get('eligible') is False and row.get('rank',0)>1:
            continue
        if int((cooldown_map or {}).get(who) or 0) > 0:
            continue
        for cue in save_store.HEROINE_BODY_CUES.get(who, ()):
            cid = cue['id']
            if row.get('target') != who or row['region'] in ('鞋尖','围裙系带','肩带','领口','下巴') or cid not in (unlocked_cues or {}).get(who, ()) or not re.fullmatch(_CUE_PARTS[cid],row['region']):
                continue
            triggered.append(dict(heroine=who, id=cid, name=cue['name'], keyword=row['region'], from_input=False,
                                  order=row['order'], message_index=row['message_index'], initiator=row['initiator']))
            used.add(who)
            break
    return triggered


def _credit(account, field, amount, cap=100):
    before = int(account.get(field,0) or 0)
    after = max(before, min(cap, before + amount))
    account[field] = after
    return dict(nominal=amount, effective=after-before, balance=after, capped=after-before < amount)


def _receipt_text(entries):
    def describe(label, item):
        limit = f"（原+{item['nominal']}，封顶）" if item['capped'] else ''
        return f"{label}{item['effective']:+d}{limit}→{item['balance']}"
    return '、'.join(describe(k,v) for k,v in entries.items())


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
    strategist_bonus = cur_biz >= 80 and (track3['pts'] > 0 or track3['exp'] > 0)
    if strategist_bonus:
        for field in ('pts', 'exp'):
            if track3[field] > 0:
                track3[field] += max(1, round(track3[field] * 0.15))
        _append_calc_note(calc_notes_out, 'host', '系统宿主', f'深局棋手(商业嗅觉{cur_biz}≥80)：商业轨积分/经验 +15%', 'positive')
    tracks = sorted([track1, track2, track3], key=lambda t: (t["pts"], t["exp"]), reverse=True)
    best_track = tracks[0]

    pts_gain = best_track["pts"]
    exp_gain = best_track["exp"]
    synergy_names = []
    for sec in tracks[1:]:
        if sec["pts"] > 0 or sec["exp"] > 0:
            pts_gain += int(round(sec["pts"] * 0.5))
            exp_gain += int(round(sec["exp"] * 0.5))
            synergy_names.append(sec["name"])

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
        _append_calc_note(calc_notes_out, 'host', '系统宿主', ' / '.join(parts) + f' 合计 +{total_pts_gain}分/+{total_exp_gain}经', 'positive')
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
        actual = min(30,max(0,int(stamina_max)-cur_sta))
        cur_sta += actual
        _append_calc_note(calc_notes_out, 'host', '系统宿主', f'肾上腺素回体 +{actual}，溢出 {30-actual}', 'positive')
        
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

def process_shame_system(shame_events, memory_file, *, privacy='open_public', host_charm=70, body_acts=None, aroma_targets=None, sensual_zone_levels=None, inter_heroine_active=False, shame19_last_action=None, current_action=None, shame19_used_out=None, shame19_fired_out=None, soft_cap_headroom_out=None, actor_buffs_map=None, wardrobe_traits_map=None, desire_map=None, breakthrough_targets=None, physiology_map=None, masturbation_trace_map=None, keepsake_confront_targets=None, micro_states_map=None, calc_notes_out=None, beat_steps=1):
    """
    语义化规则包：羞耻系统后台自动化物理计算引擎
    将 AI 前端的打标（如 'C烈度_轻度', '首次', '内射_首次核爆' 等）转换为绝对数值计算，
    支持堕落乘数、高魅力破防、L3 强效催化、招牌敏感带穿透、同场修罗场破防、隐私潜行压迫加成、首杀附加、心理破冰单角色冷却、同质化免疫与堕落侵蚀上限夹紧。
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
        erosion_coeff = 0.6
        shame_cap = max(0, 100 - int(current_depravity * erosion_coeff))
        if is_pregnant:
            shame_cap = min(shame_cap, _event_param('SHAME_10', 'shame_cap_02'))
        
        # 1. 状态锁与极值判定
        if _event_tag('SHAME_11') in tags or _event_tag('SHAME_12') in tags or _event_tag('SHAME_13') in tags:
            print(f" [羞耻引擎] {char_name} 处于冻结/死寂/解离锁状态，当回合羞耻停止下降。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 处于冻结/解离保护态，本轮羞耻不下降', 'info')
            continue
            
        rebound_delta = 0
        has_rebound = _event_tag('SHAME_14') in tags
        if has_rebound:
            rebound_val = current_shame + _event_param('SHAME_14', 'rebound_val_01')
            rebound_val = min(shame_cap, _event_param('SHAME_14', 'rebound_val_02'), max(_event_param('SHAME_14', 'rebound_val_03'), rebound_val))
            other_active_shame = [
                t for t in tags
                if t not in (_event_tag('SHAME_14'), _event_tag('SHAME_15'), _event_tag('SHAME_16'), _event_tag('SHAME_17'))
            ]
            if not other_active_shame:
                computed_shame_changes[char_name] = rebound_val
                print(f" [羞耻引擎] {char_name} 触发【耻感反弹_苏醒】，羞耻度回升至 {rebound_val} (堕落侵蚀上限 {shame_cap})。")
                _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 触发耻感反弹：羞耻回升至 {rebound_val}（上限 {shame_cap}）', 'warn')
                continue
            rebound_delta = rebound_val - current_shame
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 同轮触发耻感反弹（{rebound_delta:+d}），与本轮其他事件合并结算', 'warn')
            
        # 2. 基础衰减分值计算（拆分 C 烈度与特殊事件，防同质化免疫误伤内射/查岗/怀孕/自渎撞破）
        c_delta = 0
        special_delta = 0
        is_first = _event_tag('SHAME_17') in tags
        sh19_fired_this_turn = False
        
        for tag in tags:
            # A/B烈度零羞耻（日常态）；亲密进行态允许 B 档携带轻/中度亲密推进
            if tag == _event_tag('SHAME_01'): c_delta -= _event_param('SHAME_01', 'base_delta_01')
            elif tag == _event_tag('SHAME_02'): c_delta -= (_event_param('SHAME_02', 'base_delta_01') if is_first else _event_param('SHAME_02', 'base_delta_02'))
            elif tag == _event_tag('SHAME_03'): c_delta -= (_event_param('SHAME_03', 'base_delta_01') if is_first else _event_param('SHAME_03', 'base_delta_02'))
            elif tag == _event_tag('SHAME_04'): c_delta -= (_event_param('SHAME_04', 'base_delta_01') if is_first else _event_param('SHAME_04', 'base_delta_02'))
            elif tag == _event_tag('SHAME_19'):
                base_sh19_floor = _event_param('SHAME_19', 'cur_shame_01')
                eff_sh19_floor = 55 if cur_passive >= 2 else base_sh19_floor
                if current_shame > eff_sh19_floor:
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
                        sh19_fired_this_turn = True
                        if isinstance(shame19_fired_out, set):
                            shame19_fired_out.add(char_name)
                        special_delta -= _event_param('SHAME_19', 'base_delta_02')
                        if cur_passive >= 2 and current_shame <= base_sh19_floor:
                            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 被动Lv.2认知欺诈滤镜：破冰窗口延展至羞耻>55，试探奏效', 'positive')
                        if cur_passive >= 1:
                            special_delta -= 1
                            print(f" [羞耻引擎] 👁️ {char_name} 触发【被动 Lv.1 洞察之瞳·破冰戳破】(羞耻{current_shame}>{eff_sh19_floor})，试探降羞额外 -1。")
                            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 被动Lv.1洞察之瞳：心理破冰额外降羞 -1', 'positive')
                        if isinstance(shame19_used_out, dict) and current_action is not None:
                            shame19_used_out[char_name] = int(current_action)
            elif tag == _event_tag('SHAME_05'): special_delta -= _event_param('SHAME_05', 'base_delta_01')
            elif tag == _event_tag('SHAME_06'): special_delta -= _event_param('SHAME_06', 'base_delta_01')
            elif tag == _event_tag('SHAME_07'): special_delta -= _event_param('SHAME_07', 'base_delta_01')
            elif tag == _event_tag('SHAME_08'): special_delta -= _event_param('SHAME_08', 'base_delta_01')
            elif tag == _event_tag('SHAME_09'): special_delta -= _event_param('SHAME_09', 'base_delta_01')
            elif tag == _event_tag('SHAME_20'): special_delta -= _event_param('SHAME_20', 'base_delta_01')

        _sh_coercive_tags = {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')}
        _non_coercive_sh = not (set(tags) & _sh_coercive_tags)
        _mast_turns_sh = int((masturbation_trace_map or {}).get(char_name, 0) or 0) if isinstance(masturbation_trace_map, dict) else 0
        if _non_coercive_sh and _mast_turns_sh > 0:
            if sh19_fired_this_turn:
                special_delta -= 1
                _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 自渎余韵心虚：心理破冰降羞额外 -1', 'positive')
            elif c_delta < 0:
                c_delta -= 1
                _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 自渎余韵羞耻易溃：防线穿透额外 -1', 'positive')
        if (_non_coercive_sh and keepsake_confront_targets and char_name in keepsake_confront_targets
                and (current_shame < 75 or current_depravity >= 15)):
            special_delta -= 1
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 当面出示贴身珍藏把柄施压：防线额外穿透 -1', 'positive')
        _ms_sh_slot = (micro_states_map.get(char_name) if isinstance(micro_states_map, dict) else None) or {}
        if _non_coercive_sh and bool(_ms_sh_slot.get('confusion_debt')):
            if sh19_fired_this_turn:
                special_delta -= 1
                _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 认知失调余震：心防尚未回稳，心理破冰额外 -1', 'positive')
            elif c_delta < 0:
                c_delta -= 1
                _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 认知失调余震：理智仍在替方才动摇找借口，防线穿透额外 -1', 'positive')
            
        if c_delta == 0 and special_delta == 0 and rebound_delta == 0:
            continue

        # 2.5 高魅力破防、L3强效催化、招牌敏感带命中、项圈支配、修罗场撞破破防与空间隐私潜行压迫
        if charm_info['shame_extra_drop'] > 0 and c_delta < 0:
            c_delta -= charm_info['shame_extra_drop']
            print(f" [羞耻引擎] ✨ 宿主魅力({charm_info['charm']}·{charm_info['name']})压场：羞耻防线额外 -{charm_info['shame_extra_drop']}。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'魅力{charm_info["charm"]}压场：{char_name}羞耻额外 -{charm_info["shame_extra_drop"]}', 'positive')
        buff_lv = _sensual_buff_level(
            parsed_buffs_all.get(char_name) or [],
            aroma_active=_aroma_level_for(aroma_targets, char_name),
            zone_level=int((sensual_zone_levels or {}).get(char_name) or 0),
        )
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
        if c_delta < 0 and (inter_heroine_active is True or char_name in (inter_heroine_active or ())):
            c_delta -= 1
            print(f" [羞耻引擎] 👁️ {char_name} 处于【同场暗流撞破（inter_heroine≥2）】修罗场张力，羞耻额外 -1。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 修罗场暗流张力：羞耻额外 -1', 'positive')
        char_traits = set((wardrobe_traits_map or {}).get(char_name) or ())
        if 'collar_leash' in char_traits and c_delta < 0:
            c_delta -= 1
            print(f" [羞耻引擎] ⛓️ {char_name} 佩戴项圈/颈环标记，支配压迫令羞耻额外 -1。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 佩戴颈环/项圈支配压迫：羞耻额外 -1', 'positive')
        if privacy == 'locked_private' and c_delta < 0 and any(
            isinstance(b, dict) and b.get('modifier') == 'restraint' and int(b.get('turns') or 0) > 0
            for b in (parsed_buffs_all.get(char_name) or ())
        ):
            c_delta -= 1
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 支配契约丝带私密轻缚：防线穿透额外 -1', 'positive')
        if c_delta < 0 and (desire_map is not None or breakthrough_targets):
            cur_des_sh = int((desire_map or {}).get(char_name, 0) or 0)
            is_bt_sh = bool(breakthrough_targets and char_name in breakthrough_targets)
            if is_bt_sh or cur_des_sh >= 90:
                c_delta -= 2
                print(f" [羞耻引擎] 🔥 {char_name} 高欲临界/破堤软化防线（欲望{cur_des_sh}）：羞耻额外 -2。")
                _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 高欲临界软化防线：羞耻额外 -2', 'positive')
            elif cur_des_sh >= 60:
                c_delta -= 1
                print(f" [羞耻引擎] 🔥 {char_name} 高欲（{cur_des_sh}）软化防线：羞耻额外 -1。")
                _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 高欲软化防线：羞耻额外 -1', 'positive')
        if is_stealth_taboo and c_delta < 0:
            c_delta = -max(abs(c_delta) + 1, int(round(abs(c_delta) * 1.25)))
            print(f" [羞耻引擎] 🤫 {char_name} 处于【{privacy} 禁忌潜行压迫】，羞耻降幅 ×1.25 -> {c_delta}。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 禁忌潜行压迫：羞耻降幅 ×1.25', 'positive')
        _phys_sh_ent = (physiology_map or {}).get(char_name) if isinstance(physiology_map, dict) else None
        _h_hormone_sh = str((_phys_sh_ent or {}).get('hormone_phase') or '') if isinstance(_phys_sh_ent, dict) else ''
        _sh_coercive_tags = {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')}
        if (not is_pregnant) and current_sta > 15 and not (set(tags) & _sh_coercive_tags) and _h_hormone_sh == '温养休整期' and bool(char_acts) and ('core' not in char_acts) and c_delta < 0:
            c_delta -= 1
            print(f" [羞耻引擎] 🫖 {char_name} 处于【温养休整期】非核心温柔迂回（口/手/胸/足），防线软化额外 -1。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 温养休整期非核心侍奉：防线软化额外 -1', 'positive')
            
        # 3. 堕落乘数 (堕落>60时，降幅 × 1.5)、同质化递减先于软顶（避免双重腰斩）与连拍 beat_steps 缩放
        if current_depravity > 60:
            if c_delta < 0:
                c_delta = int(round(c_delta * 1.5))
            if special_delta < 0:
                special_delta = int(round(special_delta * 1.5))
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 堕落>60侵蚀放大：羞耻降幅 ×1.5', 'info')
        try:
            step_n_sh = min(3, max(1, int(beat_steps or 1)))
        except (TypeError, ValueError):
            step_n_sh = 1
        if step_n_sh >= 2 and c_delta < 0:
            step_mult_sh = 1.0 + 0.35 * (step_n_sh - 1)
            c_delta = int(round(c_delta * step_mult_sh))
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} {step_n_sh}拍连拍累计推进：C烈度降羞 ×{step_mult_sh:.2f}', 'info')
        # 4. 同质化递减折扣先于软顶（第2轮 ×0.7 / Lv.4 ×0.8，第3轮+ ×0.4 且保底 -1）
        if _event_tag('SHAME_15') in tags and c_delta < 0:
            imm2_mult = 0.8 if cur_passive >= 4 else float(_event_param('SHAME_15', 'base_delta_01'))
            c_delta = min(-1, int(round(c_delta * imm2_mult)))
            lv4_hint = '·Lv.4优待' if cur_passive >= 4 else ''
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 连续同类C烈度(第2轮{lv4_hint})：羞耻降幅递减 ×{imm2_mult:g}', 'info')
        elif _event_tag('SHAME_16') in tags and c_delta < 0:
            imm3_mult = float(_event_param('SHAME_16', 'base_delta_01'))
            c_delta = min(-1, int(round(c_delta * imm3_mult))) if imm3_mult > 0 else 0
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 连续同类C烈度(第3轮+)：羞耻降幅递减 ×{imm3_mult:g}（保底-1）', 'info')
        if step_n_sh >= 3:
            shame_soft_cap = -12 if current_shame > 70 else -16
        elif step_n_sh == 2:
            shame_soft_cap = -10 if current_shame > 70 else -14
        else:
            shame_soft_cap = -7 if current_shame > 70 else -10
        if c_delta < shame_soft_cap:
            print(f" [羞耻引擎] 🛡️ {char_name} 常规 C 烈度破防触发单轮软顶：{c_delta} -> {shame_soft_cap}。")
            _append_calc_note(calc_notes_out, 'shame', char_name, f'{char_name} 单轮C烈度降羞软顶封止在 {shame_soft_cap}', 'info')
            c_delta = shame_soft_cap
        if isinstance(soft_cap_headroom_out, dict) and c_delta < 0:
            soft_cap_headroom_out[char_name] = max(0, abs(shame_soft_cap) - abs(c_delta))

        base_delta = c_delta + special_delta + rebound_delta
        # 5. 计算最终羞耻并安全夹紧 (Clamping 0-shame_cap)
        new_shame = current_shame + base_delta
        new_shame = min(shame_cap, max(0, new_shame))
        computed_shame_changes[char_name] = new_shame
        print(f" [羞耻引擎] {char_name} 语义标签 {tags} 自动演算：羞耻 {current_shame} -> {new_shame} (净变动: {base_delta}, 上限: {shame_cap})")
        
    return computed_shame_changes


def process_depravity_system(depravity_events, memory_file, *, unlocked_caps=None, caps_out=None, calc_notes_out=None, unlocked_transitions_out=None, high_vig_targets=None):
    """
    语义化规则包：堕落系统后台自动化物理计算引擎
    处理堕落值的常规增加，并严格执行 30/60/90 阶梯锁死机制与持久化解锁上限。
    只有接收到特定的主动破锁标签，才能跨越极值屏障。
    当调用方传入 caps_out（正式 WAL 事务路径）时，不直接写盘，交由外层统一提交/回滚。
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
    high_vig_set = {h for h in (high_vig_targets or ()) if h in save_store.HEROINES}
    
    for char_name, tags in depravity_events.items() if depravity_events else []:
        if not tags or not isinstance(tags, list) or char_name == "徐承邺":
            continue
            
        match = re.search(rf"\[{re.escape(char_name)}\].*?堕落\s*(\d+)", content)
        if not match:
            continue
            
        current_dep = int(match.group(1))
        base_delta = 0
        saved_cap = int(persisted_caps.get(char_name, 30) or 30)
        unlock_delta = 0
        has_risk_complicit = False
        
        for tag in tags:
            if tag == _event_tag('DEPRAVITY_01'): base_delta += _event_param('DEPRAVITY_01', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_02'): base_delta += _event_param('DEPRAVITY_02', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_03'): base_delta += _event_param('DEPRAVITY_03', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_07'):
                base_delta += _event_param('DEPRAVITY_07', 'base_delta_01')
                has_risk_complicit = True
            elif tag == _event_tag('DEPRAVITY_08'):
                base_delta += _event_param('DEPRAVITY_08', 'base_delta_01')
                has_risk_complicit = True
            elif tag == _event_tag('DEPRAVITY_09'): base_delta += _event_param('DEPRAVITY_09', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_10'): base_delta += _event_param('DEPRAVITY_10', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_04') and saved_cap == _event_param('DEPRAVITY_04', 'unlocked_threshold_02'):
                unlock_delta = _event_param('DEPRAVITY_04', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_05') and saved_cap == _event_param('DEPRAVITY_05', 'unlocked_threshold_02'):
                unlock_delta = _event_param('DEPRAVITY_05', 'base_delta_01')
            elif tag == _event_tag('DEPRAVITY_06') and saved_cap == _event_param('DEPRAVITY_06', 'unlocked_threshold_02'):
                unlock_delta = _event_param('DEPRAVITY_06', 'base_delta_01')

        if has_risk_complicit and char_name in high_vig_set:
            base_delta += 1
            _append_calc_note(
                calc_notes_out, 'depravity', char_name,
                f'{char_name} 高危监视环境下越界失守/共谋：禁忌风险堕落额外 +1（仍受阶梯锁钳制）',
                'positive',
            )

        cap = saved_cap
        new_dep = current_dep + base_delta
        if unlock_delta:
            if new_dep + unlock_delta >= cap:
                new_dep += unlock_delta
                cap = {30: 60, 60: 90, 90: 100}[cap]
            else:
                _append_calc_note(
                    calc_notes_out, 'depravity', char_name,
                    f'{char_name} 距 {cap} 阶梯锁尚有距离（当前 {new_dep}+{unlock_delta}<{cap}），本次未触发上限解封',
                    'info',
                )
        if new_dep == current_dep and cap == saved_cap:
            continue

        if cap > saved_cap:
            persisted_caps[char_name] = cap
            if isinstance(caps_out, dict):
                caps_out[char_name] = cap
            if isinstance(unlocked_transitions_out, dict):
                unlocked_transitions_out[char_name] = {'from': saved_cap, 'to': cap}
            if caps_out is None:
                # 仅独立脚本直调（未走外层 WAL 事务）时兼容落盘
                try:
                    st_obj, ly_obj, _ = save_store.load_bundle(stage_root)
                    st_obj['mechanics'].setdefault('depravity_unlocked_caps', {})[char_name] = cap
                    save_store.save_bundle(stage_root, st_obj, ly_obj)
                except Exception:
                    pass
            print(f" [堕落引擎] 🔓 {char_name} 触发阶梯破锁，堕落上限永久解锁至 {cap}！")
            _append_calc_note(
                calc_notes_out, 'depravity', char_name,
                f'{char_name} 清醒主动突破 {saved_cap} 阶梯锁，堕落上限永久解封至 {cap}',
                'milestone',
            )
            
        if new_dep > cap:
            new_dep = cap
            print(f" [堕落引擎] {char_name} 触及 {cap} 阶梯死锁阈值（未满足破锁条件），数值已被强制拦截。")
            if cap < 100:
                _append_calc_note(
                    calc_notes_out, 'depravity', char_name,
                    f'{char_name} 已触及 {cap} 阶梯死锁上限（须由她清醒主动的越界动作或明确请求突破）',
                    'info',
                )
            
        new_dep = min(100, max(0, new_dep))
        computed_changes[char_name] = new_dep
        print(f" [堕落引擎] {char_name} 语义标签 {tags} 自动演算：堕落 {current_dep} -> {new_dep}")
        
    return computed_changes


CYCLE_OFFSETS = {"沈知韫": 0, "苏婉青": 3, "徐念薇": 6}

HORMONE_CYCLE_META = {
    "温养休整期": {
        "phase": "安全期",
        "short_tag": "温养微倦",
        "hint": "受孕低(3%) · 宜温热照料与口/手/胸/足非核心侍奉；喂饮红参凝露可免重度核心负荷",
    },
    "卵泡清醒期": {
        "phase": "常规期",
        "short_tag": "清朗充沛",
        "hint": "受孕常规(10%) · 跨夜回体更快；体力充沛(≥60)时亲密连战自然耗体略缓",
    },
    "排卵高欲期": {
        "phase": "危险期",
        "short_tag": "排卵高敏",
        "hint": "受孕高(20%) · 湿润与欲望唤起放大、破防更顺；配无形薄茧可零风险纵享禁忌张力",
    },
    "黄体敏倦期": {
        "phase": "常规期",
        "short_tag": "黄体细腻",
        "hint": "受孕常规(10%) · 胸乳胀敏(开发/欲望/羞潮放大)，情绪黏人易被贴身攻心破防",
    },
}

HEROINE_PHYS_PROFILE = {
    "沈知韫": {
        "stamina_drain_mult": 0.90,
        "aftercare_sta_bonus": 0,
        "nap_sta_bonus": 0,
        "company_control_rebound": -3,
        "aftercare_aff_bonus": 1,
        "acute_shame_transfer_mult": 1.0,
        "public_mask_acute_shame": 10,
        "wetness_gain_mult": 1.0,
        "coercion_resentment_mult": 1.0,
        "red_mark_extra_turns": 0,
        "red_mark_acute_shame": 0,
        "sig_orgasm_bonus": 0.04,
        "wet_sig_orgasm_bonus": 0.03,
        "high_wet_core_orgasm_bonus": 0.0,
        "over_edge_control_bonus": 2,
    },
    "苏婉青": {
        "stamina_drain_mult": 1.0,
        "aftercare_sta_bonus": 2,
        "nap_sta_bonus": 0,
        "company_control_rebound": 0,
        "aftercare_aff_bonus": 0,
        "acute_shame_transfer_mult": 1.35,
        "public_mask_acute_shame": 0,
        "wetness_gain_mult": 1.15,
        "coercion_resentment_mult": 1.20,
        "red_mark_extra_turns": 0,
        "red_mark_acute_shame": 0,
        "sig_orgasm_bonus": 0.04,
        "wet_sig_orgasm_bonus": 0.03,
        "high_wet_core_orgasm_bonus": 0.05,
        "over_edge_control_bonus": 0,
    },
    "徐念薇": {
        "stamina_drain_mult": 1.0,
        "aftercare_sta_bonus": 0,
        "nap_sta_bonus": 3,
        "company_control_rebound": 0,
        "aftercare_aff_bonus": 0,
        "acute_shame_transfer_mult": 1.0,
        "public_mask_acute_shame": 0,
        "wetness_gain_mult": 1.0,
        "coercion_resentment_mult": 1.0,
        "red_mark_extra_turns": 1,
        "red_mark_acute_shame": 8,
        "sig_orgasm_bonus": 0.04,
        "wet_sig_orgasm_bonus": 0.04,
        "high_wet_core_orgasm_bonus": 0.0,
        "over_edge_control_bonus": 0,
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


def cycle_forecast_info(char_name, current_day=None):
    """基于10日四相错位周期，返回当日周期日序(1..10)及距下次排卵高欲期与下一阶段的剩余天数。"""
    if current_day is None or int(current_day or 0) <= 0:
        return {
            "cycle_day": 0,
            "days_to_ovulation": 0,
            "days_to_warm_rest": 0,
            "days_to_next_phase": 0,
            "next_hormone_phase": "",
        }
    offset = CYCLE_OFFSETS.get(char_name, 0)
    pos = (int(current_day) + offset) % 10
    if pos in (0, 1):
        next_phase, days_next = "卵泡清醒期", 2 - pos
    elif pos in (2, 3, 4, 5):
        next_phase, days_next = "排卵高欲期", 6 - pos
    elif pos in (6, 7):
        next_phase, days_next = "黄体敏倦期", 8 - pos
    else:
        next_phase, days_next = "温养休整期", 10 - pos
    return {
        "cycle_day": pos + 1,
        "days_to_ovulation": 0 if pos in (6, 7) else (6 - pos) % 10,
        "days_to_warm_rest": 0 if pos in (0, 1) else (10 - pos) % 10,
        "days_to_next_phase": days_next,
        "next_hormone_phase": next_phase,
    }


def cycle_recovery(who, phase, stamina):
    if stamina > 65:
        return 0
    if phase == '卵泡清醒期':
        return {'沈知韫': 4, '徐念薇': 5, '苏婉青': 3}.get(who, 0)
    if phase == '温养休整期':
        return -2 if stamina < 35 else 0
    return 0


def physiology_cycle_info(current_day=None):
    """返回全体女主当日四相生理周期详情映射（保留 phase 键兼容受孕与湿润度引擎）。"""
    return {
        h: determine_cycle_detail(h, current_day)
        for h in save_store.HEROINES
    }


def fluid_lock_floor_for_turns(turns, creampie_count=0):
    """三阶体液锁定重启倍率输入下限：17~24回合锁>=78，9~16回合锁>=66，1~8回合锁>=54（累计内射>=3次末段升至58）。"""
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
    breakthrough=False,
    wetness=0,
    pre_wetness=None,
    edge_release=False,
    heroine_stamina=100,
    host_endure_level=0,
    effective_control=0,
    privacy='open_public',
    coercive=False,
    hormone_phase='',
    keepsake_use=False,
):
    """Progress multiplier for accepted stimulation only."""
    des_clamped = min(100, max(0, int(eff_des or 0)))
    dep_clamped = min(100, max(0, int(cur_dep or 0)))
    wet_clamped = min(100, max(0, int(wetness or 0)))
    charm_info = charm_tier_info(host_charm)
    bd_map = body_dev if isinstance(body_dev, dict) else {}
    char_bd = bd_map.get(char_name) if isinstance(bd_map.get(char_name), dict) else {}
    char_acts = list(body_acts or ())
    zone_candidates = char_acts if char_acts else (['core'] if int(raw_org_add or 0) >= 30 else [])
    max_z_lv = max((body_dev_level(char_bd.get(z, 0)) for z in zone_candidates), default=0)
    dev_bonus = {0: 0.0, 1: 0.05, 2: 0.12, 3: 0.22}.get(max_z_lv, 0.0)
    h_des = int(host_desire or 0)
    h_edge = int(edging_streak or 0)
    edge_bonus = 0.15 if h_edge >= 3 else (0.10 if h_des >= 85 else 0.0)
    h_vig = 100 if host_vigor is None else int(host_vigor)
    vigor_penalty = -0.15 if h_vig < 15 else 0.0
    h_sta_om = 100 if heroine_stamina is None else int(heroine_stamina)
    vigor_mastery_bonus = 0.04 if (h_vig >= 75 and (h_sta_om <= 55 or int(host_endure_level or 0) >= 2)) else 0.0
    control_dom_bonus = 0.04 if (str(privacy or '') == 'locked_private' and not bool(coercive) and int(effective_control or 0) >= 45) else 0.0
    cp_n_om = int(creampie_count or 0)
    creampie_bonus = 0.12 if cp_n_om >= 12 else (0.08 if cp_n_om >= 6 else (0.05 if cp_n_om >= 3 else 0.0))
    acute_shame_bonus = 0.06 if int(acute_shame or 0) >= 40 else 0.0
    s_org = max(0, int(session_orgasms or 0))
    multi_orgasm_bonus = 0.20 if s_org >= 2 else (0.12 if s_org >= 1 else 0.0)
    wetness_bonus = 0.12 if wet_clamped >= 85 else (0.06 if wet_clamped >= 60 else 0.0)
    explicit_core_hit = bool(body_acts and 'core' in char_acts)
    dry_check_wet = wet_clamped if pre_wetness is None else min(100, max(0, int(pre_wetness or 0)))
    dry_core_penalty = -0.12 if (explicit_core_hit and dry_check_wet < 25) else 0.0
    sig_zone_om = save_store.HEROINE_SIGNATURE_ZONES.get(char_name)
    h_prof_om = HEROINE_PHYS_PROFILE.get(char_name) or {}
    sig_hit_om = bool(sig_zone_om and sig_zone_om in zone_candidates)
    sig_orgasm_bonus = float(h_prof_om.get('sig_orgasm_bonus') or 0.0) if sig_hit_om else 0.0
    wet_sig_bonus = float(h_prof_om.get('wet_sig_orgasm_bonus') or 0.0) if (sig_hit_om and wet_clamped >= 70) else 0.0
    high_wet_core_bonus = float(h_prof_om.get('high_wet_core_orgasm_bonus') or 0.0) if (wet_clamped >= 75 and 'core' in zone_candidates) else 0.0
    edge_release_bonus = 0.10 if edge_release else 0.0
    breakthrough_bonus = 0.12 if breakthrough else 0.0
    luteal_chest_bonus = (0.06 if char_name == '苏婉青' else 0.04) if (str(hormone_phase or '') == '黄体敏倦期' and 'chest' in zone_candidates) else 0.0
    keepsake_use_bonus = 0.04 if bool(keepsake_use) else 0.0
    if breakthrough:
        mult_cap = 1.65
    elif edge_release or (wet_clamped >= 75 and sig_orgasm_bonus > 0):
        mult_cap = 1.58
    elif max_z_lv >= 3 and (wet_clamped >= 60 or (wet_clamped >= 40 and cp_n_om >= 3)):
        mult_cap = 1.56
    else:
        mult_cap = 1.50
    raw_mult = (
        0.6 + 0.4 * (des_clamped / 100.0) + 0.3 * (dep_clamped / 100.0)
        + charm_info['orgasm_mult_bonus'] + dev_bonus + edge_bonus + vigor_penalty + vigor_mastery_bonus + control_dom_bonus + creampie_bonus
        + acute_shame_bonus + multi_orgasm_bonus + wetness_bonus + dry_core_penalty + sig_orgasm_bonus
        + wet_sig_bonus + high_wet_core_bonus + edge_release_bonus + breakthrough_bonus + luteal_chest_bonus + keepsake_use_bonus
    )
    clamped = max(0.45, min(mult_cap, raw_mult))
    return clamped, {
        'charm_bonus': charm_info['orgasm_mult_bonus'],
        'dev_bonus': dev_bonus,
        'edge_bonus': edge_bonus,
        'vigor_penalty': vigor_penalty,
        'vigor_mastery_bonus': vigor_mastery_bonus,
        'control_dom_bonus': control_dom_bonus,
        'creampie_bonus': creampie_bonus,
        'acute_shame_bonus': acute_shame_bonus,
        'multi_orgasm_bonus': multi_orgasm_bonus,
        'wetness_bonus': wetness_bonus,
        'dry_core_penalty': dry_core_penalty,
        'sig_orgasm_bonus': sig_orgasm_bonus,
        'wet_sig_bonus': wet_sig_bonus,
        'high_wet_core_bonus': high_wet_core_bonus,
        'edge_release_bonus': edge_release_bonus,
        'breakthrough_bonus': breakthrough_bonus,
        'luteal_chest_bonus': luteal_chest_bonus,
        'keepsake_use_bonus': keepsake_use_bonus,
        'mult_cap': mult_cap,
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
    sensual_zone_levels=None,
    intimate_active=False,
    climax_held_targets=None,
    actor_buffs_map=None,
    wardrobe_traits_map=None,
    wardrobe_linked_zones_map=None,
    adrenaline_chars=None,
    elapsed_hours=0,
    allow_natural_cooling=False,
    action_category='A',
    acute_shame_map=None,
    afterglow_map=None,
    session_orgasms_map=None,
    wetness_map=None, pre_wetness_map=None, slow_targets=(), restart_targets=None,
    physiology_map=None,
    withdrawal_chars=None,
    prev_climax_held=None,
    held_out=None,
    calc_notes_out=None,
    beat_steps=1,
    host_endure_level=0,
    control_map=None,
    charm_bt_out=None,
    bt_succeeded_out=None,
    shame19_fired_chars=None,
    inter_heroine_rival_chars=None,
    semi_open_risk=False,
    keepsake_use_targets=None,
    soft_sense_targets=None,
):
    """
    语义化规则包：生理体力与欲望高潮后台计算引擎
    接管欲望自然渗漏、复合感官刺激、三级官能Buff与扩香光环、招牌敏感带协同、欲拒还迎禁忌拉扯悸动、刺激上限(80)、临界突破(100，含体液锁定期与魅力协同)、
    隐私潜行肾上腺素、同源高潮增速调制(含1.50x软顶/耐力见底阻尼/极限控场/内射惯性)与亲密高潮/体力确定性保底联动、
    场景切换回落、体力消耗、三阶体液锁定、自慰暗中纾解与自动高潮清算。
    """
    if (not ds_events and not creampie_chars and not active_cast and not coy_chars and not shame_events and not soft_sense_targets) or not os.path.exists(memory_file):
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
    soft_sense_set = set(soft_sense_targets or ())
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
    for c_ss in soft_sense_set:
        if c_ss in save_store.HEROINES and c_ss not in seen_chars:
            iter_items.append((c_ss, []))
            seen_chars.add(c_ss)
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
        match_pas_ds = re.search(rf"\[{re.escape(char_name)}\].*?被动\s*Lv\.?(\d+)", content)
        
        if not (match_aff and match_shame and match_des and match_sta):
            continue
            
        cur_aff = int(match_aff.group(1))
        cur_shame = int(match_shame.group(1))
        cur_dep = int(match_dep.group(1)) if match_dep else 0
        cur_des = int(match_des.group(1))
        cur_sta = int(match_sta.group(1))
        cur_org = int(match_org.group(1)) if match_org else 0
        cur_cp = int(match_cp.group(1)) if match_cp else 0
        cur_pas_ds = int(match_pas_ds.group(1)) if match_pas_ds else 0
        char_acts = list(acts_map.get(char_name) or ())
        char_shame_tags = set(shame_map.get(char_name) or ())
        has_active_c_shame = bool(char_shame_tags & active_c_shame_set)
        is_full_phys_stim = bool(intimate_active or has_active_c_shame or bool(char_acts))
        sig_zone = save_store.HEROINE_SIGNATURE_ZONES.get(char_name)
        sig_hit = bool(sig_zone and sig_zone in char_acts)
        is_coy = char_name in coy_set
        char_buffs = parsed_buffs.get(char_name) or []
        char_buff_lv = _sensual_buff_level(
            char_buffs,
            aroma_active=_aroma_level_for(aroma_targets, char_name),
            zone_level=int((sensual_zone_levels or {}).get(char_name) or 0),
        )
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
        # Only a participant's own action or a proven sensory expectation can amplify desire.
        char_traits = set((wardrobe_traits_map or {}).get(char_name) or ())
        is_blindfolded = bool({'blindfold','hood_muffle'} & char_traits)
        stimulus_tags = {_event_tag('DS_02'), _event_tag('DS_03'), _event_tag('DS_04'),
                         _event_tag('DS_14'), _event_tag('DS_15'), _event_tag('DS_16')}
        if not is_blindfolded:
            stimulus_tags.add(_event_tag('DS_01'))
        has_source = bool(char_acts or has_active_c_shame or stimulus_tags.intersection(tags))
        _ds_coercive_pre_init = {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')}
        _ds_non_coercive_init = (_event_tag('DS_10') not in tags) and not (char_shame_tags & _ds_coercive_pre_init)
        if shame19_fired_chars is not None:
            sh19_actually_fired = char_name in shame19_fired_chars
        else:
            _eff_sh19_fl_ds = 55 if cur_pas_ds >= 2 else _event_param('SHAME_19', 'cur_shame_01')
            sh19_actually_fired = (_event_tag('SHAME_19') in char_shame_tags) and (cur_shame > _eff_sh19_fl_ds)
        has_flirt_source = bool(
            _ds_non_coercive_init
            and (sh19_actually_fired or is_coy)
        )
        seepage_context_ok = (has_source or has_flirt_source) and (privacy != 'open_public' or len(active_cast or ()) < 2 or intimate_active)
        aff_seepage_gain = 3 if (cur_shame < 40 and cur_aff > 75) else (2 if (cur_shame < 55 and cur_aff > 70) else 0)
        dep_seepage_gain = 3 if cur_dep >= 90 else (2 if cur_dep >= 60 else 0)
        seepage_gain = max(aff_seepage_gain, dep_seepage_gain)
        seepage_eligible = (seepage_gain > 0) and seepage_context_ok and (cur_sta > 15) and (cur_des < 65) and (not ag_grace)
        _buff_ambient_ok = bool(
            char_buff_lv >= 2
            and cur_sta > 15
            and (not ag_grace)
            and _ds_non_coercive_init
            and (
                is_coy
                or sh19_actually_fired
                or (str(action_category or 'A').upper() in ('B', 'C') and privacy != 'open_public')
            )
        )
        can_cool_passive = bool(allow_natural_cooling and (cur_des > 0 or cur_org > 0))
        if char_name in passive_only_chars and not seepage_eligible and not char_acts and not is_coy and not has_active_c_shame and not _buff_ambient_ok and not can_cool_passive:
            continue

        new_des = cur_des
        new_sta = cur_sta
        new_org = cur_org
        
        # 1. 引擎底层被动：好感渗漏 / 深渊易感体质习惯化唤起（非断电、非饱足窗且欲望<65时生效，封顶65；取max不叠加）
        if seepage_eligible:
            new_des = min(65, new_des + seepage_gain)
            if dep_seepage_gain > aff_seepage_gain:
                print(f" [欲望引擎] {char_name} 触发【深渊易感体质·习惯化唤起】(堕落{cur_dep})，欲望暗流自动 +{seepage_gain}（封顶65）。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 深渊易感体质习惯化唤起(堕落{cur_dep})：欲望自动 +{seepage_gain}', 'info')
            else:
                print(f" [欲望引擎] {char_name} 触发【好感渗漏】，欲望底层暗流自动 +{seepage_gain}（封顶65）。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 好感渗漏(低羞耻+高好感)：欲望自动 +{seepage_gain}', 'info')
            
        # 2. 标签解析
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
            elif tag == _event_tag('DS_08'): new_sta -= _scale_sta_loss(_event_param('DS_08', 'new_sta_01')); has_explicit_stamina = True
            elif tag == _event_tag('DS_09'): new_sta -= _scale_sta_loss(_event_param('DS_09', 'new_sta_01')); has_explicit_stamina = True
            elif tag == _event_tag('DS_10'):
                resist_base = _event_param('DS_10', 'new_sta_01')
                resist_loss = resist_base
                new_sta -= _scale_sta_loss(resist_loss)
                has_explicit_stamina = True
            elif tag == _event_tag('DS_11'): continue  # Retired. No fatigue from an unfinished scene.
            elif tag == _event_tag('DS_12'):
                nap_prof_bonus = int(h_phys_prof.get('nap_sta_bonus') or 0) if apply_phys_prof else 0
                new_sta += (_event_param('DS_12', 'new_sta_01') + int(nap_bonus or 0) + nap_prof_bonus)
                has_explicit_stamina = True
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
        if is_blindfolded:
            sensory_visual = 0
            has_active_arousal = has_source
            if sensory_audio > 0:
                sensory_audio = max(sensory_audio + 1, int(round(sensory_audio * 1.25)))
            if has_phys_stim or bool(char_acts):
                new_des += 2
                has_active_arousal = True
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 盲视/头套剥离视觉：听触感官放大(欲望额外 +2)', 'positive')
        if cur_shame > 80 and sensory_visual > 0:
            if char_buff_lv < 1 and not is_coy and sensory_visual > 2:
                sensory_visual = 2
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 高羞耻防线(>80)克制视线：视觉刺激限幅至 +2', 'info')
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
        char_linked_zones = (wardrobe_linked_zones_map or {}).get(char_name) if isinstance(wardrobe_linked_zones_map, dict) else {}
        if isinstance(char_linked_zones, dict) and char_linked_zones and char_acts:
            for _lz_z in char_acts:
                if _lz_z not in char_linked_zones:
                    continue
                if _lz_z == 'core' and 'open_crotch' in char_traits:
                    continue
                if _lz_z == 'foot' and bool({'high_heel', 'garter'} & char_traits):
                    continue
                _lz_item = str(char_linked_zones.get(_lz_z) or '定制衣饰')
                new_des += 2
                has_active_arousal = True
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 穿戴「{_lz_item}」织物增敏协同：欲望额外 +2', 'positive')
                break

        # L2 and L3 sensual buffs amplify active stimulation AND gently warm ambient desire in flirt/non-public B/C scenes (capped at 55 without touch/sense).
        _ds_coercive_buf = {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')}
        _buf_non_coercive = (_event_tag('DS_10') not in tags) and not (char_shame_tags & _ds_coercive_buf)
        if not has_scene_decay and not has_sleep_reset and char_buff_lv >= 2 and _buf_non_coercive:
            if has_source:
                new_des += 2
                has_active_arousal = True
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 官能催情气场(L{char_buff_lv})放大刺激：欲望额外 +2', 'positive')
            elif _buff_ambient_ok and new_des < 55:
                _amb_add = 4 if char_buff_lv >= 3 else 3
                _amb_after = min(55, new_des + _amb_add)
                _amb_eff = _amb_after - new_des
                if _amb_eff > 0:
                    new_des = _amb_after
                    has_active_arousal = True
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 空间/皮下催情暗流(L{char_buff_lv})酝酿升温：欲望 +{_amb_eff}（无触碰封顶55）', 'positive')
        if (privacy in ('open_public', 'semi_open', 'thin_wall') and not has_scene_decay and not has_sleep_reset
                and any(isinstance(b, dict) and b.get('modifier') == 'remote_vibe' and int(b.get('turns') or 0) > 0 for b in char_buffs)):
            new_des += 2
            has_active_arousal = True
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 双生共感秘戒隔空暗震：半公开情动额外 +2', 'positive')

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
        elif privacy == 'semi_open' and semi_open_risk and has_active_arousal and not has_scene_decay and not has_sleep_reset:
            new_des += 1
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 虚掩门廊暴露悸动：欲望额外 +1', 'positive')
        _ds_coercive_pre = {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')}
        _ds_non_coercive = (_event_tag('DS_10') not in tags) and not (char_shame_tags & _ds_coercive_pre)
        if (_ds_non_coercive and char_name in (inter_heroine_rival_chars or ())
                and (cur_dep >= 30 or cur_aff >= 65) and has_source and has_active_arousal
                and not has_scene_decay and not has_sleep_reset):
            new_des += 3
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 修罗场争宠竞艳(撞破掌握Lv.2)：欲望额外 +3', 'positive')
        _ks_use_hit = bool(_ds_non_coercive and char_name in (keepsake_use_targets or ())
                           and (intimate_active or has_active_c_shame or bool(char_acts) or has_active_arousal)
                           and not has_scene_decay and not has_sleep_reset)
        if _ks_use_hit:
            new_des += 4
            has_active_arousal = True
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 亲密穿戴复用贴身珍藏：欲望额外 +4', 'positive')
        if char_name in adr_set and has_active_arousal and not has_scene_decay and not has_sleep_reset:
            turn_des_gain = max(0, new_des - cur_des)
            adr_bonus = max(2, int(round(turn_des_gain * 0.20)))
            new_des += adr_bonus
            print(f" [欲望引擎] ⚡ {char_name} 处于【激发转移余波】窗口，心跳错位放大感官，欲望额外 +{adr_bonus}。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 激发转移余波：感官心跳放大，欲望额外 +{adr_bonus}', 'positive')
        if cur_acute >= save_store.ACUTE_SHAME_ACTIVE and has_active_arousal and not has_scene_decay and not has_sleep_reset:
            ac_raw_add = min(4, max(2, cur_acute // 20))
            ac_prof_mult = float(h_phys_prof.get('acute_shame_transfer_mult') or 1.0)
            ac_dep_extra = 2 if cur_dep >= 90 else (1 if cur_dep >= 60 else 0)
            ac_cap = 8 if cur_dep >= 90 else (7 if cur_dep >= 60 else 6)
            ac_des_add = min(ac_cap, max(ac_raw_add, int(round(ac_raw_add * ac_prof_mult))) + ac_dep_extra)
            new_des += ac_des_add
            if ac_dep_extra > 0:
                print(f" [欲望引擎] 🔥 {char_name} 处于【瞬时羞耻潮({cur_acute}) × 深渊耻感快感化(堕落{cur_dep})】，欲望额外 +{ac_des_add}。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 深渊耻感反差快感化(堕落{cur_dep})：感官灼热放大，欲望额外 +{ac_des_add}', 'positive')
            else:
                print(f" [欲望引擎] 🔥 {char_name} 处于【瞬时羞耻潮({cur_acute})激发转移】，羞窘灼烧放大感官，欲望额外 +{ac_des_add}。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 羞耻反差激发转移：感官灼热放大，欲望额外 +{ac_des_add}', 'positive')
        if char_name in (withdrawal_chars or ()) and has_source and has_active_arousal and not has_scene_decay and not has_sleep_reset:
            new_des += 4
            print(f" [欲望引擎] ⚡ {char_name} 处于【打断重燃窗】顺势重续，压抑燥意回涌，欲望额外 +4。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 打断重燃悸动：顺势重续欲望额外 +4', 'positive')
        # 3.6 四相生理周期动态欲望调制（严守已孕/高墙/断电/非强迫保护，均受下方 80 平台与突破规则约束）
        _ds_coercive_sh = {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')}
        _cycle_des_safe = (
            (not is_char_preg_ds)
            and bool(h_hormone_ds)
            and not has_scene_decay
            and not has_sleep_reset
            and cur_sta > 15
            and not (cur_shame >= 90 and cur_dep < 10)
            and _event_tag('DS_10') not in tags
            and not (char_shame_tags & _ds_coercive_sh)
        )
        if _cycle_des_safe:
            if h_hormone_ds == '排卵高欲期' and has_source and has_active_arousal:
                new_des += 2
                print(f" [欲望引擎] 🔥 {char_name} 处于【排卵高欲期】潮热敏感，欲望额外 +2。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 排卵高欲期潮热敏感：欲望额外 +2', 'positive')
            elif h_hormone_ds == '黄体敏倦期' and ('chest' in char_acts):
                luteal_des_add = 3 if char_name == '苏婉青' else 2
                new_des += luteal_des_add
                has_active_arousal = True
                print(f" [欲望引擎] 💗 {char_name} 处于【黄体敏倦期】胸乳胀敏，触胸欲望额外 +{luteal_des_add}。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 黄体敏倦期胸乳胀敏：欲望额外 +{luteal_des_add}', 'positive')
            elif h_hormone_ds == '温养休整期' and bool(char_acts) and ('core' not in char_acts):
                new_des += 2
                has_active_arousal = True
                print(f" [欲望引擎] 🫖 {char_name} 处于【温养休整期】非核心侍奉窗口（口/手/胸/足），欲望额外 +2。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 温养休整期非核心侍奉：欲望额外 +2', 'positive')
        has_charm_bt = _event_tag('DS_06') in tags
        has_breakthrough = (has_charm_bt or _event_tag('DS_07') in tags)
        has_aphro_potent_ds = any(
            isinstance(b, dict) and b.get('modifier') == 'aphrodisiac_potent' and int(b.get('turns') or 0) > 0
            for b in char_buffs
        )
        has_sensory_lock_ds = any(
            isinstance(b, dict) and b.get('modifier') == 'sensory_lock' and int(b.get('turns') or 0) > 0
            for b in char_buffs
        )
        # 3.7 含蓄感官弱证据保底：避免文学化克制反应被词法删空后反被非亲密自然冷却倒扣
        has_soft_sense = False
        if (
            char_name in soft_sense_set
            and not has_active_arousal
            and not has_scene_decay
            and not has_sleep_reset
            and not has_self_relief
            and cur_sta > 15
            and _ds_non_coercive_init
        ):
            has_soft_sense = True
            if (not ag_grace) and new_des < 45:
                soft_add = min(3, 45 - new_des)
                if soft_add > 0:
                    new_des += soft_add
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 含蓄感官暗涌（弱证据保底）：欲望温和 +{soft_add}', 'info')
        # 3.8 女主对称自然冷却（非亲密态且本轮无主动刺激/无显式回落时，按平稳互动、跨小时与生理断电自然回落欲望与未清算高潮；sensory_lock 锁温保欲屏蔽常规降温）
        if (
            allow_natural_cooling
            and not has_active_arousal
            and not has_flirt_source
            and not has_soft_sense
            and not has_scene_decay
            and not has_sleep_reset
            and not has_self_relief
            and not has_active_c_shame
            and not char_acts
            and _event_tag('DS_17') not in tags
        ):
            if has_sensory_lock_ds and cur_sta > 15:
                if new_des > 0:
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 深渊鎏金支配神匣锁温保欲：屏蔽非亲密自然降温', 'positive')
            else:
                cat_up_cool = str(action_category or 'A').upper()
                is_low_warm_keep = (
                    0 < cur_des < 35
                    and int(elapsed_hours or 0) == 0
                    and cur_sta > 15
                    and not ag_grace
                )
                if is_low_warm_keep:
                    if sh19_actually_fired and _ds_non_coercive_init:
                        cool_a_des = 0
                    else:
                        cool_a_des = 2 if cat_up_cool == 'A' else 1
                else:
                    cool_a_des = 5 if cat_up_cool == 'A' else 3
                cool_h_des = min(25, max(0, int(elapsed_hours or 0)) * 5)
                cool_exh_des = 10 if cur_sta <= 15 else 0
                cool_des_total = cool_a_des + cool_h_des + cool_exh_des
                cool_org_total = (15 if cat_up_cool == 'A' else 8) + min(75, max(0, int(elapsed_hours or 0)) * 25) + (20 if cur_sta <= 15 else 0)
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
        
        # 4. 物理刺激上限拦截 (80；高湿润/招牌+L2官能/高羞耻潮/终局堕落90+平滑穿透至 90；深情高湿/连潮自然破百) 与 临界突破 (100)
        charm_bt_fl, humil_bt_fl = compute_breakthrough_floors(host_charm, cur_dep)
        bt_floor = charm_bt_fl if has_charm_bt else humil_bt_fl
        if has_source and has_breakthrough and (cur_des >= bt_floor or new_des >= bt_floor):
            new_des = _event_param('DS_06', 'new_des_01')
            if has_charm_bt and isinstance(charm_bt_out, set):
                charm_bt_out.add(char_name)
            if isinstance(bt_succeeded_out, set):
                bt_succeeded_out.add(char_name)
            print(f" [欲望引擎] {char_name} 触发【临界突破】，欲望强行贯穿阈值直达 100！")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 触发临界突破：欲望贯穿80上限直达 100', 'positive')
        else:
            if has_breakthrough:
                if has_source and _ds_non_coercive and not has_scene_decay:
                    new_des += 5
                    _append_calc_note(
                        calc_notes_out, 'ds', char_name,
                        f'{char_name} 尚未触及临界突破门槛({bt_floor})，本次压迫/羞辱转为额外情欲推力 +5',
                        'info',
                    )
                else:
                    _append_calc_note(
                        calc_notes_out, 'ds', char_name,
                        f'{char_name} 缺少实证刺激或未达临界门槛({bt_floor})，未触发破百',
                        'info',
                    )
            if new_des > 80 and cur_des < 100:
                is_deep_or_heavy_int = bool(
                    intimate_active
                    and (
                        (t_sh03 in char_shame_tags) or (t_sh04 in char_shame_tags)
                        or (t_sh06 in char_shame_tags) or (t_sh07 in char_shame_tags)
                        or ('core' in char_acts)
                    )
                )
                natural_peak_ok = bool(
                    is_deep_or_heavy_int
                    and _ds_non_coercive
                    and (
                        ((cur_wet_ds >= 80 or cur_org >= 80 or prev_sorg >= 1) and (cur_aff >= 65 or cur_dep >= 45) and new_des >= 90)
                        or ((cur_wet_ds >= 85 or prev_sorg >= 1) and new_des >= 85)
                    )
                )
                smooth_plateau_ok = (cur_wet_ds >= 75) or (sig_hit and char_buff_lv >= 2) or (cur_acute >= 55) or (cur_dep >= 90 and (sig_hit or cur_acute >= save_store.ACUTE_SHAME_ACTIVE))
                if natural_peak_ok:
                    new_des = min(100, new_des)
                    print(f" [欲望引擎] 🌊 {char_name} 深情高潮交融，欲望自然满溢至 {new_des}。")
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 高湿/高潮深情交融自然冲破平台至 {new_des}', 'positive')
                elif smooth_plateau_ok:
                    new_des = min(90, max(cur_des, new_des)) if cur_des > 80 else min(90, new_des)
                    print(f" [欲望引擎] 🌊 {char_name} 生理唤起/反差充盈，平滑穿透 80 平台期至 {new_des}。")
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 生理/感官充盈平滑冲破80平台期至 {new_des}', 'positive')
                else:
                    new_des = min(90, max(cur_des, 80)) if cur_des > 80 else 80
                    print(f" [欲望引擎] {char_name} 欲望被拦截在 {new_des}（物理刺激上限，需特定临界突破或高湿深融）。")
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 常规刺激欲望封顶 {new_des}（需临界突破或高湿深融贯至100）', 'info')
                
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
            turns = max((int(b['turns']) for b in char_buffs if save_store.is_fluid_lock(b)), default=0)
            restart = (char_name in restart_targets if restart_targets is not None else
                       bool(char_acts or has_active_c_shame or (has_phys_stim and intimate_active)))
            if turns and restart and not (ag_grace or has_scene_decay or has_sleep_reset or has_self_relief
                                          or char_name in (creampie_chars or ()) or _event_tag('DS_17') in tags):
                floor = fluid_lock_floor_for_turns(turns, cur_cp)
                delta = max(0, floor - eff_des)
                _append_calc_note(calc_notes_out, 'ds', char_name,
                    f'{char_name} 体液锁定余{turns}刻，重启倍率输入 {eff_des}→{eff_des+delta}，临时差额 +{delta}', 'info')
                eff_des += delta
            bt_active = bool((has_source and has_breakthrough and (cur_des >= bt_floor or new_des >= bt_floor)) or eff_des >= 100)
            is_edge_rel_now = bool(
                prev_climax_held and char_name in prev_climax_held
                and not (climax_held_targets and char_name in climax_held_targets and _event_tag('DS_17') not in tags)
            )
            _coercive_ds_tags = {
                _event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'),
                _event_tag('SHAME_13'), _event_tag('SHAME_14'),
            }
            _is_coercive_ds = bool((set(char_shame_tags) & _coercive_ds_tags) or (_event_tag('DS_10') in tags))
            _raw_ctrl_ds = (control_map or {}).get(char_name) if isinstance(control_map, dict) else None
            _eff_ctrl_ds = (
                (max(-100, int(_raw_ctrl_ds) - 25) if privacy in ('open_public', 'semi_open') else int(_raw_ctrl_ds))
                if _raw_ctrl_ds is not None else 0
            )
            _pre_wet_ds = (
                int(pre_wetness_map[char_name])
                if (isinstance(pre_wetness_map, dict) and char_name in pre_wetness_map and pre_wetness_map[char_name] is not None)
                else None
            )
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
                breakthrough=bt_active,
                wetness=cur_wet_ds,
                pre_wetness=_pre_wet_ds,
                edge_release=is_edge_rel_now,
                heroine_stamina=cur_sta,
                host_endure_level=host_endure_level,
                effective_control=_eff_ctrl_ds,
                privacy=privacy,
                coercive=_is_coercive_ds,
                hormone_phase=('' if is_char_preg_ds else h_hormone_ds),
                keepsake_use=_ks_use_hit,
            )
            has_restraint_ds = bool(
                privacy == 'locked_private' and not _is_coercive_ds
                and any(isinstance(b, dict) and b.get('modifier') == 'restraint' and int(b.get('turns') or 0) > 0 for b in char_buffs)
            )
            if has_restraint_ds:
                org_mult = round(org_mult + 0.06, 4)
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 支配契约丝带私密轻缚：高潮倍率 +0.06', 'positive')
            if has_aphro_potent_ds and not _is_coercive_ds and cur_sta > 15:
                ap_cap = max(org_mult, 1.50)
                next_ap_m = min(ap_cap, round(org_mult + 0.05, 4))
                if next_ap_m > org_mult:
                    org_mult = next_ap_m
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 身理背叛禁露催化：高潮倍率 +0.05', 'positive')
            if has_sensory_lock_ds and not _is_coercive_ds and cur_sta > 15:
                sl_cap = max(org_mult, 1.56 if cur_wet_ds >= 60 else 1.50)
                prev_sl_m = org_mult
                next_sl_m = min(sl_cap, round(org_mult + 0.08, 4))
                if next_sl_m > prev_sl_m:
                    org_mult = next_sl_m
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 深渊鎏金支配神匣锁定：高潮倍率 +{next_sl_m - prev_sl_m:.2f}', 'positive')
            mod_org_add = int(round(raw_org_add * org_mult))
            if org_det.get('dry_core_penalty', 0) < 0:
                _dry_disp_w = cur_wet_ds if _pre_wet_ds is None else _pre_wet_ds
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 尚处干涩未润({_dry_disp_w}%)强推核心：摩擦阻滞，高潮倍率 -0.12（宜先轻挑润泽）', 'warn')
            if org_det.get('luteal_chest_bonus', 0) > 0:
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 黄体敏倦期胸乳胀敏：高潮倍率 +{org_det["luteal_chest_bonus"]:.2f}', 'positive')
            if org_det.get('control_dom_bonus', 0) > 0:
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 你主导节奏支配加成：高潮倍率 +{org_det["control_dom_bonus"]:.2f}', 'positive')
            if bt_active and org_det.get('breakthrough_bonus', 0) > 0:
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 临界破堤涌动：高潮倍率穿透常规顶棚至 ×{org_mult:.2f}', 'positive')
            elif is_edge_rel_now and org_det.get('edge_release_bonus', 0) > 0:
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 寸止溃堤放行：高潮倍率抬升至 ×{org_mult:.2f}', 'positive')
            if char_name in slow_targets and _event_tag('DS_17') not in tags:
                before_slow = mod_org_add
                mod_org_add //= 2
                _append_calc_note(calc_notes_out,'pace',char_name,f'{char_name} 维持节奏，本拍进度 +{before_slow} → +{mod_org_add}，体耗照计')
            new_org += mod_org_add
            fb_note = f"[{org_fallback_src}] " if org_fallback_src else ""
            print(
                f" [生理引擎] {char_name} {fb_note}高潮累积耦合调制：原始+{raw_org_add} × {org_mult:.2f} "
                f"(欲望{eff_des}/堕落{cur_dep}/魅力+{org_det['charm_bonus']:.2f}/开发+{org_det['dev_bonus']:.2f}"
                f"/控场+{org_det['edge_bonus']:.2f}/耐力{org_det['vigor_penalty']:+.2f}/内射+{org_det['creampie_bonus']:.2f}"
                f"/连潮+{org_det['multi_orgasm_bonus']:.2f}/湿润+{org_det['wetness_bonus']:.2f}/羞潮+{org_det['acute_shame_bonus']:.2f}) -> +{mod_org_add}"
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
            if isinstance(held_out, set):
                held_out.add(char_name)
            print(f" [生理引擎] ⚡ {char_name} 正文显式悬于临界未泄，高潮暂锁 {new_org}% 待实际绝顶清算。")
            _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 正文悬于临界未泄：高潮暂锁 {new_org}%', 'info')
        elif held_at_edge and new_org >= 90:
            if isinstance(held_out, set):
                held_out.add(char_name)
        elif _event_tag('DS_17') in tags or (raw_org_add > 0 and new_org >= climax_thr):
            triggered_climax = True
            if isinstance(climax_out, set):
                climax_out.add(char_name)
            auto_hit_climax = (_event_tag('DS_17') not in tags)
            new_org = _event_param('DS_17', 'new_org_02')
            new_des = min(new_des, _event_param('DS_17', 'new_des_03'))
            base_climax_sta = _event_param('DS_17', 'new_sta_04')
            climax_sta_cost = _scale_sta_loss(28 if prev_sorg >= 2 else (22 if prev_sorg >= 1 else base_climax_sta))
            new_sta -= climax_sta_cost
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
            new_des = min(new_des, _event_param('DS_18', 'new_des_02'))
            new_sta -= _event_param('DS_18', 'new_sta_03')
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
                cluster_sta_scale = min(1.6, 1.0 + 0.25 * max(0, int(beat_steps or 1) - 1))
                if cluster_sta_scale > 1.0:
                    intimate_sta_cost = max(intimate_sta_cost, int(round(intimate_sta_cost * cluster_sta_scale)))
                intimate_sta_cost = _scale_sta_loss(intimate_sta_cost)
                if (not is_char_preg_ds) and h_hormone_ds == '卵泡清醒期' and cur_sta >= 60 and intimate_sta_cost > 1:
                    intimate_sta_cost = max(1, intimate_sta_cost - 1)
                    _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 卵泡清醒期体能充沛(≥60)：亲密自然耗体 -1', 'positive')
                new_sta -= intimate_sta_cost
                print(f" [生理引擎] 💦 {char_name} 亲密/肢体互动自然消耗体力 -{intimate_sta_cost} -> {max(0, new_sta)}。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 亲密肢体互动自然耗体 -{intimate_sta_cost}', 'info')
        # 6.6 温养休整期软引导：强推核心重度不锁死，仅令体能额外负荷 -5（非核心部位口/手/胸/足不受影响；持有红参温养时豁免）
        if cur_sta <= 45 and (not is_char_preg_ds) and h_hormone_ds == '温养休整期' and is_heavy_c and ('core' in char_acts):
            if has_active_red_ginseng_buff(char_buffs):
                print(f" [生理引擎] 🌹 {char_name} 持有【红参温养】护体，豁免温养休整期核心重度额外体耗。")
                _append_calc_note(calc_notes_out, 'ds', char_name, f'{char_name} 红参温养护体：豁免温养期重度核心额外耗体', 'positive')
            else:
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

# ── 同意态（settlement_policy v2 · P1）────────────────────────────────────────
# 每个女主每轮只有一个同意态，优先级：无意识 > 胁迫 > 叫停推开 > 口头拒绝 > 明确应允 > 清醒主动 > 含混承受。
# 派生态只写回执，不落盘；词法只认她本人本轮台词，反问、否定、转述、假设一律不算，不确定降为含混承受。
CONSENT_ACTIVE = '清醒主动'
CONSENT_YES = '明确应允'
CONSENT_AMBIGUOUS = '含混承受'
CONSENT_VERBAL_NO = '口头拒绝'
CONSENT_STOP = '叫停推开'
CONSENT_COERCED = '胁迫_重大利害'
CONSENT_UNCONSCIOUS = '无意识_断电'
CONSENT_PERMISSIVE = (CONSENT_ACTIVE, CONSENT_YES, CONSENT_AMBIGUOUS)
CONSENT_VIOLATION = (CONSENT_VERBAL_NO, CONSENT_STOP, CONSENT_COERCED, CONSENT_UNCONSCIOUS)

_CONSENT_HEDGE_RE = re.compile(r'昨天|上次|以前|曾经|当年|那时|当初|听说|据说|告诉|转述|她说|他说|假如|如果|要是|会不会|能不能|可不可以|行不行|好不好|要不要|是不是')
_CONSENT_HARD_NO_RE = re.compile(r'住手|停手|停下|停止|放开我|别碰我?|别过来|到此为止|绝不可能|滚开|滚出去|休想|不准碰|不许碰|我不愿意|讨厌|拒绝')
_CONSENT_COY_MODIFIER_NO_RE = re.compile(
    r'^(?:(?:你|先|可|千万|一定|尽量|求你|拜托|嗯|啊|唔|志北|阿北|小叔|弟弟)[，,\s]*){0,2}'
    r'(?:别|不要|不许|不准)(?:急|慌|闹|闹了|开灯|关灯|这么快|太快|太重|那么重|用力|太用力|咬那里|留印子?|留痕|'
    r'让人听见|被听见|出声|叫出声|看我|盯着看|在这儿|在这里|在门口|在客厅|弄乱|弄坏|弄脏|弄疼)(?:啦|呀|啊|嘛|呢|哦|了)?$'
)
_CONSENT_TOPIC_NO_RE = re.compile(
    r'(?:不能|不要|别|不准|不许|不想|不愿|没法)(?:往外说|说出去|外传|泄露|告诉|提这|提那|开玩笑|乱说|多说|打听|深问|管这|走|出去|离开)'
)
_CONSENT_NO_RE = re.compile(r'(?:不|没|别|勿|莫|休想|不准|不许)(?:要|许|准|可以|能|想|用|碰|动|愿意|喜欢|给)|住手|停手|停下|停止|放开我|别碰|别过来|到此为止|不要了|讨厌|滚开|拒绝|够了')
_CONSENT_YES_RE = re.compile(r'可以|来吧?|继续|要我|我愿意|愿意|随你|听你的|请便|想亲|想摸|想要|进来|上来|再近一点|不要紧|没关系|吻我|亲我|抱我')


def consent_dialogue_signal(messages, target):
    """她本人这一轮的台词是否给出明确许可 / 口头拒绝：'yes' | 'no' | ''（不确定）。"""
    hard_no = False
    soft_no_pos = -1
    yes_pos = -1
    pos = 0
    for msg in messages or ():
        if not isinstance(msg, dict) or msg.get('kind') != 'dialogue' or msg.get('speaker') != target:
            continue
        text = re.sub(r'｛([^｜｝]*)｜[^｝]*｝', r'\1', str(msg.get('text') or ''))
        text = re.sub(r'\[[^\]]{1,48}\]|<[^>]{1,48}>', '', text)
        for m_cl in re.finditer(r'[^，,。；;！!\n？?]+([，,。；;！!\n？?]*)', text):
            pos += 1
            tail = m_cl.group(1) or ''
            clause = m_cl.group(0)[:len(m_cl.group(0)) - len(tail)].strip()
            if not clause or len(clause) > 64 or _CONSENT_HEDGE_RE.search(clause):
                continue
            if _CONSENT_HARD_NO_RE.search(clause):
                hard_no = True
                continue
            if re.search(r'别停|不要停', clause):
                yes_pos = pos
                continue
            if _CONSENT_COY_MODIFIER_NO_RE.search(clause) or _CONSENT_TOPIC_NO_RE.search(clause):
                continue
            if _CONSENT_NO_RE.search(clause):
                soft_no_pos = pos
                continue
            if ('？' in tail or '?' in tail) or clause.endswith(('吗', '么', '呢')):
                continue
            if _CONSENT_YES_RE.search(clause):
                yes_pos = pos
    if hard_no:
        return 'no'
    if soft_no_pos >= 0 and (yes_pos < 0 or soft_no_pos > yes_pos):
        return 'no'
    if yes_pos >= 0:
        return 'yes'
    return ''


_HEAVY_DRUNK_RE = re.compile(
    r'醉倒|烂醉|彻底醉了|不省人事|意识模糊|神志不清|昏睡过去|醉得站不稳|醉得人事不知|酩酊大醉|醉醺醺地瘫'
)
_HEAVY_DRUNK_NEG_RE = re.compile(
    r'没醉|未醉|并未|不曾|并不|假装|装醉|差点|险些|仿佛|好像|似乎|如果|假如|怕.{0,4}醉|别.{0,4}醉'
)
_HEROINE_SEED_CODES = {
    '沈知韫': 'SHEN',
    '苏婉青': 'SU',
    '徐念薇': 'XU',
}


def is_heavy_drunk(
    state_or_intimate,
    name,
    facts=None,
    messages=None,
    *,
    cur_sta=None,
    actor_buffs=None,
    tipsy_turns=None,
    prose_text='',
):
    """Single source of truth distinguishing heavy drunk (consent-blocking blackout) from mild tipsy."""
    if name not in save_store.HEROINES:
        return False
    is_full_state = isinstance(state_or_intimate, dict) and ('intimate' in state_or_intimate or 'panels' in state_or_intimate)
    intl = (state_or_intimate.get('intimate') or {}) if is_full_state else (state_or_intimate if isinstance(state_or_intimate, dict) else {})
    if tipsy_turns is None:
        tp = max(0, int(((intl.get('tipsy_turns') or {}).get(name, 0)) or 0))
    else:
        tp = max(0, int(tipsy_turns or 0))
    if cur_sta is None:
        panels = (state_or_intimate.get('panels') or {}) if is_full_state else {}
        raw_sta = (panels.get(name) or {}).get('体力') if isinstance(panels.get(name), dict) else None
        sta = 100 if raw_sta is None else max(0, min(100, int(raw_sta)))
    else:
        sta = max(0, min(100, int(cur_sta)))
    if actor_buffs is None:
        buffs_all = (((state_or_intimate.get('buffs') or {}).get('actors') or {}) if is_full_state else {})
        h_buffs = buffs_all.get(name) or ()
    else:
        h_buffs = actor_buffs or ()
    has_wine_buff = any(
        isinstance(b, dict) and b.get('modifier') == 'wine' and int(b.get('turns') or 0) > 0
        for b in h_buffs
    )
    if tp >= 3 and has_wine_buff and sta < 35:
        return True
    chunks = []
    if prose_text:
        chunks.append(str(prose_text))
    for msg in (messages or ()):
        if isinstance(msg, dict) and msg.get('kind') in ('narration', 'action'):
            chunks.append(str(msg.get('text') or ''))
    if chunks:
        short_nm = name[1:]
        other_names = [a for a in save_store.ACTORS if a != name and a != '徐志北']
        other_shorts = [a[1:] for a in other_names]
        present_h = [h for h in (intl.get('present_actors') or ()) if h in save_store.HEROINES]
        sole_heroine = (len(present_h) <= 1 and (not present_h or present_h[0] == name))
        for raw_chunk in chunks:
            clean = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"', ' ', raw_chunk)
            for clause in re.split(r'[。；;！!\n]+', clean):
                if not clause.strip() or not _HEAVY_DRUNK_RE.search(clause):
                    continue
                if _HEAVY_DRUNK_NEG_RE.search(clause):
                    continue
                mentions_self = (name in clause) or (short_nm in clause)
                mentions_other = any((o in clause) or (os_ in clause) for o, os_ in zip(other_names, other_shorts))
                if mentions_self or (not mentions_other and sole_heroine and ('她' in clause or tp > 0)):
                    return True
    return False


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
    heavy_drunk=False,
    withdrawal_active=False,
    hormone_phase='',
    has_social_insight=False,
    jealous_rival_in_room=False,
):
    """Dual-Control (SES Approach vs SIS Inhibition) tension synthesis shared by backend settlement and foreground brief."""
    aff = max(0, min(100, int(cur_aff or 0)))
    shame = max(0, min(100, int(cur_shame if cur_shame is not None else 100)))
    des = max(0, min(100, int(cur_des or 0)))
    dep = max(0, min(100, int(cur_dep or 0)))
    pas_lv = max(0, min(4, int(cur_passive or 0)))
    sta = max(0, min(100, int(cur_sta if cur_sta is not None else 100)))
    res = max(0, min(100, int(resentment or 0)))
    ac_sh = max(0, min(100, int(acute_shame or 0)))
    aff_floor = max(20, COY_AFF_FLOORS.get(char_name, 60))

    raw_ctrl = save_store.DEFAULT_HEROINE_CONTROL.get(char_name, -30) if control is None else max(-100, min(100, int(control)))
    pub_pen = 18 if has_social_insight else 25
    eff_ctrl = max(-100, raw_ctrl - pub_pen) if privacy in ('open_public', 'semi_open') else raw_ctrl
    in_tug_of_war = (-20 <= eff_ctrl <= 20)

    res_block = int(_event_param('AFFECTION_12', 'resentment_block_03'))
    ac_inhib = min(15, ac_sh // 5) if (ac_sh >= 30 and shame >= 65) else 0
    ac_approach = min(10, ac_sh // 6) if (ac_sh >= 40 and (dep >= 60 or (shame < 55 and des >= 40))) else 0
    hp_str = str(hormone_phase or '').strip()
    high_wall_tp = bool(shame >= 90 and dep < 10)
    hp_approach = 5 if hp_str == '排卵高欲期' else (3 if hp_str == '黄体敏倦期' else 0)
    hp_inhib = (-4 if hp_str == '排卵高欲期' else (-2 if hp_str == '黄体敏倦期' else 0)) if not high_wall_tp else 0
    adr_approach = 8 if adrenaline_active else 0
    adr_inhib = -4 if (adrenaline_active and not high_wall_tp and privacy in ('thin_wall', 'under_cover', 'semi_open')) else 0
    mild_tipsy_tp = bool(tipsy_active and not heavy_drunk)
    tipsy_inhib = -10 if (mild_tipsy_tp and not high_wall_tp) else 0
    wd_approach = 6 if withdrawal_active else 0
    wd_inhib = -6 if (withdrawal_active and not high_wall_tp) else 0
    languor_inhib = -8 if (16 <= sta < 35 and not high_wall_tp) else 0
    buff_approach = 8 if has_buff else 0
    buff_inhib = -6 if (has_buff and not high_wall_tp) else 0
    pas_approach = (8 if pas_lv >= 4 else (5 if pas_lv == 3 else 0)) if res < res_block else 0
    pas_inhib = (-12 if pas_lv >= 4 else (-8 if pas_lv == 3 else (-4 if pas_lv == 2 else 0))) if not high_wall_tp else 0
    rival_approach = 6 if (jealous_rival_in_room and res < res_block) else 0
    if 0 < res < res_block:
        res_inhib = min(10, (res + 2) // 3)
    elif res >= res_block:
        res_inhib = 10 + min(15, (res - res_block) // 2)
    else:
        res_inhib = 0
    approach = min(
        100,
        max(0, int(round(0.45 * aff + 0.35 * des + 0.20 * dep)) + ac_approach + hp_approach + adr_approach + wd_approach + buff_approach + pas_approach + rival_approach),
    )
    priv_mod = 12 if privacy == 'open_public' else (-8 if privacy == 'locked_private' else 0)
    mask_mod = 22 if (public_mask_active and privacy != 'locked_private') else 0
    inhibition = min(
        100, max(0, shame + priv_mod + mask_mod + ac_inhib + hp_inhib + adr_inhib + tipsy_inhib + wd_inhib + languor_inhib + buff_inhib + pas_inhib + res_inhib),
    )
    tension = min(100, min(approach, inhibition) + (10 if in_tug_of_war else 0))
    resentful_body_betrayal = bool(res_block <= res < 55 and dep >= 45)

    if res >= res_block:
        quadrant = 'resentful'
    elif aff < aff_floor and des < 30 and dep < 10:
        quadrant = 'true_reject'
    elif (approach >= 45 or (aff >= aff_floor and des >= 30)) and inhibition >= 60 and tension >= 38:
        quadrant = 'coy_tension'
    elif (approach >= 40 or (privacy == 'locked_private' and des >= 35)) and inhibition < 60:
        quadrant = 'yielding'
    else:
        quadrant = 'neutral'

    return {
        'approach': approach,
        'inhibition': inhibition,
        'tension': tension,
        'quadrant': quadrant,
        'resentment': res,
        'resentful_body_betrayal': resentful_body_betrayal,
        'aff_floor': aff_floor,
        'public_mask_active': bool(mask_mod),
        'adrenaline_active': bool(adrenaline_active),
        'acute_shame': ac_sh,
        'low_energy': sta < 35,
        'tipsy_active': bool(tipsy_active),
        'heavy_drunk': bool(heavy_drunk),
        'withdrawal_active': bool(withdrawal_active),
        'hormone_phase': str(hormone_phase or ''),
        'control': raw_ctrl,
        'effective_control': eff_ctrl,
        'in_tug_of_war': in_tug_of_war,
        'passive_lv': pas_lv,
        'has_buff': bool(has_buff),
    }


def relation_options(name, profile, *, affection, shame, depravity, passive, energy,
                     privacy, room, mind, mechanics, intimate, location='', clock=None, weekday='',
                     host_energy=100, host_charm=70, host_biz=0, desire=0, orgasm=0,
                     pregnancy_stage='none', hormone_phase='', has_remedy_item=False, has_tonic_item=False,
                     micro_states=None):
    """Finite, editable invitations. No choice or NPC answer is settled here."""
    su = name == '苏婉青'
    aff_cap = (95 if mechanics.get('su_affection_85_unlocked') else 85) if su else 100
    dep_cap = (mechanics.get('depravity_unlocked_caps') or {}).get(name, 30)
    result = dict(aff_cap=aff_cap, dep_cap=dep_cap, ready=False, options=[], hint='', available=name in room)
    if name not in room:
        result['hint'] = '本人不在场，等见面再谈'
        return result
    picks = result['options']
    def offer(key, label, action):
        picks.append(dict(id=key, label=label, snippet=f'（向{name}{action}）'))
    history = mind.get('relations') or {}
    pending = history.get('pending') or {}
    shared = history.get('shared') or {}
    recent = max((x for x in shared if x not in pending and x != '接触'), key=shared.get, default='')
    other_in_room = set(room) - {name, '徐志北'}
    crowd = len(other_in_room) > 0
    ih_ro = intimate.get('inter_heroine') or {}
    complicit_all_room = (
        crowd
        and all(h in save_store.HEROINES and int(ih_ro.get(f'{h}->{name}', 0) or 0) >= 3 for h in other_in_room)
    )
    private = privacy == 'locked_private' and not crowd
    quiet = not private or profile['public_mask_active']
    control = profile['effective_control']
    observed = any(int(ih_ro.get(f'{h}->{name}', 0) or 0) == 2 for h in room if h != name)
    heavy_drunk = bool(profile.get('heavy_drunk'))
    mild_tipsy = bool(profile.get('tipsy_active') and not heavy_drunk)
    # Near the end of a scheduled visit, only the time to make a new appointment is assumed.
    time = str((clock or {}).get('time') or '')
    workday = weekday not in ('周六', '周日')
    ending = (workday and (
        location == '公司' and name == '沈知韫' and '15:50' <= time < '16:00'
        or location == '大学' and name == '徐念薇' and '16:50' <= time < '17:00'
        or location == '工作室' and name == '徐念薇' and '21:50' <= time < '22:00')
        or location == '徐家主宅' and su and (
            weekday in ('周二', '周五') and '20:20' <= time <= '20:30'
            or weekday == '周日' and '14:50' <= time <= '15:00'))
    conflict = bool('空间' in pending or '接触' in pending or '玩家暂停' in pending or profile['resentment'] >= 30)
    _ms_ro_raw = micro_states if isinstance(micro_states, dict) else {}
    _ms_ro = _ms_ro_raw.get(name) if isinstance(_ms_ro_raw.get(name), dict) else _ms_ro_raw
    confusion_debt_ro = bool(_ms_ro.get('confusion_debt')) or (str((mind or {}).get('last_shift_kind') or '') == 'coy_fluster')
    recover_left_ro = max(0, int(((mind or {}).get('recover_left')) or 0))
    res_val_ro = int(profile.get('resentment') or 0)
    resentful_betrayal_ro = bool(
        30 <= res_val_ro < 55 and depravity >= 45
        and not ('空间' in pending or '接触' in pending or '玩家暂停' in pending)
    )
    ac_shame_blocks = (
        profile['acute_shame'] >= 45
        and (depravity < 30 or shame >= 65 or affection < 45)
    )
    restrained = ac_shame_blocks
    if '空间' not in pending and (energy < 35 or heavy_drunk or ending):
        in_languor_ro = (
            16 <= energy < 35
            and not heavy_drunk
            and not ending
            and (
                bool(intimate.get('scene_active'))
                or int(((intimate.get('afterglow_window') or {}).get(name) or {}).get('turns') or 0) > 0
            )
        )
        hint = (
            '酒意过重，先醒酒歇息' if heavy_drunk
            else ('行程将尽，留个时间' if ending
                  else ('情欲软瘫余温中，宜扶腰温存或轻柔照料' if in_languor_ro else '精力有限，减轻负担'))
        )
        if energy < 35:
            offer('rest', '歇一会儿', '提议就地休息，问她需不需要帮忙')
        if in_languor_ro:
            offer('languor_hold', '扶腰轻喘温存', '顺手揽住她发软的腰身贴近耳侧低声安抚，借着余温轻柔摩挲替她顺气')
            if has_tonic_item:
                offer('feed_tonic', '亲手喂饮滋补', '端来温润滋补凝露贴近唇边亲手喂她缓气回神')
        if energy > 0:
            offer('later', '改天再约', '询问改天是否有空，把时间留给她定')
    elif '空间' in pending:
        hint = '已要求独处，留出空间'
        offer('space', '留出空间', '表示今天先不打扰，停下手里的事')
    elif quiet:
        hint = ('同席已有共谋默契，可暗中掩护试探' if complicit_all_room else
                '同席有人曾目击，另找时间单谈' if observed else
                '隔墙可能听到，私事留待独处' if privacy in ('thin_wall', 'under_cover') else '顾及在场人和公开身份')
        if location == '公司' and name == '沈知韫':
            offer('work', '核工作安排', '核对眼前工作的优先顺序')
        if affection >= 60 and '空间' not in pending:
            offer('later', '另约单谈', '询问方便单独说话的时间，不在这里提私事')
        if (profile['public_mask_active'] and privacy in ('open_public', 'semi_open', 'thin_wall')
                and not conflict and not restrained and not heavy_drunk and not ending and energy >= 35 and host_energy > 0):
            offer('public_mask_whisper', '人前暗处低语试探', '趁旁人视线未落在此处，贴近半寸压低嗓音试探她面具下的真实颤动')
        if (complicit_all_room and not conflict and not restrained and not heavy_drunk and not ending and energy >= 35 and host_energy > 0):
            offer('complicit_cover_tease', '借共谋默契暗中试探', '借着同室共谋的默契掩护放慢声线贴近试探，看她眼底压不住的纵容与反差')
        if (profile['adrenaline_active'] and privacy == 'thin_wall' and not (shame >= 90 and depravity < 10)
                and not conflict and not restrained and not heavy_drunk and not ending and energy >= 35 and host_energy > 0):
            offer('adrenaline_push', '趁心跳未平贴近试探', '趁着刚才余波未散、她心跳尚未平复的空当缓步贴近半寸，试探她错位悸动下的防线破绽')
        if ((not crowd) and privacy in ('semi_open', 'thin_wall', 'under_cover')
                and not profile['public_mask_active']
                and not intimate.get('scene_active') and not conflict and not pending
                and not restrained and not heavy_drunk and not ending
                and energy >= 35 and host_energy > 0 and not (shame >= 90 and depravity < 10)):
            _des_ro_pub = int(desire or 0)
            _hdes_ro_pub = int(((intimate.get('host_phys') or {}).get('desire', 0)) or 0)
            if _des_ro_pub >= 25:
                _warm_probe_pub = {
                    '沈知韫': '借着递物或收文件的空隙顺势拉近半寸，目光落在她微红颈侧停顿一拍，试探她端庄外壳下那丝暗涌',
                    '苏婉青': '借她耳尖与颈侧未褪的薄热顺势往身侧挪近半步，温声低问她屋里是不是太闷热了些',
                    '徐念薇': '顺着她微蜷发紧的指尖放慢语速靠前半寸，不动声色试探她强装冷淡还能端住几句',
                }.get(name, '借着此刻气氛里的细微燥热顺势拉近半步轻声试探')
                offer('desire_warm_probe', '借热轻探 · 拉近半步', _warm_probe_pub)
            elif _hdes_ro_pub >= 40:
                offer('host_desire_press', '压欲近逼 · 试探分寸', '压下腹底升腾的燥意从容逼近半步，借近在咫尺的呼吸与停顿试探她此刻会躲还是会软')
        _pub_wet_ro = int((intimate.get('wetness') or {}).get(name, 0) or 0)
        if (_pub_wet_ro >= 75 and not intimate.get('scene_active')
                and privacy in ('open_public', 'semi_open', 'thin_wall', 'under_cover')
                and not conflict and not pending and not restrained and not heavy_drunk and not ending
                and energy >= 35 and host_energy > 0 and not (shame >= 90 and depravity < 10)):
            _pub_wet_act = {
                '沈知韫': '趁旁人视线错开贴近半寸压低嗓音，故意提醒她裙下步态发紧，试探这位端庄沈董藏不住的湿热破绽',
                '苏婉青': '趁着外人没留意凑近她发烫耳侧，轻声逗问大嫂坐姿怎么忽然并得这么紧，看她心虚泛红失措',
                '徐念薇': '不动声色靠前半寸压低语调，直白提醒她耳根烧红、步子发虚，试探她还能端住几分清冷无事',
            }.get(name, '趁旁人视线错开贴近半寸压低嗓音，试探她端庄衣裙下藏不住的湿热破绽')
            offer('public_wet_probe', '暗处贴近 · 试探湿热', _pub_wet_act)
    elif restrained:
        hint = '情绪尚未平复，给她留点时间'
        offer('pause', '放慢一点', '提议缓一缓，让她决定什么时候再说')
    else:
        hint = ('微醺耳热防线见软，可温和贴近试探（破锁仍须清醒）' if mild_tipsy else
                ('私下只余两人，可看她如何先开口试探' if shame >= 65 else '私下气氛已松，可顺势拿捏分寸或步步试探'))
        if pending or conflict:
            hint = '有未了心结，提及旧事她仍可能回避或拒谈'
            for topic in pending or ['之前的事']:
                if topic == '玩家暂停':
                    hint = '此前你已收手暂停接触，日常照常相处，再启需由你发难'
                    if '接触' not in pending:
                        offer('resume', '重新商量牵手', '提议重新牵手')
                    continue
                if topic == '接触':
                    hint = '先前接触已暂歇，当前保持克制分寸，日常往来照常'
                    continue
                offer('repair_' + topic, '商量' + topic, f'顺势重提{topic}的旧账，探探她的口风')
            if resentful_betrayal_ro and private and not restrained and not heavy_drunk and not ending and energy >= 35 and host_energy > 0:
                hint = '心底记仇冷硬，但被驯服的躯体仍藏着失守破绽（可强硬拆穿，也可先停手安抚）'
                _ry_act = {
                    '沈知韫': '不顾她冷脸端出的母威压迫贴近半步，低声拆穿她嘴上拒人却早已被驯熟的灼热反应',
                    '苏婉青': '扣住她想避开的手腕缓缓逼近，压低声线拆穿她一边委屈咬唇、一边却藏不住发软泛潮的反差',
                    '徐念薇': '顶着她清醒冷刺的目光近身压住退路，直白拆穿她冷白躯体比理智更先背叛自己的真实反应',
                }.get(name, '顶着她的冷硬戒备步步紧逼，拆穿她嘴上记仇、躯体却早被驯服发软的屈辱反差')
                offer('resentful_yield_push', '趁怨压迫 · 拆穿嘴硬', _ry_act)
        if affection >= 60:
            offer('time', '反锁留人', '压低声音顺手掩上门，留她多待几分钟看她眼底动静')
        if affection >= 75 and not conflict:
            short_nm = {'沈知韫': '知韫', '苏婉青': '婉青', '徐念薇': '念薇'}.get(name, name)
            offer('private_name', f'耳畔唤「{short_nm}」', f'贴近耳侧压低声线试探直呼一声「{short_nm}」，试探她的伦理防线与纵容度')
        if affection >= 80 and recent:
            offer('discuss', '借旧事逼近', f'提起共同处理过的{recent}，顺势试探她还有哪一步没松口')
            hint += '，她也可能借旧事主动约谈'
        elif affection >= 80 and not conflict and depravity >= 15:
            offer('close_tease', '顺势贴近试探', '仗着独处与她的隐秘在意缓缓贴近半步，看她呼吸与防线的破绽')
        if su and affection >= 85 and mechanics.get('su_affection_85_unlocked') and not conflict:
            offer('su_complicity', '私下共谋 · 探承邺', '扣住她未戴戒的指尖低声商量承邺近况与私下掩护，试探她是否彻底倒向你')
        if affection >= aff_cap and recent:
            offer('recall', '回看' + recent, f'重提上回{recent}的后续，看她眼底动静')
        if recover_left_ro > 0 and res_val_ro < 55 and not ('空间' in pending or '接触' in pending or '玩家暂停' in pending):
            offer('fragile_soothe', '低头轻哄 · 趁脆弱拉近', '察觉她眼底尚留被刺痛后的脆弱与委屈，放软声线轻声哄劝，顺势借温存把距离重新拉近')
        if not conflict:
            if profile['adrenaline_active'] and not (shame >= 90 and depravity < 10):
                offer('adrenaline_push', '趁心跳未平贴近试探', '趁着刚才余波未散、她心跳尚未平复的空当缓步贴近半寸，试探她错位悸动下的防线破绽')
            if mild_tipsy:
                offer('tipsy_tease', '趁微醺耳热低声试探', '趁她酒意微熏、耳根发烫且防线松软的当口压低声线贴近试探，看她醉眼微漾下的纵容')
            if int(((mechanics.get('masturbation_trace') or {}).get(name, 0)) or 0) > 0:
                offer('masturbation_tease', '若无其事点破余韵', '不动声色地放慢语速贴近半步，借着若有似无的暗示试探她藏不住的心虚与余韵')
            _spy_ev_ro = (mechanics.get('spycam_evidence') or {}).get(name) if isinstance(mechanics.get('spycam_evidence'), dict) else None
            if isinstance(_spy_ev_ro, dict) and not _spy_ev_ro.get('used'):
                _spy_is_audio_ro = str(_spy_ev_ro.get('channel') or '') == 'audio'
                _spy_act_ro = (
                    '凑近她耳侧低声播放暗镜录下的私密音频，看她强端着的体面瞬间血色尽褪'
                    if _spy_is_audio_ro
                    else '凑近她耳侧低声亮出暗镜录下的私密画面，看她强端着的体面瞬间血色尽褪'
                )
                offer('spycam_confront', '亮出暗镜留证 · 当面击穿', _spy_act_ro)
            if confusion_debt_ro:
                offer('dissonance_press', '趁心虚步步紧逼', '趁她大脑正忙着替方才的动摇找借口、耳根发烫尚未回神，缓步逼近半寸直接戳破她的嘴硬')
            des_val_ro = int(desire or 0)
            host_des_ro = int(((intimate.get('host_phys') or {}).get('desire', 0)) or 0)
            if des_val_ro >= 60:
                _tease_act = {
                    '沈知韫': '借她气息微乱扣住腕骨逼近半寸，试探她威严外壳下的动情破绽',
                    '苏婉青': '贴近她发烫耳侧低声试探，看她身软耳热后是否愿顺势迎合',
                    '徐念薇': '抬指轻抵她滚烫下颌逼视她眼底，试探她清醒克制还能撑几分',
                }.get(name, '借着她此刻情潮涌动顺势贴近试探')
                offer('desire_tease', '趁热贴近试探', _tease_act)
            elif (not intimate.get('scene_active')) and (not pending) and host_energy > 0 and privacy in ('locked_private', 'thin_wall', 'under_cover', 'semi_open') and not (shame >= 90 and depravity < 10):
                if des_val_ro >= 25:
                    _warm_probe = {
                        '沈知韫': '借着递物或收文件的空隙顺势拉近半寸，目光落在她微红颈侧停顿一拍，试探她端庄外壳下那丝暗涌',
                        '苏婉青': '借她耳尖与颈侧未褪的薄热顺势往身侧挪近半步，温声低问她屋里是不是太闷热了些',
                        '徐念薇': '顺着她微蜷发紧的指尖放慢语速靠前半寸，不动声色试探她强装冷淡还能端住几句',
                    }.get(name, '借着此刻气氛里的细微燥热顺势拉近半步轻声试探')
                    offer('desire_warm_probe', '借热轻探 · 拉近半步', _warm_probe)
                elif host_des_ro >= 40:
                    offer('host_desire_press', '压欲近逼 · 试探分寸', '压下腹底升腾的燥意从容逼近半步，借近在咫尺的呼吸与停顿试探她此刻会躲还是会软')
            if des_val_ro >= 85:
                offer('desire_break', '压迫破堤 · 逼她失守', '趁她情欲逼近临界平台压低声线施压逼近，试探彻底击穿最后一层理智防线')
            if profile['acute_shame'] >= 45:
                _ac_act = {
                    '沈知韫': '借她耳根发烫强端体面的羞窘瞬间压低声线点破反差，看她在体面与背德刺激间失守',
                    '苏婉青': '趁她羞潮涌动面红发软贴近耳侧戳破心虚，看她是否顺势在羞耻快感里迎合',
                    '徐念薇': '趁她冷白颈侧透红却仍强撑清醒时直白点破反差，逼视她眼底压不住的动摇',
                }.get(name, '趁她此刻瞬时羞意涌动低声点破反差，试探她是否越羞越纵容')
                offer('acute_shame_tease', '趁羞意逼近 · 戳破反差', _ac_act)
            if control >= 16:
                offer('lead', '我来安排', '直接提出由我掌控这一拍的节奏，看她如何接招')
            offer('follow', '交还节奏' if control >= 16 else '请她带领' if control <= -16 else '一起商量',
                  '故意放软姿态把这一拍的主导权交回她手里' if abs(control) >= 16 else '试探着一起定下这一拍的先后分寸')
            if dep_cap < 100 and depravity >= dep_cap - 5 and depravity > 0 and not profile['tipsy_active']:
                _nudge_act = {
                    '沈知韫': '停在半步之外反把主动权递到她掌心，低声问她此刻到底想让我退开，还是亲自把我拉近',
                    '苏婉青': '轻轻放开扣着她的手退开半寸，低眸看她耳尖发烫，把下一拍靠近与否的选择留给她自己迈出',
                    '徐念薇': '收住动作抬眼直视她微颤的眸光，沉声把门锁与下一步的决定权交到她自己手里',
                }.get(name, '退开半步把下一步的主动权递回她手里，看她是否愿亲自跨出那一步')
                offer('break_lock_nudge', '递出主动权 · 试探破锁', _nudge_act)
            if dep_cap >= 60:
                _revisit_act = {
                    '沈知韫': '扣门反锁后压低声线试探她那道曾死守的母职禁线，看她冷艳外壳下还留着多少松动余地',
                    '苏婉青': '指尖轻抚过她摘下婚戒后的无名指，低声试探她愿不愿再往背德深处多迈一步',
                    '徐念薇': '趁夜深画室静谧直视她眼底微红的清醒克制，低声追问她先前画下的界限如今还算不算数',
                }.get(name, '压低嗓音试探她先前死守的那条界限如今是否松动')
                offer('revisit', '谈谈界限', _revisit_act)
            if dep_cap >= 90 and '接触' in shared:
                _vary_act = {
                    '沈知韫': '贴近她耳侧低问关上门后今晚要不要换一种更深的掌控节奏，或干脆由她亲自反客为主',
                    '苏婉青': '借着独处微热的气息贴耳低问今晚要不要换个更大胆隐秘的节奏，彻底把外头规矩抛在门外',
                    '徐念薇': '指尖轻擦过她发烫的腕骨低问上回的节奏够不够深，还是想清醒着试试更难抽身的玩法',
                }.get(name, '贴近低问上回的亲密节奏要不要换一种更深的玩法')
                offer('vary', '换个节奏', _vary_act)
            if dep_cap == 100:
                _plan_act = {
                    '沈知韫': '反手落锁隔绝门外体面世界，低声提议今晚不再留退路，彻底按彼此骨子里的独占欲来',
                    '苏婉青': '将手机静音扣在桌角隔绝承邺来电，轻声提议关上门后只听彼此呼吸与私密念头安排这一夜',
                    '徐念薇': '拉严百叶窗并反锁门扉，压低声线提议清醒着与她共定今晚最隐秘的一场深渊沉沦',
                }.get(name, '提议趁独处把门反锁，彻底按彼此心底最隐秘的念头来')
                offer('plan', '共同安排', _plan_act)
            if depravity == 100 and dep_cap == 100:
                offer('custom', '拟常用方案', {'沈知韫':'由她定下私密碰面的时辰，关上门后便只听彼此呼吸与掌控', '徐念薇':'由她偏过视线用指尖轻扣定下轻重，清醒看着彼此沉沦', '苏婉青':'关上门隔绝外界来电与婚约，私下只顺着她的呼吸与颤栗来'}[name])
    slot = (mechanics.get('passive_events') or {}).get(name, {})
    issue = slot.get('misunderstanding')
    plan = slot.get('arrangement')
    host = intimate.get('host_phys') or {}
    clear = private and not quiet and not pending and not conflict and not restrained and not ending and not profile['tipsy_active'] and energy >= 35 and host_energy > 0
    visit = mechanics.get('visits',{}).get(name,{})
    day = (clock or {}).get('day',0)
    mastered = intimate.get('body_dev',{}).get(name,{}).get(save_store.HEROINE_SIGNATURE_ZONES.get(name)) == 100
    if clear and visit and day:
        if name=='徐念薇':
            studio = location=='工作室' or (location=='徐家主宅' and '画室' in intimate.get('sub_location',''))
            if studio and visit.get('hung',{}).get('day')==day-1 and 'verified' not in visit:
                offer('see_again','换个位置复核','提议换个观看位置，听她判断试挂效果')
            if mastered and 'gesture' in visit:
                offer('signal','请她示意','问她今天想松手还是换支点，等她重新示意')
        elif name=='沈知韫':
            if location=='公司' and 'aware' in visit and day>visit['aware']['day']:
                offer('draft','再看草稿','询问上次修改进入决议后，还有哪处需要一起核对')
            elif location!='公司' and visit.get('tired',{}).get('day')==day:
                offer('seat','只腾座位','让出座位，留她自己歇脚')
            elif location!='公司' and mastered and visit.get('closer',{}).get('day')==day:
                offer('pace','再问节奏','确认她现在是否还想靠近、想由谁安排')
        elif name=='苏婉青':
            if visit.get('invite',{}).get('day')==day-1:
                offer('meal','核对饭约','询问今天的两人饭约是否照旧')
            if 'written' in visit and 'seen' in visit:
                offer('receipt','核对小票','问她小票上的三克今天还适不适用')
            if mastered and visit.get('care',{}).get('day')==day and 'own' not in visit:
                offer('angle','问她想怎么靠','询问她是否愿意靠一会儿，让她自己选角度或拒绝')
    skills = set(mechanics.get('host_skills',()))
    case = mechanics.get('host_opportunities',{}).get(name,{})
    if case.get('day') != (clock or {}).get('day',1):
        case = {}
    if (name in intimate.get('present_actors',()) and not pending and not conflict and not restrained
            and not ending and not profile['tipsy_active'] and energy>=35 and host_energy>0):
        offer('ask', '直接问' if host_charm<68 else '听她的想法', '询问她现在想怎么安排，听她的意见')
        if case.get('retry') and not case.get('used') and (host_charm>=75 or 'social_insight' in skills):
            offer('retry','重提一次','询问是否方便接着谈刚才中断的话题')
        if host_charm>=85 and issue and not private:
            offer('later_clarify','另约澄清','询问能否另找时间私下解释刚才的话')
        if host_charm>=95:
            if private or privacy in ('semi_open', 'thin_wall') or time >= '18:00':
                offer('invite','私下留步 · 气场紧逼','借九五魅力压近半步低声邀她避开旁人单独留步，目光锁住她发烫耳根看她敢不敢应下')
            else:
                offer('invite','借口独处 · 暗约私谈','以体面借口低声约她晚些避开旁人单独相处，暗含试探看她是否顺势应允')
        offer('verify','查证原件','询问能否一起核对收据、报价日期和实际经手人')
        if case.get('voucher') or case.get('quote') or case.get('receipt'):
            offer('trace','核对经手人' if not case.get('agent') else '向经手人复核','提议按单据日期找实际经手人复核，保留原件')
        if name=='徐念薇' and location=='工作室':
            offer('check_art','核画稿','询问能否对照画稿外标签和回执，核实表头和日期，必要时我再跑一趟')
        if case.get('label') and case.get('receipt'):
            if bool(case.get('axis')) != bool(case.get('template')):
                reason = '表头轴向不同' if case.get('axis') else '沿用旧模板'
                offer('verified','已核实·'+reason, f'询问如何按已核实的{reason}修订单据')
            elif host_biz>=60:
                offer('conflict','尺寸待核 · 40×60 / 60×40','指出外标签40×60与回执60×40顺序相反，请经手人核实表头和版本')
        if host_biz>=80 and case.get('quote') and case.get('fee'):
            offer('terms','单谈费用','提议把报价中的打样或返程费用拆开谈，先核实谁承担')
        if host_biz>=100 and case.get('plan_a') and case.get('plan_b'):
            offer('compare','对照两套方案','提议与甲乙两案各自的负责人逐项核对费用和交期')
        if 'biz_mastery' in skills and (case.get('quote') or case.get('receipt') or case.get('voucher')):
            offer('preflight','提前核价','提议先向经手人核实二次打样或返程是否收费，能否远程复核')
        if case.get('saved'):
            offer('spare','商量空出的时间','询问省下的时间她想独自休息还是一起坐坐')
        if 'social_insight' in skills:
            offer('coordinate','接手招呼' if crowd else '另约时间','提议由我接手招呼，问她要不要另找时间再谈' if crowd else '询问是否愿意另约时间私下谈')
        if 'stealth_cover' in skills and clear and not case.get('cover'):
            offer('cover','暗线遮掩','不动声色替她遮住衣领破绽，压低声息留意门外视线与脚步动静')
        if 'vitality_pacing' in skills:
            offer('short_rest','商量短休','提议休息三十分钟，问她是否方便')
    if (passive >= 2 or host_charm>=85) and issue and clear and name in intimate.get('present_actors',()):
        topic = issue['topic']
        offer('clarify', '澄清' + topic + '误会', f'解释刚才关于{topic}的误会，请她核对原意')
        picks[-1]['event_id'] = f"{name}/{issue['round']}/{issue['message_index']}"
        hint += '，本人确认澄清后仅恢复本次损失'
    elif passive >= 2 and clear:
        hint += '，暂无可澄清的误会'
    if passive >= 4:
        if clear and host.get('vigor',100) > 0 and (profile['control'] >= 16 or depravity >= 30):
            result['ready'] = True
            offer('lv4', '私下安排 · 我带', '压低声音提议这一拍由我来带节奏，看她敢不敢应下')
            offer('lv4_follow', '私下安排 · 她带', '挑眉退后半步，提议这一拍由她来带节奏主导')
            if plan and plan['practiced'] and (intimate.get('withdrawal_tracker',{}).get(name) or {}).get('source') == 'call':
                lead = '我' if plan['lead']=='host' else '她'
                offer('lv4_resume','接回来电前的配合',f'贴近低声重提刚才被电话打断的私密节奏，仍由{lead}带着继续')
                picks[-1]['event_id'] = f"{name}/{plan['round']}/{plan['message_index']}"
            elif not plan:
                hint += '，接回需约好并实际配合后遇到来电'
            if (intimate.get('scene_active') and name in intimate.get('session_participants',[])
                    and not host.get('refractory') and 55 <= host.get('climax',0) < 80):
                offer('lv4_sync','提议同步','在急促喘息间扣住她，压低声音要她跟着一起同步节奏')
        elif host_energy <= 0 or host.get('vigor',100) <= 0:
            hint += '，你需要休息'
        elif clear:
            hint += '，私下安排需天平达到 +16 或堕落达到 30'
    if private and not conflict and not restrained and not ending and not heavy_drunk and energy >= 35:
        if not crowd and not pending and host_energy > 0:
            if host_charm >= 85:
                offer('charm_tease', '磁吸逼视 · 压迫试探', '贴近她耳侧压低声线，以不容退让的侵略目光锁住她微红耳根与轻颤呼吸，看她还能端住几分矜持')
            if host_charm >= 95:
                offer('charm_command', '深渊魅影 · 令她择姿', '从容托起她微颤的下颌低声慢语，要她自己挑一个更贴近顺从的姿态承接此刻的压迫')
            biz_thr_ro = 45 if bool({'biz_mastery', 'biz_leverage_plus'} & set(skills or ())) else 60
            if host_biz >= biz_thr_ro:
                _biz_tease_copy = {
                    '沈知韫': ('锁门谈条件 · 权柄索赏', '反锁门扉借集团密件与掌局筹码贴近书桌，低声问这位高高在上的沈董打算拿什么私密筹码来换'),
                    '苏婉青': ('暗护退路 · 试探索偿', '轻扣住她微凉指尖，低声点出已替她暗中掐住承邺那头的资金暗流与退路，试探她眼底压不住的依附与纵容'),
                    '徐念薇': ('私场独揽 · 贴近掌局', '缓步逼近画架前，低声说明展事与幕后藏家皆已替她清场兜底，问她此刻退无可退还打算躲到哪里去'),
                }.get(name)
                if _biz_tease_copy:
                    offer('biz_leverage_tease', _biz_tease_copy[0], _biz_tease_copy[1])
            if not intimate.get('scene_active'):
                if hormone_phase == '温养休整期':
                    if has_tonic_item:
                        offer('warm_rest_tonic', '亲手喂饮温养凝露 · 暖腹卸防', '趁她今日身子略显倦软，取过温热红参凝露轻抵唇边细声哄她喝下，借替她暖手揉腹顺势拉近距离')
                    if affection >= 45:
                        offer('warm_rest_noncore', '暖手贴腹 · 迂回侍奉', '察觉她今日不宜蛮横硬推，顺势以温热掌心贴腹轻揉安抚，改用唇舌、指尖或胸足间的温柔挑逗引她卸防')
                elif hormone_phase == '黄体敏倦期' and affection >= 45:
                    offer('luteal_chest_soothe', '贴身安抚 · 揉按胀敏胸乳', '趁她今日情绪细腻、胸口微胀怕碰又渴贴，贴近耳侧轻哄着隔衣试探揉按，看她在羞窘轻颤里逐渐软下来')
        if pregnancy_stage in ('observed', 'confirmed'):
            offer('scare_check', '陪同私密核验', '压低声音揽住她微颤的肩头，提议陪她私下核实身体状况，绝不让外人知情')
            if has_remedy_item:
                offer('scare_remedy_hint', '递上调息秘露 · 善后', '取出随身备好的深渊调息秘露轻递到她唇边，低声承诺替她妥善化解这场风波')
        if (intimate.get('withdrawal_tracker',{}).get(name) or {}).get('turns'):
            offer('check_again','问她还想继续吗','询问刚才的事还想不想继续，等她回答')
        elif intimate.get('scene_active') and name in intimate.get('session_participants',[]):
            if name in (intimate.get('climax_held_targets') or ()):
                offer('edge_release_push', '顺势放行 · 破堤', '不再刻意吊着她，收紧节奏顺势将她彻底推过临界边缘')
            if int(orgasm or 0) >= 75 and int(host.get('climax', 0) or 0) >= 75 and not host.get('refractory'):
                offer('sync_climax_push', '同频冲刺 · 共赴', '扣紧她的腰身贴近喘息，配合彼此濒临失守的频率一起推向顶峰')
            _cur_wet_ic_ro = int((intimate.get('wetness') or {}).get(name, 0) or 0)
            if _cur_wet_ic_ro < 25:
                _moisten_act = {
                    '沈知韫': '不急着贸然硬推深处，放慢手势贴着她冷白后颈、耳侧与敏处耐心细碎揉挑，等这位端庄生母身下先泛起温热潮意',
                    '苏婉青': '压住急切念头改用温热唇指细密摩挲她锁骨、饱满胸乳与腿根边缘，耐着性子先把她哄软润湿',
                    '徐念薇': '收住强硬力道改用指腹轻扣她偏凉细腕与敏感耳垂，慢条斯理挑逗直到瓷白躯壳泛红渗出潮意',
                }.get(name, '不急着硬推深处，先贴合敏感边缘耐性轻挑慢磨，等她身下自然泛出温热湿滑潮意')
                offer('foreplay_moisten', '轻挑润泽 · 慢热前戏', _moisten_act)
            elif _cur_wet_ic_ro >= 80:
                _wet_tease_act = {
                    '沈知韫': '故意放慢动作借着湿透滑腻的腿心轻压拨弄，让清晰的黏腻水声在静谧房里响开，贴耳低声戳破她嘴硬端庄却早已湿透的反差',
                    '苏婉青': '指腹贴着她泛滥湿滑的腿心慢磨搅动带出咕啾水声，贴近发烫耳畔低声逗问她身上怎么湿成这样，看她羞怯哭喘软倒',
                    '徐念薇': '偏要放缓节奏把她腿心泛滥的滚烫湿滑与细密水声晾在清醒目光下，逼视她红透的眼尾戳破瓷白外壳下的彻底失守',
                }.get(name, '故意放慢揉压带出清晰黏腻水声，贴耳低声戳破她嘴硬却早已彻底湿透的羞耻反差')
                offer('wet_sound_tease', '指尖探湿 · 点破水声', _wet_tease_act)
            if hormone_phase == '排卵高欲期':
                offer('fertile_risk_push', '趁排卵期深推', '贴近她滚烫耳侧低语点破此刻正是她最敏感危险的时段，故意试探她敢不敢毫无阻隔地承接到底')
            elif hormone_phase == '温养休整期':
                offer('warm_rest_noncore', '暖手贴腹 · 改走口手胸足侍奉', '顾念她此刻温养微倦，刻意放缓深处冲击，改用唇舌、指尖或胸足间细密温柔的侍奉引她发软承欢')
            elif hormone_phase == '黄体敏倦期':
                offer('luteal_chest_soothe', '专注揉按胀敏胸乳', '顺着她今日格外胀敏脆弱的躯体反应，俯身专注揉按亲吻敏感胸乳，听她在又羞又软的轻颤中逐渐失守')
            offer('maintain','维持并微调','稳住当下贴合的节奏，顺着她的呼吸细微试探')
            offer('shift','换个支点','换个更贴近省力的姿势，试探她防线的松动')
            if abs(control)<16:
                offer('invite_lead','让她带','退后半寸看着她，低声试探她愿不愿意反过来主导')
            picks.append(dict(id='finish',label='主动收尾 · 免费',snippet='（到此为止）'))
        if name=='徐念薇' and location=='工作室' and not intimate.get('scene_active'):
            if '画稿' in shared and '画稿' not in pending:
                offer('support','接过支架，让她带','提议由我接手支架，让她试角度，等她决定是否靠近')
                offer('adjust','维持并微调','提议维持此刻，按她的手势微调支点，随时可以放下画框')
                offer('rest_art','放下画框休息','提议一起放下画框，各自坐下休息')
            else:
                offer('hang','一起看试挂位置','询问是否一起核对画稿和试挂位置，先听她对画面的判断')
    _ag_map_ro = intimate.get('afterglow_window') if isinstance(intimate.get('afterglow_window'), dict) else {}
    _ag_slot_ro = _ag_map_ro.get(name)
    if isinstance(_ag_slot_ro, dict) and _ag_slot_ro.get('turns') and not crowd and not conflict:
        offer('blanket','递毯子','取过手边薄毯轻披到她肩头，看她余韵未散的反应')
    if pending and not private and '空间' not in pending:
        hint += '，未了事项留待私下'
    if location == '公司' and name == '沈知韫':
        hint += '，工作安排仍有效'
    _office_opt_ids = frozenset({
        'verify', 'trace', 'check_art', 'verified', 'conflict', 'terms',
        'compare', 'preflight', 'spare', 'short_rest', 'hang', 'rest_art',
    })
    for _opt_row in picks:
        if isinstance(_opt_row, dict) and 'domain' not in _opt_row:
            _opt_row['domain'] = 'office' if _opt_row.get('id') in _office_opt_ids else 'story'
    result.update(hint=hint, effective_control=control, strained=bool(pending) or conflict or restrained or energy < 35 or heavy_drunk,
                  can_suggest=private and not conflict and not restrained and energy>=35 and not heavy_drunk and not ending)
    return result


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
    sensual_zone_levels=None,
    intimate_active=False,
    host_biz=0,
    actor_buffs_map=None,
    stealth_blindspot_map=None,
    adrenaline_chars=None,
    tipsy_chars=None,
    control_map=None,
    depravity_events=None,
    consensual_out=None,
    initiated=(),
    coy_eligible=None,
    physiology_map=None, care_targets=(),
    calc_notes_out=None,
    settlement_policy=None,
    consent_map=None,
    aff_hist_map=None,
    current_round=None,
    complicit_exempt_chars=None,
    violation_drops_out=None,
):
    """
    语义化规则包：好感度畸变与阻滞计算引擎
    监听 SHAME_EVENTS 中的越界行为，结合当前面板实现自动掉分、高羞耻完好防线修正、同意态矩阵、
    六重安全闸欲拒还迎表里翻正、三级官能Buff与扩香光环缓和、意外撞破自渎把柄折半、
    商业杠杆护盾与苏婉青 85→95 背德天花板解锁。
    注：host_charm/adrenaline_chars/tipsy_chars/control_map 保留为兼容占位形参。
    """
    if not affection_events and not shame_events:
        return {}
    if not os.path.exists(memory_file):
        return {}
        
    with open(memory_file, "r", encoding="utf-8") as f:
        content = f.read()

    stage_root = os.path.dirname(os.path.dirname(os.path.abspath(memory_file)))
    del settlement_policy  # 统一采用现代 v2 结算策略（保留可选形参仅作向后兼容）
    persisted_su_unlocked = False
    if su_85_unlocked is None:
        try:
            policy_state, _, _ = save_store.load_bundle(stage_root)
            persisted_su_unlocked = bool(((policy_state or {}).get("mechanics") or {}).get("su_affection_85_unlocked", False))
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
    
    # 只要在好感字典或羞耻字典里出现的角色，统统拉出来接受结算
    all_chars = set(affection_events.keys() if affection_events else []).union(
                set(shame_events.keys() if shame_events else []))
                
    for char_name in all_chars:
        match_aff = re.search(rf"\[{re.escape(char_name)}\].*?好感\s*(-?\d+)", content)
        match_shame = re.search(rf"\[{re.escape(char_name)}\].*?羞耻\s*(-?\d+)", content)
        match_dep = re.search(rf"\[{re.escape(char_name)}\].*?堕落\s*(-?\d+)", content)
        match_des = re.search(rf"\[{re.escape(char_name)}\].*?欲望\s*(-?\d+)", content)
        match_sta = re.search(rf"\[{re.escape(char_name)}\].*?体力\s*(-?\d+)", content)
        
        if not (match_aff and match_shame):
            continue
            
        cur_aff = int(match_aff.group(1))
        cur_shame = int(match_shame.group(1))
        cur_dep = int(match_dep.group(1)) if match_dep else 0
        cur_des = int(match_des.group(1)) if match_des else 0
        cur_sta = int(match_sta.group(1)) if match_sta else 100
        cur_res = max(0, min(100, int(res_map.get(char_name, 0) or 0)))
        new_aff = cur_aff
        
        a_tags = affection_events.get(char_name, []) if affection_events else []
        s_tags = shame_events.get(char_name, []) if shame_events else []
        d_tags = ds_map.get(char_name, []) if ds_map else []
        if not isinstance(a_tags, list): a_tags = []
        if not isinstance(s_tags, list): s_tags = []
        if not isinstance(d_tags, list): d_tags = []
        char_buffs = parsed_buffs_all.get(char_name) or []
        buff_lv = _sensual_buff_level(
            char_buffs,
            aroma_active=_aroma_level_for(aroma_targets, char_name),
            zone_level=int((sensual_zone_levels or {}).get(char_name) or 0),
        )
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
            - (5 if buff_lv >= 2 else 0),
        )
        is_crowded_public = (privacy == 'open_public') and (len(cast_list) >= 2 or '徐承邺' in cast_list)
        bs_lv = int((stealth_blindspot_map or {}).get(char_name, 0) or 0)
        is_complicit_exempt = bool(complicit_exempt_chars and char_name in complicit_exempt_chars and '徐承邺' not in cast_list)
        public_coy_blocked = False
        if is_crowded_public and not is_complicit_exempt:
            if has_deep_heavy:
                public_coy_blocked = True
            elif has_mid_c and bs_lv < 2:
                public_coy_blocked = True
        elif is_crowded_public and is_complicit_exempt and (has_deep_heavy or has_mid_c):
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 同室共谋默契掩护(Lv.3)：豁免多人公开观望拦截', 'positive')

        # 0.1 六重确定性安全硬闸：评估「欲拒还迎_嘴硬心软」是否真正满足表里翻正资格
        eff_coy_eligible = set(initiated) if coy_eligible is None else set(coy_eligible)
        coy_qualified = False
        coy_pending_warn = None
        if coy_tag in a_tags and char_name in eff_coy_eligible:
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

        # A proposal changes who can offer a plan. It never waives a boundary.
        intact_defense = cur_shame >= 90 and cur_dep < 10

        # 0.5 确定性「合意沉沦」免罚闭环：消除“彻底配合不装矜持反而失去欲拒还迎免罚通道”的倒挂
        consensual_qualified = False
        consensual_pleasure_bonus = False
        if char_name in initiated and (not coy_qualified) and has_any_c_shame and (not intact_defense):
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
        _consent_info = (consent_map or {}).get(char_name) if isinstance(consent_map, dict) else None
        consent_label = (str(_consent_info.get('state') or '') if isinstance(_consent_info, dict)
                         else (str(_consent_info) if isinstance(_consent_info, str) else ''))
        if consent_label not in CONSENT_PERMISSIVE + CONSENT_VIOLATION:
            consent_label = ''
        _hist = [e for e in ((aff_hist_map or {}).get(char_name) or []) if isinstance(e, dict)] if isinstance(aff_hist_map, dict) else []
        _cur_round = int(current_round or 0)
        _consent_permissive_skip = False
        # 0.6 v2 · §5.4.4 堕落线替代路径（P1 追加）：低好感也能成立「合意沉沦」
        if consent_label and (not coy_qualified) and (not consensual_qualified):
            _c_now = (_event_tag('SHAME_01') in s_tags or _event_tag('SHAME_02') in s_tags
                      or _event_tag('SHAME_03') in s_tags or _event_tag('SHAME_04') in s_tags)
            _neg_now = bool(set(a_tags) & {_event_tag('AFFECTION_01'), _event_tag('AFFECTION_02')})
            if _c_now and not _neg_now and consent_label in (CONSENT_ACTIVE, CONSENT_YES) \
                    and cur_dep >= 20 and cur_des >= 20:
                consensual_qualified = True
                consensual_pleasure_bonus = True
                if isinstance(consensual_out, set):
                    consensual_out.add(char_name)
                _append_calc_note(calc_notes_out, 'affection', char_name,
                                  f'{char_name} 合意沉沦·堕落线(路径C)：同意态「{consent_label}」+堕落{cur_dep}≥20+欲望{cur_des}≥20 → 免越界并触发欢愉依恋 +1', 'positive')
            elif _c_now and not _neg_now and consent_label == CONSENT_AMBIGUOUS and cur_dep >= 30 and cur_des >= 30:
                consensual_qualified = True
                if isinstance(consensual_out, set):
                    consensual_out.add(char_name)
                _append_calc_note(calc_notes_out, 'affection', char_name,
                                  f'{char_name} 合意沉沦·半沉沦(路径D)：含混承受+堕落{cur_dep}≥30+欲望{cur_des}≥30 → 不扣好感、不给正向', 'info')
        if (not coy_qualified) and (not consensual_qualified):
            c_lvl = 0
            if _event_tag('SHAME_04') in s_tags:
                c_lvl = 4
            elif _event_tag('SHAME_03') in s_tags:
                c_lvl = 3
            elif _event_tag('SHAME_02') in s_tags:
                c_lvl = 2
            elif _event_tag('SHAME_01') in s_tags:
                c_lvl = 1
            if c_lvl:
                hit_c_tier = f'SHAME_{c_lvl:02d}'
            _v2_consent = bool(consent_label) and c_lvl > 0
            # 高墙未破（羞耻≥90 且 堕落<10）且好感未达门槛时，「含混承受」不享受无条件零扣分，防震惊僵住穿透初期防线
            _early_ambiguous_blocked = (
                consent_label == CONSENT_AMBIGUOUS
                and intact_defense
                and cur_aff < aff_floor
            )
            if _v2_consent and consent_label in CONSENT_PERMISSIVE and not _early_ambiguous_blocked:
                # 同意态 ∈ {清醒主动, 明确应允} 或已破高墙的 {含混承受}：C烈度 不再自动等于越界
                _consent_permissive_skip = True
                _append_calc_note(calc_notes_out, 'affection', char_name,
                                  f'{char_name} 同意态「{consent_label}」：本轮 C烈度 不按越界扣好感，只走羞耻/欲望/堕落', 'info')
            elif _v2_consent and consent_label in CONSENT_VIOLATION:
                if cur_aff <= _event_param('SHAME_04', 'cur_aff_03') or consent_label in (CONSENT_COERCED, CONSENT_UNCONSCIOUS):
                    _matrix = {
                        CONSENT_VERBAL_NO: (1, 3, 4, 6),
                        CONSENT_STOP: (1, 3, 4, 6),
                        CONSENT_COERCED: (4, 6, 6, 8),
                        CONSENT_UNCONSCIOUS: (4, 6, 8, 8),
                    }[consent_label]
                else:
                    # 高好感 (>60) 下的显式口头拒绝/叫停绝不因低羞耻归零，按高好感违背档 (1, 2, 4, 6) 扣分
                    _matrix = (1, 2, 4, 6)
                _lvl = c_lvl
                if _lvl == 4 and _cur_round and any(
                        _event_tag('SHAME_04') in (e.get('tags') or []) and (_cur_round - 2 < int(e.get('round') or 0) <= _cur_round)
                        for e in _hist):
                    _lvl = 3
                    _append_calc_note(calc_notes_out, 'affection', char_name,
                                      f'{char_name} C烈度_重度 2 回合冷却：本轮按深度档结算', 'info')
                violation_drop -= _matrix[_lvl - 1]
            elif c_lvl:
                if _early_ambiguous_blocked:
                    _append_calc_note(calc_notes_out, 'affection', char_name,
                                      f'{char_name} 处于初期高墙期（羞耻{cur_shame}≥90/堕落{cur_dep}<10/好感{cur_aff}<{aff_floor}），未得应允的含混沉默按防线越界结算', 'info')
                if _event_tag('SHAME_04') in s_tags:
                    hit_c_tier = 'SHAME_04'
                    if cur_aff > _event_param('SHAME_04', 'cur_aff_03'):
                        violation_drop -= (_event_param('SHAME_04', 'violation_drop_05') if (cur_shame < _event_param('SHAME_04', 'cur_shame_04') and not intact_defense) else _event_param('SHAME_04', 'violation_drop_06'))
                    elif cur_aff >= _event_param('SHAME_04', 'cur_aff_07'): violation_drop -= _event_param('SHAME_04', 'violation_drop_08')
                    else: violation_drop -= _event_param('SHAME_04', 'v2_violation_drop')
                elif _event_tag('SHAME_03') in s_tags:
                    hit_c_tier = 'SHAME_03'
                    if cur_aff > _event_param('SHAME_03', 'cur_aff_03'):
                        violation_drop -= (_event_param('SHAME_03', 'violation_drop_05') if (cur_shame < _event_param('SHAME_03', 'cur_shame_04') and not intact_defense) else _event_param('SHAME_03', 'violation_drop_06'))
                    elif cur_aff >= _event_param('SHAME_03', 'cur_aff_07'): violation_drop -= _event_param('SHAME_03', 'violation_drop_08')
                    else: violation_drop -= _event_param('SHAME_03', 'v2_violation_drop')
                elif _event_tag('SHAME_02') in s_tags:
                    hit_c_tier = 'SHAME_02'
                    if cur_aff > _event_param('SHAME_02', 'cur_aff_03'):
                        violation_drop -= (_event_param('SHAME_02', 'violation_drop_05') if (cur_shame < _event_param('SHAME_02', 'cur_shame_04') and not intact_defense) else _event_param('SHAME_02', 'violation_drop_06'))
                    elif cur_aff >= _event_param('SHAME_02', 'cur_aff_07'): violation_drop -= _event_param('SHAME_02', 'violation_drop_08')
                    else: violation_drop -= _event_param('SHAME_02', 'v2_violation_drop')
                elif _event_tag('SHAME_01') in s_tags:
                    hit_c_tier = 'SHAME_01'
                    if cur_aff > _event_param('SHAME_01', 'cur_aff_02'):
                        violation_drop -= (_event_param('SHAME_01', 'violation_drop_04') if (cur_shame < _event_param('SHAME_01', 'cur_shame_03') and not intact_defense) else _event_param('SHAME_01', 'violation_drop_05'))
                    elif cur_aff >= _event_param('SHAME_01', 'cur_aff_06'): violation_drop -= _event_param('SHAME_01', 'violation_drop_07')
                    else: violation_drop -= _event_param('SHAME_01', 'v2_violation_drop')

        raw_violation_drop = violation_drop
        if (not coy_qualified) and (not _consent_permissive_skip) and violation_drop == _event_param('SHAME_04', 'violation_drop_10') and bool(hit_c_tier):
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 越界基准扣分已为 0（原「合理化闭环」，非独立免罚通路）：本轮不扣好感', 'info')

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

        # 多重减免硬护栏：轻度越界(SHAME_01)经道具/魅力/杠杆准备后允许真正免罚归 0；中/深/重度保留 75% 减免上限且保底至少 -1
        if raw_violation_drop < 0 and hit_c_tier != 'SHAME_01':
            min_penalty = -max(1, int(round(abs(raw_violation_drop) * 0.25)))
            if violation_drop > min_penalty:
                print(f" [好感引擎] 🛡️ {char_name} 触发【减免上限护栏(75%/保底-1)】：{violation_drop} -> {min_penalty}（原始 {raw_violation_drop}）")
                _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 越界减免护栏(最高减75%/保底-1)：收束为 {min_penalty}', 'info')
                violation_drop = min_penalty

        # 合并「越界自动扣分 + 阻止侵犯_成功/强逼胁迫」防同回合双重叠扣
        aff01_tag = _event_tag('AFFECTION_01')
        aff02_tag = _event_tag('AFFECTION_02')
        aff01_base = _event_param('AFFECTION_01', 'v2_new_aff')
        _br = int(_consent_info.get('blocked_rank') or 0) if isinstance(_consent_info, dict) else 0
        if 1 <= _br <= 4:
            # P1：按被拦下的最强企图 rank 分级 1 / 3 / 4 / 6
            aff01_base = (1, 3, 4, 6)[_br - 1]
        aff02_base = _event_param('AFFECTION_02', 'v2_new_aff')
        explicit_neg_merged = False
        _aff02_cool = bool(
            _cur_round and aff02_tag in a_tags
            and any((_cur_round - 3 < int(e.get('round') or 0) <= _cur_round) and aff02_tag in (e.get('tags') or []) for e in _hist)
        )
        if aff02_tag in a_tags:
            if _aff02_cool:
                aff02_drop = -aff01_base
                _append_calc_note(calc_notes_out, 'affection', char_name,
                                  f'{char_name} 强逼胁迫 3 回合冷却：本轮降为「阻止侵犯_成功」档 {aff02_drop}', 'info')
            else:
                aff02_drop = -aff02_base
                # 催情催化 L2/L3、商业杠杆或私密把柄允许缓和强压好感损耗（保底 -2），防止高价道具被合并覆写归零
                if buff_lv >= 3:
                    mit_a2 = -max(2, int(round(abs(aff02_drop) * 0.50)))
                    if mit_a2 > aff02_drop:
                        _append_calc_note(calc_notes_out, 'affection', char_name,
                                          f'{char_name} 官能L3强效催化：缓和强压好感损耗({aff02_drop}→{mit_a2})', 'positive')
                        aff02_drop = mit_a2
                elif buff_lv == 2:
                    mit_a2 = -max(2, int(round(abs(aff02_drop) * 0.625)))
                    if mit_a2 > aff02_drop:
                        _append_calc_note(calc_notes_out, 'affection', char_name,
                                          f'{char_name} 官能L2催化：缓和强压好感损耗({aff02_drop}→{mit_a2})', 'positive')
                        aff02_drop = mit_a2
                if (business_leverage or _event_tag('SHAME_20') in s_tags) and aff02_drop < -2:
                    mit_a2_ext = -max(2, int(abs(aff02_drop) / 2))
                    if mit_a2_ext > aff02_drop:
                        if business_leverage and leverage_meta is not None and not leverage_meta.get('applied'):
                            leverage_meta['applied'] = True
                            leverage_meta.setdefault('targets', []).append({
                                'target': char_name,
                                'before_drop': aff02_drop,
                                'after_drop': mit_a2_ext,
                            })
                        _append_calc_note(calc_notes_out, 'affection', char_name,
                                          f'{char_name} 把柄/杠杆压制：进一步缓和强压好感损耗({aff02_drop}→{mit_a2_ext})', 'positive')
                        aff02_drop = mit_a2_ext
            violation_drop = min(violation_drop, aff02_drop)
            explicit_neg_merged = True
        elif aff01_tag in a_tags:
            aff01_drop = -aff01_base
            if violation_drop < 0:
                merged_drop = min(violation_drop, aff01_drop)
                print(f" [好感引擎] ⚖️ {char_name} 越界({violation_drop})与阻止侵犯({aff01_drop})合并防重扣 -> {merged_drop}")
                violation_drop = merged_drop
            else:
                violation_drop = aff01_drop
            explicit_neg_merged = True

        # v2 单轮好感损失上限：超出部分直接截断，不再另换算成芥蒂（事件自带 res_gain 已记账）。
        if violation_drop < 0:
            _coercive_like = (aff02_tag in a_tags) or consent_label in (CONSENT_COERCED, CONSENT_UNCONSCIOUS)
            loss_cap = -(_event_param('AFFECTION_02', 'v2_turn_loss_cap') if _coercive_like else _event_param('AFFECTION_01', 'v2_turn_loss_cap'))
            if violation_drop < loss_cap:
                _append_calc_note(calc_notes_out, 'affection', char_name,
                                  f'{char_name} 单轮好感损失上限 {abs(loss_cap)} 触发：{violation_drop} → {loss_cap}', 'info')
                violation_drop = loss_cap

        # P1：3 回合窗口 ≤10（同一女主，含本轮；借 aff_hist 记账，补上界防旧档高回合锁死）
        if violation_drop < 0 and _hist and _cur_round:
            _used = sum(min(0, int(e.get('delta') or 0)) for e in _hist if (_cur_round - 3 < int(e.get('round') or 0) <= _cur_round))
            _allow = max(0, 10 + _used)
            if violation_drop < -_allow:
                _prev_lost = -_used if _used < 0 else 0
                _append_calc_note(calc_notes_out, 'affection', char_name,
                                  f'{char_name} 3 回合窗口上限 10 触发（前两轮已损 {_prev_lost}）：{violation_drop} → -{_allow}', 'info')
                violation_drop = -_allow

        if violation_drop < 0:
            rule_bits = []
            if consent_label:
                rule_bits.append(f'同意态「{consent_label}」')
            c_tag_name = {'SHAME_01': _event_tag('SHAME_01'), 'SHAME_02': _event_tag('SHAME_02'),
                          'SHAME_03': _event_tag('SHAME_03'), 'SHAME_04': _event_tag('SHAME_04')}.get(hit_c_tier, '')
            if aff02_tag in a_tags:
                rule_bits.append(f'强逼胁迫「{aff02_tag}」')
            elif aff01_tag in a_tags:
                rule_bits.append(f'边界叫停「{aff01_tag}」')
            if hit_c_tier and (aff01_tag in a_tags or aff02_tag in a_tags):
                rule_bits.append(f'与「{c_tag_name}」越界合并取 min')
            elif hit_c_tier:
                rule_bits.append(f'「{c_tag_name}」越界')
            _append_calc_note(calc_notes_out, 'affection', char_name,
                              f'{char_name} 好感 {violation_drop:+d}：' + '；'.join(rule_bits), 'warn')

        new_aff += violation_drop
        
        # 2. 手动标签与派生标签结算
        positive_gain = 0
        for tag in a_tags:
            if tag == aff01_tag:
                if not explicit_neg_merged:
                    new_aff -= aff01_base
            elif tag == aff02_tag:
                if not explicit_neg_merged:
                    new_aff -= aff02_base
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
                aff06_cut = _event_param('AFFECTION_06', 'cur_aff_01')
                g = (_event_param('AFFECTION_06', 'new_aff_02') if cur_aff < aff06_cut else _event_param('AFFECTION_06', 'new_aff_03'))
                new_aff += g; positive_gain += g
                if g == 0:
                    _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 好感已达高段({cur_aff}≥{aff06_cut})，社交微幅回馈不再加分', 'info')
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
            elif tag == _event_tag('AFFECTION_13'):
                g = _event_param('AFFECTION_13', 'new_aff_01')
                new_aff += g; positive_gain += g
        if consensual_pleasure_bonus:
            new_aff += 1
            positive_gain += 1
        phys_aff_ent = (physiology_map or {}).get(char_name) if isinstance(physiology_map, dict) else None
        h_hormone_aff = str((phys_aff_ent or {}).get('hormone_phase') or '') if isinstance(phys_aff_ent, dict) else ''
        is_preg_aff = bool(re.search(rf"\[{re.escape(char_name)}\].*?怀孕\s*True", content))
        if char_name in care_targets and (not is_preg_aff) and h_hormone_aff == '温养休整期' and positive_gain > 0 and violation_drop == 0 and not (set(s_tags) & {_event_tag('SHAME_01'), _event_tag('SHAME_02'), _event_tag('SHAME_03'), _event_tag('SHAME_04')}):
            new_aff += 1
            print(f" [好感引擎] 🫖 {char_name} 处于【温养休整期】获温热照料，好感额外 +1。")
            _append_calc_note(calc_notes_out, 'affection', char_name, f'{char_name} 温养休整期获温和体贴：好感额外 +1', 'positive')
            
        # 3. 专属阻力锁：苏婉青的背德天花板（触发 AFFECTION_08/09 即永久持久化解锁至 95）
        cap = 100
        if char_name == "苏婉青":
            cap = 85
            triggered_unlock = (_event_tag('AFFECTION_08') in a_tags or _event_tag('AFFECTION_09') in a_tags)
            if triggered_unlock or persisted_su_unlocked:
                cap = _event_param('AFFECTION_08', 'cap_02')
                if triggered_unlock:
                    persisted_su_unlocked = True
                    if unlock_out is not None:
                        unlock_out['su_affection_85_unlocked'] = True
                    else:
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
            
        if violation_drop < 0 and isinstance(violation_drops_out, dict):
            violation_drops_out[char_name] = int(violation_drop)
        new_aff = min(100, max(0, new_aff))
        
        if new_aff != cur_aff:
            computed_changes[char_name] = new_aff
            print(f" [好感引擎] {char_name} 自动演算：好感 {cur_aff} -> {new_aff}")
            
    return computed_changes


def pregnancy_roll(seed, who, turn, seq):
    # The same staged action may be rebuilt from the pre-commit snapshot.
    return random.Random(f'{seed}/{who}/{turn}/{seq}').randint(1, 100)


_INTERNAL_RELEASE_EXCLUDE_RE = re.compile(
    r'外射|口爆|'
    r'(?:射进|射入|射在|射满|灌进|灌入|灌满|倾泻进|倾泻入|注入|涌入)[^\n，,。！？]{0,12}'
    r'(?:口|嘴|喉|唇|套|避孕套|体外|外面|脸|腿|腹|胸|乳|臀|背|手|袜|裙|脚|足)'
)
_INTERNAL_RELEASE_HIT_RE = re.compile(
    r'内射|中出|'
    r'(?:射进|射入|射在|射满|灌进|灌入|灌满|倾泻进|倾泻入|注入|涌入)[^\n，,。！？；;]{0,18}(?:子宫|花心|花穴|花径|小穴|穴口|穴内|穴里|穴心|宫口|嫩逼|骚逼|蜜穴|肉穴|淫穴|骚穴)|'
    r'(?:精液|浓精|白浊|精关|浊液|浊流|精水|肉棒|龟头|鸡巴|柱身|最后一滴)[^\n。！？]{0,24}(?:射进|射入|射在|射满|灌进|灌入|灌满|倾泻进|倾泻入|注入|涌入)[^\n，,。！？；;]{0,18}(?:体内|深处|里面|里头|泥泞)|'
    r'(?:射进|射入|射在|射满)[^\n，,。！？；;]{0,10}(?:她|沈知韫|知韫|苏婉青|婉青|徐念薇|念薇|女人|母亲|妈|大嫂|嫂子|二姐)[^\n，,。！？；;]{0,8}(?:体内|深处|里面|里头)'
)


def internal_release(row):
    ev = row['evidence']
    return (release_fact(row) and row.get('stim') == 'core'
            and not _INTERNAL_RELEASE_EXCLUDE_RE.search(ev)
            and bool(_INTERNAL_RELEASE_HIT_RE.search(ev)))


def prose_has_internal_release(messages, target, *, facts=None, quote='', active_cast=None):
    """Sentence-level fallback corroboration for genuine internal release in visible prose (strips dialogue/quotes/subtext, enforces negation/external/oral exclusion and multi-heroine owner tracking)."""
    if target not in save_store.HEROINES:
        return False
    if any(r.get('kind') == 'touch' and r.get('heroine') == target and internal_release(r) for r in (facts or ())):
        return True
    cast_h = [h for h in (active_cast or save_store.HEROINES) if h in save_store.HEROINES]
    multi_h = len(cast_h) >= 2
    other_heroines = [h for h in save_store.HEROINES if h != target]
    t_short = target[1:]

    def _strip_quotes(raw_txt):
        s0 = re.sub(r'｛([^｜｝]*)｜[^｝]*｝', r'\1', str(raw_txt or ''))
        return re.sub(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"', ' ', s0)

    def _sent_mentions_heroines(sent_txt):
        found = []
        for h in save_store.HEROINES:
            if h in sent_txt or h[1:] in sent_txt:
                found.append(h)
        return found

    candidates = []
    prior_owner = ''
    for m in (messages or ()):
        if not isinstance(m, dict) or m.get('kind') not in ('narration', 'action'):
            continue
        spk = str(m.get('speaker') or '')
        if spk in save_store.HEROINES:
            prior_owner = spk
        cleaned = _strip_quotes(m.get('text') or '')
        for sent in re.split(r'[。！？\n]+', cleaned):
            s = sent.strip()
            if not s:
                continue
            mentioned = _sent_mentions_heroines(s)
            if len(mentioned) == 1:
                prior_owner = mentioned[0]
            candidates.append((s, spk, mentioned, prior_owner))
    if quote and not messages:
        q_clean = _strip_quotes(quote)
        for sent in re.split(r'[。！？\n]+', q_clean):
            s = sent.strip()
            if s:
                mentioned = _sent_mentions_heroines(s)
                candidates.append((s, '', mentioned, mentioned[0] if len(mentioned) == 1 else ''))

    for s, spk, mentioned, owner_ctx in candidates:
        if not _INTERNAL_RELEASE_HIT_RE.search(s):
            continue
        if _INTERNAL_RELEASE_EXCLUDE_RE.search(s):
            continue
        s_clean = _PEAK_HARMLESS_MOD_RE.sub('', s)
        if _HOST_RELEASE_NEG_RE.search(s_clean) or _HOST_RELEASE_NON_MALE_RE.search(s_clean):
            continue
        if re.search(r'如果|假如|假设|要是|回忆|昨天|上次|当年|梦里|想象|打算|准备|计划|想要|想射|说要|[？?]', s_clean):
            continue
        has_target_explicit = (target in s or t_short in s or spk == target)
        has_other_explicit = any((oh in s or oh[1:] in s) for oh in other_heroines)
        if has_other_explicit and not has_target_explicit:
            continue
        if multi_h and not has_target_explicit and owner_ctx != target:
            continue
        return True
    return False


_COCOON_BUFF_RE = re.compile(r'无形薄茧|薄茧|生机.*截留|避孕')


def has_active_cocoon_buff(state, heroine=None):
    """Check whether host or heroine holds an active cocoon/contraceptive buff (supports both save_state and ir.view())."""
    if not isinstance(state, dict):
        return False
    buffs_box = state.get('buffs') if isinstance(state.get('buffs'), dict) else {}
    cands = []
    if isinstance(buffs_box.get('host'), list):
        cands.extend(buffs_box['host'])
    if isinstance(state.get('host_buffs'), list):
        cands.extend(state['host_buffs'])
    if heroine and heroine in save_store.HEROINES:
        actors_map = buffs_box.get('actors') if isinstance(buffs_box.get('actors'), dict) else None
        if actors_map is not None:
            cands.extend(actors_map.get(heroine) or [])
        elif isinstance(buffs_box.get(heroine), list):
            cands.extend(buffs_box[heroine])
    for b in cands:
        if not isinstance(b, dict) or int(b.get('turns') or 0) <= 0:
            continue
        if b.get('modifier') == 'invisible_cocoon':
            return True
        blob = f"{b.get('name') or ''} {b.get('effect') or ''}"
        if _COCOON_BUFF_RE.search(blob):
            return True
    return False


_RED_GINSENG_BUFF_RE = re.compile(r'红参温养|红参|温养凝露|玫瑰红参')


def has_active_red_ginseng_buff(state_or_buffs, heroine=None):
    """Check whether heroine holds an active red-ginseng warm-care medical buff (SHOP-042 or L2/L3 warm medical)."""
    cands = []
    if isinstance(state_or_buffs, list):
        cands.extend(state_or_buffs)
    elif isinstance(state_or_buffs, dict):
        buffs_box = state_or_buffs.get('buffs') if isinstance(state_or_buffs.get('buffs'), dict) else {}
        if heroine and heroine in save_store.HEROINES:
            actors_map = buffs_box.get('actors') if isinstance(buffs_box.get('actors'), dict) else None
            if actors_map is not None:
                cands.extend(actors_map.get(heroine) or [])
            elif isinstance(buffs_box.get(heroine), list):
                cands.extend(buffs_box[heroine])
    for b in cands:
        if not isinstance(b, dict) or int(b.get('turns') or 0) <= 0:
            continue
        if b.get('source_item_id') == 'SHOP-042':
            return True
        dom = str(b.get('domain') or '')
        tier = str(b.get('tier') or '').upper()
        blob = f"{b.get('name') or ''} {b.get('effect') or ''}"
        if dom == 'medical' and (_RED_GINSENG_BUFF_RE.search(blob) or (tier in ('L2', 'L3') and '温养' in blob)):
            return True
    return False


def release_measures(facts, *, state=None, messages=None, active_cast=None):
    # One physical event can produce several region facts and both first/regular tags.
    result, seen = {}, set()
    for r in facts:
        if r['kind'] != 'touch' or not internal_release(r):
            continue
        h = r['heroine']
        key = (h, r['message_index'], r['offset'])
        if key in seen:
            continue
        seen.add(key)
        text = r['evidence']
        prose_protected = bool(re.search('戴着套|戴好(?:了)?避孕套|全程戴套|已采取避孕措施|避孕措施生效|薄茧生效|生机已截留', text)
                               and not re.search('破裂|破了|失效|脱落|摘下|取下', text))
        buff_protected = has_active_cocoon_buff(state, h) if state is not None else False
        result.setdefault(h, []).append(bool(prose_protected or buff_protected))
    if messages:
        cast_cands = [h for h in (active_cast or save_store.HEROINES) if h in save_store.HEROINES and h not in result]
        vis_all = '\n'.join(str(m.get('text') or '') for m in messages if isinstance(m, dict) and m.get('kind') in ('narration', 'action'))
        prose_prot_all = bool(
            re.search('戴着套|戴好(?:了)?避孕套|全程戴套|已采取避孕措施|避孕措施生效|薄茧生效|生机已截留', vis_all)
            and not re.search('破裂|破了|失效|脱落|摘下|取下', vis_all)
        )
        for h in cast_cands:
            if prose_has_internal_release(messages, h, facts=facts, active_cast=active_cast):
                buff_protected = has_active_cocoon_buff(state, h) if state is not None else False
                result.setdefault(h, []).append(bool(prose_prot_all or buff_protected))
    return result


def process_pregnancy_rng(shame_events, memory_file=None, *, current_day=None, state=None,
                          event_round=1, measures=None, latent_map=None, latent_out=None, **unused):
    """Record each accepted release once. No roll, hit or due date enters a public result."""
    if state is None:
        state = save_store.default_state()
        state['mechanics']['pregnancy_latent_until'].update(latent_map or {})
        if memory_file and os.path.exists(memory_file):
            with open(memory_file, encoding='utf-8') as src:
                text = src.read()
            for h in save_store.HEROINES:
                state['panels'][h]['怀孕'] = bool(re.search(rf'\[{h}\].*?怀孕\s+True', text))
    mech = state['mechanics']
    day = max(1, int(current_day or 1))
    tag_set = {_event_tag('SHAME_06'), _event_tag('SHAME_07')}
    for who, tags in (shame_events or {}).items():
        if who not in save_store.HEROINES or not tag_set.intersection(tags or ()):
            continue
        rows = mech['physiology_history'][who]
        panel = state['panels'][who]
        chance = {'安全期': 3, '常规期': 10, '危险期': 20}[determine_cycle_phase(who, day)]
        for seq, protected in enumerate(([False] if measures is None else measures.get(who, ()))):
            if any(r['round']==event_round and r['seq']==seq and r['kind']=='event' for r in rows):
                continue
            panel['内射'] += 1
            roll = 0
            if not (protected or panel['怀孕'] or mech['pregnancy_latent_until'][who]):
                roll = pregnancy_roll(mech['physiology_seed'], who, event_round, seq)
                if roll <= chance:
                    mech['pregnancy_latent_until'][who] = day + 2
                    if latent_out is not None:
                        latent_out[who] = day + 2
            rows.append(dict(kind='event', day=day, round=event_round, seq=seq,
                             protected=bool(protected), count=panel['内射'], chance=chance, roll=roll))
    return {}


def resolve_pregnancy_scare(state, who, day, turn, *, source='remedy_item', calc_notes_out=None):
    """Atomically resolve an active pregnancy scare or early pregnancy, restoring cycle/stamina and granting accomplice payoff."""
    if not isinstance(state, dict) or who not in save_store.HEROINES:
        return False
    mech = state.setdefault('mechanics', save_store.default_mechanics())
    rows = mech.setdefault('physiology_history', {h: [] for h in save_store.HEROINES}).setdefault(who, [])
    panel = (state.get('panels') or {}).get(who)
    if not isinstance(panel, dict):
        return False
    latent_map = mech.setdefault('pregnancy_latent_until', {h: 0 for h in save_store.HEROINES})
    active_scare = bool(
        panel.get('怀孕')
        or int(latent_map.get(who) or 0) > 0
        or save_store.physiology_status(state, who, who) in ('observed', 'confirmed')
        or save_store.physiology_status(state, who, '徐志北') in ('observed', 'confirmed')
    )
    if not active_scare:
        return False
    turn_i = max(1, int(turn or 1))
    day_i = max(1, int(day or 1))
    if any(r.get('round') == turn_i and r.get('kind') == 'resolve' for r in rows):
        return False
    next_seq = max((int(r.get('seq') or 0) for r in rows if r.get('round') == turn_i), default=-1) + 1
    rows.append(dict(kind='resolve', day=day_i, round=turn_i, seq=next_seq))
    panel['怀孕'] = False
    latent_map[who] = 0
    intl_r = state.setdefault('intimate', save_store.default_intimate())
    ctrl_map = intl_r.setdefault('control', dict(save_store.DEFAULT_HEROINE_CONTROL))
    ctrl_gain = 8 if who == '沈知韫' else 6
    old_ctrl = int(ctrl_map.get(who, save_store.DEFAULT_HEROINE_CONTROL.get(who, -30)) or 0)
    ctrl_map[who] = max(-100, min(100, old_ctrl + ctrl_gain))
    dep_caps = mech.get('depravity_unlocked_caps') or {}
    saved_cap = int(dep_caps.get(who, 30) or 30)
    cur_dep = int(panel.get('堕落') or 0)
    new_dep = min(100, min(saved_cap, cur_dep + 6)) if cur_dep <= saved_cap else cur_dep
    dep_gain = max(0, new_dep - cur_dep)
    if dep_gain > 0:
        panel['堕落'] = new_dep
        shame_cap = max(0, 100 - int(new_dep * 0.6))
        if int(panel.get('羞耻') or 0) > shame_cap:
            panel['羞耻'] = shame_cap
    src_label = '深渊调息秘露' if source == 'remedy_item' else '私密善后'
    dep_txt = f'、堕落+{dep_gain}' if dep_gain > 0 else '（堕落已达当前阶梯上限）'
    _append_calc_note(
        calc_notes_out, 'physiology', who,
        f'{who} 经{src_label}完成险孕善后：周期与体力上限恢复，险孕共犯主导+{ctrl_gain}{dep_txt}',
        'milestone',
    )
    return True


_PHYS_NEG_RE = re.compile(
    r'未曾|并未|没有|没去|没做|没看|没告诉|没说|没来得及|不是|不会|不敢|不能|不要|拒绝|别|'
    r'还要|准备|计划|打算|差点|险些|如果|假如|假设|倘若|或许|可能|以为|以为自己|以为她|'
    r'想|要是|听说|回忆|曾经|上次|闺蜜|别人|梦里|担心|害怕|会不会|是不是|有没有|明天|改天|[?？]'
)
_PHYS_DELAY_RE = re.compile(r'(?:生理期|月经|经期|例假|大姨妈)(?:[^，,。；！\n]{0,6})?(?:推迟|延迟|晚了|没来|异常)')
_PHYS_TEST_RE = re.compile(r'(?:做了|完成了?|进行了|接受了|验了|测了)[^，,。；！\n]{0,6}(?:验孕|早孕检查|妊娠检测|验孕检测|验孕检查|孕检|试纸)')
_PHYS_LEARN_RE = re.compile(
    r'(?:读完了?|看过了?|看完了?|看了|看了一眼|拿到并看了|拿到[^，,。；！\n]{0,6}看|看到了?|盯着|得知了?|确认了?)[^，,。；！\n]{0,12}(?:验孕|妊娠|早孕)(?:报告|结果|单|试纸)'
    r'|(?:验孕|妊娠|早孕)(?:报告|结果|单|试纸)[^。；！\n]{0,16}(?:看了|看了一眼|读了|读完|确认|显示|写着|赫然|两道杠|阳性|怀孕)'
)
_PHYS_PROSE_RESOLVE_RE = re.compile(
    r'(?:服下了?|喝下了?|饮下了?|用完了?|用过了?)[^，,。；！\n]{0,10}(?:深渊调息|调息秘露|善后药|秘露)'
    r'|(?:私诊|私下)[^，,。；！\n]{0,10}(?:调息善后|处理妥当|妥善化解|解除危象|善后处理|化解了险孕)'
    r'|(?:复查|复检|检查)确认(?:只是虚惊一场|并未受孕|已无大碍|险孕已解)'
)
_PHYS_VIEWER_ALIASES = {
    '沈知韫': ('沈知韫', '知韫'),
    '苏婉青': ('苏婉青', '婉青'),
    '徐念薇': ('徐念薇', '念薇'),
    '徐志北': ('徐志北', '志北', '你'),
    '徐承邺': ('徐承邺', '承邺'),
}


def advance_physiology(state, day, turn, messages=(), present=(), *, calc_notes_out=None):
    """Only a completed action in narrated order may change an observer's knowledge."""
    mech = state['mechanics']
    present = set(present or ()) | {'徐志北'}
    for who, rows in mech['physiology_history'].items():
        active_rows = save_store._active_physiology_rows(rows)
        due = mech['pregnancy_latent_until'][who]
        ready = bool(due and day >= due)
        if ready and not any(r['kind']=='ready' for r in active_rows):
            rows.append(dict(kind='ready', day=due, round=turn, seq=0))
            active_rows = save_store._active_physiology_rows(rows)
        if who not in present:
            continue
        seq = 0
        who_pat = '(?:' + '|'.join(re.escape(a) for a in _PHYS_VIEWER_ALIASES.get(who, (who,))) + ')'
        for msg in messages:
            mkind = msg.get('kind')
            if mkind not in ('action', 'narration', 'dialogue'):
                continue
            speaker = str(msg.get('speaker') or '').strip()
            raw_text = str(msg.get('text') or '')
            if mkind == 'dialogue':
                if speaker != who:
                    continue
                for clause in re.split(r'[。；！\n]', raw_text):
                    seq += 1
                    clause = clause.strip()
                    if not clause or _NOT_FACT.search(clause) or _PHYS_NEG_RE.search(clause):
                        continue
                    # 1. Dialogue observe (self-report of delayed period)
                    if _PHYS_DELAY_RE.search(clause) and not re.search(r'(?:她|沈知韫|苏婉青|徐念薇)(?:的)?(?:生理期|月经|经期)', clause):
                        targets_obs = [who]
                        if '徐志北' in present and (
                            len(present & set(save_store.HEROINES)) == 1
                            or re.search(r'你|志北', clause)
                        ):
                            targets_obs.append('徐志北')
                        for v_obs in targets_obs:
                            if save_store.physiology_status(state, who, v_obs) in ('observed', 'confirmed'):
                                continue
                            if any(r['round']==turn and r['seq']==seq and r['kind']=='observe' and r.get('viewer')==v_obs for r in active_rows):
                                continue
                            rows.append(dict(kind='observe', day=day, round=turn, seq=seq, viewer=v_obs))
                            active_rows = save_store._active_physiology_rows(rows)
                    # 2. Dialogue tell (requires self-confirmed first)
                    if (save_store.physiology_status(state, who, who) == 'confirmed'
                            and re.search(r'(?:我|自己)(?:已经|已|真的|确实)?(?:确诊)?(?:怀孕|有孕|有了)', clause)):
                        listeners = []
                        for name in save_store.PHYS_VIEWERS:
                            if name == who or name not in present:
                                continue
                            if any(al in clause for al in _PHYS_VIEWER_ALIASES.get(name, (name,))):
                                listeners.append(name)
                        if not listeners and present <= {who, '徐志北'}:
                            listeners = ['徐志北']
                        for v_tell in listeners:
                            if save_store.physiology_status(state, who, v_tell) == 'confirmed':
                                continue
                            if any(r['round']==turn and r['seq']==seq and r['kind']=='tell' and r.get('viewer')==v_tell for r in active_rows):
                                continue
                            rows.append(dict(kind='tell', day=day, round=turn, seq=seq, viewer=v_tell))
                            active_rows = save_store._active_physiology_rows(rows)
                            if v_tell == '徐志北':
                                state['panels'][who]['怀孕'] = True
                                mech['pregnancy_latent_until'][who] = 0
                continue

            # Narration / action messages
            # Preserve quoted pregnancy disclosure only when preceded by an explicit tell verb from `who`.
            text_no_quotes = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"', '', raw_text)
            for raw_clause in re.split(r'[。；！\n]', raw_text):
                seq += 1
                clause_stripped = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"', '', raw_clause).strip()
                clause_full = raw_clause.strip()
                if not clause_stripped:
                    continue
                if _NOT_FACT.search(clause_stripped) or _PHYS_NEG_RE.search(clause_stripped):
                    continue
                clause = clause_stripped
                if mkind == 'action' and speaker == who:
                    clause = re.sub('^我', who, clause)
                    if not any(n in clause[:3] for n in save_store.PHYS_VIEWERS):
                        clause = who + clause
                kind, viewer = '', ''
                # 1. Observe (natural Chinese clause with optional adverbs/punctuation)
                for name in save_store.PHYS_VIEWERS:
                    if name not in present:
                        continue
                    name_pat = '(?:' + '|'.join(re.escape(a) for a in _PHYS_VIEWER_ALIASES.get(name, (name,))) + ')'
                    subj_target = r'(?:自己|她)?' if name == who else who_pat
                    if re.search(
                        name_pat + r'[^。；！\n]{0,18}(?:注意到|发现|察觉到|留意到|意识到|算着|数着)[^。；！\n]{0,10}'
                        + subj_target + r'[^。；！\n]{0,8}' + _PHYS_DELAY_RE.pattern,
                        clause,
                    ):
                        kind, viewer = 'observe', name
                        break
                # 2. Tell (natural Chinese clause, including "告诉你" or quoted "我怀孕了")
                if not kind and save_store.physiology_status(state, who, who) == 'confirmed':
                    for name in save_store.PHYS_VIEWERS:
                        if name == who or name not in present:
                            continue
                        name_pat = '(?:' + '|'.join(re.escape(a) for a in _PHYS_VIEWER_ALIASES.get(name, (name,))) + ')'
                        tell_pat = (
                            who_pat + r'[^。；！\n]{0,16}(?:亲口|低声|颤声|轻声|哭着|红着眼)?(?:告诉|告知|坦白|说出|透露)了?'
                            + r'(?:向|对|给)?' + name_pat
                            + r'[^。；！\n]{0,12}(?:自己|她|我)?(?:已经|已|真的|确实)?(?:确诊)?(?:怀孕|有孕|有了)'
                        )
                        if (re.search(tell_pat, clause)
                                or (not _PHYS_NEG_RE.search(clause_full) and re.search(tell_pat, clause_full))):
                            kind, viewer = 'tell', name
                            break
                # 3. Test / early & Learn
                if not kind and re.search(who_pat + r'[^。；！\n]{0,18}' + _PHYS_TEST_RE.pattern, clause):
                    kind = 'test' if ready else 'early'
                elif (not kind and any(r['kind']=='test' for r in active_rows)
                        and re.search(who_pat + r'[^。；！\n]{0,18}' + _PHYS_LEARN_RE.pattern, clause)):
                    kind, viewer = 'learn', who
                # 4. Private prose resolve (backup when player resolves scare purely via narrative)
                if (not kind and present <= {who, '徐志北'}
                        and _PHYS_PROSE_RESOLVE_RE.search(clause)
                        and (re.search(who_pat, clause) or len(present & set(save_store.HEROINES)) == 1)):
                    if resolve_pregnancy_scare(state, who, day, turn, source='prose_resolve', calc_notes_out=calc_notes_out):
                        active_rows = save_store._active_physiology_rows(rows)
                    continue
                if viewer and save_store.physiology_status(state, who, viewer) == 'confirmed':
                    continue
                if not kind or any(r['round']==turn and r['seq']==seq and r['kind']==kind for r in active_rows):
                    continue
                entry = dict(kind=kind, day=day, round=turn, seq=seq)
                if viewer:
                    entry['viewer'] = viewer
                rows.append(entry)
                active_rows = save_store._active_physiology_rows(rows)
                if kind=='tell' and viewer=='徐志北':
                    # The legacy panel is the protagonist's public perspective only.
                    state['panels'][who]['怀孕'] = True
                    mech['pregnancy_latent_until'][who] = 0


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
        "defected_mult": 1.0,   # 揭露后本人明确决定掩护才降敏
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
    """A disclosed role or high affection cannot establish a change of allegiance."""
    return save_store.su_cover_confirmed(intel_state)

# ============ 任务系统（AI生成属性型任务 · 后端判定 · 串行单任务） ============
TASK_WHITELIST = {
    "系统宿主": ["积分", "经验值", "商业嗅觉", "体力"],
    "沈知韫": ["好感", "堕落", "羞耻"],
    "徐念薇": ["好感", "堕落", "羞耻"],
    "苏婉青": ["好感", "堕落", "羞耻"],
}  # 允许宿主成长与女主好感/堕落/羞耻破防双轨委托（严守当前阶梯上限与反向羞耻步进）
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
    clear_room_active=False,
    stealth_blindspot_map=None,
    mental_focus_buff=False,
    heroine_affs=None,
    resentment_map=None,
    su_85_unlocked=False,
    calc_notes_out=None,
    trace_bonus_applied_out=None,
):
    """按语义标签、人物敏感度、感知渠道门禁与商战反制结算警惕/发现程度；目击(发现>=3)后警惕下限锁定、降警惕标签无效。"""
    xcy_abroad = vig.get("位置", "外地") in ("", "外地") and ("徐承邺" not in (active_cast or ()))
    su_defected = _is_su_defected(intel_state=intel_state, su_stats=su_stats)
    ev_map = event_evidences if isinstance(event_evidences, dict) else {}
    traces_map = traces if isinstance(traces, dict) else {}
    aff_map_vig = heroine_affs if isinstance(heroine_affs, dict) else {}
    res_map_vig = resentment_map if isinstance(resentment_map, dict) else {}
    cast_set_vig = set(active_cast or ())
    cover_bonus_used = set()
    counter_intel = int(host_biz or 0) >= 80
    h_skills_vig = set(host_skills or ())
    _ = heroine_passives  # 保留兼容形参：非目击警惕折扣专属 stealth_cover 与隐匿 Buff，不由被动 Lv.4 免费赠送
    sb_host_lv = max(0, min(2, int(stealth_cover_buff or 0)))
    sb_actor_map = stealth_blindspot_map if isinstance(stealth_blindspot_map, dict) else {}
    mental_vig_mult = 0.85 if mental_focus_buff else 1.0
    clear_room_mult = 0.70 if clear_room_active else 1.0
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
        base_reduce_budget = 15
        t_sb_lv = max(sb_host_lv, max(0, min(2, int(sb_actor_map.get(target, 0) or 0))))
        t_sb_mult = 0.50 if t_sb_lv >= 2 else (0.75 if t_sb_lv == 1 else 1.0)
        stealth_total_mult = max(0.30, (0.75 if 'stealth_cover' in h_skills_vig else 1.0) * t_sb_mult * mental_vig_mult * clear_room_mult)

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
                locked = t["发现"] >= 3
                turn_pos_gain += add
                pos_reason_fallback = "亲眼目击异常"
            elif tag == _event_tag('VIGILANCE_02'):
                t["发现"] = max(t["发现"], _event_param('VIGILANCE_02', 't_01'))
                locked = t["发现"] >= 3
                pos_reason_fallback = pos_reason_fallback or "掌握实锤物证"
            elif tag == _event_tag('VIGILANCE_03'):
                base = _event_param('VIGILANCE_03', 't_01')
                add = max(1, int(round(base * mult * stealth_total_mult)))
                if t_sb_lv > 0:
                    _append_calc_note(calc_notes_out, 'stealth', target, f'{target} 隐匿法则(L{t_sb_lv})遮掩：异常行迹警惕增幅压制', 'positive')
                if clear_room_active:
                    _append_calc_note(calc_notes_out, 'stealth', target, f'{target} 黑卡清场掩护：异常行迹警惕增幅 ×0.7', 'positive')
                if mental_focus_buff:
                    _append_calc_note(calc_notes_out, 'mental', target, f'{target} 心智稳场生效：异常行迹警惕增幅压制', 'positive')
                visible_traces_t = [
                    tr for tr in (traces_map.get(target) if isinstance(traces_map.get(target), list) else [])
                    if isinstance(tr, dict) and tr.get('visible', True) is not False and tr.get('kind')!='湿润水痕'
                ]
                if visible_traces_t:
                    add += VIGILANCE_TRACE_BONUS
                    if isinstance(trace_bonus_applied_out, set):
                        trace_bonus_applied_out.add(target)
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
                if t_sb_lv > 0:
                    _append_calc_note(calc_notes_out, 'stealth', target, f'{target} 隐匿法则(L{t_sb_lv})遮掩：眼线汇报警惕增幅压制', 'positive')
                if clear_room_active:
                    _append_calc_note(calc_notes_out, 'stealth', target, f'{target} 黑卡清场掩护：眼线汇报警惕增幅 ×0.7', 'positive')
                if mental_focus_buff:
                    _append_calc_note(calc_notes_out, 'mental', target, f'{target} 心智稳场生效：眼线汇报警惕增幅压制', 'positive')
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
                if not locked and base_reduce_budget > 0:
                    drop = min(base_reduce_budget, int(_event_param('VIGILANCE_05', 't_01')))
                    t["警惕"] -= drop
                    base_reduce_budget -= drop
            elif tag == _event_tag('VIGILANCE_06'):
                if not locked and base_reduce_budget > 0:
                    drop = min(base_reduce_budget, int(_event_param('VIGILANCE_06', 't_01')))
                    t["警惕"] -= drop
                    base_reduce_budget -= drop
            elif tag == _event_tag('VIGILANCE_07'):
                if not locked and base_reduce_budget > 0:
                    drop = min(base_reduce_budget, int(_event_param('VIGILANCE_07', 't_01')))
                    t["警惕"] -= drop
                    base_reduce_budget -= drop
            elif tag in (_event_tag('VIGILANCE_08'), _event_tag('VIGILANCE_09')):
                if not locked and base_reduce_budget > 0:
                    drop = min(base_reduce_budget, int(_event_param('VIGILANCE_08', 't_01')))
                    t["警惕"] -= drop
                    base_reduce_budget -= drop
            elif tag == _event_tag('VIGILANCE_10'):
                pass  # 时间衰减由后端每回合统一执行

            # 高好感默契掩护放大：仅在正文明确触发降警惕/圆场/转移注意标签且未锁定目击时，放大实际掩护效果（每目标每轮至多1次）
            if (not locked and target not in cover_bonus_used
                    and tag in (_event_tag('VIGILANCE_05'), _event_tag('VIGILANCE_06'),
                                _event_tag('VIGILANCE_07'), _event_tag('VIGILANCE_08'), _event_tag('VIGILANCE_09'))):
                helper = None
                if target in save_store.HEROINES and (not cast_set_vig or target in cast_set_vig):
                    if int(aff_map_vig.get(target, 0) or 0) >= 75 and int(res_map_vig.get(target, 0) or 0) < 30:
                        helper = target
                elif target == '徐志北' and cast_set_vig:
                    cands = [
                        h for h in save_store.HEROINES
                        if h in cast_set_vig and int(aff_map_vig.get(h, 0) or 0) >= 75 and int(res_map_vig.get(h, 0) or 0) < 30
                    ]
                    if cands:
                        helper = max(cands, key=lambda h: (1 if (h == '苏婉青' and su_defected and su_85_unlocked) else 0, int(aff_map_vig.get(h, 0) or 0)))
                if helper:
                    extra_drop = 5 if (helper == '苏婉青' and su_defected and su_85_unlocked) else 3
                    t["警惕"] -= extra_drop
                    cover_bonus_used.add(target)
                    tag_lbl = '深渊反水共谋掩护' if extra_drop == 5 else '高好感默契掩护'
                    print(f" 🕶️ [监视矩阵] {helper} 触发【{tag_lbl}】：{target} 警惕额外 -{extra_drop}。")
                    _append_calc_note(calc_notes_out, 'vigilance', target, f'{helper} {tag_lbl}：{target} 警惕额外 -{extra_drop}', 'positive')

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
    depravity_events=None,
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
    clear_room_active=False,
    stealth_blindspot_map=None,
    mental_focus_buff=False,
    heroine_affs=None,
    resentment_map=None,
    su_85_unlocked=False,
    wager_verdicts=None,
    vigilance_state=None,
    trace_bonus_applied_out=None,
    calc_notes_out=None,
    room_actors=None,
    intimate_locked=False,
    deferred_return_out=None,
):
    """
    徐承邺监视矩阵全自动结算：
    权威 JSON 优先读源 / 感知渠道门禁 / 分人物敏感度与伦理盲区 / 隐匿心智与商战杠杆反制 /
    天平高警戒周旋回写 / 死亡查岗抗拒&沉沦对称回落 / 30% 养弟连带 / 分人物时间衰减 /
    五阶分人物回返掷骰 / 发现几率。
    """
    if not os.path.exists(memory_file):
        return {}
    with open(memory_file, "r", encoding="utf-8") as f:
        content = f.read()
    vig = None
    if isinstance(vigilance_state, dict) and isinstance(vigilance_state.get("目标"), dict):
        vig = copy.deepcopy(vigilance_state)
    if not vig:
        vig = _parse_vigilance_block(content)
    if not vig:
        stage_root = os.path.dirname(os.path.dirname(os.path.abspath(memory_file)))
        if os.path.isfile(os.path.join(stage_root, save_store.SAVE_STATE_PATH)):
            try:
                st_v, _, _ = save_store.load_bundle(stage_root)
                if isinstance(st_v.get('vigilance'), dict) and isinstance(st_v['vigilance'].get('目标'), dict):
                    vig = copy.deepcopy(st_v['vigilance'])
            except Exception:
                vig = None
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
        clear_room_active=clear_room_active,
        stealth_blindspot_map=stealth_blindspot_map,
        mental_focus_buff=mental_focus_buff,
        heroine_affs=heroine_affs,
        resentment_map=resentment_map,
        su_85_unlocked=su_85_unlocked,
        calc_notes_out=calc_notes_out,
        trace_bonus_applied_out=trace_bonus_applied_out,
    )

    # 死亡查岗衔接：抗拒期(SHAME_08) -10、沉沦期(DEPRAVITY_02) -8（未目击锁定且同目标不叠扣）
    checkin_recoil_done = set()
    for target, tags in (shame_events or {}).items():
        if target in vig["目标"] and isinstance(tags, list) and _event_tag('SHAME_08') in tags:
            if vig["目标"][target]["发现"] < _event_param('SHAME_08', 'vig_target_02'):
                vig["目标"][target]["警惕"] = max(_event_param('SHAME_08', 'vig_target_03'), vig["目标"][target]["警惕"] - _event_param('SHAME_08', 'vig_target_04'))
                checkin_recoil_done.add(target)
    for target, tags in (depravity_events or {}).items():
        if target in vig["目标"] and target not in checkin_recoil_done and isinstance(tags, list) and _event_tag('DEPRAVITY_02') in tags:
            if vig["目标"][target]["发现"] < 3:
                before_d2 = vig["目标"][target]["警惕"]
                vig["目标"][target]["警惕"] = max(0, before_d2 - 8)
                if vig["目标"][target]["警惕"] < before_d2:
                    _append_calc_note(calc_notes_out, 'vigilance', target, f'{target} 沉沦期查岗惊险蒙混：警惕 -{before_d2 - vig["目标"][target]["警惕"]}', 'positive')

    # 天平前置押注 vigilance_evade 裁决回写（大胜 -8；反噬仅在同场/同栋或有现实渠道时 +6，严守感知铁律）
    wv_list_vig = []
    if isinstance(wager_verdicts, dict):
        wv_list_vig = [wager_verdicts]
    elif isinstance(wager_verdicts, (list, tuple)):
        wv_list_vig = [w for w in wager_verdicts if isinstance(w, dict)]
    if wv_list_vig:
        xcy_abroad_wv = vig.get("位置", "外地") in ("", "外地") and ("徐承邺" not in (active_cast or ()))
        ev_blob_wv = " ".join(str(v) for v in (event_evidences or {}).values()) if isinstance(event_evidences, dict) else ""
        has_chan_wv = (not xcy_abroad_wv) or _has_external_vigilance_channel(ev_blob_wv or scene_prose, scene_prose, scene_privacy)
        for wv in wv_list_vig:
            if str(wv.get('primary') or '').strip() != 'vigilance_evade':
                continue
            w_out = str(wv.get('outcome') or '').strip()
            w_tgt = str(wv.get('target') or '').strip()
            if w_tgt not in vig["目标"]:
                w_tgt = max(vig["目标"].keys(), key=lambda n: int(vig["目标"][n].get("警惕", 0) or 0))
            wt = vig["目标"][w_tgt]
            if w_out == 'crit_success' and wt["发现"] < 3 and wt["警惕"] > 0:
                before_wv = wt["警惕"]
                wt["警惕"] = max(0, before_wv - 8)
                _append_calc_note(calc_notes_out, 'vigilance', w_tgt, f'{w_tgt} 天平高警戒周旋大胜：警惕 -{before_wv - wt["警惕"]}', 'positive')
            elif w_out == 'rebound' and has_chan_wv:
                before_wv = wt["警惕"]
                wt["警惕"] = min(100, before_wv + 6)
                if wt["发现"] == 0 and wt["警惕"] >= 20:
                    wt["发现"] = 1
                if not wt.get("动因"):
                    wt["动因"] = "查岗周旋露怯"
                _append_calc_note(calc_notes_out, 'vigilance', w_tgt, f'{w_tgt} 天平高警戒周旋反噬露怯：警惕 +{wt["警惕"] - before_wv}', 'warn')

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

    # 五阶分人物回返掷骰：仅在真正同室对峙时锁定在场位置（隔壁反锁不永久冻死）；反锁私密亲密中命中早归则延后至门外预告不硬瞬移
    target_probs = {name: _vigilance_return_prob(name, t["警惕"]) for name, t in vig["目标"].items()}
    prob = max(target_probs.values(), default=0.0)
    confront_pool = room_actors if room_actors is not None else active_cast
    on_stage_confronting = bool(confront_pool and '徐承邺' in confront_pool and vig.get("位置") not in ("", "外地"))
    if roll_home and not on_stage_confronting:
        if prob > 0.0 and random.random() < prob:
            su_prob = target_probs.get("苏婉青", 0.0)
            su_vig = vig["目标"].get("苏婉青", {}).get("警惕", 0)
            home_prio = max(
                ((target_probs.get(n, 0.0), vig["目标"][n]["警惕"]) for n in at_home if n in vig["目标"]),
                default=(0.0, 0),
            )
            if "苏婉青" in at_apt and su_prob > 0.0 and (su_prob, su_vig) >= home_prio:
                dest_xcy = "市中心顶层公寓"
            else:
                dest_xcy = "徐家主宅"
            if intimate_locked and vig.get("位置") in ("", "外地") and isinstance(deferred_return_out, dict):
                deferred_return_out.update({'who': '徐承邺', 'dest': dest_xcy, 'reason': '提前结束行程折返'})
            else:
                vig["位置"] = dest_xcy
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


def reconcile_post_intimate_vigilance(
    state,
    intimate_meta,
    events,
    *,
    location='',
    privacy='open_public',
    present_actors=None,
    already_trace_bonus_targets=None,
    stealth_flags=None,
    mental_focus_buff=False,
    clear_room_active=False,
    host_skills=None,
    calc_notes_out=None,
):
    """Post-intimate reconciliation: same-turn trace bonus parity, same-building noise_risk, fluid_lock & high-risk device exposure."""
    if not isinstance(state, dict) or not isinstance(state.get('vigilance'), dict):
        return False
    vig = state['vigilance']
    targets_map = vig.get('目标') if isinstance(vig.get('目标'), dict) else {}
    if not targets_map:
        return False
    intl = state.get('intimate') if isinstance(state.get('intimate'), dict) else {}
    traces_now = intl.get('traces') if isinstance(intl.get('traces'), dict) else {}
    vig_ev = (events or {}).get('vigilance_events') if isinstance(events, dict) else {}
    v03_tag = _event_tag('VIGILANCE_03')
    done_tr = set(already_trace_bonus_targets or ())
    changed = False

    # 1. 同拍新留痕补齐：当轮合法触发异常行迹且因时序差尚未计入留痕加分时，若本拍新添可见留痕则补足 +3
    for tgt, ttags in (vig_ev or {}).items():
        if tgt not in targets_map or tgt in done_tr or not isinstance(ttags, list) or v03_tag not in ttags:
            continue
        vis_tr = [
            tr for tr in (traces_now.get(tgt) or ())
            if isinstance(tr, dict) and tr.get('visible', True) is not False and tr.get('kind') != '湿润水痕'
        ]
        if vis_tr:
            t_slot = targets_map[tgt]
            before_v = int(t_slot.get('警惕', 0) or 0)
            t_slot['警惕'] = min(100, before_v + VIGILANCE_TRACE_BONUS)
            if t_slot['警惕'] > before_v:
                changed = True
                _append_calc_note(calc_notes_out, 'vigilance', tgt, f'{tgt} 本轮新留可见痕迹被外传：警惕额外 +{t_slot["警惕"] - before_v}', 'warn')

    # 2. 同栋严格感知闭环：仅当徐承邺本轮位置与当前舞台同栋（主宅/公寓）时，隔墙声响/满胀体液锁/高危装置才施加暴露压迫
    raw_pos = str(vig.get('位置') or '外地').strip()
    vig_loc = '徐家主宅' if raw_pos == '徐家住宅' else raw_pos
    cur_loc = '徐家主宅' if str(location or '').strip() == '徐家住宅' else str(location or '').strip()
    if vig_loc in ('徐家主宅', '市中心顶层公寓') and vig_loc == cur_loc:
        eff_priv = str(intl.get('privacy') or privacy or 'open_public')
        noise_val = int(intl.get('noise_risk') or 0)
        room_h = [h for h in (present_actors or ()) if h in save_store.HEROINES and h in targets_map]
        sflags = stealth_flags if isinstance(stealth_flags, dict) else {}
        h_skills_r = set(host_skills or ((state.get('mechanics') or {}).get('host_skills') or ()))

        if eff_priv in ('thin_wall', 'under_cover', 'semi_open') and noise_val >= 60:
            if eff_priv == 'semi_open':
                prob_add = 20 if noise_val >= 80 else 10
            else:
                prob_add = 25 if noise_val >= 80 else 15
            for who in (*room_h, '徐志北'):
                if who in targets_map:
                    old_p = int(targets_map[who].get('发现几率', 0) or 0)
                    new_p = min(100, old_p + prob_add)
                    if new_p != old_p:
                        targets_map[who]['发现几率'] = new_p
                        changed = True
            if noise_val >= 80:
                host_sb = int(sflags.get('host_blindspot', 0) or 0)
                act_sb = sflags.get('blindspot_levels') if isinstance(sflags.get('blindspot_levels'), dict) else {}
                base_nv_add = 3 if eff_priv == 'semi_open' else 4
                for who in (room_h or ['徐志北']):
                    if who not in targets_map:
                        continue
                    if isinstance((vig_ev or {}).get(who), list) and v03_tag in vig_ev[who]:
                        continue
                    t_sb = max(host_sb, int(act_sb.get(who, 0) or 0))
                    t_mult = max(
                        0.30,
                        (0.75 if 'stealth_cover' in h_skills_r else 1.0)
                        * (0.50 if t_sb >= 2 else (0.75 if t_sb == 1 else 1.0))
                        * (0.85 if mental_focus_buff else 1.0)
                        * (0.70 if clear_room_active else 1.0),
                    )
                    noise_vig_add = max(1, int(round(base_nv_add * t_mult)))
                    before_nv = int(targets_map[who].get('警惕', 0) or 0)
                    targets_map[who]['警惕'] = min(100, before_nv + noise_vig_add)
                    if targets_map[who]['发现'] == 0 and targets_map[who]['警惕'] >= 20:
                        targets_map[who]['发现'] = 1
                    if not targets_map[who].get('动因'):
                        targets_map[who]['动因'] = '隔墙异响惊动'
                    if targets_map[who]['警惕'] > before_nv:
                        changed = True
                        _append_calc_note(calc_notes_out, 'vigilance', who, f'{who} 同栋隔墙声响爆表惊动徐承邺：警惕 +{targets_map[who]["警惕"] - before_nv}', 'warn')

        # 带液满胀在徐承邺同栋且非完全反锁密室时推高暗箱发现几率
        if eff_priv in ('open_public', 'semi_open', 'thin_wall'):
            buffs_actors = ((state.get('buffs') or {}).get('actors') or {})
            for h in room_h:
                fl_t = max((int(b.get('turns') or 0) for b in (buffs_actors.get(h) or ()) if save_store.is_fluid_lock(b)), default=0)
                if fl_t >= 17:
                    old_p = int(targets_map[h].get('发现几率', 0) or 0)
                    new_p = min(100, old_p + 10)
                    if new_p != old_p:
                        targets_map[h]['发现几率'] = new_p
                        changed = True

        # 同栋存在高危暴露装置时推高徐志北暗箱发现几率
        hi_devs = (intimate_meta or {}).get('high_risk_devices') if isinstance(intimate_meta, dict) else []
        if any(isinstance(d, dict) and str(d.get('location') or '') == cur_loc for d in (hi_devs or ())):
            if '徐志北' in targets_map:
                old_p = int(targets_map['徐志北'].get('发现几率', 0) or 0)
                new_p = min(100, old_p + 10)
                if new_p != old_p:
                    targets_map['徐志北']['发现几率'] = new_p
                    changed = True

    # 3. 跨栋高危暴露装置（>=80%）风声渗透：即便徐承邺未与玩家同栋，远端高危装置所在楼栋有人且高警惕或含徐承邺时持续渗险
    hi_devs_all = (intimate_meta or {}).get('high_risk_devices') if isinstance(intimate_meta, dict) else []
    if hi_devs_all and '徐志北' in targets_map:
        h_skills_cross = set(host_skills or ((state.get('mechanics') or {}).get('host_skills') or ()))
        pres_cross = state.get('presence') or {}
        cross_hit = False
        for d_c in hi_devs_all:
            if not isinstance(d_c, dict) or int(d_c.get('detected_risk') or 0) < 80:
                continue
            d_loc_c = str(d_c.get('location') or '').strip()
            if not d_loc_c:
                continue
            if vig_loc == d_loc_c:
                cross_hit = True
                break
            if any(
                str((pres_cross.get(h) or {}).get('location') or '').strip() == d_loc_c
                and int((targets_map.get(h) or {}).get('警惕', 0) or 0) >= 30
                for h in save_store.HEROINES
            ):
                cross_hit = True
                break
        if cross_hit:
            prob_inc = 4 if 'stealth_cover' in h_skills_cross else 8
            vig_inc = 1 if 'stealth_cover' in h_skills_cross else 2
            zb_slot = targets_map['徐志北']
            old_p_c = int(zb_slot.get('发现几率', 0) or 0)
            old_v_c = int(zb_slot.get('警惕', 0) or 0)
            zb_slot['发现几率'] = min(100, old_p_c + prob_inc)
            zb_slot['警惕'] = min(100, old_v_c + vig_inc)
            if zb_slot['发现'] == 0 and zb_slot['警惕'] >= 20:
                zb_slot['发现'] = 1
            if not zb_slot.get('动因'):
                zb_slot['动因'] = '远端暗镜装置风声外泄'
            if zb_slot['发现几率'] > old_p_c or zb_slot['警惕'] > old_v_c:
                changed = True
                _append_calc_note(calc_notes_out, 'vigilance', '徐志北', f'高危监控装置暴露风险≥80%引发风声外泄：徐志北警惕 +{zb_slot["警惕"] - old_v_c}', 'warn')

    return changed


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


def _task_attr_cap(target, attr, cur_val=None, *, memory_file=None, su_85_unlocked=None, depravity_unlocked_caps=None):
    """返回任务目标属性当前可达到的硬上限；无上限返回 None。"""
    if attr in ("体力", "商业嗅觉"):
        return 100
    if attr == "羞耻":
        return 100
    if attr == "堕落":
        cap_d = 30
        if isinstance(depravity_unlocked_caps, dict):
            cap_d = int(depravity_unlocked_caps.get(target, 30) or 30)
        elif memory_file:
            try:
                stage_root = os.path.dirname(os.path.dirname(os.path.abspath(memory_file)))
                st_obj, _, _ = save_store.load_bundle(stage_root)
                cap_d = int(((st_obj.get("mechanics") or {}).get("depravity_unlocked_caps") or {}).get(target, 30) or 30)
            except Exception:
                cap_d = 30
        return max(30, min(100, cap_d))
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
            if unlocked:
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


def _validate_task(task_issue, content, *, baseline_content=None, memory_file=None, su_85_unlocked=None, depravity_unlocked_caps=None):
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
    if attr == "羞耻":
        if value < 0 or value > 100:
            return False, "羞耻目标值须在 0~100 之间"
    elif value <= 0:
        return False, "value 必须为正整数"
    ref_content = baseline_content if baseline_content is not None else content
    cur_val = _read_attr_value(ref_content, target, attr)
    if cur_val is None:
        return False, f"读取不到 {target} 的 {attr} 当前值"
    if attr == "羞耻":
        if value >= cur_val:
            return False, f"羞耻破防目标值 {value} 必须低于当前值 {cur_val}"
        if cur_val - value < 5 and value > 0:
            return False, f"羞耻破防目标步进至少为 5（当前 {cur_val}，目标 {value}）"
    else:
        if value <= cur_val:
            return False, f"目标值 {value} 必须大于当前值 {cur_val}"
        cap = _task_attr_cap(target, attr, cur_val, memory_file=memory_file, su_85_unlocked=su_85_unlocked, depravity_unlocked_caps=depravity_unlocked_caps)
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

    # 1. 当前任务判定（常驻，与是否提交 task_issue 无关；羞耻为反向降破达标）
    cur = state.get("current")
    has_active = bool(cur and cur.get("status") == "进行中")
    if has_active:
        cur_val = _read_attr_value(content, cur["target"], cur["attr"])
        reached_now = (cur_val is not None) and (cur_val <= cur["value"] if cur["attr"] == "羞耻" else cur_val >= cur["value"])
        if reached_now:
            points, exp = TASK_REWARDS.get(cur["tier"], TASK_REWARDS["small"])
            cur["status"] = "已完成"
            cur["complete_round"] = current_round
            verb_t = "降至" if cur["attr"] == "羞耻" else "达到"
            hist = (f"{cur['id']} | {cur['title']} | {cur['target']}{cur['attr']}{verb_t}{cur['value']}"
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
            # 若挂接目标按 pre_event 合法但本幕事件已正好达标，顺带直接判定完成
            post_val = _read_attr_value(content, state["current"]["target"], state["current"]["attr"])
            post_reached = (post_val is not None) and (
                post_val <= state["current"]["value"] if state["current"]["attr"] == "羞耻" else post_val >= state["current"]["value"]
            )
            if pre_event_content is not None and post_reached:
                c2 = state["current"]
                points, exp = TASK_REWARDS.get(c2["tier"], TASK_REWARDS["small"])
                c2["status"] = "已完成"
                c2["complete_round"] = current_round
                verb_t2 = "降至" if c2["attr"] == "羞耻" else "达到"
                hist = (f"{c2['id']} | {c2['title']} | {c2['target']}{c2['attr']}{verb_t2}{c2['value']}"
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
            if panel_changes and isinstance(st_obj.get('panels'), dict):
                for p_char, p_map in panel_changes.items():
                    if not isinstance(p_map, dict):
                        continue
                    slot_p = st_obj['panels'].setdefault(p_char, {})
                    for p_k, p_v in p_map.items():
                        if p_k == '怀孕':
                            slot_p[p_k] = (p_v is True) or (str(p_v).strip().lower() == 'true')
                        elif p_k == '被动技能':
                            slot_p[p_k] = str(p_v)
                        else:
                            m_num = re.match(r'-?\d+', str(p_v).strip())
                            if m_num:
                                slot_p[p_k] = int(m_num.group(0))
                            else:
                                slot_p[p_k] = p_v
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
        "catalog_id": item.get("catalog_id", ""),
        "system_effect": sys_eff,
        "giftable": giftable,
        "preferred_by": list(dict.fromkeys(pref_list)),
        **({"paid_price": max(0, _int_of(item.get("paid_price", 0), 0))} if _int_of(item.get("paid_price", 0), 0) > 0 else {}),
        **({"buff_modifier": str(item.get("buff_modifier") or "").strip()} if str(item.get("buff_modifier") or "").strip() in save_store.VALID_BUFF_MODIFIERS else {}),
        **({"buff_washable": True} if item.get("buff_washable") is True else {}),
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
        if not item_id:
            idx = next((i for i,it in enumerate(active) if save_store.usable_item(it)
                        and all(it.get(k,'') == norm.get(k,'') for k in ('name','catalog_id','system_effect','usage_mode','wardrobe','remaining_turns'))), None)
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


def _normalize_deterministic_events(state, events, *, current_day=None, active_cast=None, insomnia_targets=None, just_first_out=None):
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
    tag_ds_anx = _event_tag('DS_08')
    tag_ds_mast = _event_tag('DS_18')
    tag_dep_mast = _event_tag('DEPRAVITY_10')

    insomnia_set = set(insomnia_targets or ())
    cast_set = set(active_cast) if active_cast is not None else None
    any_first_creampie = False
    any_repeat_creampie = False

    def _dedup(seq):
        return list(dict.fromkeys(seq))

    for char in save_store.HEROINES:
        offstage_char = (cast_set is not None and char not in cast_set)
        firsts = set(mech['first_triggers'].get(char) or [])
        newly_first_char = []
        s_tags = [t for t in norm['shame_events'].get(char, ()) if t not in (_event_tag('SHAME_10'), _event_tag('SHAME_18'))]
        d_tags = list(norm['depravity_events'].get(char) or [])
        a_tags = list(norm['affection_events'].get(char) or [])
        ds_tags = list(norm['ds_events'].get(char) or [])
        if offstage_char:
            # Offstage heroines cannot trigger on-scene intimate/shame/first_triggers consumption;
            # preserve legitimate remote-monitored solo tags (自慰/私密自渎) and overnight nap/labor/anxiety tags.
            s_tags = []
            d_tags = [t for t in d_tags if t == tag_dep_mast]
            a_tags = []
            ds_tags = [t for t in ds_tags if t in (tag_ds_nap, tag_ds_labor, tag_ds_anx, tag_ds_mast)]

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
        has_cp = (tag_cp_reg in s_tags) or (tag_cp_first in s_tags)
        if not has_cp and tag_dep_first in d_tags:
            d_tags.remove(tag_dep_first)
        if has_cp:
            if '内射' not in firsts:
                s_tags = [tag_cp_first if t == tag_cp_reg else t for t in s_tags]
                if tag_cp_first not in s_tags:
                    s_tags.append(tag_cp_first)
                if tag_dep_first not in d_tags:
                    d_tags.append(tag_dep_first)
                firsts.add('内射')
                newly_first_char.append('内射')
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
                if ckey in ('C_深度', 'C_重度'):
                    newly_first_char.append(ckey)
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
                streak['count'] = min(3,int(streak.get('count', 0)) + 1)
            else:
                streak['tier'] = primary_tier
                streak['count'] = 1
            if streak['count'] == 2:
                s_tags.append(tag_imm2)
                notes.append(f'{char}:{primary_tier}连续第2轮触发同质化递减×0.7')
            elif streak['count'] >= 3:
                s_tags.append(tag_imm3)
                notes.append(f'{char}:{primary_tier}连续第{streak["count"]}轮触发同质化递减×0.4(保底-1)')
        else:
            streak['tier'] = ''
            streak['count'] = 0

        mech['first_triggers'][char] = sorted(firsts)
        if newly_first_char and isinstance(just_first_out, dict):
            just_first_out[char] = _dedup(newly_first_char)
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
    elif not any_first_creampie and tag_host_first in norm['host_events']:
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
        legacy, _, _ = save_store.load_bundle(BASE_DIR)
        day = int((legacy['lifecycle'].get('clock') or {}).get('day') or 1)
        shame_events = {h:[t for t in tags if t not in (_event_tag('SHAME_10'), _event_tag('SHAME_18'))]
                        for h,tags in shame_events.items()}
        process_pregnancy_rng(shame_events, state=legacy, current_day=day, event_round=current_round)
        for char, tags in shame_events.items():
            if {_event_tag('SHAME_06'), _event_tag('SHAME_07')}.intersection(tags):
                _creampie_chars.add(char)
                panel_changes.setdefault(char, {})['内射'] = legacy['panels'][char]['内射']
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
        if shame_events:
            for key in ('physiology_history','pregnancy_latent_until'):
                st_i['mechanics'][key] = legacy['mechanics'][key]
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
                       physiology_map=None, initiated=(), coy_eligible=None, care_targets=(), slow_targets=(),
                       proxy_verified=False, event_room=None,
                       release_proofs=None, restart_targets=None, messages=(),
                       consent=None, aff_hist=None, beat_steps=1,
                       keepsake_confront_targets=None, keepsake_use_targets=None, building_cast=None,
                       soft_sense_targets=None):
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
    turn = int(action_index or memory_round)
    if restart_targets is not None:
        restart_targets = set(restart_targets) - set(intl_now.get('session_participants') or ())
    day = int(current_day or (state['lifecycle'].get('clock') or {}).get('day') or 1)
    events = copy.deepcopy(events or {})
    for who, tags in list(events.get('shame_events', {}).items()):
        existing_seqs = {
            r.get('seq', 0) for r in state['mechanics']['physiology_history'].get(who, ())
            if r.get('round') == turn and r.get('kind') == 'event'
        }
        needed_seqs = set(range(len(release_proofs.get(who) or ()))) if release_proofs is not None else {0}
        if ((release_proofs is not None and not release_proofs.get(who))
                or (needed_seqs and needed_seqs <= existing_seqs)):
            events['shame_events'][who] = [t for t in tags if t not in (_event_tag('SHAME_06'), _event_tag('SHAME_07'))]
    just_first_out = {}
    norm_events, mech_notes = _normalize_deterministic_events(
        state, events, current_day=current_day, active_cast=active_cast,
        insomnia_targets=insomnia_targets, just_first_out=just_first_out,
    )
    calc_notes = []
    process_pregnancy_rng(norm_events['shame_events'], current_day=day, state=state,
                          event_round=turn, measures=release_proofs)
    advance_physiology(state, day, turn, messages, active_cast, calc_notes_out=calc_notes)
    save_store.save_bundle(BASE_DIR, state, layers)

    with open(MEMORY_FILE, encoding='utf-8') as handle:
        content = handle.read()
    pre_baseline = pre_event_content if pre_event_content is not None else content
    panels = {}
    leverage_meta = {'applied': False, 'targets': []}
    unlock_out = {}
    dep_caps_out = {}
    dep_unlock_trans_out = {}
    masturbation_out = {}
    creampie_chars = set()

    def _flush_sim():
        nonlocal content
        content = _simulate_panel(content, panels)
        with open(MEMORY_FILE, 'w', encoding='utf-8') as _h:
            _h.write(content)

    if norm_events['depravity_events']:
        vig_st_dep = state.get('vigilance') if isinstance(state.get('vigilance'), dict) else {}
        vig_pos_dep = str(vig_st_dep.get('位置') or '外地').strip()
        vig_pos_dep = '徐家主宅' if vig_pos_dep == '徐家住宅' else vig_pos_dep
        ploc_dep = str(((state.get('presence') or {}).get('徐志北') or {}).get('location') or '').strip()
        ploc_dep = '徐家主宅' if ploc_dep == '徐家住宅' else ploc_dep
        xu_same_bldg_dep = bool(vig_pos_dep in ('徐家主宅', '市中心顶层公寓') and vig_pos_dep == ploc_dep)
        vig_tgts_dep = vig_st_dep.get('目标') if isinstance(vig_st_dep.get('目标'), dict) else {}
        high_vig_dep_targets = {
            h for h in save_store.HEROINES
            if xu_same_bldg_dep or int(((vig_tgts_dep.get(h) or {}).get('警惕')) or 0) >= 40
        }
        dep_updates = process_depravity_system(
            norm_events['depravity_events'], MEMORY_FILE,
            unlocked_caps=state['mechanics'].get('depravity_unlocked_caps'),
            caps_out=dep_caps_out,
            high_vig_targets=high_vig_dep_targets,
            calc_notes_out=calc_notes,
            unlocked_transitions_out=dep_unlock_trans_out,
        )
        for who, val in dep_updates.items():
            panels.setdefault(who, {})['堕落'] = val
            # 堕落抬升后即使本轮无羞耻事件，亦立即夹紧羞耻至最新堕落侵蚀上限
            cur_sh = _read_attr_value(content, who, '羞耻')
            preg_m = re.search(rf"\[{re.escape(who)}\].*?怀孕\s*(True|False)", content)
            is_preg = bool((preg_m and preg_m.group(1) == 'True') or panels.get(who, {}).get('怀孕') == 'True')
            erosion_c = 0.6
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
        for who, tags in shame.items():
            if creampie_tags.intersection(tags):
                creampie_chars.add(who)
            if _event_tag('SHAME_20') in (tags or ()):
                masturbation_out[who] = 2
    player_loc_ev = str(((state.get('presence') or {}).get('徐志北') or {}).get('location') or '')
    sub_loc_ev = str(intl_now.get('sub_location') or '')
    if event_room is not None:
        player_loc_ev, sub_loc_ev = event_room
    heroine_cast = [c for c in (active_cast or ()) if c in save_store.HEROINES]
    actor_buffs_ev = ((state.get('buffs') or {}).get('actors') or {})
    aroma_targets, aura_sources = collect_passive_aura_map(
        state, active_cast=heroine_cast, location=player_loc_ev, sub_location=sub_loc_ev,
    )
    sensual_zone_lv_ev = collect_sensual_zone_level(
        state, location=player_loc_ev, sub_location=sub_loc_ev,
    )
    sensual_zone_levels_ev = {h: sensual_zone_lv_ev for h in heroine_cast} if sensual_zone_lv_ev > 0 else {}
    if aroma_targets and any((body_acts or {}).get(h) for h in aroma_targets):
        src_desc = '；'.join(
            f"{who}({'/'.join(aura_sources.get(who) or [f'L{lv}'])})"
            for who, lv in sorted(aroma_targets.items()) if (body_acts or {}).get(who)
        )
        mech_notes.append(f"🕯️ 长期常驻光环生效（{player_loc_ev or '当前现场'}）：{src_desc}")

    ih_map_ev = ((state.get('intimate') or {}).get('inter_heroine') or {})
    inter_heroine_active = {b for a in heroine_cast for b in heroine_cast if a != b
                            and int(ih_map_ev.get(f'{a}->{b}', 0) or 0) >= 2}
    inter_heroine_rival_ev = {b for a in heroine_cast for b in heroine_cast if a != b
                              and int(ih_map_ev.get(f'{a}->{b}', 0) or 0) == 2}
    complicit_exempt_ev = {
        h for h in heroine_cast
        if len(heroine_cast) >= 2 and '徐承邺' not in (active_cast or ())
        and all(int(ih_map_ev.get(f'{o}->{h}', 0) or 0) >= 3 for o in heroine_cast if o != h)
    }
    mast_trace_ev = ((state.get('mechanics') or {}).get('masturbation_trace') or {})
    vig_st_ev = state.get('vigilance') if isinstance(state.get('vigilance'), dict) else {}
    vig_pos_ev = '徐家主宅' if str(vig_st_ev.get('位置') or '').strip() == '徐家住宅' else str(vig_st_ev.get('位置') or '').strip()
    cur_loc_norm_ev = '徐家主宅' if player_loc_ev == '徐家住宅' else player_loc_ev
    xu_same_bldg_ev = bool(vig_pos_ev in ('徐家主宅', '市中心顶层公寓') and vig_pos_ev == cur_loc_norm_ev)
    semi_open_risk_ev = bool(
        eff_privacy == 'semi_open'
        and (
            xu_same_bldg_ev
            or len((set(building_cast or ()) - set(active_cast or ())) & (set(save_store.HEROINES) | {'徐承邺'})) > 0
        )
    )
    stealth_flags_ev = collect_stealth_buff_flags(
        state, actor_buffs_map=actor_buffs_ev, active_cast=heroine_cast,
        location=player_loc_ev, sub_location=sub_loc_ev,
    )
    wardrobe_traits_ev = {
        h: collect_equipped_wardrobe_traits(state, h)
        for h in save_store.HEROINES
    }
    wardrobe_linked_zones_ev = {
        h: collect_equipped_linked_zones(state, h)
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

    desire_map_ev = {
        h: int(((state.get('panels') or {}).get(h) or {}).get('欲望', 0) or 0)
        for h in save_store.HEROINES
    }
    shame19_fired_ev = set()
    shame_soft_headroom_ev = {}
    if shame:
        for who, val in process_shame_system(
            shame, MEMORY_FILE, privacy=eff_privacy, host_charm=host_charm, body_acts=body_acts,
            aroma_targets=aroma_targets, sensual_zone_levels=sensual_zone_levels_ev, inter_heroine_active=inter_heroine_active,
            shame19_last_action=shame19_last_map, current_action=action_index,
            shame19_used_out=shame19_used_out, shame19_fired_out=shame19_fired_ev,
            soft_cap_headroom_out=shame_soft_headroom_ev,
            actor_buffs_map=actor_buffs_ev,
            wardrobe_traits_map=wardrobe_traits_ev,
            desire_map=desire_map_ev,
            breakthrough_targets=None,
            physiology_map=eff_phys_map,
            masturbation_trace_map=mast_trace_ev,
            keepsake_confront_targets=keepsake_confront_targets,
            micro_states_map=state.get('micro_states'),
            calc_notes_out=calc_notes,
            beat_steps=beat_steps,
        ).items():
            panels.setdefault(who, {})['羞耻'] = val
        _flush_sim()

    resentment_map = {
        h: int(((state.get('npc_mind') or {}).get(h) or {}).get('resentment', 0) or 0)
        for h in save_store.HEROINES
    }
    coy_chars = set()
    consensual_chars = set()
    aff_violation_drops = {}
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
            coy_out=coy_chars, aroma_targets=aroma_targets, sensual_zone_levels=sensual_zone_levels_ev,
            intimate_active=intimate_active_now,
            host_biz=host_biz_aff, actor_buffs_map=actor_buffs_ev,
            stealth_blindspot_map=stealth_flags_ev['blindspot_levels'],
            adrenaline_chars=adrenaline_active_chars,
            tipsy_chars=tipsy_active_chars,
            control_map=(intl_now.get('control') if isinstance(intl_now.get('control'), dict) else None),
            depravity_events=norm_events['depravity_events'],
            consensual_out=consensual_chars, initiated=initiated, coy_eligible=coy_eligible, care_targets=care_targets,
            physiology_map=eff_phys_map,
            calc_notes_out=calc_notes,
            consent_map=consent,
            aff_hist_map=aff_hist,
            current_round=turn,
            complicit_exempt_chars=complicit_exempt_ev,
            violation_drops_out=aff_violation_drops,
        ).items():
            panels.setdefault(who, {})['好感'] = val
        _flush_sim()

    # 温暖日常好感完全交由副模型依剧情如实判标（已移除后端静默暗补 +1）
    auto_climax = set()
    held_climax_out = set()
    charm_bt_hit = set()
    bt_succeeded_ev = set()
    first_climax_recorded = {}
    pre_wetness_ev = dict(intl_now.get('wetness') or {}) if isinstance(intl_now, dict) else {}
    acute_shame_ev = intl_now.get('acute_shame') if isinstance(intl_now.get('acute_shame'), dict) else {}
    afterglow_ev = intl_now.get('afterglow_window') if isinstance(intl_now.get('afterglow_window'), dict) else {}
    session_orgasms_ev = intl_now.get('session_orgasms') if isinstance(intl_now.get('session_orgasms'), dict) else {}
    prev_held_ev = {h for h in (intl_now.get('climax_held_targets') or ()) if h in save_store.HEROINES}
    wetness_ev = _estimate_turn_wetness(
        state, norm_events['ds_events'], shame, body_acts, heroine_cast,
        physiology_map=eff_phys_map, sensual_zone_levels=sensual_zone_levels_ev,
    )
    wd_map_ev = intl_now.get('withdrawal_tracker') if isinstance(intl_now.get('withdrawal_tracker'), dict) else {}
    withdrawal_active_chars = {
        h for h in save_store.HEROINES
        if int((wd_map_ev.get(h) or {}).get('turns') or 0) > 0
    }
    if norm_events['ds_events'] or creampie_chars or heroine_cast or coy_chars or shame or soft_sense_targets:
        for who, values in process_desire_stamina_system(
            norm_events['ds_events'], MEMORY_FILE, creampie_chars=creampie_chars,
            active_cast=heroine_cast, host_charm=host_charm, privacy=eff_privacy,
            climax_out=auto_climax, body_dev=body_dev_now, body_acts=body_acts,
            nap_bonus=0,
            host_desire=host_desire_now, host_vigor=host_vigor_now, edging_streak=edging_streak_now,
            coy_chars=coy_chars, shame_events=shame, aroma_targets=aroma_targets, sensual_zone_levels=sensual_zone_levels_ev,
            intimate_active=intimate_active_now,
            climax_held_targets=climax_held_targets,
            actor_buffs_map=actor_buffs_ev,
            wardrobe_traits_map=wardrobe_traits_ev,
            wardrobe_linked_zones_map=wardrobe_linked_zones_ev,
            adrenaline_chars=adrenaline_active_chars,
            elapsed_hours=elapsed_hours,
            allow_natural_cooling=allow_natural_cooling,
            action_category=action_category or 'A',
            acute_shame_map=acute_shame_ev,
            afterglow_map=afterglow_ev,
            session_orgasms_map=session_orgasms_ev,
            wetness_map=wetness_ev, pre_wetness_map=pre_wetness_ev, slow_targets=slow_targets, restart_targets=restart_targets,
            physiology_map=eff_phys_map,
            withdrawal_chars=withdrawal_active_chars,
            prev_climax_held=prev_held_ev,
            held_out=held_climax_out,
            calc_notes_out=calc_notes,
            beat_steps=beat_steps,
            host_endure_level=int(save_store.compute_host_stamina_profile(state).get('endure_level', 0) or 0),
            control_map=intl_now.get('control'),
            charm_bt_out=charm_bt_hit,
            bt_succeeded_out=bt_succeeded_ev,
            shame19_fired_chars=shame19_fired_ev,
            inter_heroine_rival_chars=inter_heroine_rival_ev,
            semi_open_risk=semi_open_risk_ev,
            keepsake_use_targets=keepsake_use_targets,
            soft_sense_targets=soft_sense_targets,
        ).items():
            panels.setdefault(who, {}).update({k: values[k] for k in ('欲望', '体力', '高潮')})
        # 同拍真实破欲/高欲跃升补足羞耻防线软化（杜绝未过门槛的 DS_06/07 提前白扣 -2，同时严守同质化折扣与单轮软顶）
        if shame:
            _active_c_ev = {
                _event_tag('SHAME_01'), _event_tag('SHAME_02'),
                _event_tag('SHAME_03'), _event_tag('SHAME_04'),
            }
            _lock_sh_ev = {
                _event_tag('SHAME_11'), _event_tag('SHAME_12'),
                _event_tag('SHAME_13'), _event_tag('SHAME_14'),
            }
            _sh_soft_changed = False
            for who, stags in shame.items():
                if who not in save_store.HEROINES or not stags:
                    continue
                stags_set = set(stags)
                if not (_active_c_ev & stags_set) or (_lock_sh_ev & stags_set):
                    continue
                pre_d = int(desire_map_ev.get(who, 0) or 0)
                post_d = int((panels.get(who) or {}).get('欲望', pre_d) or 0)
                pre_soft = 2 if pre_d >= 90 else (1 if pre_d >= 60 else 0)
                post_soft = 2 if (who in bt_succeeded_ev or post_d >= 90) else (1 if post_d >= 60 else 0)
                extra_soft = post_soft - pre_soft
                if extra_soft > 0:
                    if _event_tag('SHAME_16') in stags_set:
                        imm3_m_ev = float(_event_param('SHAME_16', 'base_delta_01'))
                        extra_soft = int(round(extra_soft * imm3_m_ev))
                    elif _event_tag('SHAME_15') in stags_set:
                        pas_w_ev = _safe_panel_int((state.get('panels') or {}).get(who), '被动', 0)
                        imm2_m_ev = 0.8 if pas_w_ev >= 4 else float(_event_param('SHAME_15', 'base_delta_01'))
                        extra_soft = int(round(extra_soft * imm2_m_ev))
                    headroom_w = int(shame_soft_headroom_ev.get(who, 0) or 0)
                    extra_soft = min(extra_soft, headroom_w)
                if extra_soft > 0:
                    cur_sh_now = (panels.get(who) or {}).get('羞耻')
                    if cur_sh_now is None:
                        cur_sh_now = _safe_panel_int((state.get('panels') or {}).get(who), '羞耻', 100)
                    new_sh_soft = max(0, int(cur_sh_now) - extra_soft)
                    if new_sh_soft != cur_sh_now:
                        panels.setdefault(who, {})['羞耻'] = new_sh_soft
                        _sh_soft_changed = True
                        _append_calc_note(
                            calc_notes, 'shame', who,
                            f'{who} 本拍真实高欲/破堤软化防线：羞耻补扣 -{extra_soft}',
                            'positive',
                        )
            if _sh_soft_changed:
                _flush_sim()
        climax_tag = _event_tag('DS_17')
        dep09_tag_ac = _event_tag('DEPRAVITY_09')
        auto_dep09_ev = {}
        prev_tot_org_map = (intl_now.get('total_orgasms') or {}) if isinstance(intl_now, dict) else {}
        for who in auto_climax:
            dlist = norm_events['ds_events'].setdefault(who, [])
            if climax_tag not in dlist:
                dlist.append(climax_tag)
            if who in save_store.HEROINES:
                ft_who = state.setdefault('mechanics', save_store.default_mechanics()).setdefault('first_triggers', {}).setdefault(who, [])
                if '首次绝顶' not in ft_who and int(prev_tot_org_map.get(who, 0) or 0) == 0:
                    ft_who.append('首次绝顶')
                    first_climax_recorded[who] = True
                    just_first_out.setdefault(who, [])
                    if '首次绝顶' not in just_first_out[who]:
                        just_first_out[who].append('首次绝顶')
                    mech_notes.append(f'{who}:生涯首次绝顶失守触发余震刻印')
            if (
                intimate_active_now or eff_privacy != 'open_public'
                or bool(shame.get(who)) or bool((body_acts or {}).get(who))
            ):
                cur_dtags_ac = list((norm_events.get('depravity_events') or {}).get(who) or ())
                if dep09_tag_ac and dep09_tag_ac not in cur_dtags_ac:
                    auto_dep09_ev[who] = [dep09_tag_ac]
        if auto_dep09_ev:
            dep09_upd = process_depravity_system(
                auto_dep09_ev, MEMORY_FILE,
                unlocked_caps=state['mechanics'].get('depravity_unlocked_caps'),
                caps_out=dep_caps_out,
                calc_notes_out=calc_notes,
                unlocked_transitions_out=dep_unlock_trans_out,
            )
            for who, val in dep09_upd.items():
                panels.setdefault(who, {})['堕落'] = val
                norm_events['depravity_events'].setdefault(who, []).append(dep09_tag_ac)
                cur_sh = _read_attr_value(content, who, '羞耻')
                preg_m = re.search(rf"\[{re.escape(who)}\].*?怀孕\s*(True|False)", content)
                is_preg = bool((preg_m and preg_m.group(1) == 'True') or panels.get(who, {}).get('怀孕') == 'True')
                new_cap = min(35 if is_preg else 100, max(0, 100 - int(val * 0.6)))
                if cur_sh is not None and cur_sh > new_cap:
                    panels.setdefault(who, {})['羞耻'] = new_cap
        for who, dstags in (norm_events['ds_events'] or {}).items():
            if _event_tag('DS_18') in (dstags or ()):
                masturbation_out[who] = 2
        _flush_sim()

    # 只给实际接受照料且本拍没有身体负荷的对象回体。
    if action_category == 'A' and heroine_cast:
        drain_ds_tags = {
            _event_tag('DS_08'), _event_tag('DS_09'), _event_tag('DS_10'),
            _event_tag('DS_11'), _event_tag('DS_17'), _event_tag('DS_18'),
            _event_tag('DS_04'), _event_tag('DS_14'), _event_tag('DS_15'), _event_tag('DS_16'),
        }
        care_changed = False
        for who in heroine_cast:
            if (afterglow_ev.get(who) or {}).get('turns') or who not in care_targets or shame.get(who) or (body_acts or {}).get(who):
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

    # medical 域 Buff 持续护理回体（按档位 L1:+3 / L2:+8 / L3:+12，加速走出断电/软瘫；温养休整期非核心温柔互动折半温养 L1:+2/L2:+4/L3:+6）
    if domain_bonuses_ev['medical_targets']:
        med_drain_tags = {
            _event_tag('DS_08'), _event_tag('DS_09'), _event_tag('DS_10'),
            _event_tag('DS_11'), _event_tag('DS_17'), _event_tag('DS_18'),
            _event_tag('DS_04'), _event_tag('DS_14'), _event_tag('DS_15'), _event_tag('DS_16'),
        }
        med_heavy_shame = {
            _event_tag('SHAME_04'), _event_tag('SHAME_06'), _event_tag('SHAME_07'),
            _event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'),
            _event_tag('SHAME_13'), _event_tag('SHAME_14'),
        }
        med_step_map = {1: 3, 2: 8, 3: 12}
        med_half_step_map = {1: 2, 2: 4, 3: 6}
        med_levels_ev = domain_bonuses_ev.get('medical_levels') or {}
        med_day_ev = day
        med_changed = False
        for who in sorted(domain_bonuses_ev['medical_targets']):
            who_ds_m = set((norm_events.get('ds_events') or {}).get(who) or ())
            if who_ds_m & med_drain_tags:
                continue
            who_acts_m = list((body_acts or {}).get(who) or ())
            who_sh_m = set(shame.get(who) or ())
            is_preg_m = bool(re.search(rf"\[{re.escape(who)}\].*?怀孕\s*True", content))
            half_warm_ok = False
            if who_sh_m or who_acts_m:
                if (not is_preg_m) and ('core' not in who_acts_m) and not (who_sh_m & med_heavy_shame):
                    who_hp_m = str((determine_cycle_detail(who, med_day_ev) or {}).get('hormone_phase') or '')
                    if who_hp_m == '温养休整期' and bool(who_acts_m):
                        half_warm_ok = True
                if not half_warm_ok:
                    continue
            cur_sta_m = _read_attr_value(content, who, '体力')
            cap_m = 88 if is_preg_m else 100
            if cur_sta_m is not None and cur_sta_m < cap_m:
                med_lv = int(med_levels_ev.get(who) or 1)
                med_step = (med_half_step_map if half_warm_ok else med_step_map).get(med_lv, 2 if half_warm_ok else 3)
                next_sta_m = min(cap_m, cur_sta_m + med_step)
                if next_sta_m > cur_sta_m:
                    panels.setdefault(who, {})['体力'] = next_sta_m
                    med_changed = True
                    if half_warm_ok:
                        _append_calc_note(calc_notes, 'medical', who, f'{who} 温养休整期非核心柔和照料(L{med_lv})：温润回气 +{next_sta_m - cur_sta_m}', 'positive')
                    else:
                        _append_calc_note(calc_notes, 'medical', who, f'{who} 医疗/舒缓护理生效(L{med_lv})：体力持续回复 +{next_sta_m - cur_sta_m}', 'positive')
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
            proxy_buff_active=proxy_verified,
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

    prev_just_dep = dict((state.get('mechanics') or {}).get('just_unlocked_depravity_caps') or {})
    if dep_unlock_trans_out:
        new_just_dep = dict(dep_unlock_trans_out)
    elif str(action_category or '').upper() in ('A', 'B', 'C'):
        new_just_dep = {}
    else:
        new_just_dep = prev_just_dep
    just_dep_changed = (new_just_dep != prev_just_dep)

    prev_just_first = dict((state.get('mechanics') or {}).get('just_first_triggered') or {})
    if just_first_out:
        new_just_first = {h: list(v) for h, v in just_first_out.items() if v}
    elif str(action_category or '').upper() in ('A', 'B', 'C'):
        new_just_first = {}
    else:
        new_just_first = prev_just_first
    just_first_changed = (new_just_first != prev_just_first)

    if panels or unlock_out.get('su_affection_85_unlocked') or dep_caps_out or mast_changed or shame19_used_out or just_dep_changed or just_first_changed or first_climax_recorded:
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
        if just_dep_changed:
            st2['mechanics']['just_unlocked_depravity_caps'] = new_just_dep
        if just_first_changed:
            st2['mechanics']['just_first_triggered'] = new_just_first
        if first_climax_recorded:
            for _fc_who in first_climax_recorded:
                _st2_ft = st2['mechanics'].setdefault('first_triggers', {}).setdefault(_fc_who, [])
                if '首次绝顶' not in _st2_ft:
                    _st2_ft.append('首次绝顶')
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
        'held_climax': sorted(held_climax_out),
        'charm_bt_heroines': sorted(charm_bt_hit),
        'coy_chars': sorted(coy_chars),
        'consensual_chars': sorted(consensual_chars),
        'violation_drops': aff_violation_drops,
    }


def _estimate_turn_wetness(state, ds_events, shame_events, body_acts, active_cast, *, physiology_map=None, sensual_zone_levels=None):
    """同拍预估基础湿润增量，消除 apply_story_events 与 advance_intimate_state 之间的 1 拍滞后。"""
    intl = (state or {}).get('intimate') if isinstance((state or {}).get('intimate'), dict) else {}
    base_map = intl.get('wetness') if isinstance(intl.get('wetness'), dict) else {}
    panels_st = (state or {}).get('panels') if isinstance((state or {}).get('panels'), dict) else {}
    bd_st = intl.get('body_dev') if isinstance(intl.get('body_dev'), dict) else {}
    buffs_st = ((state or {}).get('buffs') or {}).get('actors') if isinstance((state or {}).get('buffs'), dict) else {}
    cast_set = {h for h in (active_cast or ()) if h in save_store.HEROINES}
    sense_tags = {_event_tag('DS_01'), _event_tag('DS_02'), _event_tag('DS_03')}
    c_shame = {_event_tag('SHAME_02'), _event_tag('SHAME_03'), _event_tag('SHAME_04'), _event_tag('SHAME_06'), _event_tag('SHAME_07')}
    ds18_tag = _event_tag('DS_18')
    sh19_tag = _event_tag('SHAME_19')
    out = {}
    for h in save_store.HEROINES:
        cur_w = max(0, min(100, int(base_map.get(h, 0) or 0)))
        if h not in cast_set:
            out[h] = cur_w
            continue
        h_acts = list((body_acts or {}).get(h) or ())
        dtags = set((ds_events or {}).get(h) or ())
        stags = set((shame_events or {}).get(h) or ())
        h_des = max(0, min(100, int(((panels_st.get(h) or {}).get('欲望')) or 0)))
        prof_m = float((HEROINE_PHYS_PROFILE.get(h) or {}).get('wetness_gain_mult') or 1.0)
        is_preg_est = bool((panels_st.get(h) or {}).get('怀孕'))
        p_raw = (physiology_map or {}).get(h) if isinstance(physiology_map, dict) else None
        p_phase = '' if is_preg_est else str((p_raw.get('hormone_phase') or p_raw.get('phase')) if isinstance(p_raw, dict) else (p_raw or ''))
        fert_m = 1.30 if (not is_preg_est and any(k in p_phase for k in ('危险', '排卵'))) else 1.0
        sens_lv = _sensual_buff_level(
            (buffs_st or {}).get(h) or [],
            zone_level=int((sensual_zone_levels or {}).get(h) or 0),
        )
        sig_z = save_store.HEROINE_SIGNATURE_ZONES.get(h, '')
        gain = 0
        ambient_cap = 100
        if h_acts or (stags & c_shame):
            if h_des >= 25:
                gain += max(3, int((h_des - 20) * 0.22))
            if 'core' in h_acts:
                cdev = int((bd_st.get(h) or {}).get('core', 0) or 0)
                gain += 18 + (6 if cdev >= 50 else (3 if cdev >= 20 else 0))
            elif h_acts:
                gain += 8
            if sig_z and sig_z in h_acts:
                gain += 4
            if sens_lv >= 2:
                gain += 8
            elif sens_lv >= 1:
                gain += 4
        elif ds18_tag in dtags:
            gain += 15
        elif h_des >= 60 and ((dtags & sense_tags) or (sh19_tag in stags)):
            gain += 5
        elif sens_lv >= 2 and ((dtags & sense_tags) or (sh19_tag in stags)):
            gain += 6 if sens_lv >= 3 else 4
            ambient_cap = 35
        if gain > 0:
            if ambient_cap < 100:
                if cur_w < ambient_cap:
                    cur_w = min(ambient_cap, cur_w + int(round(gain * fert_m * prof_m)))
            else:
                cur_w = min(100, cur_w + int(round(gain * fert_m * prof_m)))
        out[h] = cur_w
    return out


def consume_story_recovery_item(item_id, recovery, memory_round, quantity=1):
    """Consume quantity held registered recovery items via save_store; apply budget-level endurance milestones."""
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
    bud_lv = max(0, int(((state.get('mechanics') or {}).get('item_budget_level')) or 0))
    extra_vig = 15 if bud_lv >= 10 else (8 if bud_lv >= 3 else 0)
    vig_cap_single = 65 if bud_lv >= 10 else (60 if bud_lv >= 3 else 50)
    raw_item_eff = 0
    m_eff_r = re.fullmatch(r'host_stamina:([1-9]\d{0,3})', str(item.get('system_effect') or '').strip())
    if m_eff_r:
        raw_item_eff = int(m_eff_r.group(1)) * use_qty
    overflow_vig = min(15, max(0, raw_item_eff - recovery)) if bud_lv >= 10 else 0
    hp = state.setdefault('intimate', save_store.default_intimate()).setdefault('host_phys', save_store.default_host_phys())
    cur_vig = int(hp.get('vigor', 100) or 0)
    base_vig_gain = (15 if recovery <= 10 else 25) + max(0, use_qty - 1) * 10 + extra_vig + overflow_vig
    vigor_gain = min(max(0, 100 - cur_vig), vig_cap_single, base_vig_gain)
    ref_trim_note = ''
    if bud_lv >= 6 and int(hp.get('refractory', 0) or 0) > 0:
        hp['refractory'] = max(0, int(hp.get('refractory', 0) or 0) - 1)
        ref_trim_note = '、不应期-1'
    usage = f'游戏回合{memory_round} - 使用{use_qty}份，宿主体力恢复{recovery}（亲密耐力+{vigor_gain}{ref_trim_note}）'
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
    hp['vigor'] = min(100, cur_vig + vigor_gain)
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
        if not save_store.usable_item(item) or item.get('giftable') is False:
            raise ValueError('该道具为个人消耗/不可转赠物品，不能交付给他人')
        cur_qty = max(1, int(item.get('quantity', 1)))
        req_qty = operation.get('quantity')
        give_qty = cur_qty if (req_qty is None or int(req_qty) >= cur_qty) else max(1, int(req_qty))
        # Pre-check wardrobe 48-item capacity before transferring wearable gift out of protagonist's bag!
        rec_name_pre = operation['recipient']
        is_wearable_gift = bool(rec_name_pre in save_store.HEROINES and save_store.infer_wardrobe_meta(item))
        if is_wearable_gift:
            box_chk = _get_heroine_wardrobe_box(state, rec_name_pre)
            if len(box_chk.get('owned') or []) + give_qty > WARDROBE_CAPACITY_LIMIT:
                return {
                    'code': code,
                    'item_id': operation['item_id'],
                    'item_name': item['name'],
                    'quantity': give_qty,
                    'recipient': rec_name_pre,
                    'wardrobe_added': False,
                    'wardrobe_full': True,
                    'wardrobe_full_reason': f"{rec_name_pre}的私人衣橱已满（{len(box_chk.get('owned') or [])}/{WARDROBE_CAPACITY_LIMIT} 件），请先整理衣橱后再赠新衣，原件已保留在行囊",
                    'wardrobe_equipped': False,
                    'wardrobe_slot': '',
                    'wardrobe_wear_deferred': '',
                }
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
        if is_wearable_gift:
            delivered['quantity'] = 1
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
            if wd_added:
                # Each copy has its own identity and history. Only one can be tried on now.
                for _ in range(give_qty - 1):
                    extra = dict(norm_deliv, id=_alloc_state_item_id(state['items']))
                    state['items']['delivered'].insert(0, extra)
                    add_owned_wardrobe_item(state, rec_name, extra, current_round=int(state.get('current_round') or 0))
                intl_blk = state.setdefault('intimate', save_store.default_intimate())
                att_map = intl_blk.setdefault('attire', {}).setdefault(rec_name, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
                glist = att_map.setdefault('gifted_items', [])
                if norm_deliv['name'] not in glist:
                    glist.append(norm_deliv['name'])
            if wd_added and bool(operation.get('wear_after')):
                cur_priv = str(((state.get('intimate') or {}).get('privacy')) or 'open_public')
                gate_w = evaluate_wardrobe_wear_gate(state, rec_name, wd_added, privacy=cur_priv, in_story=True)
                if operation.get('confirmed_worn') or gate_w.get('story_stance') in ('willing', 'flustered_comply'):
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
            elif wd_added and bool(operation.get('tried_on')):
                # Worn and taken off within the same scene: count 1 wear, keep in closet (not equipped), aura suspended
                wd_added['worn_count'] = int(wd_added.get('worn_count') or 0) + 1
                cur_r_tr = int(state.get('current_round') or 0)
                if cur_r_tr:
                    wd_added['last_worn_round'] = cur_r_tr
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
        if not save_store.usable_item(item) or cur_qty < 1:
            raise ValueError('该道具当前不可使用')
        mode = item.get('usage_mode', 'gift')
        target = str(operation.get('target') or '').strip()
        target_object = str(operation.get('target_object') or '').strip()
        if save_store.is_host_law_effect(item.get('system_effect', '')):
            target = '徐志北'
            target_object = ''
        if target_object:
            target_label = f"物件「{target_object}」" if target in ('', '徐志北', '自身') else f"{target}（{target_object}）"
        else:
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
        if not save_store.usable_item(item):
            raise ValueError('装置未持有或已过期')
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
        if save_store.effective_npc_location(state, '徐承邺') == place and '徐承邺' not in witnesses_here:
            witnesses_here.append('徐承邺')
        dev['status'] = '已部署'
        dev['location'] = place
        dev['spot'] = spot
        dev['target'] = '徐志北'
        dev['sub_location'] = str(state['intimate'].get('sub_location') or '')
        dev['hidden'] = hidden
        dev['installed_clock'] = clock_str.strip() if isinstance(clock_str, str) else ''
        dev_eff = str(dev.get('system_effect') or '').strip()
        is_camera_pro = dev_eff == 'deploy_device:camera_pro'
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
        if not save_store.device_channel(dev):
            raise ValueError('该装置无回收权限')
        if dev.get('location') != place:
            raise ValueError(f"须身处装置所在地（{dev.get('location')}）才能拆除回收")
        rec = copy.deepcopy(deployed.pop(idx))
        old_spot = rec.get('spot') or '原位'
        rec['status'] = '仓库中'
        rec['location'] = '随身'
        rec['spot'] = ''
        rec.pop('sub_location',None)
        rec.pop('offline_alert', None)
        rec['target'] = '未使用'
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
        if not save_store.device_channel(dev):
            raise ValueError('装置无可用检查权限')
        is_aroma_dev = (dev_eff == 'deploy_device:aroma')
        is_camera_pro = dev_eff == 'deploy_device:camera_pro'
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
        if ks.get('sealed') and act_type!='return_secret':
            raise ValueError('珍藏已封存')
        hp = intl.setdefault('host_phys', save_store.default_host_phys())
        seed_id_ret = ''
        if act_type == 'return_secret':
            ks_list.pop(idx)
            owner_ret = str(ks.get('owner') or '').strip()
            kname_ret = str(ks.get('name') or '').strip()
            src_wd_ret = ks.get('source_wardrobe_item')
            if owner_ret in save_store.HEROINES and isinstance(src_wd_ret, dict):
                wb_ret = _get_heroine_wardrobe_box(state, owner_ret)
                owned_ret = wb_ret.setdefault('owned', [])
                if not any(isinstance(x, dict) and (x.get('id') == src_wd_ret.get('id') or x.get('name') == src_wd_ret.get('name')) for x in owned_ret):
                    norm_back = save_store.normalize_wardrobe_owned_item(src_wd_ret, fallback_id=str(src_wd_ret.get('id') or 'WD-RET'))
                    if norm_back:
                        owned_ret.append(norm_back)
            h_code = _HEROINE_SEED_CODES.get(owner_ret)
            if h_code and kname_ret:
                seed_id_ret = f'SEED_KS_RETURN_{h_code}'
                dstate_op = state.setdefault('director', save_store.default_director())
                seed_entry_ret = {
                    'seed_id': seed_id_ret,
                    'summary': f'{owner_ret}私下发现曾不见的「{kname_ret}」悄然回到原处，折痕与微温余韵令她惊惶心虚',
                    'age': 0,
                }
                dstate_op.setdefault('keepsake_return_seeds', {})[owner_ret] = dict(seed_entry_ret)
                p_seeds = [
                    s for s in (dstate_op.get('pending_seeds') or [])
                    if isinstance(s, dict) and str(s.get('seed_id') or '') != seed_id_ret
                ]
                p_seeds.append(seed_entry_ret)
                dstate_op['pending_seeds'] = p_seeds[-3:]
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
        res_ks_op = {
            'code': code,
            'keepsake_id': ks_id,
            'action_type': act_type,
            'owner': ks.get('owner', ''),
            'name': ks.get('name', ''),
            'owner_aware': bool(ks.get('owner_aware')),
        }
        if seed_id_ret:
            res_ks_op['seed_id'] = seed_id_ret
        return res_ks_op
    raise ValueError('不支持的正式互动操作')


_WASH_OFF_TRACE_KINDS = frozenset({'潮红', '腿软潮红', '汗息', '衣领凌乱', '衣衫凌乱', '衣着凌乱', '发丝凌乱', '头发凌乱', '妆容微乱', '裙摆凌乱', '极敏余韵', '体液残留', '精液残痕', '水痕', '湿润水痕', '香气混杂'})
_LOCAL_WIPE_TRACE_KINDS = frozenset({'汗息', '水痕', '湿润水痕', '精液残痕', 'fluid', 'sweat'})
_TIDY_TRACE_KINDS = frozenset({'衣领凌乱', '衣衫凌乱', '衣着凌乱', '发丝凌乱', '头发凌乱', '妆容微乱', '裙摆凌乱'})
_ATTIRE_TIDY_RE = re.compile(
    r'整理[^\n。！？]{0,8}(?:衣|领|裙|衫|服|袖|肩带|着装|衣襟|衣摆|发丝|头发)|'
    r'(?:拉平|拉好|拉齐|拉正|拉上|拉拢|抚平|理平|理好|理顺|拢好|遮好)[^\n。！？]{0,8}(?:衣|领|裙|衫|服|袖|肩带|衣襟|睡裙|浴袍|开衫|发丝|头发)|'
    r'(?:把|将)[^\n。！？]{0,8}(?:衣|领|裙|衫|服|袖|肩带|衣襟|衣摆|发丝|头发|扣|纽扣|拉链)[^\n。！？]{0,6}(?:拉平|拉好|拉齐|拉正|拉上|抚平|理平|理好|理顺|拢好|整理|扣好|扣上|系好|穿好)|'
    r'(?:扣好|扣上|扣齐|系好|系上|拉上拉链)[^\n。！？]{0,8}(?:扣|纽扣|衬衫|腰带|衣带|丝带|衣领|裙)|'
    r'换(?:上|了|好|身|件|回)[^\n。！？]{0,10}(?:衣|裙|睡衣|睡裙|家居服|礼服|衬衫|干净|套)|'
    r'穿(?:好|回|上|齐|妥)[^\n。！？]{0,8}(?:衣|裙|裤|衫|服|内衣|睡衣|睡裙|外衣|外套)|'
    r'穿戴整齐|整理妥当|收拾妥当|衣冠整洁|把衣服穿好|把衣领理平|帮她(?:整理|换衣|穿好|扣好|拉好)'
)
_WASH_CLEAN_RE = re.compile(
    r'洗澡|冲澡|沐浴|淋浴|冲洗|冲了个澡|洗了个澡|洗完澡|冲完澡|洗漱|擦净|擦干|擦拭干净|擦了擦|轻擦|拭去|拭净|擦掉|湿巾|热毛巾|纸巾|手帕|'
    r'擦去[^\n。！？]{0,6}(?:汗|湿|水|痕|液)|洗去[^\n。！？]{0,6}(?:汗|湿|味|黏)'
)
_WASH_OBJECT_NOUN_RE = re.compile(
    r'桌子|桌面|桌上|杯子|水杯|茶杯|酒杯|碗|盘|碟|茶具|茶几|台面|流理台|地板|玻璃|镜子|镜面|窗户|画框|画布|画笔|沙发|'
    r'手机|屏幕|眼镜|钥匙|钢笔|衣袖|袖口|裙摆|裙子|裤脚|裤腿|外套|衬衫|衬衣'
)
_WASH_FUTURE_OR_PAST_RE = re.compile(
    r'等会儿|一会儿|待会儿|稍后|打算|准备|要去|想去|再去|先去|刚才|上午|早上|昨晚|昨夜|前天|那天|之前|早先|从前|当时'
)
_WASH_PRODUCT_OR_SCENT_ONLY_RE = re.compile(
    r'(?:拿着|拎着|递来|放着|摆着|买来|拆开)[^\n，。！？]{0,8}(?:沐浴露|沐浴乳|洗发水)|'
    r'一瓶(?:沐浴露|沐浴乳|洗发水)|'
    r'(?:带着|沾着|飘着|透着|散着|留着)[^\n，。！？]{0,14}(?:沐浴露|沐浴乳|洗发水|余香|水汽|皂香|奶香)'
)
_WASH_ACTIVE_FULL_RE = re.compile(
    r'(?:洗|冲)(?:了|过)(?:个|一(?:个|次)?)?[^\n，。！？]{0,6}澡|'
    r'(?:正在|已经|彻底)?(?:淋浴|冲洗(?:全身|身体|身子|干净))|'
    r'(?<!一瓶)(?<!瓶)(?<!用)(?<!带)沐浴(?!露|乳|液|球|巾|盐|完|香|后(?:的)?[^\n，。！？]{0,8}(?:香|味|气味|余香|水汽|光泽))|'
    r'洗漱(?:完|完毕|好|了)'
)
_WASH_EXIT_RE = re.compile(r'(?:刚)?(?:洗完|冲完|沐浴完)(?:了)?(?:个)?澡?')
_WASH_POST_MOD_RE = re.compile(r'^的[^\n，。！？]{0,12}(?:香|味|气味|余香|水汽|沐浴露|沐浴乳|光泽|暖|发|湿气|微潮)')
_WASH_GO_BATH_RE = re.compile(r'(?:走进|进了|在)浴室(?:里)?(?:彻底)?(?:洗澡|冲澡|淋浴)')
_WASH_MSG_COMPLETED_RE = re.compile(r'出来|走出|擦干|换好|裹着浴巾|披着浴袍|洗完|冲完')
_WASH_WIPE_VERB_RE = re.compile(r'擦净|擦干|擦拭干净|擦去|洗去|擦了擦|轻擦(?!过)|拭去|拭净|擦掉')
_WASH_WIPE_STRONG_RE = re.compile(r'擦净|擦干|擦拭干净|擦去|洗去|拭去|拭净|擦掉')
_WASH_WIPE_SOFT_RE = re.compile(r'擦了擦|轻擦(?!过)')
_WASH_WIPE_TOOL_OR_FLUID_RE = re.compile(r'湿巾|热毛巾|毛巾|纸巾|手帕|帕子|浴巾|纱布|水痕|湿痕|汗|液|渍|残痕|白浊|黏腻|粘腻')
_WASH_WIPE_BODY_TARGET_RE = re.compile(r'水痕|湿痕|汗|液|渍|腿|脚|踝|颈|脖|锁骨|胸|腰|腹|背|肩|臀|耳|颊|脸|唇|腕|身')
_WASH_WIPE_HOST_TARGET_RE = re.compile(
    r'(?:擦净|擦干|擦拭干净|擦去|洗去|擦了擦|轻擦(?!过)|拭去|拭净|擦掉)(?:了)?(?:徐志北|你|我)|'
    r'(?:徐志北|你|我)(?:的)?(?:汗|水痕|湿痕|液|渍|额|脸|颈|脖|唇|身|腿|胸|肩|背)'
)


def _classify_clean_clause(clause, full_msg_clean, subject, owner):
    """Distinguish full-body bathing ('wash' / 'wash_exit') from local body wiping ('local_wipe'),
    excluding scent modifiers, bath products, object wiping, future/past intent, host targets, and non-subject bystanders."""
    if not clause or not _WASH_CLEAN_RE.search(clause):
        return ''
    if subject and subject != owner:
        if subject != _HOST:
            return ''
    if _WASH_FUTURE_OR_PAST_RE.search(clause) or _WASH_PRODUCT_OR_SCENT_ONLY_RE.search(clause):
        return ''
    if subject == owner:
        m_exit = _WASH_EXIT_RE.search(clause)
        if m_exit:
            if not _WASH_POST_MOD_RE.match(clause[m_exit.end():]):
                return 'wash_exit'
            return ''
        if _WASH_ACTIVE_FULL_RE.search(clause):
            return 'wash'
        if _WASH_GO_BATH_RE.search(clause) and _WASH_MSG_COMPLETED_RE.search(full_msg_clean or ''):
            return 'wash'
    if (
        (_WASH_WIPE_STRONG_RE.search(clause) or (_WASH_WIPE_SOFT_RE.search(clause) and _WASH_WIPE_TOOL_OR_FLUID_RE.search(clause)))
        and _WASH_WIPE_BODY_TARGET_RE.search(clause)
        and not _WASH_OBJECT_NOUN_RE.search(clause)
        and not _WASH_WIPE_HOST_TARGET_RE.search(clause)
    ):
        if subject == _HOST and re.search(r'自己(?:的)?(?:汗|水痕|湿痕|液|渍|痕迹|腿|脚|颈|锁骨|身|脸|手|腕|唇)', clause):
            return ''
        return 'local_wipe'
    return ''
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


def vigor_loads(state, costs, active_cast):
    """Base effort for the next beat. Release and edge costs are conditional."""
    level = save_store.compute_host_stamina_profile(state)['endure_level']
    focus = bool(collect_domain_buff_bonuses(state, active_cast=list(active_cast))['mental_host'])
    def drain(k):
        n = costs[k]
        return max(1, ((n+1)//2 if level>=2 else n) - int(focus))
    return {tier:drain(tier) for tier in 'ABC'}


def release_fact(row):
    text = row['evidence']
    clean_t = _PEAK_HARMLESS_MOD_RE.sub('', text)
    return bool(row['kind']=='touch' and row['result']=='confirmed' and row.get('eligible',True)
                and row.get('stim') in ('core','service','external') and not _NOT_FACT.search(clean_t)
                and not re.search(r'忍住(?:没|不|了)?|没(?:有)?(?:射|释放|内射|中出|外射|口爆|灌进|灌入|灌满|注入)|未(?:射|释放|内射|中出|外射|口爆|灌进|灌入|灌满|注入)|不(?:射|释放|内射|中出|外射|口爆|灌进|灌入|灌满|注入)|将要|差点|险些|快要|准备|之前|即将|想要|差一|避免', clean_t)
                and (
                    bool(_MALE_EXTERNAL_RELEASE_RE.search(text))
                    or bool(re.search(
                        r'内射|中出|外射|口爆|射出|射进|射入|射在|喷洒在|喷射|激射|浇在|浇洒在|洒在|泼洒在|溅洒在|射满|释放了|'
                        r'(?:灌进|灌入|灌满|倾泻进|倾泻入|注入|涌入)[^\n。！？]{0,18}(?:体内|深处|里面|里头|子宫|花心|花穴|花径|小穴|穴口|穴内|穴里|穴心|宫口|嫩逼|骚逼|蜜穴|肉穴|淫穴|泥泞|口腔|口中|嘴里|喉咙)|'
                        r'(?:精液|白浊|滚烫热流|滚烫浊液|炽热浊流|浓精)[^\n。！？]{0,14}(?:喷涌|喷射|射出|射入|射进|倾泻|涌入|灌进|灌入|灌满|尽数)',
                        text,
                    ))
                ))


def slow_beat(text):
    """A pace request affects only the current controllable increase."""
    return bool(re.search(
        r'(?<!不)(?<!别)(?<!无需)(?<!不要)(?<!不用)(?<!不再)(?<!不想)'
        r'(?:维持(?:此刻|现状|临界|并微调|这个节奏|原来的节奏|节奏|(?=$|[，。 ）]))'
        r'|保持(?:此刻|临界|这个节奏|当前节奏)|继续蓄势|慢一点|放慢节奏|放慢半拍|先不加速'
        r'|悬停(?:折磨|临界)?|吊着.{0,8}呼吸|不肯轻易给个痛快|稳住当下贴合的节奏'
        r'|临界边缘.{0,6}(?:放慢|停住|吊着))',
        str(text or ''),
    ))


def break_pace(state):
    intl = state['intimate']
    intl['retention_used'] = []
    for h in save_store.HEROINES:
        intl['withdrawal_tracker'][h] = {'armed':False,'turns':0}
        state['mechanics']['c_streak'][h] = {'tier':'','count':0}
        state['counters']['空耗_连续未纾解_'+h] = 0
    for key in state['counters']:
        if key.startswith('破局_'):
            state['counters'][key] = 0
    state['director']['calm_streak'] = 0
    state['director']['sensual_drought'] = 0
    intl['session_participants'] = []


_ROOM_ROOT_RE = re.compile(
    r'((?:沈知韫|苏婉青|徐念薇|楼上|楼下|一楼|二楼|三楼|四楼|五楼|顶层|主楼|东侧|西侧|总裁|秘书)?'
    r'(?:董事长办公室|总裁办公室|办公室|主卧|次卧|客卧|卧室|书房|画室|工作室|客厅|偏厅|正厅|餐厅|饭厅|茶室|浴室|卫生间|洗手间|露台|阳台|厨房|车内|后座))'
)
_OUTSIDE_ROOM_CUE_RE = re.compile(r'门外|走廊|楼梯|梯口')


def _room_root_of_sub_location(sub: str) -> str:
    matches = list(_ROOM_ROOT_RE.finditer(str(sub or '').strip()))
    return matches[-1].group(1) if matches else ''


def pace_interruption(intl, room, prose, moved=False, sub_location=''):
    old = set(intl.get('present_actors') or ())
    participants_known = old | set(intl.get('session_participants') or ()) | set(room or ())
    known = bool(old or intl.get('room_confirmed'))
    changes = known and set(room) != old
    old_sub = str(intl.get('sub_location') or '').strip()
    new_sub = str(sub_location or '').strip()
    _outside_mismatch = bool(_OUTSIDE_ROOM_CUE_RE.search(old_sub)) != bool(_OUTSIDE_ROOM_CUE_RE.search(new_sub))
    same_room_shift = bool(
        old_sub and new_sub and old_sub != new_sub
        and not moved and (not known or old <= set(room))
        and not _outside_mismatch
        and _room_root_of_sub_location(old_sub)
        and _room_root_of_sub_location(old_sub) == _room_root_of_sub_location(new_sub)
    )
    shift = bool(new_sub and old_sub and new_sub != old_sub and not same_room_shift)
    lines = [
        t for t in re.split(r'[，,。；;！!\n]', prose or '')
        if not _NOT_FACT.search(t)
        and not re.search(r'“|「|[没未不]有?人|无人|没响|未响|没(?:有)?(?:走进|进门|进来|闯入|离开|走出|打断)|未(?:走进|进门|进来|离开|打断)', t)
    ]
    def _is_outsider_entry(t):
        m = re.search(r'(有人|旁人|秘书|助理|徐承邺|沈知韫|苏婉青|徐念薇)(?:突然|忽然|猛地|推门|径直|快步){0,2}(?:进来|走进房|进了屋|闯入|闯进|进门)', t)
        if not m:
            return False
        who = m.group(1)
        if who in save_store.HEROINES and who in participants_known:
            return False
        return True
    entry = bool((known and (old or intl.get('scene_active')) and set(room)-old) or any(_is_outsider_entry(t) for t in lines))
    call = any(re.search(r'(?:电话|手机)(?:突然|忽然|又)?响|来电打断|接起电话|接了个电话', t) for t in lines)
    knock = any(
        not re.search(r'远去|走远|离去|消失|散去|归于安静|静了下来', t)
        and re.search(
            r'(?:门铃|敲门声?)(?:突然|忽然|又)?响|'
            r'(?:门外|门廊|门边).{0,8}(?:敲门|脚步声|说话声|走近|有人经过|传来.{0,4}(?:敲门|脚步))|'
            r'走廊.{0,8}(?:脚步声|敲门)|一阵(?:急促|轻缓)?的?敲门|传来.{0,4}敲门声',
            t,
        )
        for t in lines
    )
    leave = any(re.search(
        r'(?:徐志北|我|你|她|徐念薇|沈知韫|苏婉青)(?:转身|起身|随后|迈步|快步|径直|推门)?'
        r'(?:走出(?:了)?(?:房间|书房|卧室|客厅|门|画室|工作室)|出了(?:房间|书房|卧室|门|画室|工作室)|'
        r'离开(?:了)?(?:房间|书房|卧室|客厅|画室|工作室)|推门出去|下了?楼|上楼回房|回到?(?:自己)?房里?|离场)',
        t,
    ) for t in lines)
    return 'entry' if entry and not moved else 'leave' if moved or changes or shift or leave else 'call' if call else 'knock' if knock else ''


def interrupt_facts(intl, room, messages, facts, moved=False, sub_location=''):
    boundary = None
    interruption = ''
    base_present = list(intl.get('present_actors') or ())
    # 严禁将回合后 room（可能含本幕新闯入者）并入 session_participants，防止掩盖正文闯入句
    base_intl_ctx = {
        'present_actors': base_present,
        'session_participants': list(intl.get('session_participants') or ()),
    }
    for idx,msg in enumerate(messages):
        if msg.get('kind') not in ('narration','action'):
            continue
        text = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"|\[[^\]]*\]|<[^>]*>',lambda m:' '*len(m[0]),msg['text'])
        for clause in re.finditer(r'[^，,。；;！!\n]+',text):
            cause = pace_interruption(base_intl_ctx, base_present, clause[0])
            if cause:
                boundary = boundary or (idx,clause.start())
                if cause=='entry' or (cause=='leave' and interruption!='entry') or not interruption:
                    interruption = cause
    change = pace_interruption(intl,room,'',moved,sub_location)
    if change:
        if interruption!='entry' and change=='entry' and intl.get('scene_active'):
            boundary = (0,0)
        if interruption!='entry' or moved:
            interruption = change
    if boundary is not None:
        for row in facts:
            if (row['kind'] in ('touch','peak','sense') and row['message_index'] is not None
                    and (row['message_index'],row.get('offset',0))>=boundary):
                row.update(result='blocked',occurred=False,eligible=False)
    return interruption


def wet_cloth_facts(facts, name):
    return [r for r in facts if r['kind'] in ('wet_cloth','cover_cloth','dry_cloth','see_cloth') and r['heroine']==name and r['occurred']]


_EXPLICIT_EXPOSED_TRACE_KINDS = frozenset({'吻痕', '红痕', '指印', '咬痕', '勒痕', '精液残痕'})
_PUBLIC_HALL_SUB_RE = re.compile(r'客厅|餐厅|饭厅|大厅|门厅|走廊|茶室|前厅')
_DOOR_LOCKED_PROSE_RE = re.compile(r'反锁|落锁|锁上门|锁好门|锁死|扣上锁|门锁咔哒')
_AUDIBLE_NOISE_PROSE_RE = re.compile(r'喘息|娇喘|呻吟|水声|拍打|撞击|声响|动静|低呼|轻哼|床架|桌腿|门外|隔墙|压抑.{0,4}声')
_IH_SPECULATION_NEG_RE = re.compile(r'猜测|以为|怀疑只是|假设|如果|假如|假装|没听到|未听到|没看见|未曾看到|未曾察觉|并未发现')
_IH_LV1_CUE_RE = re.compile(
    r'隔墙|门外|门缝|听见|听到|动静|喘息|低语|水声|异响|瞥见|注意到|皱眉|打量|'
    r'目光.{0,10}(?:锁骨|颈|衣领|红痕|吻痕|裙摆|脸色|神色)|眼神异样|衣领微乱|神色有异'
)
_IH_LV2_WITNESS_RE = re.compile(
    r'(?:亲眼|当场|推门|撞见|撞破|目睹|看清|看见|识破|盯住).{0,16}'
    r'(?:接吻|亲吻|拥抱|贴近|纠缠|压在|裸|半褪|衣衫不整|吻痕|红痕|指印|精液|白浊|亲密|私情|腿间|胸口|怀里)'
)
_IH_LV3_COVER_RE = re.compile(
    r'不告诉承邺|不会告诉|替你瞒着|帮你瞒着|替你们瞒着|不会说出去|帮你圆场|替你打掩护|'
    r'守口如瓶|心照不宣|睁一只眼闭一只眼|当做没看见|绝不外泄|彼此保密|答应替.{0,6}保密|我替你遮掩'
)
_IH_LV3_NEG_RE = re.compile(r'不会替你|绝不保密|不可能瞒着|休想|威胁|逼迫|[？?]')
_IH_LV1_EXCUSE_RE = re.compile(
    r'圆场|解释|打消疑虑|松了口气|不再多问|信以为真|转移话题|随口应付|敷衍过去|'
    r'只是.{0,10}(?:汇报|商量|处理|找东西|碰巧|烫到|过敏|拿文件|对账|看画稿)'
)
_IH_LV1_EXCUSE_FAIL_RE = re.compile(r'不信|拆穿|没信|冷笑|根本不相信|更加怀疑|并不买账')
_KS_OWNER_AWARE_SEE_RE = re.compile(
    r'看见|看到|瞥见|认出|发现|接过|拿回|盯住|瞪大眼|脸色一变|惊愕|僵住|认得|正是自己|那件贴身|从.{0,6}掏出|亮出|递到.{0,4}眼前'
)
_KS_OWNER_AWARE_NEG_RE = re.compile(r'没看见|未曾看到|并未认出|没发现|没注意到|毫无察觉|假装|如果|假如')
_KS_KIND_WORDS = {
    'panties': ('内裤', '底裤', '小裤', '蕾丝'),
    'stockings': ('丝袜', '黑丝', '长袜', '袜子'),
    'bra': ('内衣', '文胸', '胸衣', '抹胸'),
    'nightwear': ('睡裙', '睡衣', '真丝裙', '吊带裙'),
    'accessory': ('发圈', '丝带', '发带', '贴身', '耳环', '手帕'),
}


def _verify_inter_heroine_delta(pair, delta, cur_lv, *, prose_text, room, building_cast, traces, noise_risk, zone_silence):
    """Evidence-verified bidirectional transition for Stage 2 inter_heroine_deltas."""
    if pair not in save_store.INTER_HEROINE_PAIRS or delta not in (-1, 1):
        return cur_lv
    observer, target = pair.split('->', 1)
    if observer == target:
        return cur_lv
    bldg = set(building_cast or room)
    prose = str(prose_text or '').strip()
    obs_short = observer[1:]
    tgt_short = target[1:]
    if delta == 1:
        if cur_lv == 0:
            if target not in room or observer not in bldg:
                return cur_lv
            if noise_risk >= 70 and not zone_silence:
                return 1
            if not prose:
                return cur_lv
            if observer in room:
                vis_exp = any(
                    t.get('visible', True) and t.get('kind') in _EXPLICIT_EXPOSED_TRACE_KINDS
                    for t in (traces.get(target) or ())
                )
                if vis_exp and re.search(r'目光|视线|瞥见|注意到|盯着|扫过|落在|打量|皱眉', prose) and not _IH_SPECULATION_NEG_RE.search(prose):
                    return 1
            sents_lv0 = [s.strip() for s in re.split(r'[。；;！!\n]+', prose) if s.strip()]
            _ih_visual_only_re = re.compile(r'门缝|瞥见|注意到|皱眉|打量|目光.{0,10}(?:锁骨|颈|衣领|红痕|吻痕|裙摆|脸色|神色)|眼神异样|衣领微乱|神色有异')
            _ih_perceive_re = re.compile(r'隔墙|门外|门缝|听见|听到|瞥见|注意到|皱眉|打量|目光.{0,10}(?:锁骨|颈|衣领|红痕|吻痕|裙摆|脸色|神色)|眼神异样|神色有异')
            for i_s0 in range(len(sents_lv0)):
                s_a = sents_lv0[i_s0]
                if (observer in s_a or obs_short in s_a) and not _IH_SPECULATION_NEG_RE.search(s_a):
                    cue_re_a = _ih_visual_only_re if (observer not in room and zone_silence) else _IH_LV1_CUE_RE
                    if cue_re_a.search(s_a):
                        return 1
                if i_s0 + 1 < len(sents_lv0):
                    s_b = sents_lv0[i_s0 + 1]
                    win_s0 = s_a + '。' + s_b
                    if (observer in win_s0 or obs_short in win_s0) and not _IH_SPECULATION_NEG_RE.search(win_s0):
                        # 跨句滑窗须见明确察觉/视觉线索（且场外遇静音结界禁纯声音穿透），防止拼凑「场外背景句 + 室内喘息句」
                        cross_re = _ih_visual_only_re if (observer not in room and zone_silence) else _ih_perceive_re
                        if cross_re.search(win_s0):
                            return 1
            return cur_lv
        if cur_lv == 1:
            # Allow door-crack / bursting-in witnessing when observer is in the same building
            if target not in room or observer not in bldg or not prose:
                return cur_lv
            sents = [s.strip() for s in re.split(r'[。；;！!\n]+', prose) if s.strip()]
            for i in range(len(sents)):
                win = '。'.join(sents[i:i + 2])
                if (observer in win or obs_short in win) and _IH_LV2_WITNESS_RE.search(win) and not _IH_SPECULATION_NEG_RE.search(win):
                    return 2
            return cur_lv
        if cur_lv == 2:
            # Allow both same-room complicity AND 1-on-1 private pact with observer discussing target
            if observer not in room or not prose:
                return cur_lv
            if target not in room and (target not in prose and tgt_short not in prose):
                return cur_lv
            sents = [s.strip() for s in re.split(r'[。；;！!\n]+', prose) if s.strip()]
            for i in range(len(sents)):
                win = '。'.join(sents[i:i + 2])
                if (observer in win or obs_short in win) and _IH_LV3_COVER_RE.search(win) and not _IH_LV3_NEG_RE.search(win):
                    return 3
            return cur_lv
        return cur_lv
    # delta == -1: strictly 1 -> 0 only (observer must hear the excuse in-room; target need not be present); NEVER downgrade confirmed Lv.2/3
    if cur_lv == 1 and observer in room and prose:
        sents = [s.strip() for s in re.split(r'[。；;！!\n]+', prose) if s.strip()]
        for i in range(len(sents)):
            win = '。'.join(sents[i:i + 2])
            if _IH_LV1_EXCUSE_RE.search(win) and not _IH_LV1_EXCUSE_FAIL_RE.search(win):
                return 0
    return cur_lv


def _verify_keepsake_owner_aware(ks, prose_text, in_room_set):
    """Tolerant 2-sentence verification that keepsake owner actually saw/recognized the item in-room."""
    owner = str(ks.get('owner') or '').strip()
    if owner not in in_room_set or not prose_text:
        return False
    kname = str(ks.get('name') or '').strip()
    kind = str(ks.get('kind') or 'panties').strip()
    core_tokens = [kname] if kname else []
    if len(kname) >= 3:
        core_tokens.append(kname[-2:])
    core_tokens.extend(_KS_KIND_WORDS.get(kind, ()))
    core_tokens = [t for t in dict.fromkeys(core_tokens) if len(t) >= 2]
    if not core_tokens:
        return False
    sents = [s.strip() for s in re.split(r'[。；;！!\n]+', str(prose_text)) if s.strip()]
    owner_short = owner[1:]
    for i in range(len(sents)):
        win = '。'.join(sents[i:i + 2])
        if _KS_OWNER_AWARE_NEG_RE.search(win):
            continue
        if not any(tok in win for tok in core_tokens):
            continue
        if (owner in win or owner_short in win or '她' in win) and _KS_OWNER_AWARE_SEE_RE.search(win):
            return True
    return False


def advance_intimate_state(state, events, *, scene_state=None, active_cast=None, building_cast=None,
                           sleep_kind='none', location_changed=False, category='A', host_charm=None,
                           prose_text='', player_input='', clock_str='', location='', elapsed_hours=0,
                           operation=None, vigor_costs=None, body_acts=None,
                           charm_gained_this_turn=False,
                           physiology_map=None, director_category='',
                           prev_present_actors=None, calc_notes_out=None, facts=None, beat_levels=None, interruption=None,
                           beat_buffs=None, prior_panels=None, elapsed_minutes=0, prev_washed=None, consent_map=None,
                           beat_steps=1, climax_held_targets=None, climax_heroines=None,
                           wager_verdicts=None, charm_bt_heroines=None,
                           pre_micro_states=None, extra_adrenaline_sources=None,
                           after_room=None, host_release_msg_idx=None):
    """Deterministically advance save_state['intimate'] (privacy/stealth/attire/traces/inter_heroine/host_phys/body_dev/keepsakes/session beats & device risk)."""
    intl = state.setdefault('intimate', save_store.default_intimate())
    intl.setdefault('wardrobe', save_store.default_wardrobe())
    prev_held_set = {h for h in (intl.get('climax_held_targets') or ()) if h in save_store.HEROINES}
    sag_map_init = intl.setdefault('synced_afterglow', {h: 0 for h in save_store.HEROINES})
    prev_sag_map = {h: max(0, min(2, int(sag_map_init.get(h, 0) or 0))) for h in save_store.HEROINES}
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
    if facts is None:
        cast = active_cast if active_cast is not None else intl.get('present_actors')
        facts = action_facts([dict(kind='narration',text=prose_text)],cast,player_input=player_input)
        for row in facts:
            if row['kind']=='touch':
                row['eligible'] = permitted_contact(row,category,was_scene_active)
    stopped = {r['heroine'] for r in facts if is_terminating_stop(r)}
    current_room = set(active_cast if active_cast is not None else intl.get('present_actors') or ())
    if interruption is None:
        interruption = interrupt_facts(intl,current_room,[dict(kind='narration',text=prose_text or '')],facts,location_changed,(scene_state or {}).get('sub_location'))
    previous_partners = set(intl.get('session_participants') or ())
    used = set(intl.get('retention_used') or ())
    carried = {h for h,r in intl.get('withdrawal_tracker',{}).items() if r.get('turns')}
    slow = slow_beat(player_input)
    touches = [r for r in facts if r['kind']=='touch' and r['result']=='confirmed']
    care = {r['heroine']: r['result'] for r in facts if r['kind']=='care'}
    _bd_zone_limit = 3 if int(beat_steps or 1) >= 3 else MAX_BODY_ACTS_PER_TURN
    body_acts = infer_body_acts_from_prose('', events, body_acts or (scene_state or {}).get('body_acts'), facts=facts, limit=_bd_zone_limit)
    body_credits = []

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

    # 1. 自然递减旧痕迹（快连拍按 beat_steps 精算衰减）
    step_n = max(1, int(beat_steps or 1))
    for hname in save_store.HEROINES:
        kept = []
        for tr in (intl.get('traces') or {}).get(hname) or []:
            rem = int(tr.get('turns') or 0) - step_n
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
        intl['session_intimate_aff'] = {h: 0 for h in save_store.HEROINES}
        intl['climax_held_targets'] = []
        intl['synced_afterglow'] = {h: 0 for h in save_store.HEROINES}
        intl['session_charm_gained'] = False
        intl['session_econ_climax_paid'] = False
        hp['session_releases'] = 0
        intl['noise_risk'] = 0
        intl['privacy'] = 'open_public'
        intl['sub_location'] = ''
        intl['present_actors'] = []
        intl['room_confirmed'] = False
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
            if isinstance(ks, dict) and ks.get('condition') in ('fresh_warm', 'stained_damp'):
                ks['condition'] = 'faded'
    elif location_changed:
        intl['scene_active'] = False
        intl['session_beats'] = 0
        intl['session_orgasms'] = {h: 0 for h in save_store.HEROINES}
        intl['session_intimate_aff'] = {h: 0 for h in save_store.HEROINES}
        intl['climax_held_targets'] = []
        intl['session_charm_gained'] = False
        intl['session_econ_climax_paid'] = False
        hp['session_releases'] = 0
        intl['noise_risk'] = 0
        intl['privacy'] = 'open_public'
        intl['sub_location'] = ''
        intl['present_actors'] = []
        intl['room_confirmed'] = False
        keep_override = bool(_KEEP_WARDROBE_OVERRIDE_RE.search(str(player_input or '')))
        moved_scope_h = (set(active_cast or ()) | prev_present_set) & set(save_store.HEROINES)
        accompanying_h = set(active_cast or ()) & set(save_store.HEROINES)
        for hname in sorted(moved_scope_h):
            att = intl.setdefault('attire', {}).setdefault(hname, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
            if att.get('state') in ('disheveled', 'half_undressed', 'nude'):
                att['state'] = 'neat'
            elif att.get('state') == 'wet' and not keep_override and hname in accompanying_h:
                att['state'] = 'disheveled'
            wbox = _get_heroine_wardrobe_box(state, hname)
            for s in save_store.WARDROBE_SLOTS:
                if wbox['slot_state'].get(s) != 'torn':
                    wbox['slot_state'][s] = 'intact'
            if not keep_override and hname in accompanying_h:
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
                next_tr_move = []
                for t in tr_arr:
                    tk_m = str((t or {}).get('kind') or '')
                    if tk_m in _TIDY_TRACE_KINDS:
                        continue
                    if (not keep_override) and hname in accompanying_h and tk_m == '精液残痕':
                        rem_s = int((t or {}).get('turns') or 0) - 2
                        if rem_s > 0:
                            next_tr_move.append({**t, 'turns': rem_s})
                        continue
                    next_tr_move.append(t)
                intl['traces'][hname] = next_tr_move

    # 3. 依据本轮事件判定亲密进行态、宿主释放、肾上腺素与自动身体余韵痕迹
    intimate_shame_tags = {_event_tag('SHAME_02'), _event_tag('SHAME_03'), _event_tag('SHAME_04'), _event_tag('SHAME_06'), _event_tag('SHAME_07')}
    ds04_tag = _event_tag('DS_04')
    intimate_ds_core_tags = {_event_tag('DS_06'), _event_tag('DS_07'), _event_tag('DS_14'), _event_tag('DS_15'), _event_tag('DS_16'), _event_tag('DS_17')}
    intimate_ds_tags = intimate_ds_core_tags | {ds04_tag}
    climax_tag = _event_tag('DS_17')
    creampie_tags = {_event_tag('SHAME_06'), _event_tag('SHAME_07')}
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
            intl['total_orgasms'][hname] += 1
            intl.setdefault('session_orgasms', {})[hname] = int(intl.get('session_orgasms', {}).get(hname, 0) or 0) + 1
            _upsert_trace(hname, '极敏余韵', '绝顶后神经仍处于高敏酥麻状态，轻触易再失守', 3, visible=False)
            _upsert_trace(hname, '腿软潮红', '眼尾与锁骨尚留潮红，呼吸微促步履发软', 3, visible=True)
        if stags & creampie_tags:
            _upsert_trace(hname, '体液残留', '体内温热未散，起身走动时偶有湿滑失守感', 6, visible=False)

    # 4. 合并 Stage 2 校验后的 scene_state 增量
    ss = scene_state if isinstance(scene_state, dict) else {}
    released_with = {r['heroine'] for r in touches if release_fact(r)} & current_room
    ss_host_release = bool(ss.get('host_release') is True)
    _hard_stops_rel = [
        r for r in (facts or ())
        if is_terminating_stop(r) and r.get('occurred')
    ]
    _rel_ev_indices = [
        r['message_index'] for r in touches
        if release_fact(r) and isinstance(r.get('message_index'), int)
    ]
    _stop_blocks_ss_release = False
    if _hard_stops_rel:
        _earliest_rel_i = None
        if _rel_ev_indices:
            _earliest_rel_i = min(_rel_ev_indices)
        elif isinstance(host_release_msg_idx, int):
            _earliest_rel_i = host_release_msg_idx
        if _earliest_rel_i is not None:
            _stop_blocks_ss_release = any(
                r.get('message_index') is None or int(r['message_index']) <= _earliest_rel_i
                for r in _hard_stops_rel
            )
        else:
            # 无早于 stop 的释放消息索引时保守拦截（彻底杜绝「msg[1]停手→msg[2]强射」绕过，同时保 A6 直调兼容）
            _stop_blocks_ss_release = True
    can_accept_ss_release = bool(
        ss_host_release
        and not _stop_blocks_ss_release
        and (was_scene_active or triggered_intimate or str(category or '').upper() == 'C' or bool(ss.get('intimate_active')))
    )
    if can_accept_ss_release and not released_with:
        dep_ev_rel = (events or {}).get('depravity_events') or {}
        rel_event_tags = {_event_tag('SHAME_05'), _event_tag('SHAME_06'), _event_tag('SHAME_07')}
        dep01_rel_tag = _event_tag('DEPRAVITY_01')
        by_tags = {
            h for h in current_room
            if h in save_store.HEROINES and (
                bool(set(shame_ev.get(h) or ()) & rel_event_tags)
                or (dep01_rel_tag in (dep_ev_rel.get(h) or ()))
            )
        }
        by_touch = {
            r['heroine'] for r in touches
            if r.get('heroine') in current_room and r.get('stim') in ('core', 'service', 'external')
        }
        by_sess = {h for h in (intl.get('session_participants') or ()) if h in current_room and h in save_store.HEROINES}
        room_heroines_rel = [h for h in current_room if h in save_store.HEROINES]
        released_with = by_tags or by_touch or by_sess or (set(room_heroines_rel) if len(room_heroines_rel) == 1 else set())
    host_released = bool(released_with) or can_accept_ss_release
    if isinstance(ss.get('sub_location'), str) and ss['sub_location'].strip():
        intl['sub_location'] = ss['sub_location'].strip()[:48]
    if isinstance(ss.get('present_actors'), list):
        valid_pool = set(active_cast or ()) | set(building_cast or ())
        cleaned_pa = [a for a in ss['present_actors'] if isinstance(a, str) and (not valid_pool or a in valid_pool)]
        canon_order = list(dict.fromkeys([*(active_cast or ()), *(building_cast or ())]))
        if canon_order:
            cleaned_set = set(cleaned_pa)
            ordered_pa = [a for a in canon_order if a in cleaned_set]
            for a in cleaned_pa:
                if a not in ordered_pa:
                    ordered_pa.append(a)
            intl['present_actors'] = ordered_pa
        else:
            intl['present_actors'] = list(dict.fromkeys(cleaned_pa))
        intl['room_confirmed'] = True
    prev_privacy_before_ss = str(intl.get('privacy') or 'open_public')
    eff_room_priv = (
        set(intl.get('present_actors') or ())
        if isinstance(ss.get('present_actors'), list)
        else (set(intl.get('present_actors') or ()) | set(current_room or ()))
    )
    if interruption=='entry' or (interruption=='leave' and not ss.get('privacy')):
        intl['privacy'] = 'open_public'
    elif ss.get('privacy') in save_store.PRIVACY_LEVELS:
        intl['privacy'] = ss['privacy']
    # privacy 防漂移校验：徐承邺在场严禁反锁私密；公共厅区（含1v1新切入）无反锁描写降为半开放
    if intl.get('privacy') == 'locked_private':
        if '徐承邺' in eff_room_priv:
            sub_now_p = str(intl.get('sub_location') or '')
            intl['privacy'] = 'open_public' if _PUBLIC_HALL_SUB_RE.search(sub_now_p) else 'semi_open'
            _append_calc_note(calc_notes_out, 'stealth', '', '徐承邺在场不可维持反锁私密，空间隐私自动校正', 'info')
        else:
            room_h_priv = [h for h in eff_room_priv if h in save_store.HEROINES]
            sub_now_p = str(intl.get('sub_location') or '')
            ih_priv_chk = intl.get('inter_heroine') or {}
            all_complicit_p = (
                len(room_h_priv) >= 2
                and all(
                    int(ih_priv_chk.get(f'{a}->{b}', 0) or 0) >= 3
                    for a in room_h_priv for b in room_h_priv if a != b
                )
            )
            has_lock_cue = bool(_DOOR_LOCKED_PROSE_RE.search(str(prose_text or '') + ' ' + str(player_input or '')))
            if len(room_h_priv) >= 2 and _PUBLIC_HALL_SUB_RE.search(sub_now_p) and not all_complicit_p and not has_lock_cue:
                intl['privacy'] = 'semi_open'
                _append_calc_note(calc_notes_out, 'stealth', '', '公共区域多人且未反锁，空间隐私自动校正为虚掩半开放', 'info')
            elif (
                len(room_h_priv) == 1
                and prev_privacy_before_ss != 'locked_private'
                and ss.get('privacy') == 'locked_private'
                and _PUBLIC_HALL_SUB_RE.search(sub_now_p)
                and str(prose_text or '').strip()
                and not has_lock_cue
            ):
                intl['privacy'] = 'semi_open'
                _append_calc_note(calc_notes_out, 'stealth', '', '公共区域未交代反锁或闭门，空间隐私自动校正为虚掩半开放', 'info')
    enforce_present_phys = (active_cast is not None) or (building_cast is not None)
    # 离场拍（如 seq=83 主角出门后 ss['present_actors']=[]）仍允许本拍实际参与者 current_room 落实离场前整衣/痕迹更新
    present_phys_heroines = {a for a in (eff_room_priv | set(current_room or ())) if a in save_store.HEROINES}
    prose_phys_blob = str(prose_text or '')

    def _actor_present_for_phys_mutation(hname_chk):
        if not enforce_present_phys:
            return True
        return hname_chk in present_phys_heroines

    _PROSE_HEROINE_ALIASES = {
        '沈知韫': ('沈知韫', '知韫', '沈董', '董事长', '母亲', '妈'),
        '苏婉青': ('苏婉青', '婉青', '嫂子', '嫂嫂', '少奶奶', '苏女士'),
        '徐念薇': ('徐念薇', '念薇', '二姐', '姐姐', '二小姐', '徐小姐'),
    }

    def _actor_mentioned_in_prose(hname_chk):
        if not prose_phys_blob.strip():
            return True
        aliases = _PROSE_HEROINE_ALIASES.get(hname_chk, (hname_chk, hname_chk[1:]))
        if any(tok and tok in prose_phys_blob for tok in aliases):
            return True
        return len(present_phys_heroines) == 1 and hname_chk in present_phys_heroines and ('她' in prose_phys_blob)

    neat_restored_heroines = set()
    washed_heroines = set()
    explicit_non_neat_heroines = set()
    if isinstance(ss.get('attire_updates'), dict):
        for hname, patch in ss['attire_updates'].items():
            if hname not in save_store.HEROINES or not isinstance(patch, dict):
                continue
            if not _actor_present_for_phys_mutation(hname) or not _actor_mentioned_in_prose(hname):
                continue
            att = intl.setdefault('attire', {}).setdefault(hname, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
            if isinstance(patch.get('outfit'), str) and patch['outfit'].strip():
                att['outfit'] = patch['outfit'].strip()[:64]
            if patch.get('state') in save_store.ATTIRE_STATES and patch['state']!='wet':
                att['state'] = patch['state']
                if patch['state'] == 'neat':
                    neat_restored_heroines.add(hname)
                else:
                    explicit_non_neat_heroines.add(hname)
    if isinstance(ss.get('trace_clears'), dict):
        for hname, kinds in ss['trace_clears'].items():
            if hname not in save_store.HEROINES or not isinstance(kinds, list):
                continue
            if not _actor_present_for_phys_mutation(hname):
                continue
            clear_set = set()
            for k in kinds:
                rk = str(k or '').strip()
                if rk:
                    clear_set.add(rk)
                    nk = save_store.normalize_trace_kind(rk)
                    if nk:
                        clear_set.add(nk)
            if clear_set:
                arr = (intl.get('traces') or {}).get(hname) or []
                intl.setdefault('traces', {})[hname] = [
                    t for t in arr if str((t or {}).get('kind') or '').strip() not in clear_set
                ]
    # 4.2 确定性整理衣着 / 换衣 / 擦洗沐浴兜底（防止副模型漏填 attire_updates=neat 导致衣着凌乱与发丝/衣领痕迹卡死）
    def participants(kind):
        return {r['heroine'] for r in facts if r['kind']==kind and r['result']=='confirmed'}

    prev_washed_set = {str(h) for h in (prev_washed or ()) if h in save_store.HEROINES}
    washed = set()
    for hname in participants('wash'):
        h_rows = [r for r in facts if r['kind'] == 'wash' and r['result'] == 'confirmed' and r['heroine'] == hname]
        if hname in prev_washed_set and h_rows and all(bool(r.get('wash_exit')) for r in h_rows):
            continue
        washed.add(hname)
    local_wiped = participants('local_wipe') - washed
    tidied = participants('tidy')
    fresh_undress = bool((has_deep_intimate or has_heavy_sex) and prose_text and _NEW_UNDRESS_RE.search(prose_text))
    if (tidied or washed or neat_restored_heroines or local_wiped) and sleep_kind != 'overnight':
        for hname in sorted(washed | tidied):
            att = intl.setdefault('attire', {}).setdefault(hname, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})
            old_st = str(att.get('state') or 'neat')
            if hname in washed and not fresh_undress:
                washed_heroines.add(hname)
                if hname not in explicit_non_neat_heroines and old_st in ('wet', 'disheveled', 'half_undressed', 'nude'):
                    att['state'] = 'neat'
                    neat_restored_heroines.add(hname)
                    _append_calc_note(
                        calc_notes_out, 'attire', hname,
                        f"{hname} 洗漱/擦净恢复衣着：{save_store.ATTIRE_LABELS.get(old_st, old_st)} → 衣着整洁",
                        'positive',
                    )
            elif hname in tidied and hname not in explicit_non_neat_heroines and not fresh_undress:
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
        for hname in sorted(local_wiped):
            arr = (intl.get('traces') or {}).get(hname) or []
            if not arr:
                continue
            drop_local = _LOCAL_WIPE_TRACE_KINDS
            removed_l = [str(t.get('kind') or '') for t in arr if str((t or {}).get('kind') or '') in drop_local]
            if removed_l:
                intl['traces'][hname] = [t for t in arr if str((t or {}).get('kind') or '') not in drop_local]
                _append_calc_note(
                    calc_notes_out, 'attire', hname,
                    f"{hname} 局部擦拭清理痕迹：{'、'.join(dict.fromkeys(removed_l))}",
                    'info',
                )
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
            if not _actor_present_for_phys_mutation(hname) or not _actor_mentioned_in_prose(hname):
                continue
            h_tr_prof = HEROINE_PHYS_PROFILE.get(hname) or {}
            extra_tr_turns = int(h_tr_prof.get('red_mark_extra_turns') or 0)
            extra_tr_ac = int(h_tr_prof.get('red_mark_acute_shame') or 0)
            for tr in items[:2]:
                if isinstance(tr, dict) and str(tr.get('kind') or '').strip():
                    raw_tkind = str(tr['kind']).strip()
                    raw_tdesc = str(tr.get('desc') or raw_tkind).strip()
                    if re.search('湿|水痕|水渍|洇开', raw_tkind + raw_tdesc):
                        continue  # Resolved from visible clothing facts below.
                    tkind = save_store.normalize_trace_kind(raw_tkind, raw_tdesc) or raw_tkind
                    tdesc = f'{raw_tkind}（{raw_tdesc}）'[:80] if (tkind != raw_tkind and raw_tkind not in raw_tdesc) else raw_tdesc[:80]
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
    # Knowledge is directional. Both facts and evidence-verified Stage 2 inter_heroine_deltas advance/clear safely.
    ih = intl.setdefault('inter_heroine', {})
    room = set(active_cast if active_cast is not None else intl.get('present_actors') or ())
    for row in facts:
        if row['result'] != 'confirmed':
            continue
        for observer in row.get('observers', ()):
            target = row['heroine']
            pair = f'{observer}->{target}'
            if pair not in save_store.INTER_HEROINE_PAIRS or target not in room:
                continue
            level = int(ih.get(pair, 0))
            if row['kind'] == 'heard' and observer in (building_cast or room):
                level = max(level, 1)
            elif observer in room:
                if row['kind'] == 'witness' or (row['kind'] == 'touch' and row.get('eligible')):
                    level = max(level, 2)
                elif row['kind'] == 'cover' and level >= 2:
                    level = 3
            ih[pair] = level
    ih_upgraded_pairs = []
    if isinstance(ss.get('inter_heroine_deltas'), dict):
        _cur_loc_ih = str(location or ((state.get('presence') or {}).get('徐志北') or {}).get('location') or '')
        _cur_sub_ih = str(intl.get('sub_location') or '')
        _sil_flags_ih = collect_stealth_buff_flags(
            dict(state, buffs=beat_buffs) if beat_buffs is not None else state,
            active_cast=list(room), location=_cur_loc_ih, sub_location=_cur_sub_ih,
        )
        # Pre-estimate current turn noise peak so same-turn loud acts can corroborate 0->1 inter_heroine suspicion
        _pre_noise_ih = int(intl.get('noise_risk', 0) or 0)
        if intl.get('privacy') in ('thin_wall', 'under_cover', 'semi_open') and not _sil_flags_ih.get('zone_silence'):
            _est_add_ih = (35 if climax_hit else 0) + max_shame_noise
            if intl.get('privacy') == 'semi_open':
                _est_add_ih = int(round(_est_add_ih * 0.6))
            _pre_noise_ih = min(100, _pre_noise_ih + _est_add_ih)
        for pair, raw_d in ss['inter_heroine_deltas'].items():
            if pair not in save_store.INTER_HEROINE_PAIRS or raw_d not in (-1, 1):
                continue
            old_lv = int(ih.get(pair, 0) or 0)
            new_lv = _verify_inter_heroine_delta(
                pair, int(raw_d), old_lv,
                prose_text=prose_text, room=room, building_cast=building_cast,
                traces=(intl.get('traces') or {}), noise_risk=_pre_noise_ih,
                zone_silence=bool(_sil_flags_ih.get('zone_silence')),
            )
            if new_lv != old_lv:
                ih[pair] = new_lv
                obs_n, tgt_n = pair.split('->', 1)
                if new_lv > old_lv:
                    ih_upgraded_pairs.append({'pair': pair, 'observer': obs_n, 'target': tgt_n, 'from': old_lv, 'to': new_lv})
                _append_calc_note(
                    calc_notes_out, 'stealth', tgt_n,
                    f'{obs_n}→{tgt_n} 暗流感知变动：{save_store.INTER_HEROINE_LABELS.get(old_lv, old_lv)} → {save_store.INTER_HEROINE_LABELS.get(new_lv, new_lv)}',
                    'warn' if new_lv > old_lv and new_lv < 3 else 'positive',
                )

    # 4.5 身体开发度与招牌敏感带成长（轻中 +4 / 深重 +8，招牌 ×1.35 -> +5/+11，单轮至多结算 2 个重点部位）
    # 注意：女主部位开发与「主角生殖器受直接侍奉刺激」彻底解耦，避免主角单方面亲吻/揉胸/抚足导致早泄
    resolved_body_acts = body_acts
    male_stim = detect_male_direct_stim('', facts=facts)
    male_service_hit = bool(male_stim.get('service'))
    dev_milestones = []
    dev_econ_milestones = []
    leveled_this_turn = []
    first_lv3_heroines = set()
    max_service_dev_lv = 0
    cluster_bd_scale = min(1.6, 1.0 + 0.25 * max(0, int(beat_steps or 1) - 1))
    for hname, zones in resolved_body_acts.items():
        if hname not in save_store.HEROINES or not isinstance(zones, list):
            continue
        if (str(category or '').upper() == 'B' and not was_scene_active
                and (set((((events or {}).get('affection_events') or {}).get(hname)) or ()) & {_event_tag('AFFECTION_01'), _event_tag('AFFECTION_02')})):
            continue
        tier_hit = heroine_c_intensity.get(hname, 'light')
        base_gain = 8 if tier_hit in ('deep', 'heavy') else 4
        sig_zone = save_store.HEROINE_SIGNATURE_ZONES.get(hname)
        focus_zones = list(dict.fromkeys(z for z in zones if z in save_store.BODY_ZONES))[:_bd_zone_limit]
        h_wd_traits = collect_equipped_wardrobe_traits(state, hname)
        h_linked_zones = collect_equipped_linked_zones(state, hname)
        h_phys_bd = (physiology_map or {}).get(hname) if isinstance(physiology_map, dict) else None
        is_preg_bd = bool(((state.get('panels') or {}).get(hname) or {}).get('怀孕'))
        h_hormone_bd = '' if is_preg_bd else (str((h_phys_bd or {}).get('hormone_phase') or '') if isinstance(h_phys_bd, dict) else '')
        _bd_aff_h = set((((events or {}).get('affection_events') or {}).get(hname)) or ())
        _bd_ds_h = set((ds_ev.get(hname)) or ())
        _bd_sh_h = set((shame_ev.get(hname)) or ())
        _bd_sta_h = int((((state.get('panels') or {}).get(hname) or {}).get('体力', 100)) or 0)
        _safe_bd_h = (
            hname not in stopped
            and _bd_sta_h > 15
            and not (_bd_aff_h & {_event_tag('AFFECTION_01'), _event_tag('AFFECTION_02')})
            and _event_tag('DS_10') not in _bd_ds_h
            and not (_bd_sh_h & {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')})
        )
        for z in focus_zones:
            old_val = int(bd[hname].get(z, 0) or 0)
            old_lv = body_dev_level(old_val)
            h_pas_str = str(((state.get('panels') or {}).get(hname) or {}).get('被动', '0'))
            h_pas_lv = int((re.search(r'(\d+)', h_pas_str) or [0, 0])[1])
            heel_mult = 1.15 if (z == 'foot' and bool({'high_heel', 'garter'} & h_wd_traits)) else 1.0
            linked_zone_mult = 1.15 if z in h_linked_zones else 1.0
            fabric_mult = max(heel_mult, linked_zone_mult)
            luteal_chest_mult = 1.15 if ((not is_preg_bd) and _safe_bd_h and z == 'chest' and h_hormone_bd == '黄体敏倦期') else 1.0
            cur_wet_bd = int((intl.get('wetness') or {}).get(hname, 0) or 0)
            wet_core_mult = 1.15 if (z == 'core' and cur_wet_bd >= 70 and tier_hit in ('deep', 'heavy')) else 1.0
            base_pre_mult = base_gain * (1.35 if z == sig_zone else 1.0) * (1.15 if h_pas_lv >= 3 else 1.0) * cluster_bd_scale
            gain = int(round(base_pre_mult * fabric_mult * luteal_chest_mult * wet_core_mult))
            if (fabric_mult > 1.0 or luteal_chest_mult > 1.0 or wet_core_mult > 1.0) and gain == int(round(base_pre_mult)):
                gain += 1
            credit = _credit(bd[hname], z, gain)
            new_val = credit['balance']
            origin = next(r for r in touches if r['heroine']==hname and r['zone']==z and r.get('eligible',True))
            label = save_store.BODY_ZONE_LABELS.get(z,z)
            detail = f'{hname} 开发 ' + _receipt_text({label: credit})
            if linked_zone_mult > 1.0 and heel_mult == 1.0:
                detail += f' · 「{h_linked_zones[z]}」织物增敏'
            for threshold, use in ((20,'回看反馈'),(50,'对照经历'),(80,'局部微调'),(100,'共同定法')):
                if old_val < threshold <= new_val:
                    detail += f' · {use}' + ('（须有本人确认）' if threshold==100 else '')
            body_credits.append(dict(heroine=hname, zone=z, order=origin['order'], text=detail, **credit))
            _append_calc_note(calc_notes_out,'body',hname,detail)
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
                    key = f'body:{z}:{crossed_lv}'
                    claims = state['mechanics']['first_triggers'][hname]
                    if crossed_lv in BODY_DEV_ECON_REWARDS and key not in claims:
                        claims.append(key)
                        dev_econ_milestones.append({'heroine': hname, 'zone': z, 'label': z_label, 'level': crossed_lv})
                        if crossed_lv == 3:
                            first_lv3_heroines.add(hname)
                if new_lv >= 2:
                    dev_milestones.append({'heroine': hname, 'zone': z, 'label': z_label, 'level': new_lv})
            if any(r['heroine']==hname and r.get('stim')=='service' and r['zone']==z for r in touches):
                max_service_dev_lv = max(max_service_dev_lv, new_lv)
    # 非亲密 B 档温存轻触启蒙（rank==1，未遭拒/未叫停，至多 1 区 +2，不触发高阶外溢）
    if str(category or '').upper() == 'B' and not was_scene_active:
        _b_reject_aff = {_event_tag('AFFECTION_01'), _event_tag('AFFECTION_02')}
        _b_aff_ev = (events or {}).get('affection_events') or {}
        for _bh in (current_room & set(save_store.HEROINES)):
            if _bh in resolved_body_acts or _bh in stopped:
                continue
            if set(_b_aff_ev.get(_bh) or ()) & _b_reject_aff:
                continue
            _b_touch = next(
                (r for r in touches if r['heroine'] == _bh and r.get('rank') == 1 and r.get('zone') in save_store.BODY_ZONES),
                None,
            )
            if not _b_touch:
                continue
            _bz = _b_touch['zone']
            _b_credit = _credit(bd[_bh], _bz, 2)
            if _b_credit['effective'] > 0:
                _b_lbl = save_store.BODY_ZONE_LABELS.get(_bz, _bz)
                _b_detail = f'{_bh} 暧昧启蒙 ' + _receipt_text({_b_lbl: _b_credit})
                body_credits.append(dict(heroine=_bh, zone=_bz, order=_b_touch['order'], text=_b_detail, **_b_credit))
                _append_calc_note(calc_notes_out, 'body', _bh, _b_detail)
    intl['just_leveled_body_dev'] = leveled_this_turn[:6]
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
                _ks_wet_now = int((intl.get('wetness') or {}).get(owner, 0) or 0)
                _ks_clx_now = bool(climax_tag in (ds_ev.get(owner) or ()) or owner in (climax_heroines or ()))
                _ks_fl_now = any(save_store.is_fluid_lock(b) for b in (((state.get('buffs') or {}).get('actors') or {}).get(owner) or ()))
                if (_ks_wet_now >= 75 or _ks_clx_now or _ks_fl_now) and not re.search(r'湿热|未干|潮湿|水润|余液', str(merged.get('desc') or '')):
                    base_kd = str(merged.get('desc') or '').strip()
                    wet_tag_kd = '湿热未干，带着刚失守后的温润余香'
                    merged['desc'] = f'{base_kd}（{wet_tag_kd}）'[:80] if base_kd else wet_tag_kd
                norm_k = save_store.normalize_keepsake_dict(merged, fallback_id=new_id)
                if norm_k:
                    active_ks_cnt = sum(1 for k in ks_list if isinstance(k, dict) and not k.get('sealed'))
                    if active_ks_cnt >= save_store.KEEPSAKE_ACTIVE_LIMIT:
                        _append_calc_note(
                            calc_notes_out, 'keepsake', owner,
                            f'活跃珍藏盒已满 {save_store.KEEPSAKE_ACTIVE_LIMIT} 件，「{kname}」暂未收录（请先封存部分旧藏至密盒或归还清理）',
                            'warn',
                        )
                    else:
                        # Detach matching custom wardrobe item so stolen/collected garment cannot be worn & pocketed simultaneously
                        wb_ks = _get_heroine_wardrobe_box(state, owner)
                        owned_ks = wb_ks.get('owned') or []
                        match_idx_ks = next(
                            (
                                wi_i for wi_i, wi_o in enumerate(owned_ks)
                                if isinstance(wi_o, dict) and (
                                    str(wi_o.get('name') or '').strip() == kname
                                    or save_store.strip_wardrobe_channel_tag(str(wi_o.get('name') or '').strip()) == kname
                                )
                            ),
                            None,
                        )
                        if match_idx_ks is not None:
                            detached_wd = copy.deepcopy(owned_ks.pop(match_idx_ks))
                            det_id = str(detached_wd.get('id') or '')
                            for sl_k, eq_id_k in list((wb_ks.get('equipped') or {}).items()):
                                if eq_id_k == det_id:
                                    wb_ks['equipped'][sl_k] = ''
                                    wb_ks['slot_state'][sl_k] = 'intact'
                            norm_k['source_wardrobe_item'] = detached_wd
                        ks_list.insert(0, norm_k)
                        keepsakes_added.append(copy.deepcopy(norm_k))
                        new_keepsakes_created.append(copy.deepcopy(norm_k))
    ks_owner_aware_revealed = set()
    if isinstance(ss.get('keepsake_updates'), list):
        for upd in ss['keepsake_updates'][:4]:
            if not isinstance(upd, dict):
                continue
            kid = str(upd.get('id') or '').strip()
            target_k = next((k for k in ks_list if isinstance(k, dict) and k.get('id') == kid), None)
            if target_k is None:
                continue
            if upd.get('condition') in save_store.KEEPSAKE_CONDITIONS:
                target_k['condition'] = upd['condition']
            if upd.get('owner_aware') is True and not target_k.get('owner_aware'):
                if _verify_keepsake_owner_aware(target_k, prose_text, room):
                    target_k['owner_aware'] = True
                    ks_ow = str(target_k.get('owner') or '')
                    if ks_ow in save_store.HEROINES:
                        ks_owner_aware_revealed.add(ks_ow)
                        _append_calc_note(
                            calc_notes_out, 'keepsake', ks_ow,
                            f"{ks_ow} 当场察觉贴身珍藏「{target_k.get('name', '')}」：心防骤乱，瞬羞 +35",
                            'positive',
                        )

    # 5. 更新亲密进行态与慢燃拍数（日常 A/B 档仅单独 DS_04 且无实质部位互动时不误拉入亲密场）
    # A confirmed return restores the agreed roles only. No synthetic touch or progress.
    resumed = {}
    for who,slot in state['mechanics'].get('passive_events',{}).items():
        plan = slot.get('arrangement')
        if not plan:
            continue
        panel = state['panels'][who]
        if (who in stopped or location_changed or sleep_kind!='none' or elapsed_hours or interruption not in ('','call')
                or current_room - {'徐志北'} != {who} or intl.get('privacy')!='locked_private'
                or (ss.get('intimate_active') is False and not interruption) or panel['被动'] < 4):
            del slot['arrangement']
            continue
        call = intl['withdrawal_tracker'][who]
        if (call.get('source')=='call' and call.get('turns') and plan['practiced'] and not interruption
                and panel['体力']>=35 and hp['vigor']>0 and state['panels']['系统宿主']['体力']>0
                and not is_heavy_drunk(state, who, facts=facts, cur_sta=panel['体力'], prose_text=prose_text)
                and not state['npc_mind'][who].get('relations',{}).get('pending')
                and any(r['kind']=='resume_agreed' and r['heroine']==who and r['occurred']
                        and r.get('event_id')==f"{who}/{plan['round']}/{plan['message_index']}" for r in facts)):
            resumed[who] = plan['lead']
            del slot['arrangement']
            _append_calc_note(calc_notes_out,'pace',who,who+' 确认接回来电前的配合，由'+('你' if plan['lead']=='host' else '她')+'带节奏')
        elif any(r['heroine']==who and r.get('eligible') and r['occurred'] and (r.get('stim') or r.get('zone'))
                 and (plan['round']!=state['runtime'].get('action_index') or r['message_index']>plan['message_index']) for r in touches):
            plan['practiced'] = True
    participants_now = ({r['heroine'] for r in touches if r.get('eligible',True) and (r.get('zone') or r.get('stim') or r['heroine'] in heroine_c_intensity)} & current_room) - stopped
    space_requested = any(r['kind']=='rupture' and r.get('topic')=='空间' for r in facts)
    _player_global_stop = any(is_terminating_stop(r) and (r.get('player_pause') or r.get('message_index') is None) for r in facts)
    global_ended = bool(_player_global_stop or space_requested or sleep_kind!='none' or location_changed or interruption or ss.get('intimate_active') is False)
    ended = bool(global_ended or (bool(stopped) and not participants_now))
    _b_non_intimate_only = (
        str(category or '').upper() == 'B'
        and not was_scene_active
        and ss.get('intimate_active') is not True
        and not heroine_c_intensity
        and not male_service_hit
        and not male_stim.get('core')
    )
    triggered_intimate = bool(
        participants_now and not ended and not _b_non_intimate_only
        and (was_scene_active or triggered_intimate or ds04_hit or ss.get('intimate_active') is True or male_service_hit or male_stim.get('core'))
    )
    if resumed and not ended:
        participants_now.update(resumed)
        triggered_intimate = True
    if triggered_intimate:
        intl['scene_active'] = True
        intl['session_participants'] = sorted(participants_now)
        intl['session_beats'] += 1
    else:
        intl.update(scene_active=False, session_participants=[], session_beats=0,
                    session_orgasms={h:0 for h in save_store.HEROINES},
                    session_intimate_aff={h:0 for h in save_store.HEROINES},
                    session_charm_gained=False, session_econ_climax_paid=False)
        if was_scene_active:
            intl['noise_risk'] = max(0, int(intl.get('noise_risk',0))-25)
    if ended or (was_scene_active and not triggered_intimate):
        break_pace(state)
    elif triggered_intimate:
        for h in save_store.HEROINES:
            intl['withdrawal_tracker'][h] = {'armed':False,'turns':0}
    else:
        for h in save_store.HEROINES:
            cur_wd_h = intl.get('withdrawal_tracker', {}).get(h) or {}
            next_wd_t = int(cur_wd_h.get('turns') or 0) - step_n
            if cur_wd_h.get('source') == 'knock' and next_wd_t > 0 and h in current_room:
                intl['withdrawal_tracker'][h] = {'armed': False, 'turns': next_wd_t, 'source': 'knock'}
            else:
                intl['withdrawal_tracker'][h] = {'armed':False,'turns':0}
    _stop_end_re = r'到此为止|就到这里|不继续|不再继续|结束(?:这次|互动)|不想继续|不想再|主动收尾'
    _stop_ev_hit = any(
        r.get('boundary') or r.get('player_pause') or r.get('message_index') is None
        or re.search('抽回|撤回|推开|收回手|到此为止|停止|结束', r['evidence'])
        for r in facts if is_hard_stop(r)
    )
    _base_break_ok = (
        was_scene_active and bool(previous_partners & current_room)
        and current_room == prev_present_set and not space_requested
        and not re.search(_stop_end_re, str(player_input or '') + ' ' + str(prose_text or ''))
        and sleep_kind == 'none' and not location_changed and not elapsed_hours
        and not _stop_ev_hit and not any(vig_ev.values()) and not stopped and 0 <= elapsed_minutes < 45
    )
    short_break = (
        _base_break_ok and interruption == 'call'
        and not re.search('门铃|敲门|脚步声|有人靠近|不愿|不要|别继续|停下|停一下', str(prose_text) + ' ' + str(player_input))
    )
    knock_break = (
        _base_break_ok and interruption == 'knock'
        and not re.search('不愿|不要|别继续|停下|停一下', str(prose_text) + ' ' + str(player_input))
    )
    retained = []
    if triggered_intimate:
        intl['retention_used'] = sorted(used & participants_now & (previous_partners | carried))
    if short_break:
        clear = intl.get('privacy')=='locked_private'
        for h in previous_partners & current_room:
            if not clear:
                state['mechanics']['passive_events'][h].pop('arrangement',None)
            intl['withdrawal_tracker'][h].update(turns=1,source='call')
            if not clear or h in used or (beat_levels or {}).get(h,0)<3 or ds_ev.get(h) or shame_ev.get(h):
                continue
            panel = state['panels'][h]
            old = (prior_panels or {}).get(h,{}).get('高潮',0)
            if 0 < old < 100 and panel['高潮'] < old and panel['体力']>15:
                gain = old-panel['高潮']
                panel['高潮'] = old
                used.add(h)
                retained.append(h)
                _append_calc_note(calc_notes_out,'pace',h,f'{h} 短暂来电，保留进度 {gain} 点，本次机会已用','positive')
        intl['retention_used'] = sorted(used & previous_partners & current_room)
    elif knock_break:
        for h in previous_partners & current_room:
            intl['withdrawal_tracker'][h] = {'armed': False, 'turns': 2, 'source': 'knock'}
            _append_calc_note(calc_notes_out, 'pace', h, f'{h} 门外动静惊散暂歇：打断重燃窗开启（2轮内可顺势重续）', 'info')

    cur_h_des = max(0, min(100, int(hp.get('desire', 0) or 0)))
    # 5.45 女主确定性生理湿润度（wetness 0-100，联动欲望/部位开发/生理周期/官能Buff/衣着浸湿/痕迹）
    wet_map = intl.setdefault('wetness', {h: 0 for h in save_store.HEROINES})
    phys_info = physiology_map if isinstance(physiology_map, dict) else {}
    panels_now = state.get('panels') if isinstance(state.get('panels'), dict) else {}
    _b_src_adv = beat_buffs if isinstance(beat_buffs, dict) else (state.get('buffs') or {})
    buffs_all = (_b_src_adv.get('actors') or {}) if isinstance(_b_src_adv, dict) else {}
    attire_map = intl.setdefault('attire', {h: {'outfit': 'default', 'state': 'neat', 'gifted_items': []} for h in save_store.HEROINES})
    in_room_set = set(active_cast if active_cast is not None else intl.get('present_actors') or ())
    # 4.9 单源双向同步衣着与 8 槽 slot_state：保留鞋袜/眼罩/项圈除非明确摘脱
    torn = participants('tear')
    for hname in (in_room_set & set(save_store.HEROINES)):
        wbox = _get_heroine_wardrobe_box(state, hname)
        eq_map = wbox['equipped']
        st_map = wbox['slot_state']
        if hname in neat_restored_heroines:
            attire_map.setdefault(hname, {'outfit': 'default', 'state': 'neat', 'gifted_items': []})['state'] = 'neat'
        save_store.sync_attire_and_wardrobe(
            state,
            hname,
            direction='from_attire',
            deep_or_heavy=bool(has_deep_intimate or has_heavy_sex),
            explicit_restore=bool(hname in neat_restored_heroines),
        )
        # 显式摘脱鞋袜/眼罩/项圈才置 removed，默认保留以强化反差与穿戴光环
        prose_str = '\n'.join(r['evidence'] for r in facts if r['kind']=='strip' and r['heroine']==hname)
        if prose_str or hname in torn:
            for acc_s, acc_rx in _WARDROBE_STRIP_ACCESSORY_RES.items():
                if eq_map.get(acc_s) and acc_rx.search(prose_str):
                    st_map[acc_s] = 'removed'
            if hname in torn:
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
    climax_h_set = {h for h, tags in ds_ev.items() if climax_tag in (tags or ())} | {h for h in (climax_heroines or ()) if h in save_store.HEROINES}
    ruined_climax_set = {h for h in (prev_held_set & climax_h_set) if h in in_room_set and sleep_kind == 'none'}
    ds18_tag_w = _event_tag('DS_18')
    sh19_tag_w = _event_tag('SHAME_19')
    cur_loc_w = str(location or ((state.get('presence') or {}).get('徐志北') or {}).get('location') or '')
    cur_sub_w = str(intl.get('sub_location') or '')
    aura_det_w = collect_passive_aura_detail(state, active_cast=list(in_room_set), location=cur_loc_w, sub_location=cur_sub_w)
    aura_levels_w = aura_det_w['levels']
    effective_auras_w = aura_det_w['items']
    sensual_zone_lv_w = collect_sensual_zone_level(state, location=cur_loc_w, sub_location=cur_sub_w)
    cloth_seen = []
    onstage_max_wet = 0
    cocoon_ac_bonus = {}
    fertile_risk_ac_bonus = {}
    luteal_chest_ac_bonus = {}
    rv_ac_bonus = {}
    zi_ac_bonus = {}
    buff_extra_ac_bonus = {}
    aff_ev_w = (events or {}).get('affection_events') or {}
    coercive_tags_w = {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')}
    sh05_tag_w = _event_tag('SHAME_05')
    cp_tags_w = {_event_tag('SHAME_06'), _event_tag('SHAME_07')}
    cur_turn_w = int(((state.get('runtime') or {}).get('action_index')) or 0)
    phys_hist_w = ((state.get('mechanics') or {}).get('physiology_history') or {})
    for hname in save_store.HEROINES:
        cur_w = max(0, min(100, int(wet_map.get(hname, 0) or 0)))
        h_pan = panels_now.get(hname) if isinstance(panels_now.get(hname), dict) else {}
        h_des_now = max(0, min(100, int(h_pan.get('欲望', 0) or 0)))
        cp_w = int(h_pan.get('内射', 0) or 0)
        h_buffs = buffs_all.get(hname) or []
        in_room = hname in in_room_set
        h_stags_all = set(shame_ev.get(hname) or ())
        if sleep_kind != 'overnight' and sh05_tag_w in h_stags_all and hname not in washed_heroines:
            _upsert_trace(hname, '精液残痕', '体表或衣料留有微凉白浊残痕，未擦净前极易暴露羞耻', 4, visible=True)
        sens_buff_lv = _sensual_buff_level(
            h_buffs,
            aroma_active=(aura_levels_w.get(hname, 0) if in_room else 0),
            zone_level=(sensual_zone_lv_w if in_room else 0),
        )
        if beat_levels is not None and in_room:
            sens_buff_lv = beat_levels.get(hname,0)
        if sleep_kind == 'overnight':
            cur_w = 0
        else:
            h_acts = list(acts_by_h.get(hname) or [])
            h_ds_active = hname in participants_now and hname in heroine_c_intensity
            h_core_dev = int((bd.get(hname) or {}).get('core', 0) or 0)
            is_preg_w = bool((h_pan or {}).get('怀孕'))
            p_raw = phys_info.get(hname)
            p_phase = '' if is_preg_w else str((p_raw.get('hormone_phase') or p_raw.get('phase')) if isinstance(p_raw, dict) else (p_raw or ''))
            p_hormone_w = '' if is_preg_w else (str(p_raw.get('hormone_phase') or '') if isinstance(p_raw, dict) else '')
            is_fertile_w = (not is_preg_w) and any(k in p_phase for k in ('危险', '排卵'))
            fertile_mult = 1.30 if is_fertile_w else 1.0
            imprint_fertile_mult = 1.10 if (cp_w >= 6 and is_fertile_w) else 1.0
            _lut_aff_w = set((((events or {}).get('affection_events') or {}).get(hname)) or ())
            _lut_ds_w = set((ds_ev.get(hname)) or ())
            _lut_sta_w = int((h_pan or {}).get('体力', 100) or 0)
            _safe_lut_w = (
                hname not in stopped
                and _lut_sta_w > 15
                and not (_lut_aff_w & {_event_tag('AFFECTION_01'), _event_tag('AFFECTION_02')})
                and _event_tag('DS_10') not in _lut_ds_w
                and not (h_stags_all & {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')})
            )
            if in_room and (not is_preg_w) and _safe_lut_w and p_hormone_w == '黄体敏倦期' and ('chest' in h_acts):
                _luteal_ac = 6 if hname == '苏婉青' else 4
                luteal_chest_ac_bonus[hname] = _luteal_ac
                _append_calc_note(calc_notes_out, 'physiology', hname, f'{hname} 黄体敏倦期胸乳胀敏：瞬羞 +{_luteal_ac}', 'positive')
            wet_prof_mult = float((HEROINE_PHYS_PROFILE.get(hname) or {}).get('wetness_gain_mult') or 1.0)
            tot_org_w = int((intl.get('total_orgasms') or {}).get(hname, 0) or 0)
            org_train_mult = 1.15 if tot_org_w >= 25 else (1.10 if tot_org_w >= 12 else (1.05 if tot_org_w >= 5 else 1.0))
            if hname in washed_heroines:
                cur_w = 0
                if cp_w >= 6 and any(save_store.is_fluid_lock(b) for b in h_buffs) and h_des_now < 65:
                    h_pan['欲望'] = min(65, h_des_now + 3)
                    _append_calc_note(calc_notes_out, 'ds', hname, f'{hname} 深度承精体质净身后反生空虚暗涌：欲望 +3', 'positive')
            elif in_room and (h_acts or h_ds_active or hname in climax_h_set):
                w_gain = 0
                if h_des_now >= 25:
                    w_gain += max(3, int((h_des_now - 20) * 0.22))
                if 'core' in h_acts:
                    w_gain += 18 + (6 if h_core_dev >= 50 else (3 if h_core_dev >= 20 else 0))
                elif h_acts:
                    w_gain += 8
                _sig_res_z = save_store.HEROINE_SIGNATURE_ZONES.get(hname, '')
                if _sig_res_z and _sig_res_z in h_acts:
                    w_gain += 4
                    _append_calc_note(
                        calc_notes_out, 'ds', hname,
                        f'{hname} 招牌敏感带【{save_store.BODY_ZONE_LABELS.get(_sig_res_z, _sig_res_z)}】受激：生理湿润额外 +4',
                        'positive',
                    )
                if sens_buff_lv >= 2:
                    w_gain += 8
                elif sens_buff_lv >= 1:
                    w_gain += 4
                if hname in climax_h_set:
                    w_gain += 22
                _bd_res_map = bd.get(hname) if isinstance(bd.get(hname), dict) else {}
                _has_multi_res = bool(
                    sum(1 for _rz in save_store.BODY_ZONES if int(_bd_res_map.get(_rz, 0) or 0) >= 50) >= 3
                    or (int(_bd_res_map.get(_sig_res_z, 0) or 0) >= 80 and h_core_dev >= 80)
                )
                if h_acts and _has_multi_res:
                    w_gain += 4
                    _append_calc_note(calc_notes_out, 'ds', hname, f'{hname} 多区敏感共鸣：生理湿润额外 +4', 'positive')
                if (int(((intl.get('afterglow_window') or {}).get(hname) or {}).get('turns') or 0) > 0
                        and any(str((t or {}).get('kind') or '') == '极敏余韵' for t in ((intl.get('traces') or {}).get(hname) or ()))):
                    w_gain += 4
                    _append_calc_note(calc_notes_out, 'ds', hname, f'{hname} 极敏余韵破窗连潮：生理湿润额外 +4', 'positive')
                pas_h_w = int((re.search(r'(\d+)', str(h_pan.get('被动', '0'))) or [0, 0])[1])
                w_gain = int(round(w_gain * fertile_mult * imprint_fertile_mult * wet_prof_mult * org_train_mult * (1.20 if pas_h_w >= 3 and hname in participants_now and hname not in stopped else 1.0)))
                if hname in ruined_climax_set:
                    w_gain += 15
                    _append_calc_note(calc_notes_out, 'ds', hname, f'{hname} 寸止溃堤倾泄：额外生理湿润 +15', 'positive')
                cluster_scale_w = min(1.6, 1.0 + 0.25 * max(0, int(beat_steps or 1) - 1)) if (intl.get('scene_active') or was_scene_active) else 1.0
                if cluster_scale_w > 1.0 and w_gain > 0:
                    w_gain = int(round(w_gain * cluster_scale_w))
                if hname in neat_restored_heroines and not (has_deep_intimate or has_heavy_sex or hname in climax_h_set or 'core' in h_acts):
                    floor_w = 0
                    cur_w = max(floor_w, min(64, cur_w - 25))
                else:
                    cur_w = min(100, cur_w + w_gain)
            else:
                h_dtags_w = set(ds_ev.get(hname) or ())
                h_stags_w = h_stags_all
                _coy_w_tag = _event_tag('AFFECTION_12')
                _is_coy_w = _coy_w_tag in set(aff_ev_w.get(hname) or ())
                _sens_warm_safe = (
                    in_room
                    and sens_buff_lv >= 2
                    and hname not in neat_restored_heroines
                    and hname not in stopped
                    and not (h_stags_all & coercive_tags_w)
                    and _event_tag('DS_10') not in h_dtags_w
                    and int((h_pan or {}).get('体力', 100) or 0) > 15
                )
                if in_room and ds18_tag_w in h_dtags_w and hname not in neat_restored_heroines:
                    cur_w = min(100, cur_w + int(round(15 * fertile_mult * wet_prof_mult)))
                elif in_room and h_des_now >= 60 and (bool(h_dtags_w & sensory_ds_tags) or sh19_tag_w in h_stags_w) and hname not in neat_restored_heroines:
                    cur_w = min(100, cur_w + int(round(5 * fertile_mult * wet_prof_mult)))
                elif _sens_warm_safe and (bool(h_dtags_w & sensory_ds_tags) or sh19_tag_w in h_stags_w or _is_coy_w):
                    if cur_w < 35:
                        _sw_add = int(round((6 if sens_buff_lv >= 3 else 4) * fertile_mult * wet_prof_mult))
                        _sw_next = min(35, cur_w + _sw_add)
                        if _sw_next > cur_w:
                            _append_calc_note(
                                calc_notes_out, 'ds', hname,
                                f'{hname} 催情暗流(L{sens_buff_lv})酝酿初潮微润：湿润 +{_sw_next - cur_w}（无触碰封顶35）',
                                'positive',
                            )
                        cur_w = _sw_next
                else:
                    loss = 30 if hname in neat_restored_heroines else (10 if in_room and sens_buff_lv >= 2 else 15)
                    cur_w = max(0, cur_w-loss)
            # 无形薄茧·深渊种印余温 / 排卵高欲期无护中出禁忌赌局
            if in_room and bool(cp_tags_w & h_stags_all) and hname not in washed_heroines:
                if has_active_cocoon_buff(state, hname):
                    cur_w = min(100, cur_w + 8)
                    cocoon_ac_bonus[hname] = 5
                    _append_calc_note(calc_notes_out, 'physiology', hname, f'{hname} ✦ 无形薄茧·生机截留转化为深渊种印余温（湿润+8、瞬羞+5）', 'positive')
                elif is_fertile_w:
                    protected_now = any(
                        r.get('kind') == 'event' and r.get('protected') is True
                        and (cur_turn_w <= 0 or r.get('round') == cur_turn_w)
                        for r in (phys_hist_w.get(hname) or ())[-3:]
                    )
                    if not protected_now:
                        fertile_risk_ac_bonus[hname] = 12
                        _append_calc_note(calc_notes_out, 'physiology', hname, f'{hname} 🔥 排卵期无护中出：禁忌压迫感拉满（瞬羞+12、主导+3）', 'milestone')
        wet_facts = wet_cloth_facts(facts,hname)
        att_slot = attire_map[hname]
        traces = intl['traces'][hname]
        if att_slot['state'] in ('nude','half_undressed','torn') or hname in washed_heroines or sleep_kind!='none':
            traces[:] = [t for t in traces if t['kind']!='湿润水痕']
        elif in_room:
            for fact in wet_facts:
                if fact['kind']=='wet_cloth':
                    _upsert_trace(hname,'湿润水痕','衣料留有水痕',3,visible=fact['visible'])
                    traces = intl['traces'][hname]
                    if fact['visible']:
                        att_slot['state']='wet'
                elif fact['kind']=='dry_cloth':
                    traces[:] = [t for t in traces if t['kind']!='湿润水痕']
                elif fact['kind']=='cover_cloth':
                    for trace in traces:
                        if trace['kind']=='湿润水痕':
                            trace['visible']=False
                elif any(t['kind']=='湿润水痕' and t['visible'] for t in traces):
                    # Seeing fabric establishes no knowledge of the cause or any private encounter.
                    cloth_seen.extend(dict(observer=o,heroine=hname) for o in fact['observers'] if o in in_room_set and o!=hname)
        if att_slot['state']=='wet' and not any(t['kind']=='湿润水痕' and t.get('visible', True) for t in traces):
            att_slot['state']='neat'
        wet_map[hname] = cur_w
        # 双生共感秘戒(SHOP-025 remote_vibe)：半公开/公开/隔墙启用隔空暗震，无物理接触痕即触发高瞬羞+10/湿润+8
        if (in_room and sleep_kind != 'overnight' and hname not in stopped and hname not in washed_heroines
                and intl.get('privacy') in ('open_public', 'semi_open', 'thin_wall')
                and any(isinstance(b, dict) and b.get('modifier') == 'remote_vibe' and int(b.get('turns') or 0) > 0 for b in h_buffs)):
            wet_map[hname] = min(100, int(wet_map.get(hname, 0) or 0) + 8)
            rv_ac_bonus[hname] = 10
            _append_calc_note(calc_notes_out, 'sensual', hname, f'{hname} 双生共感秘戒公开暗震：瞬羞 +10、湿润 +8（无物理接触痕）', 'positive')
        _non_coercive_buf_w = not (h_stags_all & coercive_tags_w) and (_event_tag('DS_10') not in (ds_ev.get(hname) or ()))
        if in_room and sleep_kind != 'overnight' and hname not in stopped and hname not in washed_heroines and _non_coercive_buf_w:
            _h_mods_w = {
                str(b.get('modifier') or '')
                for b in h_buffs
                if isinstance(b, dict) and int(b.get('turns') or 0) > 0 and b.get('modifier')
            }
            _h_acts_w = list(acts_by_h.get(hname) or ())
            _h_touched_w = bool(hname in participants_now or _h_acts_w or intl.get('scene_active'))
            # SHOP-043 T1 微震暗挑(micro_tease)：半公开/公开/隔墙非强迫轻挑放大瞬羞 +6
            if ('micro_tease' in _h_mods_w
                    and intl.get('privacy') in ('open_public', 'semi_open', 'thin_wall')
                    and (str(category or 'A').upper() in ('B', 'C') or _h_touched_w)):
                buff_extra_ac_bonus[hname] = int(buff_extra_ac_bonus.get(hname, 0)) + 6
                _append_calc_note(calc_notes_out, 'sensual', hname, f'{hname} 隐纹温感耳骨扣微震暗挑：半公开瞬羞 +6', 'positive')
            # SHOP-022 T3 身理背叛禁露(aphrodisiac_potent)：高羞耻/嘴硬反差触发躯体背叛湿润 +6、瞬羞 +8
            _h_sta_w = int(h_pan.get('体力', 100) if h_pan.get('体力') is not None else 100)
            _h_res_w = int(((state.get('npc_mind') or {}).get(hname) or {}).get('resentment', 0) or 0)
            if ('aphrodisiac_potent' in _h_mods_w and _h_sta_w > 15 and _h_res_w < 40
                    and (int(h_pan.get('羞耻', 0) or 0) >= 60 or _event_tag('AFFECTION_12') in (aff_ev_w.get(hname) or ()) or _h_touched_w)):
                wet_map[hname] = min(100, int(wet_map.get(hname, 0) or 0) + 6)
                buff_extra_ac_bonus[hname] = int(buff_extra_ac_bonus.get(hname, 0)) + 8
                _append_calc_note(calc_notes_out, 'sensual', hname, f'{hname} 身理背叛禁露躯体反差：湿润 +6、瞬羞 +8', 'positive')
            # SHOP-023 T4 深渊鎏金支配神匣(sensory_lock)：亲密触碰态感官锁温额外湿润 +6
            if 'sensory_lock' in _h_mods_w and _h_sta_w > 15 and _h_touched_w:
                wet_map[hname] = min(100, int(wet_map.get(hname, 0) or 0) + 6)
                _append_calc_note(calc_notes_out, 'sensual', hname, f'{hname} 深渊鎏金支配神匣锁温增敏：湿润 +6', 'positive')
            # 衣橱穿戴光环 × 主动官能 Buff 双轨协同（不吞噬、不双叠越界减罚，触碰/亲密单次催化湿润 +4、瞬羞 +6）
            _has_actor_sensual_w = any(
                isinstance(b, dict) and b.get('domain') == 'sensual' and int(b.get('turns') or 0) > 0
                for b in h_buffs
            )
            _has_wardrobe_aura_w = any(
                isinstance(a, dict) and a.get('kind') == 'wardrobe_aura'
                and (a.get('target') == hname or hname in (a.get('targets') or ()))
                for a in (effective_auras_w or ())
            )
            if _has_actor_sensual_w and _has_wardrobe_aura_w and _h_touched_w:
                wet_map[hname] = min(100, int(wet_map.get(hname, 0) or 0) + 4)
                buff_extra_ac_bonus[hname] = int(buff_extra_ac_bonus.get(hname, 0)) + 6
                _append_calc_note(calc_notes_out, 'sensual', hname, f'{hname} 衣橱情趣光环 × 主动官能双轨催化：湿润 +4、瞬羞 +6', 'positive')
        # 深渊淬炼 · 敏区余颤烙印（EXP 销路）：触碰已烙印敏区附加湿润+6、高潮+5、瞬羞+6，与 Buff 统一步长且昼休/离室冻结
        temper_adv = save_store.normalize_abyss_temper((state.get('mechanics') or {}).get('abyss_temper'))
        zi_map_adv = temper_adv.get('zone_imprint') or {}
        if sleep_kind == 'overnight':
            if zi_map_adv:
                temper_adv['zone_imprint'] = {}
                state.setdefault('mechanics', save_store.default_mechanics())['abyss_temper'] = temper_adv
        elif hname in zi_map_adv:
            zi_rec = zi_map_adv[hname]
            zi_zone = str(zi_rec.get('zone') or '')
            zi_turns = int(zi_rec.get('turns') or 0)
            if in_room:
                if hname not in stopped and zi_zone and zi_zone in (acts_by_h.get(hname) or ()):
                    wet_map[hname] = min(100, int(wet_map.get(hname, 0) or 0) + 6)
                    zi_ac_bonus[hname] = 6
                    if isinstance(panels_now.get(hname), dict):
                        cur_o_zi = int(panels_now[hname].get('高潮', 0) or 0)
                        panels_now[hname]['高潮'] = min(99, cur_o_zi + 5) if cur_o_zi < 100 else cur_o_zi
                    _append_calc_note(calc_notes_out, 'sensual', hname, f'{hname} 深渊淬炼敏区余颤({save_store.BODY_ZONE_LABELS.get(zi_zone, zi_zone)})：湿润 +6、高潮 +5、瞬羞 +6', 'positive')
                is_daytime_rest_zi = bool(sleep_kind == 'interrupted' or str(category or '').upper() == 'REST')
                if not is_daytime_rest_zi:
                    raw_bs_zi = max(1, int(beat_steps or 1))
                    zi_step = 1 if raw_bs_zi <= 1 else (2 if raw_bs_zi <= 3 else 3)
                    if zi_turns <= zi_step:
                        zi_map_adv.pop(hname, None)
                    else:
                        zi_map_adv[hname]['turns'] = zi_turns - zi_step
                    temper_adv['zone_imprint'] = zi_map_adv
                    state.setdefault('mechanics', save_store.default_mechanics())['abyss_temper'] = temper_adv
        if hname in participants_now and 'core' in (acts_by_h.get(hname) or ()) and wet_map[hname] > onstage_max_wet:
            onstage_max_wet = wet_map[hname]

    # 5.48 持久化 99% 临界悬停名单 climax_held_targets（跨夜/退出亲密/离室/绝顶/清洗自动清除）
    if sleep_kind == 'overnight' or location_changed or not intl.get('scene_active'):
        intl['climax_held_targets'] = []
    else:
        incoming_held_set = {h for h in (climax_held_targets or ()) if h in save_store.HEROINES}
        next_held_list = []
        for hname in save_store.HEROINES:
            if hname not in in_room_set or hname in climax_h_set or hname in washed_heroines or hname in stopped:
                continue
            cur_org_h = int(((panels_now.get(hname) or {}).get('高潮')) or 0)
            if (hname in incoming_held_set and cur_org_h >= 90) or (hname in prev_held_set and cur_org_h >= 95):
                next_held_list.append(hname)
        intl['climax_held_targets'] = next_held_list

    # 5.5 主角三池分工（欲火 desire / 射精临界 climax / 耐力 vigor + 不应期 refractory）
    cur_h_vig = max(0, min(100, int(hp.get('vigor', 100) or 0)))
    cur_h_climax = max(0, min(100, int(hp.get('climax', 0) or 0)))
    cur_h_ref = max(0, min(2, int(hp.get('refractory', 0) or 0)))
    vc = vigor_costs if isinstance(vigor_costs, dict) else {'A': 2, 'B': 4, 'C': 7, 'release': 12}
    op_code = (operation or {}).get('code') if isinstance(operation, dict) else ''
    synced_climax = False
    synced_climax_partners = set()
    endurance_dom_heroines = set()
    spec_map_adv = ((state.get('mechanics') or {}).get('specializations') or {}) if isinstance(state.get('mechanics'), dict) else {}
    active_spec_adv = str(spec_map_adv.get('equipped') or spec_map_adv.get('trial') or '').strip()
    spec_ready_adv = bool(active_spec_adv and (not spec_map_adv.get('used') or spec_map_adv.get('trial_committed_turn')))
    spec_triggered_name = ''
    hold_spec_triggered = False
    if sleep_kind == 'overnight':
        hp['vigor'] = 100
        hp['desire'] = 25 if cur_h_des >= 70 else 0
        hp['climax'] = 0
        hp['refractory'] = 0
        hp['edging_streak'] = 0
        hp['session_releases'] = 0
    else:
        cluster_scale_h = min(1.6, 1.0 + 0.25 * max(0, int(beat_steps or 1) - 1)) if (intl.get('scene_active') or was_scene_active) else 1.0
        host_sense_rows = [
            r for r in (facts or ())
            if r.get('kind') == 'host_sense' and r.get('occurred') and r.get('heroine') in current_room
        ]
        host_sense_hit = bool(host_sense_rows)
        sensory_host_gain = min(6, (4 if host_sense_hit else 0) + (3 if sensory_hit else 0))
        aff_ev_hp = (events or {}).get('affection_events') or {}
        sh19_hp_tag = _event_tag('SHAME_19')
        coy_hp_tag = _event_tag('AFFECTION_12')
        coercive_hp_shame = {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')}
        coercive_hp_aff = {_event_tag('AFFECTION_01'), _event_tag('AFFECTION_02')}
        flirt_arousal_hit = False
        if not any(is_hard_stop(r) and r.get('occurred') for r in (facts or ())):
            for _fh in (current_room & set(save_store.HEROINES)):
                _f_stags = set(shame_ev.get(_fh) or ())
                _f_atags = set(aff_ev_hp.get(_fh) or ())
                if (_f_stags & coercive_hp_shame) or (_f_atags & coercive_hp_aff):
                    continue
                if (sh19_hp_tag in _f_stags) or (coy_hp_tag in _f_atags) or any(
                    r.get('kind') == 'request' and r.get('heroine') == _fh and r.get('occurred')
                    for r in (facts or ())
                ):
                    flirt_arousal_hit = True
                    break
        des_gain = max_desire_c_gain + sensory_host_gain + service_desire_bonus
        if des_gain == 0 and flirt_arousal_hit:
            des_gain = 2
            _append_calc_note(calc_notes_out, 'host_phys', '系统宿主', '暧昧试探暗涌：宿主欲火 +2', 'positive')
        if host_sense_hit and max_desire_c_gain == 0:
            hs_channels = {int(r.get('channel') or 1) for r in host_sense_rows}
            hs_lbl = '春光撩拨' if 1 in hs_channels else ('近距体香' if 2 in hs_channels else '耳畔撩拨')
            _append_calc_note(calc_notes_out, 'host_phys', '系统宿主', f'感官悸动（{hs_lbl}）：宿主欲火 +{sensory_host_gain}', 'positive')
        if keepsakes_added and any(k.get('method') == 'stolen' for k in keepsakes_added):
            des_gain += 10
        if (op_code == 'keepsake_action' and (operation or {}).get('action_type') == 'sniff_play'
                and len(in_room_set - {'徐志北'}) >= 1):
            des_gain += 4
            _append_calc_note(calc_notes_out, 'keepsake', '系统宿主', '同室背身偷嗅贴身珍藏：禁忌背德张力 +4', 'positive')
        if des_gain > 0:
            if cluster_scale_h > 1.0:
                des_gain = int(round(des_gain * cluster_scale_h))
            cur_h_des = min(100, cur_h_des + des_gain)
        elif location_changed and not intl.get('scene_active'):
            cur_h_des = max(0, cur_h_des - 15)
        elif not intl.get('scene_active') and op_code != 'keepsake_action':
            cat_h_cool = str(category or 'A').upper()
            if int(elapsed_hours or 0) >= 1:
                cur_h_des = max(0, cur_h_des - min(30, int(elapsed_hours) * 5))
            elif cat_h_cool == 'A':
                cur_h_des = max(0, cur_h_des - (2 if cur_h_des < 35 else 6))
            elif cat_h_cool == 'B':
                cur_h_des = max(0, cur_h_des - (1 if cur_h_des < 35 else 3))

        # 仅针对主角下身的实质性刺激（核心性交/对方口手胸足直接侍奉）显著推进射精临界 climax；
        # 单方面亲吻或爱抚女主胸/足/锁骨高欲下仅微幅抬升且封顶 25/40，彻底根除「早泄男」体感。
        has_core_act = bool(male_stim.get('core'))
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
            ref_rekindle_pre = bool(not host_released and cur_h_ref > 0 and intl.get('scene_active') and male_service_hit and not ended)
            ref_mult = 1.0 if ref_rekindle_pre else (0.5 if cur_h_ref > 0 else 1.0)
            delta_climax = max(1, int(round(base_climax_gain * des_mult * ref_mult * cluster_scale_h)))
            if slow and not host_released:
                _append_calc_note(calc_notes_out,'pace','系统宿主',f'维持节奏，临界增量 +{delta_climax} → +{delta_climax//2}，体耗照计')
                delta_climax //= 2
                if (active_spec_adv == 'hold' and spec_ready_adv
                        and not ended and participants_now and intl.get('privacy') == 'locked_private'):
                    delta_climax //= 2
                    hold_spec_triggered = True
                    spec_triggered_name = 'hold'
                    if spec_map_adv.get('trial'):
                        spec_map_adv['used'] = True
                        spec_map_adv.pop('trial_committed_turn', None)
                        spec_ready_adv = False
                    _append_calc_note(calc_notes_out,'pace','系统宿主',f'临界维持专精生效：临界增量再次减半至 +{delta_climax}，体耗照计','positive')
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

        if (not hold_spec_triggered and slow and not host_released
                and active_spec_adv == 'hold' and spec_ready_adv
                and not ended and participants_now and intl.get('privacy') == 'locked_private'):
            hold_spec_triggered = True
            spec_triggered_name = 'hold'
            if spec_map_adv.get('trial'):
                spec_map_adv['used'] = True
                spec_map_adv.pop('trial_committed_turn', None)
                spec_ready_adv = False
            _append_calc_note(calc_notes_out, 'pace', '系统宿主', '临界维持专精生效：手口寸止稳住边缘节律', 'positive')

        # 亲密进行态按档位温和消耗独立耐力（与日间体力彻底解耦；宿主续航法则 L2+ 消耗减半；mental 心神专注再减 1 保底 1）
        host_law_prof = save_store.compute_host_stamina_profile(state)
        endure_lv_now = int(host_law_prof.get('endure_level', 0) or 0)
        acted = any(r.get('eligible',True) and (r.get('stim') or r.get('zone')) for r in touches)
        if category in ('A','B','C') and (intl.get('scene_active') or triggered_intimate or acted) and (not resumed or acted):
            tier_v_drain = vigor_loads(dict(state,buffs=beat_buffs) if beat_buffs is not None else state,vc,in_room_set)[category]
            cluster_vig_scale = min(1.6, 1.0 + 0.25 * max(0, int(beat_steps or 1) - 1))
            if cluster_vig_scale > 1.0:
                tier_v_drain = max(1, int(round(tier_v_drain * cluster_vig_scale)))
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
            sync_partners = released_with & climax_h_set
            agreed_sync = any(r['kind']=='sync_agreed' and r['heroine'] in sync_partners and r['occurred']
                              and panels_now[r['heroine']]['被动']>=4 and panels_now[r['heroine']]['体力']>=35
                              and current_room-{'徐志北'}=={r['heroine']} and not intl['tipsy_turns'].get(r['heroine'])
                              and panels_now['系统宿主']['体力']>0 for r in facts)
            sync_climax_floor = 65 if agreed_sync and not ended and cur_h_vig > 0 and intl.get('privacy')=='locked_private' else 75
            if (cur_h_climax >= sync_climax_floor or cur_h_des >= 85) and sync_partners and intl['scene_active']:
                synced_climax = True
                synced_climax_partners = set(sync_partners)
            prev_rel = int(hp.get('release_count', 0) or 0)
            prev_session_rel = int(hp.get('session_releases', 0) or 0)
            h_skills_rel = set(((state.get('mechanics') or {}).get('host_skills') or []))
            has_vp_rel = 'vitality_pacing' in h_skills_rel
            rel_cost = max(1,int(vc.get('release',12)) + int(charm_info.get('release_vigor_cost',12)) - 12)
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
            if intl.get('scene_active') and hp['session_releases'] == 2 and cur_h_vig >= 25:
                endurance_dom_heroines.update(released_with)
        else:
            if not intl.get('scene_active'):
                hp['session_releases'] = 0
            if cur_h_ref > 0:
                prev_ref_tick = cur_h_ref
                cur_h_ref = max(0, cur_h_ref - 1)
                if intl.get('scene_active') and male_service_hit and not ended:
                    if cur_h_ref > 0:
                        cur_h_ref = max(0, cur_h_ref - 1)
                    cur_h_vig = min(100, cur_h_vig + 5)
                    rekindle_lbl = '恢复期缩短 1 拍' if prev_ref_tick >= 2 else '恢复期提前结束'
                    _append_calc_note(
                        calc_notes_out, 'host_phys', '系统宿主',
                        f'不应期侍奉撩拨重燃：{rekindle_lbl}、耐力 +5',
                        'positive',
                    )
            # 严格分工：仅射精临界 climax>=80 驱动连蓄控场 edging_streak，常态 desire 不再重复触发
            if intl.get('scene_active') and cur_h_climax >= 80:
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
    _uncontrolled_backlash_hit = False
    for _bh_c in save_store.HEROINES:
        _st_bh = set(shame_ev.get(_bh_c) or ())
        if _event_tag('SHAME_09') in _st_bh:
            _uncontrolled_backlash_hit = True
            break
        if _event_tag('SHAME_14') in _st_bh:
            _same_h_dom = (_event_tag('DS_17') in set(ds_ev.get(_bh_c) or ())) or bool(_st_bh & creampie_tags)
            if not _same_h_dom:
                _uncontrolled_backlash_hit = True
                break
    if _uncontrolled_backlash_hit:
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
    eligible_keepsakes = []
    for item in new_keepsakes_created:
        claims = state['mechanics']['first_triggers'][item['owner']]
        key = 'keepsake:' + item['name']
        if key not in claims:
            claims.append(key)
            eligible_keepsakes.append(item)
    if eligible_keepsakes:
        ks0 = eligible_keepsakes[0]
        p_add, e_add = KEEPSAKE_NEW_ECON_REWARD
        econ_pts_bonus += p_add
        econ_exp_bonus += e_add
        owner_p = f"{ks0.get('owner', '')} · " if ks0.get('owner') else ''
        economy_notes.append(f"首次珍藏 {owner_p}「{ks0.get('name', '')}」（积分+{p_add}、经验+{e_add}）")
    if econ_pts_bonus > 0 or econ_exp_bonus > 0:
        host_panel['积分'] = int(host_panel.get('积分', 0) or 0) + econ_pts_bonus
        host_panel['经验值'] = int(host_panel.get('经验值', 0) or 0) + econ_exp_bonus

    # 6. 隔墙/同席潜行声响暴露风险与同栋楼女主疑心联动
    wv_list_ctrl = []
    if isinstance(wager_verdicts, dict):
        wv_list_ctrl = [wager_verdicts]
    elif isinstance(wager_verdicts, (list, tuple)):
        wv_list_ctrl = [w for w in wager_verdicts if isinstance(w, dict)]
    stealth_alert = False
    offroom_noise_suspects = []
    noise_threshold = 60
    stealth_flags_noise = collect_stealth_buff_flags(
        dict(state,buffs=beat_buffs) if beat_buffs is not None else state, active_cast=active_cast, location=cur_loc_w, sub_location=cur_sub_w,
    )
    _vig_st_n = state.get('vigilance') if isinstance(state.get('vigilance'), dict) else {}
    _vig_loc_n = '徐家主宅' if str(_vig_st_n.get('位置') or '').strip() == '徐家住宅' else str(_vig_st_n.get('位置') or '').strip()
    _cur_loc_n = '徐家主宅' if cur_loc_w == '徐家住宅' else cur_loc_w
    _xu_same_bldg_n = bool(_vig_loc_n in ('徐家主宅', '市中心顶层公寓') and _vig_loc_n == _cur_loc_n)
    present_set = in_room_set
    offroom_heroines = [h for h in (building_cast or ()) if h in save_store.HEROINES and h not in present_set]
    inroom_heroines = [h for h in present_set if h in save_store.HEROINES]
    semi_open_has_others = bool(
        intl.get('privacy') == 'semi_open'
        and (_xu_same_bldg_n or len((set(building_cast or ()) - present_set) & (set(save_store.HEROINES) | {'徐承邺'})) > 0)
    )
    ih = intl.setdefault('inter_heroine', {p: 0 for p in save_store.INTER_HEROINE_PAIRS})
    has_lv3_complicit_noise = (
        len(inroom_heroines) >= 2
        and '徐承邺' not in present_set
        and any(
            int(ih.get(f'{a}->{b}', 0) or 0) >= 3
            for a in inroom_heroines for b in inroom_heroines if a != b
        )
    )
    if intl.get('privacy') in ('thin_wall', 'under_cover') or semi_open_has_others:
        wet_thin_noise = 4 if (intl.get('privacy') == 'thin_wall' and onstage_max_wet >= 85) else 0
        raw_noise_add = (35 if climax_hit else 0) + max_shame_noise + wet_thin_noise
        noise_add = int(round(raw_noise_add * 0.6)) if semi_open_has_others else raw_noise_add
        if noise_add > 0 and stealth_flags_noise['zone_silence']:
            sil_names = '、'.join(stealth_flags_noise['zone_silence_names'][:2]) or '静默结界'
            noise_add = min(8, int(round(noise_add * 0.15))) if climax_hit else 0
            _append_calc_note(calc_notes_out, 'stealth', '', f'{sil_names}生效：隔墙/偷欢声响暴露已压制', 'positive')
        if noise_add > 0 and has_lv3_complicit_noise:
            reduced_lv3 = max(1, int(round(noise_add * 0.85)))
            if reduced_lv3 < noise_add:
                _append_calc_note(calc_notes_out, 'stealth', '', f'同室共谋默契掩护(Lv.3)：声响风险压减 -{noise_add - reduced_lv3}', 'positive')
                noise_add = reduced_lv3
        if noise_add > 0 and 'stealth_cover' in set(((state.get('mechanics') or {}).get('host_skills') or ())):
            reduced_noise = max(1, int(round(noise_add * 0.75)))
            if reduced_noise < noise_add:
                _append_calc_note(calc_notes_out, 'stealth', '', f'暗线风声掩护：隔墙声响风险压减 -{noise_add - reduced_noise}', 'positive')
                noise_add = reduced_noise
        cs_noise = save_store.normalize_concierge_services((state.get('shop') or {}).get('concierge_services'))
        cr_noise = cs_noise.get('active_clear_room') or {}
        if noise_add > 0 and int(cr_noise.get('turns', 0) or 0) > 0 and str(cr_noise.get('location') or '') == cur_loc_w:
            reduced_cr = max(1, int(round(noise_add * 0.70)))
            if reduced_cr < noise_add:
                _append_calc_note(calc_notes_out, 'stealth', '', f'黑卡清场掩护：隔墙声响风险压减 -{noise_add - reduced_cr}', 'positive')
                noise_add = reduced_cr
        if noise_add > 0:
            noise_cluster_scale = min(1.5, 1.0 + 0.2 * max(0, step_n - 1))
            noise_add = max(1, int(round(noise_add * noise_cluster_scale)))
            intl['noise_risk'] = min(100, int(intl.get('noise_risk', 0) or 0) + noise_add)
        else:
            extra_hr_cool = 15 * max(0, int(elapsed_minutes or 0) // 60)
            intl['noise_risk'] = max(0, int(intl.get('noise_risk', 0) or 0) - 10 * step_n - extra_hr_cool)
        has_ih_lv2 = any(
            int(ih.get(f'{a}->{b}', 0) or 0) >= 2
            for a in (offroom_heroines + inroom_heroines)
            for b in inroom_heroines
            if a != b
        )
        noise_threshold = 50 if has_ih_lv2 else 60
        if intl['noise_risk'] >= noise_threshold:
            stealth_alert = True
        if (not stealth_flags_noise['zone_silence'] and intl['noise_risk'] >= 75
                and offroom_heroines and _AUDIBLE_NOISE_PROSE_RE.search(str(prose_text or ''))):
            stealth_alert = True
            offroom_noise_suspects = sorted(offroom_heroines)
            _append_calc_note(
                calc_notes_out, 'stealth', '',
                f"隔墙高声响外泄：同栋 {'、'.join(offroom_noise_suspects)} 可能察觉动静",
                'warn',
            )
    else:
        extra_hr_cool = 15 * max(0, int(elapsed_minutes or 0) // 60)
        intl['noise_risk'] = max(0, int(intl.get('noise_risk', 0) or 0) - 15 * step_n - extra_hr_cool)

    # 天平 vigilance_evade 裁决同步作用于声响暴露风险
    has_vig_wager_win = False
    for _wv_n in wv_list_ctrl:
        if str(_wv_n.get('primary') or '').strip() != 'vigilance_evade':
            continue
        _wv_no = str(_wv_n.get('outcome') or '').strip()
        if _wv_no == 'crit_success':
            has_vig_wager_win = True
            before_nr = int(intl.get('noise_risk', 0) or 0)
            if before_nr > 0:
                intl['noise_risk'] = max(0, before_nr - 25)
                _append_calc_note(calc_notes_out, 'vigilance', '', f'天平高警戒周旋大胜：声响风险 -{before_nr - intl["noise_risk"]}', 'positive')
        elif _wv_no == 'rebound' and intl.get('privacy') in ('thin_wall', 'under_cover'):
            before_nr = int(intl.get('noise_risk', 0) or 0)
            intl['noise_risk'] = min(100, before_nr + 20)
            _append_calc_note(calc_notes_out, 'vigilance', '', f'天平高警戒周旋反噬：隔墙声响风险 +{intl["noise_risk"] - before_nr}', 'warn')
    if intl.get('privacy') in ('thin_wall', 'under_cover'):
        stealth_alert = int(intl.get('noise_risk', 0) or 0) >= noise_threshold

    # 已部署隐藏音视频装置：自然暴露漂移 + 0体力离线异常提示 + 100% 暴露没收失效状态机
    seized_devices = []
    _h_sk_dev = set(((state.get('mechanics') or {}).get('host_skills') or ()))
    _vig_t_dev = ((state.get('vigilance') or {}).get('目标') or {})
    _xcy_loc_dev = save_store.effective_npc_location(state, '徐承邺')
    _pres_dev = state.get('presence') or {}
    _panels_dev = state.get('panels') or {}
    _ctrs_dev = state.get('counters') or {}
    _mech_dev = state.get('mechanics') or {}
    _mast_dev = _mech_dev.get('masturbation_trace') if isinstance(_mech_dev.get('masturbation_trace'), dict) else {}
    _buffs_act_dev = ((state.get('buffs') or {}).get('actors') or {}) if isinstance(state.get('buffs'), dict) else {}
    _intel_dev = state.get('intel') if isinstance(state.get('intel'), dict) else {}
    _intel_done_dev = set(_intel_dev.get('held') or ()) | set(_intel_dev.get('consumed') or ())
    _intel_proof_dev = ((_mech_dev.get('host_opportunities') or {}).get('intel') or {}) if isinstance(_mech_dev.get('host_opportunities'), dict) else {}
    _cur_round_dev = max(0, int(((state.get('runtime') or {}).get('memory_round')) or 0))
    _deployed_list_dev = state.setdefault('items', {}).setdefault('deployed', [])
    _history_list_dev = state.setdefault('items', {}).setdefault('history', [])
    _kept_deployed = []
    for dev in _deployed_list_dev:
        if not isinstance(dev, dict):
            continue
        d_ch = save_store.device_channel(dev)
        if d_ch not in ('video', 'audio'):
            _kept_deployed.append(dev)
            continue
        d_loc = str(dev.get('location') or '').strip()
        if not d_loc:
            _kept_deployed.append(dev)
            continue
        occ_dev = [
            h for h in save_store.HEROINES
            if str((_pres_dev.get(h) or {}).get('location') or '').strip() == d_loc
        ]
        if _xcy_loc_dev == d_loc:
            occ_dev.append('徐承邺')
        if sleep_kind != 'overnight' and dev.get('hidden', True) and occ_dev:
            is_pro_d = str(dev.get('system_effect') or '').strip() == 'deploy_device:camera_pro'
            base_drift = 1 if is_pro_d else 2
            high_vig_occ = any(int((_vig_t_dev.get(w) or {}).get('警惕', 0) or 0) >= 40 for w in occ_dev if w in _vig_t_dev) or ('徐承邺' in occ_dev)
            drift_step = base_drift + (2 if high_vig_occ else 0)
            if 'stealth_cover' in _h_sk_dev and not high_vig_occ:
                drift_step = max(1, drift_step // 2)
            dev['detected_risk'] = min(100, int(dev.get('detected_risk') or 0) + drift_step * step_n)

        # 100% 暴露没收失效：从 deployed 移除入 archived，推高发现者怨怼与徐承邺警惕
        if int(dev.get('detected_risk') or 0) >= 100 and occ_dev:
            finder = '徐承邺' if '徐承邺' in occ_dev else max(
                occ_dev,
                key=lambda w: int((_vig_t_dev.get(w) or {}).get('警惕', 0) or 0),
            )
            spot_s = str(dev.get('spot') or '隐蔽角落')
            seized_rec = copy.deepcopy(dev)
            seized_rec['status'] = '已没收'
            seized_rec['signal_live'] = False
            seized_rec['seized_clock'] = str(clock_str or '').strip()[:32]
            seized_rec['seized_reason'] = f'在{d_loc}·{spot_s}被{finder}察觉拆除'
            seized_rec['usage_record'] = _merge_usage(
                seized_rec.get('usage_record'),
                f"[{str(clock_str or '').strip()}] 暴露风险达100%，于{d_loc}·{spot_s}被{finder}发现没收",
            )
            _history_list_dev.insert(0, save_store.normalize_item_dict(seized_rec))
            if '徐志北' in _vig_t_dev:
                zb_s = _vig_t_dev['徐志北']
                if finder == '徐承邺':
                    zb_s['警惕'] = min(100, int(zb_s.get('警惕', 0) or 0) + 12)
                    zb_s['发现'] = max(1, int(zb_s.get('发现', 0) or 0))
                    zb_s['发现几率'] = min(100, int(zb_s.get('发现几率', 0) or 0) + 25)
                    zb_s['动因'] = f'在{d_loc}查获隐蔽监控装置'
                else:
                    zb_s['警惕'] = min(100, int(zb_s.get('警惕', 0) or 0) + 6)
                    zb_s['发现几率'] = min(100, int(zb_s.get('发现几率', 0) or 0) + 15)
                    zb_s['动因'] = f'{finder}在{d_loc}察觉隐蔽装置风声外泄'
            if finder in save_store.HEROINES:
                f_mind = state.setdefault('npc_mind', {}).setdefault(finder, {})
                if isinstance(f_mind, dict):
                    f_mind['resentment'] = min(100, int(f_mind.get('resentment', 0) or 0) + 18)
                    f_mind['preoccupation'] = f'方才在{spot_s}发现可疑监控装置，心头震怒戒备'[:64]
                if finder in _vig_t_dev:
                    _vig_t_dev[finder]['警惕'] = min(100, int(_vig_t_dev[finder].get('警惕', 0) or 0) + 6)
            seized_devices.append({
                'id': str(dev.get('id') or ''),
                'name': str(dev.get('name') or '隐蔽装置'),
                'location': d_loc,
                'spot': spot_s,
                'finder': finder,
                'clock': str(clock_str or '').strip()[:32],
                'reason': seized_rec['seized_reason'],
            })
            _append_calc_note(
                calc_notes_out, 'stealth', finder,
                f"暗镜装置「{dev.get('name')}」暴露风险达 100%，已在{d_loc}·{spot_s}被{finder}发现没收！",
                'warn',
            )
            continue

        # 0 体力离线异常提示（纯确定性探测，帮助玩家决策是否花 8 体力切入主线深查）
        alert_obj = None
        if occ_dev:
            hot_summary = ''
            hot_kind = ''
            for h_o in occ_dev:
                if h_o not in save_store.HEROINES:
                    continue
                hp_o = _panels_dev.get(h_o) if isinstance(_panels_dev.get(h_o), dict) else {}
                des_o = int(hp_o.get('欲望', 0) or 0)
                unrel_o = int(_ctrs_dev.get(f'空耗_连续未纾解_{h_o}', 0) or 0)
                mast_o = int(_mast_dev.get(h_o, 0) or 0)
                has_vibe_o = any(
                    isinstance(b, dict) and b.get('modifier') == 'remote_vibe' and int(b.get('turns') or 0) > 0 and not b.get('spent')
                    for b in (_buffs_act_dev.get(h_o) or ())
                )
                if mast_o > 0 or des_o >= 60 or unrel_o >= 1 or has_vibe_o:
                    hot_kind = 'intimate'
                    hot_summary = (
                        f'拾获{h_o}压抑急促的异常喘息与细碎声响'
                        if d_ch == 'audio'
                        else f'探测到{h_o}独处举止异常躁动、呼吸紊乱'
                    )
                    break
            if not hot_summary:
                if '苏婉青' in occ_dev and 'INTEL-002' not in _intel_done_dev and 'INTEL-002' not in _intel_proof_dev:
                    hot_kind = 'intel'
                    hot_summary = '拾获苏婉青压低声音向外界汇报动向的通话声' if d_ch == 'audio' else '探测到苏婉青独自查看手机并记录主宅动向'
                elif '沈知韫' in occ_dev and 'INTEL-001' not in _intel_done_dev and 'INTEL-001' not in _intel_proof_dev:
                    hot_kind = 'intel'
                    hot_summary = '拾获沈知韫低声核对分部账目缺口的通话动静' if d_ch == 'audio' else '探测到沈知韫正在密查分部异常对账单据'
                elif '徐承邺' in occ_dev:
                    hot_kind = 'vigilance'
                    hot_summary = (
                        '探测到徐承邺正在此地核查并购/家宅动向'
                        if ('INTEL-003' not in _intel_done_dev and 'INTEL-003' not in _intel_proof_dev)
                        else '警报：探测到徐承邺已进入该区域活动'
                    )
            if hot_summary:
                alert_obj = {'level': 'hot', 'kind': hot_kind, 'summary': hot_summary[:80], 'clock': str(clock_str or '').strip()[:32], 'round': _cur_round_dev}
            else:
                who_s = '、'.join(occ_dev[:3])
                alert_obj = {
                    'level': 'info',
                    'kind': 'presence',
                    'summary': f'检测到{who_s}正在此区域活动',
                    'clock': str(clock_str or '').strip()[:32],
                    'round': _cur_round_dev,
                }
        else:
            alert_obj = {'level': 'idle', 'kind': 'quiet', 'summary': '室内静默无异常', 'clock': str(clock_str or '').strip()[:32], 'round': _cur_round_dev}
        dev['offline_alert'] = alert_obj
        _kept_deployed.append(dev)
    state['items']['deployed'] = _kept_deployed

    high_risk_devices = [
        {'id': d.get('id'), 'name': d.get('name'), 'location': d.get('location'), 'spot': d.get('spot'), 'detected_risk': int(d.get('detected_risk') or 0)}
        for d in _kept_deployed
        if isinstance(d, dict) and int(d.get('detected_risk') or 0) >= 60
    ]

    # 7. 禁忌激发转移（adrenaline_window, 2轮）与事后公开体面面具（public_mask, 3轮）
    adr_map = intl.setdefault('adrenaline_window', {h: {'turns': 0, 'source': ''} for h in save_store.HEROINES})
    pm_map = intl.setdefault('public_mask', {h: {'turns': 0, 'reason': ''} for h in save_store.HEROINES})
    adr_active_before = {
        h for h in save_store.HEROINES
        if int((adr_map.get(h) or {}).get('turns') or 0) > 0
    }
    adr_source_before = {
        h: str((adr_map.get(h) or {}).get('source') or '')
        for h in save_store.HEROINES
    }
    for hname in save_store.HEROINES:
        ae = adr_map.setdefault(hname, {'turns': 0, 'source': ''})
        if sleep_kind == 'overnight':
            ae['turns'] = 0
            ae['source'] = ''
        elif int(ae.get('turns') or 0) > 0:
            ae['turns'] = max(0, int(ae['turns']) - step_n)
            if ae['turns'] == 0:
                ae['source'] = ''
        pe = pm_map.setdefault(hname, {'turns': 0, 'reason': ''})
        if sleep_kind == 'overnight':
            pm_map[hname] = {'turns': 0, 'reason': ''}
        elif int(pe.get('turns') or 0) > 0:
            pe['turns'] = max(0, int(pe['turns']) - step_n)
            if pe['turns'] == 0:
                pe['reason'] = ''
                pe.pop('aftermath_ttl', None)

    # 触发源挂载激发转移（商战交锋 / 查岗擦肩 / 门外迫近 / 静音翻扣 / 修罗场升阶 / 突发香艳意外 / 潜行高压）
    biz_host_tags = {_event_tag('HOST_09'), _event_tag('HOST_10'), _event_tag('HOST_11')}
    vig_close_tags = {_event_tag('VIGILANCE_03'), _event_tag('VIGILANCE_04')}
    dep_ev = (events or {}).get('depravity_events') or {}
    has_biz_clash = any(t in biz_host_tags for t in host_ev)
    has_vig_close = (
        any(_event_tag('SHAME_08') in (shame_ev.get(h) or ()) for h in save_store.HEROINES)
        or any(_event_tag('DEPRAVITY_02') in (dep_ev.get(h) or ()) for h in save_store.HEROINES)
        or has_vig_wager_win
        or (not vig_caught_hit and any(bool(set(vtags or ()) & vig_close_tags) for vtags in vig_ev.values() if isinstance(vtags, list)))
    )
    extra_adr_list = [str(x).strip() for x in (extra_adrenaline_sources or ()) if str(x).strip()]
    has_imminent_door = 'imminent_door' in extra_adr_list
    has_mute_flip = 'phone_mute_flip' in extra_adr_list
    has_ih_spike = bool(ih_upgraded_pairs)
    has_erotic_dir = str(director_category or '').strip() in ('erotic_accident', 'high_tension')
    has_stealth_thrill = (
        intl.get('privacy') in ('thin_wall', 'under_cover', 'semi_open')
        and (int(intl.get('noise_risk', 0) or 0) >= 35 or stealth_alert)
    )
    adr_source = ''
    if has_imminent_door:
        adr_source = 'imminent_door'
    elif has_vig_close:
        adr_source = 'vigilance_close_call'
    elif has_mute_flip:
        adr_source = 'phone_mute_flip'
    elif has_ih_spike:
        adr_source = 'inter_heroine_spike'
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

    # 公开面具随本人在场的实际经历挂载；若退出亲密后暂不同室，保留 2 拍隔拍重逢计时；B 档偷吻遇第三人入场同步挂载
    priv_after = str(intl.get('privacy') or 'open_public')
    in_room_after = (
        set(after_room)
        if after_room is not None
        else (set(intl.get('present_actors') or ()) if isinstance(ss.get('present_actors'), list) else in_room_set)
    )
    exited_intimate = bool(was_scene_active and not intl.get('scene_active'))
    public_mask_mounted = []
    for hname in save_store.HEROINES:
        if hname in in_room_after and priv_after == 'locked_private':
            pm_map[hname] = {'turns': 0, 'reason': ''}
            continue
        if sleep_kind == 'overnight':
            continue
        pe_cur = pm_map.setdefault(hname, {'turns': 0, 'reason': ''})
        prev_aft_ttl = max(0, int(pe_cur.get('aftermath_ttl') or 0))
        if exited_intimate and (hname in previous_partners or hname in prev_present_set) and hname not in in_room_after:
            if int(pe_cur.get('turns') or 0) == 0:
                pm_map[hname] = {'turns': 0, 'reason': '', 'aftermath_ttl': 2}
            continue
        if priv_after in ('open_public', 'semi_open', 'thin_wall') and hname in in_room_after:
            had_intimate_history = (
                bool((intl.get('traces') or {}).get(hname))
                or (exited_intimate and hname in prev_present_set)
            )
            third_party_now = bool((in_room_after - {'徐志北', hname}) & (set(save_store.HEROINES) | {'徐承邺'}))
            b_tier_stolen_kiss = bool(
                third_party_now
                and str(category or 'A').upper() in ('B', 'C')
                and (
                    any(r['heroine'] == hname and r['kind'] == 'touch' and r.get('occurred') for r in facts)
                    or _event_tag('SHAME_19') in (shame_ev.get(hname) or ())
                    or bool(set(ds_ev.get(hname) or ()) & sensory_ds_tags)
                )
            )
            if (prev_aft_ttl > 0) or ((exited_intimate or location_changed) and had_intimate_history) or b_tier_stolen_kiss:
                reason_pm = 'stolen_contact_interrupted' if b_tier_stolen_kiss and not had_intimate_history else 'aftermath_reunion'
                pm_map[hname] = {'turns': 3, 'reason': reason_pm}
                public_mask_mounted.append({'heroine': hname, 'reason': reason_pm})
                continue
        if prev_aft_ttl > 0 and int(pe_cur.get('turns') or 0) == 0:
            next_aft = prev_aft_ttl - step_n
            if next_aft <= 0:
                pm_map[hname] = {'turns': 0, 'reason': ''}
            else:
                pm_map[hname] = {'turns': 0, 'reason': '', 'aftermath_ttl': next_aft}

    # 7.2 Basson 绝顶后催产素余温 / 极敏连潮窗（afterglow_window, 基础2轮/温柔安抚可续1轮）与 瞬时羞耻潮（acute_shame, 0..100）
    ag_map = intl.setdefault(
        'afterglow_window',
        {h: {'turns': 0, 'orgasm_count': 0, 'fluid_relief_grace': False, 'aftercare_extended': False} for h in save_store.HEROINES},
    )
    ac_map = intl.setdefault('acute_shame', {h: 0 for h in save_store.HEROINES})
    aftercare_triggered = []
    natural_recovery = {}
    acute_shame_peaks = []
    aff_ev_ag = (events or {}).get('affection_events') or {}
    reject_aff_set = {_event_tag('AFFECTION_01'), _event_tag('AFFECTION_02')}
    drain_ag_ds_set = {_event_tag('DS_10'), _event_tag('DS_17'), _event_tag('DS_18')}
    arousal_ag_ds_set = {
        _event_tag('DS_01'), _event_tag('DS_02'), _event_tag('DS_03'), _event_tag('DS_04'),
        _event_tag('DS_06'), _event_tag('DS_07'), _event_tag('DS_14'), _event_tag('DS_15'), _event_tag('DS_16'),
    }
    su_unlocked_ag = bool((state.get('mechanics') or {}).get('su_affection_85_unlocked'))
    # 7.15 成人快感依恋回流（非强迫/非断电/低芥蒂前提下：绝顶+1单场封顶+3；招牌敏感带首次跨级+2一次性里程碑）
    sia_map = intl.setdefault('session_intimate_aff', {h: 0 for h in save_store.HEROINES})
    coercive_shame_ia = {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13'), _event_tag('SHAME_14')}
    ds10_ia = _event_tag('DS_10')
    mind_ia = state.get('npc_mind') if isinstance(state.get('npc_mind'), dict) else {}
    mech_ia = state.setdefault('mechanics', save_store.default_mechanics())
    ft_ia = mech_ia.setdefault('first_triggers', {h: [] for h in save_store.HEROINES})
    if sleep_kind != 'overnight':
        leveled_sig_by_h = {}
        for lv_row in leveled_this_turn:
            lh = lv_row.get('heroine')
            lz = lv_row.get('zone')
            if lh in save_store.HEROINES and lz == save_store.HEROINE_SIGNATURE_ZONES.get(lh):
                leveled_sig_by_h.setdefault(lh, []).append(lv_row)
        for hname in (in_room_set & set(save_store.HEROINES)):
            hp_ia = panels_now.get(hname)
            if not isinstance(hp_ia, dict):
                continue
            h_s_ia = set(shame_ev.get(hname) or ())
            h_a_ia = set(aff_ev_ag.get(hname) or ())
            h_d_ia = set(ds_ev.get(hname) or ())
            _cm_row = (consent_map or {}).get(hname) if isinstance(consent_map, dict) else None
            c_state_ia = (str(_cm_row.get('state') or '') if isinstance(_cm_row, dict)
                          else (str(_cm_row) if isinstance(_cm_row, str) else ''))
            res_ia = int(((mind_ia.get(hname) or {}).get('resentment')) or 0)
            sta_ia = int(hp_ia.get('体力', 100) or 0)
            safe_for_ia = (
                hname not in stopped
                and not (h_a_ia & reject_aff_set)
                and ds10_ia not in h_d_ia
                and not (h_s_ia & coercive_shame_ia)
                and sta_ia > 15
                and res_ia < 30
                and c_state_ia not in CONSENT_VIOLATION
            )
            if not safe_for_ia:
                continue
            cap_ia = (95 if su_unlocked_ag else 85) if hname == '苏婉青' else 100
            cur_aff_ia = int(hp_ia.get('好感', 0) or 0)
            cur_dep_ia = int(hp_ia.get('堕落', 0) or 0)
            # A) 绝顶依恋回流：非强迫高潮且达好感门槛或堕落≥15，单场每女主上限 +3
            used_sia = max(0, int(sia_map.get(hname, 0) or 0))
            if (hname in climax_h_set and used_sia < 3
                    and (cur_aff_ia >= COY_AFF_FLOORS.get(hname, 60) or cur_dep_ia >= 15)):
                clx_cr = _credit(hp_ia, '好感', 1, cap_ia)
                if clx_cr['effective'] > 0:
                    sia_map[hname] = used_sia + clx_cr['effective']
                    _append_calc_note(calc_notes_out, 'affection', hname, f'{hname} 绝顶沉溺依恋：好感 +{clx_cr["effective"]}（本场 {sia_map[hname]}/3）', 'positive')
            # B) 招牌敏感带开发首次跨级（Lv.1/2/3）：永久一次性里程碑 +2（不受单场上限约束）
            h_claims = ft_ia.setdefault(hname, [])
            for lv_row in leveled_sig_by_h.get(hname, ()):
                for crossed in range(int(lv_row['old_level']) + 1, int(lv_row['new_level']) + 1):
                    if crossed not in (1, 2, 3):
                        continue
                    sig_key = f"aff_sig:{lv_row['zone']}:{crossed}"
                    if sig_key in h_claims:
                        continue
                    h_claims.append(sig_key)
                    sig_cr = _credit(hp_ia, '好感', 2, cap_ia)
                    if sig_cr['effective'] > 0:
                        _append_calc_note(
                            calc_notes_out, 'affection', hname,
                            f'{hname} 招牌敏感带「{lv_row["label"]}」升至 Lv.{crossed} 沉溺依恋：好感 +{sig_cr["effective"]}',
                            'positive',
                        )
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
                or hname in participants_now
                or (h_d_tags_ag & arousal_ag_ds_set)
                or bool(h_acts_ag)
            )
            resting_here = (prev_ag_turns > 0 and not re_arousal_ag and not h_s_tags_ag
                            and not (h_d_tags_ag & drain_ag_ds_set) and hname in in_room_set
                            and sleep_kind=='none' and not location_changed and not (h_d_tags_ag & {_event_tag('DS_08'),_event_tag('DS_09')}))
            if resting_here:
                cap = 88 if panels_now[hname].get('怀孕') else 100
                natural_recovery[hname] = _credit(panels_now[hname],'体力',2,cap)
                _append_calc_note(calc_notes_out,'aftercare',hname,f"{hname} 余温休息 " + _receipt_text({'体力':natural_recovery[hname]}))
            aftercare_hit = bool(
                resting_here and not ag_slot.get('aftercare_extended') and hname not in stopped
                and care.get(hname) == 'accepted'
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
                care_credits = {}
                aff_added_ag = 0
                sta_added_ag = 0
                res_healed_ag = 0
                if isinstance(hp_ag, dict):
                    cur_aff_ag = int(hp_ag.get('好感', 0) or 0)
                    cap_ag = (95 if su_unlocked_ag else 85) if hname == '苏婉青' else 100
                    sag_bonus_ag = 1 if prev_sag_map.get(hname, 0) > 0 else 0
                    ag_aff_step = 1 + int((HEROINE_PHYS_PROFILE.get(hname) or {}).get('aftercare_aff_bonus') or 0) + sag_bonus_ag
                    ag_sta_step = 4 + int((HEROINE_PHYS_PROFILE.get(hname) or {}).get('aftercare_sta_bonus') or 0)
                    care_credits = {'好感': _credit(hp_ag,'好感',ag_aff_step,cap_ag),
                                    '体力': _credit(hp_ag,'体力',ag_sta_step,cap)}
                    aff_added_ag = care_credits['好感']['effective']
                    sta_added_ag = care_credits['体力']['effective']
                    cur_des_ag = int(hp_ag.get('欲望', 0) or 0)
                    if cur_des_ag > 52:
                        hp_ag['欲望'] = max(45, cur_des_ag - 10)
                ms_ag = mind_all_ag.get(hname)
                if isinstance(ms_ag, dict) and int(ms_ag.get('resentment') or 0) > 0:
                    old_r_ag = int(ms_ag['resentment'])
                    has_si_ag = 'social_insight' in set(((state.get('mechanics') or {}).get('host_skills') or ()))
                    res_heal_amt = (15 if prev_sag_map.get(hname, 0) > 0 else 10) + (3 if has_si_ag else 0)
                    ms_ag['resentment'] = max(0, old_r_ag - res_heal_amt)
                    res_healed_ag = old_r_ag - ms_ag['resentment']
                ctrs_ag = state.get('counters')
                if isinstance(ctrs_ag, dict):
                    ctrs_ag[f'空耗_连续未纾解_{hname}'] = 0
                sag_tag_txt = '（同频余韵加成）' if prev_sag_map.get(hname, 0) > 0 else ''
                care_text = f'{hname} 接受余温照料{sag_tag_txt} ' + _receipt_text(care_credits) + ('，芥蒂有所缓和' if res_healed_ag else '')
                aftercare_triggered.append({
                    'text': care_text, 'credits': care_credits,
                    'heroine': hname,
                    'aff_delta': aff_added_ag,
                    'sta_delta': sta_added_ag,
                    'res_healed': res_healed_ag,
                })
                _append_calc_note(
                    calc_notes_out, 'aftercare', hname,
                    care_text,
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
                    rem_ag = min(3, prev_ag_turns) if not was_ext else max(0, prev_ag_turns - step_n)
                    ext_next = True
                    grace_next = bool(rem_ag > 0)
                elif re_arousal_ag:
                    rem_ag = max(0, prev_ag_turns - step_n)
                    ext_next = was_ext
                    grace_next = False
                else:
                    rem_ag = max(0, prev_ag_turns - step_n)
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
                    if semi_open_has_others:
                        ac_gain += 16
                        _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 虚掩门廊同栋有人：门缝暴露瞬羞 +16', 'positive')
                elif semi_open_has_others and (hname in climax_h_set or _event_tag('SHAME_19') in h_s_tags_ag or bool(h_acts_ag)):
                    ac_gain += 16
                    _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 虚掩门廊同栋有人：门缝暴露瞬羞 +16', 'positive')
                h_wd_tr_ac = collect_equipped_wardrobe_traits(state, hname)
                if bool({'open_crotch', 'collar_leash'} & h_wd_tr_ac) and hname in heroine_c_intensity:
                    ac_gain += 18
                if hname in climax_h_set or (int(wet_map.get(hname, 0) or 0) >= 75 and priv_after != 'locked_private' and hname in heroine_c_intensity):
                    ac_gain += 20
                elif int(wet_map.get(hname, 0) or 0) >= 75 and priv_after in ('open_public', 'semi_open', 'thin_wall') and sleep_kind == 'none':
                    # 高湿泛滥在半公开/隔墙/人前即便未在亲密推进中，亦会激起真实瞬时羞潮反差
                    ac_gain += 10 if int(wet_map.get(hname, 0) or 0) >= 90 else 8
                if hname in ruined_climax_set:
                    ac_gain += 10
                if _event_tag('SHAME_20') in h_s_tags_ag:
                    ac_gain += 35
                elif op_code == 'keepsake_action' and (operation or {}).get('action_type') == 'confront':
                    ks_id_ac = str((operation or {}).get('keepsake_id') or '').strip()
                    ks_ac_obj = next((k for k in ks_list if isinstance(k, dict) and k.get('id') == ks_id_ac), None)
                    if (ks_ac_obj or {}).get('owner') == hname:
                        ac_gain += 35
                elif hname in ks_owner_aware_revealed:
                    ac_gain += 35
                if op_code == 'keepsake_action' and (operation or {}).get('action_type') == 'use_intimate':
                    ks_id_u = str((operation or {}).get('keepsake_id') or '').strip()
                    ks_u_obj = next((k for k in ks_list if isinstance(k, dict) and k.get('id') == ks_id_u), None)
                    if (ks_u_obj or {}).get('owner') == hname:
                        ac_gain += 15
                        _append_calc_note(calc_notes_out, 'keepsake', hname, f'{hname} 贴身珍藏亲密复用：瞬时羞潮 +15', 'positive')
                if red_mark_acute_bonus.get(hname):
                    ac_gain += int(red_mark_acute_bonus[hname])
                if cocoon_ac_bonus.get(hname):
                    ac_gain += int(cocoon_ac_bonus[hname])
                if fertile_risk_ac_bonus.get(hname):
                    ac_gain += int(fertile_risk_ac_bonus[hname])
                if luteal_chest_ac_bonus.get(hname):
                    ac_gain += int(luteal_chest_ac_bonus[hname])
                _charm_bt_set_ac = {h for h in (charm_bt_heroines or ()) if h in save_store.HEROINES}
                if hname in _charm_bt_set_ac:
                    ac_gain += 6
                    _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 魅力压迫破欲：瞬时羞耻反差 +6', 'positive')
                fl_turns_ac = max((int(b.get('turns') or 0) for b in (buffs_all.get(hname) or ()) if save_store.is_fluid_lock(b)), default=0)
                if (fl_turns_ac >= 17 and not bool((ag_map.get(hname) or {}).get('fluid_relief_grace'))
                        and priv_after in ('open_public', 'semi_open', 'thin_wall') and sleep_kind == 'none'):
                    ac_gain += 10
                    if hname == '苏婉青' and ('徐承邺' in in_room_set or cur_loc_w == '徐家主宅'):
                        ac_gain += 6
                # 风险即春药：高警惕/徐承邺同栋/查岗或潜行激发窗内的非强迫亲密，放大瞬时羞耻潮(+12)与生理湿润(+6)
                _vig_st_ac = state.get('vigilance') if isinstance(state.get('vigilance'), dict) else {}
                _vig_loc_ac = str(_vig_st_ac.get('位置') or '外地').strip()
                _vig_loc_ac = '徐家主宅' if _vig_loc_ac == '徐家住宅' else _vig_loc_ac
                _cur_loc_ac = '徐家主宅' if cur_loc_w == '徐家住宅' else cur_loc_w
                _xu_same_bldg_ac = bool(_vig_loc_ac in ('徐家主宅', '市中心顶层公寓') and _vig_loc_ac == _cur_loc_ac)
                _h_vig_ac = int((((_vig_st_ac.get('目标') or {}).get(hname) or {}).get('警惕')) or 0)
                _adr_vig_ac = bool(
                    adr_source == 'vigilance_close_call'
                    or (hname in adr_active_before and adr_source_before.get(hname) == 'vigilance_close_call')
                )
                _hp_sta_ac = int(((panels_now.get(hname) or {}).get('体力')) or 100)
                _h_aff_ac = set(aff_ev_ag.get(hname) or ())
                _h_ds_ac = set(ds_ev.get(hname) or ())
                _safe_vig_erotic = (
                    (hname in heroine_c_intensity or hname in climax_h_set)
                    and sleep_kind == 'none'
                    and hname not in stopped
                    and _hp_sta_ac > 15
                    and not (_h_aff_ac & reject_aff_set)
                    and ds10_ia not in _h_ds_ac
                    and not (h_s_tags_ag & coercive_shame_ia)
                )
                if _safe_vig_erotic and (_h_vig_ac >= 40 or _xu_same_bldg_ac or _adr_vig_ac):
                    ac_gain += 12
                    wet_map[hname] = min(100, int(wet_map.get(hname, 0) or 0) + 6)
                    _append_calc_note(calc_notes_out, 'vigilance', hname, f'{hname} 🔥 禁忌高危偷情反差：瞬时羞潮 +12、生理湿润 +6', 'positive')
                # 被动 Lv.2 认知欺诈滤镜（偷情/半公开暗触瞬羞 +6）与三大横向专精实战闭环（hold / compare / swap）
                _raw_pas_ac = (panels_now.get(hname) or {}).get('被动', 0)
                if isinstance(_raw_pas_ac, int):
                    _h_pas_ac = _raw_pas_ac
                else:
                    _mp_ac = re.search(r'(\d+)', str(_raw_pas_ac or 0))
                    _h_pas_ac = int(_mp_ac.group(1)) if _mp_ac else 0
                _non_coercive_ac = (
                    sleep_kind == 'none'
                    and hname not in stopped
                    and _hp_sta_ac > 15
                    and not (_h_aff_ac & reject_aff_set)
                    and ds10_ia not in _h_ds_ac
                    and not (h_s_tags_ag & coercive_shame_ia)
                )
                _has_erotic_probe_ac = bool(
                    hname in heroine_c_intensity
                    or hname in climax_h_set
                    or bool(h_acts_ag)
                    or (_event_tag('SHAME_19') in h_s_tags_ag)
                )
                if _non_coercive_ac and _h_pas_ac >= 2 and _has_erotic_probe_ac and priv_after in ('thin_wall', 'under_cover', 'semi_open', 'open_public'):
                    ac_gain += 6
                    _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 被动Lv.2认知欺诈滤镜：偷情/暗触心理反差放大，瞬羞 +6', 'positive')
                if _non_coercive_ac and hold_spec_triggered and hname in participants_now:
                    _h_org_hd = int(((panels_now.get(hname) or {}).get('高潮')) or 0)
                    if _h_org_hd >= 75 or hname in prev_held_set or int(hp.get('edging_streak', 0) or 0) >= 1:
                        ac_gain += 5
                        wet_map[hname] = min(100, int(wet_map.get(hname, 0) or 0) + 5)
                        _append_calc_note(calc_notes_out, 'pace', hname, f'{hname} 临界维持专精：压稳边缘节律，瞬羞 +5、湿润 +5', 'positive')
                if _non_coercive_ac and active_spec_adv == 'compare' and spec_ready_adv and _has_erotic_probe_ac:
                    ac_gain += 8
                    spec_triggered_name = 'compare'
                    if spec_map_adv.get('trial'):
                        spec_map_adv['used'] = True
                        spec_map_adv.pop('trial_committed_turn', None)
                        spec_ready_adv = False
                    _append_calc_note(calc_notes_out, 'pace', hname, f'{hname} 反差拿捏专精：戳破人前人后反差破绽，瞬羞 +8', 'positive')
                if rv_ac_bonus.get(hname):
                    ac_gain += int(rv_ac_bonus[hname])
                if zi_ac_bonus.get(hname):
                    ac_gain += int(zi_ac_bonus[hname])
                if buff_extra_ac_bonus.get(hname):
                    ac_gain += int(buff_extra_ac_bonus[hname])
                # 自渎余韵残留期遭试探/触碰：心虚瞬羞 +10（当轮 SHAME_20 已加 +35 不重复叠加）
                _mast_ac_turns = int(((state.get('mechanics') or {}).get('masturbation_trace') or {}).get(hname, 0) or 0)
                if (_mast_ac_turns > 0 and _non_coercive_ac and _event_tag('SHAME_20') not in h_s_tags_ag
                        and (_has_erotic_probe_ac or any(r['kind'] in ('touch', 'sense') and r['heroine'] == hname and r.get('occurred') for r in facts))):
                    ac_gain += 10
                    _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 自渎余韵未消遭试探：心虚瞬羞 +10', 'positive')
                # 认知失调余震窗遭戳破/近距试探：瞬时羞潮 +8（优先兼读 pre_micro_states 防止 _derive_lifecycle 提前清零）
                _ms_ac_slot = ((state.get('micro_states') or {}).get(hname) or {}) if isinstance(state.get('micro_states'), dict) else {}
                _pre_ms_ac_slot = ((pre_micro_states or {}).get(hname) or {}) if isinstance(pre_micro_states, dict) else {}
                _has_cd_ac = bool(_pre_ms_ac_slot.get('confusion_debt')) or bool(_ms_ac_slot.get('confusion_debt'))
                if _non_coercive_ac and _has_cd_ac and _has_erotic_probe_ac:
                    ac_gain += 8
                    _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 认知失调余震遭戳破：瞬时羞潮 +8', 'positive')
                # 高堕落「带怨沉沦·躯体叛变」反差（30<=resentment<55 且 dep>=45 私密接触非强迫/非断电）：瞬时羞潮 +12
                _res_ac_now = int(((mind_all_ag.get(hname) or {}).get('resentment')) or 0)
                _dep_ac_now = int(((panels_now.get(hname) or {}).get('堕落')) or 0)
                if (30 <= _res_ac_now < 55 and _dep_ac_now >= 45 and priv_after == 'locked_private'
                        and sleep_kind == 'none' and hname not in stopped and _hp_sta_ac > 15
                        and _event_tag('AFFECTION_02') not in _h_aff_ac
                        and not (h_s_tags_ag & coercive_shame_ia)
                        and (hname in heroine_c_intensity or hname in participants_now or bool(h_acts_ag))):
                    ac_gain += 12
                    _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 带怨沉沦·躯体叛变反差：瞬时羞潮 +12', 'positive')
                # 修罗场暗流同室张力：Lv.1 疑心端倪暗触 +6；Lv.2 撞破掌握高防期把柄窒息 +12；嫉妒观测者 A 本尊同室竞艳燥热 +8
                _ih_room_obs = [o for o in inroom_heroines if o != hname]
                if _ih_room_obs and _non_coercive_ac and _has_erotic_probe_ac:
                    _max_ih_in_room = max((int(ih.get(f'{o}->{hname}', 0) or 0) for o in _ih_room_obs), default=0)
                    _h_dep_ih = int(((panels_now.get(hname) or {}).get('堕落')) or 0)
                    _h_aff_ih = int(((panels_now.get(hname) or {}).get('好感')) or 0)
                    if _max_ih_in_room == 1:
                        ac_gain += 6
                        _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 同室疑心暗流(Lv.1)暗触：瞬时羞潮 +6', 'positive')
                    elif _max_ih_in_room == 2 and _h_dep_ih < 30 and _h_aff_ih < 65:
                        ac_gain += 12
                        _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 同室撞破把柄压迫(Lv.2)：瞬时羞潮 +12', 'positive')
                if _ih_room_obs and _non_coercive_ac and any(int(ih.get(f'{hname}->{o}', 0) or 0) == 2 for o in _ih_room_obs):
                    ac_gain += 8
                    _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 修罗场嫉妒竞艳(Lv.2观测者)：瞬时羞潮 +8', 'positive')
                # 公开/半公开/隔墙且同室有第三人时，显性留痕（吻痕/红痕/指印/咬痕/精液残痕）带来暴露心虚 +8
                _third_parties_ac = (in_room_after - {'徐志北', hname}) & (set(save_store.HEROINES) | {'徐承邺'})
                if (_third_parties_ac and sleep_kind == 'none' and priv_after in ('open_public', 'semi_open', 'thin_wall')
                        and any(t.get('visible', True) and t.get('kind') in _EXPLICIT_EXPOSED_TRACE_KINDS for t in ((intl.get('traces') or {}).get(hname) or ()))):
                    ac_gain += 8
                    _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 显性留痕在旁人视线边缘：暴露心虚瞬羞 +8', 'positive')
                pm_bonus_ac = int((HEROINE_PHYS_PROFILE.get(hname) or {}).get('public_mask_acute_shame') or 0)
                _pm_applied_shen = False
                if pm_bonus_ac > 0 and ac_gain > 0 and (
                    priv_after in ('open_public', 'semi_open')
                    or int(((pm_map.get(hname) or {}).get('turns') or 0)) > 0
                ):
                    ac_gain += pm_bonus_ac
                    _pm_applied_shen = True
                _pm_active_now = int(((pm_map.get(hname) or {}).get('turns') or 0)) > 0
                _covert_touch_pm = bool(
                    hname in heroine_c_intensity or _event_tag('SHAME_19') in h_s_tags_ag
                    or rv_ac_bonus.get(hname) or any(r['kind'] == 'touch' and r['heroine'] == hname and r.get('occurred') for r in facts)
                )
                if _pm_active_now and priv_after != 'locked_private' and _non_coercive_ac and _covert_touch_pm and not _pm_applied_shen:
                    ac_gain += 10
                    _append_calc_note(calc_notes_out, 'shame', hname, f'{hname} 公开面具下暗触反差：瞬时羞潮 +10', 'positive')
            if ac_gain > 0:
                new_ac = min(100, cur_ac + ac_gain)
                if new_ac >= 50 and cur_ac < 50:
                    acute_shame_peaks.append(hname)
            else:
                ac_decay = 20 if (hname in in_room_set and priv_after == 'locked_private' and str(category or 'A').upper() in ('A', 'B')) else 15
                new_ac = max(0, cur_ac - ac_decay)
            ac_map[hname] = new_ac
            if hname in synced_climax_partners:
                sag_map_init[hname] = 2
            elif sleep_kind == 'overnight':
                sag_map_init[hname] = 0
            elif prev_sag_map.get(hname, 0) > 0:
                sag_map_init[hname] = max(0, prev_sag_map[hname] - step_n)

    # 7.3 水下自然生理态：酒意（tipsy_turns）与短暂打断后的询问机会（withdrawal_tracker）
    tipsy_map = intl.setdefault('tipsy_turns', {h: 0 for h in save_store.HEROINES})
    wd_tr_map = intl.setdefault('withdrawal_tracker', {h: {'armed': False, 'turns': 0} for h in save_store.HEROINES})
    tipsy_mounted = []
    withdrawal_triggered = []
    drink_targets = participants('drink')
    sober_targets = participants('sober')
    if sleep_kind == 'overnight':
        for hname in save_store.HEROINES:
            tipsy_map[hname] = 0
            wd_tr_map[hname] = {'armed': False, 'turns': 0}
    else:
        for hname in save_store.HEROINES:
            # 酒意（快连拍按 beat_steps 精算衰减）
            cur_tp = max(0, min(3, int(tipsy_map.get(hname, 0) or 0)))
            has_wine_buff = any(
                isinstance(b, dict) and b.get('modifier') == 'wine' and int(b.get('turns') or 0) > 0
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
                tipsy_map[hname] = max(0, cur_tp - step_n)

            # 短暂打断后的询问与重燃窗：仅由实际打断（如来电）写入 turns，不因普通切场武装
            if wd_tr_map[hname]['turns']:
                withdrawal_triggered.append(hname)

    ctrl_map = intl.setdefault('control', dict(save_store.DEFAULT_HEROINE_CONTROL))
    aff_ev = (events or {}).get('affection_events') or {}
    biz_ctrl_gain = 0
    if _event_tag('HOST_11') in host_ev:
        biz_ctrl_gain = 12
    elif _event_tag('HOST_10') in host_ev:
        biz_ctrl_gain = 8
    elif _event_tag('HOST_09') in host_ev:
        biz_ctrl_gain = 4
    aff01_ctrl = _event_tag('AFFECTION_01')
    aff02_ctrl = _event_tag('AFFECTION_02')
    sh20_ctrl = _event_tag('SHAME_20')
    room_heroines_ctrl = [h for h in (in_room_set & set(save_store.HEROINES))]
    for hname in room_heroines_ctrl:
        cur_c = int(ctrl_map.get(hname, save_store.DEFAULT_HEROINE_CONTROL[hname]))
        pos_d = biz_ctrl_gain
        neg_d = 0
        h_s_tags = set(shame_ev.get(hname) or ())
        h_a_tags = set(aff_ev.get(hname) or ())
        safe_ctrl_erotic = (
            hname not in stopped
            and not ended
            and not h_a_tags.intersection({aff01_ctrl, aff02_ctrl})
            and not bool(h_s_tags & coercive_shame_ia)
        )
        # Only an actual handover changes the balance of a private interaction.
        handover = any(r['kind']=='hand_over' and r['heroine']==hname and r['occurred'] for r in facts)
        if (handover and safe_ctrl_erotic
                and intl.get('privacy')=='locked_private' and in_room_set - {'徐志北'} == {hname}
                and panels_now[hname]['体力'] >= 35
                and not is_heavy_drunk(state, hname, facts=facts, cur_sta=panels_now[hname]['体力'], prose_text=prose_text)
                and not (state['npc_mind'][hname].get('relations') or {}).get('pending')):
            pos_d += 4 if panels_now[hname]['被动'] >= 3 else 3
        # 横向专精「攻守易形 (swap)」：私密亲密中诱发主动交权/侍奉/主动贴近，赋予主导+2、欲望+4、瞬羞+6
        _reciprocal_swap = any(
            r.get('heroine') == hname and r.get('occurred') and r.get('eligible', True)
            and (r.get('stim') in ('service', 'reciprocal') or (r.get('kind') == 'touch' and r.get('initiator') == hname))
            for r in facts
        )
        if (active_spec_adv == 'swap' and spec_ready_adv and safe_ctrl_erotic
                and intl.get('privacy') == 'locked_private' and (intl.get('scene_active') or triggered_intimate or handover)
                and (handover or _reciprocal_swap or (male_service_hit and hname in participants_now))):
            pos_d += 2
            hp_sw = panels_now.get(hname)
            if isinstance(hp_sw, dict):
                hp_sw['欲望'] = min(100, int(hp_sw.get('欲望', 0) or 0) + 4)
            ac_map[hname] = min(100, int(ac_map.get(hname, 0) or 0) + 6)
            spec_triggered_name = 'swap'
            if spec_map_adv.get('trial'):
                spec_map_adv['used'] = True
                spec_map_adv.pop('trial_committed_turn', None)
                spec_ready_adv = False
            _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 攻守易形专精：主客倒错反客为主，主导 +2、欲望 +4、瞬羞 +6', 'positive')
        for wv_item in wv_list_ctrl:
            wv_tgt = str(wv_item.get('target') or '').strip()
            if not wv_tgt and len(room_heroines_ctrl) == 1:
                wv_tgt = room_heroines_ctrl[0]
            if wv_tgt != hname:
                continue
            wv_out = str(wv_item.get('outcome') or '').strip()
            if wv_out == 'crit_success' and safe_ctrl_erotic:
                pos_d += 4
                _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 前置天平大胜破防：权力天平主导 +4', 'positive')
            elif wv_out == 'rebound':
                neg_d += 3
                _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 前置天平反噬生变：权力天平回落 -3', 'warn')
        h_wd_tr_ctrl = collect_equipped_wardrobe_traits(state, hname)
        if (safe_ctrl_erotic and 'collar_leash' in h_wd_tr_ctrl
                and (hname in heroine_c_intensity or bool((body_acts or {}).get(hname)))):
            pos_d += 2
            _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 佩戴项圈亲密支配：权力天平主导 +2', 'positive')
        if (safe_ctrl_erotic and intl.get('privacy') == 'locked_private'
                and (hname in heroine_c_intensity or bool((body_acts or {}).get(hname)))
                and any(isinstance(b, dict) and b.get('modifier') == 'restraint' and int(b.get('turns') or 0) > 0 for b in (buffs_all.get(hname) or ()))):
            pos_d += 3
            _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 支配契约丝带私密轻缚：权力天平主导 +3', 'positive')
        if (safe_ctrl_erotic
                and (hname in heroine_c_intensity or bool((body_acts or {}).get(hname)) or intl.get('scene_active'))
                and any(isinstance(b, dict) and b.get('modifier') == 'sensory_lock' and int(b.get('turns') or 0) > 0 for b in (buffs_all.get(hname) or ()))):
            pos_d += 2
            _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 深渊鎏金支配神匣主导锁压：权力天平主导 +2', 'positive')
        for wv_pb in wv_list_ctrl:
            wv_pb_ids = set(((wv_pb.get('stakes_committed') or {}).get('ids') or ()))
            if str(wv_pb.get('outcome') or '') == 'crit_success' and 'points_bribe' in wv_pb_ids:
                wv_pb_tgt = str(wv_pb.get('target') or '').strip()
                if (not wv_pb_tgt and len(room_heroines_ctrl) == 1) or wv_pb_tgt == hname:
                    if safe_ctrl_erotic:
                        ac_map[hname] = min(100, int(ac_map.get(hname, 0) or 0) + 6)
                        _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 黑卡暗线打点大胜：压场瞬羞 +6', 'positive')
                    intl['noise_risk'] = max(0, int(intl.get('noise_risk', 0) or 0) - 10)
        if safe_ctrl_erotic and sh20_ctrl in h_s_tags:
            pos_d += 4
            _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 私密自渎被撞破把柄在握：权力天平主导 +4', 'positive')
        _ks_confront_hit = False
        if (safe_ctrl_erotic and op_code == 'keepsake_action' and (operation or {}).get('action_type') == 'confront'):
            _ks_c_id = str((operation or {}).get('keepsake_id') or '').strip()
            _ks_c_obj = next((k for k in ks_list if isinstance(k, dict) and k.get('id') == _ks_c_id), None)
            if (_ks_c_obj or {}).get('owner') == hname:
                _ks_confront_hit = True
        elif safe_ctrl_erotic and hname in ks_owner_aware_revealed:
            _ks_confront_hit = True
            _ow_p_ft = panels_now.get(hname)
            if isinstance(_ow_p_ft, dict):
                _cur_sh_ft = int(_ow_p_ft.get('羞耻', 100) or 0)
                if _cur_sh_ft > 0:
                    _ow_p_ft['羞耻'] = max(0, _cur_sh_ft - 1)
        if _ks_confront_hit:
            _ow_p_c = panels_now.get(hname) or {}
            if int(_ow_p_c.get('羞耻', 100) or 0) < 75 or int(_ow_p_c.get('堕落', 0) or 0) >= 15:
                pos_d += 2
                _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 贴身珍藏把柄施压：权力天平主导 +2', 'positive')
        _climax_ctrl_paid = False
        if (safe_ctrl_erotic and hname in climax_h_set and hname not in ruined_climax_set
                and int((panels_now.get(hname) or {}).get('堕落', 0) or 0) >= 60):
            pos_d += 2
            _climax_ctrl_paid = True
            _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 深沉堕落合意绝顶：权力天平主导 +2', 'positive')
        _priv_ctrl_room = intl.get('privacy') in ('locked_private', 'thin_wall', 'under_cover')
        _non_dom_lock_shame = {_event_tag('SHAME_09'), _event_tag('SHAME_11'), _event_tag('SHAME_12'), _event_tag('SHAME_13')}
        _dom_eligible_now = bool(
            _priv_ctrl_room
            and hname not in stopped
            and not global_ended
            and not bool(h_s_tags & _non_dom_lock_shame)
        )
        _priv_dom_succeeded = bool(
            _dom_eligible_now
            and (
                hname in climax_h_set
                or bool(h_s_tags & creampie_tags)
                or heroine_c_intensity.get(hname) == 'heavy'
            )
        )
        if _dom_eligible_now:
            if fertile_risk_ac_bonus.get(hname):
                pos_d += 3
            elif bool(h_s_tags & creampie_tags):
                pos_d += 3
                _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 私密破界内射既成事实：权力天平主导 +3', 'positive')
            if hname in climax_h_set and hname not in ruined_climax_set and not _climax_ctrl_paid:
                pos_d += 2
                _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 私密绝顶失守：权力天平主导 +2', 'positive')
            if _event_tag('DEPRAVITY_07') in set(((events or {}).get('depravity_events') or {}).get(hname) or ()):
                pos_d += 2
                _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 事后掩痕背德共谋：权力天平主导 +2', 'positive')
        elif fertile_risk_ac_bonus.get(hname) and hname not in stopped and not global_ended:
            pos_d += 3
        oe_ctrl_bonus = int((HEROINE_PHYS_PROFILE.get(hname) or {}).get('over_edge_control_bonus') or 0)
        if hname in ruined_climax_set and hname not in stopped:
            ruined_ctrl = 3 + oe_ctrl_bonus
            pos_d += ruined_ctrl
            _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 寸止溃堤失守：权力天平主导 +{ruined_ctrl}', 'positive')
        elif hname in synced_climax_partners and oe_ctrl_bonus > 0 and hname not in stopped:
            pos_d += oe_ctrl_bonus
            _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 同频破防余震：权力天平主导 +{oe_ctrl_bonus}', 'positive')
        if (hname in first_lv3_heroines and safe_ctrl_erotic):
            pos_d += 2
            _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 部位首破极敏(Lv.3)：权力天平主导 +2', 'positive')
        if (hname in endurance_dom_heroines and safe_ctrl_erotic):
            pos_d += 2
            _append_calc_note(calc_notes_out, 'control', hname, f'{hname} 连续释放持久续航震撼：权力天平主导 +2', 'positive')
        if aff02_ctrl in h_a_tags and not _priv_dom_succeeded:
            neg_d += 12
        elif aff01_ctrl in h_a_tags:
            neg_d += 8
        if _event_tag('SHAME_09') in h_s_tags:
            neg_d += 10
        elif _event_tag('SHAME_14') in h_s_tags and not _priv_dom_succeeded:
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
    sources = intl['cue_sources']
    before_unlock = prev_cues_map
    prev_cues_map = {h:[cid for cid in ids if cid in sources[h] and _cue_allowed(intl,h,save_store.HEROINE_BODY_CUE_INDEX[cid])] for h,ids in prev_cues_map.items()}
    _record_cue_sources(intl,touches,current_room,max(1,int(state['runtime'].get('action_index') or 1)))
    new_cues_map = derive_heroine_body_cues(bd, intl['body_cues'], sources)
    intl['body_cues'] = new_cues_map
    body_cues_unlocked = []
    for hname in save_store.HEROINES:
        old_set = set(before_unlock.get(hname) or ())
        for cid in new_cues_map.get(hname) or ():
            if cid not in old_set and cid in save_store.HEROINE_BODY_CUE_INDEX:
                c_meta = save_store.HEROINE_BODY_CUE_INDEX[cid]
                body_cues_unlocked.append({'heroine': hname, 'id': cid, 'name': c_meta['name']})
                _append_calc_note(
                    calc_notes_out, 'body_cue_unlock', hname,
                    f'✨ 铭刻身体记忆锚点：{hname}【{c_meta["name"]}】（实际互动时可触发回响）',
                    'milestone',
                )
    cd_map = intl.setdefault('body_cue_cooldown', {h: 0 for h in save_store.HEROINES})
    in_room_heroines = [h for h in save_store.HEROINES if h in in_room_set]
    cue_triggered = detect_body_cue_triggers(
        player_input, prose_text, prev_cues_map, in_room_heroines, cooldown_map=cd_map, facts=facts,
    )
    triggered_heroines = {item['heroine'] for item in cue_triggered}
    paid_orders = {item['order'] for item in cue_triggered}
    cue_decisions = []
    for r in facts:
        if r['kind']!='touch':
            continue
        who = r['heroine']
        for cue in save_store.HEROINE_BODY_CUES[who]:
            if cue['id'] not in prev_cues_map.get(who,()) or not re.fullmatch(_CUE_PARTS[cue['id']],r['region']):
                continue
            decision = r['result']
            if decision=='confirmed':
                if r['order'] in paid_orders:
                    decision = 'credited'
                elif cd_map.get(who,0):
                    decision = 'cooldown'
                elif r.get('eligible') is False and r.get('rank',0)>1:
                    decision = 'tier_limit'
                else:
                    decision = 'covered'
            cue_decisions.append(dict(heroine=who,order=r['order'],id=cue['id'],result=decision))
    for hname in in_room_heroines:
        if hname not in triggered_heroines:
            cd_map[hname] = max(0, int(cd_map.get(hname, 0) or 0) - 1)
    wet_map_cue = intl.setdefault('wetness', {h: 0 for h in save_store.HEROINES})
    for hit in cue_triggered:
        hname = hit['heroine']
        cd_map[hname] = 1
        hp_panel = state.setdefault('panels', {}).setdefault(hname, {})
        ctrl_map.setdefault(hname, save_store.DEFAULT_HEROINE_CONTROL[hname])
        credits = {'欲望': _credit(hp_panel,'欲望',5), '湿润': _credit(wet_map_cue,hname,6)}
        hit['credits'] = credits
        hit['text'] = f'身体记忆回响 {hname}【{hit["name"]}】' + _receipt_text(credits)
        _append_calc_note(calc_notes_out,'body_cue',hname,hit['text'],'positive')
        if priv_after in ('open_public', 'semi_open', 'thin_wall'):
            cur_ac_cue = max(0, min(100, int(ac_map.get(hname, 0) or 0)))
            new_ac_cue = min(100, cur_ac_cue + 12)
            ac_map[hname] = new_ac_cue
            if new_ac_cue >= 50 and cur_ac_cue < 50 and hname not in acute_shame_peaks:
                acute_shame_peaks.append(hname)
            _append_calc_note(calc_notes_out, 'body_cue', hname, f'{hname} 半公开暗触触发条件反射：瞬时羞潮 +12', 'positive')

    # 7.7 黑卡私享调度状态自然衰减：清场掩护按回合递减/跨夜清零；同室见面后核销已送抵私密包裹提示
    shop_end = state.get('shop') if isinstance(state.get('shop'), dict) else None
    if isinstance(shop_end, dict) and isinstance(shop_end.get('concierge_services'), dict):
        cs_end = save_store.normalize_concierge_services(shop_end.get('concierge_services'))
        cr_end = cs_end.get('active_clear_room') or {}
        if sleep_kind == 'overnight':
            cr_end['turns'] = 0
            cr_end['location'] = ''
        elif int(cr_end.get('turns') or 0) > 0:
            is_daytime_rest_cr = bool(sleep_kind == 'interrupted' or str(category or '').upper() == 'REST')
            cr_loc = str(cr_end.get('location') or '').strip()
            in_cr_loc = (not cr_loc) or (cur_loc_w == cr_loc)
            if (not is_daytime_rest_cr) and in_cr_loc:
                raw_bs_cr = max(1, int(beat_steps or 1))
                cr_step = 1 if raw_bs_cr <= 1 else (2 if raw_bs_cr <= 3 else 3)
                cr_end['turns'] = max(0, int(cr_end.get('turns') or 0) - cr_step)
                if cr_end['turns'] == 0:
                    cr_end['location'] = ''
        cs_end['active_clear_room'] = cr_end
        pp_end = cs_end.get('pending_parcel') if isinstance(cs_end.get('pending_parcel'), dict) else {}
        if pp_end:
            for hname in in_room_heroines:
                if hname not in pp_end:
                    continue
                pp_rec = pp_end.get(hname) or {}
                pp_iid = str(pp_rec.get('item_id') or '').strip()
                wb_pp = _get_heroine_wardrobe_box(state, hname)
                already_worn_pp = bool(pp_iid and pp_iid in set((wb_pp.get('equipped') or {}).values()))
                safe_private_pp = bool(
                    (priv_after == 'locked_private' or in_room_set - {'徐志北'} == {hname})
                    and '徐承邺' not in in_room_set
                )
                if already_worn_pp or safe_private_pp:
                    pp_end.pop(hname, None)
        cs_end['pending_parcel'] = pp_end
        shop_end['concierge_services'] = cs_end

    intl['last_ks_revealed'] = sorted(ks_owner_aware_revealed)

    return {
        'body_credits': body_credits, 'cue_decisions': cue_decisions,
        'stealth_alert': stealth_alert,
        'offroom_noise_suspects': offroom_noise_suspects,
        'ih_upgraded_pairs': ih_upgraded_pairs,
        'ks_owner_aware_revealed': sorted(ks_owner_aware_revealed),
        'high_risk_devices': high_risk_devices,
        'seized_devices': seized_devices,
        'dev_milestones': dev_milestones,
        'synced_climax': synced_climax,
        'synced_climax_partners': sorted(synced_climax_partners),
        'synced_afterglow': dict(sag_map_init),
        'spec_triggered': spec_triggered_name,
        'climax_held_targets': list(intl.get('climax_held_targets') or []),
        'climax_heroines': sorted(climax_h_set),
        'ruined_climax_heroines': sorted(ruined_climax_set),
        'resumed_arrangements': resumed,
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
        'washed_heroines': sorted(washed_heroines), 'cloth_seen':cloth_seen,
        'aftercare_triggered': aftercare_triggered,
        'aftercare_healed': sorted({x['heroine'] for x in aftercare_triggered if isinstance(x, dict) and x.get('res_healed')}),
        'natural_recovery': natural_recovery,
        'retained': retained,
        'pace': ('interrupted' if (short_break or knock_break) else 'ended' if ended or (was_scene_active and not triggered_intimate)
                 else 'maintain' if slow and triggered_intimate else 'active' if triggered_intimate else 'idle'),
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

#!/usr/bin/env python3
"""System 1 fast micro-interaction & Diegetic Phone backend module.

Handles:
1. Zero-stamina fast micro-beats (max 3 per turn gap) via secondary fast HTTP API,
   strictly read-only (no stat/secret mutation), with escalation detection and
   Zone 2 bridge synthesis.
2. Three-in-one Diegetic Phone view & actions:
   - Messages / Incoming Calls (story phone_msg sync + offstage heroine WeChat via
     fast model + read-ignore / mute-flip dispositions)
   - Dark Mirror Surveillance (deployed cameras/recorders + live remote_cast)
   - Schedule Memo (SSOT reuse of interaction_runtime.build_schedule_radar)
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import time

import save_store
import story_compiler as sc

MICRO_BEATS_REL = '.round-runtime/story/micro-beats.json'
PHONE_STATE_REL = save_store.PHONE_STORE_PATH
LEGACY_PHONE_STATE_REL = '.round-runtime/story/phone-runtime.json'
MAX_MICRO_BEATS_PER_GAP = 3
MAX_PHONE_MESSAGES_PER_GAP = 2
MAX_PHONE_THREAD_MESSAGES = 40
PHONE_SEND_LOCK_TTL_SECONDS = 60.0
VALID_PHONE_CONTACTS = ('沈知韫', '苏婉青', '徐念薇', '徐承邺')

HEROINE_VOICE_ANCHORS = {
    '沈知韫': '40岁徐家董事长兼徐志北生母（常住徐家主宅）；端庄体面、事务化客套疏离（善意冷落·玻璃墙），不主动谈公司核心事务或吐露脆弱；严禁自降辈分，严守K01亡夫遗嘱绝密',
    '苏婉青': '24岁徐家大嫂（徐承邺妻子，常住市中心顶层公寓非主宅）；温婉周到但谨守叔嫂礼法分寸与客套防备，不无铺垫托付私事；未揭穿前绝不主动交底眼线委派',
    '徐念薇': '23岁二姐/养姐（长徐志北三岁，绝非妹妹；校外画室/美院）；清冷干净、少废话却不失礼、绝不无铺垫脸红或撒娇；严禁自称妹妹/小妹或喊志北哥哥，未揭穿前绝不主动吐露画作赞助暗箱',
    '徐承邺': '25岁徐家养兄/大哥；沉稳克制、公事公办中带审视压迫感',
}

_HEROINE_WARMER_ANCHORS = {
    '沈知韫': '40岁徐家董事长兼徐志北生母（常住徐家主宅）；端庄克制、威严下藏着对儿子的隐秘在意与轻微失寸，仍顾及表面体面；严禁自降辈分，严守K01亡夫遗嘱绝密',
    '苏婉青': '24岁徐家大嫂（徐承邺妻子，常住市中心顶层公寓非主宅）；温婉柔顺、客套下渐生试探软意与私下贪恋，但仍顾忌名分与旁人耳目；未揭穿前绝不主动交底眼线委派',
    '徐念薇': '23岁二姐/养姐（长徐志北三岁，绝非妹妹；校外画室/美院）；清冷克制、察觉对方并非表面顺从，言辞直白带暗涌拉扯；严禁自称妹妹/小妹或喊志北哥哥，未揭穿前绝不主动吐露画作赞助暗箱',
}

_HEROINE_TORN_ANCHORS = {
    '沈知韫': '40岁徐家董事长兼徐志北生母（常住徐家主宅）；人前冷静掌局、私下微信间已压不住对儿子的隐秘在意、偏心挂念与禁忌拉扯，口硬心软、字句微露破绽；严禁自降辈分',
    '苏婉青': '24岁徐家大嫂（常住市中心顶层公寓非主宅）；心防已深裂，私下回信软糯含羞、隐秘期盼独处又忌惮承邺耳目；绝不写住主宅',
    '徐念薇': '23岁二姐/养姐（长徐志北三岁，绝非妹妹；校外画室/美院）；清醒知悉荒唐却藏不住别扭在意与耳热克制，言简意深、不再真正推远；严禁自称妹妹或喊哥哥',
}

_HEROINE_ABYSS_ANCHORS = {
    '沈知韫': '40岁徐家董事长兼徐志北生母（常住徐家主宅）；母子高墙已破为深层偏执独占与托付，人前滴水不漏、私下微信对亲密试探与私密唤名「知韫」显出滚烫纵容与暗藏掌控欲；严禁自降辈分',
    '苏婉青': '24岁徐家大嫂（常住市中心顶层公寓非主宅）；已倒向小叔子成为隐秘共犯，私下回信温顺黏软、羞耻又贪欢，默许亲密唤名「婉青」并愿暗中配合掩护；绝不写住主宅',
    '徐念薇': '23岁二姐/养姐（长徐志北三岁，绝非妹妹；校外画室/美院）；清醒沉沦的偏执共犯，冷淡字句下藏着灼热独占与默许唤名「念薇」，容不得你敷衍抽身；严禁自称妹妹或喊哥哥',
}


def _voice_anchor_for_state(
    name: str,
    state: dict | None = None,
    *,
    stage_hint: str = '',
    defense_intact: bool = True,
    channel: str = 'phone',
) -> str:
    """Select 4-tier stage-appropriate System 1 voice anchor (glass wall / warm / torn / abyss accomplice + control)."""
    base = HEROINE_VOICE_ANCHORS.get(name, '克制自然、贴合豪门语境')
    if name not in _HEROINE_WARMER_ANCHORS:
        return base
    row = None
    if isinstance(state, dict) and state.get('panels'):
        pmap = sc._parse_panel_map(state.get('panels'))
        cand = pmap.get(name) if isinstance(pmap, dict) else None
        if isinstance(cand, dict) and cand:
            row = cand
    if row is not None:
        if sc.is_in_early_glass_wall(name, row):
            return base
        aff = int(row.get('好感', 0) or 0)
        dep = int(row.get('堕落', 0) or 0)
        shame = int(row.get('羞耻', 100) or 100)
        des = int(row.get('欲望', 0) or 0)
        res = int((((state.get('npc_mind') or {}).get(name) or {}).get('resentment')) or 0)
        ctrl = int((((state.get('intimate') or {}).get('control') or {}).get(name)) if isinstance((state.get('intimate') or {}).get('control'), dict) and (state.get('intimate') or {}).get('control').get(name) is not None else save_store.DEFAULT_HEROINE_CONTROL.get(name, -30))
        if aff >= 75 and (dep >= 30 or shame <= 45) and res < 30:
            anchor = _HEROINE_ABYSS_ANCHORS[name]
        elif (aff >= 60 or dep >= 20 or shame <= 55) and res < 40:
            anchor = _HEROINE_TORN_ANCHORS[name]
        else:
            anchor = _HEROINE_WARMER_ANCHORS[name]
        if res >= 30 and dep >= 45:
            anchor += '；此刻心存摩擦怨怼绝不示爱讨好，却在字句间暗藏被驯熟后的紧绷破绽'
        elif ctrl >= 20 and res < 30:
            anchor += '；关系主导权已偏向徐志北，回信不自觉显出试探迎合与被拿捏的软意'
        elif aff >= 75 and res < 30:
            short_nm = {'沈知韫': '知韫', '苏婉青': '婉青', '徐念薇': '念薇'}.get(name, '')
            if short_nm:
                anchor += f'；私下对「{short_nm}」的亲密唤名已显纵容'
        if channel == 'phone' and des >= 35 and res < 30:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
            ag_t = int((((state.get('intimate') or {}).get('afterglow_window') or {}).get(name) or {}).get('turns') or 0)
            pend_mi = set(((((state.get('npc_mind') or {}).get(name) or {}).get('relations') or {}).get('pending') or {}).keys())
            import injection_core as _ic_mi
            heavy_mi = _ic_mi.is_heavy_drunk(state, name, cur_sta=sta) if isinstance(state, dict) else False
            if sta > 15 and not heavy_mi and ag_t == 0 and not ({'空间', '接触', '玩家暂停'} & pend_mi):
                anchor += '；方才余热未散，回信措辞略显心神微乱、偶有停顿'
        return anchor
    if any(tok in str(stage_hint or '') for tok in ('深渊共犯', 'stage3')):
        return _HEROINE_ABYSS_ANCHORS[name]
    if any(tok in str(stage_hint or '') for tok in ('撕扯', 'stage2')) or (not defense_intact):
        return _HEROINE_TORN_ANCHORS[name]
    return base

# Patterns indicating a substantive gameplay/escalation action that MUST go to the main model
_ESCALATION_RE = re.compile(
    r'(?:前往|去往|出门|离开|回(?:主宅|公寓|家|画室|公司|学校)|转场'
    r'|脱(?:掉|下|去|了)|解开(?:扣子|衣|内衣|裙)|亲吻|强吻|吻住|压倒|按在(?:床上|墙上|沙发)'
    r'|揉捏|抚摸(?:胸|臀|大腿|私处|下面)|进入|插入|内射|高潮|口交|指交'
    r'|交付|送给|递给(?:她|他)|使用道具|安装(?:摄像头|录音)|部署|拆除|回收'
    r'|亮牌|摊牌|揭穿|遗嘱|继承人|换穿|换上(?:那件|这件)|穿给我看'
    r'|【商城定制】|使用恢复道具)',
    re.I,
)

_PHONE_HARD_ESCALATION_RE = re.compile(
    r'(?:脱掉|解开|亲吻|强吻|压倒|揉捏|抚摸|进入|插入|内射|高潮|口交|指交|穿给我看'
    r'|使用道具|安装摄像头|部署|拆除|回收'
    r'|遗嘱|继承人)',
    re.I,
)
_PHONE_SHOWDOWN_RE = re.compile(r'(?:亮牌|摊牌|揭穿)', re.I)
_PHONE_ESCALATION_RE = re.compile(
    r'(?:脱掉|解开|亲吻|强吻|压倒|揉捏|抚摸|进入|插入|内射|高潮|口交|指交|穿给我看'
    r'|使用道具|安装摄像头|部署|拆除|回收'
    r'|遗嘱|继承人|亮牌|摊牌|揭穿)',
    re.I,
)

_SU_FIRST_PERSON_MANOR_RE = re.compile(
    r'(?:常住(?:在)?(?:徐家)?主宅|(?:一直|就)?住(?:在|进)(?:徐家)?主宅'
    r'|(?:我在|自己在|婉青在|苏婉青在|回(?:到)?(?:我在|自己在)?)(?:徐家)?主宅[^。\n]{0,10}(?:卧室|房间)'
    r'|回(?:到)?自己在(?:徐家)?主宅(?:的)?(?:卧室|房间))'
)
_SU_AT_MANOR_OWN_ROOM_RE = re.compile(r'回(?:到)?自己(?:的)?(?:卧室|房间)')
_XNW_REVERSE_BROTHER_RE = re.compile(
    r'哥哥|志北哥|(?<!二)(?:^|[，。！？、\s])哥(?=[，。！？、\s]|$)'
)
_XNW_SELF_SISTER_RE = re.compile(r'妹妹|小妹|养妹')


def _check_persona_residence_kinship(
    root: Path | str,
    location: str,
    cast: list[str],
    messages: list[dict],
) -> str | None:
    """Reject Su Wanqing main-manor residence conflict and Xu Nianwei reverse kinship inversion."""
    cast_set = set(cast or [])
    for m in messages:
        spk = str(m.get('speaker') or '').strip()
        txt = sc.strip_dialogue_subtext(str(m.get('text') or '')).strip()
        if not txt:
            continue
        if location == '徐家主宅' and (
            sc._SU_RESIDENCE_CONFLICT_RE.search(txt)
            or sc._SU_RESIDENCE_CONFLICT_RE.search(f'{spk}：{txt}')
        ):
            return '驻地红线拦截：苏婉青常住市中心顶层公寓而非徐家主宅'
        if (spk == '苏婉青' or '苏婉青' in txt) and (
            _SU_FIRST_PERSON_MANOR_RE.search(txt)
            or (location == '徐家主宅' and _SU_AT_MANOR_OWN_ROOM_RE.search(txt))
        ):
            return '驻地红线拦截：苏婉青常住市中心顶层公寓而非徐家主宅'
        if '徐念薇' in cast_set or spk == '徐念薇':
            cleaned_txt = sc._XNW_CHENGYE_QUALIFIER_RE.sub('', txt)
            if spk == '徐念薇' or '徐念薇' in cleaned_txt or '徐承邺' not in cast_set:
                if _XNW_REVERSE_BROTHER_RE.search(cleaned_txt):
                    return '辈分红线拦截：徐念薇为二姐/养姐，严禁喊徐志北哥哥或志北哥'
                if _XNW_SELF_SISTER_RE.search(cleaned_txt):
                    return '辈分红线拦截：徐念薇为二姐/养姐，严禁写成妹妹/小妹/养妹'
    if location == '徐家主宅':
        try:
            g_res = sc.guardrail_check(root, location, list(cast or []), messages, '')
            for w in (g_res.get('warnings') or ()):
                if '驻地红线' in str(w):
                    return str(w)
        except Exception:
            pass
    return None


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.{time.time_ns()}.tmp')
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    with open(tmp, 'wb') as fh:
        fh.write(raw)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        val = json.loads(path.read_text(encoding='utf-8'))
        return val if isinstance(val, dict) else None
    except Exception:
        return None


def detect_escalation_intent(text: str) -> dict:
    """Detect if player micro-beat text attempts an escalation/operation requiring the main model."""
    clean = str(text or '').strip()
    if not clean:
        return {'escalate': False, 'reason': ''}
    hit = _ESCALATION_RE.search(clean)
    if hit:
        return {
            'escalate': True,
            'matched': hit.group(0),
            'reason': f'检测到实质推进/越界或道具转场意图（「{hit.group(0)}」），请转为正式行动由主模型完整演绎。',
        }
    return {'escalate': False, 'reason': ''}


def detect_phone_escalation_intent(text: str, *, secrets_unlocked: tuple[str, ...] = (), held_intel: tuple[str, ...] = ()) -> dict:
    """Reject explicit sexual, item/surveillance, K01 will, or locked-secret showdown commands on WeChat fast lane."""
    clean = str(text or '').strip()
    if not clean:
        return {'escalate': False, 'reason': ''}
    hit = _PHONE_HARD_ESCALATION_RE.search(clean)
    if hit:
        return {
            'escalate': True,
            'matched': hit.group(0),
            'reason': f'微信快通道不支持越界指令、道具部署或遗嘱摊牌（「{hit.group(0)}」），请当面通过主模型正式行动推进。',
        }
    hit_sd = _PHONE_SHOWDOWN_RE.search(clean)
    if hit_sd and not (set(secrets_unlocked or ()) | set(held_intel or ())):
        return {
            'escalate': True,
            'matched': hit_sd.group(0),
            'reason': f'微信快通道不支持未解锁暗线的隔空摊牌（「{hit_sd.group(0)}」），请当面通过主模型正式行动推进。',
        }
    return {'escalate': False, 'reason': ''}


# ---------------- System 1 Micro-Beat Runtime State ----------------

def _empty_micro_state(save_epoch: str = '', anchor_id: str = '', location: str = '') -> dict:
    return {
        'version': 1,
        'save_epoch': str(save_epoch or ''),
        'anchor_id': str(anchor_id or ''),
        'location': str(location or ''),
        'items': [],
        'pending_beats': 0,
        'updated_at': time.time(),
    }


def load_micro_state(
    root: Path | str,
    save_epoch: str | None = None,
    *,
    anchor_id: str | None = None,
    location: str | None = None,
) -> dict:
    p = Path(root) / MICRO_BEATS_REL
    raw = _read_json(p)
    if not raw or raw.get('version') != 1:
        return _empty_micro_state(save_epoch or '', anchor_id or '', location or '')
    if save_epoch is not None and str(raw.get('save_epoch') or '') != str(save_epoch):
        clear_micro_state(root)
        return _empty_micro_state(save_epoch, anchor_id or '', location or '')
    if anchor_id is not None and raw.get('anchor_id') and str(raw.get('anchor_id')) != str(anchor_id):
        clear_micro_state(root)
        return _empty_micro_state(save_epoch or '', anchor_id, location or '')
    if location is not None and raw.get('location') and str(raw.get('location')) != str(location):
        clear_micro_state(root)
        return _empty_micro_state(save_epoch or '', anchor_id or '', location)
    items = raw.get('items') if isinstance(raw.get('items'), list) else []
    raw['items'] = [x for x in items if isinstance(x, dict)]
    raw['pending_beats'] = max(0, int(raw.get('pending_beats') or 0))
    return raw


def reserve_micro_beat_slot(
    root: Path | str,
    save_epoch: str,
    *,
    anchor_id: str = '',
    location: str = '',
) -> dict:
    """Atomically reserve one per-gap micro-beat slot (must be called under store._locked())."""
    st = load_micro_state(root, save_epoch=save_epoch, anchor_id=anchor_id or None, location=location or None)
    st['save_epoch'] = str(save_epoch or '')
    st['anchor_id'] = str(anchor_id or '')
    st['location'] = str(location or '')
    used = len(st.get('items') or [])
    pending = max(0, int(st.get('pending_beats') or 0))
    if used + pending >= MAX_MICRO_BEATS_PER_GAP:
        raise ValueError(f'本轮幕间轻探已满 {MAX_MICRO_BEATS_PER_GAP} 拍，请转为正式行动由主模型推进并结算。')
    st['pending_beats'] = pending + 1
    return save_micro_state(root, st)


def release_micro_beat_slot(
    root: Path | str,
    save_epoch: str,
    *,
    anchor_id: str = '',
    location: str = '',
) -> dict:
    """Release an unused pending micro-beat slot on worker/validation error."""
    st = load_micro_state(root, save_epoch=save_epoch)
    if anchor_id and st.get('anchor_id') and str(st.get('anchor_id')) != str(anchor_id):
        return st
    if location and st.get('location') and str(st.get('location')) != str(location):
        return st
    st['pending_beats'] = max(0, int(st.get('pending_beats') or 0) - 1)
    return save_micro_state(root, st)


def save_micro_state(root: Path | str, state: dict) -> dict:
    out = dict(state)
    out['version'] = 1
    out['updated_at'] = time.time()
    _atomic_write_json(Path(root) / MICRO_BEATS_REL, out)
    return out


def clear_micro_state(root: Path | str) -> None:
    try:
        (Path(root) / MICRO_BEATS_REL).unlink(missing_ok=True)
    except Exception:
        pass


def _build_secret_guard_clause(root: Path | str, secrets_unlocked: tuple[str, ...] = ()) -> tuple[str, list[str]]:
    """Build dynamic secret boundary rule so already-unlocked secrets are never permanently frozen."""
    unlocked_set = {str(x).strip() for x in (secrets_unlocked or ()) if str(x).strip()}
    locked_labels = ['K01 遗嘱']
    unlocked_notes: list[str] = []
    try:
        reg = sc.load_secret_guard_registry(root)
        for sid, meta in (reg.get('secrets') or {}).items():
            if not isinstance(meta, dict):
                continue
            ukey = str(meta.get('unlock_key') or '').strip()
            if ukey and ukey in unlocked_set:
                branch = str(meta.get('unlocked_branch') or '').strip()
                if branch:
                    unlocked_notes.append(f'{meta.get("owner") or sid}：{branch[:80]}')
            else:
                locked_labels.append(sid)
    except Exception:
        locked_labels.append('S01~S04 未解锁暗线')
    rule = f'严守未解锁暗线（{"、".join(locked_labels)}）绝不泄露'
    if unlocked_notes:
        rule += '；已解锁暗线仅在已有证据与知情者范围内自然回应'
    return rule, unlocked_notes


def build_hidden_state_hints(
    state: dict | None,
    targets: list[str] | tuple[str, ...],
    *,
    offstage_phone: bool = False,
) -> dict[str, str]:
    """Extract compact, zero-digit qualitative hints for active hidden states & active erotic buffs (strict knowledge isolation)."""
    if not isinstance(state, dict) or not targets:
        return {}
    intl = state.get('intimate') if isinstance(state.get('intimate'), dict) else {}
    mech = state.get('mechanics') if isinstance(state.get('mechanics'), dict) else {}
    panels = state.get('panels') if isinstance(state.get('panels'), dict) else {}
    buffs_all = ((state.get('buffs') or {}).get('actors') or {}) if isinstance(state.get('buffs'), dict) else {}
    priv = str(intl.get('privacy') or 'open_public')
    ih_map = intl.get('inter_heroine') if isinstance(intl.get('inter_heroine'), dict) else {}
    mind_all = state.get('npc_mind') if isinstance(state.get('npc_mind'), dict) else {}
    ms_all = state.get('micro_states') if isinstance(state.get('micro_states'), dict) else {}
    out: dict[str, str] = {}
    for who in targets:
        if who not in save_store.HEROINES:
            continue
        priority_bits: list[str] = []
        soft_bits: list[str] = []
        cm_w = mind_all.get(who) if isinstance(mind_all.get(who), dict) else {}
        ms_w = ms_all.get(who) if isinstance(ms_all.get(who), dict) else {}
        res_w = int(cm_w.get('resentment') or 0)
        dep_w = int(((panels.get(who) or {}).get('堕落')) or 0) if isinstance(panels.get(who), dict) else 0
        pend_w = ((cm_w.get('relations') or {}).get('pending') or {})
        if '空间' in pend_w:
            priority_bits.append('她方才明确要求独处留出空间，语气冷淡简短，不愿深聊或被缠着试探')
        if res_w >= 55:
            priority_bits.append('先前冲突令她积怨甚深、彻底冷封防备，回话生硬简短、严词划清界线')
        elif res_w >= 30:
            if dep_w >= 45:
                soft_bits.append('心里仍记着先前摩擦的怨怼冷硬，字句带刺却藏着一丝被戳中后的紧绷不自然')
            else:
                soft_bits.append('对先前越界摩擦仍存明显芥蒂与戒备，态度疏离冷淡、防着进一步试探')
        elif res_w >= 10:
            soft_bits.append('心底略存一丝未散的别扭与轻芥蒂，客套间微带防备')
        if bool(ms_w.get('confusion_debt')) or str(cm_w.get('last_shift_kind') or '') == 'coy_fluster':
            soft_bits.append('方才嘴硬动摇的羞窘仍未褪尽，回话略显躲闪停顿、欲盖弥彰')
        elif int(cm_w.get('recover_left') or 0) > 0 and res_w < 55:
            soft_bits.append('眼底仍留先前被刺痛后的脆弱与委屈，若语气放软体贴极易动容')
        if cm_w.get('mood') and int(cm_w.get('mood_ttl') or 0) > 0:
            soft_bits.append(f'当下余绪：{str(cm_w["mood"])[:28]}')
        if cm_w.get('preoccupation'):
            soft_bits.append(f'手头牵挂：{str(cm_w["preoccupation"])[:32]}')
        tp = int(((intl.get('tipsy_turns') or {}).get(who)) or 0) if isinstance(intl.get('tipsy_turns'), dict) else 0
        if tp > 0:
            sta_w = int(((panels.get(who) or {}).get('体力')) if isinstance(panels.get(who), dict) and (panels.get(who) or {}).get('体力') is not None else 100)
            has_wine = any(isinstance(b, dict) and b.get('modifier') == 'wine' and int(b.get('turns') or 0) > 0 for b in (buffs_all.get(who) or ()))
            if tp >= 3 and has_wine and sta_w < 35:
                priority_bits.append('酒意过重、神志微沉发倦，回话简短模糊')
            else:
                soft_bits.append('轻度微醺耳热，语气温软松弛、防备略慢半拍')
        pm_t = int((((intl.get('public_mask') or {}).get(who)) or {}).get('turns') or 0) if isinstance(intl.get('public_mask'), dict) else 0
        if pm_t > 0 and priv != 'locked_private':
            soft_bits.append('身处外人视线强端体面礼数，字句客套却暗藏事后心虚余悸')
        adr_t = int((((intl.get('adrenaline_window') or {}).get(who)) or {}).get('turns') or 0) if isinstance(intl.get('adrenaline_window'), dict) else 0
        if adr_t > 0:
            soft_bits.append('方才高压惊魂余波未平，心跳偏快、语气略显紧绷敏锐')
        mast_t = int(((mech.get('masturbation_trace') or {}).get(who)) or 0) if isinstance(mech.get('masturbation_trace'), dict) else 0
        if mast_t > 0:
            soft_bits.append('私下纾解后的心虚余韵未消，回话偶有躲闪微顿（主角未亲眼撞破前绝不知情，仅呈其自身局促）')
        wd_t = int((((intl.get('withdrawal_tracker') or {}).get(who)) or {}).get('turns') or 0) if isinstance(intl.get('withdrawal_tracker'), dict) else 0
        if wd_t > 0:
            soft_bits.append('方才情动被打断余燥未落，强装镇定却藏半拍停顿')
        # 活跃高色气 Buff 感知（高优先级保活，严守在场快探与场外随身手机的物理隔离）
        who_buffs = [
            b for b in (buffs_all.get(who) or ())
            if isinstance(b, dict) and int(b.get('turns') or 0) > 0 and not b.get('spent')
        ]
        who_mods = {str(b.get('modifier') or '') for b in who_buffs if b.get('modifier')}
        if 'remote_vibe' in who_mods:
            if offstage_phone:
                priority_bits.append('贴身暗震正阵阵袭来，打字略显停顿错漏、强端镇定却藏不住羞窘颤意')
            else:
                priority_bits.append('贴身暗震正暗暗搅动感官，强忍双腿发软、语尾藏着极轻的微抖与换气')
        ag_grace_mi = bool(((intl.get('afterglow_window') or {}).get(who) or {}).get('fluid_relief_grace'))
        if (not ag_grace_mi) and any(save_store.is_fluid_lock(b) and int(b.get('turns') or 0) >= 17 for b in who_buffs):
            priority_bits.append('深处尚承满胀湿暖余液，腿心微坠拘谨、生怕稍动便露失态痕迹')
        if (
            'aphrodisiac_potent' in who_mods
            or 'sensory_lock' in who_mods
            or any(b.get('domain') == 'sensual' and str(b.get('tier') or '').upper() in ('L2', 'L3') for b in who_buffs)
        ):
            priority_bits.append('体内燥热感官被持续催化放大，气息偏热、理智与情动在字句间暗中拉扯')
        if not offstage_phone:
            if 'restraint' in who_mods:
                priority_bits.append('腕间轻缚令动作受制，神色在紧绷顺从与羞恼试探间摇摆')
            wd_box_mi = (((intl.get('wardrobe') or {}).get(who) or {}) if isinstance(intl.get('wardrobe'), dict) else {})
            eq_ids_mi = set((wd_box_mi.get('equipped') or {}).values()) if isinstance(wd_box_mi.get('equipped'), dict) else set()
            wd_traits_mi = {
                str(t)
                for it in (wd_box_mi.get('owned') or ())
                if isinstance(it, dict) and it.get('id') in eq_ids_mi
                for t in ((it.get('wardrobe') or {}).get('traits') or ())
            }
            if 'blindfold' in who_mods or bool({'blindfold', 'hood_muffle'} & wd_traits_mi):
                priority_bits.append('视线被遮蔽后听觉与触觉格外敏锐，轻响即可引发紧绷轻颤或试探性低问')
        ih_notes = []
        for pair, lv in ih_map.items():
            lv_i = int(lv or 0)
            if lv_i <= 0 or not pair.startswith(f'{who}->'):
                continue
            other = pair.split('->', 1)[1]
            if lv_i == 1:
                ih_notes.append(f'对{other}隐约起疑试探')
            elif lv_i == 2:
                ih_notes.append(f'已撞破掌握{other}的隐秘，语气暗藏审视或吃味')
            elif lv_i >= 3:
                ih_notes.append(f'与{other}已成默契共谋，彼此打掩护')
        if ih_notes:
            soft_bits.append('；'.join(ih_notes[:2]))
        bits = (priority_bits + soft_bits)[:5]
        if bits:
            out[who] = '；'.join(bits)
    return out


def _compact_memory_snippet(
    root: Path | str | None,
    mem_store: dict | None,
    *,
    query: str,
    cast: list[str],
    location: str,
    max_chars: int = 700,
) -> dict:
    """Build compact read-only memory snippet for micro-beats / phone replies without polluting main turn state."""
    ms = mem_store
    if ms is None and root is not None:
        try:
            _, ms, _ = save_store.load_bundle(Path(root))
        except Exception:
            ms = None
    if not isinstance(ms, dict):
        return {}
    try:
        mv = save_store.retrieve_memory_view(
            ms,
            query=query,
            cast=list(cast or []),
            present_actors=['徐志北', *list(cast or [])],
            location=str(location or ''),
            max_chars=max(260, int(max_chars or 700)),
            incremental=False,
            model_scope=True,
        )
    except Exception:
        return {}
    out = {}
    if mv.get('shared_scene_memory'):
        out['shared'] = list(mv['shared_scene_memory'])[:6]
    if mv.get('actor_private_memory'):
        out['actor_private'] = mv['actor_private_memory']
    return out


def build_micro_beat_prompt(
    root: Path | str,
    state: dict,
    *,
    location: str,
    cast: list[str],
    recent_lines: list[str],
    player_text: str,
    prior_micro_items: list[dict],
    defense_hints: dict | None = None,
    intimate_active: bool = False,
    secrets_unlocked: tuple[str, ...] = (),
    wardrobe_hints: dict | None = None,
    stage_hints: dict | None = None,
    hidden_hints: dict | None = None,
    mem_store: dict | None = None,
) -> tuple[str, str]:
    """Construct ultra-lightweight, zero-secret System 1 prompt for 1-2s fast reaction."""
    import injection_core as ic_mb
    cast_lines = []
    for name in cast:
        sh = (stage_hints or {}).get(name, '') if isinstance(stage_hints, dict) else ''
        if name in save_store.HEROINES:
            char_def_intact = (not intimate_active) and bool(ic_mb.evaluate_heroine_defense_state(state, name)['defense_intact'])
        else:
            char_def_intact = not intimate_active
        anchor = _voice_anchor_for_state(name, state, stage_hint=sh, defense_intact=char_def_intact, channel='live')
        cast_lines.append(f'- {name}：{anchor}')
    secret_rule, unlocked_notes = _build_secret_guard_clause(root, secrets_unlocked)
    sys_prompt = (
        '你是《深渊天平》现场快拍轻量应答器（System 1）。\n'
        '硬性红线：\n'
        '1. 仅输出一个合法裸 JSON 对象：{"messages":[{"kind":"action|dialogue|narration","speaker":"姓名或空串","text":"简短内容"}],"hint_escalate":false}\n'
        '2. 最多输出 1～2 条短句（总计 ≤ 90 字），绝不替玩家做决定、绝不推进场景转场、绝不发生亲密越界升级。\n'
        '3. speaker 只能是在场人物或空串（narration），严禁代写徐志北台词，[dialogue] 只写纯口语不加外层引号或动作旁白。\n'
        '4. 严守称谓辈分铁律（徐念薇为二姐/养姐非妹妹，禁喊志北哥哥或自称妹妹/小妹）、各自驻地锁（苏婉青常住市中心顶层公寓非主宅）、'
        f'按 cast_defense 严守各自防线（未破防角色严禁越界暧昧，已破防角色在日常态亦不代做亲密升级）、{secret_rule}。\n'
        '5. 描写人物穿着/外貌时严格服从 wardrobe_brief，禁止回退已褪去或未穿戴的衣物。\n'
        '6. 若玩家请求实质越界/交易/移动，将 hint_escalate 设为 true 并给出 1 句自然停顿提示。'
    )
    mem_snip = _compact_memory_snippet(
        root, mem_store, query=str(player_text or ''), cast=cast, location=location, max_chars=700,
    )
    user_obj = {
        'location': location,
        'present_cast': cast_lines or ['当前独处'],
        'defense_and_boundary': {
            'scene_mode': '亲密进行态' if intimate_active else '日常相处态',
            'cast_defense': dict(defense_hints) if isinstance(defense_hints, dict) else {},
            **({'cast_stage': dict(stage_hints)} if isinstance(stage_hints, dict) and stage_hints else {}),
            **({'hidden_atmosphere': dict(hidden_hints)} if isinstance(hidden_hints, dict) and hidden_hints else {}),
            **({'wardrobe_brief': dict(wardrobe_hints)} if isinstance(wardrobe_hints, dict) and wardrobe_hints else {}),
            **({'unlocked_secrets': unlocked_notes} if unlocked_notes else {}),
        },
        **({'shared_memory': mem_snip} if mem_snip else {}),
        'recent_context': recent_lines[-3:],
        'prior_micro_exchanges': [
            {'player': x.get('input', ''), 'reply': [m.get('text', '') for m in (x.get('messages') or [])]}
            for x in (prior_micro_items or [])[-2:]
        ],
        'player_quick_probe': str(player_text or '').strip()[:240],
    }
    return sys_prompt, json.dumps(user_obj, ensure_ascii=False)


def parse_and_guard_micro_reply(
    root: Path | str,
    location: str,
    cast: list[str],
    raw_text: str,
    *,
    secrets_unlocked: tuple[str, ...] = (),
) -> dict:
    """Parse fast-model JSON reply and enforce speaker, kinship, residence, and secret guardrails."""
    text = str(raw_text or '').strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*', '', text)
        text = re.sub(r'\s*```$', '', text).strip()
    obj = None
    try:
        obj = json.loads(text)
    except Exception:
        m = re.search(r'\{[\s\S]*\}', text)
        if m:
            try:
                obj = json.loads(m.group(0))
            except Exception:
                obj = None
    if not isinstance(obj, dict):
        raise ValueError('快通道返回格式无法解析')
    raw_msgs = obj.get('messages')
    if not isinstance(raw_msgs, list) or not raw_msgs:
        raise ValueError('快通道未返回有效短句')
    cast_set = set(cast or [])
    cleaned: list[dict] = []
    for row in raw_msgs[:2]:
        if not isinstance(row, dict):
            continue
        kind = str(row.get('kind') or 'narration').strip()
        if kind not in ('dialogue', 'action', 'narration'):
            kind = 'narration'
        spk = str(row.get('speaker') or '').strip()
        body = str(row.get('text') or '').strip()
        body = body.strip('「」“”"')
        if not body:
            continue
        if len(body) > 160:
            body = body[:158] + '…'
        if kind == 'narration':
            spk = ''
        elif kind == 'dialogue':
            if spk not in cast_set:
                if len(cast_set) == 1:
                    spk = next(iter(cast_set))
                else:
                    kind = 'narration'
                    spk = ''
        elif kind == 'action' and spk not in (cast_set | {'徐志北'}):
            spk = '徐志北' if not cast_set else next(iter(cast_set))
        cleaned.append({'kind': kind, 'speaker': spk, 'text': body})
    if not cleaned:
        raise ValueError('快通道返回内容为空')
    guard = sc.guardrail_check_prefix(
        root,
        location,
        list(cast or []),
        cleaned,
        secrets_unlocked=tuple(secrets_unlocked or ()),
        allow_player_dialogue=False,
        player_input='',
    )
    if not guard.get('ok'):
        raise ValueError(guard.get('error') or '快通道输出触发红线守卫')
    prk_err = _check_persona_residence_kinship(root, location, list(cast or []), cleaned)
    if prk_err:
        raise ValueError(prk_err)
    return {
        'messages': cleaned,
        'hint_escalate': bool(obj.get('hint_escalate', False)),
    }


def build_micro_bridge_for_zone2(root: Path | str, save_epoch: str, location: str = '') -> list[dict]:
    """Compress buffered micro-beats into a compact Zone 2 bridge for the next main turn."""
    st = load_micro_state(root, save_epoch=save_epoch, location=location or None)
    items = st.get('items') or []
    if not items:
        return []
    out = []
    for row in items[-MAX_MICRO_BEATS_PER_GAP:]:
        replies = []
        for m in row.get('messages') or []:
            spk = m.get('speaker') or '旁白'
            replies.append(f'{spk}：{m.get("text", "")}')
        out.append({
            'player_probe': str(row.get('input') or '')[:160],
            'quick_reaction': ' / '.join(replies)[:220],
        })
    return out


# ---------------- Diegetic Phone Runtime Engine ----------------

def _empty_phone_runtime(save_epoch: str = '') -> dict:
    base = save_store.default_phone_store(save_epoch)
    base['updated_at'] = time.time()
    return base


def _prune_send_locks(rt: dict, now: float | None = None) -> list[dict]:
    ts_now = time.time() if now is None else float(now)
    raw = rt.get('pending_send_locks')
    live: list[dict] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            lid = str(item.get('id') or '').strip()
            ts = float(item.get('ts') or 0)
            if lid and (ts_now - ts) <= PHONE_SEND_LOCK_TTL_SECONDS:
                live.append({
                    'id': lid,
                    'anchor_id': str(item.get('anchor_id') or ''),
                    'ts': ts,
                })
    rt['pending_send_locks'] = live
    rt['pending_sends'] = len(live)
    return live


def _bridge_entry_text(entry) -> str:
    if isinstance(entry, dict):
        return str(entry.get('text') or '').strip()
    return str(entry or '').strip()


def _bridge_entry_struct(entry) -> dict | None:
    if isinstance(entry, dict):
        txt = str(entry.get('text') or '').strip()
        if not txt:
            return None
        return {
            'contact': str(entry.get('contact') or '').strip(),
            'kind': str(entry.get('kind') or 'disposition').strip(),
            'text': txt,
        }
    txt = str(entry or '').strip()
    if not txt:
        return None
    contact = ''
    kind = 'chat' if txt.startswith('【手机微信】') else 'disposition'
    m_wx = re.match(r'^【手机微信】徐志北给(沈知韫|苏婉青|徐念薇|徐承邺)', txt)
    if m_wx:
        contact = m_wx.group(1)
    else:
        for who in VALID_PHONE_CONTACTS:
            if who in txt:
                contact = who
                break
    return {'contact': contact, 'kind': kind, 'text': txt}


def load_phone_runtime(root: Path | str, save_epoch: str | None = None) -> dict:
    p = Path(root) / PHONE_STATE_REL
    raw = _read_json(p)
    if not raw or raw.get('version') != save_store.PHONE_SCHEMA_VERSION:
        return _empty_phone_runtime(save_epoch or '')
    raw.setdefault('threads', {})
    raw.setdefault('pending_bridge', [])
    raw.setdefault('sent_in_gap', 0)
    raw.setdefault('pending_sends', 0)
    raw.setdefault('pending_send_locks', [])
    raw.setdefault('gap_anchor_id', '')
    raw.setdefault('meetup_gap_anchor_id', '')
    raw.setdefault('synced_seg_ids', [])
    raw.setdefault('pending_mute_flip_adr', False)
    raw.setdefault('seized_notices', [])
    # 存档/phone_store.json follows save slots & undo snapshots atomically.
    # On save_epoch rotation (e.g. undo / restore), PRESERVE thread history and clear transient gap/mute counters.
    if save_epoch is not None and str(raw.get('save_epoch') or '') != str(save_epoch):
        raw['save_epoch'] = str(save_epoch)
        raw['pending_bridge'] = []
        raw['sent_in_gap'] = 0
        raw['pending_sends'] = 0
        raw['pending_send_locks'] = []
        raw['gap_anchor_id'] = ''
        raw['meetup_gap_anchor_id'] = ''
        raw['pending_mute_flip_adr'] = False
    else:
        _prune_send_locks(raw)
    return raw


def save_phone_runtime(root: Path | str, data: dict) -> dict:
    out = dict(data)
    out['version'] = save_store.PHONE_SCHEMA_VERSION
    out['updated_at'] = time.time()
    _atomic_write_json(Path(root) / PHONE_STATE_REL, out)
    return out


def clear_phone_runtime(root: Path | str, *, keep_empty_file: bool = False) -> None:
    try:
        (Path(root) / LEGACY_PHONE_STATE_REL).unlink(missing_ok=True)
    except Exception:
        pass
    p = Path(root) / PHONE_STATE_REL
    try:
        if keep_empty_file:
            _atomic_write_json(p, _empty_phone_runtime(''))
        else:
            p.unlink(missing_ok=True)
    except Exception:
        pass


def consume_phone_bridge(
    root: Path | str,
    save_epoch: str,
    *,
    new_anchor_id: str = '',
    persist: bool = True,
    rt_in: dict | None = None,
) -> list[str]:
    """Read pending phone action summaries for Zone 2; reset gap send quota idempotently on commit."""
    rt = rt_in if isinstance(rt_in, dict) else load_phone_runtime(root, save_epoch=save_epoch)
    bridge = [_bridge_entry_text(x) for x in (rt.get('pending_bridge') or []) if _bridge_entry_text(x)]
    if new_anchor_id:
        if str(rt.get('gap_anchor_id') or '') == str(new_anchor_id):
            return bridge[-6:]
        rt['pending_bridge'] = []
        rt['sent_in_gap'] = 0
        rt['pending_sends'] = 0
        rt['pending_send_locks'] = []
        rt['gap_anchor_id'] = str(new_anchor_id)
        rt['meetup_gap_anchor_id'] = ''
        if persist:
            save_phone_runtime(root, rt)
    return bridge[-6:]


def peek_phone_bridge(root: Path | str, save_epoch: str) -> list[str]:
    rt = load_phone_runtime(root, save_epoch=save_epoch)
    return [_bridge_entry_text(x) for x in (rt.get('pending_bridge') or []) if _bridge_entry_text(x)][-6:]


def peek_phone_bridge_raw(root: Path | str, save_epoch: str) -> list[dict]:
    rt = load_phone_runtime(root, save_epoch=save_epoch)
    out = []
    for x in (rt.get('pending_bridge') or []):
        st = _bridge_entry_struct(x)
        if st:
            out.append(st)
    return out[-6:]


def restore_phone_bridge_on_pop(
    root: Path | str,
    save_epoch: str,
    *,
    restored_bridge: list | None = None,
    restored_sent_in_gap: int | None = None,
    restored_anchor_id: str = '',
    restored_meetup_anchor_id: str = '',
    purge_beat_id: str = '',
) -> dict:
    """Restore bridge entries & gap quota and purge popped-beat inbox records on cluster_pop."""
    rt = load_phone_runtime(root, save_epoch=save_epoch)
    if restored_bridge:
        cur = list(rt.get('pending_bridge') or [])
        existing_texts = {_bridge_entry_text(x) for x in cur}
        merged = [x for x in restored_bridge if _bridge_entry_text(x) not in existing_texts] + cur
        rt['pending_bridge'] = merged[-8:]
    if restored_sent_in_gap is not None:
        rt['sent_in_gap'] = max(int(rt.get('sent_in_gap') or 0), max(0, int(restored_sent_in_gap)))
    if restored_anchor_id:
        rt['gap_anchor_id'] = str(restored_anchor_id)
    if restored_meetup_anchor_id:
        rt['meetup_gap_anchor_id'] = str(restored_meetup_anchor_id)
    if purge_beat_id:
        prefix = f'story-{purge_beat_id}'
        for ct, th in list((rt.get('threads') or {}).items()):
            if isinstance(th, list):
                rt['threads'][ct] = [
                    m for m in th
                    if not (isinstance(m, dict) and (str(m.get('id') or '') == prefix or str(m.get('id') or '').startswith(prefix + '-')))
                ]
        rt['synced_seg_ids'] = [sid for sid in (rt.get('synced_seg_ids') or []) if str(sid) != str(purge_beat_id)]
    return save_phone_runtime(root, rt)


_NON_HOST_PHONE_BEAT_IDS = frozenset({
    'BEAT-T1-APT-PHONE-GLOW',
    'BEAT-T1-SHEN-TABLET-PING',
    'BEAT-T1-STUDIO-EXHIBITION-MAIL',
    'BEAT-T2-CHENGYE-VOICE-GIFT',
    'BEAT-T2-SHEN-URGENT-AUDIT-CALL',
    'BEAT-T2-SHEN-CHENGYE-BOAST-CALL',
    'BEAT-T2-STUDIO-MENTOR-CALL',
})
_THIRD_PARTY_RELAY_RE = re.compile(
    r'(?:陈姨|林秘书|管家|佣人|阿姨|司机|助理|秘书|老李|保姆|门房|下属|保安|前台)[^\n。！？；]{0,16}(?:回禀|禀报|转告|转述|汇报|通报|说|提到|递来|拿来)'
)
_OTHER_DEVICE_OWNER_RE = re.compile(
    r'(?:沈知韫|苏婉青|徐念薇|徐承邺|她|他)(?:手边|桌边|桌上|枕边|包里|手里|身旁)?(?:的)?(?:工作)?(?:手机屏幕|手机|平板|屏幕|电话)[^\n。！？；]{0,6}(?:响|震|亮|弹出|跳出|一闪)'
    r'|(?:电脑|电视|平板|监控|暗镜|显示器|笔记本)(?:的)?屏幕'
)
_HOST_PHONE_CUE_RE = re.compile(
    r'(?:(?:口袋(?:里)?(?:的)?|兜里(?:的)?|掌心(?:的)?|你的|你|徐志北(?:的)?|随身)?手机(?:在口袋里?|在兜里?|突然)?(?:震动|响起|嗡鸣|亮屏|屏幕(?:一亮|亮起|跳出|弹出))'
    r'|屏幕(?:无声)?(?:一亮|亮了一瞬|亮起|跳出|弹出)[^\n。！？；]{0,18}(?:来电|微信|消息|短信|查岗|问询|提示|未接)'
    r'|屏幕上(?:跳出|弹出|显示)[^\n。！？；]{0,14}(?:来电|微信|消息|短信|查岗|问询)'
    r'|(?:徐承邺|沈知韫|苏婉青|徐念薇)[^\n。！？；]{0,10}(?:打来(?:电话|来电)?|发来(?:一条)?(?:微信|消息|短信|查岗)|查岗来电|来电))'
)
_SENTENCE_SPLIT_RE = re.compile(r'(?<=[。！？!?])\s*|\n+')


def _clip_sentence(text: str, limit: int = 140) -> str:
    s = re.sub(r'\s+', ' ', str(text or '')).strip()
    if len(s) <= limit:
        return s
    cut = s[:limit]
    for sep in ('。', '！', '？', '；', '，'):
        pos = cut.rfind(sep)
        if pos >= max(24, limit // 2):
            return cut[:pos + 1]
    return cut.rstrip('，、；： ') + '…'


def _extract_host_phone_clause(txt: str) -> str:
    """Return the specific sentence mentioning the protagonist's phone event, avoiding unrelated narration."""
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(txt) if p.strip()]
    if not parts:
        return ''
    for idx, sent in enumerate(parts):
        if _THIRD_PARTY_RELAY_RE.search(sent) or _OTHER_DEVICE_OWNER_RE.search(sent):
            continue
        if _HOST_PHONE_CUE_RE.search(sent):
            out = sent
            if len(out) < 40 and idx + 1 < len(parts) and ('「' in parts[idx + 1] or '“' in parts[idx + 1]):
                cand = out + ' ' + parts[idx + 1]
                if len(cand) <= 140:
                    out = cand
            return _clip_sentence(out, 140)
    return ''


def _seg_clock_label(seg: dict, fallback_clock: str) -> str:
    audit = seg.get('audit') if isinstance(seg.get('audit'), dict) else {}
    settle = seg.get('settlement') if isinstance(seg.get('settlement'), dict) else {}
    for src in (seg.get('clock'), audit.get('clock'), settle.get('clock')):
        if isinstance(src, dict) and src.get('day') and src.get('time'):
            return f"第{src['day']}天 {src['time']}"
        if isinstance(src, str) and src.strip():
            return src.strip()[:32]
    return fallback_clock


def sync_story_phone_events(
    root: Path | str,
    save_epoch: str,
    recent_segments: list[dict],
    state: dict,
    *,
    persist: bool = True,
    rt_in: dict | None = None,
) -> dict:
    """Ingest structured Stage 2 phone_events (primary) or strict host-phone cues (fallback) idempotently."""
    rt = rt_in if isinstance(rt_in, dict) else load_phone_runtime(root, save_epoch=save_epoch)
    synced = set(str(x) for x in (rt.get('synced_seg_ids') or []))
    changed = False
    clock = ((state.get('runtime') or {}).get('clock') or {})
    default_clock_label = f"第{clock.get('day', 1)}天 {clock.get('time', '12:00')}"
    pres = state.get('presence') if isinstance(state.get('presence'), dict) else {}
    p_loc = str((pres.get('徐志北') or {}).get('location') or '')
    co_present_set = {
        h for h in save_store.HEROINES
        if p_loc and str((pres.get(h) or {}).get('location') or '') == p_loc
    }
    if p_loc and save_store.effective_npc_location(state, '徐承邺') == p_loc:
        co_present_set.add('徐承邺')

    for seg in (recent_segments or [])[-4:]:
        if not isinstance(seg, dict):
            continue
        seg_id = str(seg.get('id') or '')
        if not seg_id or seg_id in synced:
            continue
        is_partial = bool(seg.get('_partial_sync'))
        audit = seg.get('audit') if isinstance(seg.get('audit'), dict) else {}
        seg_clock = _seg_clock_label(seg, default_clock_label)
        msgs = seg.get('messages') or []
        visible_blob = '\n'.join(
            sc.strip_dialogue_subtext(str(m.get('text') or '')).strip()
            for m in msgs
            if isinstance(m, dict) and m.get('kind') != 'thought'
        )

        # 1. Primary path: structured Stage 2 phone_events (zero regex false positives, zero mid-word clipping)
        settle_obj = seg.get('settlement') if isinstance(seg.get('settlement'), dict) else {}
        struct_events = audit.get('phone_events') or settle_obj.get('phone_events')
        sealed_beat_ids = {
            str(bid) for bid in (((audit.get('cluster_batch') or {}).get('beat_ids')) or ())
            if str(bid)
        }
        if isinstance(struct_events, list) and struct_events:
            for ev_idx, pev in enumerate(struct_events[:2]):
                if not isinstance(pev, dict):
                    continue
                contact = str(pev.get('contact') or '').strip()
                if contact not in VALID_PHONE_CONTACTS:
                    continue
                evid = str(pev.get('evidence') or '').strip()
                if is_partial and (not evid or evid not in visible_blob):
                    continue
                kind_ev = 'call' if str(pev.get('kind') or '').strip() == 'call' else 'text'
                direction = str(pev.get('direction') or 'incoming').strip()
                summary = _clip_sentence(str(pev.get('summary') or '').strip(), 140)
                if not summary:
                    continue
                thread = rt['threads'].setdefault(contact, [])
                msg_id = f'story-{seg_id}' if ev_idx == 0 else f'story-{seg_id}-{ev_idx}'
                if not any(x.get('id') == msg_id for x in thread):
                    is_outgoing = (direction == 'outgoing')
                    inherited_unread = (not is_outgoing)
                    inherited_disp = 'sent' if is_outgoing else 'pending'
                    # On cluster_seal, replace any earlier fallback story-{beat_id} entry in place (inheriting read/muted state)
                    replaced_idx = None
                    if sealed_beat_ids:
                        for ti, existing_m in enumerate(thread):
                            if not isinstance(existing_m, dict):
                                continue
                            eid = str(existing_m.get('id') or '')
                            if any(eid == f'story-{bid}' or eid.startswith(f'story-{bid}-') for bid in sealed_beat_ids):
                                inherited_unread = bool(existing_m.get('unread')) if not is_outgoing else False
                                inherited_disp = str(existing_m.get('disposition') or inherited_disp)
                                replaced_idx = ti
                                break
                    new_row = {
                        'id': msg_id,
                        'sender': '徐志北' if is_outgoing else contact,
                        'kind': kind_ev,
                        'text': summary,
                        'clock': seg_clock,
                        'unread': inherited_unread,
                        'disposition': inherited_disp,
                        'ts': time.time(),
                    }
                    if replaced_idx is not None:
                        thread[replaced_idx] = new_row
                    else:
                        thread.append(new_row)
                    del thread[:-MAX_PHONE_THREAD_MESSAGES]
                    changed = True
            if not is_partial:
                synced.add(seg_id)
                synced.update(sealed_beat_ids)
                changed = True
            continue

        # 2. Strict fallback path (for legacy segments / unsealed cluster beats without Stage 2 phone_events)
        droll = audit.get('director_roll') if isinstance(audit.get('director_roll'), dict) else {}
        cand_rolls = [droll] if droll else []
        for _cr in (audit.get('cluster_director_rolls') or ()):
            if isinstance(_cr, dict):
                cand_rolls.append(_cr)
        phone_roll = next(
            (
                r for r in reversed(cand_rolls)
                if (r.get('triggered') or str(r.get('channel') or '') == 'phone_msg')
                and str(r.get('channel_hint') or r.get('channel') or '') == 'phone_msg'
            ),
            None,
        )
        roll_event_id = str((phone_roll or {}).get('event_id') or '')
        roll_obj_txt = str((phone_roll or {}).get('objective_event') or '')
        is_other_owner_beat = (
            roll_event_id in _NON_HOST_PHONE_BEAT_IDS
            or bool(_OTHER_DEVICE_OWNER_RE.search(roll_obj_txt))
        )
        active_roll = phone_roll if (isinstance(phone_roll, dict) and not is_other_owner_beat) else {}
        valid_contacts = ('徐承邺', '沈知韫', '苏婉青', '徐念薇')
        droll_actor = ''
        for k_cand in ('clock_owner', 'actor', 'heroine', 'target', 'speaker', 'contact', 'owner'):
            val = str(active_roll.get(k_cand) or '').strip()
            if val in valid_contacts and val not in co_present_set:
                droll_actor = val
                break
        if not droll_actor and active_roll:
            anchor_txt = str(active_roll.get('anchor') or active_roll.get('objective_event') or '')
            for who in valid_contacts:
                if who in anchor_txt and who not in co_present_set:
                    droll_actor = who
                    break

        matched_line = ''
        detected_contact = ''
        for m in msgs:
            if not isinstance(m, dict):
                continue
            mkind = str(m.get('kind') or 'narration').strip()
            if mkind == 'thought':
                continue
            txt = sc.strip_dialogue_subtext(str(m.get('text') or '')).strip()
            if not txt:
                continue
            clause = _extract_host_phone_clause(txt)
            if not clause:
                continue
            # Prefer explicit sender mentioned before phone verb in the matched clause
            sender_m = re.search(
                r'(徐承邺|沈知韫|苏婉青|徐念薇)[^\n。！？；]{0,12}(?:发来|打来|弹来|发了|来电|查岗|微信|短信)',
                clause,
            )
            if sender_m:
                detected_contact = sender_m.group(1)
            if not detected_contact:
                for who in valid_contacts:
                    if who in co_present_set and mkind == 'dialogue':
                        continue
                    if who in clause or any(alias in clause for alias in save_store.PERSON_REFERENCE_ALIASES.get(who, ())[:4]):
                        detected_contact = who
                        break
            if not detected_contact and droll_actor:
                detected_contact = droll_actor
            # Never misattribute third-party narration about an on-stage person unless explicit sender-verb matched
            if detected_contact in co_present_set and not sender_m:
                detected_contact = ''
                continue
            if detected_contact:
                matched_line = clause
                break

        if matched_line and detected_contact:
            thread = rt['threads'].setdefault(detected_contact, [])
            msg_id = f'story-{seg_id}'
            if not any(x.get('id') == msg_id for x in thread):
                is_call = ('来电' in matched_line or '电话' in matched_line or '查岗' in matched_line)
                thread.append({
                    'id': msg_id,
                    'sender': detected_contact,
                    'kind': 'call' if is_call else 'text',
                    'text': matched_line,
                    'clock': seg_clock,
                    'unread': True,
                    'disposition': 'pending',
                    'ts': time.time(),
                })
                del thread[:-MAX_PHONE_THREAD_MESSAGES]
                changed = True
        if not is_partial:
            synced.add(seg_id)
            changed = True
    if changed:
        rt['synced_seg_ids'] = list(synced)[-32:]
        if persist:
            save_phone_runtime(root, rt)
    return rt


def phone_badge_summary(root: Path | str, save_epoch: str, state: dict, *, rt_in: dict | None = None) -> dict:
    rt = rt_in if isinstance(rt_in, dict) else load_phone_runtime(root, save_epoch=save_epoch)
    unread = 0
    has_incoming_call = False
    for msgs in (rt.get('threads') or {}).values():
        for m in msgs or []:
            if isinstance(m, dict) and m.get('unread'):
                unread += 1
                if m.get('kind') == 'call' and m.get('disposition') == 'pending':
                    has_incoming_call = True
    deployed = ((state.get('items') or {}).get('deployed') or [])
    camera_count = 0
    hot_camera_alerts = 0
    for item in deployed:
        if isinstance(item, dict) and save_store.device_channel(item) in ('video', 'audio'):
            camera_count += 1
            oa = item.get('offline_alert')
            if isinstance(oa, dict) and oa.get('level') == 'hot':
                hot_camera_alerts += 1
    seized_count = len(rt.get('seized_notices') or [])
    return {
        'unread': unread,
        'has_incoming_call': has_incoming_call,
        'camera_count': camera_count,
        'hot_camera_alerts': hot_camera_alerts,
        'seized_count': seized_count,
        'pending_bridge_count': len(rt.get('pending_bridge') or []),
    }


def build_phone_view(
    root: Path | str,
    save_epoch: str,
    state: dict,
    *,
    schedule_radar: dict,
    presence: dict,
    player_location: str,
    fast_lane_available: bool = False,
    fast_lane_kind: str = 'none',
    fast_lane_model: str = '',
    fast_lane_reason: str = '',
    current_anchor_id: str = '',
    clock_is_shadow: bool = False,
) -> dict:
    """Build 3-in-1 Diegetic Phone payload (Threads + Dark Mirror Cameras + Schedule Memo)."""
    rt = load_phone_runtime(root, save_epoch=save_epoch)
    clock = ((state.get('runtime') or {}).get('clock') or {'day': 1, 'time': '12:00'})
    weekday = str((state.get('runtime') or {}).get('weekday') or '')
    contacts_order = VALID_PHONE_CONTACTS
    threads_out = []
    for who in contacts_order:
        loc = ''
        if who == '徐承邺':
            loc = save_store.effective_npc_location(state, '徐承邺')
        else:
            p_row = presence.get(who) if isinstance(presence, dict) else {}
            loc = str((p_row or {}).get('location') or '')
        co_present = bool(loc and loc == player_location)
        msgs = list((rt.get('threads') or {}).get(who) or [])
        unread = sum(1 for m in msgs if isinstance(m, dict) and m.get('unread'))
        has_unread_call = any(
            isinstance(m, dict) and m.get('unread') and m.get('kind') == 'call'
            for m in msgs
        )
        threads_out.append({
            'contact': who,
            'location': loc,
            'co_present': co_present,
            'can_message': bool(who in save_store.HEROINES and not co_present),
            'unread': unread,
            'has_unread_call': has_unread_call,
            'messages': msgs[-20:],
        })

    # Tab 2: Dark Mirror Surveillance (unified SSOT remote_cast + offline_alert + spycam evidence/clues + seized notices)
    cameras_out = []
    deployed = ((state.get('items') or {}).get('deployed') or [])
    intl_v = state.get('intimate') if isinstance(state.get('intimate'), dict) else {}
    sub_v = str(intl_v.get('sub_location') or '')
    try:
        import injection_core as _ic_pv
    except Exception:
        _ic_pv = None
    for item in deployed:
        if not isinstance(item, dict):
            continue
        ch = save_store.device_channel(item)
        if ch not in ('video', 'audio'):
            continue
        d_loc = str(item.get('location') or '')
        same_room = False
        if d_loc == player_location and _ic_pv is not None:
            same_room = bool(
                intl_v.get('room_confirmed')
                and _ic_pv.zone_matches_scene(item, d_loc, sub_v)
                and _ic_pv.spot_matches_sub_location(item.get('spot'), sub_v)
            )
        remote_here = save_store.resolve_device_remote_cast(
            state, presence, player_location, item, same_room=same_room,
        )
        cameras_out.append({
            'item_id': str(item.get('id') or item.get('item_id') or ''),
            'name': str(item.get('name') or '隐蔽装置'),
            'channel': ch,
            'location': d_loc,
            'sub_location': str(item.get('sub_location') or ''),
            'spot': str(item.get('spot') or '隐蔽角落'),
            'hidden': bool(item.get('hidden', True)),
            'detected_risk': max(0, min(100, int(item.get('detected_risk') or 0))),
            'installed_at': str(item.get('installed_clock') or item.get('installed_at') or ''),
            'remote_cast': remote_here,
            'signal_live': bool(item.get('signal_live', True)),
            'offline_alert': copy.deepcopy(item.get('offline_alert')) if isinstance(item.get('offline_alert'), dict) else None,
            'can_retrieve_here': bool(d_loc and d_loc == player_location),
        })

    mech_v = state.get('mechanics') if isinstance(state.get('mechanics'), dict) else {}
    spycam_evidence_out = [
        {
            'heroine': h,
            'location': str(rec.get('location') or ''),
            'spot': str(rec.get('spot') or ''),
            'channel': str(rec.get('channel') or 'video'),
            'summary': str(rec.get('summary') or ''),
        }
        for h, rec in ((mech_v.get('spycam_evidence') or {}).items() if isinstance(mech_v.get('spycam_evidence'), dict) else ())
        if isinstance(rec, dict) and not rec.get('used')
    ]
    intel_state_v = state.get('intel') if isinstance(state.get('intel'), dict) else {}
    owned_intel_v = set(intel_state_v.get('held') or ()) | set(intel_state_v.get('consumed') or ())
    spycam_clues_out = [
        {
            'id': str(c.get('id') or ''),
            'kind': str(c.get('kind') or 'intel'),
            'target': str(c.get('target') or ''),
            'intel_id': str(c.get('intel_id') or ''),
            'location': str(c.get('location') or ''),
            'spot': str(c.get('spot') or ''),
            'channel': str(c.get('channel') or 'video'),
            'summary': str(c.get('summary') or ''),
            'claimed': bool(c.get('claimed') or (c.get('intel_id') and c['intel_id'] in owned_intel_v)),
            'can_acquire_intel': bool(c.get('intel_id') and c['intel_id'] not in owned_intel_v),
        }
        for c in (mech_v.get('spycam_clues') or ())
        if isinstance(c, dict) and c.get('summary')
    ][-8:]

    same_gap_view = (not current_anchor_id) or (not rt.get('gap_anchor_id')) or (rt.get('gap_anchor_id') == current_anchor_id)
    sent_in_gap = int(rt.get('sent_in_gap') or 0) if same_gap_view else 0
    in_flight = len(_prune_send_locks(rt)) if same_gap_view else 0
    remaining_sends = max(0, MAX_PHONE_MESSAGES_PER_GAP - sent_in_gap - in_flight)
    return {
        'clock': clock,
        'clock_is_shadow': bool(clock_is_shadow),
        'weekday': weekday,
        'player_location': player_location,
        'fast_lane_available': bool(fast_lane_available),
        'fast_lane_kind': str(fast_lane_kind or ('api' if fast_lane_available else 'none')),
        'fast_lane_model': str(fast_lane_model or ''),
        'fast_lane_reason': str(fast_lane_reason or ''),
        'sent_in_gap': sent_in_gap,
        'pending_sends': in_flight,
        'remaining_sends': remaining_sends,
        'max_send_per_gap': MAX_PHONE_MESSAGES_PER_GAP,
        'threads': threads_out,
        'cameras': cameras_out,
        'spycam_evidence': spycam_evidence_out,
        'spycam_clues': spycam_clues_out,
        'seized_notices': list(rt.get('seized_notices') or [])[-4:],
        'schedule_radar': schedule_radar,
        'badge': phone_badge_summary(root, save_epoch, state, rt_in=rt),
    }


def build_phone_reply_prompt(
    contact: str,
    contact_location: str,
    clock: dict,
    player_message: str,
    recent_thread: list[dict],
    *,
    defense_intact: bool = True,
    root: Path | str | None = None,
    secrets_unlocked: tuple[str, ...] = (),
    stage_hint: str = '',
    state: dict | None = None,
    hidden_hint: str = '',
    mem_store: dict | None = None,
    recent_story_lines: list[str] | None = None,
    xcy_co_located: bool = False,
    allow_meetup_intent: bool = False,
    player_location: str = '',
) -> tuple[str, str]:
    anchor = _voice_anchor_for_state(contact, state, stage_hint=stage_hint, defense_intact=defense_intact)
    if root is not None:
        secret_rule, unlocked_notes = _build_secret_guard_clause(root, secrets_unlocked)
    else:
        secret_rule = '绝不越界破防或泄露 K01 遗嘱与 S01~S04 未解锁暗线'
        unlocked_notes = []
    intent_clause = (
        '若你在回复中明确答应了短期约定或即将赶去见徐志北（仅限已答应的真实表态，严禁无铺垫倒贴），'
        '可附可选字段 "intent":{"kind":"promise|meetup","eta_min":20到60整数(仅meetup),"summary":"<=44字约定摘要"}；无实质约定则省略或写 null。'
        if allow_meetup_intent
        else '仅当你在回复中明确答应了某件具体小事时可附 "intent":{"kind":"promise","summary":"<=44字"}；当前严禁答应立刻赶赴见面（不可填 meetup）。'
    )
    sys_prompt = (
        f'你是《深渊天平》里的 {contact}，正在用手机微信回复徐志北。\n'
        f'人设语气：{anchor}。\n'
        '硬性规则：\n'
        '1. 仅输出裸 JSON：{"reply":"1~2句自然微信文字（≤65字）","mood":"calm|warm|guarded|flustered","intent":null或对象}\n'
        f'2. 符合你当下所在地点与时间，严禁凭空猜测或说出你不在场时发生的事；{intent_clause}\n'
        '3. 严守称谓辈分与驻地铁律（徐念薇为二姐/养姐非妹妹，禁喊志北哥哥或自称妹妹/小妹；苏婉青常住市中心顶层公寓非主宅）；'
        f'未破防前保持礼法分寸，{secret_rule}。'
    )
    mem_snip = _compact_memory_snippet(
        root, mem_store, query=str(player_message or ''), cast=[contact], location=contact_location or '', max_chars=750,
    )
    user_obj = {
        'contact': contact,
        'defense_intact': bool(defense_intact),
        **({'persona_stage': stage_hint} if stage_hint else {}),
        **({'current_mood_nuance': hidden_hint} if hidden_hint else {}),
        **({'unlocked_secrets': unlocked_notes} if unlocked_notes else {}),
        **({'shared_memory': mem_snip['shared']} if mem_snip.get('shared') else {}),
        **({'recent_story_context': list(recent_story_lines)[-2:]} if recent_story_lines else {}),
        **({'co_located_warning': '徐承邺此刻正与你同处一地，回信须极度克制简短、严防被他瞥见或起疑。'} if xcy_co_located else {}),
        'your_current_location': contact_location or '外出途中',
        **({'xu_zhibei_location': player_location} if player_location else {}),
        'clock': f"第{clock.get('day', 1)}天 {clock.get('time', '12:00')}",
        'recent_messages': [
            {'from': m.get('sender'), 'text': m.get('text')}
            for m in (recent_thread or [])[-4:]
        ],
        'xu_zhibei_sent': str(player_message or '').strip()[:160],
    }
    return sys_prompt, json.dumps(user_obj, ensure_ascii=False)


def parse_phone_reply(
    root: Path | str,
    contact: str,
    location: str,
    raw_text: str,
    secrets_unlocked=(),
    *,
    allow_meetup_intent: bool = False,
) -> dict:
    text = str(raw_text or '').strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*', '', text)
        text = re.sub(r'\s*```$', '', text).strip()
    obj = None
    try:
        obj = json.loads(text)
    except Exception:
        m = re.search(r'\{[\s\S]*\}', text)
        if m:
            try:
                obj = json.loads(m.group(0))
            except Exception:
                obj = None
    if not isinstance(obj, dict) or not str(obj.get('reply') or '').strip():
        raise ValueError('手机回信格式无效')
    reply = sc.strip_dialogue_subtext(str(obj['reply'])).strip().strip('「」“”"')[:100]
    mood = str(obj.get('mood') or 'calm').strip()
    if mood not in ('calm', 'warm', 'guarded', 'flustered'):
        mood = 'calm'
    msg_list = [{'kind': 'dialogue', 'speaker': contact, 'text': reply}]
    guard = sc.guardrail_check_prefix(
        root,
        location,
        [contact],
        msg_list,
        secrets_unlocked=tuple(secrets_unlocked or ()),
        allow_player_dialogue=False,
        player_input='',
    )
    if not guard.get('ok'):
        raise ValueError(guard.get('error') or '手机回信触发暗线守卫')
    prk_err = _check_persona_residence_kinship(root, location, [contact], msg_list)
    if prk_err:
        raise ValueError(prk_err)
    clean_intent = None
    raw_intent = obj.get('intent')
    if isinstance(raw_intent, dict):
        ikind = str(raw_intent.get('kind') or '').strip().lower()
        isum = re.sub(r'[\r\n]+', ' ', str(raw_intent.get('summary') or '').strip())[:48]
        # Reject refused/negated reply masquerading as meetup/promise
        neg_reply = bool(re.search(r'不行|没空|不方便|算了|改天|别来|不去|不能去|抽不开身|不必了', reply))
        if ikind == 'meetup' and allow_meetup_intent and isum and not neg_reply:
            try:
                eta_m = max(20, min(60, int(raw_intent.get('eta_min') or 30)))
            except (TypeError, ValueError):
                eta_m = 30
            clean_intent = {'kind': 'meetup', 'eta_min': eta_m, 'summary': isum}
        elif ikind == 'promise' and isum and not neg_reply:
            clean_intent = {'kind': 'promise', 'summary': isum}
    return {'reply': reply, 'mood': mood, 'intent': clean_intent}


def reserve_phone_send_slot(
    root: Path | str,
    save_epoch: str,
    *,
    anchor_id: str = '',
    lock_id: str = '',
) -> dict:
    """Atomically reserve one per-gap phone message slot with TTL lock (must be called under store._locked())."""
    rt = load_phone_runtime(root, save_epoch=save_epoch)
    if anchor_id and rt.get('gap_anchor_id') != anchor_id:
        rt['gap_anchor_id'] = anchor_id
        rt['sent_in_gap'] = 0
        rt['pending_send_locks'] = []
        rt['pending_sends'] = 0
        rt['meetup_gap_anchor_id'] = ''
    live_locks = _prune_send_locks(rt)
    used = max(0, int(rt.get('sent_in_gap') or 0))
    if used + len(live_locks) >= MAX_PHONE_MESSAGES_PER_GAP:
        raise ValueError(f'本幕间已发送 {MAX_PHONE_MESSAGES_PER_GAP} 条微信，请先推进剧情后再联络')
    lid = str(lock_id or f'lock-{time.time_ns()}')
    live_locks.append({'id': lid, 'anchor_id': str(anchor_id or ''), 'ts': time.time()})
    rt['pending_send_locks'] = live_locks
    rt['pending_sends'] = len(live_locks)
    rt['_last_lock_id'] = lid
    return save_phone_runtime(root, rt)


def release_phone_send_slot(
    root: Path | str,
    save_epoch: str,
    *,
    anchor_id: str = '',
    lock_id: str = '',
) -> dict:
    """Release an unused pending phone send slot on worker/validation error."""
    rt = load_phone_runtime(root, save_epoch=save_epoch)
    if anchor_id and rt.get('gap_anchor_id') and rt.get('gap_anchor_id') != anchor_id:
        return rt
    live_locks = _prune_send_locks(rt)
    if lock_id:
        live_locks = [x for x in live_locks if x.get('id') != lock_id]
    elif live_locks:
        live_locks = live_locks[:-1]
    rt['pending_send_locks'] = live_locks
    rt['pending_sends'] = len(live_locks)
    return save_phone_runtime(root, rt)


def record_phone_exchange(
    root: Path | str,
    save_epoch: str,
    *,
    contact: str,
    player_text: str,
    reply_text: str,
    clock_label: str,
    anchor_id: str = '',
    current_anchor_id: str = '',
    mood: str = '',
    lock_id: str = '',
    intent_note: str = '',
    mark_meetup_used: bool = False,
    persist: bool = True,
    rt_in: dict | None = None,
) -> dict:
    rt = rt_in if isinstance(rt_in, dict) else load_phone_runtime(root, save_epoch=save_epoch)
    same_gap = (not anchor_id) or (not rt.get('gap_anchor_id')) or (rt.get('gap_anchor_id') == anchor_id)
    if current_anchor_id and anchor_id and current_anchor_id != anchor_id:
        same_gap = False
    if same_gap and anchor_id and not rt.get('gap_anchor_id'):
        rt['gap_anchor_id'] = anchor_id
    thread = rt['threads'].setdefault(contact, [])
    for m in thread:
        if isinstance(m, dict):
            m['unread'] = False
    now = time.time()
    thread.append({
        'id': f'me-{int(now * 1000)}',
        'sender': '徐志北',
        'kind': 'text',
        'text': player_text[:160],
        'clock': clock_label,
        'unread': False,
        'disposition': 'sent',
        'ts': now,
    })
    thread.append({
        'id': f're-{int(now * 1000) + 1}',
        'sender': contact,
        'kind': 'text',
        'text': reply_text[:120],
        'clock': clock_label,
        'unread': False,
        'disposition': 'received',
        **({'mood': mood} if mood in ('calm', 'warm', 'guarded', 'flustered') else {}),
        **({'intent_note': intent_note[:60]} if intent_note else {}),
        'ts': now + 0.01,
    })
    del thread[:-MAX_PHONE_THREAD_MESSAGES]
    if same_gap:
        live_locks = _prune_send_locks(rt)
        had_lock = bool(lock_id and any(x.get('id') == lock_id for x in live_locks))
        if lock_id and (not had_lock) and int(rt.get('sent_in_gap') or 0) >= MAX_PHONE_MESSAGES_PER_GAP:
            raise ValueError('本轮发信配额已满，超时回执已放弃')
        if lock_id:
            live_locks = [x for x in live_locks if x.get('id') != lock_id]
        elif live_locks:
            live_locks = live_locks[:-1]
        rt['pending_send_locks'] = live_locks
        rt['pending_sends'] = len(live_locks)
        rt['sent_in_gap'] = int(rt.get('sent_in_gap') or 0) + 1
        if mark_meetup_used:
            rt['meetup_gap_anchor_id'] = str(current_anchor_id or anchor_id or rt.get('gap_anchor_id') or 'used')
    mood_note = {
        'flustered': '（语气偏向慌乱泛红）',
        'warm': '（语气偏向温软亲近）',
        'guarded': '（语气偏向戒备克制）',
    }.get(str(mood or '').strip(), '')
    tail_intent = f'（{intent_note}）' if intent_note else ''
    rt['pending_bridge'].append({
        'contact': contact,
        'kind': 'chat',
        'text': f'【手机微信】徐志北给{contact}发消息「{player_text[:48]}」，{contact}回复「{reply_text[:60]}」{mood_note}{tail_intent}。',
        'ts': now,
    })
    del rt['pending_bridge'][:-8]
    if persist:
        return save_phone_runtime(root, rt)
    rt['version'] = save_store.PHONE_SCHEMA_VERSION
    rt['updated_at'] = now
    return rt


def record_phone_disposition(
    root: Path | str,
    save_epoch: str,
    *,
    contact: str,
    disposition: str,
) -> dict:
    """Record mark_read / ignore_read / mute_flip / dismiss_seized on phone state and bridge to next turn."""
    if disposition == 'dismiss_seized':
        rt = load_phone_runtime(root, save_epoch=save_epoch)
        rt['seized_notices'] = []
        return save_phone_runtime(root, rt)
    if disposition not in ('mark_read', 'ignore_read', 'mute_flip'):
        raise ValueError('无效的手机处理方式')
    if contact not in VALID_PHONE_CONTACTS:
        raise ValueError('无效的联系人')
    rt = load_phone_runtime(root, save_epoch=save_epoch)
    thread = rt['threads'].get(contact) or []
    had_unread = False
    had_unread_call = False
    for m in thread:
        if isinstance(m, dict) and m.get('unread'):
            had_unread = True
            if m.get('kind') == 'call':
                had_unread_call = True
    if disposition == 'mute_flip' and had_unread and not had_unread_call:
        raise ValueError('仅未接来电支持静音反扣，普通消息请选择已读不回或标为已读')
    for m in thread:
        if isinstance(m, dict) and m.get('unread'):
            m['unread'] = False
            m['disposition'] = disposition
    now = time.time()
    if had_unread and disposition == 'ignore_read':
        rt['pending_bridge'].append({
            'contact': contact,
            'kind': 'disposition',
            'text': f'【手机处置】徐志北查看了{contact}发来的消息，选择已读不回。',
            'ts': now,
        })
    elif had_unread_call and disposition == 'mute_flip':
        rt['pending_bridge'].append({
            'contact': contact,
            'kind': 'disposition',
            'text': f'【手机处置】{contact}来电时，徐志北直接静音并反扣手机暂不接听。',
            'ts': now,
        })
        rt['pending_mute_flip_adr'] = True
    del rt['pending_bridge'][:-8]
    return save_phone_runtime(root, rt)

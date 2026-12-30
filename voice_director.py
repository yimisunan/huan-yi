"""Stage 1.5 Voice Director: tier-aware Fish Audio prosody polishing, prompt builder, and deterministic guardrails.

Keeps spoken display text (`message.text`) 100% untouched while generating and validating
tier-specific `voice_script` overrides for heroine `[D:]` lines.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

try:
    import save_store as _vd_save_store
except Exception:
    _vd_save_store = None

_VD_DESIRE_TIERS = getattr(_vd_save_store, 'DESIRE_TIERS', {
    'subtle': 20, 'mild': 30, 'warm': 50, 'plateau': 60, 'high': 70, 'critical': 80, 'peak_voice': 90, 'max': 100,
})
_VD_ACUTE_SHAME_ACTIVE = int(getattr(_vd_save_store, 'ACUTE_SHAME_ACTIVE', 45) or 45)

VOICED_HEROINES = ('沈知韫', '苏婉青', '徐念薇')
VALID_MODES = ('off', 'smart', 'always')
VALID_PROVIDERS = ('follow_settlement', 'custom_api', 'antigravity')
VALID_TIERS = ('free', 'pro', 'drama')
SCOPED_XML_MODELS = frozenset({'drama-3', 's3-pro', 's3-pro-free'})
VALID_XML_TAG_NAMES = frozenset({
    'whisper', 'soft', 'emphasis', 'stress', 'slow', 'fast', 'forceful',
})

HEROINE_VOICE_SPINES = {
    '沈知韫': '成熟中低声区，字头清楚，重音落得稳。',
    '徐念薇': '音色清亮，咬字利落，留意停顿的长短。',
    '苏婉青': '音色温润，连读自然，尾音有弹性。',
}

_BRACKET_TAG_RE = re.compile(r'\[([^\]\r\n]{1,180})\]')
_LEADING_BRACKET_RE = re.compile(r'^\s*\[([^\]\r\n]{1,180})\]')
_ANY_XML_TAG_RE = re.compile(r'<(/?)([a-zA-Z][a-zA-Z0-9_-]{0,30})(?:\s+[^>\r\n]{1,120})?>')
_PHONEME_SPAN_RE = re.compile(r'<\|phoneme_start\|>[^<]{1,40}<\|phoneme_end\|>')
_PHONEME_TOKEN_RE = re.compile(r'<\|[^|]{1,40}\|>')
_SUBTEXT_SURFACE_RE = re.compile(r'[｛{]([^｜|}\r\n]+)[｜|][^｝}\r\n]+[｝}]')
_SPOKEN_CORE_RE = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]+')
_FENCE_RE = re.compile(r'```(?:json)?\s*([\s\S]*?)```', re.IGNORECASE)
_VOICE_CFG_CACHE: dict[str, tuple[tuple[int, int], dict]] = {}


def normalize_mode(value: object, default: str = 'off') -> str:
    s = str(value or '').strip().lower()
    return s if s in VALID_MODES else default


def normalize_provider(value: object, default: str = 'follow_settlement') -> str:
    s = str(value or '').strip().lower()
    return s if s in VALID_PROVIDERS else default


def normalize_tier(value: object, default: str = 'free') -> str:
    s = str(value or '').strip().lower()
    return s if s in VALID_TIERS else default


def read_active_voice_profile(root: str | Path) -> dict:
    """Read active voice_tier and heroine tts_model from voice_config.json with mtime caching."""
    cfg_path = Path(root) / 'voice_config.json'
    key = str(cfg_path.resolve())
    try:
        st = cfg_path.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        return {
            'tier': 'free',
            'heroine_model': 's3-pro-free',
            'is_xml_native': True,
        }
    cached = _VOICE_CFG_CACHE.get(key)
    if cached and cached[0] == sig:
        return dict(cached[1])
    try:
        raw = json.loads(cfg_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    settings = raw.get('__settings__') if isinstance(raw.get('__settings__'), dict) else {}
    tier = str(settings.get('voice_tier') or '').strip().lower()
    heroine_models = []
    for name in VOICED_HEROINES:
        hcfg = raw.get(name) if isinstance(raw.get(name), dict) else {}
        hm = str(hcfg.get('tts_model') or '').strip()
        if hm:
            heroine_models.append(hm)
    heroine_model = heroine_models[0] if heroine_models else str(settings.get('fish_tts_model') or 's3-pro-free').strip()
    if tier not in VALID_TIERS:
        if heroine_model == 'drama-3':
            tier = 'drama'
        elif heroine_model in ('s3-pro', 's2.1-pro'):
            tier = 'pro'
        else:
            tier = 'free'
    prof = {
        'tier': tier,
        'heroine_model': heroine_model or 's3-pro-free',
        'is_xml_native': heroine_model in SCOPED_XML_MODELS,
    }
    _VOICE_CFG_CACHE[key] = (sig, prof)
    return dict(prof)


def extract_recent_repeated_tags(
    history: list[dict] | tuple[dict, ...] | None,
    *,
    max_turns: int = 3,
    min_repeats: int = 2,
    limit: int = 3,
) -> list[str]:
    """Detect over-repeated leading `[...]` tags across recent heroine dialogue lines."""
    if not isinstance(history, (list, tuple)) or not history:
        return []
    counts: dict[str, int] = {}
    display: dict[str, str] = {}
    for turn in list(history)[-max_turns:]:
        if not isinstance(turn, dict):
            continue
        msgs = turn.get('messages')
        if not isinstance(msgs, list):
            continue
        for m in msgs:
            if not isinstance(m, dict):
                continue
            if m.get('kind') != 'dialogue' or m.get('speaker') not in VOICED_HEROINES:
                continue
            src = str(m.get('voice_script') or m.get('text') or '').strip()
            lm = _LEADING_BRACKET_RE.match(src)
            if not lm:
                continue
            raw_tag = lm.group(1).strip()
            norm = re.sub(r'\s+', ' ', raw_tag).lower()
            if not norm or norm in ('pause', 'break', 'long pause', 'long-break'):
                continue
            counts[norm] = counts.get(norm, 0) + 1
            display.setdefault(norm, raw_tag)
    repeated = [
        display[k]
        for k, cnt in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        if cnt >= min_repeats
    ]
    return repeated[:limit]


def build_zone2_voice_cue(
    root: str | Path,
    history: list[dict] | tuple[dict, ...] | None = None,
    *,
    voice_director_active: bool = False,
) -> str:
    """Build a compact (<80 chars) dynamic Zone 2 voice cue (zero static Zone 0 bloat)."""
    if voice_director_active:
        return '【声演】主模型专注写自然口语与戏感即可，三女主精细声演标签由后台语音导演按档接管。'
    prof = read_active_voice_profile(root)
    tier = prof['tier']
    model = prof['heroine_model']
    if tier == 'drama' or model == 'drama-3':
        base = '【声演·Drama3】三女主善用具象短导演词与长句换挡，按需用<soft>/<whisper>/<emphasis>点缀2~10字；'
    elif prof['is_xml_native']:
        base = '【声演·S3】三女主按需使用精炼短标签与必要词级XML，忌冗长堆砌；'
    else:
        base = '【声演·S2.1】三女主优先精炼短英文情绪标，少用XML；'
    rep = extract_recent_repeated_tags(history, max_turns=3, min_repeats=2, limit=2)
    if rep:
        joined = '/'.join(f'[{t[:36].strip()}]' for t in rep)
        return f'{base}忌复读近期高频标:{joined}。'
    return base


def has_heroine_dialogue(messages: list[dict] | None) -> bool:
    if not isinstance(messages, list):
        return False
    return any(
        isinstance(m, dict)
        and m.get('kind') == 'dialogue'
        and m.get('speaker') in VOICED_HEROINES
        and str(m.get('text') or '').strip()
        for m in messages
    )


def detect_high_tension_messages(messages: list[dict] | None) -> bool:
    """Lightweight heuristic for smart-mode activation on high-tension / emotional confrontation turns."""
    if not isinstance(messages, list):
        return False
    cue_re = re.compile(
        r'cry|sob|chok|whisper|trembl|crack|moan|pant|gasp|whimper|furious|sharp|icy|'
        r'耳语|哽咽|哭腔|破音|发颤|质问|摊牌|撞见|压低|贴耳|喘|呻吟|冷笑|咬牙',
        re.I,
    )
    hits = 0
    for m in messages:
        if not isinstance(m, dict):
            continue
        if m.get('kind') == 'dialogue' and m.get('speaker') in VOICED_HEROINES:
            txt = str(m.get('text') or '')
            if cue_re.search(txt):
                hits += 1
    return hits >= 1


def _parse_voice_panel_map(panels) -> dict[str, dict]:
    """Normalize both raw dict panels (save_state['panels']) and view list[str] panels."""
    if isinstance(panels, dict):
        return {k: v for k, v in panels.items() if isinstance(v, dict)}
    panel_map: dict[str, dict] = {}
    if isinstance(panels, list):
        for line in panels:
            if not isinstance(line, str):
                continue
            m_nm = re.match(r'^\[([^\]]+)\]\s*(.*)$', line.strip())
            if not m_nm:
                continue
            who = m_nm.group(1).strip()
            body = m_nm.group(2)
            row: dict[str, int] = {}
            for key in ('体力', '欲望', '堕落', '羞耻', '高潮', '好感'):
                km = re.search(rf'{key}\s*[:：]?\s*(-?\d+)', body)
                if km:
                    row[key] = int(km.group(1))
            if '体力' not in row:
                row['体力'] = 100
            panel_map[who] = row
    return panel_map


def build_heroine_desire_voice_tiers(panels, cast: list[str] | tuple[str, ...] | None = None) -> dict[str, dict]:
    """Build qualitative desire tiers for active heroines (respects fatigue <=35; zero raw numbers leaked)."""
    panel_map = _parse_voice_panel_map(panels)
    if not panel_map:
        return {}
    names = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    out: dict[str, dict] = {}
    for h in names:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
            des = int(row.get('欲望', 0) or 0)
        except (TypeError, ValueError):
            continue
        if sta <= 35 or des < _VD_DESIRE_TIERS['mild']:
            continue
        if des >= _VD_DESIRE_TIERS['peak_voice']:
            out[h] = {'tier': 'peak', 'cue': '临界溃堤：气息急促微哑、压不住轻颤，仍须100%忠于原词并尊重停手'}
        elif des >= _VD_DESIRE_TIERS['high']:
            out[h] = {'tier': 'high', 'cue': '情潮翻涌：声线微颤、尾音发软发哑（保留本人声线脊梁反差）'}
        elif des >= _VD_DESIRE_TIERS['warm']:
            out[h] = {'tier': 'warm', 'cue': '暗涌初起：可偶带轻顿或压抑微喘，维持表面克制'}
        else:
            out[h] = {'tier': 'mild', 'cue': '微温略怯：尾音轻半度、偶有半拍微顿，保持日常克制不喘息'}
    return out


_HEROINE_DEPRAVITY_VOICE_CUES = {
    '沈知韫': {
        'deep': '私密双面反差：卸下台面威仪后嗓音低沉微哑，带克制不住的熟女掌控欲与偏执压迫（100%忠于原词并尊重停手）',
        'terminal': '终局双面反差：关门独处声线沙哑滚烫、慢条斯理却不容抽身，母性独占与禁忌失控并存（100%忠于原词并尊重停手）',
    },
    '苏婉青': {
        'deep': '私密双面反差：人前端庄外壳退去后声线柔媚发软、尾音带偷情般的微颤气音（100%忠于原词并尊重停手）',
        'terminal': '终局双面反差：私下彻底抛开婚约礼数，柔软迎合里藏着羞耻上瘾的滚烫喘息与低哑勾缠（100%忠于原词并尊重停手）',
    },
    '徐念薇': {
        'deep': '私密双面反差：清冷语调下呼吸发紧微哑，字句清醒带刺却透出偏执灼热（100%忠于原词并尊重停手）',
        'terminal': '终局双面反差：冷静孤高与失控炙热极度对冲，咬字锋利尾音发颤、带着同坠深渊的执拗（100%忠于原词并尊重停手）',
    },
}


def build_heroine_depravity_voice_tiers(
    panels,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    privacy: str = 'open_public',
    intimate_active: bool = False,
) -> dict[str, dict]:
    """Build qualitative dual-mask depravity voice cues for private/covert scenes (dep>=60, stamina>35, zero raw numbers)."""
    panel_map = _parse_voice_panel_map(panels)
    if not panel_map:
        return {}
    private_ctx = bool(intimate_active or str(privacy or '') in ('locked_private', 'thin_wall', 'under_cover'))
    if not private_ctx:
        return {}
    names = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    out: dict[str, dict] = {}
    for h in names:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
            dep = int(row.get('堕落', 0) or 0)
        except (TypeError, ValueError):
            continue
        if sta <= 35 or dep < 60:
            continue
        tier_key = 'terminal' if dep >= 90 else 'deep'
        cue = (_HEROINE_DEPRAVITY_VOICE_CUES.get(h) or {}).get(tier_key)
        if cue:
            out[h] = {'tier': tier_key, 'cue': cue}
    return out


def build_heroine_shame_voice_tiers(
    panels,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    acute_shame_map: dict | None = None,
    intimate_active: bool = False,
) -> dict[str, dict]:
    """Build qualitative shame/acute-shame voice cues (respects fatigue <=35; zero raw numbers leaked)."""
    panel_map = _parse_voice_panel_map(panels)
    if not panel_map:
        return {}
    ac_map = acute_shame_map if isinstance(acute_shame_map, dict) else {}
    names = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    out: dict[str, dict] = {}
    for h in names:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
            shame = int(row.get('羞耻', 100) if row.get('羞耻') is not None else 100)
            dep = int(row.get('堕落', 0) or 0)
            ac_val = int(ac_map.get(h, 0) or 0)
        except (TypeError, ValueError):
            continue
        if sta <= 35:
            continue
        if ac_val >= _VD_ACUTE_SHAME_ACTIVE:
            if dep >= 60:
                out[h] = {
                    'tier': 'acute_contrast',
                    'cue': '背德羞潮反差：瞬时羞耻翻涌却激起压不住的发软微哑，喘息与尾音在体面与禁忌间剧烈拉扯（100%忠于原词并尊重停手）',
                }
            else:
                out[h] = {
                    'tier': 'acute_surge',
                    'cue': '瞬时羞窘翻涌：耳热气短、语速微乱，强端体面却藏不住字尾局促发颤（100%忠于原词并尊重停手）',
                }
        elif intimate_active and shame >= 75:
            out[h] = {
                'tier': 'high_shame_intimate',
                'cue': '高羞耻亲密拉扯：嘴硬绷着分寸、声线发紧带克制停顿，尾音藏着难掩的微颤（100%忠于原词并尊重停手）',
            }
    return out


_HEROINE_ORGASM_EDGE_VOICE_CUES = {
    '沈知韫': '寸止/濒临绝顶：平日低沉威仪的嗓音压成克制不住的沙哑断喘，字尾轻颤微哑却仍死咬分寸（100%忠于原词并尊重停手）',
    '苏婉青': '寸止/濒临绝顶：柔婉声线彻底发软发颤、带泪意气声与细碎啜喘，尾音像快要绷断般轻晃（100%忠于原词并尊重停手）',
    '徐念薇': '寸止/濒临绝顶：清冷咬字发紧却泄出滚烫紧绷的急促抽气，越强撑清醒尾音微颤反差越锐（100%忠于原词并尊重停手）',
}


def build_heroine_orgasm_voice_tiers(
    panels,
    intimate: dict | None = None,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    intimate_active: bool = False,
) -> dict[str, dict]:
    """Build qualitative orgasm/edging/multi-orgasm/afterglow voice cues (stamina <=35 silent; zero raw numbers)."""
    panel_map = _parse_voice_panel_map(panels)
    if not panel_map:
        return {}
    intl = intimate if isinstance(intimate, dict) else {}
    held_set = set(intl.get('climax_held_targets') or ())
    sess_orgs = intl.get('session_orgasms') if isinstance(intl.get('session_orgasms'), dict) else {}
    ag_map = intl.get('afterglow_window') if isinstance(intl.get('afterglow_window'), dict) else {}
    sag_map = intl.get('synced_afterglow') if isinstance(intl.get('synced_afterglow'), dict) else {}
    scene_on = bool(intimate_active or intl.get('scene_active'))
    names = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    out: dict[str, dict] = {}
    for h in names:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
            org = int(row.get('高潮', 0) or 0)
            s_org = int(sess_orgs.get(h, 0) or 0)
            ag_t = int(((ag_map.get(h) or {}).get('turns')) or 0) if isinstance(ag_map.get(h), dict) else 0
            sag_t = int(sag_map.get(h, 0) or 0)
        except (TypeError, ValueError):
            continue
        if sta <= 35:
            continue
        if scene_on and (h in held_set or org >= 80):
            cue = _HEROINE_ORGASM_EDGE_VOICE_CUES.get(
                h, '濒临绝顶：气息短促颤抖、尾音沙哑拉扯（100%忠于原词并尊重停手）'
            )
            out[h] = {'tier': 'edge', 'cue': cue}
        elif scene_on and s_org >= 2:
            _multi_cues = {
                '沈知韫': '连潮过载余颤：昔日沉稳低音彻底发软微哑，字句间藏不住急促碎喘与失力气音（绝对忠于原词并尊重停手）',
                '苏婉青': '连潮过载余颤：柔软声线彻底绵哑湿润、夹着细碎哭喘与止不住的软颤气音（绝对忠于原词并尊重停手）',
                '徐念薇': '连潮过载余颤：清冷吐字发紧发抖，强撑清醒却漏出压抑不住的细微抽气与软哑余颤（绝对忠于原词并尊重停手）',
            }
            out[h] = {
                'tier': 'multi_orgasm',
                'cue': _multi_cues.get(h, '连潮过载余颤：神经极敏、嗓音软哑带碎裂轻喘，句间自然漏出细微失力气音（绝对忠于原词并尊重停手）'),
            }
        elif ag_t > 0:
            if sag_t > 0:
                _sag_cues = {
                    '沈知韫': '同频绝顶余韵：低哑熟龄声线彻底褪去冷锋，呼吸滚烫发软、尾音裹着难得失神依恋轻叹（绝对忠于原词并尊重停手）',
                    '苏婉青': '同频绝顶余韵：温软声线甜哑发颤、带着失神后的湿热气音与黏人轻叹（绝对忠于原词并尊重停手）',
                    '徐念薇': '同频绝顶余韵：清冷声调少见放软微哑，呼吸温热略促、字尾藏着回神后的轻颤停顿（绝对忠于原词并尊重停手）',
                }
                out[h] = {
                    'tier': 'afterglow',
                    'cue': _sag_cues.get(h, '同频绝顶余韵：呼吸温热发软、声线微哑带着失神后的滚烫依恋轻叹（绝对忠于原词并尊重停手）'),
                }
            else:
                _ag_cues = {
                    '沈知韫': '绝顶余温未散：低沉声线偏轻微哑、句间带着回神稳气时的轻顿与余颤（绝对忠于原词并尊重停手）',
                    '苏婉青': '绝顶余温未散：柔婉声线又轻又糯、偶带未散尽的绵软微喘与羞怯停顿（绝对忠于原词并尊重停手）',
                    '徐念薇': '绝顶余温未散：清冽咬字尚留一丝轻哑与羞恼回神停顿，气息偏轻偏慢（绝对忠于原词并尊重停手）',
                }
                out[h] = {
                    'tier': 'afterglow',
                    'cue': _ag_cues.get(h, '绝顶余温未散：声线偏轻微哑、略带余颤停顿与回神后的柔缓气音（绝对忠于原词并尊重停手）'),
                }
        elif scene_on and org >= 60:
            _rise_cues = {
                '沈知韫': '快感明显攀升：端庄低沉声线渐沉变浅，语尾压着克制不住的微热暗哑停顿（绝对忠于原词并尊重停手）',
                '苏婉青': '快感明显攀升：温软声线渐显湿软微颤，话尾不自觉带出轻浅热气与软顿（绝对忠于原词并尊重停手）',
                '徐念薇': '快感明显攀升：清冷吐字略紧微快，句尾压不住极轻的一缕发烫抽气（绝对忠于原词并尊重停手）',
            }
            out[h] = {
                'tier': 'rising',
                'cue': _rise_cues.get(h, '快感明显攀升：呼吸渐沉变浅，语尾偶带克制不住的微热轻顿（绝对忠于原词并尊重停手）'),
            }
    return out


def build_heroine_wetness_voice_tiers(
    panels,
    intimate: dict | None = None,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    privacy: str = 'open_public',
    intimate_active: bool = False,
) -> dict[str, dict]:
    """Build dynamic wetness voice cues (covert high-wet embarrassment & intimate slick breath; silent at stamina<=35; zero digits)."""
    panel_map = _parse_voice_panel_map(panels)
    if not panel_map:
        return {}
    intl = intimate if isinstance(intimate, dict) else {}
    wet_map = intl.get('wetness') if isinstance(intl.get('wetness'), dict) else {}
    scene_on = bool(intimate_active or intl.get('scene_active'))
    eff_priv = str(privacy or intl.get('privacy') or 'open_public')
    is_covert = eff_priv in ('open_public', 'semi_open', 'thin_wall', 'under_cover')
    names = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    covert_cues = {
        '沈知韫': '湿透暗藏羞窘：强端董事长冷稳声线却暗忌衣下湿黏破绽被察觉，尾音微紧带极轻屏息（绝对忠于原词并尊重停手）',
        '苏婉青': '湿透暗藏羞窘：表面温软应酬却心虚耳热，句尾发轻发虚、暗藏强抑慌意气音（绝对忠于原词并尊重停手）',
        '徐念薇': '湿透暗藏羞窘：清冷咬字刻意加快保持镇定，尾音紧绷透出藏不住的羞恼微颤（绝对忠于原词并尊重停手）',
    }
    intimate_cues = {
        '沈知韫': '高湿失守低喘：端庄外壳下呼吸湿热发哑，句间带克制不住的沉软微颤气声（绝对忠于原词并尊重停手）',
        '苏婉青': '高湿失守低喘：丰沛湿软下声线彻底发糯发甜，句尾黏软带细碎湿润轻喘（绝对忠于原词并尊重停手）',
        '徐念薇': '高湿失守低喘：清冷语调染上急促发烫气音，越强压越显羞耻失守微颤（绝对忠于原词并尊重停手）',
    }
    out: dict[str, dict] = {}
    for h in names:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
            wet = int(wet_map.get(h, 0) or 0)
        except (TypeError, ValueError):
            continue
        if sta <= 35:
            continue
        if is_covert and (not scene_on) and wet >= 75:
            out[h] = {
                'tier': 'wet_covert',
                'cue': covert_cues.get(h, '湿透暗藏羞窘：表面维持克制却难掩局促屏息与微颤（绝对忠于原词并尊重停手）'),
            }
        elif scene_on and wet >= 80:
            out[h] = {
                'tier': 'wet_intimate',
                'cue': intimate_cues.get(h, '高湿失守低喘：呼吸湿热发软、尾音带细碎轻喘（绝对忠于原词并尊重停手）'),
            }
    return out


def build_heroine_creampie_voice_tiers(
    panels,
    buffs,
    physiology,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    privacy: str = 'open_public',
) -> dict[str, dict]:
    """Compute compact dynamic creampie/scare voice cues (strictly silent when stamina <= 35; zero digits)."""
    panel_map: dict[str, dict] = {}
    if isinstance(panels, dict):
        panel_map = {k: v for k, v in panels.items() if isinstance(v, dict)}
    elif isinstance(panels, list):
        for line in panels:
            if not isinstance(line, str):
                continue
            m_nm = re.match(r'^\[([^\]]+)\]', line.strip())
            if not m_nm:
                continue
            m_st = re.search(r'体力\s*(-?\d+)', line)
            panel_map[m_nm.group(1)] = {'体力': int(m_st.group(1)) if m_st else 100}
    cast_list = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    buffs_actors = (buffs.get('actors') if isinstance(buffs, dict) and isinstance(buffs.get('actors'), dict) else (buffs if isinstance(buffs, dict) else {}))
    phys_map = physiology if isinstance(physiology, dict) else {}
    priv = str(privacy or 'open_public').strip()
    out: dict[str, dict] = {}
    for h in cast_list:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
        except (TypeError, ValueError):
            sta = 100
        if sta <= 35:
            continue
        p_slot = phys_map.get(h) if isinstance(phys_map.get(h), dict) else {}
        stage = str(p_slot.get('pregnancy_stage') or 'none')
        if stage in ('observed', 'confirmed'):
            out[h] = {
                'tier': 'scare',
                'cue': '险孕惊惶暗涌：表面强装镇定却藏不住声线发抖与局促屏息，尾音带微凉轻颤（100%忠于原词）',
            }
            continue
        h_buffs = buffs_actors.get(h) if isinstance(buffs_actors.get(h), list) else []
        fl_turns = 0
        for b in h_buffs:
            if (isinstance(b, dict) and b.get('effect_id') == 'fluid_lock'
                    and b.get('domain', 'physiology') == 'physiology' and not b.get('source_item_id')):
                try:
                    fl_turns = max(fl_turns, int(b.get('turns') or 0))
                except (TypeError, ValueError):
                    pass
        if fl_turns == 0 and isinstance(p_slot, dict):
            try:
                fl_turns = int(p_slot.get('fluid_lock_turns') or 0)
            except (TypeError, ValueError):
                fl_turns = 0
        if fl_turns >= 17 and not bool(p_slot.get('fluid_lock_suspended')) and priv in ('open_public', 'semi_open', 'thin_wall'):
            out[h] = {
                'tier': 'fluid_public',
                'cue': '带液强端体面：体内满胀温热却须在人前周旋，句尾藏着极轻的羞窘抽气与微哑停顿（100%忠于原词）',
            }
    return out


def build_heroine_body_dev_voice_tiers(
    panels,
    intimate: dict | None = None,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    intimate_active: bool = False,
    privacy: str = 'open_public',
) -> dict[str, dict]:
    """Build dynamic body-sensitivity / semi-open cue voice cues (strictly silent when stamina <= 35; zero digits)."""
    panel_map: dict[str, dict] = {}
    if isinstance(panels, dict):
        panel_map = {k: v for k, v in panels.items() if isinstance(v, dict)}
    elif isinstance(panels, list):
        for line in panels:
            if not isinstance(line, str):
                continue
            m_nm = re.match(r'^\[([^\]]+)\]', line.strip())
            if not m_nm:
                continue
            m_st = re.search(r'体力\s*(-?\d+)', line)
            panel_map[m_nm.group(1)] = {'体力': int(m_st.group(1)) if m_st else 100}
    intl = intimate if isinstance(intimate, dict) else {}
    cast_list = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    bd_all = intl.get('body_dev') if isinstance(intl.get('body_dev'), dict) else {}
    cues_all = intl.get('body_cues') if isinstance(intl.get('body_cues'), dict) else {}
    sources_all = intl.get('cue_sources') if isinstance(intl.get('cue_sources'), dict) else {}
    just_lv = intl.get('just_leveled_body_dev') if isinstance(intl.get('just_leveled_body_dev'), list) else []
    leveled_h = {
        str(row.get('heroine') or '')
        for row in just_lv
        if isinstance(row, dict) and int(row.get('new_level') or 0) >= 1
    }
    scene_on = bool(intimate_active or intl.get('scene_active'))
    eff_priv = str(privacy or intl.get('privacy') or 'open_public').strip()
    out: dict[str, dict] = {}
    for h in cast_list:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
        except (TypeError, ValueError):
            sta = 100
        if sta <= 35:
            continue
        h_bd = bd_all.get(h) if isinstance(bd_all.get(h), dict) else {}
        max_bd = 0
        for _v in h_bd.values():
            try:
                max_bd = max(max_bd, int(_v or 0))
            except (TypeError, ValueError):
                pass
        h_cues = cues_all.get(h) if isinstance(cues_all.get(h), list) else []
        h_src = sources_all.get(h) if isinstance(sources_all.get(h), dict) else {}
        has_grounded_cue = any(cid in h_src for cid in h_cues) if h_src else bool(h_cues)
        semi_open_cue = bool(has_grounded_cue and eff_priv in ('open_public', 'semi_open', 'thin_wall'))
        intimate_lv3 = bool(scene_on and max_bd >= 80)
        if h in leveled_h or semi_open_cue or intimate_lv3:
            out[h] = {
                'tier': 'body_trigger',
                'cue': '敏点触动反差：被精准碰到最敏感处时句尾藏着极轻的一声惊颤抽气与瞬间软哑变调，绝对忠于原词并尊重停手',
            }
    return out


def build_heroine_stamina_voice_tiers(
    panels,
    intimate: dict | None = None,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    intimate_active: bool = False,
) -> dict[str, dict]:
    """Build dynamic erotic-languor breath cues for 16..35 intimate/afterglow heroines (strictly silent when stamina <= 15; zero digits)."""
    panel_map: dict[str, dict] = {}
    if isinstance(panels, dict):
        panel_map = {k: v for k, v in panels.items() if isinstance(v, dict)}
    elif isinstance(panels, list):
        for line in panels:
            if not isinstance(line, str):
                continue
            m_nm = re.match(r'^\[([^\]]+)\]', line.strip())
            if not m_nm:
                continue
            m_st = re.search(r'体力\s*(-?\d+)', line)
            panel_map[m_nm.group(1)] = {'体力': int(m_st.group(1)) if m_st else 100}
    intl = intimate if isinstance(intimate, dict) else {}
    cast_list = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    ag_map = intl.get('afterglow_window') if isinstance(intl.get('afterglow_window'), dict) else {}
    sess_orgs = intl.get('session_orgasms') if isinstance(intl.get('session_orgasms'), dict) else {}
    sag_map = intl.get('synced_afterglow') if isinstance(intl.get('synced_afterglow'), dict) else {}
    scene_on = bool(intimate_active or intl.get('scene_active'))
    languor_cues = {
        '沈知韫': '情欲软瘫微喘：体能渐虚却强端威仪，声线低哑轻颤、句尾藏着极轻的一丝失力换气（绝对忠于原词并尊重停手）',
        '苏婉青': '情欲软瘫微喘：连番纠缠后腰软失力，声线湿软发糯、尾音带细碎轻喘与柔弱乞缓感（绝对忠于原词并尊重停手）',
        '徐念薇': '情欲软瘫微喘：肩背发软仍咬牙撑着清醒，声线偏冷紧哑、字句间透出压不住的细颤轻吸（绝对忠于原词并尊重停手）',
    }
    languor_multi_cues = {
        '沈知韫': '连潮过载软瘫气声：连番绝顶后彻底失力微哑，平日冷稳语调化作极轻断续气音与无力余颤（绝对忠于原词并尊重停手）',
        '苏婉青': '连潮过载软瘫气声：接连失守后浑身绵软虚脱，声线极轻湿糯、夹着细弱乞缓哭喘气音（绝对忠于原词并尊重停手）',
        '徐念薇': '连潮过载软瘫气声：多次绝顶耗尽气力仍倔强咬字，声线轻哑发抖、句间溢出极细碎失力吸气（绝对忠于原词并尊重停手）',
    }
    languor_sync_cues = {
        '沈知韫': '同频绝顶脱力余韵：共赴顶峰后疲软发烫，声线低轻柔和微哑，尾音带难得卸防后的滚烫轻叹（绝对忠于原词并尊重停手）',
        '苏婉青': '同频绝顶脱力余韵：同频失神后软成一团，声线极轻甜哑、裹着依恋微颤与柔缓气音（绝对忠于原词并尊重停手）',
        '徐念薇': '同频绝顶脱力余韵：清醒共坠后气力渐空，清冷声线柔化发轻微哑、字尾留着温热停顿（绝对忠于原词并尊重停手）',
    }
    languor_ag_cues = {
        '沈知韫': '绝顶脱力余温气声：高潮耗体后呼吸轻浅微哑，强撑体面却透出软瘫回神时的细弱停顿（绝对忠于原词并尊重停手）',
        '苏婉青': '绝顶脱力余温气声：高潮余韵里绵软无力，声线轻飘湿软、带着柔缓气音与羞怯轻叹（绝对忠于原词并尊重停手）',
        '徐念薇': '绝顶脱力余温气声：失守后肩背酸软乏力，清冽声线压得极轻带一丝回神后的涩哑轻顿（绝对忠于原词并尊重停手）',
    }
    out: dict[str, dict] = {}
    for h in cast_list:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
        except (TypeError, ValueError):
            sta = 100
        if sta <= 15 or sta > 35:
            continue
        ag_slot = ag_map.get(h) if isinstance(ag_map.get(h), dict) else {}
        try:
            ag_turns = int(ag_slot.get('turns', 0) or 0)
            s_org = int(sess_orgs.get(h, 0) or 0)
            sag_t = int(sag_map.get(h, 0) or 0)
        except (TypeError, ValueError):
            ag_turns, s_org, sag_t = 0, 0, 0
        if scene_on or ag_turns > 0:
            if ag_turns > 0 and sag_t > 0:
                cue_sel = languor_sync_cues.get(h, languor_cues.get(h, '同频脱力余韵（绝对忠于原词并尊重停手）'))
            elif scene_on and s_org >= 2:
                cue_sel = languor_multi_cues.get(h, languor_cues.get(h, '连潮软瘫微喘（绝对忠于原词并尊重停手）'))
            elif ag_turns > 0:
                cue_sel = languor_ag_cues.get(h, languor_cues.get(h, '绝顶脱力余温（绝对忠于原词并尊重停手）'))
            else:
                cue_sel = languor_cues.get(h, '情欲软瘫微喘：体能渐虚、声线轻哑微颤并尊重停手（绝对忠于原词）')
            out[h] = {
                'tier': 'languor_breath',
                'cue': cue_sel,
            }
    return out


def build_heroine_control_voice_tiers(
    panels,
    intimate: dict | None = None,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    intimate_active: bool = False,
    privacy: str = 'open_public',
    has_social_insight: bool = False,
) -> dict[str, dict]:
    """Build dynamic power-balance & Lv.4 abyss-reflex voice cues (dominated_yield >=+45 / abyss_reflex Lv.4 / tug_of_war [-20,+20]); strictly silent at stamina <= 35; zero digits."""
    panel_map: dict[str, dict] = {}
    if isinstance(panels, dict):
        panel_map = {k: v for k, v in panels.items() if isinstance(v, dict)}
    elif isinstance(panels, list):
        for line in panels:
            if not isinstance(line, str):
                continue
            m_nm = re.match(r'^\[([^\]]+)\]', line.strip())
            if not m_nm:
                continue
            m_st = re.search(r'体力\s*(-?\d+)', line)
            m_pas = re.search(r'被动\s*Lv\.?(\d+)', line)
            panel_map[m_nm.group(1)] = {
                '体力': int(m_st.group(1)) if m_st else 100,
                '被动': int(m_pas.group(1)) if m_pas else 0,
            }
    intl = intimate if isinstance(intimate, dict) else {}
    cast_list = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    priv_now = str(privacy or intl.get('privacy') or 'open_public')
    scene_on = bool(intimate_active or intl.get('scene_active') or priv_now == 'locked_private')
    if not scene_on:
        return {}
    ctrl_map = intl.get('control') if isinstance(intl.get('control'), dict) else {}
    defaults = {'沈知韫': -60, '徐念薇': -35, '苏婉青': -15}
    dom_cues = {
        '沈知韫': '高位倒错臣服：强端女董事长威仪却在节奏完全受制时藏不住低哑微颤与压抑低喘（绝对忠于原词）',
        '苏婉青': '高位倒错臣服：卸下防线后的柔顺依附感，声线湿软贴近、尾音带细碎轻颤与乖顺喘息（绝对忠于原词）',
        '徐念薇': '高位倒错臣服：骄傲防线被拿捏时的清醒羞耻反差，咬唇绷紧却溢出一丝低哑失守吸气（绝对忠于原词）',
    }
    abyss_cues = {
        '沈知韫': '深渊条件反射：私下被目光锁住或轻唤便本能卸去半分冷硬，声线转低发哑带克制不住的微乱轻息（绝对忠于原词）',
        '苏婉青': '深渊条件反射：听见贴近声息便下意识放软声调，尾音泛潮微颤透出习以为常的羞顺依恋（绝对忠于原词）',
        '徐念薇': '深渊条件反射：明知已深陷掌控仍强撑清冷咬字，呼吸却抢先发紧微哑、在停顿处泄出滚烫轻颤（绝对忠于原词）',
    }
    tug_cues = {
        '沈知韫': '危险拉锯争锋：嘴上试图稳住长辈与掌舵威严，语速微顿间透出被步步逼近的紧绷气音（绝对忠于原词）',
        '苏婉青': '危险拉锯争锋：礼数防线与隐秘动摇剧烈拉扯，句尾微颤带慌乱换气与克制吞咽声（绝对忠于原词）',
        '徐念薇': '危险拉锯争锋：冷眼硬撑不肯示弱，字句偏冷紧绷却在停顿处露出一线轻颤气音（绝对忠于原词）',
    }
    out: dict[str, dict] = {}
    for h in cast_list:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
        except (TypeError, ValueError):
            sta = 100
        if sta <= 35:
            continue
        raw_pas = row.get('被动', 0)
        if isinstance(raw_pas, int):
            pas_lv = raw_pas
        else:
            mp = re.search(r'(\d+)', str(raw_pas or 0))
            pas_lv = int(mp.group(1)) if mp else 0
        try:
            raw_c = int(ctrl_map.get(h, defaults.get(h, -30)) if ctrl_map.get(h) is not None else defaults.get(h, -30))
        except (TypeError, ValueError):
            raw_c = defaults.get(h, -30)
        pub_pen_vc = 18 if has_social_insight else 25
        eff_c = max(-100, raw_c - pub_pen_vc) if priv_now in ('open_public', 'semi_open') else raw_c
        if eff_c >= 45:
            out[h] = {'tier': 'dominated_yield', 'cue': dom_cues.get(h, '高位倒错臣服：受制压抑低喘与微颤尾音（绝对忠于原词）')}
        elif pas_lv >= 4 and (intimate_active or intl.get('scene_active') or priv_now == 'locked_private'):
            out[h] = {'tier': 'abyss_reflex', 'cue': abyss_cues.get(h, '深渊条件反射：低哑贴近微颤轻息（绝对忠于原词）')}
        elif -20 <= eff_c <= 20:
            out[h] = {'tier': 'tug_of_war', 'cue': tug_cues.get(h, '危险拉锯争锋：嘴硬紧绷间带克制气音（绝对忠于原词）')}
    return out


def build_heroine_vigilance_voice_tiers(
    panels,
    vigilance: dict | None = None,
    intimate: dict | None = None,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    location: str = '',
    intimate_active: bool = False,
) -> dict[str, dict]:
    """Build qualitative surveillance/stealth voice cues (stamina <=35 silent; zero digits; supports dict & list[str])."""
    panel_map = _parse_voice_panel_map(panels)
    if not panel_map:
        return {}
    vig = vigilance if isinstance(vigilance, dict) else {}
    intl = intimate if isinstance(intimate, dict) else {}
    cast_raw = list(cast or VOICED_HEROINES)
    cast_list = [h for h in cast_raw if h in VOICED_HEROINES]
    xu_onstage = '徐承邺' in cast_raw
    raw_pos = str(vig.get('位置') or vig.get('position') or '外地').strip()
    vig_loc = '徐家主宅' if raw_pos == '徐家住宅' else raw_pos
    cur_loc = '徐家主宅' if str(location or '').strip() == '徐家住宅' else str(location or '').strip()
    xu_same_bldg = bool(vig_loc in ('徐家主宅', '市中心顶层公寓') and vig_loc == cur_loc)

    vig_map: dict[str, tuple[int, int]] = {}
    raw_tgts = vig.get('目标') if isinstance(vig.get('目标'), dict) else vig.get('targets')
    if isinstance(raw_tgts, dict):
        for k, info in raw_tgts.items():
            if isinstance(info, dict):
                try:
                    vv = int(info.get('警惕', info.get('vigilance', 0)) or 0)
                    dd = int(info.get('发现', info.get('discovery', 0)) or 0)
                except (TypeError, ValueError):
                    vv, dd = 0, 0
                vig_map[str(k)] = (vv, dd)
    elif isinstance(raw_tgts, list):
        for info in raw_tgts:
            if isinstance(info, dict):
                nm = str(info.get('name') or info.get('target') or '').strip()
                if not nm:
                    continue
                try:
                    vv = int(info.get('vigilance', info.get('警惕', 0)) or 0)
                    dd = int(info.get('discovery', info.get('发现', 0)) or 0)
                except (TypeError, ValueError):
                    vv, dd = 0, 0
                vig_map[nm] = (vv, dd)

    priv_now = str(intl.get('privacy') or 'open_public').strip()
    try:
        noise_val = int(intl.get('noise_risk') or 0)
    except (TypeError, ValueError):
        noise_val = 0
    adr_map = intl.get('adrenaline_window') if isinstance(intl.get('adrenaline_window'), dict) else {}
    scene_on = bool(intimate_active or intl.get('scene_active'))
    covert_priv = priv_now in ('thin_wall', 'under_cover', 'semi_open')

    out: dict[str, dict] = {}
    for h in cast_list:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
        except (TypeError, ValueError):
            sta = 100
        if sta <= 35:
            continue
        hv, hd = vig_map.get(h, (0, 0))
        adr_slot = adr_map.get(h) if isinstance(adr_map.get(h), dict) else {}
        try:
            adr_t = int(adr_slot.get('turns') or 0)
        except (TypeError, ValueError):
            adr_t = 0
        adr_src = str(adr_slot.get('source') or '')
        adr_vig = bool(adr_t > 0 and adr_src in ('vigilance_close_call', 'stealth_thrill', 'imminent_door', 'phone_mute_flip'))

        if hd >= 3 or hv >= 85:
            out[h] = {
                'tier': 'exposed_cornered',
                'cue': '濒临摊牌压迫：端庄外壳几近绷裂，声线发紧微哑带克制不住的惊悸颤音与孤注一掷换气（绝对忠于原词并尊重停手）',
            }
        elif (covert_priv and noise_val >= 35) or (xu_same_bldg and (covert_priv or scene_on)):
            out[h] = {
                'tier': 'covert_hush',
                'cue': '隔墙同栋压喘：刻意压低气音、咬字轻促，句间藏着怕被门外听见的屏息颤意与喉间闷软微喘（绝对忠于原词并尊重停手）',
            }
        elif hv >= 40 or xu_onstage or adr_vig:
            out[h] = {
                'tier': 'checkin_double_mask',
                'cue': '查岗双面伪装：表层极力维持平日体面自然语调，句尾却漏出一丝偷情心虚、耳热换气与压不住的微颤（绝对忠于原词并尊重停手）',
            }
    return out


def build_heroine_item_voice_tiers(
    panels,
    buffs,
    intimate: dict | None = None,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    wardrobe_traits: dict[str, list[str] | tuple[str, ...] | set[str]] | None = None,
    privacy: str = 'open_public',
    just_expired_buffs: list[dict] | tuple[dict, ...] | None = None,
    abyss_temper: dict | None = None,
) -> dict[str, dict]:
    """Build 10th dynamic voice cue track for active items/wardrobe/withdrawal/imprint (physical acoustics survive sta<=35 until blackout <=15; zero digits)."""
    panel_map = _parse_voice_panel_map(panels)
    if not panel_map:
        return {}
    intl = intimate if isinstance(intimate, dict) else {}
    cast_list = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    buffs_actors = (
        buffs.get('actors')
        if isinstance(buffs, dict) and isinstance(buffs.get('actors'), dict)
        else (buffs if isinstance(buffs, dict) else {})
    )
    tipsy_map = intl.get('tipsy_turns') if isinstance(intl.get('tipsy_turns'), dict) else {}
    traits_map = wardrobe_traits if isinstance(wardrobe_traits, dict) else {}
    eff_priv = str(privacy or intl.get('privacy') or 'open_public').strip()
    is_covert_priv = eff_priv in ('open_public', 'semi_open', 'thin_wall')
    zi_map = (abyss_temper.get('zone_imprint') or {}) if isinstance(abyss_temper, dict) else {}
    exp_list = list(just_expired_buffs or ()) if isinstance(just_expired_buffs, (list, tuple)) else []

    _rv_cov_cues = {
        '沈知韫': '半公开暗震强忍：极力维持冷艳威仪的沉稳语调，字尾却绷着一丝压不住的细颤与骤停换气（绝对忠于原词并尊重停手）',
        '苏婉青': '半公开暗震强忍：柔声强端端庄体面，尾音却泛起极轻的湿软发抖与忍耐轻吸（绝对忠于原词并尊重停手）',
        '徐念薇': '半公开暗震强忍：刻意冷清压平语速，字句间隙漏出一丝咬唇强忍的短促微颤（绝对忠于原词并尊重停手）',
    }
    _rv_prv_cues = {
        '沈知韫': '私密暗震失声：平日冷硬声线被细密震颤搅得低哑碎乱，句尾带着克制不住的颤喘（绝对忠于原词并尊重停手）',
        '苏婉青': '私密暗震失声：嗓音湿软甜糯得发抖，话音随暗震起落泛起绵软轻喘（绝对忠于原词并尊重停手）',
        '徐念薇': '私密暗震失声：清冷咬字发紧打颤，句间藏不住骤促气音与轻颤低哼（绝对忠于原词并尊重停手）',
    }
    _restraint_cues = {
        '沈知韫': '私密轻缚受制：高傲声线被束缚感压低发紧，隐忍喘息间透出不甘却无力挣脱的暗哑张力（绝对忠于原词并尊重停手）',
        '苏婉青': '私密轻缚受制：声线柔弱发颤，带着半推半就的委屈软气与依顺微喘（绝对忠于原词并尊重停手）',
        '徐念薇': '私密轻缚受制：尾音倔强紧绷却带着羞恼轻颤，气息偏急而克制（绝对忠于原词并尊重停手）',
    }
    _withdraw_cues = {
        '沈知韫': '退潮骤冷回防：强效燥意或震颤刚散，声线骤然收冷发哑、带着压抑羞愤与强装镇定的微僵（绝对忠于原词并尊重停手）',
        '苏婉青': '退潮羞窘哑声：余韵骤退后心虚涌上，语调偏轻发虚、尾音带一丝没来得及稳住的局促换气（绝对忠于原词并尊重停手）',
        '徐念薇': '退潮冷涩逃避：清醒回笼后羞恼偏冷，咬字短促发紧、夹着一丝极轻的不自然微喘（绝对忠于原词并尊重停手）',
    }

    out: dict[str, dict] = {}
    for h in cast_list:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
        except (TypeError, ValueError):
            sta = 100
        if sta <= 15:
            continue
        raw_tr = traits_map.get(h) or ()
        h_traits = {str(t).strip() for t in raw_tr if isinstance(t, str) and t.strip()}
        h_buffs = [
            b for b in (buffs_actors.get(h) if isinstance(buffs_actors.get(h), list) else ())
            if isinstance(b, dict) and int(b.get('turns') or 0) > 0
        ]
        h_mods = {str(b.get('modifier') or '') for b in h_buffs if b.get('modifier')}
        try:
            tipsy_t = int(tipsy_map.get(h) or 0)
        except (TypeError, ValueError):
            tipsy_t = 0

        # Physical acoustic cues survive sta<=35 down to blackout (>15)
        if 'hood_muffle' in h_traits:
            out[h] = {
                'tier': 'muffled_hood',
                'cue': '蒙头阻声发闷：气息与尾音被贴身布料略微闷住、呼吸近而微促，伴细碎闷哑气音与局促换气（绝对忠于原词并尊重停手）',
            }
            continue
        if 'remote_vibe' in h_mods:
            if is_covert_priv:
                out[h] = {
                    'tier': 'remote_vibe_covert',
                    'cue': _rv_cov_cues.get(h, '半公开暗震强忍：表层极力保持平静语调，句尾漏出一丝压不住的细微发抖与轻吸（绝对忠于原词并尊重停手）'),
                }
            else:
                out[h] = {
                    'tier': 'remote_vibe_private',
                    'cue': _rv_prv_cues.get(h, '私密暗震失声：语调被贴身震颤牵动得湿软发哑、句间克制不住颤喘停顿（绝对忠于原词并尊重停手）'),
                }
            continue
        if 'blindfold' in h_traits or 'blindfold' in h_mods or any(b.get('source_item_id') == 'SHOP-013' for b in h_buffs):
            out[h] = {
                'tier': 'blindfold_tremble',
                'cue': '盲视惊颤骤吸：因失去视线格外敏锐，声线易现半拍惊惶骤吸气与紧绷轻颤（绝对忠于原词并尊重停手）',
            }
            continue

        # Non-physical psychological/catalytic cues remain silent at sta <= 35
        if sta <= 35:
            continue
        if 'restraint' in h_mods and eff_priv == 'locked_private':
            out[h] = {
                'tier': 'restraint_yield',
                'cue': _restraint_cues.get(h, '私密轻缚受制：声线因受制而微紧轻颤、呼吸低促带着羞耻张力（绝对忠于原词并尊重停手）'),
            }
        elif (
            'aphrodisiac_potent' in h_mods
            or 'sensory_lock' in h_mods
            or any(b.get('domain') == 'sensual' and str(b.get('tier') or '').upper() == 'L3' for b in h_buffs)
        ):
            out[h] = {
                'tier': 'aphrodisiac_l3',
                'cue': '强催化湿软灼喘：语调被滚烫感官牵动得湿软发哑、句间克制不住轻促喘息与微颤停顿（绝对忠于原词并尊重停手）',
            }
        elif any(b.get('domain') == 'sensual' and str(b.get('tier') or '').upper() == 'L2' for b in h_buffs):
            out[h] = {
                'tier': 'aphrodisiac_l2',
                'cue': '中阶催化微颤：声线比平日柔热半度、尾音略软发虚，换气间藏着一丝克制的燥热轻颤（绝对忠于原词并尊重停手）',
            }
        elif isinstance(zi_map.get(h), dict) and int((zi_map.get(h) or {}).get('turns') or 0) > 0:
            out[h] = {
                'tier': 'zone_imprint_tremble',
                'cue': '敏区余颤气音：身躯尚留易感热麻，声线比平日敏锐轻软、句尾易现极轻的一丝颤意（绝对忠于原词并尊重停手）',
            }
        elif any(
            isinstance(eb, dict) and eb.get('target') == h and eb.get('reason') != 'overnight' and (
                eb.get('modifier') in ('remote_vibe', 'restraint', 'aphrodisiac_potent', 'sensory_lock')
                or (eb.get('domain') == 'sensual' and str(eb.get('tier') or '').upper() in ('L2', 'L3'))
            )
            for eb in exp_list
        ):
            out[h] = {
                'tier': 'withdrawal_crash',
                'cue': _withdraw_cues.get(h, '退潮冷涩微僵：强效燥意刚退，声线略显发哑局促并带着回过神后的羞窘克制（绝对忠于原词并尊重停手）'),
            }
        elif tipsy_t >= 1 or 'wine' in h_mods:
            out[h] = {
                'tier': 'tipsy_soft',
                'cue': '微醺软糯拖腔：酒意熏得语速微缓、尾音绵软带一丝迷离轻叹与半推半就的温热气音（绝对忠于原词并尊重停手）',
            }
    return out


def build_heroine_hidden_voice_tiers(
    panels,
    intimate: dict | None = None,
    mechanics: dict | None = None,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    privacy: str = 'open_public',
    operation: dict | None = None,
    npc_mind: dict | None = None,
    micro_states: dict | None = None,
) -> dict[str, dict]:
    """Build 12th dynamic voice cue track for hidden interactive states & dark-box mind cues (stamina <= 35 strictly silent; zero digits)."""
    panel_map = _parse_voice_panel_map(panels)
    if not panel_map:
        return {}
    intl = intimate if isinstance(intimate, dict) else {}
    mech = mechanics if isinstance(mechanics, dict) else {}
    mind_map = npc_mind if isinstance(npc_mind, dict) else {}
    ms_map = micro_states if isinstance(micro_states, dict) else {}
    cast_list = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    eff_priv = str(privacy or intl.get('privacy') or 'open_public')
    mast_map = mech.get('masturbation_trace') if isinstance(mech.get('masturbation_trace'), dict) else {}
    pm_map = intl.get('public_mask') if isinstance(intl.get('public_mask'), dict) else {}
    adr_map = intl.get('adrenaline_window') if isinstance(intl.get('adrenaline_window'), dict) else {}
    wd_map = intl.get('withdrawal_tracker') if isinstance(intl.get('withdrawal_tracker'), dict) else {}
    ih_map = intl.get('inter_heroine') if isinstance(intl.get('inter_heroine'), dict) else {}
    ks_list = intl.get('keepsakes') if isinstance(intl.get('keepsakes'), list) else []
    op = operation if isinstance(operation, dict) else {}
    confront_owners = set()
    if op.get('code') == 'keepsake_action' and op.get('action_type') == 'confront':
        ks_id = str(op.get('keepsake_id') or '').strip()
        ks_obj = next((k for k in ks_list if isinstance(k, dict) and k.get('id') == ks_id), None)
        if (ks_obj or {}).get('owner'):
            confront_owners.add(str(ks_obj['owner']).strip())
    for ks_rev_h in (intl.get('last_ks_revealed') or ()):
        if ks_rev_h in VOICED_HEROINES:
            confront_owners.add(ks_rev_h)
    spy_ev_map = mech.get('spycam_evidence') if isinstance(mech.get('spycam_evidence'), dict) else {}

    out: dict[str, dict] = {}
    for h in cast_list:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
        except (TypeError, ValueError):
            sta = 100
        if sta <= 35:
            continue
        if h in confront_owners:
            out[h] = {
                'tier': 'keepsake_confront',
                'cue': '当面撞破失声：骤然认出贴身私物瞬间气息陡停、声线发紧发抖，强端镇定却句尾走音失声（绝对忠于原词并尊重停手）',
            }
            continue
        cm_v = mind_map.get(h) if isinstance(mind_map.get(h), dict) else {}
        ms_v = ms_map.get(h) if isinstance(ms_map.get(h), dict) else {}
        try:
            res_v = int(cm_v.get('resentment') or 0)
            dep_v = int(row.get('堕落', 0) or 0)
        except (TypeError, ValueError):
            res_v, dep_v = 0, 0
        # 极高怨怼(>=55)冷封最高优先，严禁被短效心跳窗或面具冲淡成软调
        if res_v >= 55:
            out[h] = {
                'tier': 'resentful_cold',
                'cue': '暗箱芥蒂冷封：声线刻意收冷放平、吐字克制疏离带锋芒，绝无黏腻软调（绝对忠于原词并尊重停手）',
            }
            continue
        if int(mast_map.get(h) or 0) > 0 or (isinstance(spy_ev_map.get(h), dict) and not spy_ev_map[h].get('used')):
            out[h] = {
                'tier': 'masturbation_guilt',
                'cue': '余韵心虚走音：刻意稳住平日端庄声线却气息发虚、语速略显躲闪，句尾暗藏一丝心虚微哑（绝对忠于原词并尊重停手）',
            }
            continue
        other_h = [o for o in cast_list if o != h]
        if other_h:
            has_rival = any(
                int(ih_map.get(f'{o}->{h}') or 0) == 2 or int(ih_map.get(f'{h}->{o}') or 0) == 2
                for o in other_h
            )
            has_complicit = any(
                int(ih_map.get(f'{o}->{h}') or 0) >= 3 or int(ih_map.get(f'{h}->{o}') or 0) >= 3
                for o in other_h
            )
            if has_rival:
                out[h] = {
                    'tier': 'inter_heroine_rival',
                    'cue': '修罗场暗锋压迫：同场视线交锋下语调清冷带刺或暗藏审视试探，平稳礼数下透出紧绷换气（绝对忠于原词并尊重停手）',
                }
                continue
            if has_complicit:
                out[h] = {
                    'tier': 'inter_heroine_complicit',
                    'cue': '共谋压低气音：心照不宣替彼此打掩护，语调放轻压低、句间带着默契隐晦的贴近气音（绝对忠于原词并尊重停手）',
                }
                continue
        pm_t = int(((pm_map.get(h) or {}).get('turns')) or 0) if isinstance(pm_map.get(h), dict) else 0
        if pm_t > 0 and eff_priv != 'locked_private':
            out[h] = {
                'tier': 'public_mask_tremble',
                'cue': '人前面具暗颤：表层极力维持得体礼数与清朗咬字，句尾却漏出一丝事后未平的微颤气音（绝对忠于原词并尊重停手）',
            }
            continue
        adr_t = int(((adr_map.get(h) or {}).get('turns')) or 0) if isinstance(adr_map.get(h), dict) else 0
        if adr_t > 0:
            out[h] = {
                'tier': 'adrenaline_flush',
                'cue': '激发心跳微促：余波未平下语速略快、胸口微促换气，刻意克制却透出紧绷发烫的隐秘悸动（绝对忠于原词并尊重停手）',
            }
            continue
        wd_t = int(((wd_map.get(h) or {}).get('turns')) or 0) if isinstance(wd_map.get(h), dict) else 0
        if wd_t > 0:
            out[h] = {
                'tier': 'withdrawal_hush',
                'cue': '打断余燥停顿：强装镇定回神却在句间显出半截微滞停顿，尾音残留悬而未落的隐秘燥意（绝对忠于原词并尊重停手）',
            }
            continue
        if res_v >= 30:
            if res_v < 55 and dep_v >= 45:
                out[h] = {
                    'tier': 'resentful_tremble',
                    'cue': '带怨强撑反差：冷声斥责咬字发硬、竭力压住羞愤，却在气口处泄出一缕抑制不住的紧绷颤喘（绝对忠于原词并尊重停手）',
                }
            else:
                out[h] = {
                    'tier': 'resentful_cold',
                    'cue': '暗箱芥蒂冷封：声线刻意收冷放平、吐字克制疏离带锋芒，绝无黏腻软调（绝对忠于原词并尊重停手）',
                }
            continue
        if bool(ms_v.get('confusion_debt')) or str(cm_v.get('last_shift_kind') or '') == 'coy_fluster':
            out[h] = {
                'tier': 'coy_dissonance',
                'cue': '认知失调嘴硬微乱：刻意寻找体面措辞反驳却尾音发虚、句间带半拍耳热躲闪的轻颤停顿（绝对忠于原词并尊重停手）',
            }
            continue
        if int(cm_v.get('recover_left') or 0) > 0:
            out[h] = {
                'tier': 'fragile_recover',
                'cue': '脆弱修复轻语：强装平静里藏着一丝被刺痛后的低落委屈，尾音略微放轻带试探性停顿（绝对忠于原词并尊重停手）',
            }
    return out


_HEROINE_CYCLE_VOICE_CUES = {
    '沈知韫': {
        'ovulation_heat': '高敏潮热反差：强撑女董事长沉稳咬字却藏不住呼吸微促发烫，尾音带一丝压不住的隐秘轻哑（绝对忠于原词并尊重停手）',
        'luteal_tender': '敏倦细腻微颤：端严声线罕见带一分柔和易感，触及贴身时尾音泛出极轻的惊颤气音（绝对忠于原词并尊重停手）',
        'warm_rest_soft': '温养卸防低语：冷硬威仪明显放缓，声线偏低偏软、带一丝罕见的倦意松弛与温热尾音（绝对忠于原词并尊重停手）',
    },
    '苏婉青': {
        'ovulation_heat': '高敏潮热反差：丰沛身段燥热发烫，声线湿软绵密、句尾藏着极轻的发抖抽气与偷情般的心悸微喘（绝对忠于原词并尊重停手）',
        'luteal_tender': '敏倦细腻微颤：胸乳胀敏与情绪黏人交织，尾音柔糯带娇怯轻颤与半推半就的软气音（绝对忠于原词并尊重停手）',
        'warm_rest_soft': '温养卸防低语：语气怯软黏人、尾音绵暖轻柔，透出贪恋掌心暖意与哄劝的乖顺气音（绝对忠于原词并尊重停手）',
    },
    '徐念薇': {
        'ovulation_heat': '高敏潮热反差：清冷咬字下呼吸骤紧发烫，越想冷静克制、停顿处越泄出尖锐细颤的压抑吸气（绝对忠于原词并尊重停手）',
        'luteal_tender': '敏倦细腻微颤：表面清冷带刺却比平日更易惊颤变调，句尾藏着一闪而过的敏感轻吸（绝对忠于原词并尊重停手）',
        'warm_rest_soft': '温养卸防低语：疏离锋芒略褪，声线比平日低半度、嘴硬字句里藏着一丝怕冷思暖的软顿（绝对忠于原词并尊重停手）',
    },
}


def build_heroine_cycle_voice_tiers(
    panels,
    physiology: dict | None = None,
    intimate: dict | None = None,
    cast: list[str] | tuple[str, ...] | None = None,
    *,
    intimate_active: bool = False,
) -> dict[str, dict]:
    """Build 11th dynamic voice cue track for 4-phase hormone cycle (strictly silent at stamina <= 35, pregnant/masked, or follicular; zero digits)."""
    panel_map = _parse_voice_panel_map(panels)
    if not panel_map:
        return {}
    phys_map = physiology if isinstance(physiology, dict) else {}
    intl = intimate if isinstance(intimate, dict) else {}
    cast_list = [h for h in (cast or VOICED_HEROINES) if h in VOICED_HEROINES]
    scene_on = bool(intimate_active or intl.get('scene_active'))
    out: dict[str, dict] = {}
    for h in cast_list:
        row = panel_map.get(h)
        if not isinstance(row, dict):
            continue
        try:
            sta = int(row.get('体力', 100) if row.get('体力') is not None else 100)
            des = int(row.get('欲望', 0) or 0)
            aff = int(row.get('好感', 50) if row.get('好感') is not None else 50)
        except (TypeError, ValueError):
            continue
        if sta <= 35:
            continue
        p_slot = phys_map.get(h) if isinstance(phys_map.get(h), dict) else {}
        stage = str(p_slot.get('pregnancy_stage') or 'none')
        if stage in ('observed', 'confirmed') or p_slot.get('cycle_phase') == '孕期停经':
            continue
        hp = str(p_slot.get('hormone_phase') or '').strip()
        if not hp or hp in ('孕期停经', '卵泡清醒期'):
            continue
        tier_key = ''
        if hp == '排卵高欲期' and (scene_on or des >= 40):
            tier_key = 'ovulation_heat'
        elif hp == '黄体敏倦期' and (scene_on or des >= 30):
            tier_key = 'luteal_tender'
        elif hp == '温养休整期' and (scene_on or aff >= 50):
            tier_key = 'warm_rest_soft'
        if tier_key:
            cue = (_HEROINE_CYCLE_VOICE_CUES.get(h) or {}).get(tier_key)
            if cue:
                out[h] = {'tier': tier_key, 'cue': cue}
    return out


def should_run_voice_director(
    mode: object,
    *,
    tier: str,
    messages: list[dict] | None,
    intimate_active: bool = False,
    tension_high: bool = False,
    desire_tiers: dict[str, dict] | None = None,
    depravity_tiers: dict[str, dict] | None = None,
    shame_tiers: dict[str, dict] | None = None,
    orgasm_tiers: dict[str, dict] | None = None,
    wetness_tiers: dict[str, dict] | None = None,
    creampie_tiers: dict[str, dict] | None = None,
    body_dev_tiers: dict[str, dict] | None = None,
    stamina_tiers: dict[str, dict] | None = None,
    control_tiers: dict[str, dict] | None = None,
    vigilance_tiers: dict[str, dict] | None = None,
    item_tiers: dict[str, dict] | None = None,
    cycle_tiers: dict[str, dict] | None = None,
    hidden_tiers: dict[str, dict] | None = None,
) -> bool:
    eff_mode = normalize_mode(mode, default='off')
    if eff_mode == 'off':
        return False
    if not has_heroine_dialogue(messages):
        return False
    if eff_mode == 'always':
        return True
    # smart mode: fire on Drama 3, intimate scenes, high desire (>=70) / high depravity (>=60 private) / acute shame (>=45) / orgasm edge/multi speaker, or high-tension dialogue
    eff_tier = normalize_tier(tier, default='free')
    speakers = {
        str(m.get('speaker') or '')
        for m in (messages or ())
        if isinstance(m, dict) and m.get('kind') == 'dialogue'
    }
    high_des_speaker = bool(
        isinstance(desire_tiers, dict)
        and desire_tiers
        and any((desire_tiers.get(sp) or {}).get('tier') in ('high', 'peak') for sp in speakers)
    )
    high_dep_speaker = bool(
        isinstance(depravity_tiers, dict)
        and depravity_tiers
        and any((depravity_tiers.get(sp) or {}).get('tier') in ('deep', 'terminal') for sp in speakers)
    )
    acute_shame_speaker = bool(
        isinstance(shame_tiers, dict)
        and shame_tiers
        and any((shame_tiers.get(sp) or {}).get('tier') in ('acute_surge', 'acute_contrast') for sp in speakers)
    )
    high_org_speaker = bool(
        isinstance(orgasm_tiers, dict)
        and orgasm_tiers
        and any((orgasm_tiers.get(sp) or {}).get('tier') in ('edge', 'multi_orgasm') for sp in speakers)
    )
    wet_speaker = bool(
        isinstance(wetness_tiers, dict)
        and wetness_tiers
        and any((wetness_tiers.get(sp) or {}).get('tier') in ('wet_covert', 'wet_intimate') for sp in speakers)
    )
    creampie_speaker = bool(
        isinstance(creampie_tiers, dict)
        and creampie_tiers
        and any((creampie_tiers.get(sp) or {}).get('tier') in ('scare', 'fluid_public') for sp in speakers)
    )
    body_dev_speaker = bool(
        isinstance(body_dev_tiers, dict)
        and body_dev_tiers
        and any((body_dev_tiers.get(sp) or {}).get('tier') == 'body_trigger' for sp in speakers)
    )
    stamina_speaker = bool(
        isinstance(stamina_tiers, dict)
        and stamina_tiers
        and any((stamina_tiers.get(sp) or {}).get('tier') == 'languor_breath' for sp in speakers)
    )
    control_speaker = bool(
        isinstance(control_tiers, dict)
        and control_tiers
        and any((control_tiers.get(sp) or {}).get('tier') in ('dominated_yield', 'abyss_reflex', 'tug_of_war') for sp in speakers)
    )
    vigilance_speaker = bool(
        isinstance(vigilance_tiers, dict)
        and vigilance_tiers
        and any((vigilance_tiers.get(sp) or {}).get('tier') in ('exposed_cornered', 'covert_hush', 'checkin_double_mask') for sp in speakers)
    )
    item_speaker = bool(
        isinstance(item_tiers, dict)
        and item_tiers
        and any(
            (item_tiers.get(sp) or {}).get('tier') in (
                'muffled_hood', 'remote_vibe_covert', 'remote_vibe_private',
                'blindfold_tremble', 'restraint_yield', 'aphrodisiac_l3',
                'aphrodisiac_l2', 'zone_imprint_tremble', 'withdrawal_crash', 'tipsy_soft',
            )
            for sp in speakers
        )
    )
    cycle_speaker = bool(
        isinstance(cycle_tiers, dict)
        and cycle_tiers
        and any((cycle_tiers.get(sp) or {}).get('tier') == 'ovulation_heat' for sp in speakers)
    )
    hidden_speaker = bool(
        isinstance(hidden_tiers, dict)
        and hidden_tiers
        and any((hidden_tiers.get(sp) or {}).get('tier') in ('keepsake_confront', 'masturbation_guilt', 'inter_heroine_rival', 'public_mask_tremble', 'resentful_cold', 'resentful_tremble', 'coy_dissonance') for sp in speakers)
    )
    return bool(eff_tier == 'drama' or intimate_active or tension_high or high_des_speaker or high_dep_speaker or acute_shame_speaker or high_org_speaker or wet_speaker or creampie_speaker or body_dev_speaker or stamina_speaker or control_speaker or vigilance_speaker or item_speaker or cycle_speaker or hidden_speaker or detect_high_tension_messages(messages))


def _tier_directive_card(tier: str, tts_model: str) -> str:
    m = str(tts_model or '').strip().lower()
    if tier == 'drama' or m == 'drama-3':
        return (
            '目标引擎：Fish Audio Drama 3（35B 旗舰导演模型）。\n'
            '1. 导演词 `[...]` 可用精炼短英文或具体发声中文（每标 ≤16 字），写出真实气息落点与反差（如 `[dry, amused]`、`[压低嗓音，尾音微哑]`），忌空洞抽象词与长篇散文。\n'
            '2. 仅在长句（≥22字）真正发生情绪拐弯处插入 1 处中段换挡；短句单标一口气说完，禁句句 `[pause]`。\n'
            '3. 可按需用配对 XML 精准包裹 2～10 字局部词句（每句至多 1～2 处）：`<whisper>`/`<soft>`/`<emphasis>`/`<stress>`/`<slow>`/`<fast>`/`<forceful>`。\n'
            '4. 严控字节成本：整体标签精炼克制，禁止无意义堆叠。'
        )
    if m in SCOPED_XML_MODELS:
        return (
            '目标引擎：Fish Audio S3 Pro（高响应生产模型，原生支持配对 XML）。\n'
            '1. 导演词 `[...]` 优先使用精炼短英文（2～4 词，如 `[warm, playful]`、`[hushed, tense]`），准确、干脆、省 UTF-8 字节。\n'
            '2. 按需至多两处主情绪/转折标签即可，仅在关键耳语/重音/轻落尾处使用 1 处配对 XML（`<whisper>`/`<soft>`/`<emphasis>`/`<slow>`/`<fast>`/`<forceful>`）。\n'
            '3. 禁止长句堆砌多个冲突标签，确保低延迟自然流畅。'
        )
    return (
        '目标引擎：Fish Audio S2.1 Pro（兼容生产模型，不支持 XML 标签）。\n'
        '1. 严禁输出任何 `<...>` XML 标签！全部使用精炼短英文 `[...]` 控制词（如 `[whispering]`、`[soft gentle voice]`、`[voice trembling]`、`[break]`）。\n'
        '2. 按需至多两处精准标签，忌中英文混杂长句。'
    )


def strip_voice_markup_to_spoken(text: str) -> str:
    """Strip `[...]` cues, XML tags, phoneme spans, and `｛surface｜subtext｝` annotations down to pure spoken surface text."""
    s = str(text or '')
    s = _SUBTEXT_SURFACE_RE.sub(r'\1', s)
    s = _PHONEME_SPAN_RE.sub('', s)
    s = _PHONEME_TOKEN_RE.sub('', s)
    s = _BRACKET_TAG_RE.sub('', s)
    s = _ANY_XML_TAG_RE.sub('', s)
    return re.sub(r'\s+', ' ', s).strip()


def _spoken_core_signature(text: str) -> str:
    return ''.join(_SPOKEN_CORE_RE.findall(strip_voice_markup_to_spoken(text)))


def _sanitize_xml_tags(text: str, *, allow_xml: bool) -> str:
    if not text or '<' not in text:
        return text
    if not allow_xml:
        return _ANY_XML_TAG_RE.sub('', text)

    def _keep_valid(match: re.Match) -> str:
        slash = match.group(1) or ''
        name = (match.group(2) or '').lower()
        if name in VALID_XML_TAG_NAMES:
            return f'<{slash}{name}>'
        return ''

    cleaned = _ANY_XML_TAG_RE.sub(_keep_valid, text)
    # Remove unbalanced valid XML tags so Fish never sees a dangling <whisper> or </whisper>
    stack: list[tuple[str, int, int]] = []
    drop_spans: list[tuple[int, int]] = []
    for m in _ANY_XML_TAG_RE.finditer(cleaned):
        slash = m.group(1) or ''
        name = (m.group(2) or '').lower()
        if not slash:
            stack.append((name, m.start(), m.end()))
        else:
            found_idx = -1
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == name:
                    found_idx = i
                    break
            if found_idx == -1:
                drop_spans.append((m.start(), m.end()))
            else:
                # Any unclosed inner tags above found_idx are dropped
                for orphan in stack[found_idx + 1:]:
                    drop_spans.append((orphan[1], orphan[2]))
                del stack[found_idx:]
    for orphan in stack:
        drop_spans.append((orphan[1], orphan[2]))
    if not drop_spans:
        return cleaned
    drop_spans.sort(reverse=True)
    out = cleaned
    for start, end in drop_spans:
        out = out[:start] + out[end:]
    return out


def build_voice_director_prompt(
    messages: list[dict],
    *,
    tier: str,
    tts_model: str,
    intimate_level: int = 0,
    target_indices: list[int] | None = None,
    recent_tags: list[str] | tuple[str, ...] = (),
    custom_rules: dict | None = None,
    desire_tiers: dict[str, dict] | None = None,
    depravity_tiers: dict[str, dict] | None = None,
    shame_tiers: dict[str, dict] | None = None,
    orgasm_tiers: dict[str, dict] | None = None,
    wetness_tiers: dict[str, dict] | None = None,
    creampie_tiers: dict[str, dict] | None = None,
    body_dev_tiers: dict[str, dict] | None = None,
    stamina_tiers: dict[str, dict] | None = None,
    control_tiers: dict[str, dict] | None = None,
    vigilance_tiers: dict[str, dict] | None = None,
    item_tiers: dict[str, dict] | None = None,
    cycle_tiers: dict[str, dict] | None = None,
    hidden_tiers: dict[str, dict] | None = None,
) -> tuple[str, str]:
    """Build compact (system_prompt, user_json_str) for the Stage 1.5 Voice Director."""
    eff_tier = normalize_tier(tier, default='free')
    targets: list[int] = []
    if target_indices is not None:
        wanted = set(int(i) for i in target_indices)
        for idx, m in enumerate(messages):
            if idx in wanted and isinstance(m, dict) and m.get('kind') == 'dialogue' and m.get('speaker') in VOICED_HEROINES:
                targets.append(idx)
    else:
        for idx, m in enumerate(messages):
            if isinstance(m, dict) and m.get('kind') == 'dialogue' and m.get('speaker') in VOICED_HEROINES:
                targets.append(idx)

    # Include compact context window: targets + up to 2 adjacent lines before and 1 after each target
    keep_indices: set[int] = set()
    for t in targets:
        for j in range(max(0, t - 2), min(len(messages), t + 2)):
            keep_indices.add(j)

    present_heroines = []
    for t in targets:
        sp = str(messages[t].get('speaker') or '')
        if sp and sp not in present_heroines:
            present_heroines.append(sp)

    spine_lines = [f'- {h}：{HEROINE_VOICE_SPINES[h]}' for h in present_heroines if h in HEROINE_VOICE_SPINES]
    intimate_note = ''
    if intimate_level:
        intimate_note = '以原句意图和实际体力安排呼吸。停下或疲惫时尊重原意，不擅加情绪和声音。'

    repeat_note = ''
    if recent_tags:
        repeat_note = '近期高频复读标签（本轮请换新表达）：' + '、'.join(f'[{t}]' for t in recent_tags[:3]) + '。'

    system_prompt = (
        '你是深渊天平专属「配音导演（Voice Director）」。你不写剧情、不改台词，只负责为指定女主台词编排最贴合当前语境与目标 Fish 引擎的声演标签。\n\n'
        + _tier_directive_card(eff_tier, tts_model)
        + '\n\n【最高铁律】\n'
        '1. **台词原文零篡改**：去除 `[...]` 与 XML 标签后，你的 `voice_script` 必须与原句去标后的纯开口台词**100% 逐字一致**，严禁增删改哪怕一个字！若原句含 `｛表层｜潜台词｝`，只保留左侧表层台词，并将潜台词转化为短导演词（绝不把潜台词文字放进方括号）。\n'
        '2. **精准克制**：每条方括号标签 ≤40 字符，禁止把旁白/动作/内心戏全文塞进括号；严禁输出带属性的 XML 或未知标签。\n'
        '3. **输出格式**：严格输出单个合法裸 JSON 对象（严禁代码围栏、解释或多余键）：\n'
        '{"scripts":[{"idx":整数索引,"voice_script":"打磨后的该句完整声演文本"}]}'
    )
    if spine_lines:
        system_prompt += '\n\n【在场女主声线脊梁】\n' + '\n'.join(spine_lines)

    cr_user_tail = ''
    if isinstance(custom_rules, dict) and custom_rules.get('settlement_custom_rules_enabled') and custom_rules.get('settlement_custom_rules_aux_enabled'):
        cr_body = str(custom_rules.get('settlement_custom_rules_text') or '').replace('\r\n', '\n').replace('\r', '\n').strip()
        if cr_body:
            cr_pos = str(custom_rules.get('settlement_custom_rules_position') or 'append').strip().lower()
            if cr_pos == 'user_tail':
                cr_user_tail = (
                    '【玩家自定义副模型规则（消息末尾补充；已开启同步作用于 Stage 1.5 语音导演精修；严禁违背上述台词零篡改、字节上限与裸 JSON 铁律）】\n'
                    + cr_body
                )
            else:
                cr_block = (
                    '【玩家自定义副模型规则（已开启同步作用于 Stage 1.5 语音导演精修；严禁违背上述台词零篡改、字节上限与裸 JSON 铁律）】\n'
                    + cr_body
                    + '\n【自定义副模型规则结束】'
                )
                system_prompt = (
                    f'{cr_block}\n\n{system_prompt}'
                    if cr_pos == 'prepend'
                    else f'{system_prompt}\n\n{cr_block}'
                )

    scene_window = []
    for idx in sorted(keep_indices):
        m = messages[idx]
        if not isinstance(m, dict):
            continue
        kind = str(m.get('kind') or '')
        speaker = str(m.get('speaker') or '')
        raw_text = str(m.get('text') or '').strip()
        item: dict = {
            'idx': idx,
            'kind': kind,
            'speaker': speaker,
            'text': raw_text[:480] if idx not in targets else raw_text,
        }
        if idx in targets:
            item['polish_target'] = True
            item['plain_spoken'] = strip_voice_markup_to_spoken(raw_text)
        scene_window.append(item)

    user_obj: dict = {
        'tier': eff_tier,
        'tts_model': str(tts_model or ''),
        'intimate_level': int(intimate_level),
        'target_indices': targets,
        'scene_window': scene_window,
    }
    if intimate_note:
        user_obj['intimate_note'] = intimate_note
    # Priority-ordered arbitration & contradiction pruning (at most 4 coherent cues per heroine; static system_prompt stays +0)
    _desire_hi = {
        h: v for h, v in (desire_tiers or {}).items()
        if isinstance(v, dict) and str(v.get('tier') or '') != 'mild'
    } if isinstance(desire_tiers, dict) else {}
    _desire_mild = {
        h: v for h, v in (desire_tiers or {}).items()
        if isinstance(v, dict) and str(v.get('tier') or '') == 'mild'
    } if (isinstance(desire_tiers, dict) and int(intimate_level) < 1) else {}
    _track_specs = [
        ('stamina_cues', stamina_tiers),
        ('orgasm_cues', orgasm_tiers),
        ('vigilance_cues', vigilance_tiers),
        ('item_wardrobe_cues', item_tiers),
        ('hidden_state_cues', hidden_tiers),
        ('creampie_cues', creampie_tiers),
        ('wetness_cues', wetness_tiers),
        ('shame_cues', shame_tiers),
        ('body_dev_cues', body_dev_tiers),
        ('control_cues', control_tiers),
        ('desire_cues', _desire_hi),
        ('depravity_cues', depravity_tiers),
        ('cycle_cues', cycle_tiers),
        ('desire_cues', _desire_mild),
    ]
    _per_hero_count: dict[str, int] = {h: 0 for h in present_heroines}
    for _key, _tiers in _track_specs:
        if not isinstance(_tiers, dict) or not _tiers:
            continue
        _bucket: dict[str, str] = {}
        for h in present_heroines:
            if _per_hero_count[h] >= 4:
                continue
            _slot = _tiers.get(h)
            if not isinstance(_slot, dict) or not _slot.get('cue'):
                continue
            _t_name = str(_slot.get('tier') or '')
            # Suppress direct tone contradictions & duplicate slot crowding on the same speaker
            _vig_t = str(((vigilance_tiers or {}).get(h) or {}).get('tier') or '') if isinstance(vigilance_tiers, dict) else ''
            _cp_t = str(((creampie_tiers or {}).get(h) or {}).get('tier') or '') if isinstance(creampie_tiers, dict) else ''
            _hid_t = str(((hidden_tiers or {}).get(h) or {}).get('tier') or '') if isinstance(hidden_tiers, dict) else ''
            _item_t = str(((item_tiers or {}).get(h) or {}).get('tier') or '') if isinstance(item_tiers, dict) else ''
            if _key == 'stamina_cues' and _t_name == 'languor_breath' and _item_t == 'remote_vibe_covert':
                continue
            if _key == 'cycle_cues' and _t_name == 'warm_rest_soft' and _vig_t in ('exposed_cornered', 'covert_hush'):
                continue
            if _key == 'depravity_cues' and _cp_t == 'fluid_public':
                continue
            if _key == 'item_wardrobe_cues' and _t_name == 'tipsy_soft' and _hid_t == 'resentful_cold':
                continue
            if _key == 'hidden_state_cues' and _t_name == 'adrenaline_flush' and _vig_t == 'checkin_double_mask':
                continue
            if _key == 'wetness_cues' and (
                _hid_t == 'resentful_cold'
                or _vig_t == 'exposed_cornered'
                or (_t_name == 'wet_covert' and _cp_t == 'fluid_public')
            ):
                continue
            if _key == 'desire_cues' and _t_name in ('mild', 'warm') and (
                _hid_t == 'resentful_cold' or _vig_t in ('exposed_cornered', 'covert_hush')
            ):
                continue
            _bucket[h] = str(_slot.get('cue') or '')
            _per_hero_count[h] += 1
        if _bucket:
            user_obj.setdefault(_key, {}).update(_bucket)
    if repeat_note:
        user_obj['avoid_repeat'] = repeat_note

    user_text = json.dumps(user_obj, ensure_ascii=False, separators=(',', ':'))
    if cr_user_tail:
        user_text = f'{user_text}\n\n{cr_user_tail}'
    return system_prompt, user_text


def _extract_json_object(raw_text: str) -> dict:
    s = str(raw_text or '').strip()
    if not s:
        raise ValueError('语音导演返回为空')
    m = _FENCE_RE.search(s)
    if m:
        s = m.group(1).strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    start = s.find('{')
    end = s.rfind('}')
    if start != -1 and end > start:
        obj = json.loads(s[start:end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError('语音导演输出不是合法 JSON 对象')


def validate_and_apply_voice_scripts(
    messages: list[dict],
    raw_output: str | dict,
    *,
    tier: str,
    tts_model: str,
    target_indices: list[int] | None = None,
) -> dict:
    """Validate Voice Director output against zero-tamper & UTF-8 byte bloat locks, returning patched messages."""
    eff_tier = normalize_tier(tier, default='free')
    allow_xml = str(tts_model or '').strip().lower() in SCOPED_XML_MODELS
    allowed_targets = (
        {int(i) for i in target_indices}
        if target_indices is not None
        else {
            idx for idx, m in enumerate(messages)
            if isinstance(m, dict) and m.get('kind') == 'dialogue' and m.get('speaker') in VOICED_HEROINES
        }
    )

    if isinstance(raw_output, dict):
        parsed = raw_output
    else:
        parsed = _extract_json_object(raw_output)

    scripts_list = parsed.get('scripts')
    if not isinstance(scripts_list, list):
        raise ValueError('语音导演 JSON 缺少 scripts 数组')

    accepted: dict[int, str] = {}
    rejected: dict[int, str] = {}
    bytes_before_total = 0
    bytes_after_total = 0

    for entry in scripts_list:
        if not isinstance(entry, dict):
            continue
        idx = entry.get('idx')
        if type(idx) is not int or idx < 0 or idx >= len(messages):
            continue
        if idx not in allowed_targets:
            rejected[idx] = 'non_target_index'
            continue
        msg = messages[idx]
        if not isinstance(msg, dict) or msg.get('kind') != 'dialogue' or msg.get('speaker') not in VOICED_HEROINES:
            rejected[idx] = 'not_heroine_dialogue'
            continue
        raw_vs = entry.get('voice_script')
        if not isinstance(raw_vs, str) or not raw_vs.strip():
            rejected[idx] = 'empty_voice_script'
            continue

        orig_text = str(msg.get('text') or '').strip()
        orig_plain = strip_voice_markup_to_spoken(orig_text)
        orig_core = _spoken_core_signature(orig_text)
        if not orig_core:
            rejected[idx] = 'empty_original_spoken'
            continue

        # Normalize whitespace/newlines and strip illegal/unbalanced XML & raw subtext
        cand = re.sub(r'[\r\n]+', ' ', raw_vs).strip()
        cand = _SUBTEXT_SURFACE_RE.sub(r'\1', cand)
        cand = _sanitize_xml_tags(cand, allow_xml=allow_xml)
        cand = re.sub(r'\s{2,}', ' ', cand).strip()

        # Check unmatched brackets
        if cand.count('[') != cand.count(']'):
            rejected[idx] = 'unbalanced_brackets'
            continue

        # Guardrail 1: Zero-tamper spoken text lock
        cand_core = _spoken_core_signature(cand)
        if cand_core != orig_core:
            rejected[idx] = 'spoken_text_tampered'
            continue

        # Guardrail 2: Per-tag length & tag density lock
        tags = _BRACKET_TAG_RE.findall(cand)
        if any((not t.strip()) or len(t.strip()) > 48 or '[' in t or ']' in t for t in tags):
            rejected[idx] = 'tag_too_long_or_malformed'
            continue
        max_tags = max(3, len(orig_core) // 16 + 2)
        if len(tags) > max_tags:
            rejected[idx] = f'too_many_tags({len(tags)}>{max_tags})'
            continue

        # Guardrail 3: UTF-8 byte bloat lock (protects Fish UTF-8 billing)
        plain_bytes = len(orig_plain.encode('utf-8'))
        cand_bytes = len(cand.encode('utf-8'))
        ratio = 1.55 if str(tts_model or '').strip().lower() == 'drama-3' else 1.45
        margin = 80 if str(tts_model or '').strip().lower() == 'drama-3' else 64
        max_bytes = int(plain_bytes * ratio) + margin
        if cand_bytes > max_bytes:
            rejected[idx] = f'utf8_byte_bloat({cand_bytes}>{max_bytes})'
            continue

        accepted[idx] = cand
        bytes_before_total += len(orig_text.encode('utf-8'))
        bytes_after_total += cand_bytes

    patched = copy.deepcopy(messages)
    for idx, script in accepted.items():
        m = patched[idx]
        m['voice_script'] = script
        vmap = dict(m.get('voice_scripts') or {}) if isinstance(m.get('voice_scripts'), dict) else {}
        vmap[eff_tier] = script
        m['voice_scripts'] = vmap
        m['voice_director_polished'] = True

    return {
        'tier': eff_tier,
        'accepted': accepted,
        'rejected': rejected,
        'patched_messages': patched,
        'stats': {
            'targets': len(allowed_targets),
            'accepted': len(accepted),
            'rejected': len(rejected),
            'bytes_before': bytes_before_total,
            'bytes_after': bytes_after_total,
        },
    }

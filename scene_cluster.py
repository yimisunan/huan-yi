#!/usr/bin/env python3
"""Scene-Cluster Settlement buffer for high-frequency theater beats.

Keeps 1..6 consecutive in-scene short beats durably persisted on disk
(.round-runtime/story/pending-cluster.json) without invoking Stage 2 per beat.
Seals the whole cluster in a single Stage 2 + RoundStore 2PC WAL transaction on
scene transitions, hard operations, deterministic shop/claim/upgrade actions,
manual seal, full-volume limit (6 beats), or idle timeout.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import time

CLUSTER_REL_PATH = '.round-runtime/story/pending-cluster.json'
CLUSTER_VERSION = 1
DEFAULT_SOFT_LIMIT = 6
WARM_GLOW_THRESHOLD = 4
SHADOW_MINUTES_PER_BEAT = 3

HARD_OPERATIONS = frozenset({
    'move_player',
    'transfer_item',
    'use_item',
    'deploy_item',
    'retrieve_item',
    'inspect_deployed',
    'keepsake_action',
    'batch_item_actions',
    'equip_wardrobe',
    'use_recovery_item',
})


def cluster_path(root: Path | str) -> Path:
    return Path(root) / CLUSTER_REL_PATH


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.{time.time_ns()}.tmp')
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    with open(tmp, 'wb') as fh:
        fh.write(raw)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def empty_cluster(
    save_epoch: str = '',
    base_revision: str = '',
    location: str = '',
    cast: list[str] | None = None,
) -> dict:
    return {
        'version': CLUSTER_VERSION,
        'save_epoch': str(save_epoch or ''),
        'base_revision': str(base_revision or ''),
        'location': str(location or ''),
        'cast': list(cast or []),
        'beats': [],
        'provisional_stamina_used': 0,
        'provisional_vigor_used': 0,
        'provisional_leverage_used': 0,
        'provisional_points_used': 0,
        'provisional_focus_used': False,
        'provisional_trial_spec_used': False,
        'soft_limit': DEFAULT_SOFT_LIMIT,
        'updated_at': time.time(),
    }


def load_cluster(root: Path | str, save_epoch: str | None = None) -> dict:
    """Load persisted pending cluster; auto-invalidate if save_epoch mismatches."""
    p = cluster_path(root)
    if not p.is_file():
        return empty_cluster(save_epoch=save_epoch or '')
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
    except Exception:
        return empty_cluster(save_epoch=save_epoch or '')
    if not isinstance(data, dict) or data.get('version') != CLUSTER_VERSION:
        return empty_cluster(save_epoch=save_epoch or '')
    if save_epoch is not None and str(data.get('save_epoch') or '') != str(save_epoch):
        clear_cluster(root)
        return empty_cluster(save_epoch=save_epoch)
    beats = data.get('beats')
    if not isinstance(beats, list):
        beats = []
    data['beats'] = [b for b in beats if isinstance(b, dict) and b.get('id')]
    data['provisional_stamina_used'] = max(0, int(data.get('provisional_stamina_used') or 0))
    data['provisional_vigor_used'] = max(0, int(data.get('provisional_vigor_used') or 0))
    data['provisional_leverage_used'] = max(0, int(data.get('provisional_leverage_used') or 0))
    data['provisional_points_used'] = max(0, int(data.get('provisional_points_used') or 0))
    data['provisional_focus_used'] = bool(data.get('provisional_focus_used'))
    data['provisional_trial_spec_used'] = bool(data.get('provisional_trial_spec_used'))
    data['soft_limit'] = max(2, min(12, int(data.get('soft_limit') or DEFAULT_SOFT_LIMIT)))
    return data


def save_cluster(root: Path | str, data: dict) -> dict:
    out = dict(data)
    out['version'] = CLUSTER_VERSION
    out['updated_at'] = time.time()
    beats = out.get('beats') if isinstance(out.get('beats'), list) else []
    out['provisional_stamina_used'] = sum(max(0, int(b.get('provisional_cost') or 0)) for b in beats)
    out['provisional_vigor_used'] = sum(max(0, int(b.get('provisional_vigor') or 0)) for b in beats)
    out['provisional_leverage_used'] = sum(
        max(0, int(((b.get('wager_stakes') or {}).get('biz_leverage_cost')) or 0))
        for b in beats
    )
    out['provisional_points_used'] = sum(
        max(0, int(((b.get('wager_stakes') or {}).get('points_cost')) or 0))
        for b in beats
    )
    out['provisional_focus_used'] = any(
        bool(((b.get('wager_stakes') or {}).get('consume_focus_wager')))
        for b in beats
    )
    out['provisional_trial_spec_used'] = any(
        bool(((b.get('wager_stakes') or {}).get('consume_trial_spec')))
        for b in beats
    )
    _atomic_write_json(cluster_path(root), out)
    return out


def clear_cluster(root: Path | str) -> None:
    try:
        cluster_path(root).unlink(missing_ok=True)
    except Exception:
        pass


def has_pending_beats(root: Path | str, save_epoch: str | None = None) -> bool:
    cl = load_cluster(root, save_epoch=save_epoch)
    return bool(cl.get('beats'))


def is_hard_operation(operation: dict | None) -> bool:
    if not isinstance(operation, dict):
        return False
    code = str(operation.get('code') or '').strip()
    return code in HARD_OPERATIONS


def glow_state_for_count(count: int, soft_limit: int = DEFAULT_SOFT_LIMIT) -> str:
    if count <= 0:
        return 'idle'
    if count >= soft_limit:
        return 'full'
    if count >= WARM_GLOW_THRESHOLD:
        return 'warm'
    return 'quiet'


_WEEKDAYS = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')


def compute_shadow_clock(base_clock: dict | None, beat_count: int, weekday: str = '') -> dict | None:
    """Compute a non-authoritative optimistic clock offset during unsealed cluster beats."""
    if not isinstance(base_clock, dict) or beat_count <= 0:
        return None
    try:
        base_day = max(1, int(base_clock.get('day') or 1))
        hh_s, mm_s = str(base_clock.get('time') or '12:00').split(':', 1)
        tot = int(hh_s) * 60 + int(mm_s) + max(0, int(beat_count)) * SHADOW_MINUTES_PER_BEAT
        day_delta = tot // (24 * 60)
        day = base_day + day_delta
        tot %= (24 * 60)
        out = {
            'day': day,
            'time': f'{tot // 60:02d}:{tot % 60:02d}',
            'estimated': True,
            'offset_minutes': max(0, int(beat_count)) * SHADOW_MINUTES_PER_BEAT,
        }
        wd = str(weekday or '').strip()
        if wd in _WEEKDAYS:
            out['weekday'] = _WEEKDAYS[(_WEEKDAYS.index(wd) + day_delta) % 7]
        elif wd:
            out['weekday'] = wd
        return out
    except Exception:
        return None


_SHADOW_EDGE_HOLD_RE = re.compile(
    r'寸止|临界点|临界边缘|摇摇欲坠|悬在.{0,8}(?:临界|边缘|高潮|顶峰)|悬停|吊着.{0,8}(?:呼吸|高潮|快感|临界|她)|故意放慢半拍|放慢半拍吊着|不肯轻易给个痛快|差最后.{0,4}(?:一步|一寸)|没真泄|未泄|还没泄'
)
_SHADOW_EDGE_NEG_RE = re.compile(
    r'不再(?:悬停|吊着|放慢|憋着|忍着)|别(?:悬停|吊着|放慢|忍住)|不要(?:悬停|吊着|放慢|忍住)|不用忍|放行|冲破临界|不再控制'
)


def _extract_panel_int(panels, name: str, key: str, default: int = 0) -> int:
    if isinstance(panels, dict):
        row = panels.get(name)
        if isinstance(row, dict) and row.get(key) is not None:
            try:
                return int(row.get(key))
            except (TypeError, ValueError):
                return default
    elif isinstance(panels, list):
        for line in panels:
            if isinstance(line, str) and line.lstrip().startswith(f'[{name}]'):
                m = re.search(rf'{re.escape(key)}\s*[:：]?\s*(-?\d+)', line)
                if m:
                    return int(m.group(1))
    return default


def compute_shadow_physiology(base_state: dict | None, cluster: dict | None) -> dict | None:
    """Compute non-authoritative live physiology preview across unsealed cluster beats.

    Purely derived in memory from save_state + pending-cluster beats (zero disk write,
    zero mutation of base_state; authoritative Stage 2 + RoundStore WAL always supersedes on seal).
    """
    if not isinstance(base_state, dict) or not isinstance(cluster, dict):
        return None
    beats = cluster.get('beats') if isinstance(cluster.get('beats'), list) else []
    if not beats:
        return None
    try:
        import save_store
        import injection_core as ic
        import story_compiler as sc
    except Exception:
        return None

    heroines = list(save_store.HEROINES)
    panels = base_state.get('panels')
    intl = base_state.get('intimate') if isinstance(base_state.get('intimate'), dict) else {}
    if isinstance(cluster.get('cast'), list):
        raw_cast = list(cluster['cast'])
    elif isinstance(base_state.get('cast'), list):
        raw_cast = list(base_state['cast'])
    else:
        loc_sh = str(cluster.get('location') or (((base_state.get('presence') or {}).get('徐志北') or {}).get('location') or ''))
        pres_sh = base_state.get('presence') if isinstance(base_state.get('presence'), dict) else {}
        raw_cast = [
            h for h in heroines
            if isinstance(pres_sh.get(h), dict) and str(pres_sh[h].get('location') or '') == loc_sh
        ]
    room_cast_sh = save_store.room_actors(intl, raw_cast) if raw_cast else []
    cast_heroines = [h for h in heroines if h in room_cast_sh]

    wet_src = intl.get('wetness') if isinstance(intl.get('wetness'), dict) else {}
    ac_src = intl.get('acute_shame') if isinstance(intl.get('acute_shame'), dict) else {}
    sorg_src = intl.get('session_orgasms') if isinstance(intl.get('session_orgasms'), dict) else {}
    ag_src = intl.get('afterglow_window') if isinstance(intl.get('afterglow_window'), dict) else {}
    wet = {h: max(0, min(100, _safe_int(wet_src.get(h), 0))) for h in heroines}
    org = {h: max(0, min(100, _extract_panel_int(panels, h, '高潮', 0))) for h in heroines}
    des = {h: max(0, min(100, _extract_panel_int(panels, h, '欲望', 0))) for h in heroines}
    dep = {h: max(0, min(100, _extract_panel_int(panels, h, '堕落', 0))) for h in heroines}
    ac = {h: max(0, min(100, _safe_int(ac_src.get(h), 0))) for h in heroines}
    priv_sh = str(intl.get('privacy') or 'open_public')
    s_org = {h: max(0, _safe_int(sorg_src.get(h), 0)) for h in heroines}
    ag = {
        h: max(0, _safe_int((ag_src.get(h) or {}).get('turns'), 0))
        if isinstance(ag_src.get(h), dict) else 0
        for h in heroines
    }
    ag_grace = {
        h: bool((ag_src.get(h) or {}).get('fluid_relief_grace'))
        if isinstance(ag_src.get(h), dict) else False
        for h in heroines
    }
    held = {h for h in (intl.get('climax_held_targets') or ()) if h in heroines}
    scene_active = bool(intl.get('scene_active'))
    hp = intl.get('host_phys') if isinstance(intl.get('host_phys'), dict) else {}
    h_clx = max(0, min(100, _safe_int(hp.get('climax'), 0)))
    h_des = max(0, min(100, _safe_int(hp.get('desire'), 0)))
    h_ref = max(0, min(2, _safe_int(hp.get('refractory'), 0)))
    h_edge = max(0, min(20, _safe_int(hp.get('edging_streak'), 0)))
    h_sess_rel = max(0, _safe_int(hp.get('session_releases'), 0))
    has_vp_sh = 'vitality_pacing' in set(((base_state.get('mechanics') or {}).get('host_skills') or ()))

    for beat in beats:
        if not isinstance(beat, dict):
            continue
        inp = str(beat.get('input') or '')
        msgs = beat.get('messages') if isinstance(beat.get('messages'), list) else []
        pb_meta = beat.get('playback') if isinstance(beat.get('playback'), dict) else None
        unrevealed_partial = bool(pb_meta is not None and pb_meta.get('completed') is False and pb_meta.get('revealed') is not None)
        if unrevealed_partial:
            rev_n = max(0, int(pb_meta.get('revealed') or 0))
            msgs = msgs[:rev_n]
        prose = '\n'.join(
            str(m.get('text') or '')
            for m in msgs
            if isinstance(m, dict) and m.get('kind') in ('narration', 'action')
        )
        if not prose and not unrevealed_partial and isinstance(beat.get('foreground_text'), str):
            prose = '\n'.join(
                ln for ln in beat['foreground_text'].splitlines()
                if ln.lstrip().startswith(('[N]', '[A:'))
            )
        facts = ic._prose_facts(prose, cast_heroines) if (prose and cast_heroines) else []
        prose_stopped = any(r.get('kind') == 'stop' and r.get('boundary') for r in facts)
        if sc.contact_stopped(inp) or prose_stopped:
            scene_active = False
            held.clear()
            h_edge = 0
            h_sess_rel = 0
            h_clx = max(0, h_clx - 40)
            h_ref = max(0, h_ref - 1)
            for h in cast_heroines:
                org[h] = max(0, org[h] - 15)
                wet[h] = max(0, wet[h] - 15)
                des[h] = max(0, des[h] - 10)
                ac[h] = max(0, ac[h] - 15)
            continue

        acts_map = ic.infer_body_acts_from_prose(prose, {}, facts=facts) if (prose and cast_heroines) else {}
        is_slow = bool(ic.slow_beat(inp) or ic.slow_beat(prose))
        inp_release_edge = bool(_SHADOW_EDGE_NEG_RE.search(inp))
        edge_intent_all = False
        if not inp_release_edge:
            edge_intent_all = bool(
                _SHADOW_EDGE_HOLD_RE.search(inp)
                or (_SHADOW_EDGE_HOLD_RE.search(prose) and not _SHADOW_EDGE_NEG_RE.search(prose))
            )
        named_edge_targets = {h for h in cast_heroines if h in inp} if (edge_intent_all and len(cast_heroines) > 1) else set()
        male_stim = ic.detect_male_direct_stim(prose, facts=facts) if (prose and cast_heroines) else {}

        onstage_max_wet = 0
        for h in cast_heroines:
            h_acts = list(acts_map.get(h) or ())
            has_core = 'core' in h_acts
            has_peak = any(r.get('kind') == 'peak' and r.get('occurred') and r.get('heroine') == h for r in facts)
            has_intimate_touch = any(
                r.get('kind') == 'touch' and r.get('occurred') and r.get('eligible', True)
                and (int(r.get('rank') or 0) >= 2 or r.get('zone') in ('oral', 'chest', 'core'))
                and r.get('heroine') == h
                for r in facts
            )
            non_hand_acts = [z for z in h_acts if z != 'hand']
            if non_hand_acts or has_peak or has_intimate_touch:
                scene_active = True

            edge_for_h = bool(edge_intent_all and (not named_edge_targets or h in named_edge_targets))
            if non_hand_acts or has_peak or (h_acts and (scene_active or has_intimate_touch)):
                pre_wet = wet[h]
                prof_mult = float((ic.HEROINE_PHYS_PROFILE.get(h) or {}).get('wetness_gain_mult') or 1.0)
                w_add = (18 if has_core else 8) + (max(3, int((des[h] - 20) * 0.20)) if des[h] >= 25 else 0)
                if has_peak:
                    w_add += 20
                wet[h] = min(100, wet[h] + int(round(w_add * prof_mult)))
                des_cap_sh = max(des[h], 100 if has_peak else (90 if wet[h] >= 75 else 80))
                des[h] = min(des_cap_sh, des[h] + (10 if has_core else 6))
                if priv_sh != 'locked_private' or has_peak or has_core:
                    ac[h] = min(100, ac[h] + (18 if priv_sh != 'locked_private' else 10))

                if ag[h] > 0 and org[h] == 0 and s_org[h] >= 1:
                    org[h] = 35 if s_org[h] >= 2 else 25
                raw_o = 22 if has_core else (12 if h_acts else 0)
                if raw_o > 0:
                    w_bon = 0.12 if wet[h] >= 85 else (0.06 if wet[h] >= 60 else 0.0)
                    dry_pen = -0.12 if (has_core and pre_wet < 25) else 0.0
                    mult = max(0.50, min(1.45, 0.72 + 0.35 * (des[h] / 100.0) + 0.25 * (dep[h] / 100.0) + w_bon + dry_pen))
                    delta_o = int(round(raw_o * mult))
                    if is_slow and not has_peak:
                        delta_o //= 2
                    next_o = org[h] + delta_o
                else:
                    next_o = org[h]

                if has_peak:
                    was_held = h in held
                    org[h] = 0
                    des[h] = min(des[h], 35)
                    s_org[h] += 1
                    ag[h] = 2
                    ag_grace[h] = True
                    held.discard(h)
                    if was_held:
                        wet[h] = min(100, wet[h] + 15)
                elif edge_for_h:
                    if next_o >= 95 or h in held:
                        org[h] = 99
                        held.add(h)
                    else:
                        org[h] = min(99, next_o)
                elif next_o >= 100:
                    # 正文未写实泄时与正式结算对齐：默认悬停 99% 临界而非越权影子绝顶
                    org[h] = 99
                    held.add(h)
                else:
                    org[h] = min(99, next_o)
                    if ag[h] > 0:
                        ag[h] = max(0, ag[h] - 1)
                        if ag[h] == 0:
                            ag_grace[h] = False
            else:
                if has_intimate_touch:
                    des[h] = min(100, des[h] + 5)
                    if priv_sh != 'locked_private':
                        ac[h] = min(100, ac[h] + 12)
                else:
                    ac[h] = max(0, ac[h] - (15 if not scene_active else 10))
                if ag[h] > 0:
                    ag[h] = max(0, ag[h] - 1)
                    if ag[h] == 0:
                        ag_grace[h] = False
                if not scene_active:
                    wet[h] = max(0, wet[h] - 10)
                    org[h] = max(0, org[h] - 10)
                    if not has_intimate_touch:
                        des[h] = max(0, des[h] - 3)
            if has_core and wet[h] > onstage_max_wet:
                onstage_max_wet = wet[h]

        host_released = any(ic.release_fact(r) for r in facts)
        if host_released:
            h_clx = 0
            h_des = 20 if scene_active else 10
            raw_ref_sh = 2 if (scene_active and h_sess_rel >= 1) else 1
            h_ref = 1 if has_vp_sh else raw_ref_sh
            h_sess_rel = (h_sess_rel + 1) if scene_active else 0
            h_edge = 0
        else:
            if not scene_active:
                h_sess_rel = 0
            hc_add = 0
            if male_stim.get('core'):
                hc_add = 14 + (3 if onstage_max_wet >= 80 else (1 if onstage_max_wet >= 50 else 0))
            elif male_stim.get('service'):
                hc_add = 10
            if hc_add > 0:
                if h_ref > 0:
                    hc_add = max(1, hc_add // 2)
                if is_slow:
                    hc_add //= 2
                h_clx = min(100, h_clx + hc_add)
                h_des = min(100, h_des + 8)
            elif scene_active and any(acts_map.get(h) for h in cast_heroines):
                h_des = min(100, h_des + 5)
            if h_ref > 0:
                h_ref = max(0, h_ref - 1)
            if scene_active and h_clx >= 80:
                h_edge = min(20, h_edge + 1)
            else:
                h_edge = 0

    return {
        'estimated': True,
        'beat_count': len(beats),
        'scene_active': bool(scene_active),
        'wetness': wet,
        'orgasm': org,
        'desire': des,
        'acute_shame': ac,
        'climax_held_targets': [h for h in heroines if h in held],
        'session_orgasms': s_org,
        'afterglow_turns': ag,
        'afterglow_satiated': ag_grace,
        'host_climax': h_clx,
        'host_desire': h_des,
        'host_refractory': h_ref,
        'host_edging_streak': h_edge,
        'host_session_releases': h_sess_rel,
    }


def _safe_int(val, default=None):
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def apply_shadow_physiology_to_state(state: dict, shadow: dict | None) -> dict:
    """Return an ephemeral shallow/deep copy of state overlaid with shadow physiology (never mutates input)."""
    if not isinstance(state, dict) or not isinstance(shadow, dict) or not shadow.get('estimated'):
        return state
    out = dict(state)
    intl = copy.deepcopy(state.get('intimate') if isinstance(state.get('intimate'), dict) else {})
    if isinstance(shadow.get('wetness'), dict):
        base_wet = intl.get('wetness') if isinstance(intl.get('wetness'), dict) else {}
        merged_wet = dict(base_wet)
        for k, v in shadow['wetness'].items():
            iv = _safe_int(v)
            if iv is not None:
                merged_wet[k] = max(0, min(100, iv))
        intl['wetness'] = merged_wet
    if isinstance(shadow.get('acute_shame'), dict):
        base_ac = intl.get('acute_shame') if isinstance(intl.get('acute_shame'), dict) else {}
        merged_ac = dict(base_ac)
        for k, v in shadow['acute_shame'].items():
            iv = _safe_int(v)
            if iv is not None:
                merged_ac[k] = max(0, min(100, iv))
        intl['acute_shame'] = merged_ac
    if isinstance(shadow.get('session_orgasms'), dict):
        base_so = intl.get('session_orgasms') if isinstance(intl.get('session_orgasms'), dict) else {}
        merged_so = dict(base_so)
        for k, v in shadow['session_orgasms'].items():
            iv = _safe_int(v)
            if iv is not None:
                merged_so[k] = max(0, iv)
        intl['session_orgasms'] = merged_so
    if isinstance(shadow.get('climax_held_targets'), list):
        intl['climax_held_targets'] = list(shadow['climax_held_targets'])
    if isinstance(shadow.get('afterglow_turns'), dict):
        ag_map = dict(intl.get('afterglow_window')) if isinstance(intl.get('afterglow_window'), dict) else {}
        for h, t_val in shadow['afterglow_turns'].items():
            iv_t = _safe_int(t_val)
            if iv_t is None:
                continue
            prev_slot = dict(ag_map.get(h)) if isinstance(ag_map.get(h), dict) else {
                'turns': 0, 'orgasm_count': 0, 'fluid_relief_grace': False, 'aftercare_extended': False,
            }
            prev_slot['turns'] = max(0, iv_t)
            if prev_slot['turns'] > 0:
                so_val = _safe_int((shadow.get('session_orgasms') or {}).get(h), 1)
                prev_slot['orgasm_count'] = max(1, so_val if so_val is not None else 1)
                if isinstance(shadow.get('afterglow_satiated'), dict) and h in shadow['afterglow_satiated']:
                    prev_slot['fluid_relief_grace'] = bool(shadow['afterglow_satiated'][h])
            else:
                prev_slot['fluid_relief_grace'] = False
            ag_map[h] = prev_slot
        intl['afterglow_window'] = ag_map
    if 'scene_active' in shadow:
        intl['scene_active'] = bool(shadow['scene_active'])
    hp = dict(intl.get('host_phys')) if isinstance(intl.get('host_phys'), dict) else {}
    iv_hc = _safe_int(shadow.get('host_climax'))
    if iv_hc is not None:
        hp['climax'] = max(0, min(100, iv_hc))
    iv_hd = _safe_int(shadow.get('host_desire'))
    if iv_hd is not None:
        hp['desire'] = max(0, min(100, iv_hd))
    iv_hr = _safe_int(shadow.get('host_refractory'))
    if iv_hr is not None:
        hp['refractory'] = max(0, min(2, iv_hr))
    iv_he = _safe_int(shadow.get('host_edging_streak'))
    if iv_he is not None:
        hp['edging_streak'] = max(0, min(20, iv_he))
    iv_hsr = _safe_int(shadow.get('host_session_releases'))
    if iv_hsr is not None:
        hp['session_releases'] = max(0, iv_hsr)
    intl['host_phys'] = hp
    out['intimate'] = intl

    sh_org = {k: max(0, min(100, iv)) for k, v in (shadow.get('orgasm') or {}).items() if (iv := _safe_int(v)) is not None} if isinstance(shadow.get('orgasm'), dict) else {}
    sh_des = {k: max(0, min(100, iv)) for k, v in (shadow.get('desire') or {}).items() if (iv := _safe_int(v)) is not None} if isinstance(shadow.get('desire'), dict) else {}
    panels = state.get('panels')
    if (sh_org or sh_des) and isinstance(panels, dict):
        p_copy = copy.deepcopy(panels)
        for h, ov in sh_org.items():
            if isinstance(p_copy.get(h), dict):
                p_copy[h]['高潮'] = ov
        for h, dv in sh_des.items():
            if isinstance(p_copy.get(h), dict):
                p_copy[h]['欲望'] = dv
        out['panels'] = p_copy
    elif (sh_org or sh_des) and isinstance(panels, list):
        p_lines = []
        for line in panels:
            if isinstance(line, str):
                replaced = line
                for h in set(sh_org) | set(sh_des):
                    if replaced.lstrip().startswith(f'[{h}]'):
                        if h in sh_org:
                            replaced = re.sub(r'(高潮\s*)\d+(%?)', rf'\g<1>{sh_org[h]}\g<2>', replaced, count=1)
                        if h in sh_des:
                            replaced = re.sub(r'(欲望\s*)\d+', rf'\g<1>{sh_des[h]}', replaced, count=1)
                        break
                p_lines.append(replaced)
            else:
                p_lines.append(line)
        out['panels'] = p_lines
    return out


def cluster_summary(cluster: dict, *, base_clock: dict | None = None, weekday: str = '', base_state: dict | None = None) -> dict:
    beats = cluster.get('beats') if isinstance(cluster.get('beats'), list) else []
    cnt = len(beats)
    soft_limit = int(cluster.get('soft_limit') or DEFAULT_SOFT_LIMIT)
    shadow_ck = compute_shadow_clock(base_clock, cnt, weekday=weekday) if (cnt > 0 and base_clock) else None
    shadow_phys = compute_shadow_physiology(base_state, cluster) if (cnt > 0 and isinstance(base_state, dict)) else None
    out = {
        'active': cnt > 0,
        'count': cnt,
        'soft_limit': soft_limit,
        'provisional_stamina_used': max(0, int(cluster.get('provisional_stamina_used') or 0)),
        'provisional_vigor_used': max(0, int(cluster.get('provisional_vigor_used') or 0)),
        'provisional_leverage_used': max(0, int(cluster.get('provisional_leverage_used') or 0)),
        'glow_state': glow_state_for_count(cnt, soft_limit),
        'location': str(cluster.get('location') or ''),
        'cast': list(cluster.get('cast') or []),
        'updated_at': float(cluster.get('updated_at') or 0.0),
        'beat_ids': [str(b.get('id') or '') for b in beats],
        'shadow_minutes': cnt * SHADOW_MINUTES_PER_BEAT,
    }
    if shadow_ck:
        out['shadow_clock'] = shadow_ck
    if shadow_phys:
        out['shadow_physiology'] = shadow_phys
    return out


def can_append_beat(
    cluster: dict,
    *,
    real_stamina: int,
    next_cost: int,
    has_hard_op: bool = False,
    location: str = '',
) -> dict:
    beats = cluster.get('beats') if isinstance(cluster.get('beats'), list) else []
    soft_limit = int(cluster.get('soft_limit') or DEFAULT_SOFT_LIMIT)
    used = max(0, int(cluster.get('provisional_stamina_used') or 0))
    if has_hard_op:
        return {'allow': False, 'reason': 'must_seal_first', 'detail': '涉及转场或道具操作，需先落印结算本场交锋'}
    if len(beats) >= soft_limit:
        return {'allow': False, 'reason': 'cluster_full', 'detail': f'本场已满 {soft_limit} 拍，请先落印结算再启新局'}
    if location and cluster.get('location') and beats and str(cluster['location']) != str(location):
        return {'allow': False, 'reason': 'must_seal_first', 'detail': '场景已变化，需先落印结算前一场'}
    available = max(0, int(real_stamina) - used)
    if available < max(0, int(next_cost)):
        return {
            'allow': False,
            'reason': 'insufficient_stamina',
            'available': available,
            'needed': int(next_cost),
            'detail': f'当前剩余可用体力 {available}（已暂记 {used}），不足以支付本拍 {next_cost} 体力',
        }
    return {'allow': True, 'available': available, 'used': used}


def append_beat(
    root: Path | str,
    *,
    save_epoch: str,
    base_revision: str,
    location: str,
    cast: list[str],
    last_committed_sequence: int,
    request_id: str,
    player_input: str,
    selection: dict,
    provisional_cost: int,
    provisional_vigor: int,
    foreground_text: str,
    messages: list[dict],
    decision: dict,
    base_audit: dict | None = None,
    voice_scripts: dict | None = None,
    interrupted: bool = False,
    wager_verdict: dict | None = None,
    wager_stakes: dict | None = None,
    operation: dict | None = None,
    director_roll: dict | None = None,
    delivered_echo_ids: list[str] | None = None,
    consumed_phone_meta: dict | None = None,
) -> tuple[dict, dict]:
    """Append one Stage-1-only beat to the durable cluster buffer (idempotent by request_id)."""
    cl = load_cluster(root, save_epoch=save_epoch)
    req_str = str(request_id or '').strip()
    if req_str:
        existing_beat = next((b for b in (cl.get('beats') or []) if str(b.get('request_id') or '') == req_str), None)
        if existing_beat is not None:
            return cl, existing_beat
    if not cl['beats']:
        cl = empty_cluster(
            save_epoch=save_epoch,
            base_revision=base_revision,
            location=location,
            cast=cast,
        )
    idx = len(cl['beats']) + 1
    epoch_prefix = re.sub(r'[^a-zA-Z0-9]', '', str(save_epoch or 'legacy'))[:8] or 'legacy'
    beat_id = f'cbeat-{epoch_prefix}-{last_committed_sequence + idx:04d}-{int(time.time() * 1000) % 100000:05d}'
    total_msgs = len(messages)
    beat = {
        'id': beat_id,
        'sequence': int(last_committed_sequence) + idx,
        'request_id': req_str,
        'input': str(player_input or ''),
        'selection': copy.deepcopy(selection) if isinstance(selection, dict) else {},
        **({'operation': copy.deepcopy(operation)} if isinstance(operation, dict) else {}),
        'provisional_cost': max(0, int(provisional_cost or 0)),
        'provisional_vigor': max(0, int(provisional_vigor or 0)),
        'foreground_text': str(foreground_text or ''),
        'messages': copy.deepcopy(messages),
        'decision': copy.deepcopy(decision) if isinstance(decision, dict) else {'prompt': '接下来怎么做？', 'options': []},
        'base_audit': copy.deepcopy(base_audit) if isinstance(base_audit, dict) else None,
        'voice_scripts': copy.deepcopy(voice_scripts) if isinstance(voice_scripts, dict) else None,
        'interrupted': bool(interrupted),
        'wager_verdict': copy.deepcopy(wager_verdict) if isinstance(wager_verdict, dict) else None,
        'wager_stakes': copy.deepcopy(wager_stakes) if isinstance(wager_stakes, dict) else None,
        **({'director_roll': copy.deepcopy(director_roll)} if isinstance(director_roll, dict) else {}),
        **({'delivered_echo_ids': [str(x).strip() for x in delivered_echo_ids if str(x).strip()]} if delivered_echo_ids else {}),
        **({'consumed_phone_meta': copy.deepcopy(consumed_phone_meta)} if isinstance(consumed_phone_meta, dict) else {}),
        'revealed': 1 if total_msgs > 0 else 0,
        'completed': total_msgs == 0,
        'cluster_buffered': True,
        'created_at': time.time(),
    }
    cl['beats'].append(beat)
    cl['location'] = str(location or cl.get('location') or '')
    cl['cast'] = list(cast or cl.get('cast') or [])
    cl = save_cluster(root, cl)
    return cl, beat


def latest_beat(cluster: dict) -> dict | None:
    beats = cluster.get('beats') if isinstance(cluster.get('beats'), list) else []
    return beats[-1] if beats else None


def find_beat(cluster: dict, beat_id: str) -> dict | None:
    for b in cluster.get('beats') or []:
        if str(b.get('id') or '') == str(beat_id or ''):
            return b
    return None


def update_beat_playback(
    root: Path | str,
    save_epoch: str,
    beat_id: str,
    revealed: int,
    completed: bool,
    *,
    allow_catchup: bool = False,
) -> tuple[dict, dict, dict]:
    """Update playback revealed/completed cursor for the latest buffered beat."""
    cl = load_cluster(root, save_epoch=save_epoch)
    beat = latest_beat(cl)
    if not beat or str(beat.get('id')) != str(beat_id):
        raise ValueError('缓冲演播段落已更新，旧进度无效')
    total = len(beat.get('messages') or [])
    cur_rev = max(0, min(total, int(beat.get('revealed') or 0)))
    cur_done = bool(beat.get('completed'))
    req_rev = int(revealed)
    req_done = bool(completed)
    if req_rev < cur_rev or req_rev > total:
        raise ValueError('演播进度不能倒退或越界')
    if not allow_catchup and req_rev > cur_rev + 1:
        # Allow skipping trailing NPC thoughts packed together
        msgs = beat.get('messages') or []
        step = cur_rev
        if step < total:
            step += 1
        while step < total and isinstance(msgs[step], dict) and msgs[step].get('kind') == 'thought' and msgs[step].get('speaker') != '徐志北':
            step += 1
        if req_rev > step:
            raise ValueError('演播进度步进过大')
    if req_done and req_rev < total:
        raise ValueError('未读完本拍正文前不可标记完成')
    beat['revealed'] = req_rev
    beat['completed'] = cur_done or req_done
    cl = save_cluster(root, cl)
    progress = {
        'segment_id': beat['id'],
        'revealed': beat['revealed'],
        'total': total,
        'completed': beat['completed'],
        'cluster_buffered': True,
    }
    return cl, beat, progress


def pop_last_beat(root: Path | str, save_epoch: str) -> tuple[dict, dict | None]:
    """O(1) rollback of the most recent unsealed cluster beat."""
    cl = load_cluster(root, save_epoch=save_epoch)
    if not cl['beats']:
        return cl, None
    popped = cl['beats'].pop()
    if cl['beats']:
        cl = save_cluster(root, cl)
    else:
        clear_cluster(root)
        cl = empty_cluster(save_epoch=save_epoch)
    return cl, popped


def truncate_beat_messages(
    root: Path | str,
    save_epoch: str,
    beat_id: str,
    cut_after_index: int,
) -> tuple[dict, dict]:
    """Zero-cost mid-scene truncation for an unsealed cluster beat."""
    cl = load_cluster(root, save_epoch=save_epoch)
    beat = latest_beat(cl)
    if not beat or str(beat.get('id')) != str(beat_id):
        raise ValueError('未找到可截断的缓冲段落')
    msgs = beat.get('messages') or []
    if not (0 <= cut_after_index < len(msgs)):
        raise ValueError('打断位置越界')
    kept = msgs[:cut_after_index + 1]
    beat['messages'] = kept
    beat['revealed'] = len(kept)
    beat['completed'] = True
    beat['interrupted'] = True
    beat['foreground_text'] = rebuild_foreground_script(kept, beat.get('decision'))
    cl = save_cluster(root, cl)
    return cl, beat


def rebuild_foreground_script(messages: list[dict], decision: dict | None = None) -> str:
    """Reconstruct canonical [N]/[A:]/[D:]/[T:] + ---DECISION--- script from messages."""
    lines: list[str] = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        kind = str(m.get('kind') or 'narration')
        spk = str(m.get('speaker') or '').strip()
        txt = str(m.get('text') or '').strip()
        if not txt:
            continue
        if kind == 'narration':
            lines.append(f'[N] {txt}')
        elif kind == 'action':
            lines.append(f'[A:{spk or "徐志北"}] {txt}')
        elif kind == 'dialogue':
            lines.append(f'[D:{spk or "徐志北"}] {txt}')
        elif kind == 'thought':
            lines.append(f'[T:{spk or "徐志北"}] {txt}')
    if isinstance(decision, dict) and decision.get('options'):
        lines.append('---DECISION---')
        lines.append(f'PROMPT: {str(decision.get("prompt") or "接下来怎么做？").strip()}')
        for opt in decision.get('options') or []:
            if isinstance(opt, dict) and opt.get('id') and opt.get('text'):
                lines.append(f'{opt["id"]}: {str(opt["text"]).strip()}')
    return '\n'.join(lines)


def build_pending_transcript_for_zone2(cluster: dict, max_chars: int = 4800) -> list[dict]:
    """Build chronological transcript of unsealed beats with newest-first budget preservation.

    Always preserves the most recent beats verbatim so a fresh session never suffers amnesia
    about what just happened; older beats that exceed budget are compressed into 1-line summaries.
    """
    import story_compiler as sc
    beats = cluster.get('beats') if isinstance(cluster.get('beats'), list) else []
    if not beats:
        return []
    full_entries: list[dict] = []
    for i, b in enumerate(beats, 1):
        lines = []
        for m in b.get('messages') or []:
            if not isinstance(m, dict):
                continue
            k = m.get('kind')
            if k == 'thought' and m.get('speaker') != '徐志北':
                continue
            spk = m.get('speaker') or ''
            txt = sc.strip_dialogue_subtext(str(m.get('text') or '')).strip()
            if not txt:
                continue
            prefix = '[N]' if k == 'narration' else f'[{k[0].upper()}:{spk}]'
            lines.append(f'{prefix} {txt}')
        full_entries.append({
            'beat': i,
            'player_input': str(b.get('input') or '')[:240],
            'interrupted': bool(b.get('interrupted')),
            'lines': lines,
        })

    budget = max(600, int(max_chars))
    kept_rev: list[dict] = []
    for rev_idx, entry in enumerate(reversed(full_entries)):
        est = len(json.dumps(entry, ensure_ascii=False))
        if rev_idx == 0 or est <= budget:
            kept_rev.append(entry)
            budget = max(0, budget - est)
        else:
            lines = entry.get('lines') or []
            if lines:
                head = lines[0][:90]
                tail = lines[-1][:90] if len(lines) > 1 else ''
                summary = f'{head} … {tail}' if tail else head
            else:
                summary = ''
            compact = {
                'beat': entry['beat'],
                'player_input': entry['player_input'][:120],
                'interrupted': entry['interrupted'],
                'summary': summary,
                'compacted': True,
            }
            c_est = len(json.dumps(compact, ensure_ascii=False))
            if c_est <= budget:
                kept_rev.append(compact)
                budget -= c_est
    kept_rev.reverse()
    return kept_rev


def collect_cluster_director_meta(cluster: dict | None) -> dict:
    """Aggregate real triggered director rolls & delivered milestone echoes across unsealed cluster beats."""
    beats = (cluster.get('beats') if isinstance(cluster, dict) else None) or []
    rolls: list[dict] = []
    event_ids: list[str] = []
    channels: list[str] = []
    motifs: list[str] = []
    delivered_echo_ids: list[str] = []
    heroine_beat_fired = False
    for b in beats:
        if not isinstance(b, dict):
            continue
        dr = b.get('director_roll')
        if isinstance(dr, dict) and dr.get('triggered'):
            rolls.append(copy.deepcopy(dr))
            eid = str(dr.get('event_id') or '').strip()
            if eid and eid not in event_ids:
                event_ids.append(eid)
            ch = str(dr.get('channel_hint') or dr.get('channel') or '').strip()
            if ch and ch not in channels:
                channels.append(ch)
            mt = str(dr.get('motif') or '').strip()
            if mt and mt not in motifs:
                motifs.append(mt)
            if dr.get('category') in ('erotic_accident', 'sensual_hook') or dr.get('sub_mode') == 'heroine_spark':
                heroine_beat_fired = True
        for ech_id in (b.get('delivered_echo_ids') or ()):
            s_id = str(ech_id or '').strip()
            if s_id and s_id not in delivered_echo_ids:
                delivered_echo_ids.append(s_id)
    return {
        'beat_count': len(beats),
        'director_rolls': rolls,
        'event_ids': event_ids,
        'channels': channels,
        'motifs': motifs,
        'heroine_beat_fired': heroine_beat_fired,
        'delivered_echo_ids': delivered_echo_ids,
    }


def build_batch_stage2_bundle(cluster: dict) -> dict:
    """Merge 1..N unsealed cluster beats into one coherent Stage 2 settlement bundle."""
    beats = cluster.get('beats') if isinstance(cluster.get('beats'), list) else []
    if not beats:
        raise ValueError('当前没有待落印结算的缓冲拍')
    merged_messages: list[dict] = []
    merged_inputs: list[str] = []
    voice_scripts_by_idx: dict[int, str] = {}
    vs_tier = ''
    vs_model = ''
    last_decision: dict = {'prompt': '接下来怎么做？', 'options': []}
    last_audit: dict | None = None
    total_gen_ms = 0
    total_provisional_cost = 0
    total_provisional_vigor = 0
    highest_cat = 'A'
    cat_rank = {'A': 1, 'B': 2, 'C': 3, 'CUSTOM': 2}
    wager_verdicts: list[dict] = []
    wager_stakes_list: list[dict] = []
    beat_operations: list[dict] = []
    beat_msg_counts: list[int] = []

    for idx, b in enumerate(beats, 1):
        offset = len(merged_messages)
        b_msgs = [copy.deepcopy(m) for m in (b.get('messages') or []) if isinstance(m, dict)]
        merged_messages.extend(b_msgs)
        beat_msg_counts.append(len(b_msgs))
        inp = str(b.get('input') or '').strip()
        if inp:
            merged_inputs.append(f'第{idx}拍：{inp}')
        if isinstance(b.get('operation'), dict) and b['operation']:
            beat_operations.append({'beat': idx, **copy.deepcopy(b['operation'])})
        if isinstance(b.get('decision'), dict) and b['decision'].get('options'):
            last_decision = copy.deepcopy(b['decision'])
        if isinstance(b.get('base_audit'), dict):
            last_audit = copy.deepcopy(b['base_audit'])
        total_provisional_cost += max(0, int(b.get('provisional_cost') or 0))
        total_provisional_vigor += max(0, int(b.get('provisional_vigor') or 0))
        sel_cat = str((b.get('selection') or {}).get('option_id') or 'A').upper()
        if sel_cat in cat_rank and cat_rank[sel_cat] > cat_rank.get(highest_cat, 1):
            highest_cat = sel_cat
        if isinstance(b.get('voice_scripts'), dict):
            bvs = b['voice_scripts']
            if isinstance(bvs.get('tier'), str) and bvs['tier'].strip():
                vs_tier = bvs['tier'].strip()
            if isinstance(bvs.get('tts_model'), str) and bvs['tts_model'].strip():
                vs_model = bvs['tts_model'].strip()
            for sc_row in bvs.get('scripts') or []:
                if isinstance(sc_row, dict) and isinstance(sc_row.get('idx'), int) and 0 <= sc_row['idx'] < len(b_msgs):
                    sc_val = str(sc_row.get('voice_script') or '').strip()
                    if sc_val:
                        voice_scripts_by_idx[offset + sc_row['idx']] = sc_val
        for local_i, bm in enumerate(b_msgs):
            if not isinstance(bm, dict):
                continue
            bm_vs = str(bm.get('voice_script') or '').strip()
            bm_vmap = bm.get('voice_scripts') if isinstance(bm.get('voice_scripts'), dict) else {}
            if bm_vmap:
                for tk in ('drama', 'pro', 'free'):
                    cand_s = str(bm_vmap.get(tk) or '').strip()
                    if cand_s:
                        if not vs_tier:
                            vs_tier = tk
                        if not bm_vs:
                            bm_vs = cand_s
                        break
            if bm_vs and (bm.get('voice_director_polished') is True or bool(bm_vmap)):
                voice_scripts_by_idx[offset + local_i] = bm_vs
        if isinstance(b.get('wager_verdict'), dict):
            wager_verdicts.append(copy.deepcopy(b['wager_verdict']))
        if isinstance(b.get('wager_stakes'), dict):
            wager_stakes_list.append(copy.deepcopy(b['wager_stakes']))

    merged_script = rebuild_foreground_script(merged_messages, last_decision)
    combined_input = '；'.join(merged_inputs) if merged_inputs else '完成本场交锋落印结算'
    if len(combined_input) > 1800:
        combined_input = combined_input[:1790] + '…'

    valid_audit = (
        isinstance(last_audit, dict)
        and last_audit.get('api') in ('Tools.Chat.sendMessageStreaming', 'agy_local_worker')
        and isinstance(last_audit.get('outcome'), dict)
        and last_audit['outcome'].get('type') == 'committed'
        and last_audit['outcome'].get('status') == 'completed'
        and isinstance(last_audit['outcome'].get('assistant'), dict)
        and isinstance(last_audit['outcome']['assistant'].get('messageTimestamp'), int)
        and last_audit.get('snapshot_message_timestamp') == last_audit['outcome']['assistant']['messageTimestamp']
        and isinstance(last_audit['outcome'].get('userMessageTimestamp'), int)
        and last_audit['outcome']['userMessageTimestamp'] > 0
    )
    if not valid_audit:
        ts_ms = int(time.time() * 1000)
        user_ts_ms = max(1, ts_ms - 10)
        min_outcome = {
            'type': 'committed',
            'status': 'completed',
            'userMessageTimestamp': user_ts_ms,
            'assistant': {'messageTimestamp': ts_ms},
        }
        last_audit = {
            'api': 'agy_local_worker',
            'outcome': min_outcome,
            'snapshot_message_timestamp': ts_ms,
            'tools': [],
            'read_passes': [{
                'outcome': copy.deepcopy(min_outcome),
                'snapshot_message_timestamp': ts_ms,
                'tool_start': 0,
                'tool_count': 0,
            }],
        }

    est_minutes = sum(1 if b.get('interrupted') else SHADOW_MINUTES_PER_BEAT for b in beats)
    checkpoint = {
        'foreground_text': merged_script,
        'foreground_messages': merged_messages,
        'generation_ms': total_gen_ms,
        'base_audit': last_audit,
        'cluster_batch': {
            'beat_count': len(beats),
            'beat_msg_counts': beat_msg_counts,
            'beat_ids': [str(b.get('id') or '') for b in beats if b.get('id')],
            'request_ids': [str(b.get('request_id') or '') for b in beats if b.get('request_id')],
            'total_provisional_cost': total_provisional_cost,
            'total_provisional_vigor': total_provisional_vigor,
            'highest_category': highest_cat,
            'interrupted_count': sum(1 for b in beats if b.get('interrupted')),
            'estimated_minutes': est_minutes,
            'beat_summaries': [s[:90] for s in merged_inputs[:8]],
            **({'beat_operations': beat_operations[:8]} if beat_operations else {}),
            'settlement_note': (
                f'本批合并结算 {len(beats)} 拍同场连续交锋（参考耗时上限约 {est_minutes} 分钟，打断拍按 1 分钟折算），'
                f'请按全部 {len(beats)} 拍正文动作的真实时间跨度综合汇总完整事件与记忆。'
            ),
        },
    }
    if voice_scripts_by_idx:
        checkpoint['voice_scripts'] = {
            **({'tier': vs_tier} if vs_tier else {}),
            **({'tts_model': vs_model} if vs_model else {}),
            'scripts': [
                {'idx': k, 'voice_script': v}
                for k, v in sorted(voice_scripts_by_idx.items())
            ],
        }

    dir_meta = collect_cluster_director_meta(cluster)
    return {
        'beat_count': len(beats),
        'combined_input': combined_input,
        'highest_category': highest_cat,
        'total_provisional_cost': total_provisional_cost,
        'total_provisional_vigor': total_provisional_vigor,
        'merged_messages': merged_messages,
        'decision': last_decision,
        'checkpoint': checkpoint,
        'wager_verdicts': wager_verdicts,
        'wager_stakes_list': wager_stakes_list,
        'director_rolls': dir_meta['director_rolls'],
        'delivered_echo_ids': dir_meta['delivered_echo_ids'],
    }


def public_beat_segment(beat: dict, *, is_current: bool = False) -> dict:
    """Project a buffered cluster beat to the exact public segment format expected by frontend."""
    all_messages = beat.get('messages') or []
    completed = bool(beat.get('completed'))
    in_progress = bool(is_current and not completed)
    out = {
        'id': beat['id'],
        'sequence': int(beat.get('sequence') or 0),
        'input': str(beat.get('input') or ''),
        'selection': copy.deepcopy(beat.get('selection') or {}),
        'cluster_buffered': True,
        'interrupted': bool(beat.get('interrupted')),
        'provisional_cost': max(0, int(beat.get('provisional_cost') or 0)),
        'handoff': '',
    }
    if in_progress:
        revealed = max(0, min(len(all_messages), int(beat.get('revealed') or 0)))
        trailing_npc = 0
        while revealed + trailing_npc < len(all_messages):
            nxt = all_messages[revealed + trailing_npc]
            if isinstance(nxt, dict) and nxt.get('kind') == 'thought' and nxt.get('speaker') != '徐志北':
                trailing_npc += 1
            else:
                break
        out['messages'] = all_messages[:revealed]
        out['trailing_npc_thought_count'] = trailing_npc
    else:
        out['messages'] = copy.deepcopy(all_messages)
        out['decision'] = copy.deepcopy(beat.get('decision') or {})
    return out

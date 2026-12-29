#!/usr/bin/env python3
"""Deterministic Roll-Before-Narrate Scale Wager engine (M4).

Only activates on 4 high-tension conflict categories:
1. bold_push      - C-tier / explicit transgression / high-pressure push
2. defense_breach - Pushing against intact psychological defense (passive < 4) or high shame (>= 65)
3. vigilance_evade - Evading surveillance under high vigilance (>= 55) or thin-wall risk
4. high_stakes_play - Playing business intel, keepsake confrontation, or 99% climax edge

Produces server-validated, single-use, tamper-proof wager tickets that resolve BEFORE
Stage 1 narration and inject a deterministic Fail-Forward verdict into Zone 2.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import secrets
import time

import save_store

WAGER_TICKETS_REL = '.round-runtime/story/wager-tickets.json'
TICKET_TTL_SECONDS = 300.0
MAX_TICKETS = 24

_BOLD_PUSH_RE = re.compile(
    r'(?:强势|压迫|逼近|逼问|按住|掐住|强吻|推倒|越界|撕开|逼她|逼迫|试探底线|露骨)',
    re.I,
)
_VIGILANCE_EVADE_RE = re.compile(
    r'(?:敷衍|瞒过去|打掩护|编借口|扯谎|撒谎|藏起来|压低声音|隔墙|别出声|查岗|糊弄)',
    re.I,
)
_INTEL_PLAY_RE = re.compile(r'(?:亮牌|摊牌|拿出证据|抛出情报|商业筹码|INTEL-\d+)', re.I)

OUTCOME_META = {
    'crit_success': {
        'label': '天平倾覆 · 大胜破防',
        'tone': 'jade',
        'directive': '【前置天平裁决：大胜破防】本次高风险博弈已确定性大胜。对手防线或局势出现明显松动、惊愕失守或破绽大开，须在正文中写出清晰可感的突破成果与对方难以掩饰的动摇。',
    },
    'success': {
        'label': '天平落定 · 稳妥达成',
        'tone': 'gold',
        'directive': '【前置天平裁决：稳妥达成】本次高风险博弈已确定性达成预期效果。按玩家行动方向顺畅推进，对方承接压力并产生对应位移。',
    },
    'partial_cost': {
        'label': '天平微震 · 险胜留痕',
        'tone': 'amber',
        'directive': '【前置天平裁决：险胜留痕】本次博弈险胜达成核心目的，但必须留下具体可见的代价或隐患（如对方短暂戒备升温、衣角/言辞破绽、或旁人起疑的细小痕迹），体现高压博弈真实重量。',
    },
    'rebound': {
        'label': '天平反噬 · 破局周旋',
        'tone': 'crimson',
        'directive': '【前置天平裁决：反噬生变（Fail-Forward）】本次强推被对方识破意图、格挡或借势反客为主。严禁枯燥冷场或直接结束场景，须立刻转为充满张力的临场反制、反问施压或危机周旋，让玩家下一拍见招拆招。',
    },
}


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.{time.time_ns()}.tmp')
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    with open(tmp, 'wb') as fh:
        fh.write(raw)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _load_tickets(root: Path | str) -> dict:
    p = Path(root) / WAGER_TICKETS_REL
    if not p.is_file():
        return {'version': 1, 'tickets': {}}
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
        if isinstance(data, dict) and isinstance(data.get('tickets'), dict):
            return data
    except Exception:
        pass
    return {'version': 1, 'tickets': {}}


def _save_tickets(root: Path | str, data: dict) -> None:
    now = time.time()
    tickets = data.get('tickets') or {}
    pruned = {
        k: v for k, v in tickets.items()
        if isinstance(v, dict) and now - float(v.get('created_at') or 0) <= TICKET_TTL_SECONDS
    }
    if len(pruned) > MAX_TICKETS:
        oldest = sorted(pruned.items(), key=lambda kv: float(kv[1].get('created_at') or 0))
        for k, _ in oldest[:len(pruned) - MAX_TICKETS]:
            pruned.pop(k, None)
    _atomic_write_json(Path(root) / WAGER_TICKETS_REL, {'version': 1, 'tickets': pruned})


def clear_tickets(root: Path | str) -> None:
    try:
        (Path(root) / WAGER_TICKETS_REL).unlink(missing_ok=True)
    except Exception:
        pass


def _int_stat(panel: dict | None, key: str, default: int = 0) -> int:
    if not isinstance(panel, dict):
        return default
    raw = panel.get(key, default)
    try:
        return int(raw)
    except (TypeError, ValueError):
        m = re.match(r'-?\d+', str(raw))
        return int(m.group(0)) if m else default


def _present_heroines(state: dict) -> list[str]:
    pres = state.get('presence') if isinstance(state.get('presence'), dict) else {}
    p_loc = str((pres.get('徐志北') or {}).get('location') or '').strip()
    if not p_loc:
        return []
    intl = state.get('intimate') if isinstance(state.get('intimate'), dict) else {}
    cast = [
        name for name in save_store.HEROINES
        if str((pres.get(name) or {}).get('location') or '').strip() == p_loc
    ]
    return [c for c in save_store.room_actors(intl, cast) if c in save_store.HEROINES]


def detect_wager_triggers(
    state: dict,
    *,
    action: str = '',
    selection: dict | None = None,
    operation: dict | None = None,
    daily_tactic: str = '',
) -> dict:
    """Determine if this action hits one of the 4 high-tension wager categories."""
    sel = selection if isinstance(selection, dict) else {}
    op = operation if isinstance(operation, dict) else {}
    opt_id = str(sel.get('option_id') or '').upper()
    text = str(action or '').strip()
    tactic = str(daily_tactic or '').strip().lower()

    if opt_id == 'BEGIN' or str(op.get('code') or '') == 'use_recovery_item':
        return {'triggered': False, 'reasons': [], 'primary': '', 'target': ''}

    heroines = _present_heroines(state)
    panels = state.get('panels') if isinstance(state.get('panels'), dict) else {}
    intl = state.get('intimate') if isinstance(state.get('intimate'), dict) else {}
    vig_targets = ((state.get('vigilance') or {}).get('目标') or {})
    intel = state.get('intel') if isinstance(state.get('intel'), dict) else {}
    climax_held = set(intl.get('climax_held_targets') or [])

    target = ''
    op_target = str(op.get('target') or op.get('heroine') or '').strip()
    if op_target in heroines:
        target = op_target
    if not target and text:
        _direct_aliases = {
            '沈知韫': ('沈知韫', '知韫', '母亲', '妈妈', '沈董', '董事长', '沈总', '妈'),
            '徐念薇': ('徐念薇', '念薇', '小薇', '二姐', '姐姐', '二小姐', '姐'),
            '苏婉青': ('苏婉青', '婉青', '嫂子', '嫂嫂', '大嫂', '少奶奶'),
        }
        best_pos = None
        for h in heroines:
            for al in _direct_aliases.get(h, (h,)):
                pos = text.find(al)
                if pos != -1 and (best_pos is None or pos < best_pos[0]):
                    best_pos = (pos, h)
        if best_pos is not None:
            target = best_pos[1]
    if not target and heroines:
        target = heroines[0]

    reasons: list[dict] = []

    # 1. high_stakes_play: intel play, keepsake confront, or 99% climax edge
    target_org_edge = bool(
        bool(intl.get('scene_active'))
        and any(_int_stat(panels.get(h), '高潮', 0) >= 99 for h in heroines)
    )
    if (
        str(op.get('code') or '') == 'keepsake_action' and str(op.get('action_type') or '') == 'confront'
    ) or (
        bool(intel.get('held')) and bool(_INTEL_PLAY_RE.search(text))
    ) or (
        bool(intl.get('scene_active')) and (bool(climax_held & set(heroines)) or target_org_edge)
    ):
        reasons.append({'kind': 'high_stakes_play', 'label': '关键亮牌 / 临界压线'})

    # 2. vigilance_evade: high vigilance >= 55 or thin_wall under active push
    max_vig = 0
    for who in (*heroines, '徐志北'):
        max_vig = max(max_vig, _int_stat(vig_targets.get(who), '警惕', 0))
    privacy = str(intl.get('privacy') or '')
    noise_now_w = _int_stat(intl, 'noise_risk', 0)
    if (max_vig >= 55 and (opt_id == 'C' or _VIGILANCE_EVADE_RE.search(text) or _BOLD_PUSH_RE.search(text))) or (
        privacy in ('thin_wall', 'under_cover') and (opt_id == 'C' or tactic == 'bold')
    ) or (
        privacy == 'semi_open' and (noise_now_w >= 30 or max_vig >= 30 or len(heroines) >= 2) and (opt_id == 'C' or tactic == 'bold')
    ):
        reasons.append({'kind': 'vigilance_evade', 'label': '高警戒 / 隔墙周旋'})

    # 3. bold_push: daily C tier / explicit bold tactic / strong transgression text
    if (opt_id == 'C' and not intl.get('scene_active')) or tactic == 'bold' or (
        opt_id == 'CUSTOM' and bool(_BOLD_PUSH_RE.search(text))
    ):
        reasons.append({'kind': 'bold_push', 'label': '强势越界试探'})

    # 4. defense_breach: pushing against intact defense (passive < 4 & shame >= 65)
    if target and reasons:
        tp = panels.get(target) or {}
        if _int_stat(tp, '被动', 0) < 4 and _int_stat(tp, '羞耻', 0) >= 65:
            reasons.append({'kind': 'defense_breach', 'label': f'{target}防线完好 · 高羞耻破冰'})

    if not reasons:
        return {'triggered': False, 'reasons': [], 'primary': '', 'target': target}

    return {
        'triggered': True,
        'reasons': reasons,
        'primary': reasons[0]['kind'],
        'primary_label': reasons[0]['label'],
        'target': target,
    }


def build_wager_preview(
    state: dict,
    *,
    action: str = '',
    selection: dict | None = None,
    operation: dict | None = None,
    daily_tactic: str = '',
    selected_stakes: list[str] | None = None,
    provisional_vigor_used: int | None = None,
    provisional_leverage_used: int | None = None,
    provisional_points_used: int | None = None,
    provisional_focus_used: bool | None = None,
    provisional_trial_spec_used: bool | None = None,
    root: Path | str | None = None,
    save_epoch: str | None = None,
) -> dict:
    """Compute base + staked probabilities and legal available stake chips from save_state."""
    trig = detect_wager_triggers(
        state,
        action=action,
        selection=selection,
        operation=operation,
        daily_tactic=daily_tactic,
    )
    if not trig['triggered']:
        return {'triggered': False, 'reasons': []}

    if (
        provisional_vigor_used is None
        or provisional_leverage_used is None
        or provisional_points_used is None
        or provisional_focus_used is None
        or provisional_trial_spec_used is None
    ) and root is not None:
        try:
            import scene_cluster as scluster
            cl = scluster.load_cluster(root, save_epoch=save_epoch)
            if provisional_vigor_used is None:
                provisional_vigor_used = int(cl.get('provisional_vigor_used') or 0)
            if provisional_leverage_used is None:
                provisional_leverage_used = int(cl.get('provisional_leverage_used') or 0)
            if provisional_points_used is None:
                provisional_points_used = int(cl.get('provisional_points_used') or 0)
            if provisional_focus_used is None:
                provisional_focus_used = bool(cl.get('provisional_focus_used'))
            if provisional_trial_spec_used is None:
                provisional_trial_spec_used = bool(cl.get('provisional_trial_spec_used'))
        except Exception:
            pass
    prov_vig = max(0, int(provisional_vigor_used or 0))
    prov_lev = max(0, int(provisional_leverage_used or 0))
    prov_pts = max(0, int(provisional_points_used or 0))
    prov_focus = bool(provisional_focus_used)
    prov_trial_spec = bool(provisional_trial_spec_used)

    panels = state.get('panels') if isinstance(state.get('panels'), dict) else {}
    host = panels.get('系统宿主') or {}
    target = trig.get('target') or ''
    tp = panels.get(target) or {} if target else {}
    intl = state.get('intimate') if isinstance(state.get('intimate'), dict) else {}
    intel = state.get('intel') if isinstance(state.get('intel'), dict) else {}
    vig_targets = ((state.get('vigilance') or {}).get('目标') or {})

    charm = _int_stat(host, '魅力', 70)
    biz = _int_stat(host, '商业嗅觉', 0)
    host_pts_w = max(0, _int_stat(host, '积分', 0) - prov_pts)
    mech_w = state.get('mechanics') if isinstance(state.get('mechanics'), dict) else {}
    temper_w = save_store.normalize_abyss_temper(mech_w.get('abyss_temper'))
    host_skills_w = set(mech_w.get('host_skills') or ())
    has_social_w = 'social_insight' in host_skills_w
    has_stealth_w = 'stealth_cover' in host_skills_w
    has_biz_m_w = bool({'biz_mastery', 'biz_leverage_plus'} & host_skills_w)
    has_vp_w = 'vitality_pacing' in host_skills_w
    spec_w = mech_w.get('specializations') if isinstance(mech_w.get('specializations'), dict) else {}
    equipped_spec_w = str(spec_w.get('equipped') or '').strip()
    trial_spec_w = str(spec_w.get('trial') or '').strip()
    active_spec_w = equipped_spec_w or trial_spec_w
    trial_blocked_by_cluster = bool((not equipped_spec_w) and trial_spec_w and prov_trial_spec)
    spec_ready_w = bool(active_spec_w and not spec_w.get('used') and not trial_blocked_by_cluster)
    present_actors_w = list(intl.get('present_actors') or ())
    vigor = max(0, _int_stat(intl.get('host_phys'), 'vigor', 100) - prov_vig)
    host_desire = max(0, min(100, _int_stat(intl.get('host_phys'), 'desire', 0)))
    affection = _int_stat(tp, '好感', 50)
    shame = _int_stat(tp, '羞耻', 70)
    depravity = _int_stat(tp, '堕落', 0)
    target_desire = max(0, min(100, _int_stat(tp, '欲望', 0)))
    target_orgasm = max(0, min(100, _int_stat(tp, '高潮', 0)))
    target_creampie = max(0, _int_stat(tp, '内射', 0))
    target_sta = _int_stat(tp, '体力', 100)
    endure_lv_w = int(save_store.compute_host_stamina_profile(state).get('endure_level', 0) or 0)
    target_wet = max(0, min(100, _int_stat(intl.get('wetness'), target, 0))) if target else 0
    climax_held_set = set(intl.get('climax_held_targets') or ())
    passive_lv = _int_stat(tp, '被动', 0)
    max_vig = max([_int_stat(vig_targets.get(w), '警惕', 0) for w in (target, '徐志北') if w] or [0])
    target_hormone = ''
    if target and not bool(tp.get('怀孕')):
        phys_w = (state.get('physiology') or {}).get(target) if isinstance(state.get('physiology'), dict) else None
        phys_masked_w = bool(
            isinstance(phys_w, dict)
            and 'cycle_phase' in phys_w
            and not str(phys_w.get('cycle_phase') or '').strip()
        )
        if not phys_masked_w:
            if isinstance(phys_w, dict) and phys_w.get('hormone_phase'):
                target_hormone = str(phys_w.get('hormone_phase') or '')
            else:
                try:
                    import injection_core as _ic_w
                    w_day = max(1, int((((state.get('runtime') or {}).get('clock') or {}).get('day')) or (((state.get('lifecycle') or {}).get('clock') or {}).get('day')) or 1))
                    target_hormone = str(_ic_w.determine_cycle_detail(target, w_day).get('hormone_phase') or '')
                except Exception:
                    target_hormone = ''

    # Determine base success score (0..100) cleanly from real stats
    score = 52
    score += max(-10, min(14, (charm - 70) // 2))
    privacy_w = str(intl.get('privacy') or 'open_public')
    eff_ctrl_w = 0
    ctrl_mod_w = 0
    if target:
        raw_ctrl_w = _int_stat(intl.get('control'), target, save_store.DEFAULT_HEROINE_CONTROL.get(target, -30))
        pub_pen_w = 18 if has_social_w else 25
        eff_ctrl_w = max(-100, raw_ctrl_w - pub_pen_w) if privacy_w in ('open_public', 'semi_open') else raw_ctrl_w
        ctrl_mod_w = max(-8, min(10, eff_ctrl_w // 10))
        score += ctrl_mod_w
        score += max(-12, min(14, (affection - 55) // 3))
        if depravity <= 48:
            score += depravity // 4
        else:
            score += 12 + min(6, (depravity - 48) // 8)
        if passive_lv < 4 and shame >= 65:
            score -= min(18, (shame - 55) // 2)
        if passive_lv >= 3:
            score += 8
        if trig['primary'] not in ('vigilance_evade', 'high_stakes_play'):
            if target_desire >= 80:
                score += 7
            elif target_desire >= 60:
                score += 4
            elif target_desire >= 35:
                score += 2
        if trig['primary'] != 'vigilance_evade' and bool(intl.get('scene_active')):
            if target_orgasm >= 80 or target in climax_held_set:
                score += 5
            if target_wet >= 75:
                score += 3
        if trig['primary'] != 'vigilance_evade' and (bool(intl.get('scene_active')) or trig['primary'] in ('bold_push', 'defense_breach')):
            if vigor >= 75 and (target_sta <= 55 or endure_lv_w >= 2):
                score += 4
            if target_creampie >= 6:
                score += 4
            _reason_kinds_w = {r.get('kind') for r in (trig.get('reasons') or ()) if isinstance(r, dict)}
            if target_hormone == '排卵高欲期':
                score += 3
                if target_creampie >= 3:
                    score += 2
            elif target_hormone == '黄体敏倦期' and ('defense_breach' in _reason_kinds_w or trig['primary'] == 'defense_breach'):
                score += 3
            bd_map_w = (intl.get('body_dev') or {}).get(target) if isinstance(intl.get('body_dev'), dict) else {}
            if isinstance(bd_map_w, dict) and bd_map_w:
                sig_zone_w = {'沈知韫': 'foot', '苏婉青': 'chest', '徐念薇': 'hand'}.get(target, '')
                sig_val_w = int(bd_map_w.get(sig_zone_w, 0) or 0) if sig_zone_w else 0
                sig_lv_w = 3 if sig_val_w >= 80 else (2 if sig_val_w >= 50 else 0)
                dev_lv2_cnt_w = sum(1 for _zv in bd_map_w.values() if int(_zv or 0) >= 50)
                if sig_lv_w >= 3 or dev_lv2_cnt_w >= 3:
                    score += 5
                elif sig_lv_w >= 2:
                    score += 3
        # 高色气隐藏态实战加权：自渎心虚把柄 / 激发转移 / 轻度微醺卸防 / 同频余韵 / 修罗场暗流
        _reason_kinds_hd = {r.get('kind') for r in (trig.get('reasons') or ()) if isinstance(r, dict)}
        if int((mech_w.get('masturbation_trace') or {}).get(target, 0) or 0) > 0:
            score += 6
        if int(((intl.get('adrenaline_window') or {}).get(target) or {}).get('turns') or 0) > 0 and trig['primary'] in ('bold_push', 'defense_breach'):
            score += 4
        if int((intl.get('tipsy_turns') or {}).get(target, 0) or 0) > 0 and ('defense_breach' in _reason_kinds_hd or trig['primary'] == 'defense_breach'):
            try:
                import injection_core as _ic_tp
                _is_heavy_w = _ic_tp.is_heavy_drunk(state, target)
            except Exception:
                _is_heavy_w = False
            if not _is_heavy_w:
                score += 4
        if int((intl.get('synced_afterglow') or {}).get(target, 0) or 0) > 0 and trig['primary'] != 'vigilance_evade':
            score += 4
        _ih_w = intl.get('inter_heroine') or {}
        _other_h_w = [oh for oh in present_actors_w if oh in save_store.HEROINES and oh != target]
        if _other_h_w:
            _max_ih_w = max((int(_ih_w.get(f'{oh}->{target}', 0) or 0) for oh in _other_h_w), default=0)
            if _max_ih_w >= 3 and '徐承邺' not in present_actors_w and trig['primary'] == 'vigilance_evade':
                score += 6
            elif _max_ih_w == 2:
                if trig['primary'] == 'vigilance_evade':
                    score -= 4
                elif trig['primary'] == 'bold_push' and (depravity >= 30 or affection >= 65):
                    score += 4
        # 暗箱心理与短效微态实战加权：resentment 梯度 / 认知失调攻心 / 脆弱修复窗 / 未了摩擦
        _mind_w = ((state.get('npc_mind') or {}).get(target) or {}) if isinstance(state.get('npc_mind'), dict) else {}
        _ms_w = ((state.get('micro_states') or {}).get(target) or {}) if isinstance(state.get('micro_states'), dict) else {}
        _res_w = max(0, int(_mind_w.get('resentment') or 0))
        if _res_w >= 55:
            score -= 14
        elif _res_w >= 30:
            if depravity >= 45 and trig['primary'] in ('bold_push', 'defense_breach'):
                score -= 4
            else:
                score -= 8
        elif _res_w >= 15:
            score -= 3
        _cd_w = bool(_ms_w.get('confusion_debt')) or str(_mind_w.get('last_shift_kind') or '') == 'coy_fluster'
        if _cd_w and _res_w < 30 and trig['primary'] in ('bold_push', 'defense_breach'):
            score += 5
        if int(_mind_w.get('recover_left') or 0) > 0 and _res_w < 55 and trig['primary'] != 'vigilance_evade':
            score += 4
        _pend_w = ((_mind_w.get('relations') or {}).get('pending') or {})
        if {'空间', '接触'} & set(_pend_w.keys()):
            score -= 4
    if trig['primary'] == 'vigilance_evade':
        score -= max(0, (max_vig - 40) // 3)
        score += min(10, biz // 10)
        if has_stealth_w:
            score += 6
    elif trig['primary'] == 'high_stakes_play':
        score += min(10, biz // 8)
        if any(
            isinstance(hb, dict) and int(hb.get('turns') or 0) > 0 and save_store.buff_effect_id(hb, 'host') == 'errand'
            for hb in ((state.get('buffs') or {}).get('host') or ())
        ):
            score += 5
    elif trig['primary'] in ('bold_push', 'defense_breach'):
        if biz >= 80:
            score += 5
        elif biz >= 60:
            score += 3
        if has_biz_m_w:
            score += 4
    if has_social_w and (len(present_actors_w) >= 2 or privacy_w in ('open_public', 'semi_open')):
        score += 6

    # 主被动 Buff / 潜行清场 / 衣橱与淬炼烙印联动加权（与下方 auto_free 说明筹码严格分轨不重复叠加）
    cur_loc_w = str(state.get('location') or (((state.get('presence') or {}).get('徐志北') or {}).get('location')) or '')
    cur_sub_w = str(intl.get('sub_location') or '')
    buffs_w = save_store.normalize_buffs_state(state.get('buffs'))
    target_buffs_w = [
        b for b in ((buffs_w.get('actors') or {}).get(target) or ())
        if isinstance(b, dict) and int(b.get('turns') or 0) > 0 and not b.get('spent')
    ] if target else []
    target_mods_w = {str(b.get('modifier') or '') for b in target_buffs_w if b.get('modifier')}
    target_wd_traits_w = set()
    stealth_flags_w = {'zone_silence': False, 'host_blindspot': False, 'blindspot_levels': {}}
    try:
        import injection_core as _ic_bw
        stealth_flags_w = _ic_bw.collect_stealth_buff_flags(
            state, actor_buffs_map=buffs_w.get('actors'), active_cast=present_actors_w,
            location=cur_loc_w, sub_location=cur_sub_w,
        )
        if target:
            target_wd_traits_w = set(_ic_bw.collect_equipped_wardrobe_traits(state, target))
    except Exception:
        pass
    cs_w = save_store.normalize_concierge_services(((state.get('shop') or {}).get('concierge_services')))
    cr_w = cs_w.get('active_clear_room') or {}
    clear_room_here_w = bool(int(cr_w.get('turns') or 0) > 0 and str(cr_w.get('location') or '') == cur_loc_w and cur_loc_w)
    _rk_w = {
        str(r.get('kind') or '')
        for r in (trig.get('reasons') or ())
        if isinstance(r, dict) and r.get('kind')
    } | {str(trig.get('primary') or '')}
    if 'vigilance_evade' in _rk_w:
        bs_lv_w = max(
            [int((stealth_flags_w.get('blindspot_levels') or {}).get(h, 0) or 0) for h in present_actors_w]
            + [int(stealth_flags_w.get('host_blindspot') or 0)]
        )
        if bs_lv_w >= 2:
            score += 8
        elif bs_lv_w >= 1:
            score += 5
    if target and (_rk_w & {'bold_push', 'defense_breach'}):
        if 'blindfold' in target_mods_w or bool({'blindfold', 'hood_muffle'} & target_wd_traits_w):
            score += 5
        if 'aphrodisiac_potent' in target_mods_w or 'sensory_lock' in target_mods_w:
            score += 6
        elif any(b.get('domain') == 'sensual' and str(b.get('tier') or '').upper() in ('L2', 'L3') for b in target_buffs_w):
            score += 4
        if 'micro_tease' in target_mods_w:
            score += 3
        _ag_grace_w = bool(((intl.get('afterglow_window') or {}).get(target) or {}).get('fluid_relief_grace'))
        if (not _ag_grace_w) and any(save_store.is_fluid_lock(b) and int(b.get('turns') or 0) >= 17 for b in target_buffs_w):
            score += 4
        _zi_w = (temper_w.get('zone_imprint') or {}).get(target)
        if isinstance(_zi_w, dict) and int(_zi_w.get('turns') or 0) > 0:
            score += 4
        if 'collar_leash' in target_wd_traits_w:
            score += 3

    # Legal stakes strictly verified against real state minus provisional cluster exposure
    eff_leverage = max(0, _int_stat(intel, 'leverage_charges', 0) - prov_lev)
    available_stakes = []
    if eff_leverage > 0:
        available_stakes.append({
            'id': 'biz_leverage',
            'label': '押注商业杠杆（消耗 1 次）',
            'bonus': 16,
            'cost_note': f'当前剩余 {eff_leverage} 次',
        })
    vigor_push_cost = 6 if has_vp_w else 8
    if vigor >= (20 if has_vp_w else 25):
        available_stakes.append({
            'id': 'vigor_push',
            'label': f'透支精力稳场（-{vigor_push_cost} 耐力）',
            'bonus': 10,
            'cost_note': f'当前耐力 {vigor}' + (' · 调息专长减耗' if has_vp_w else ''),
        })
    if host_desire >= 85 and vigor >= 15:
        available_stakes.append({
            'id': 'desire_edge_push',
            'label': '压欲控场施压（-6 耐力）',
            'bonus': 10,
            'cost_note': f'欲火 {host_desire} · 控欲边缘专属',
        })
    if charm >= 85 and vigor >= 15 and trig['primary'] in ('bold_push', 'defense_breach'):
        available_stakes.append({
            'id': 'charm_aura_push',
            'label': '磁吸气场压阵（-3 耐力）',
            'bonus': 8,
            'cost_note': f'魅力 {charm} · 压迫破防专属',
        })
    if host_pts_w >= 20:
        available_stakes.append({
            'id': 'points_bribe',
            'label': '黑卡暗线打点（-20 积分）',
            'bonus': 10,
            'cost_note': f'当前积分 {host_pts_w} · 大胜额外稳场压制',
        })
    if temper_w.get('focus_wager_ready') and not prov_focus:
        available_stakes.append({
            'id': 'abyss_temper_focus',
            'label': '深渊淬炼 · 心智锚点',
            'bonus': 12,
            'cost_note': '已武装淬炼锚点 · 落锤后消耗',
            'auto_free': True,
        })
    keepsakes = intl.get('keepsakes') if isinstance(intl.get('keepsakes'), list) else []
    target_ks = [k for k in keepsakes if isinstance(k, dict) and not k.get('sealed') and target and k.get('owner') == target]
    if target_ks:
        ks_name = str(target_ks[0].get('name') or '贴身珍藏')[:14]
        available_stakes.append({
            'id': 'keepsake_chip',
            'label': f'暗持「{ks_name}」施压',
            'bonus': 12,
            'cost_note': '不消耗物件 · 提升破防率',
        })
    if target and passive_lv >= 1:
        _pas_bonus_map = {1: 8, 2: 10, 3: 12, 4: 15}
        _pas_name_map = {1: '洞察之瞳', 2: '认知欺诈', 3: '心防瓦解', 4: '深渊支配'}
        _plv_c = min(4, passive_lv)
        available_stakes.append({
            'id': 'insight_read',
            'label': f'{_pas_name_map[_plv_c]} Lv.{_plv_c} 预判',
            'bonus': _pas_bonus_map[_plv_c],
            'cost_note': '免费被动阶梯加成',
            'auto_free': True,
        })
    if spec_ready_w and active_spec_w == 'compare' and trig['primary'] in ('high_stakes_play', 'bold_push', 'defense_breach'):
        available_stakes.append({
            'id': 'spec_compare',
            'label': '反差拿捏 · 对照破绽',
            'bonus': 8 if trig['primary'] == 'high_stakes_play' else 6,
            'cost_note': '本场横向专精加成',
            'auto_free': True,
        })
    if spec_ready_w and active_spec_w == 'swap' and privacy_w == 'locked_private' and trig['primary'] in ('bold_push', 'defense_breach'):
        available_stakes.append({
            'id': 'spec_swap',
            'label': '攻守易形 · 主客倒错',
            'bonus': 6,
            'cost_note': '本场横向专精加成',
            'auto_free': True,
        })
    if 'vigilance_evade' in _rk_w and stealth_flags_w.get('zone_silence'):
        available_stakes.append({
            'id': 'buff_zone_silence',
            'label': '静默帷幕 · 声响遮蔽',
            'bonus': 8,
            'cost_note': '当前房间隔音结界加成',
            'auto_free': True,
        })
    if 'vigilance_evade' in _rk_w and clear_room_here_w:
        available_stakes.append({
            'id': 'buff_clear_room',
            'label': '黑卡清场 · 外围掩护',
            'bonus': 8,
            'cost_note': '外围闲杂已清场加成',
            'auto_free': True,
        })
    if target and (_rk_w & {'bold_push', 'defense_breach'}) and 'remote_vibe' in target_mods_w:
        available_stakes.append({
            'id': 'buff_remote_vibe',
            'label': '共感秘戒 · 暗震牵制',
            'bonus': 6,
            'cost_note': '贴身暗震扰乱防线加成',
            'auto_free': True,
        })
    if target and privacy_w == 'locked_private' and (_rk_w & {'bold_push', 'defense_breach'}) and 'restraint' in target_mods_w:
        available_stakes.append({
            'id': 'buff_restraint',
            'label': '契约丝带 · 轻缚支配',
            'bonus': 6,
            'cost_note': '私密轻缚上位压制加成',
            'auto_free': True,
        })

    valid_ids = {s['id'] for s in available_stakes}
    chosen = []
    for sid in (selected_stakes or []):
        if sid in valid_ids and sid not in chosen:
            chosen.append(sid)
    for s in available_stakes:
        if s.get('auto_free') and s['id'] not in chosen:
            chosen.append(s['id'])

    bonus_total = sum(s['bonus'] for s in available_stakes if s['id'] in chosen)
    eff_score = max(15, min(94, score + bonus_total))

    crit_pct = max(5, min(32, (eff_score - 35) // 2))
    success_pct = max(18, min(58, eff_score - crit_pct))
    rebound_pct = max(6, min(42, (100 - eff_score) * 55 // 100))
    partial_pct = max(8, 100 - crit_pct - success_pct - rebound_pct)
    # Normalize sum to exactly 100
    drift = 100 - (crit_pct + success_pct + partial_pct + rebound_pct)
    success_pct = max(5, success_pct + drift)

    tilt_deg = round((eff_score - 50) * 0.24, 1)  # -8.4 .. +10.6 deg

    return {
        'triggered': True,
        'primary': trig['primary'],
        'primary_label': trig['primary_label'],
        'reasons': trig['reasons'],
        'target': target,
        'effective_control': eff_ctrl_w,
        'control_mod': ctrl_mod_w,
        'effective_score': eff_score,
        'tilt_deg': tilt_deg,
        'odds': {
            'crit_success': crit_pct,
            'success': success_pct,
            'partial_cost': partial_pct,
            'rebound': rebound_pct,
            'win_total': crit_pct + success_pct,
        },
        'available_stakes': available_stakes,
        'selected_stakes': chosen,
    }


def roll_wager_ticket(
    root: Path | str,
    state: dict,
    *,
    save_epoch: str,
    base_revision: str,
    action_sig: str,
    action: str = '',
    selection: dict | None = None,
    operation: dict | None = None,
    daily_tactic: str = '',
    selected_stakes: list[str] | None = None,
    provisional_vigor_used: int | None = None,
    provisional_leverage_used: int | None = None,
    provisional_points_used: int | None = None,
    provisional_focus_used: bool | None = None,
    provisional_trial_spec_used: bool | None = None,
) -> dict:
    """Server-authoritative roll producing a single-use, tamper-proof wager ticket."""
    preview = build_wager_preview(
        state,
        action=action,
        selection=selection,
        operation=operation,
        daily_tactic=daily_tactic,
        selected_stakes=selected_stakes,
        provisional_vigor_used=provisional_vigor_used,
        provisional_leverage_used=provisional_leverage_used,
        provisional_points_used=provisional_points_used,
        provisional_focus_used=provisional_focus_used,
        provisional_trial_spec_used=provisional_trial_spec_used,
        root=root,
        save_epoch=save_epoch,
    )
    if not preview.get('triggered'):
        raise ValueError('当前行动未命中高张力天平称重条件')
    valid_ids = {s['id'] for s in preview['available_stakes']}
    for sid in (selected_stakes or []):
        if sid not in valid_ids:
            raise ValueError(f'押注筹码无效或未持有：{sid}')

    # Anti-reroll lock: return existing unconsumed, non-expired ticket for the same (save_epoch, base_revision, action_sig)
    store = _load_tickets(root)
    now_ts = time.time()
    for existing_t in (store.get('tickets') or {}).values():
        if not isinstance(existing_t, dict) or existing_t.get('consumed'):
            continue
        if now_ts - float(existing_t.get('created_at') or 0) > TICKET_TTL_SECONDS:
            continue
        if (
            str(existing_t.get('save_epoch')) == str(save_epoch)
            and str(existing_t.get('base_revision')) == str(base_revision)
            and str(existing_t.get('action_sig')) == str(action_sig)
        ):
            return copy.deepcopy(existing_t)

    odds = preview['odds']
    roll_val = secrets.randbelow(100) + 1  # 1..100
    if roll_val <= odds['crit_success']:
        outcome = 'crit_success'
    elif roll_val <= odds['crit_success'] + odds['success']:
        outcome = 'success'
    elif roll_val <= odds['crit_success'] + odds['success'] + odds['partial_cost']:
        outcome = 'partial_cost'
    else:
        outcome = 'rebound'

    meta = OUTCOME_META[outcome]
    wager_id = 'wgr-' + secrets.token_hex(8)
    _mech_t = (state or {}).get('mechanics') if isinstance((state or {}).get('mechanics'), dict) else {}
    _vp_ticket = 'vitality_pacing' in set(_mech_t.get('host_skills') or ())
    _vp_cost_ticket = 6 if _vp_ticket else 8
    _spec_t = _mech_t.get('specializations') if isinstance(_mech_t.get('specializations'), dict) else {}
    _trial_spec_t = str(_spec_t.get('trial') or '').strip()
    _consume_trial_t = bool(
        _trial_spec_t in ('compare', 'swap')
        and not _spec_t.get('used')
        and f'spec_{_trial_spec_t}' in preview['selected_stakes']
    )
    stakes_committed = {
        'ids': list(preview['selected_stakes']),
        'biz_leverage_cost': 1 if 'biz_leverage' in preview['selected_stakes'] else 0,
        'points_cost': 20 if 'points_bribe' in preview['selected_stakes'] else 0,
        'consume_focus_wager': bool('abyss_temper_focus' in preview['selected_stakes']),
        'consume_trial_spec': _consume_trial_t,
        'vigor_cost': (
            (_vp_cost_ticket if 'vigor_push' in preview['selected_stakes'] else 0)
            + (6 if 'desire_edge_push' in preview['selected_stakes'] else 0)
            + (3 if 'charm_aura_push' in preview['selected_stakes'] else 0)
        ),
    }
    ticket = {
        'wager_id': wager_id,
        'save_epoch': str(save_epoch),
        'base_revision': str(base_revision),
        'action_sig': str(action_sig),
        'primary': preview['primary'],
        'primary_label': preview['primary_label'],
        'target': preview['target'],
        'odds': odds,
        'roll_val': roll_val,
        'outcome': outcome,
        'outcome_label': meta['label'],
        'tone': meta['tone'],
        'narrative_directive': meta['directive'],
        'stakes_committed': stakes_committed,
        'consumed': False,
        'created_at': now_ts,
    }
    store['tickets'][wager_id] = ticket
    _save_tickets(root, store)
    return copy.deepcopy(ticket)


def _validate_ticket_entry(
    store: dict,
    wager_id: str,
    *,
    save_epoch: str,
    base_revision: str,
    action_sig: str,
) -> tuple[str, dict]:
    wid = str(wager_id or '').strip()
    if not wid:
        raise ValueError('缺少天平检定票据编号')
    ticket = store['tickets'].get(wid)
    if not isinstance(ticket, dict):
        raise ValueError('天平检定票据不存在或已过期，请重新称重')
    if time.time() - float(ticket.get('created_at') or 0) > TICKET_TTL_SECONDS:
        store['tickets'].pop(wid, None)
        raise ValueError('天平检定票据已过期，请重新称重')
    if ticket.get('consumed'):
        raise ValueError('该天平检定票据已使用，禁止重复提交')
    if str(ticket.get('save_epoch')) != str(save_epoch) or str(ticket.get('base_revision')) != str(base_revision):
        raise ValueError('存档状态已变化，旧天平检定票据失效')
    if str(ticket.get('action_sig')) != str(action_sig):
        raise ValueError('行动内容与称重票据不匹配，禁止篡改押注结果')
    return wid, ticket


def validate_wager_ticket(
    root: Path | str,
    wager_id: str,
    *,
    save_epoch: str,
    base_revision: str,
    action_sig: str,
) -> dict:
    """Read-only validation of a wager ticket before stamina reservation."""
    store = _load_tickets(root)
    try:
        _wid, ticket = _validate_ticket_entry(
            store,
            wager_id,
            save_epoch=save_epoch,
            base_revision=base_revision,
            action_sig=action_sig,
        )
    except ValueError as exc:
        _save_tickets(root, store)
        raise exc
    return copy.deepcopy(ticket)


def consume_wager_ticket(
    root: Path | str,
    wager_id: str,
    *,
    save_epoch: str,
    base_revision: str,
    action_sig: str,
) -> dict:
    """Validate and atomically consume a single-use wager ticket."""
    store = _load_tickets(root)
    try:
        _wid, ticket = _validate_ticket_entry(
            store,
            wager_id,
            save_epoch=save_epoch,
            base_revision=base_revision,
            action_sig=action_sig,
        )
    except ValueError as exc:
        _save_tickets(root, store)
        raise exc
    ticket['consumed'] = True
    _save_tickets(root, store)
    return copy.deepcopy(ticket)


def apply_wager_stakes_to_state(state: dict, stakes_committed: dict | None) -> dict:
    """Deduct committed stakes (biz_leverage / vigor / points / abyss_temper focus) deterministically from save_state."""
    applied = {'biz_leverage_deducted': 0, 'vigor_deducted': 0, 'points_deducted': 0, 'focus_wager_consumed': False, 'trial_spec_consumed': False}
    if not isinstance(stakes_committed, dict):
        return applied
    lev_cost = max(0, int(stakes_committed.get('biz_leverage_cost') or 0))
    if lev_cost > 0:
        intel = state.setdefault('intel', {})
        cur = max(0, int(intel.get('leverage_charges') or 0))
        if cur >= lev_cost:
            intel['leverage_charges'] = cur - lev_cost
            applied['biz_leverage_deducted'] = lev_cost
    vig_cost = max(0, int(stakes_committed.get('vigor_cost') or 0))
    if vig_cost > 0:
        intl = state.setdefault('intimate', {})
        hp = intl.setdefault('host_phys', {})
        cur_v = max(0, int(hp.get('vigor') if hp.get('vigor') is not None else 100))
        deduct = min(cur_v, vig_cost)
        hp['vigor'] = cur_v - deduct
        applied['vigor_deducted'] = deduct
    pts_cost = max(0, int(stakes_committed.get('points_cost') or 0))
    if pts_cost > 0:
        hp_panel = state.setdefault('panels', {}).setdefault('系统宿主', {})
        cur_p = max(0, int(hp_panel.get('积分', 0) or 0))
        if cur_p >= pts_cost:
            hp_panel['积分'] = cur_p - pts_cost
            applied['points_deducted'] = pts_cost
    if stakes_committed.get('consume_focus_wager'):
        mech = state.setdefault('mechanics', save_store.default_mechanics())
        temper = save_store.normalize_abyss_temper(mech.get('abyss_temper'))
        if temper.get('focus_wager_ready'):
            temper['focus_wager_ready'] = False
            mech['abyss_temper'] = temper
            applied['focus_wager_consumed'] = True
    if stakes_committed.get('consume_trial_spec'):
        mech = state.setdefault('mechanics', save_store.default_mechanics())
        spec = mech.get('specializations')
        if isinstance(spec, dict) and spec.get('trial') and not spec.get('used'):
            # Lock spec['used']=True on reserve (blocking double-reserve) while setting
            # trial_committed_turn=True so advance_intimate_state() still delivers the
            # trial's on-turn prose payoff until settle_growth() clears it!
            spec['used'] = True
            spec['trial_committed_turn'] = True
            applied['trial_spec_consumed'] = True
    return applied


def refund_wager_stakes_to_state(state: dict, applied: dict | None) -> None:
    """Refund previously deducted stakes on task cancel/failure."""
    if not isinstance(applied, dict):
        return
    lev = max(0, int(applied.get('biz_leverage_deducted') or 0))
    if lev > 0:
        intel = state.setdefault('intel', {})
        intel['leverage_charges'] = max(0, int(intel.get('leverage_charges') or 0)) + lev
    vig = max(0, int(applied.get('vigor_deducted') or 0))
    if vig > 0:
        intl = state.setdefault('intimate', {})
        hp = intl.setdefault('host_phys', {})
        cur_v = max(0, int(hp.get('vigor') if hp.get('vigor') is not None else 100))
        hp['vigor'] = min(100, cur_v + vig)
    pts = max(0, int(applied.get('points_deducted') or 0))
    if pts > 0:
        hp_panel = state.setdefault('panels', {}).setdefault('系统宿主', {})
        cur_p = max(0, int(hp_panel.get('积分', 0) or 0))
        hp_panel['积分'] = cur_p + pts
    if applied.get('focus_wager_consumed'):
        mech = state.setdefault('mechanics', save_store.default_mechanics())
        temper = save_store.normalize_abyss_temper(mech.get('abyss_temper'))
        temper['focus_wager_ready'] = True
        mech['abyss_temper'] = temper
    if applied.get('trial_spec_consumed'):
        mech = state.setdefault('mechanics', save_store.default_mechanics())
        spec = mech.get('specializations')
        if isinstance(spec, dict) and spec.get('trial'):
            spec.pop('used', None)
            spec.pop('trial_committed_turn', None)

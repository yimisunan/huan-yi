#!/usr/bin/env python3
"""P2-2 结算回放器（不调用任何模型）。

读 `scene_chat_dev/evals/settlement_golden.jsonl`，对每张卡重跑
`_admit_tags` → `_gate_relations` → `_cap_turn_tags` / `_derive_boundary_events` /
`_derive_positive_events` → `_derive_consent_states` → `process_affection_system`，
输出：
  - 标签一致率（回放 tags 与黄金期望完全相同）
  - delta 偏差（平均 / 最大）、单轮最大损失
  - 连续下降次数（同一女主按回放顺序的三回合滑窗）
  - P2-6 指标看板：tag_keep_rate / stop_false_positive / c_mid_false_positive /
    aff_loss_per_round / 3-round death spiral rate / recovery_success_rate

用法：
  python3 scene_chat_dev/evals/replay_settlement.py [--policy v2|v1] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import round_runtime as rr
import save_store
import story_progression as sp

GOLDEN_PATH = Path(__file__).resolve().parent / 'settlement_golden.jsonl'
GROUPS = ('shame_events', 'affection_events', 'depravity_events', 'ds_events')


def load_cases(path=GOLDEN_PATH):
    cases = []
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line:
            continue
        rec = json.loads(line)
        if rec.get('kind') == 'meta' or 'seq' not in rec:
            continue
        cases.append(rec)
    return cases


class _ReplayEnv:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='replay-')
        self.root = Path(self.tmp.name)
        (self.root / 'txt文件').symlink_to(ROOT / 'txt文件', target_is_directory=True)
        (self.root / 'injection_core.py').symlink_to(ROOT / 'injection_core.py')
        self.prev = (ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = self.prev
        self.tmp.cleanup()


def replay_case(case, policy='v2'):
    """重跑一个回合卡，返回 {consent, blocked_rank, tags, delta, notes, initiated, raw_tags}。"""
    tgt = case['target']
    category = case.get('category') or 'A'
    intimate = bool(case.get('intimate_active'))
    facts = [dict(r) for r in (case.get('facts') or [])]
    raw_events = case.get('raw_events') or []
    seq = int(case.get('seq') or 0)
    with _ReplayEnv() as env:
        root = env.root
        st = save_store.default_state()
        st['mechanics']['settlement_policy'] = policy
        st['panels'][tgt].update(case.get('panel') or {})
        st['npc_mind'][tgt]['resentment'] = int(case.get('resentment') or 0)
        save_store.save_bundle(root, st, save_store.default_layers())
        ic.BASE_DIR = str(root)
        ic.MEMORY_FILE = str(root / save_store.RENDERED_MEMORY_PATH)
        ic.ITEM_FILE = str(root / save_store.RENDERED_ITEMS_PATH)
        ic.DATA_JSON_FILE = str(root / 'data.json')
        engine = rr._engine(root, root)
        notes = []
        grouped = {g: ([] if g == 'host_events' else {}) for g in engine._load_event_registry()['groups']}
        admit_grades = {}
        raw_tags = []
        for ev in raw_events:
            group = ev.get('group')
            tags = list(ev.get('tags') or [])
            raw_tags.extend(tags)
            if group not in GROUPS:
                continue
            ev_grades = {}
            if policy == 'v2':
                tags = sp._tag_budget_trim(tgt, tags, notes, 2)
            admitted = sp._admit_tags(engine, tags, tgt, ev.get('evidence') or '', facts,
                                      category, intimate, grade_out=ev_grades)
            if policy == 'v2' and group == 'shame_events':
                admitted = sp._weaken_b_grade_c(engine, admitted, ev_grades, tgt, notes)
            if policy == 'v2' and group == 'affection_events':
                admitted = [t for t in admitted if t not in (engine._event_tag('AFFECTION_07'),
                                                              engine._event_tag('AFFECTION_13'))]
            for t in admitted:
                admit_grades[(group, tgt, t)] = ev_grades.get(t, 'A')
                bucket = grouped[group].setdefault(tgt, [])
                if t not in bucket:
                    bucket.append(t)
        initiated = sp._gate_relations(engine, grouped, facts, st, category, intimate, notes)
        if policy == 'v2':
            sp._cap_turn_tags(engine, grouped, admit_grades, notes)
            sp._derive_boundary_events(engine, grouped, facts, notes)
            sp._derive_positive_events(engine, grouped, facts, st, seq, notes)
        consent = (sp._derive_consent_states(engine, facts, case.get('messages') or [], {tgt},
                                             initiated, st, grouped) if policy == 'v2' else {})
        if policy == 'v2':
            disputes = sp._settlement_disputes(engine, grouped, facts, consent)
            if disputes:
                sp._resolve_settlement_disputes(engine, grouped, disputes, notes)
        before = st['panels'][tgt]['好感']
        res = ic.process_affection_system(
            grouped.get('affection_events', {}), grouped.get('shame_events', {}),
            str(root / save_store.RENDERED_MEMORY_PATH),
            resentment_map={tgt: int(case.get('resentment') or 0)},
            privacy=case.get('privacy') or 'semi_open',
            active_cast=[tgt], ds_events=grouped.get('ds_events', {}),
            depravity_events=grouped.get('depravity_events', {}),
            initiated=tuple(initiated), calc_notes_out=notes, settlement_policy=policy,
            consent_map=consent or None, aff_hist_map={tgt: []}, current_round=seq,
        )
        delta = res.get(tgt, before) - before
        tags_out = {g: list((grouped.get(g) or {}).get(tgt, []) or []) for g in GROUPS}
        con = consent.get(tgt) or {}
        return {
            'consent': con.get('state') or '',
            'blocked_rank': int(con.get('blocked_rank') or 0),
            'tags': tags_out,
            'delta': int(delta),
            'raw_tags': raw_tags,
            'notes': notes,
        }


def _tags_equal(a, b):
    return all(sorted(a.get(g) or []) == sorted((b or {}).get(g) or []) for g in GROUPS)


def summarize(cases, results, policy='v2'):
    n = len(cases)
    if not n:
        return {}
    matched = sum(1 for c, r in zip(cases, results) if _tags_equal(r['tags'], (c.get('expect') or {}).get('tags')))
    devs = [abs(r['delta'] - int((c.get('expect') or {}).get('delta', r['delta']))) for c, r in zip(cases, results)]
    deltas = [r['delta'] for r in results]
    raw_total = sum(len(r['raw_tags']) for r in results)
    kept_total = sum(sum(len(v) for v in r['tags'].values()) for r in results)
    # 同一女主按 seq 排序的三回合滑窗
    by_t = {}
    for c, r in zip(cases, results):
        by_t.setdefault(c['target'], []).append((int(c.get('seq') or 0), r['delta'], r['tags']))
    windows = spiral = 0
    recover_chances = recover_ok = 0
    for t, rows in by_t.items():
        rows.sort()
        for i in range(len(rows) - 2):
            windows += 1
            if all(rows[j][1] < 0 for j in (i, i + 1, i + 2)):
                spiral += 1
        # 掉分（≤−4）后下一回合是否触发 AFFECTION_07
        aff07 = ic._event_tag('AFFECTION_07')
        for i in range(len(rows) - 1):
            if rows[i][1] <= -4:
                recover_chances += 1
                if aff07 in (rows[i + 1][2].get('affection_events') or []):
                    recover_ok += 1
    # 叫停后仍采纳 C烈度 的比例
    stop_cases = stop_bad = 0
    for c, r in zip(cases, results):
        stops = sp._boundary_stop_rows(c.get('facts') or [], c['target'])
        if not stops:
            continue
        stop_cases += 1
        if any(tag.startswith('C烈度_') for tag in (r['tags'].get('shame_events') or [])):
            stop_bad += 1
    # C烈度 原始提名未被原档采纳的比例（降档/剔除）
    c_raw = c_kept = 0
    for c, r in zip(cases, results):
        raw_c = [t for t in (r.get('raw_tags') or []) if t.startswith('C烈度_')]
        kept = [t for t in (r['tags'].get('shame_events') or []) if t.startswith('C烈度_')]
        c_raw += len(raw_c)
        c_kept += len(raw_c) - len(kept) if len(kept) <= len(raw_c) else 0
    return {
        'policy': policy,
        'cases': n,
        'tag_agreement_rate': round(matched / n, 4),
        'delta_mean_abs_dev': round(sum(devs) / n, 4),
        'delta_max_abs_dev': max(devs) if devs else 0,
        'max_single_turn_loss': min(deltas) if deltas else 0,
        'consecutive_decline_windows': windows,
        'three_round_death_spiral_rate': round(spiral / windows, 4) if windows else 0.0,
        'tag_keep_rate': round(kept_total / raw_total, 4) if raw_total else 0.0,
        'stop_false_positive': round(stop_bad / stop_cases, 4) if stop_cases else 0.0,
        'c_mid_false_positive': round(c_kept / c_raw, 4) if c_raw else 0.0,
        'aff_loss_per_round': round(sum(-d for d in deltas if d < 0) / n, 4),
        'recovery_chances': recover_chances,
        'recovery_success_rate': round(recover_ok / recover_chances, 4) if recover_chances else 0.0,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description='结算回放器（P2-2/P2-6）')
    ap.add_argument('--golden', default=str(GOLDEN_PATH))
    ap.add_argument('--policy', default='v2', choices=('v1', 'v2'))
    ap.add_argument('--json', action='store_true', help='输出 JSON 汇总')
    args = ap.parse_args(argv)
    cases = load_cases(args.golden)
    results = [replay_case(c, args.policy) for c in cases]
    summary = summarize(cases, results, args.policy)
    mismatches = [(c['id'], r['delta'], (c.get('expect') or {}).get('delta'))
                  for c, r in zip(cases, results)
                  if r['delta'] != int((c.get('expect') or {}).get('delta', r['delta']))]
    if args.json:
        print(json.dumps({'summary': summary, 'mismatches': mismatches}, ensure_ascii=False, indent=2))
        return 0 if not mismatches else 1
    print('结算回放（policy=%s，%d 张卡）' % (args.policy, len(cases)))
    for k, v in summary.items():
        print('  %-30s %s' % (k, v))
    if mismatches:
        print('delta 不一致 %d 例（前 10）：' % len(mismatches))
        for row in mismatches[:10]:
            print('   ', row)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

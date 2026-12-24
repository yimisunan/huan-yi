#!/usr/bin/env python3
"""P2-3 影子模式（离线侧车）：同一份回合输入并行跑 v1 / v2，双侧结果落账本，不写回存档。

每个已落盘的 interaction 快照 → `cases_from_record` 抽卡 → `replay_case('v1')` 得
`shadow_old`、`replay_case('v2')` 得 `shadow_new`，追加进
`.round-runtime/settlement_shadow.json`（只留最近 `WINDOW` 条，默认 20）。
账本累计满 20 条后 `ready=True`，由 `--report` 给出对比，供“是否切换 policy”决策。

- **不采用**：本脚本不碰 `save_state.json` / `data.json` / `存档/`，只写 `.round-runtime/`。
- **幂等**：同一 `id`（`seqNNN-target`）只入账一次；重复 run 不会翻倍。

用法：
  python3 scene_chat_dev/evals/settlement_shadow.py                 # 补齐未入账回合 + 出报告
  python3 scene_chat_dev/evals/settlement_shadow.py --no-ingest     # 只读账本出报告
  python3 scene_chat_dev/evals/settlement_shadow.py --seq 59        # 只入账 seq 59
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = Path(__file__).resolve().parent
for _p in (str(ROOT), str(EVAL_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from build_golden_from_interactions import cases_from_record
from replay_settlement import replay_case

SHADOW_PATH = ROOT / '.round-runtime' / 'settlement_shadow.json'
INTERACTION_DIR = ROOT / '.round-runtime' / 'interaction'
WINDOW = 20


def _blank():
    return {'version': 1, 'window': WINDOW, 'rounds': [], 'ingested': []}


def load_ledger(path=SHADOW_PATH):
    p = Path(path)
    if not p.is_file():
        return _blank()
    try:
        d = json.loads(p.read_text(encoding='utf-8'))
    except Exception:
        return _blank()
    if not isinstance(d, dict) or not isinstance(d.get('rounds'), list):
        return _blank()
    d.setdefault('version', 1)
    d.setdefault('window', WINDOW)
    if not isinstance(d.get('ingested'), list):
        d['ingested'] = [r.get('id') for r in d['rounds'] if isinstance(r, dict) and r.get('id')]
    return d


def _save(ledger, path=SHADOW_PATH):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding='utf-8')


def _brief(res):
    return {'delta': int(res['delta']), 'consent': res.get('consent') or '', 'tags': res['tags']}


def evaluate_record(record, seq=None):
    """同一份输入并行跑 v1 / v2（不写任何存档），返回影子记录列表。"""
    out = []
    for case, skip in cases_from_record(record, seq):
        if case is None:
            continue
        old = replay_case(case, 'v1')
        new = replay_case(case, 'v2')
        rec = {
            'id': case['id'],
            'seq': case['seq'],
            'target': case['target'],
            'shadow_old': _brief(old),
            'shadow_new': _brief(new),
        }
        rec['shadow_old']['policy'] = 'v1'
        rec['shadow_new']['policy'] = 'v2'
        if case.get('recorded_delta') is not None:
            rec['recorded_delta'] = case['recorded_delta']
        out.append(rec)
    return out


def ingest(interaction_dir=INTERACTION_DIR, shadow_path=SHADOW_PATH, window=WINDOW, seqs=None):
    """把还没入账的落盘回合补进影子账本；只留最近 window 条。返回 (新增条数, 账本)。"""
    ledger = load_ledger(shadow_path)
    if seqs:
        paths = [Path(interaction_dir) / ('%012d.json' % int(s)) for s in seqs]
    else:
        paths = sorted(Path(interaction_dir).glob('*.json'))
    seen = set(ledger.get('ingested') or []) | {r.get('id') for r in ledger['rounds']}
    added = 0
    for path in paths:
        if not path.is_file() or path.name == 'playback.json':
            continue
        try:
            d = json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            continue
        if not isinstance(d, dict) or not d.get('resolution'):
            continue
        seq = int(d.get('sequence') or 0) or int(path.stem or 0)
        for rec in evaluate_record(d, seq):
            if rec['id'] in seen:
                continue
            seen.add(rec['id'])
            ledger['rounds'].append(rec)
            ledger['ingested'].append(rec['id'])
            added += 1
    ledger['window'] = int(window)
    ledger['rounds'].sort(key=lambda r: (int(r.get('seq') or 0), str(r.get('id') or '')))
    ledger['rounds'] = ledger['rounds'][-int(window):]
    ledger['ingested'] = ledger['ingested'][-400:]
    _save(ledger, shadow_path)
    return added, ledger


def summarize(ledger):
    """对比 shadow_old(v1) 与 shadow_new(v2)。"""
    rows = [r for r in (ledger.get('rounds') or []) if isinstance(r, dict)]
    window = int(ledger.get('window') or WINDOW)
    old = [int((r.get('shadow_old') or {}).get('delta') or 0) for r in rows]
    new = [int((r.get('shadow_new') or {}).get('delta') or 0) for r in rows]
    n = len(rows)
    out = {
        'rounds': n,
        'window': window,
        'ready': n >= window,
        'changed': sum(1 for a, b in zip(old, new) if a != b),
        'old_total_delta': sum(old),
        'new_total_delta': sum(new),
        'old_total_loss': sum(-d for d in old if d < 0),
        'new_total_loss': sum(-d for d in new if d < 0),
        'worst_old': min(old) if old else 0,
        'worst_new': min(new) if new else 0,
        'new_gentler': sum(1 for a, b in zip(old, new) if b > a),
        'new_stricter': sum(1 for a, b in zip(old, new) if b < a),
        'delta_gap_mean': round(sum(b - a for a, b in zip(old, new)) / n, 4) if n else 0.0,
    }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description='P2-3 影子模式（v1 / v2 并行对比）')
    ap.add_argument('--shadow', default=str(SHADOW_PATH))
    ap.add_argument('--interaction-dir', default=str(INTERACTION_DIR))
    ap.add_argument('--window', type=int, default=WINDOW)
    ap.add_argument('--seq', type=int, action='append', help='只入账指定 seq（可多次）')
    ap.add_argument('--no-ingest', action='store_true', help='只读账本出报告')
    args = ap.parse_args(argv)
    ledger = load_ledger(args.shadow)
    if not args.no_ingest:
        added, ledger = ingest(args.interaction_dir, args.shadow, args.window, args.seq)
        print('影子账本：新增 %d 条 → 共 %d 条（窗口 %d）'
              % (added, len(ledger['rounds']), ledger['window']))
    s = summarize(ledger)
    for k, v in s.items():
        print('  %-18s %s' % (k, v))
    if s['ready']:
        print('  → 已累计 %d 条（≥%d）：可对比切换，切换仍由用户手动改 mechanics.settlement_policy'
              % (s['rounds'], s['window']))
    else:
        print('  → 还需 %d 条才满窗口' % (s['window'] - s['rounds']))
    return 0


if __name__ == '__main__':
    sys.exit(main())

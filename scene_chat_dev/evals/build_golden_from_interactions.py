#!/usr/bin/env python3
"""P2-1 黄金集构建器：从已落盘回合的快照里抽 (seq, target) 卡，做脱敏拷贝。

只读一次 `.round-runtime/interaction/*.json`（构建期），把每张卡需要的最小字段
（panel / resentment / privacy / facts / raw_events / 她的台词）**拷贝**进
`scene_chat_dev/evals/settlement_golden.jsonl`；回放器只读 jsonl，不再碰现用目录。

期望值（expect）由 `replay_settlement.replay_case(..., policy='v2')` 现场跑出：
  - consent / blocked_rank（P1 同意态）
  - tags（四组采纳标签）
  - delta（回放好感变化）与 delta_range = [delta-1, delta+1]
  - intensity（本拍采纳的 C烈度 档，无则空串）
另记 `recorded_delta`（当轮结算 changes 里的好感 delta，仅参考，不参与判定）。

用法：
  python3 scene_chat_dev/evals/build_golden_from_interactions.py [--interaction-dir DIR] [--out PATH]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = Path(__file__).resolve().parent
for p in (str(ROOT), str(EVAL_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import save_store

from replay_settlement import GROUPS, GOLDEN_PATH, replay_case

HEROINES = tuple(save_store.HEROINES)
INTERACTION_DIR = ROOT / '.round-runtime' / 'interaction'


def _parse_panel(rows, name):
    """`before_world.panels` 里的 `[名字] 好感 52 | 堕落 0 | ...` 行 → 面板 dict。"""
    prefix = f'[{name}]'
    for row in rows or ():
        if not (isinstance(row, str) and row.startswith(prefix)):
            continue
        out = {}
        for key in ('好感', '堕落', '欲望', '羞耻', '体力', '高潮', '内射'):
            m = re.search(key + r'\s*(-?\d+)', row)
            if m:
                out[key] = int(m.group(1))
        m = re.search(r'被动\s*Lv\.?\s*(\d+)', row)
        if m:
            out['被动'] = int(m.group(1))
        m = re.search(r'怀孕\s*(True|False|true|false)', row)
        if m:
            out['怀孕'] = m.group(1).lower() == 'true'
        return out
    return None


def _dialogue_rows(messages, target):
    """只留她本人这一拍的台词（同意态判定只读 dialogue/speaker==target）。"""
    out = []
    for m in messages or ():
        if isinstance(m, dict) and m.get('kind') == 'dialogue' and m.get('speaker') == target:
            out.append({'kind': 'dialogue', 'speaker': target, 'text': str(m.get('text') or '')})
    return out


def _recorded_delta(changes, target):
    for c in changes or ():
        if isinstance(c, dict) and c.get('attribute') == '好感' and c.get('target') == target:
            return int(c.get('delta') or 0)
    return None


def _intensity(tags):
    c = [t for t in (tags.get('shame_events') or []) if t.startswith('C烈度_')]
    return c[0] if c else ''


def cases_from_record(d, seq=None):
    """把一条 interaction 记录（dict）里的女主事件抽成卡（不含 expect）。

    返回 [(case_or_None, skip_reason)]；供黄金集构建器与 P2-3 影子模式共用。
    """
    out = []
    res = d.get('resolution') or {}
    if not res:
        return out
    if seq is None:
        seq = int(d.get('sequence') or 0)
    category = res.get('category') or 'A'
    bw = d.get('before_world') or {}
    intim = bw.get('intimate') or {}
    privacy = intim.get('privacy') or 'semi_open'
    intimate_active = bool(intim.get('scene_active'))
    panels = bw.get('panels') or []
    mind = bw.get('npc_mind') or {}
    settlement = d.get('settlement') or {}
    facts_all = (settlement.get('action_evidence') or {}).get('facts') or []
    changes = settlement.get('changes') or []
    messages = d.get('messages') or []
    events = res.get('events') or []
    targets = []
    for ev in events:
        t = ev.get('target')
        if t in HEROINES and t not in targets:
            targets.append(t)
    for tgt in targets:
        panel = _parse_panel(panels, tgt)
        if not panel:
            out.append((None, '%s: 无面板行' % tgt))
            continue
        raw = [{'group': ev.get('group'), 'target': tgt,
                'tags': list(ev.get('tags') or []),
                'evidence': str(ev.get('evidence') or '')}
               for ev in events if ev.get('target') == tgt and ev.get('group') in GROUPS]
        case = {
            'kind': 'case',
            'id': 'seq%03d-%s' % (seq, tgt),
            'seq': seq,
            'target': tgt,
            'category': category,
            'privacy': privacy,
            'intimate_active': intimate_active,
            'panel': panel,
            'resentment': int(((mind.get(tgt) or {}).get('resentment') or 0)),
            'messages': _dialogue_rows(messages, tgt),
            'facts': [dict(f) for f in facts_all if isinstance(f, dict) and f.get('heroine') == tgt],
            'raw_events': raw,
        }
        rec = _recorded_delta(changes, tgt)
        if rec is not None:
            case['recorded_delta'] = rec
        out.append((case, None))
    return out


def extract_cases(interaction_dir=INTERACTION_DIR):
    """扫描已落盘回合，返回 (cases, stats)。卡片按 (seq, target) 去重。"""
    cases = []
    stats = {'files': 0, 'with_resolution': 0, 'skipped': []}
    for path in sorted(Path(interaction_dir).glob('*.json')):
        if path.name == 'playback.json':
            continue
        try:
            d = json.loads(path.read_text(encoding='utf-8'))
        except Exception as exc:  # 坏文件跳过，不中断
            stats['skipped'].append((path.name, 'json: %s' % exc))
            continue
        if not isinstance(d, dict):
            continue
        stats['files'] += 1
        if not (d.get('resolution') or {}):
            continue
        stats['with_resolution'] += 1
        seq = int(d.get('sequence') or 0) or int(path.stem or 0)
        for case, skip in cases_from_record(d, seq):
            if case is None:
                stats['skipped'].append((path.name, skip))
            else:
                cases.append(case)
    stats['cases'] = len(cases)
    return cases, stats


def build(interaction_dir=INTERACTION_DIR, out_path=GOLDEN_PATH, policy='v2'):
    cases, stats = extract_cases(interaction_dir)
    seen = set()
    for case in cases:
        if case['id'] in seen:
            raise SystemExit('重复卡 id: %s' % case['id'])
        seen.add(case['id'])
        r = replay_case(case, policy)
        tags = r['tags']
        case['expect'] = {
            'intensity': _intensity(tags),
            'consent': r['consent'],
            'blocked_rank': r['blocked_rank'],
            'tags': tags,
            'delta': r['delta'],
            'delta_range': [r['delta'] - 1, r['delta'] + 1],
        }
    meta = {
        'kind': 'meta',
        'dataset': 'settlement_golden',
        'version': 1,
        'policy': policy,
        'cases': len(cases),
        'source': 'interaction snapshots (copied, de-identified)',
        'fields': 'id/seq/target/category/privacy/intimate_active/panel/resentment/messages/facts/raw_events/expect',
        'note': ('期望值为 build 时 replay_case(policy=%s) 现场跑出的快照基线；'
                 'recorded_delta 为当轮结算 changes 的好感 delta，仅参考。' % policy),
        'note_count': '已落盘回合中含女主事件的 (seq,target) 卡全部纳入，未人工增补（报告建议 60–100 条）。',
    }
    lines = [json.dumps(meta, ensure_ascii=False)]
    for case in cases:
        lines.append(json.dumps(case, ensure_ascii=False))
    out_path = Path(out_path)
    out_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return meta, stats, cases


def main(argv=None):
    ap = argparse.ArgumentParser(description='P2-1 黄金集构建器')
    ap.add_argument('--interaction-dir', default=str(INTERACTION_DIR))
    ap.add_argument('--out', default=str(GOLDEN_PATH))
    ap.add_argument('--policy', default='v2', choices=('v1', 'v2'))
    args = ap.parse_args(argv)
    meta, stats, cases = build(args.interaction_dir, args.out, args.policy)
    print('写入 %s：%d 张卡（扫描 %d 个回合文件，%d 个有 resolution）'
          % (args.out, meta['cases'], stats['files'], stats['with_resolution']))
    if stats['skipped']:
        print('跳过 %d 条：' % len(stats['skipped']))
        for row in stats['skipped'][:10]:
            print('  ', row)
    by_t = {}
    for c in cases:
        by_t[c['target']] = by_t.get(c['target'], 0) + 1
    print('按女主：', by_t)
    consents = {}
    for c in cases:
        s = c['expect']['consent'] or '(无接触)'
        consents[s] = consents.get(s, 0) + 1
    print('同意态分布：', consents)
    return 0


if __name__ == '__main__':
    sys.exit(main())

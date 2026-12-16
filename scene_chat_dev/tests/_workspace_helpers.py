"""Shared isolated-workspace test helpers (Schema v3)."""
import pathlib
import shutil
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import interaction_runtime as ir
import story_progression as sp
import 存档清理器 as cleaner


def reset_clean_save(tmp):
    for rel in ('存档/save_state.json', '存档/memory_store.json', '存档/四层记忆.json', '存档/近期演播.json', '存档/次要NPC名册.txt'):
        p = tmp / rel
        if p.exists():
            p.unlink()
    for rel, content in cleaner.TEMPLATES.items():
        p = tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding='utf-8')
    (tmp / 'data.json').write_text('{}', encoding='utf-8')
    rt = tmp / '.round-runtime'
    if rt.exists():
        shutil.rmtree(rt)


def make_isolated_workspace():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='story-v3-test-'))
    for rel in (
        'save_store.py',
        'injection_core.py',
        'round_runtime.py',
        'interaction_runtime.py',
        'story_progression.py',
        'story_compiler.py',
        'story_service.py',
        'voice_director.py',
        'relationship_query.py',
        '存档清理器.py',
        '存档开局随机盲盒.py',
    ):
        src = REPO / rel
        if src.is_file():
            shutil.copy2(src, tmp / rel)
    shutil.copytree(REPO / 'txt文件', tmp / 'txt文件')
    (tmp / '存档').mkdir(parents=True, exist_ok=True)
    reset_clean_save(tmp)
    return tmp


def complete_current_playback(svc):
    files = svc.store._files()
    row = ir.segment(svc.root, files)
    if row is not None:
        prog = ir.playback(svc.root, row)
        total = len(row.get('messages') or [])
        for step in range(prog['revealed'] + 1, total + 1):
            ir.update_playback(svc.store, row, step, False)
        if not prog['completed']:
            ir.update_playback(svc.store, row, total, True)


def run_action_turn(svc, *, text, option_id='A', category='A', messages, clock,
                    events=None, sleep=None, operation=None, intel_used=None,
                    conditions=None, req_id='act-1'):
    """Submit a full schema_version=3 action turn through real sp.create reservation + RoundStore.submit."""
    complete_current_playback(svc)
    snap = svc.interaction_snapshot()
    files = svc.store._files()
    row = ir.segment(svc.root, files)
    selection = {'segment_id': row['id'] if row else '', 'option_id': option_id}
    action_text = text
    if row and option_id in ('A', 'B', 'C'):
        for opt in (row.get('decision') or {}).get('options', []):
            if opt['id'] == option_id:
                action_text = opt['text']
    sp.create(svc, {
        'request_id': req_id,
        'base_revision': snap['revision'],
        'save_epoch': snap['save_epoch'],
        'action': action_text,
        'entry_mode': ir.MODE,
        'operation': operation,
        'selection': selection,
        'model_key': None,
    })
    tasks_data = svc._read()
    job = tasks_data['jobs'][req_id]
    job['status'] = 'validating'
    svc._write(tasks_data)
    reservation = job['reservation']
    working_rev = job['working_revision']
    working_files = svc.store._files()

    if conditions is None:
        cast_now = ir.view(svc.store, working_files)['cast']
        conditions = {
            'intensity': category,
            'effective_progress': True,
            'scene': ir.view(svc.store, working_files)['location'],
            'npc': cast_now[0] if cast_now else None,
            'action_changed': True,
            'stress_signals': 0,
            'breakout_triggered': [],
        }
    res_obj = {
        'category': category,
        'basis': '测试确定性结算依据',
        'clock': {'day': clock['day'], 'time': clock['time'], 'basis': '剧情自然推进'},
        'events': events or [],
        'memory': {'fact': '', 'transfers': {}, 'compact': ''},
        'conditions': conditions,
        'sleep': sleep or {'kind': 'none', 'start': None, 'evidence': ''},
        'task': None,
        'items': [],
    }
    if intel_used is not None:
        res_obj['intel_used'] = intel_used

    payload = {
        'schema_version': 3,
        'entry_mode': ir.MODE,
        'request_id': req_id,
        'base_revision': working_rev,
        'input': action_text,
        'messages': messages,
        'decision': {
            'prompt': '下一步怎么处理？',
            'options': [
                {'id': 'A', 'text': '聊些日常近况'},
                {'id': 'B', 'text': '顺手递过温水'},
                {'id': 'C', 'text': '进一步试探底线'},
            ],
        },
        'selection': selection,
        'operation': operation,
        'handoff': '',
        'resolution': res_obj,
        'audit': {
            'required_reads_verified': True,
            'origin': 'player_action' if operation else 'model',
            'reservation': reservation,
        },
    }
    return svc.store.submit(payload)

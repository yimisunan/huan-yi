# -*- coding: utf-8 -*-
"""停止本地服务后初始化新档与管理精简存档槽；--preview只读，默认留档槽，--list-backups/--restore回档，--recover恢复中断。"""

import argparse
from contextlib import contextmanager
from datetime import datetime
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import uuid

DEFAULT_ROOT = Path(__file__).resolve().parent
if str(DEFAULT_ROOT) not in sys.path:
    sys.path.insert(0, str(DEFAULT_ROOT))
import save_store

TX = '.round-runtime/reset-journal.json'
EPOCH = '.round-runtime/save-epoch.json'
BACKUPS = '.round-runtime/reset-backups'
SAVE_SLOTS = '.round-runtime/save-slots'
UNDO_STACK = '.round-runtime/undo-stack'
UNDO_PENDING = '.round-runtime/undo-pending'
MAX_UNDO_STEPS = 5
MAX_RESET_BACKUPS = 10
LEGACY_RETIRED_ROSTER = '存档/次要NPC名册.txt'
LEGACY_MEMORY_LAYERS = save_store.LEGACY_MEMORY_LAYERS_PATH

SLIM_SLOT_FILES = (
    save_store.SAVE_STATE_PATH,
    save_store.MEMORY_LAYERS_PATH,
    save_store.RECENT_PLAYBACK_PATH,
    save_store.PHONE_STORE_PATH,
    save_store.RENDERED_MEMORY_PATH,
    save_store.RENDERED_ITEMS_PATH,
    'data.json',
    '.round-runtime/state.json',
)
SLIM_SLOT_DIRS = (
    '.round-runtime/interaction',
)
UNDO_SNAPSHOT_FILES = (
    *SLIM_SLOT_FILES,
    '.round-runtime/interaction/playback.json',
)
_STORY_BLOB_RE = re.compile(
    r'[0-9a-f]{64}\.(?:context\.json|result\.txt|read-audit\.json|assembled\.json|delivery\.json|stage1\.json)'
)
_STORY_TMP_RE = re.compile(r'(?:(?:\.?[^\s/]+)?\.round-tmp-[^\s/]+|\.[^/\s]+\.(?:json\.)?tmp|\.[^/\s]+\.\d+\.\d+\.tmp)')
_SS_TMP_RE = re.compile(r'(?:\.?[^\s/]+)?\.ss-tmp-[^\s/]+')
_SLOT_ID_RE = re.compile(r'[A-Za-z0-9_-]{4,80}')
_TEMPLATE_PATHS = (
    save_store.SAVE_STATE_PATH,
    save_store.MEMORY_STORE_PATH,
    save_store.RECENT_PLAYBACK_PATH,
    save_store.PHONE_STORE_PATH,
    save_store.RENDERED_MEMORY_PATH,
    save_store.RENDERED_ITEMS_PATH,
)
_TEMPLATES_CACHE = None


def _initial_data_dict():
    return {
        'round': 0,
        'sceneTitle': '徐家主宅',
        'storyNodes': [],
        'presence': {
            '沈知韫': {'location': '徐家主宅', 'reason': '常住'},
            '徐念薇': {'location': '大学', 'reason': '工作日在大学'},
            '苏婉青': {'location': '市中心顶层公寓', 'reason': '常住'},
            '徐志北': {'location': '徐家主宅', 'reason': '常住'},
        },
        'state_version': 0,
    }


def _initial_templates():
    init_data = _initial_data_dict()
    state = save_store.default_state()
    layers = save_store.default_memory_store('', prologue_active=False)
    recent = save_store.default_recent()
    raw_map = save_store.render_bundle_bytes(state, layers, recent, data_dict=init_data)
    out = {k: v.decode('utf-8') for k, v in raw_map.items()}
    out[save_store.PHONE_STORE_PATH] = json.dumps(save_store.default_phone_store(), ensure_ascii=False, indent=2) + '\n'
    return out


def _get_templates():
    global _TEMPLATES_CACHE
    if _TEMPLATES_CACHE is None:
        _TEMPLATES_CACHE = _initial_templates()
    return _TEMPLATES_CACHE


def __getattr__(name):
    if name == 'TEMPLATES':
        return _get_templates()
    if name == 'INITIAL_GLOBAL_MEMORY':
        return _get_templates()[save_store.RENDERED_MEMORY_PATH]
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


def project_root(root):
    path = Path(root)
    if path.is_symlink():
        raise RuntimeError('项目目录不能是软链接')
    path = path.resolve()
    if not all((path / name).is_file() for name in ('injection_core.py', 'round_runtime.py')):
        raise RuntimeError('目标不是项目根目录，已停止')
    return path


def safe(root, relative):
    path = root / relative
    path.resolve().relative_to(root)
    for part in (path, *path.parents):
        if part == root:
            break
        if part.is_symlink():
            raise RuntimeError('拒绝软链接路径：' + relative)
    return path


def inventory(root, relative):
    path = safe(root, relative)
    if not path.exists():
        return None
    if path.is_file():
        return {'kind': 'file', 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    if not path.is_dir():
        raise RuntimeError('不支持的文件类型：' + relative)
    digest = hashlib.sha256()
    for parent, dirs, files in os.walk(path, followlinks=False):
        dirs.sort()
        files.sort()
        for name in sorted(dirs + files):
            child = Path(parent) / name
            safe(root, child.relative_to(root).as_posix())
            if not child.is_file() and not child.is_dir():
                raise RuntimeError('目录含特殊文件：' + relative)
            digest.update(child.relative_to(path).as_posix().encode('utf-8') + b'\0')
            digest.update(b'D' if child.is_dir() else b'F' + child.read_bytes())
    return {'kind': 'dir', 'sha256': digest.hexdigest()}


def plan_reset(root):
    root = project_root(root)
    paths = list(_TEMPLATE_PATHS) + [
        'data.json',
        '.round-runtime/state.json',
        '.round-runtime/journal.json',
        '.round-runtime/shop-undo.json',
        EPOCH,
    ]
    for retired in (LEGACY_RETIRED_ROSTER, LEGACY_MEMORY_LAYERS):
        if safe(root, retired).exists():
            paths.append(retired)
    save_dir = safe(root, '存档')
    if save_dir.is_dir():
        for child in sorted(save_dir.iterdir()):
            if _SS_TMP_RE.fullmatch(child.name):
                paths.append(child.relative_to(root).as_posix())
    story = safe(root, '.round-runtime/story')
    if story.exists():
        for child in sorted(story.iterdir()):
            if (
                child.name in (
                    'tasks.json', 'shop_inquiries.json', 'persona-correction.json',
                    'pending-cluster.json', 'micro-beats.json', 'wager-tickets.json', 'phone-runtime.json',
                )
                or _STORY_BLOB_RE.fullmatch(child.name)
                or _STORY_TMP_RE.fullmatch(child.name)
            ):
                paths.append(child.relative_to(root).as_posix())
    runtime = safe(root, '.round-runtime')
    if runtime.exists():
        for child in sorted(runtime.glob('work-*')):
            if child.is_symlink() or child.is_dir():
                paths.append(child.relative_to(root).as_posix())
    paths.extend(['txt文件/.story-reading', '.round-runtime/interaction', '.scene-chat'])
    return [{'path': path, 'before': inventory(root, path),
             'action': '初始化' if path in _TEMPLATE_PATHS or path == 'data.json' else '新档标识' if path == EPOCH else '清理'} for path in paths]


def plan_undo_reset(root, last_seg_seq, restore_sources=()):
    """Incremental O(1) WAL plan for restore_latest_undo: only touches core files + segments with seq > last_seg_seq."""
    root = project_root(root)
    paths = list(_TEMPLATE_PATHS) + [
        'data.json',
        '.round-runtime/state.json',
        '.round-runtime/journal.json',
        '.round-runtime/shop-undo.json',
        EPOCH,
    ]
    for retired in (LEGACY_RETIRED_ROSTER, LEGACY_MEMORY_LAYERS):
        if safe(root, retired).exists():
            paths.append(retired)
    save_dir = safe(root, '存档')
    if save_dir.is_dir():
        for child in sorted(save_dir.iterdir()):
            if _SS_TMP_RE.fullmatch(child.name):
                paths.append(child.relative_to(root).as_posix())
    story = safe(root, '.round-runtime/story')
    if story.exists():
        for child in sorted(story.iterdir()):
            if (
                child.name in (
                    'tasks.json', 'shop_inquiries.json', 'persona-correction.json',
                    'pending-cluster.json', 'micro-beats.json', 'wager-tickets.json', 'phone-runtime.json',
                )
                or _STORY_BLOB_RE.fullmatch(child.name)
                or _STORY_TMP_RE.fullmatch(child.name)
            ):
                paths.append(child.relative_to(root).as_posix())
    runtime = safe(root, '.round-runtime')
    if runtime.exists():
        for child in sorted(runtime.glob('work-*')):
            if child.is_symlink() or child.is_dir():
                paths.append(child.relative_to(root).as_posix())
    paths.extend(['txt文件/.story-reading', '.scene-chat'])
    inter_dir = safe(root, '.round-runtime/interaction')
    if inter_dir.is_dir():
        pb_rel = '.round-runtime/interaction/playback.json'
        if (inter_dir / 'playback.json').exists() or pb_rel in restore_sources:
            paths.append(pb_rel)
        for child in sorted(inter_dir.iterdir()):
            cname = child.name
            if len(cname) == 17 and cname.endswith('.json') and cname[:12].isdigit():
                if int(cname[:12]) > int(last_seg_seq or 0):
                    paths.append(f'.round-runtime/interaction/{cname}')
    elif '.round-runtime/interaction/playback.json' in restore_sources:
        paths.append('.round-runtime/interaction/playback.json')
    existing_set = set(paths)
    for rel in restore_sources:
        if rel not in existing_set:
            paths.append(rel)
            existing_set.add(rel)
    return [{'path': path, 'before': inventory(root, path),
             'action': '初始化' if path in _TEMPLATE_PATHS or path == 'data.json' else '新档标识' if path == EPOCH else '清理'} for path in paths]


def _effective_port(port=None):
    if port is not None:
        return int(port)
    env_p = os.environ.get('STORY_PORT', '').strip()
    if env_p.isdigit():
        return int(env_p)
    return 5000


def server_running(port=None):
    target_port = _effective_port(port)
    try:
        with socket.create_connection(('127.0.0.1', target_port), timeout=0.4):
            return True
    except (ConnectionRefusedError, TimeoutError):
        return False
    except OSError as exc:
        raise RuntimeError(f'无法确认本地服务已停止，请检查端口{target_port}') from exc


def _ensure_round_journal_recovered(root):
    journal_path = safe(root, '.round-runtime/journal.json')
    if not journal_path.exists():
        return
    import round_runtime as rr
    try:
        rr.RoundStore(root)._recover()
    except Exception as exc:
        raise RuntimeError('检测到未恢复的回合事务日志(.round-runtime/journal.json)，自动恢复失败，已中止操作：' + str(exc)) from exc
    if journal_path.exists():
        raise RuntimeError('检测到未恢复的回合事务日志(.round-runtime/journal.json)，已中止操作以防覆盖半写存档')


@contextmanager
def reset_lock(root, *, port=None, recover_round_journal=True):
    if server_running(port=port):
        raise RuntimeError('请先停止Pydroid3本地服务及Operit故事桥接，再运行清理器')
    import round_runtime as rr
    runtime = safe(root, '.round-runtime')
    runtime.mkdir(exist_ok=True)
    try:
        with rr.acquire_process_lock(root, timeout=0.0, conflict_message='回合正在提交，未清理任何存档'):
            if server_running(port=port):
                raise RuntimeError('本地服务仍在运行，未清理任何存档')
            if recover_round_journal:
                _ensure_round_journal_recovered(root)
            yield
    except rr.ConflictError as exc:
        raise RuntimeError(str(exc)) from exc


def sync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as exc:
        if exc.errno not in {errno.EINVAL, errno.ENOTSUP, errno.EBADF, errno.EACCES}:
            raise


def atomic(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.round-tmp-reset-' + uuid.uuid4().hex)
    try:
        with temp.open('xb') as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
        sync_dir(path.parent)
    finally:
        temp.unlink(missing_ok=True)


def write_json(path, data):
    atomic(path, (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


def remove(path):
    if path.is_symlink():
        raise RuntimeError('拒绝删除软链接：' + str(path))
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)
    sync_dir(path.parent)


def _fsync_file(path):
    try:
        with Path(path).open('rb') as handle:
            os.fsync(handle.fileno())
    except OSError as exc:
        if exc.errno not in {errno.EINVAL, errno.ENOTSUP, errno.EBADF, errno.EACCES}:
            raise


def copy_saved(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target)
        for parent, _, files in os.walk(target):
            for name in files:
                _fsync_file(Path(parent) / name)
            sync_dir(parent)
    else:
        shutil.copy2(source, target)
        _fsync_file(target)
    sync_dir(target.parent)


def _dir_size_bytes(path):
    total = 0
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    for parent, _, files in os.walk(path, followlinks=False):
        for fn in files:
            try:
                total += (Path(parent) / fn).stat().st_size
            except OSError:
                pass
    return total


def _read_json_schema_version(path):
    try:
        obj = json.loads(Path(path).read_text(encoding='utf-8'))
        if isinstance(obj, dict):
            return obj['version'] if type(obj.get('version')) is int else 0
    except Exception:
        return 0
    return 0


def _assert_restore_compatible(restore_sources, label='存档槽'):
    for key, version in ((save_store.SAVE_STATE_PATH, save_store.SAVE_SCHEMA_VERSION),
                         (save_store.MEMORY_STORE_PATH, save_store.MEMORY_SCHEMA_VERSION)):
        src = restore_sources.get(key)
        if src is None or _read_json_schema_version(src) != version:
            raise save_store.IncompatibleSaveVersionError(
                f'{label} 的 {key} 缺失或版本不符，需要{save_store.schema_label()}，无法还原')


def _summarize_save_state(st_obj, data_obj):
    rt = (st_obj.get('runtime') or {}) if isinstance(st_obj, dict) else {}
    clock = rt.get('clock') or ((data_obj.get('story_runtime') or {}).get('clock') if isinstance(data_obj, dict) else None) or {}
    presence = (st_obj.get('presence') or {}) if isinstance(st_obj, dict) else {}
    loc = (presence.get('徐志北') or {}).get('location') or (data_obj.get('sceneTitle') if isinstance(data_obj, dict) else '') or '徐家主宅'
    prologue = rt.get('prologue') or (data_obj.get('prologue') if isinstance(data_obj, dict) else None) or {}
    inter = (data_obj.get('interaction') or {}) if isinstance(data_obj, dict) else {}
    actions = max(int(rt.get('action_index') or 0), int(inter.get('actions') or 0))
    round_num = int(rt.get('memory_round') or (data_obj.get('round') if isinstance(data_obj, dict) else 0) or 1)
    panels = (st_obj.get('panels') or {}) if isinstance(st_obj, dict) else {}
    host_p = panels.get('系统宿主') or {}
    intl_p = (st_obj.get('intimate') or {}) if isinstance(st_obj, dict) else {}
    host_phys = intl_p.get('host_phys') if isinstance(intl_p.get('host_phys'), dict) else {}
    vig_obj = (st_obj.get('vigilance') or {}) if isinstance(st_obj, dict) else {}
    vig_targets = vig_obj.get('目标') if isinstance(vig_obj.get('目标'), dict) else {}
    max_vig = max((int((t or {}).get('警惕', 0) or 0) for t in vig_targets.values() if isinstance(t, dict)), default=0)
    schema_ver = int(st_obj.get('version') or 0) if isinstance(st_obj, dict) else 0
    incompat = (schema_ver != save_store.SAVE_SCHEMA_VERSION)
    panel_summary = {
        'host': {
            '体力': int(host_p.get('体力', 100) or 0),
            '亲密耐力': int(host_phys.get('vigor', 100) if host_phys.get('vigor') is not None else 100),
            '积分': int(host_p.get('积分', 0) or 0),
            '魅力': int(host_p.get('魅力', 70) or 70),
            '商业嗅觉': int(host_p.get('商业嗅觉', 0) or 0),
            '私密珍藏': len(intl_p.get('keepsakes') or []),
        },
        'heroines': {
            h: {
                '好感': int((panels.get(h) or {}).get('好感', 0) or 0),
                '羞耻': int((panels.get(h) or {}).get('羞耻', 100) or 0),
                '堕落': int((panels.get(h) or {}).get('堕落', 0) or 0),
            }
            for h in save_store.HEROINES
        },
        'vigilance': {
            '位置': str(vig_obj.get('位置') or '外地'),
            '最高警惕': max_vig,
        },
    }
    return {
        'schema_version': schema_ver,
        'incompatible': incompat,
        'round': round_num,
        'day': int(clock.get('day') or 1),
        'time': str(clock.get('time') or ''),
        'weekday': str(rt.get('weekday') or prologue.get('weekday') or ''),
        'location': str(loc),
        'prologue_title': str(prologue.get('title') or ''),
        'scenario_id': str(prologue.get('scenario_id') or ''),
        'actions': actions,
        'panel_summary': panel_summary,
    }


def current_save_summary(root):
    root = project_root(root)
    st_obj = {}
    data_obj = {}
    try:
        st_obj, _, _ = save_store.load_bundle(root)
    except Exception:
        # Allow summary extraction even when inspecting a legacy v<3 save before reset
        ss_path = safe(root, save_store.SAVE_STATE_PATH)
        if ss_path.is_file():
            try:
                raw_obj = json.loads(ss_path.read_text(encoding='utf-8'))
                if isinstance(raw_obj, dict):
                    st_obj = raw_obj
            except Exception:
                st_obj = {}
    data_path = safe(root, 'data.json')
    if data_path.is_file():
        try:
            data_obj = json.loads(data_path.read_text(encoding='utf-8'))
        except Exception:
            data_obj = {}
    summary = _summarize_save_state(st_obj, data_obj)
    versions = (_read_json_schema_version(safe(root, save_store.SAVE_STATE_PATH)),
                _read_json_schema_version(safe(root, save_store.MEMORY_STORE_PATH)))
    summary['incompatible'] = versions != (save_store.SAVE_SCHEMA_VERSION, save_store.MEMORY_SCHEMA_VERSION)
    return summary


def _prune_auto_slots(root, keep=MAX_RESET_BACKUPS, *, protected=None):
    slots_dir = safe(root, SAVE_SLOTS)
    if not slots_dir.is_dir():
        return
    auto_dirs = []
    for p in sorted(slots_dir.iterdir(), key=lambda item: item.name):
        if not p.is_dir() or p.is_symlink():
            continue
        meta_path = p / 'slot_meta.json'
        if not meta_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
        except Exception:
            continue
        if (p.name != protected and meta.get('kind') != 'manual' and not meta.get('incompatible')
                and meta.get('schema_version') == save_store.SAVE_SCHEMA_VERSION):
            auto_dirs.append(p)
    limit = max(0, keep - int(protected is not None))
    if len(auto_dirs) <= limit:
        return
    for old in auto_dirs[:len(auto_dirs) - limit]:
        try:
            shutil.rmtree(old)
        except OSError:
            pass
    sync_dir(slots_dir)


def create_save_slot(root, label='', kind='manual'):
    """Create a slim restorable save slot under .round-runtime/save-slots/<slot_id>/ (excludes bulky caches)."""
    root = project_root(root)
    if kind not in ('manual', 'auto_before_reset', 'auto_before_restore'):
        raise ValueError('存档槽类型无效')
    clean_label = re.sub(r'[\r\n]+', ' ', str(label or '')).strip()[:60]
    if not clean_label:
        clean_label = {
            'manual': '手动存档',
            'auto_before_reset': '重开新档前自动备份',
            'auto_before_restore': '回档前自动备份',
        }[kind]
    slot_id = datetime.now().strftime('%Y%m%d_%H%M%S_') + uuid.uuid4().hex[:8]
    slot_dir = safe(root, SAVE_SLOTS + '/' + slot_id)
    files_root = slot_dir / 'files'
    files_root.mkdir(parents=True, exist_ok=False)
    manifest = {}
    try:
        for rel in (*SLIM_SLOT_FILES, *SLIM_SLOT_DIRS):
            src = safe(root, rel)
            if not src.exists():
                continue
            inv = inventory(root, rel)
            dst = files_root / rel
            copy_saved(src, dst)
            if inventory(root, dst.relative_to(root).as_posix()) != inv:
                raise RuntimeError('存档槽备份校验失败：' + rel)
            manifest[rel] = inv
        summary = current_save_summary(root)
        meta = {
            'version': save_store.SAVE_SCHEMA_VERSION,
            'id': slot_id,
            'label': clean_label,
            'kind': kind,
            'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'size_bytes': _dir_size_bytes(files_root),
            'files_manifest': manifest,
            **summary,
        }
        write_json(slot_dir / 'slot_meta.json', meta)
    except BaseException:
        shutil.rmtree(slot_dir, ignore_errors=True)
        raise
    if kind != 'manual' and not summary['incompatible']:
        _prune_auto_slots(root, protected=slot_id)
    return {k: v for k, v in meta.items() if k != 'files_manifest'}


def _inspect_legacy_backup(root, backup_dir):
    manifest_path = backup_dir / 'manifest.json'
    if not manifest_path.is_file():
        return None
    try:
        rec = json.loads(manifest_path.read_text(encoding='utf-8'))
    except Exception:
        return None
    entries = rec.get('entries') or []
    st_obj = {}
    data_obj = {}
    for idx, item in enumerate(entries):
        if not isinstance(item, dict) or item.get('before') is None:
            continue
        p = item.get('path')
        saved = backup_dir / f'slot-{idx}'
        if not saved.is_file():
            continue
        if p == save_store.SAVE_STATE_PATH:
            try:
                st_obj = json.loads(saved.read_text(encoding='utf-8'))
            except Exception:
                pass
        elif p == 'data.json':
            try:
                data_obj = json.loads(saved.read_text(encoding='utf-8'))
            except Exception:
                pass
    summary = _summarize_save_state(st_obj, data_obj)
    ts_part = backup_dir.name[:15]
    try:
        created_at = datetime.strptime(ts_part, '%Y%m%d_%H%M%S').strftime('%Y-%m-%d %H:%M:%S')
    except ValueError:
        created_at = ts_part
    return {
        **summary,
        'version': 1,
        'id': backup_dir.name,
        'label': '历史重开备份（旧版不兼容）',
        'kind': 'auto_before_reset',
        'created_at': created_at,
        'size_bytes': _dir_size_bytes(backup_dir),
        'legacy': True,
        'incompatible': True,
        'incompatible_reason': f'旧版备份格式，当前需要{save_store.schema_label()}',
    }


def list_save_slots(root):
    """List slim save slots (.round-runtime/save-slots) plus legacy reset-backups (marked incompatible)."""
    root = project_root(root)
    results = []
    seen = set()
    slots_dir = safe(root, SAVE_SLOTS)
    if slots_dir.is_dir():
        for child in sorted(slots_dir.iterdir(), key=lambda p: p.name, reverse=True):
            if not child.is_dir() or child.is_symlink():
                continue
            meta_path = child / 'slot_meta.json'
            if not meta_path.is_file():
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding='utf-8'))
            except Exception:
                continue
            item = {k: v for k, v in meta.items() if k != 'files_manifest'}
            item['legacy'] = False
            ss_file = child / 'files' / save_store.SAVE_STATE_PATH
            ms_file = child / 'files' / save_store.MEMORY_STORE_PATH
            ss_ver = _read_json_schema_version(ss_file) if ss_file.is_file() else 0
            ms_ver = _read_json_schema_version(ms_file) if ms_file.is_file() else 0
            item['schema_version'] = ss_ver
            incompat = (ss_ver != save_store.SAVE_SCHEMA_VERSION) or (ms_ver != save_store.MEMORY_SCHEMA_VERSION)
            item['incompatible'] = bool(incompat)
            if incompat:
                item['incompatible_reason'] = f'档案为状态 v{ss_ver}、记忆 v{ms_ver}，需要{save_store.schema_label()}'
            results.append(item)
            seen.add(child.name)
    legacy_dir = safe(root, BACKUPS)
    if legacy_dir.is_dir():
        for child in sorted(legacy_dir.iterdir(), key=lambda p: p.name, reverse=True):
            if child.name in seen or not child.is_dir() or child.is_symlink():
                continue
            if not re.fullmatch(r'\d{8}_\d{6}_[0-9a-f]{32}', child.name):
                continue
            legacy_meta = _inspect_legacy_backup(root, child)
            if legacy_meta is not None:
                results.append(legacy_meta)
    results.sort(key=lambda item: (str(item.get('created_at') or ''), str(item.get('id') or '')), reverse=True)
    return results


def _resolve_slot_location(root, slot_id):
    if not isinstance(slot_id, str) or not _SLOT_ID_RE.fullmatch(slot_id):
        raise ValueError('存档槽编号无效')
    slim_dir = safe(root, SAVE_SLOTS + '/' + slot_id)
    if slim_dir.is_dir() and (slim_dir / 'slot_meta.json').is_file():
        return 'slim', slim_dir
    legacy_dir = safe(root, BACKUPS + '/' + slot_id)
    if legacy_dir.is_dir() and (legacy_dir / 'manifest.json').is_file():
        return 'legacy', legacy_dir
    raise ValueError('未找到指定存档槽：' + slot_id)


def delete_save_slot(root, slot_id):
    root = project_root(root)
    _kind, slot_dir = _resolve_slot_location(root, slot_id)
    remove(slot_dir)
    return {'status': 'deleted', 'slot_id': slot_id}


def _ensure_valid_data_json(root, st, rc):
    data_path = safe(root, 'data.json')
    data_obj = None
    if data_path.is_file():
        try:
            parsed = json.loads(data_path.read_text(encoding='utf-8'))
            if isinstance(parsed, dict) and isinstance(parsed.get('presence'), dict):
                data_obj = parsed
        except Exception:
            data_obj = None
    if data_obj is not None:
        return data_obj
    rt = (st.get('runtime') or {}) if isinstance(st, dict) else {}
    presence = (st.get('presence') or {}) if isinstance(st, dict) else _initial_data_dict()['presence']
    loc = (presence.get('徐志北') or {}).get('location') or '徐家主宅'
    segs = (rc.get('segments') or []) if isinstance(rc, dict) else []
    last_seg = segs[-1] if segs and isinstance(segs[-1], dict) else None
    story_nodes = []
    if last_seg and isinstance(last_seg.get('messages'), list):
        for m in last_seg['messages']:
            if not isinstance(m, dict):
                continue
            node = {'type': 'dialogue' if m.get('kind') == 'dialogue' else 'narration', 'text': str(m.get('text') or '')}
            if m.get('kind') == 'dialogue' and m.get('speaker'):
                node['speaker'] = str(m['speaker'])
            story_nodes.append(node)
    rebuilt = {
        'round': int(rt.get('memory_round') or 0),
        'sceneTitle': str(loc),
        'storyNodes': story_nodes,
        'presence': presence,
        'state_version': int(rt.get('last_sequence') or 0),
    }
    if isinstance(rt.get('clock'), dict):
        rebuilt['story_runtime'] = {
            'version': 1,
            'clock': rt.get('clock'),
            'memory_round': int(rt.get('memory_round') or 0),
            'last_closed': int(rt.get('last_closed') or 0),
            'phase': str(rt.get('phase') or 'ready'),
            'item_recovered': int(rt.get('item_recovered') or 0),
            'action_index': int(rt.get('action_index') or 0),
            'closed_by': str(rt.get('closed_by') or ''),
        }
    if isinstance(rt.get('prologue'), dict) and rt.get('prologue'):
        rebuilt['prologue'] = rt['prologue']
    if last_seg:
        rebuilt['interaction'] = {
            'count': int(last_seg.get('count') or len(segs)),
            'actions': int(rt.get('action_index') or 0),
            'last_sequence': int(last_seg.get('sequence') or rt.get('last_sequence') or 0),
            'segment_id': str(last_seg.get('id') or rt.get('last_segment_id') or ''),
        }
    write_json(data_path, rebuilt)
    return rebuilt


def restore_save_slot(root, slot_id, *, auto_backup_current=True, request_id=None):
    """Atomically restore a slim save slot (or legacy backup) and rotate save_epoch."""
    root = project_root(root)
    if safe(root, TX).exists():
        raise RuntimeError('存在未完成清理，请先运行 --recover')
    _ensure_round_journal_recovered(root)
    slot_kind, slot_dir = _resolve_slot_location(root, slot_id)

    restore_sources = {}
    if slot_kind == 'slim':
        meta = json.loads((slot_dir / 'slot_meta.json').read_text(encoding='utf-8'))
        manifest = meta.get('files_manifest') or {}
        files_root = slot_dir / 'files'
        for rel, expected_inv in manifest.items():
            if rel not in (*SLIM_SLOT_FILES, *SLIM_SLOT_DIRS):
                raise RuntimeError('存档槽含非法路径：' + rel)
            src = files_root / rel
            if not src.exists():
                raise RuntimeError('存档槽缺失文件：' + rel)
            rel_inside = src.relative_to(root).as_posix()
            if expected_inv is not None and inventory(root, rel_inside) != expected_inv:
                raise RuntimeError('存档槽校验和失败：' + rel)
            restore_sources[rel] = src
        if save_store.SAVE_STATE_PATH not in restore_sources and save_store.RENDERED_MEMORY_PATH not in restore_sources:
            raise RuntimeError('存档槽缺少核心存档文件')
        _assert_restore_compatible(restore_sources, label=f'存档槽({slot_id})')
    else:
        rec = json.loads((slot_dir / 'manifest.json').read_text(encoding='utf-8'))
        for idx, item in enumerate(rec.get('entries') or []):
            rel = item.get('path')
            if rel not in (*SLIM_SLOT_FILES, *SLIM_SLOT_DIRS) or item.get('before') is None:
                continue
            saved = slot_dir / f'slot-{idx}'
            if not saved.exists():
                raise RuntimeError('旧版备份缺少文件：' + rel)
            if inventory(root, saved.relative_to(root).as_posix()) != item['before']:
                raise RuntimeError('旧版备份校验和失败：' + rel)
            restore_sources[rel] = saved
        if save_store.SAVE_STATE_PATH not in restore_sources and save_store.RENDERED_MEMORY_PATH not in restore_sources:
            raise RuntimeError('旧版备份缺少核心存档文件')
        _assert_restore_compatible(restore_sources, label=f'旧版备份({slot_id})')

    auto_backup = None
    if auto_backup_current:
        try:
            auto_backup = create_save_slot(root, label='回档前自动备份', kind='auto_before_restore')
        except Exception as exc:
            raise RuntimeError('回档前自动备份失败，已中止回档以保护当前存档：' + str(exc)) from exc

    # 准备 WAL 事务回滚副本，确保回档中途崩溃或磁盘满时可原子恢复
    entries = plan_reset(root)
    existing_paths = {item['path'] for item in entries}
    for rel in restore_sources:
        if rel not in existing_paths:
            entries.append({'path': rel, 'before': inventory(root, rel)})
    ident = datetime.now().strftime('%Y%m%d_%H%M%S_') + uuid.uuid4().hex
    backup = safe(root, BACKUPS + '/' + ident)
    backup.mkdir(parents=True)
    record = {
        'version': 1,
        'id': ident,
        'phase': 'prepared',
        'keep_backup': False,
        'slim_slot_path': None,
        'post_commit': {'clear_undo': True},
        'entries': entries,
    }
    try:
        for index, item in enumerate(entries):
            if item['before'] is not None:
                saved_rel = BACKUPS + '/' + ident + '/slot-' + str(index)
                copy_saved(safe(root, item['path']), safe(root, saved_rel))
                if inventory(root, saved_rel) != item['before']:
                    raise RuntimeError('回档前事务快照不完整，已中止回档')
        for item in entries:
            if inventory(root, item['path']) != item['before']:
                raise RuntimeError('回档前文件发生变化，已中止回档')
        write_json(backup / 'manifest.json', record)
        write_json(safe(root, TX), record)
    except BaseException:
        if not safe(root, TX).exists():
            shutil.rmtree(backup, ignore_errors=True)
        raise

    new_epoch = uuid.uuid4().hex
    try:
        # 清理全部运行时临时与过时缓存，避免旧任务/旧预览污染回档后的存档
        for item in entries:
            rel = item['path']
            if rel in restore_sources or rel == EPOCH:
                continue
            target = safe(root, rel)
            if target.exists():
                remove(target)

        # 写回存档槽内全部核心文件与目录
        for rel, src in restore_sources.items():
            dst = safe(root, rel)
            if src.is_file():
                if dst.is_dir():
                    remove(dst)
                atomic(dst, src.read_bytes())
            else:
                if dst.exists():
                    remove(dst)
                copy_saved(src, dst)

        # 若存档槽仅含 JSON（或需同步单向渲染），确认 bundle 一致并补全缺失的 .txt / data.json
        st, ly, rc = save_store.load_bundle(root)
        data_obj = _ensure_valid_data_json(root, st, rc)
        save_store.save_bundle(root, st, ly, rc, data_dict=data_obj)

        write_json(safe(root, EPOCH), {'version': 1, 'epoch': new_epoch, 'request_id': request_id or f'restore-{slot_id}'})
        record['phase'] = 'committed'
        write_json(safe(root, TX), record)
    except BaseException:
        try:
            restore_record(root, read_record(root))
        except Exception as exc:
            raise RuntimeError('回档中断，恢复副本已保留；停止服务后运行 --recover') from exc
        raise
    finish_record(root, record)
    return {
        'status': 'restored',
        'slot_id': slot_id,
        'save_epoch': new_epoch,
        'auto_backup': auto_backup,
        'summary': current_save_summary(root),
    }


def _latest_interaction_seq(root):
    """O(N_filenames) scan without opening files to find max 12-digit interaction segment sequence."""
    inter_dir = safe(root, '.round-runtime/interaction')
    if not inter_dir.is_dir():
        return 0
    best = 0
    for child in inter_dir.iterdir():
        name = child.name
        if len(name) == 17 and name.endswith('.json') and name[:12].isdigit():
            val = int(name[:12])
            if val > best:
                best = val
    return best


def clear_undo_state(root):
    """Remove pending and committed undo snapshots when switching saves or starting a new game."""
    root = project_root(root)
    for rel in (UNDO_PENDING, UNDO_STACK):
        p = safe(root, rel)
        if p.exists():
            try:
                remove(p)
            except OSError:
                pass


def stage_undo_snapshot(root, key_hash, *, player_input='', selection=None, operation=None, current_round=0):
    """Capture an O(1) 8-file pre-turn snapshot into .round-runtime/undo-pending/<key_hash>/ before stamina deduction."""
    root = project_root(root)
    if not key_hash or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', str(key_hash)):
        raise ValueError('撤回暂存标识无效')
    pending_dir = safe(root, UNDO_PENDING + '/' + str(key_hash))
    if pending_dir.exists():
        shutil.rmtree(pending_dir, ignore_errors=True)
    files_root = pending_dir / 'files'
    files_root.mkdir(parents=True, exist_ok=True)
    manifest = {}
    try:
        for rel in UNDO_SNAPSHOT_FILES:
            src = safe(root, rel)
            if not src.is_file():
                continue
            inv = inventory(root, rel)
            copy_saved(src, files_root / rel)
            manifest[rel] = inv
        summary = current_save_summary(root)
        meta = {
            'version': 1,
            'key_hash': str(key_hash),
            'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'last_segment_seq': _latest_interaction_seq(root),
            'player_input': str(player_input or '')[:2000],
            'selection': selection if isinstance(selection, dict) else None,
            'operation': operation if isinstance(operation, dict) else None,
            'round': int(current_round or summary.get('round') or 0),
            'scene_title': str(summary.get('scene_title') or summary.get('location') or ''),
            'location': str(summary.get('location') or ''),
            'files_manifest': manifest,
        }
        write_json(pending_dir / 'undo_meta.json', meta)
        return {k: v for k, v in meta.items() if k != 'files_manifest'}
    except BaseException:
        shutil.rmtree(pending_dir, ignore_errors=True)
        raise


def discard_undo_pending(root, key_hash):
    root = project_root(root)
    if not key_hash or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', str(key_hash)):
        return
    p = safe(root, UNDO_PENDING + '/' + str(key_hash))
    if p.exists():
        shutil.rmtree(p, ignore_errors=True)


def _prune_undo_stack(root, keep=MAX_UNDO_STEPS):
    stack_dir = safe(root, UNDO_STACK)
    if not stack_dir.is_dir():
        return
    entries = sorted(
        (d for d in stack_dir.iterdir() if d.is_dir() and not d.is_symlink() and (d / 'undo_meta.json').is_file()),
        key=lambda p: p.name,
    )
    for old in entries[:-keep]:
        shutil.rmtree(old, ignore_errors=True)
    sync_dir(stack_dir)


def promote_undo_snapshot(root, key_hash):
    """Promote a staged pre-turn snapshot into .round-runtime/undo-stack/ right after commit (O(1) rename)."""
    root = project_root(root)
    if not key_hash or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', str(key_hash)):
        return None
    pending_dir = safe(root, UNDO_PENDING + '/' + str(key_hash))
    meta_path = pending_dir / 'undo_meta.json'
    if not pending_dir.is_dir() or not meta_path.is_file():
        return None
    stack_dir = safe(root, UNDO_STACK)
    stack_dir.mkdir(parents=True, exist_ok=True)
    undo_id = datetime.now().strftime('%Y%m%d_%H%M%S_') + f'{int(datetime.now().microsecond):06d}_' + uuid.uuid4().hex[:6]
    dst = stack_dir / undo_id
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    meta['id'] = undo_id
    write_json(meta_path, meta)
    os.replace(pending_dir, dst)
    sync_dir(stack_dir)
    _prune_undo_stack(root, MAX_UNDO_STEPS)
    return {k: v for k, v in meta.items() if k != 'files_manifest'}


def list_undo_snapshots(root):
    """List available undo steps (newest first), excluding files_manifest."""
    root = project_root(root)
    stack_dir = safe(root, UNDO_STACK)
    if not stack_dir.is_dir():
        return []
    out = []
    for child in sorted(stack_dir.iterdir(), key=lambda p: p.name, reverse=True):
        if not child.is_dir() or child.is_symlink():
            continue
        mp = child / 'undo_meta.json'
        if not mp.is_file():
            continue
        try:
            meta = json.loads(mp.read_text(encoding='utf-8'))
        except Exception:
            continue
        item = {k: v for k, v in meta.items() if k != 'files_manifest'}
        item['id'] = item.get('id') or child.name
        ss_file = child / 'files' / save_store.SAVE_STATE_PATH
        ms_file = child / 'files' / save_store.MEMORY_STORE_PATH
        ss_ver = _read_json_schema_version(ss_file) if ss_file.is_file() else 0
        ms_ver = _read_json_schema_version(ms_file) if ms_file.is_file() else 0
        item['schema_version'] = ss_ver
        incompat = (ss_ver != save_store.SAVE_SCHEMA_VERSION) or (ms_ver != save_store.MEMORY_SCHEMA_VERSION)
        item['incompatible'] = bool(incompat)
        if incompat:
            item['incompatible_reason'] = f'撤回快照为状态 v{ss_ver}、记忆 v{ms_ver}，需要{save_store.schema_label()}'
        out.append(item)
    return out


def restore_latest_undo(root, *, request_id=None):
    """Atomically roll back to the latest O(1) pre-turn undo snapshot under 2PC WAL and rotate save_epoch."""
    root = project_root(root)
    if safe(root, TX).exists():
        raise RuntimeError('存在未完成清理，请先运行 --recover')
    _ensure_round_journal_recovered(root)
    stack_dir = safe(root, UNDO_STACK)
    if not stack_dir.is_dir():
        raise ValueError('当前没有可撤回的上一幕')
    candidates = sorted(
        (d for d in stack_dir.iterdir() if d.is_dir() and not d.is_symlink() and (d / 'undo_meta.json').is_file()),
        key=lambda p: p.name,
        reverse=True,
    )
    if not candidates:
        raise ValueError('当前没有可撤回的上一幕')
    snap_dir = candidates[0]
    meta = json.loads((snap_dir / 'undo_meta.json').read_text(encoding='utf-8'))
    manifest = meta.get('files_manifest') or {}
    files_root = snap_dir / 'files'
    restore_sources = {}
    for rel, expected_inv in manifest.items():
        if rel not in UNDO_SNAPSHOT_FILES:
            raise RuntimeError('撤回快照含非法路径：' + rel)
        src = files_root / rel
        if not src.is_file():
            raise RuntimeError('撤回快照缺失文件：' + rel)
        if expected_inv is not None and inventory(root, src.relative_to(root).as_posix()) != expected_inv:
            raise RuntimeError('撤回快照校验和失败：' + rel)
        restore_sources[rel] = src
    if save_store.SAVE_STATE_PATH not in restore_sources and save_store.RENDERED_MEMORY_PATH not in restore_sources:
        raise RuntimeError('撤回快照缺少核心存档文件')
    _assert_restore_compatible(restore_sources, label=f'撤回快照({snap_dir.name})')
    last_seg_seq = int(meta.get('last_segment_seq') or 0)

    # Incremental O(1) 2PC WAL safeguard: only snapshots core files + newly added segments (seq > last_seg_seq) & playback.json.
    entries = plan_undo_reset(root, last_seg_seq, restore_sources)
    ident = datetime.now().strftime('%Y%m%d_%H%M%S_') + uuid.uuid4().hex
    backup = safe(root, BACKUPS + '/' + ident)
    backup.mkdir(parents=True)
    record = {
        'version': 1,
        'id': ident,
        'phase': 'prepared',
        'keep_backup': False,
        'slim_slot_path': None,
        'post_commit': {'consume_undo_dir': snap_dir.name, 'clear_undo_pending': True},
        'entries': entries,
    }
    try:
        for index, item in enumerate(entries):
            if item['before'] is not None:
                saved_rel = BACKUPS + '/' + ident + '/slot-' + str(index)
                copy_saved(safe(root, item['path']), safe(root, saved_rel))
                if inventory(root, saved_rel) != item['before']:
                    raise RuntimeError('撤回前事务快照不完整，已中止撤回')
        for item in entries:
            if inventory(root, item['path']) != item['before']:
                raise RuntimeError('撤回前文件发生变化，已中止撤回')
        write_json(backup / 'manifest.json', record)
        write_json(safe(root, TX), record)
    except BaseException:
        if not safe(root, TX).exists():
            shutil.rmtree(backup, ignore_errors=True)
        raise

    new_epoch = uuid.uuid4().hex
    try:
        # 1. Clear stale task blobs, reading caches, and journals while keeping historical interaction segments <= last_seg_seq
        for item in entries:
            rel = item['path']
            if rel in restore_sources or rel in (EPOCH, '.round-runtime/interaction'):
                continue
            target = safe(root, rel)
            if target.exists():
                remove(target)

        # 2. Trim only newly added interaction segment files with seq > last_seg_seq
        inter_dir = safe(root, '.round-runtime/interaction')
        if inter_dir.is_dir():
            for child in list(inter_dir.iterdir()):
                cname = child.name
                if len(cname) == 17 and cname.endswith('.json') and cname[:12].isdigit():
                    if int(cname[:12]) > last_seg_seq:
                        remove(child)
            if '.round-runtime/interaction/playback.json' not in restore_sources:
                pb = inter_dir / 'playback.json'
                if pb.exists():
                    remove(pb)

        # 3. Restore all 8 snapshot files atomically
        for rel, src in restore_sources.items():
            dst = safe(root, rel)
            if dst.is_dir():
                remove(dst)
            atomic(dst, src.read_bytes())

        # 4. Verify & re-sync P3 bundle views
        st, ly, rc = save_store.load_bundle(root)
        data_obj = _ensure_valid_data_json(root, st, rc)
        save_store.save_bundle(root, st, ly, rc, data_dict=data_obj)

        write_json(safe(root, EPOCH), {'version': 1, 'epoch': new_epoch, 'request_id': request_id or f'undo-{snap_dir.name}'})
        record['phase'] = 'committed'
        write_json(safe(root, TX), record)
    except BaseException:
        try:
            restore_record(root, read_record(root))
        except Exception as exc:
            raise RuntimeError('撤回中断，恢复副本已保留；停止服务后运行 --recover') from exc
        raise
    finish_record(root, record)
    remaining = list_undo_snapshots(root)
    return {
        'status': 'undone',
        'undo_id': meta.get('id') or snap_dir.name,
        'save_epoch': new_epoch,
        'restored_input': str(meta.get('player_input') or ''),
        'restored_selection': meta.get('selection'),
        'undo_remaining': len(remaining),
        'summary': current_save_summary(root),
    }


def read_record(root):
    record = json.loads(safe(root, TX).read_text(encoding='utf-8'))
    if not isinstance(record, dict) or record.get('version') != 1 or record.get('phase') not in ('prepared', 'committed'):
        raise RuntimeError('清理恢复记录无效，已保留现场')
    if not re.fullmatch(r'\d{8}_\d{6}_[0-9a-f]{32}', record.get('id', '')):
        raise RuntimeError('清理恢复目录无效')
    entries = record.get('entries')
    if (not isinstance(entries, list) or not entries
            or any(not isinstance(item, dict) or not isinstance(item.get('path'), str)
                   or 'before' not in item for item in entries)
            or len({item['path'] for item in entries}) != len(entries)
            or type(record.get('keep_backup')) is not bool):
        raise RuntimeError('清理恢复清单无效')
    for index, item in enumerate(entries):
        rel = item['path']
        allowed = rel in (
            *_TEMPLATE_PATHS, LEGACY_RETIRED_ROSTER, LEGACY_MEMORY_LAYERS, 'data.json',
            '.round-runtime/state.json', '.round-runtime/journal.json', '.round-runtime/shop-undo.json', EPOCH,
            '.round-runtime/story/tasks.json', '.round-runtime/story/shop_inquiries.json',
            '.round-runtime/story/persona-correction.json',
            '.round-runtime/story/pending-cluster.json', '.round-runtime/story/micro-beats.json',
            '.round-runtime/story/wager-tickets.json', '.round-runtime/story/phone-runtime.json',
            'txt文件/.story-reading', '.round-runtime/interaction', '.round-runtime/interaction/playback.json', '.scene-chat',
        )
        allowed = allowed or bool(re.fullmatch(r'\.round-runtime/interaction/\d{12}\.json', rel))
        allowed = allowed or bool(re.fullmatch(r'\.round-runtime/story/(?:' + _STORY_BLOB_RE.pattern + r')', rel))
        allowed = allowed or bool(re.fullmatch(r'\.round-runtime/story/(?:' + _STORY_TMP_RE.pattern + r')', rel))
        allowed = allowed or bool(re.fullmatch(r'存档/(?:' + _SS_TMP_RE.pattern + r')', rel))
        allowed = allowed or bool(re.fullmatch(r'\.round-runtime/work-[^/]+', rel))
        if not allowed:
            raise RuntimeError('恢复清单越出允许范围')
        safe(root, rel)
        if item['before'] is not None:
            saved = BACKUPS + '/' + record['id'] + '/slot-' + str(index)
            if inventory(root, saved) != item['before']:
                raise RuntimeError('恢复副本校验失败：' + rel)
    return record


def _apply_post_commit(root, record):
    if record.get('phase') != 'committed':
        return
    post = record.get('post_commit')
    if not isinstance(post, dict):
        return
    if post.get('clear_undo'):
        clear_undo_state(root)
        return
    consume_name = post.get('consume_undo_dir')
    if isinstance(consume_name, str) and _SLOT_ID_RE.fullmatch(consume_name):
        snap_path = safe(root, UNDO_STACK + '/' + consume_name)
        if snap_path.exists():
            shutil.rmtree(snap_path, ignore_errors=True)
    if post.get('clear_undo_pending'):
        pend_dir = safe(root, UNDO_PENDING)
        if pend_dir.exists():
            shutil.rmtree(pend_dir, ignore_errors=True)


def finish_record(root, record):
    _apply_post_commit(root, record)
    backup = safe(root, BACKUPS + '/' + record['id'])
    safe(root, TX).unlink()
    sync_dir(root / '.round-runtime')
    # 无论是否 keep_backup，均清理笨重的事务回滚工作副本（长期保留交由精简存档槽承载）
    if backup.exists():
        try:
            shutil.rmtree(backup)
        except OSError:
            print('清理已完成，但临时工作副本未能删除：' + str(backup))
    slot_path = record.get('slim_slot_path')
    if slot_path:
        return str(slot_path)
    return None


def restore_record(root, record):
    if record['phase'] == 'prepared':
        for index, item in enumerate(record['entries']):
            path = safe(root, item['path'])
            if item['before'] is None:
                if path.exists():
                    inventory(root, item['path'])
                    remove(path)
            else:
                saved = safe(root, BACKUPS + '/' + record['id'] + '/slot-' + str(index))
                if saved.is_file():
                    if path.is_dir():
                        inventory(root, item['path'])
                        remove(path)
                    atomic(path, saved.read_bytes())
                else:
                    if path.exists():
                        inventory(root, item['path'])
                        remove(path)
                    copy_saved(saved, path)
            if inventory(root, item['path']) != item['before']:
                raise RuntimeError('恢复结果核对失败：' + item['path'])
    return finish_record(root, record)


def recover(root=DEFAULT_ROOT, *, port=None):
    root = project_root(root)
    with reset_lock(root, port=port, recover_round_journal=False):
        if not safe(root, TX).exists():
            return {'status': 'nothing_to_recover'}
        record = read_record(root)
        backup = restore_record(root, record)
        return {'status': 'restored' if record['phase'] == 'prepared' else 'committed', 'backup': backup}


def reset(root=DEFAULT_ROOT, keep_backup=True, *, scenario_id=None, no_prologue=False, port=None, force_no_backup=False):
    root = project_root(root)
    with reset_lock(root, port=port):
        return _reset_files(root, keep_backup=keep_backup, scenario_id=scenario_id, no_prologue=no_prologue, force_no_backup=force_no_backup)


def _reset_files(root, keep_backup=True, request_id=None, scenario_id=None, no_prologue=False, reroll_only=False, force_no_backup=False):
    """Caller must hold the same RoundStore lock; CLI additionally requires stopped service."""
    if safe(root, TX).exists():
        raise RuntimeError('存在未完成清理，请先运行 --recover，再决定是否重置')
    _ensure_round_journal_recovered(root)
    if (reroll_only or (not keep_backup and not force_no_backup)) and any(safe(root, key).exists() for key in
                           (save_store.SAVE_STATE_PATH, save_store.MEMORY_STORE_PATH)):
        summary = current_save_summary(root)
        if summary['incompatible'] or summary['actions']:
            raise RuntimeError('当前档案需要先留档，禁止直接重摇')
    slim_slot = None
    if keep_backup and any(safe(root, key).exists() for key in SLIM_SLOT_FILES):
        try:
            slim_slot = create_save_slot(root, label='重开新档前自动备份', kind='auto_before_reset')
        except Exception as exc:
            raise RuntimeError('重开前自动备份失败，已中止重开以保护当前存档：' + str(exc)) from exc
    entries = plan_reset(root)
    ident = datetime.now().strftime('%Y%m%d_%H%M%S_') + uuid.uuid4().hex
    backup = safe(root, BACKUPS + '/' + ident)
    backup.mkdir(parents=True)
    record = {
        'version': 1,
        'id': ident,
        'phase': 'prepared',
        'keep_backup': bool(keep_backup),
        'slim_slot_path': str(safe(root, SAVE_SLOTS + '/' + slim_slot['id'])) if slim_slot else None,
        'post_commit': {'clear_undo': True},
        'entries': entries,
    }
    try:
        for index, item in enumerate(entries):
            if item['before'] is not None:
                saved_rel = BACKUPS + '/' + ident + '/slot-' + str(index)
                copy_saved(safe(root, item['path']), safe(root, saved_rel))
                if inventory(root, saved_rel) != item['before']:
                    raise RuntimeError('备份不完整，未开始清理')
        for item in entries:
            if inventory(root, item['path']) != item['before']:
                raise RuntimeError('备份期间文件已变化，未开始清理')
        write_json(backup / 'manifest.json', record)
        write_json(safe(root, TX), record)
    except BaseException:
        if not safe(root, TX).exists():
            shutil.rmtree(backup, ignore_errors=True)
        raise
    templates = _initial_templates()
    try:
        for item in entries:
            path = safe(root, item['path'])
            if item['path'] in templates:
                atomic(path, templates[item['path']].encode('utf-8'))
            elif item['path'] == 'data.json':
                write_json(path, _initial_data_dict())
            elif item['path'] == EPOCH:
                write_json(path, {'version': 1, 'epoch': uuid.uuid4().hex, 'request_id': request_id})
            elif path.exists():
                remove(path)
        for relative, content in templates.items():
            if safe(root, relative).read_text(encoding='utf-8') != content:
                raise RuntimeError('初始化内容核对失败')
        for item in entries:
            if item['path'] not in templates and item['path'] not in ('data.json', EPOCH) and safe(root, item['path']).exists():
                raise RuntimeError('旧档残留核对失败：' + item['path'])
        initial_data = json.loads(safe(root, 'data.json').read_text(encoding='utf-8'))
        if initial_data.get('round') != 0 or initial_data.get('storyNodes') != []:
            raise RuntimeError('新档起始快照无效')
        configuration = safe(root, 'txt文件/互动运行配置.json')
        if (not no_prologue) and configuration.is_file() and json.loads(configuration.read_text(encoding='utf-8')).get('resource', {}).get('scheme') == 'fixed_tiers':
            import importlib.util
            spec = importlib.util.spec_from_file_location('_registered_opening', root / '存档开局随机盲盒.py')
            opening = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(opening)
            chosen_sid = None if (not scenario_id or scenario_id == 'random') else scenario_id
            opening.initialize_prologue(root, request_id or 'reset-' + ident, scenario_id=chosen_sid)
            data = json.loads(safe(root, 'data.json').read_text(encoding='utf-8'))
            if not data.get('prologue') or not data.get('interaction', {}).get('segment_id'):
                raise RuntimeError('新档序幕未完整写入')
        record['phase'] = 'committed'
        write_json(safe(root, TX), record)
    except BaseException:
        try:
            restore_record(root, read_record(root))
        except Exception as exc:
            raise RuntimeError('清理中断，恢复副本已保留；停止服务后运行 --recover') from exc
        raise
    retained = finish_record(root, record)
    return {'status': 'reset', 'backup': retained, 'slot': slim_slot, 'entries': len(entries)}


def main(argv=None):
    parser = argparse.ArgumentParser(description='初始化新档、管理精简存档槽并清理旧回合恢复记录；先停止本地服务和故事桥接')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--preview', action='store_true', help='仅列出清理范围，不写文件')
    mode.add_argument('--recover', action='store_true', help='恢复未完成的清理事务')
    mode.add_argument('--list-backups', action='store_true', help='列出全部可回档存档槽与旧版备份')
    mode.add_argument('--restore', metavar='SLOT_ID', help='从指定存档槽原子回档（自动先留当前档备份）')
    backup_group = parser.add_mutually_exclusive_group()
    backup_group.add_argument('--backup', dest='backup', action='store_true', default=True, help='重开前自动留存精简存档槽（默认开启）')
    backup_group.add_argument('--no-backup', dest='backup', action='store_false', help='重开前不留旧档备份')
    parser.add_argument('--scenario', default=None, help='指定序幕场景ID（不传或 random 为盲盒随机）')
    parser.add_argument('--no-prologue', action='store_true', help='仅清空为空白初始档，不写入序幕')
    parser.add_argument('--port', type=int, default=None, help='本地服务检测端口（默认读取 STORY_PORT 或 5000）')
    parser.add_argument('-y', '--yes', action='store_true', help='跳过交互确认直接执行')
    args = parser.parse_args(argv)
    try:
        root = project_root(DEFAULT_ROOT)
        if args.list_backups:
            slots = list_save_slots(root)
            if not slots:
                print('当前暂无已保存的存档槽或历史备份。')
                return 0
            print(f'【深渊天平 · 可回档存档槽（共 {len(slots)} 个）】')
            for s in slots:
                tag = '手动' if s.get('kind') == 'manual' else ('旧版' if s.get('legacy') else '自动')
                kb = max(1, int(s.get('size_bytes') or 0) // 1024)
                print(
                    f"  {s['id']}  [{tag}] {s.get('label','')} | "
                    f"第{s.get('day',1)}天 {s.get('weekday','')} {s.get('time','')} · {s.get('location','')} "
                    f"(行动{s.get('actions',0)}次, {kb}KB)"
                )
            return 0
        if args.recover:
            print('恢复结果：', recover(root, port=args.port))
            return 0
        if args.restore:
            with reset_lock(root, port=args.port):
                res = restore_save_slot(root, args.restore, auto_backup_current=args.backup)
            print(f"✅ 已回档至存档槽：{res['slot_id']}（新档标识 {res['save_epoch'][:10]}…）")
            if res.get('auto_backup'):
                print(f"回档前自动备份：{res['auto_backup']['id']}")
            return 0
        print('【深渊天平 · 新档初始化】\n项目：' + str(root))
        for item in plan_reset(root):
            print('  ' + item['action'] + '：' + item['path'] + ('（不存在）' if item['before'] is None else ''))
        print('保留桥接密钥、语音配置、素材、规则、已有存档槽和历史日志。请先停止本地服务和故事桥接。')
        if args.preview:
            print('仅预览，未修改文件。')
            return 0
        print('本次' + ('自动留存精简存档槽（可随时回档）。' if args.backup else '不留旧档备份（--no-backup）。'))
        if not args.yes and input('确认初始化新档？输入 y 继续，其余取消 > ').strip().lower() != 'y':
            print('已取消，未清理存档。')
            return 0
        result = reset(
            root, args.backup, scenario_id=args.scenario, no_prologue=args.no_prologue,
            port=args.port, force_no_backup=(not args.backup),
        )
        print('✅ 新档初始化完成。重新启动本地服务和故事桥接，再刷新网页；无需手动删除data.json。')
        if result.get('slot'):
            print('旧档已存为精简存档槽：' + result['slot']['id'] + '（可用 --restore 回档）')
        return 0
    except (OSError, ValueError, RuntimeError, EOFError, KeyboardInterrupt) as exc:
        print('❌ 未完成：' + str(exc))
        return 1


if __name__ == '__main__':
    sys.exit(main())

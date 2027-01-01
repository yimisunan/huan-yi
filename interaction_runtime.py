"""Formal continuous interactions. Persistence is owned exclusively by RoundStore."""
import copy
import hashlib
import json
from pathlib import Path
import re
import secrets
import threading
import time
import urllib.parse
import round_runtime as rr
import save_store
import story_progression as sp
import story_compiler as sc
import voice_director as vd

READING_CACHE = 'txt文件/.story-reading'
READING_VERSION = 2


def _verified_lines(raw, result_text, begin=1, end=None):
    """Authenticate displayed lines in read_file_part receipts."""
    if not isinstance(result_text, str):
        raise ValueError('读取回执没有文本')
    lines = raw.decode('utf-8').splitlines()
    end = min(end if end is not None else len(lines), len(lines))
    if begin < 1 or end < begin:
        raise ValueError('读取回执范围无效')
    expected = '\n'.join(lines[begin - 1:end])
    if result_text == expected or result_text == expected + '\n':
        return list(range(begin, end + 1))
    clipped = re.search(r'\n\n\.\.\. \(file content truncated\) \.\.\.\s*\Z', result_text)
    payload = result_text[:clipped.start()].splitlines() if clipped else result_text.splitlines()
    numbered = []
    for position, line in enumerate(payload):
        match = re.match(r'^\s*(\d+)\|(?: (.*)|)$', line)
        if match:
            numbered.append((position, int(match.group(1)), match.group(2) or ''))
    if numbered:
        found = set()
        previous = begin - 1
        for position, number, text in numbered:
            if number < begin or number > end or number <= previous:
                raise ValueError('读取回执正文或行号与当前文件不符')
            previous = number
            expected_line = lines[number - 1]
            if text != expected_line:
                if (clipped and position == len(payload) - 1
                        and len(text) < len(expected_line) and expected_line.startswith(text)):
                    continue
                raise ValueError('读取回执正文或行号与当前文件不符')
            found.add(number)
        return sorted(found)
    raise ValueError('读取回执没有可核验的实际正文')

_DIGEST_LOCK = threading.Lock()
_DIGEST_CACHE = {}
_ALIAS_CACHE_LOCK = threading.RLock()
_ALIAS_CACHE = {}


def _build_reference_aliases(root):
    root = Path(root)
    view_p = root / 'txt文件/关系称谓查询.jsonl'
    src_p = root / 'txt文件/关系称谓库.json'
    sig = None
    try:
        st_v, st_s = view_p.stat(), src_p.stat()
        sig = (str(view_p.resolve()), st_v.st_mtime_ns, st_v.st_size, str(src_p.resolve()), st_s.st_mtime_ns, st_s.st_size)
        with _ALIAS_CACHE_LOCK:
            cached = _ALIAS_CACHE.get(sig)
        if cached is not None:
            return cached
    except OSError:
        sig = None
    rows = [json.loads(line) for line in view_p.read_text(encoding='utf-8').splitlines()]
    entities = json.loads(src_p.read_text(encoding='utf-8'))['entities']
    aliases = {}
    for name, entity in entities.items():
        if entity.get('status') == 'active':
            for alias in (name, entity.get('short', '')):
                if len(alias) >= 2:
                    aliases.setdefault(alias, set()).add(name)
    for row in rows:
        if row.get('speaker') != '徐志北':
            continue
        for occasion in row.get('occasions', {}).values():
            for target in occasion.get('targets', []):
                for candidate in target.get('address_candidates', []):
                    alias = candidate['text']
                    if candidate.get('kind') == 'kinship' and len(alias) >= 2:
                        aliases.setdefault(alias, set()).add(target['listener'])
    active_entities = {n for n, ent in entities.items() if ent.get('status') == 'active'}
    for canonical, extra_list in getattr(save_store, 'PERSON_REFERENCE_ALIASES', {}).items():
        if canonical not in active_entities:
            continue
        for alias in extra_list:
            if len(alias) >= 2:
                aliases.setdefault(alias, set()).add(canonical)
    frozen = tuple((alias, next(iter(names))) for alias, names in aliases.items() if len(names) == 1)
    if sig is not None:
        with _ALIAS_CACHE_LOCK:
            if len(_ALIAS_CACHE) >= 32:
                _ALIAS_CACHE.pop(next(iter(_ALIAS_CACHE)), None)
            _ALIAS_CACHE[sig] = frozen
    return frozen


def extract_references(root, text, history=()):
    """Resolve unambiguous character references from recent player inputs & surface speech (excluding thoughts/subtext)."""
    unique_aliases = _build_reference_aliases(root)
    inputs = [turn.get('input', '') for turn in (history or ())[-2:] if isinstance(turn, dict)] + [text or '']
    if history and isinstance(history[-1], dict):
        prev_msgs = history[-1].get('messages') or ()
        if isinstance(prev_msgs, list):
            for m in prev_msgs:
                if isinstance(m, dict) and m.get('kind') != 'thought' and isinstance(m.get('text'), str) and m['text']:
                    surface = re.sub(r'[｛{]([^｝}|｜]*)[｜|][^｝}]*[｝}]', r'\1', m['text'])
                    inputs.append(surface)
    found = {}
    for alias, name in unique_aliases:
        if any(alias in value for value in inputs):
            found.setdefault(name, []).append(alias)
    return [{'name': name, 'matched_aliases': sorted(set(hits)),
             'basis': 'relationship_entities_and_player_address_candidates'} for name, hits in sorted(found.items())]


def _collect_character_sources(root, cast, references=()):
    root = Path(root)
    names = [RULE, 'txt文件/知识库/角色类.json', 'txt文件/关系称谓查询.jsonl']
    result = {name: _cached_digest(root / name) for name in names}
    chars = json.loads((root / names[1]).read_text(encoding='utf-8'))['data']['entries']
    bodies = []
    for name in dict.fromkeys([*cast, *(r['name'] for r in references)]):
        found = [e['content'] for e in chars if '※索引key※ char.' + name in e.get('content', '')]
        if len(found) != 1:
            raise rr.RoundError('角色原文缺失或不唯一: ' + name)
        bodies.append({'key': 'char.' + name, 'body': found[0],
            'scope': 'present' if name in cast else 'referenced_background_not_shared_knowledge'})
    rows = [json.loads(row) for row in (root / names[2]).read_text(encoding='utf-8').splitlines()]
    relation_source = rows[0]['source']
    source_path = relation_source['path']
    source_hash = _cached_digest(root / source_path)
    if source_hash != relation_source['sha256']:
        raise rr.RoundError('称谓查询源指纹已过期，请先更新原查询源')
    result[source_path] = source_hash
    participants = set((*cast, '徐志北'))
    related = participants | {r['name'] for r in references}
    selected = [rows[0]]
    selected.extend(row for row in rows[1:] if
        (row.get('key', '').startswith('lore.知情.') and row.get('perspective') in participants) or
        (row.get('key', '').startswith('lore.称谓.') and row.get('speaker') in participants and
         (row.get('listener') is None or row.get('listener') in related or row.get('listener') in ('未明确', '在场众人'))))
    return result, bodies, selected


def _cached_digest(path):
    """Return SHA-256 hex digest cached by (abs_path, ino, mtime_ns, ctime_ns, size) for fast audit manifest building."""
    p = Path(path)
    st = p.stat()
    key = str(p)
    sig = (st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
    with _DIGEST_LOCK:
        hit = _DIGEST_CACHE.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1]
    digest = rr._digest(p.read_bytes())
    with _DIGEST_LOCK:
        if len(_DIGEST_CACHE) > 256:
            _DIGEST_CACHE.clear()
        _DIGEST_CACHE[key] = (sig, digest)
    return digest

MODE = 'live_interaction'
CONFIG = 'txt文件/互动运行配置.json'
ARCHIVE = '.round-runtime/interaction'
RULE = 'txt文件/场景交流规范.md'
PEOPLE = ('沈知韫', '苏婉青', '徐念薇')
PLAYBACK = ARCHIVE + '/playback.json'
LIVE_READ_TOOLS = ('read_file', 'read_file_full', 'read_file_part', 'file_info', 'grep_code')
OPTION_NAMES = {'A': '日常互动', 'B': '社交接触', 'C': '主动行为'}


def decision(value, valid_locations=None):
    rr._keys(value, {'prompt', 'options'}, 'decision', {'prompt', 'options'})
    rr._text(value['prompt'], 'decision.prompt', 300)
    options = value['options']
    if not isinstance(options, list) or len(options) != 3:
        raise rr.RoundError('decision.options须恰含A/B/C三个选项')
    for item, letter in zip(options, OPTION_NAMES):
        rr._keys(item, {'id', 'text', 'operation'}, 'decision.option', {'id', 'text'})
        if item['id'] != letter:
            raise rr.RoundError('选项必须按A/B/C排列且不重复')
        rr._text(item['text'], 'decision.option.text', 500)
        op = item.get('operation')
        if op is not None:
            rr._keys(op, {'code', 'destination', 'companions'}, 'decision.option.operation', {'code', 'destination'})
            if op['code'] != 'move_player' or not isinstance(op['destination'], str) or not op['destination'].strip():
                raise rr.RoundError('选项转场操作仅支持有效目的地的move_player')
            if valid_locations is not None and op['destination'] not in valid_locations:
                raise rr.RoundError('选项转场目的地未开放: ' + str(op['destination']))
            if 'companions' in op:
                comps = op['companions']
                if (not isinstance(comps, list) or not 1 <= len(comps) <= 4
                        or any((not isinstance(c, str) or not c.strip() or c.strip() == '徐志北') for c in comps)
                        or len({c.strip() for c in comps}) != len(comps)):
                    raise rr.RoundError('选项转场同行人须为1至4个不重复的有效角色名')
    if len({item['text'].strip() for item in options}) != 3:
        raise rr.RoundError('三个选项须为不同的可行动作')
    return copy.deepcopy(value)


def segment(root, files):
    raw_data = files.get('data.json')
    data = json.loads(raw_data) if raw_data else {}
    state = data.get('interaction', {}) if isinstance(data, dict) else {}
    seg_id = state.get('segment_id') or ''
    sequence = state.get('last_sequence')
    recent = None
    if not seg_id and raw_data is None:
        st, _, recent = save_store.load_bundle(root, files)
        seg_id = (st.get('runtime') or {}).get('last_segment_id') or ''
        sequence = (st.get('runtime') or {}).get('last_sequence') or 0
    if not seg_id:
        return None
    if type(sequence) is not int or sequence < 1:
        raise rr.RecoveryError('剧情段索引无效')
    archive_path = Path(root) / ARCHIVE / f'{sequence:012d}.json'
    if archive_path.is_file():
        row = rr.load_request(archive_path.read_text(encoding='utf-8'))
        if row.get('id') != seg_id or row.get('version') != 2:
            raise rr.RecoveryError('剧情段与当前存档不一致')
        return row
    if recent is None:
        _, _, recent = save_store.load_bundle(root, files)
    for item in reversed(recent.get('segments') or []):
        if isinstance(item, dict) and item.get('id') == seg_id and item.get('version') == 2:
            return copy.deepcopy(item)
    return None


def playback(root, row):
    if row is None:
        return {'segment_id': '', 'revealed': 0, 'total': 0, 'completed': True, 'bootstrap': True}
    path = Path(root) / PLAYBACK
    total = len(row['messages'])
    if path.is_file():
        value = rr.load_request(path.read_text(encoding='utf-8'))
    else:
        recent_path = Path(root) / save_store.RECENT_PLAYBACK_PATH
        value = None
        if recent_path.is_file():
            try:
                recent = json.loads(recent_path.read_text(encoding='utf-8'))
                pb = recent.get('playback') if isinstance(recent, dict) else None
                if isinstance(pb, dict) and pb.get('segment_id') == row['id']:
                    value = pb
            except ValueError:
                value = None
        if value is None:
            return {'version': 1, 'segment_id': row['id'], 'revealed': total, 'completed': True,
                    'total': total, 'bootstrap': False}
    if value.get('segment_id') != row['id']:
        raise rr.RecoveryError('剧情演播进度与当前段落不一致')
    if (value.get('version') != 1 or type(value.get('revealed')) is not int
            or not 0 <= value['revealed'] <= total or type(value.get('completed')) is not bool
            or (value['completed'] and value['revealed'] != total)):
        raise rr.RecoveryError('剧情演播进度无效')
    return {**value, 'total': total, 'bootstrap': False}


def selection(root, files, proposed, text, command=None, *, allow_handoff_drop=False, bypass_cluster=False, cluster_seal=False):
    row = segment(root, files)
    state = playback(root, row)
    if not bypass_cluster and not cluster_seal:
        try:
            import scene_cluster as scluster
            ep_path = Path(root) / '.round-runtime/save-epoch.json'
            cur_ep_sel = None
            if ep_path.is_file():
                try:
                    cur_ep_sel = str(json.loads(ep_path.read_text(encoding='utf-8')).get('epoch') or '') or None
                except Exception:
                    cur_ep_sel = None
            cl = scluster.load_cluster(root, save_epoch=cur_ep_sel)
            c_beat = scluster.latest_beat(cl)
            if c_beat is not None:
                row = c_beat
                state = {
                    'segment_id': c_beat['id'],
                    'revealed': int(c_beat.get('revealed') or 0),
                    'total': len(c_beat.get('messages') or []),
                    'completed': bool(c_beat.get('completed')),
                }
        except Exception:
            pass
    if proposed is None:
        if row is not None:
            raise rr.ConflictError('本段演播完成后须按当前抉择提交，旧输入不可绕过')
        return None  # Compatibility for pre-playback callers; the page uses BEGIN.
    rest_keys = {'rest_hours', 'rest_place'} if isinstance(proposed, dict) and proposed.get('option_id') == 'REST' else set()
    rr._keys(proposed, {'segment_id', 'option_id'} | rest_keys, 'selection', {'segment_id', 'option_id'})
    if cluster_seal:
        expected_id = str(row['id']) if row is not None else ''
        if proposed.get('segment_id') != expected_id or proposed.get('option_id') != 'CUSTOM':
            raise rr.ConflictError('场次落印抉择与当前段落不符，请刷新重试')
        return copy.deepcopy(proposed)
    if sp.enabled(root) and row is not None:
        if proposed['option_id']=='REST':
            if not state['completed'] or proposed['segment_id']!=row['id']:
                raise rr.ConflictError('请读完当前段落并提交休息')
            try:
                rest = sp.rest_intent(proposed)
            except rr.RoundError as exc:
                raise rr.ConflictError(str(exc)) from exc
            if text != sp.rest_action_text(rest['hours'], rest['home']):
                raise rr.ConflictError('休息行动须与所选时长一致')
            if rest['home']:
                if not (isinstance(command, dict) and command.get('code')=='move_player'
                        and command.get('destination')=='徐家主宅' and not command.get('companions')):
                    raise rr.ConflictError('回主宅休息须返回徐家主宅')
            elif command:
                raise rr.ConflictError('就地休息不能附带其他操作')
            if sp.state(root,files)['phase']!='resting' and sp.stamina(root,files)>=sp.cost_profile(root,files)['minimum']:
                raise rr.ConflictError('体力尚足，不需要休息')
            return copy.deepcopy(proposed)
        pure = sp.is_pause(text,command) or (proposed['option_id']=='CUSTOM' and sp.PURE_ITEM.fullmatch(text)
                and (not command or command.get('code')=='use_recovery_item'))
        if not pure and (sp.state(root,files)['phase']=='resting' or sp.stamina(root,files)<sp.cost_profile(root,files)['minimum']):
            raise rr.ConflictError('当前仅可暂停、恢复或休息')
    if row is None:
        if proposed != {'segment_id': '', 'option_id': 'BEGIN'} or text != '继续当前剧情' or command:
            raise rr.ConflictError('当前没有可消费的抉择，请从继续剧情开始')
    else:
        if not state['completed']:
            raise rr.ConflictError('本段剧情尚未演播完成')
        if proposed['segment_id'] != row['id'] or proposed['option_id'] not in (*OPTION_NAMES, 'CUSTOM'):
            raise rr.ConflictError('抉择已过期，请恢复当前段落')
        if proposed['option_id'] != 'CUSTOM':
            item = next(item for item in row['decision']['options'] if item['id'] == proposed['option_id'])
            expected_op = item.get('operation')
            op_ok = (command == expected_op) or (allow_handoff_drop and expected_op is not None and command is None)
            if item['text'] != text or not op_ok:
                raise rr.ConflictError('选项内容或转场操作与本段不一致，不允许替换原行动')
    return copy.deepcopy(proposed)


STORY_PREFS_PATH = '.round-runtime/story/prefs.json'
WORKER_RUNNERS = ('auto', 'agy', 'operit')


def normalize_worker_runner(value):
    val = str(value or '').strip().lower()
    return val if val in WORKER_RUNNERS else 'auto'
PERSONA_CORRECTION_PATH = '.round-runtime/story/persona-correction.json'


def load_story_prefs(root):
    """Load runtime story preferences (defaults: natural protagonist, standard director pacing, balanced anchor history, ask on drift, custom rules off)."""
    defaults = {
        'protagonist_style': 'natural',
        'director_pacing': 'standard',
        'anchor_history_mode': 'balanced',
        'drift_review_mode': 'ask',
        'voice_playback_enabled': True,
        'insight_thoughts_enabled': True,
        'custom_rules_enabled': False,
        'custom_rules_position': 'append',
        'custom_rules_text': '',
        'settlement_custom_rules_enabled': False,
        'settlement_custom_rules_aux_enabled': False,
        'settlement_custom_rules_position': 'append',
        'settlement_custom_rules_text': '',
        'daily_outfit_rotation_enabled': True,
        'heroine_auto_wear_gifted_enabled': True,
        'worker_runner': 'auto',
        'beat_density': 'theater',
        'settlement_cadence': 'cluster',
        'cluster_idle_seal': True,
        'scale_wager_enabled': True,
        'settlement_gate_hint': 'on',
    }
    p = Path(root) / STORY_PREFS_PATH
    if not p.is_file():
        return dict(defaults)
    try:
        raw = json.loads(p.read_text(encoding='utf-8'))
        if not isinstance(raw, dict):
            return dict(defaults)
        return {
            'protagonist_style': sc.normalize_protagonist_style(raw.get('protagonist_style', 'natural')),
            'director_pacing': sp.normalize_director_pacing(raw.get('director_pacing', 'standard')),
            'anchor_history_mode': sc.normalize_anchor_history_mode(raw.get('anchor_history_mode', 'balanced')),
            'drift_review_mode': sc.normalize_drift_review_mode(raw.get('drift_review_mode', 'ask')),
            'voice_playback_enabled': bool(raw.get('voice_playback_enabled', True)),
            'insight_thoughts_enabled': bool(raw.get('insight_thoughts_enabled', True)),
            'custom_rules_enabled': bool(raw.get('custom_rules_enabled', False)),
            'custom_rules_position': sc.normalize_custom_rules_position(raw.get('custom_rules_position', 'append')),
            'custom_rules_text': sc.normalize_custom_rules_text(raw.get('custom_rules_text', '')),
            'settlement_custom_rules_enabled': bool(raw.get('settlement_custom_rules_enabled', False)),
            'settlement_custom_rules_aux_enabled': bool(raw.get('settlement_custom_rules_aux_enabled', False)),
            'settlement_custom_rules_position': sc.normalize_custom_rules_position(raw.get('settlement_custom_rules_position', 'append')),
            'settlement_custom_rules_text': sc.normalize_custom_rules_text(raw.get('settlement_custom_rules_text', '')),
            'daily_outfit_rotation_enabled': bool(raw.get('daily_outfit_rotation_enabled', True)),
            'heroine_auto_wear_gifted_enabled': bool(raw.get('heroine_auto_wear_gifted_enabled', True)),
            'worker_runner': normalize_worker_runner(raw.get('worker_runner', 'auto')),
            'beat_density': sc.normalize_beat_density(raw.get('beat_density', 'theater')),
            'settlement_cadence': sc.normalize_settlement_cadence(raw.get('settlement_cadence', 'cluster')),
            'cluster_idle_seal': bool(raw.get('cluster_idle_seal', True)),
            'scale_wager_enabled': bool(raw.get('scale_wager_enabled', True)),
            'settlement_gate_hint': sc.normalize_gate_hint_mode(raw.get('settlement_gate_hint', 'on')),
        }
    except Exception:
        return dict(defaults)


def save_story_prefs(root, updates):
    """Persist validated runtime story preferences atomically."""
    if not isinstance(updates, dict):
        raise rr.RoundError('偏好设置须为对象')
    allowed_keys = {
        'protagonist_style', 'director_pacing', 'anchor_history_mode', 'drift_review_mode', 'voice_playback_enabled',
        'insight_thoughts_enabled',
        'custom_rules_enabled', 'custom_rules_position', 'custom_rules_text',
        'settlement_custom_rules_enabled', 'settlement_custom_rules_aux_enabled',
        'settlement_custom_rules_position', 'settlement_custom_rules_text',
        'daily_outfit_rotation_enabled', 'heroine_auto_wear_gifted_enabled', 'worker_runner',
        'beat_density', 'settlement_cadence', 'cluster_idle_seal', 'scale_wager_enabled',
        'settlement_gate_hint',
    }
    rr._keys(updates, allowed_keys, '偏好设置')
    cur = load_story_prefs(root)
    if 'protagonist_style' in updates:
        val = updates['protagonist_style']
        if val not in sc.PROTAGONIST_STYLES:
            raise rr.RoundError('主角戏份风格须为 natural、faithful 或 silent')
        cur['protagonist_style'] = val
    if 'beat_density' in updates:
        val = updates['beat_density']
        if val not in sc.BEAT_DENSITY_MODES:
            raise rr.RoundError('演播节拍须为 theater 或 novel')
        cur['beat_density'] = val
    if 'settlement_cadence' in updates:
        val = updates['settlement_cadence']
        if val not in sc.SETTLEMENT_CADENCE_MODES:
            raise rr.RoundError('结算节奏须为 cluster 或 per_turn')
        cur['settlement_cadence'] = val
    if 'cluster_idle_seal' in updates:
        val = updates['cluster_idle_seal']
        if type(val) is not bool:
            raise rr.RoundError('挂机静默落印开关须为布尔值')
        cur['cluster_idle_seal'] = val
    if 'scale_wager_enabled' in updates:
        val = updates['scale_wager_enabled']
        if type(val) is not bool:
            raise rr.RoundError('天平前置押注检定开关须为布尔值')
        cur['scale_wager_enabled'] = val
    if 'settlement_gate_hint' in updates:
        val = updates['settlement_gate_hint']
        if val not in sc.GATE_HINT_MODES:
            raise rr.RoundError('gate_hint 实验开关须为 off、ab 或 on')
        cur['settlement_gate_hint'] = val
    if 'director_pacing' in updates:
        val = updates['director_pacing']
        if val not in sp.DIRECTOR_PACING_MODES:
            raise rr.RoundError('女主意外节奏须为 slow、standard 或 frequent')
        cur['director_pacing'] = val
    if 'anchor_history_mode' in updates:
        val = updates['anchor_history_mode']
        if val not in sc.ANCHOR_HISTORY_MODES:
            raise rr.RoundError('开窗回溯模式须为 balanced 或 full')
        cur['anchor_history_mode'] = val
    if 'drift_review_mode' in updates:
        val = updates['drift_review_mode']
        if val not in sc.DRIFT_REVIEW_MODES:
            raise rr.RoundError('人设与暗线偏离处理须为 ask、auto_regen 或 soft_only')
        cur['drift_review_mode'] = val
    if 'voice_playback_enabled' in updates:
        val = updates['voice_playback_enabled']
        if type(val) is not bool:
            raise rr.RoundError('语音播放开关须为布尔值')
        cur['voice_playback_enabled'] = val
    if 'insight_thoughts_enabled' in updates:
        val = updates['insight_thoughts_enabled']
        if type(val) is not bool:
            raise rr.RoundError('心声显影开关须为布尔值')
        cur['insight_thoughts_enabled'] = val
    if 'settlement_custom_rules_aux_enabled' in updates:
        val = updates['settlement_custom_rules_aux_enabled']
        if type(val) is not bool:
            raise rr.RoundError('副模型旁路规则同步开关须为布尔值')
        cur['settlement_custom_rules_aux_enabled'] = val
    if 'daily_outfit_rotation_enabled' in updates:
        val = updates['daily_outfit_rotation_enabled']
        if type(val) is not bool:
            raise rr.RoundError('女主日常常服轮换开关须为布尔值')
        cur['daily_outfit_rotation_enabled'] = val
    if 'heroine_auto_wear_gifted_enabled' in updates:
        val = updates['heroine_auto_wear_gifted_enabled']
        if type(val) is not bool:
            raise rr.RoundError('女主主动挑穿赠衣开关须为布尔值')
        cur['heroine_auto_wear_gifted_enabled'] = val
    if 'worker_runner' in updates:
        val = updates['worker_runner']
        if val not in WORKER_RUNNERS:
            raise rr.RoundError('接单执行通道须为 auto、agy 或 operit')
        cur['worker_runner'] = val
    for prefix, label in (
        ('custom_rules', '主模型自定义系统提示词'),
        ('settlement_custom_rules', '副模型自定义系统提示词'),
    ):
        en_key = prefix + '_enabled'
        pos_key = prefix + '_position'
        txt_key = prefix + '_text'
        if en_key in updates:
            val = updates[en_key]
            if type(val) is not bool:
                raise rr.RoundError(f'{label}开关须为布尔值')
            cur[en_key] = val
        if pos_key in updates:
            val = updates[pos_key]
            if val not in sc.CUSTOM_RULES_POSITIONS:
                raise rr.RoundError(f'{label}注入位置须为 append、prepend 或 user_tail')
            cur[pos_key] = val
        if txt_key in updates:
            val = updates[txt_key]
            if not isinstance(val, str):
                raise rr.RoundError(f'{label}正文须为字符串')
            cur[txt_key] = sc.normalize_custom_rules_text(val)
    target = Path(root) / STORY_PREFS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    rr._atomic(target, rr._json(cur))
    return cur


def load_persona_correction(root, *, save_epoch=None):
    """Load pending one-shot soft persona correction matching save_epoch, or None."""
    p = Path(root) / PERSONA_CORRECTION_PATH
    if not p.is_file():
        return None
    try:
        raw = json.loads(p.read_text(encoding='utf-8'))
        if not isinstance(raw, dict):
            return None
        hint = str(raw.get('hint') or '').strip()
        if not hint:
            return None
        if save_epoch is not None and str(raw.get('save_epoch') or '') != str(save_epoch):
            return None
        return raw
    except Exception:
        return None


def save_persona_correction(root, *, save_epoch, hint, source_request_id=''):
    """Atomically store a one-shot next-turn Zone 2 persona/secret soft correction."""
    clean_hint = re.sub(r'[\r\n]+', ' ', str(hint or '')).strip()[:160]
    if not clean_hint:
        return None
    payload = {
        'save_epoch': str(save_epoch or ''),
        'hint': clean_hint,
        'source_request_id': str(source_request_id or ''),
        'created_at': time.time(),
    }
    target = Path(root) / PERSONA_CORRECTION_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    rr._atomic(target, rr._json(payload))
    return payload


def clear_persona_correction(root):
    """Remove any pending one-shot soft persona correction."""
    p = Path(root) / PERSONA_CORRECTION_PATH
    try:
        p.unlink(missing_ok=True)
    except OSError:
        pass


def update_playback(store, row, revealed, completed, *, allow_catchup=False):
    state = playback(store.root, row)
    rr._integer(revealed, 'revealed')
    if type(completed) is not bool or row is None:
        raise rr.RoundError('演播完成标记或段落无效')
    if revealed > state['total'] or (not allow_catchup and revealed > state['revealed'] + 1):
        raise rr.ConflictError('演播须逐节点推进，请先恢复当前进度')
    if completed and (revealed != state['total'] or state['revealed'] != state['total']):
        raise rr.ConflictError('最后节点尚未演播，不可提前完成')
    new = {'version': 1, 'segment_id': row['id'], 'revealed': max(revealed, state['revealed']),
           'completed': state['completed'] or completed}
    if any(new[key] != state.get(key) for key in new):
        store._write_playback(new)
    return playback(store.root, row)


def policy(root):
    value = rr.load_request((Path(root) / CONFIG).read_text(encoding='utf-8'))
    resource = value.get('resource', {})
    if resource.get('scheme') == 'fixed_tiers':
        return sp.config(root)
    if value.get('version') != 1 or resource.get('status') not in ('pending', 'active'):
        raise rr.RoundError('互动运行配置版本或资源政策无效')
    if not isinstance(value.get('locations'), list) or not all(isinstance(n, str) and n for n in value['locations']):
        raise rr.RoundError('登记地点配置无效')
    if resource['status'] == 'pending':
        if resource.get('base_cost') is not None or resource.get('action_costs') is not None:
            raise rr.RoundError('待定资源政策不得携带隐式默认成本')
    else:
        rr._keys(resource, {'status', 'version', 'attribute', 'base_cost', 'action_costs', 'recovery', 'limits'},
                 'resource', {'status', 'version', 'attribute', 'base_cost', 'action_costs'})
        rr._integer(resource['version'], 'resource.version', 1)
        if resource.get('recovery') is not None or resource.get('limits') is not None:
            raise rr.RoundError('恢复与上限规则尚未实现，不能静默启用')
        if resource['attribute'] not in ('体力', '积分'):
            raise rr.RoundError('资源属性仅支持宿主已登记的体力或积分')
        rr._integer(resource['base_cost'], 'base_cost', 1)
        rr._keys(resource['action_costs'], {'move_player', 'transfer_item'}, 'action_costs', {'move_player', 'transfer_item'})
        for name, cost in resource['action_costs'].items():
            rr._integer(cost, 'action_costs.' + name)
    return value


def quote(root, files, op):
    resource = policy(root)['resource']
    if resource['status'] == 'pending':
        return {'status': 'pending', 'total': None, 'policy_version': None}
    total = resource['base_cost'] + (resource['action_costs'][op['code']] if op else 0)
    engine = rr._engine(root, root)
    current = engine._read_attr_value(files[rr.FILES[0]].decode('utf-8'), '系统宿主', resource['attribute'])
    if current is None:
        raise rr.RoundError('正式存档缺少指定资源')
    if current < total:
        raise rr.RoundError('资源不足；本次交流和操作均未接受')
    return {'status': 'active', 'attribute': resource['attribute'], 'total': total,
            'before': current, 'after': current - total, 'policy_version': resource['version']}


def records(store):
    folder = store._path(ARCHIVE)
    return sorted(p for p in folder.glob('*.json') if re.fullmatch(r'\d{12}\.json', p.name))


def recent_rows_page(store, files=None, *, before=None, limit=10):
    """Lazily read only the exact paginated slice of history segments (O(limit) disk reads, not O(total))."""
    limit = max(1, int(limit or 10))
    recent_map = {}
    _, _, recent = save_store.load_bundle(store.root, files)
    for item in recent.get('segments') or []:
        if isinstance(item, dict) and isinstance(item.get('sequence'), int) and item['sequence'] >= 1:
            recent_map[item['sequence']] = item
    disk_map = {}
    for p in records(store):
        try:
            disk_map[int(p.stem)] = p
        except ValueError:
            continue
    all_seqs = sorted(set(recent_map.keys()) | set(disk_map.keys()))
    if before is not None:
        all_seqs = [seq for seq in all_seqs if seq < before]
    has_older = len(all_seqs) > limit
    page_seqs = all_seqs[-limit:]
    rows = []
    for seq in page_seqs:
        p = disk_map.get(seq)
        if p is not None:
            try:
                row = rr.load_request(p.read_text(encoding='utf-8'))
                rows.append((p, row))
                continue
            except Exception:
                pass
        if seq in recent_map:
            rows.append((None, copy.deepcopy(recent_map[seq])))
    return rows, has_older


def recent_rows_tail(store, files=None, *, limit=24):
    """O(1) tail reader for packet assembly: reads only the latest `limit` segments while keeping omitted older paths."""
    limit = max(1, int(limit or 24))
    recent_map = {}
    _, _, recent = save_store.load_bundle(store.root, files)
    for item in recent.get('segments') or []:
        if isinstance(item, dict) and isinstance(item.get('sequence'), int) and item['sequence'] >= 1:
            recent_map[item['sequence']] = item
    disk_map = {}
    for p in records(store):
        try:
            disk_map[int(p.stem)] = p
        except ValueError:
            continue
    all_seqs = sorted(set(recent_map.keys()) | set(disk_map.keys()))
    older_seqs = all_seqs[:-limit] if len(all_seqs) > limit else []
    tail_seqs = all_seqs[-limit:]
    older_paths = [disk_map[seq] for seq in older_seqs if seq in disk_map]
    rows = []
    for seq in tail_seqs:
        p = disk_map.get(seq)
        if p is not None:
            try:
                row = rr.load_request(p.read_text(encoding='utf-8'))
                rows.append((p, row))
                continue
            except Exception:
                pass
        if seq in recent_map:
            rows.append((None, copy.deepcopy(recent_map[seq])))
    return rows, older_paths


def parse_public_vigilance(memory_text, save_state=None):
    """Parse vigilance for frontend display (JSON-first with TXT fallback); STRICTLY hides 发现几率."""
    su_defected = save_store.su_cover_confirmed((save_state or {}).get('intel'))
    role_meta = {
        '苏婉青': ('妻子 · 反水掩护' if su_defected else '妻子 · 极敏', 1.5),
        '沈知韫': ('母亲 · 伦理盲区', 2.0),
        '徐念薇': ('承邺养妹 · 易掩护', 3.0),
        '徐志北': ('养弟 · 连带汇聚', 2.0),
    }

    def _build_row(who, v, d, reason):
        if d >= 3:
            stage, stage_label = 4, ('目击锁定' if d == 3 else '证据实锤')
        elif v >= 85:
            stage, stage_label = 4, '摊牌'
        elif v >= 65:
            stage, stage_label = 3, '紧盯'
        elif v >= 40:
            stage, stage_label = 2, '查岗'
        elif v >= 20:
            stage, stage_label = 1, '起疑'
        else:
            stage, stage_label = 0, '无察'
        r_label, decay_h = role_meta.get(who, ('受监视目标', 2.0))
        return {
            'name': who,
            'vigilance': v,
            'discovery': d,
            'reason': '' if (v == 0 and d == 0) else reason,
            'stage': stage,
            'stage_label': stage_label,
            'role_label': r_label,
            'decay_per_hour': decay_h,
        }

    pos_m = re.search(r'^徐承邺位置：([^\n]+)', memory_text or '', re.M)
    txt_position = pos_m.group(1).strip() if pos_m else '外地'
    txt_targets = []
    for m in re.finditer(
        r'^徐承邺_([^\n：:]+)[：:]\s*警惕\s*(\d+)\s*\|\s*发现\s*(\d+)(?:\s*\|\s*发现几率\s*\d+)?(?:\s*\|\s*动因[：:]\s*([^\n|]+))?',
        memory_text or '', re.M,
    ):
        who = m.group(1).strip()
        v = int(m.group(2))
        d = int(m.group(3))
        reason = (m.group(4) or '').strip()[:48]
        txt_targets.append(_build_row(who, v, d, reason))

    vig_json = (save_state or {}).get('vigilance') if isinstance(save_state, dict) else None
    if isinstance(vig_json, dict) and isinstance(vig_json.get('目标'), dict) and vig_json['目标']:
        position = str(vig_json.get('位置') or '外地').strip() or '外地'
        targets = []
        for who in save_store.VIGILANCE_TARGETS:
            t = vig_json['目标'].get(who)
            if not isinstance(t, dict):
                continue
            v = max(0, min(100, int(t.get('警惕', 0) or 0)))
            d = max(0, int(t.get('发现', 0) or 0))
            reason = str(t.get('动因') or t.get('reason') or '').strip()[:48]
            targets.append(_build_row(who, v, d, reason))
        json_has_data = bool(position != '外地' or any(r['vigilance'] > 0 or r['discovery'] > 0 or r['reason'] for r in targets))
        txt_has_data = bool(txt_position != '外地' or any(r['vigilance'] > 0 or r['discovery'] > 0 or r['reason'] for r in txt_targets))
        if targets and (json_has_data or not txt_has_data):
            return {'position': position, 'targets': targets}

    return {'position': txt_position, 'targets': txt_targets}


def scene_cast(presence, memory_text, location, *, state=None):
    """Authoritative on-stage speaker list; dynamically includes 徐承邺 when rolled into 徐家主宅 or 市中心顶层公寓."""
    cast = [n for n in PEOPLE if presence.get(n, {}).get('location') == location]
    xcy_loc = save_store.effective_npc_location(state, '徐承邺') if isinstance(state, dict) else ''
    if xcy_loc in ('徐家主宅', '市中心顶层公寓'):
        if xcy_loc == location and '徐承邺' not in cast:
            cast.append('徐承邺')
    elif location == '徐家主宅' and re.search(r'^徐承邺位置：\s*(?:徐家主宅|徐家住宅)\b', memory_text or '', re.M):
        if '徐承邺' not in cast:
            cast.append('徐承邺')
    elif location == '市中心顶层公寓' and re.search(r'^徐承邺位置：\s*市中心顶层公寓\b', memory_text or '', re.M):
        if '徐承邺' not in cast:
            cast.append('徐承邺')
    return cast


_VISUAL_EXT_PRIORITY = {'.webp': 7, '.avif': 6, '.jpg': 5, '.jpeg': 4, '.png': 3, '.gif': 2, '.svg': 1}
_SCENE_TIME_SLOTS = frozenset({'day', 'night', 'dawn', 'dusk'})
_VISUAL_ASSETS_CACHE = {}


def parse_micro_states(memory_text):
    """Read-only parser for 【当前激活微状态】 safe against legacy/partial files."""
    try:
        return rr._current_micro(memory_text or '')
    except Exception:
        return {name: {k: False for k in rr.MICRO_STATES} for name in rr.ROUND_NPCS}


def _visual_dir_sig(image_root):
    try:
        sig = [image_root.stat().st_mtime_ns]
        for entry in sorted(image_root.iterdir(), key=lambda p: p.name):
            if entry.name.startswith(('.', '_')) or not entry.is_dir():
                continue
            sig.append((entry.name, entry.stat().st_mtime_ns))
            for f in sorted(entry.iterdir(), key=lambda p: p.name):
                if f.name.startswith(('.', '_')) or not f.is_file():
                    continue
                fst = f.stat()
                sig.append((entry.name, f.name, fst.st_mtime_ns, fst.st_size))
        return tuple(sig)
    except OSError:
        return None


def scan_visual_assets(root):
    """Auto-discover scenes/ and character visual assets under txt文件/image/ (newest mtime wins across extensions)."""
    image_root = (Path(root) / 'txt文件' / 'image').resolve()
    scenes = {}
    characters = {}
    if not image_root.is_dir():
        return {'scenes': scenes, 'characters': characters}
    dir_sig = _visual_dir_sig(image_root)
    cache_key = str(image_root)
    cached = _VISUAL_ASSETS_CACHE.get(cache_key)
    if dir_sig is not None and cached and cached[0] == dir_sig:
        return copy.deepcopy(cached[1])

    def _pick(bucket, key, path, rel_parts):
        ext = path.suffix.lower()
        prio = _VISUAL_EXT_PRIORITY.get(ext, 0)
        if not prio:
            return
        try:
            st = path.stat()
        except OSError:
            return
        rank = (st.st_mtime_ns, prio)
        prev = bucket.get(key)
        if prev is None or rank > prev[0]:
            url = '/txt文件/image/' + '/'.join(urllib.parse.quote(p, safe='') for p in rel_parts) + f'?v={int(st.st_mtime)}'
            bucket[key] = (rank, url)

    scenes_dir = image_root / 'scenes'
    if scenes_dir.is_dir():
        scene_buckets = {}
        for f in sorted(scenes_dir.iterdir(), key=lambda p: p.name):
            if f.name.startswith(('.', '_')) or not f.is_file():
                continue
            stem = f.stem
            if '_' in stem:
                place, suffix = stem.rsplit('_', 1)
                slot = suffix.lower() if suffix.lower() in _SCENE_TIME_SLOTS else 'default'
                if slot == 'default':
                    place = stem
            else:
                place, slot = stem, 'default'
            place = place.strip()
            if not place:
                continue
            _pick(scene_buckets.setdefault(place, {}), slot, f, ('scenes', f.name))
        scenes = {place: {slot: pair[1] for slot, pair in slots.items()} for place, slots in scene_buckets.items()}

    for entry in sorted(image_root.iterdir(), key=lambda p: p.name):
        if entry.name.startswith(('.', '_')) or entry.name == 'scenes' or not entry.is_dir():
            continue
        char_bucket = {}
        for f in sorted(entry.iterdir(), key=lambda p: p.name):
            if f.name.startswith(('.', '_')) or not f.is_file():
                continue
            slot = f.stem.strip()
            if not slot:
                continue
            _pick(char_bucket, slot, f, (entry.name, f.name))
        if char_bucket:
            characters[entry.name] = {slot: pair[1] for slot, pair in char_bucket.items()}

    result = {'scenes': scenes, 'characters': characters}
    if dir_sig is not None:
        if len(_VISUAL_ASSETS_CACHE) >= 16:
            _VISUAL_ASSETS_CACHE.clear()
        _VISUAL_ASSETS_CACHE[cache_key] = (dir_sig, copy.deepcopy(result))
    return result


def _compute_tension_from_bundle(engine, bundle_state, char_name, *, cur_day=1, privacy='open_public', has_buff=None, resentment=None):
    """Read current tension for internal guidance only."""
    hp = (bundle_state.get('panels') or {}).get(char_name) or {}
    mind = (bundle_state.get('npc_mind') or {}).get(char_name) or {}
    intl = bundle_state.get('intimate') if isinstance(bundle_state.get('intimate'), dict) else {}
    res_val = max(0, int((mind.get('resentment', 0) if resentment is None else resentment) or 0))
    pm_turns = int(((intl.get('public_mask') or {}).get(char_name) or {}).get('turns') or 0) if isinstance(intl.get('public_mask'), dict) else 0
    adr_turns = int(((intl.get('adrenaline_window') or {}).get(char_name) or {}).get('turns') or 0) if isinstance(intl.get('adrenaline_window'), dict) else 0
    ctrl_map = intl.get('control') if isinstance(intl.get('control'), dict) else {}
    ctrl_val = ctrl_map.get(char_name)
    ac_val = max(0, min(100, int(((intl.get('acute_shame') or {}).get(char_name) or 0))))
    tipsy_t = max(0, int(((intl.get('tipsy_turns') or {}).get(char_name) or 0)))
    wd_turns = max(0, int((((intl.get('withdrawal_tracker') or {}).get(char_name) or {}).get('turns') or 0))) if isinstance(intl.get('withdrawal_tracker'), dict) else 0
    is_preg = bool(hp.get('怀孕'))
    try:
        preg_st = save_store.physiology_status(bundle_state, char_name, '徐志北')
    except Exception:
        preg_st = 'none'
    h_phase = ''
    if (not is_preg) and preg_st not in ('observed', 'confirmed') and hasattr(engine, 'determine_cycle_detail'):
        h_phase = str((engine.determine_cycle_detail(char_name, cur_day) or {}).get('hormone_phase') or '')
    if has_buff is None:
        try:
            cur_loc_tp = str(((bundle_state.get('presence') or {}).get('徐志北') or {}).get('location') or '')
            cur_sub_tp = str(intl.get('sub_location') or '')
            actor_b_tp = ((bundle_state.get('buffs') or {}).get('actors') or {}).get(char_name) or ()
            aura_tp, _ = engine.collect_passive_aura_map(bundle_state, active_cast=[char_name], location=cur_loc_tp, sub_location=cur_sub_tp)
            z_sens_tp = engine.collect_sensual_zone_level(bundle_state, location=cur_loc_tp, sub_location=cur_sub_tp)
            eff_has_buff = engine._sensual_buff_level(actor_b_tp, aroma_active=aura_tp.get(char_name, 0), zone_level=z_sens_tp) >= 1
        except Exception:
            eff_has_buff = False
    else:
        eff_has_buff = bool(has_buff)
    _mech_tp = bundle_state.get('mechanics') if isinstance(bundle_state.get('mechanics'), dict) else {}
    _ih_tp = intl.get('inter_heroine') if isinstance(intl.get('inter_heroine'), dict) else {}
    _room_tp = list(intl.get('present_actors') or ())
    _jealous_rival_tp = any(
        int(_ih_tp.get(f'{char_name}->{other}', 0) or 0) == 2
        for other in _room_tp if other in save_store.HEROINES and other != char_name
    )
    return engine.compute_tension_profile(
        char_name,
        cur_aff=hp.get('好感', 50),
        cur_shame=hp.get('羞耻', 100),
        cur_des=hp.get('欲望', 0),
        cur_dep=hp.get('堕落', 0),
        cur_passive=hp.get('被动', 0),
        cur_sta=hp.get('体力', 100),
        privacy=privacy,
        has_buff=eff_has_buff,
        resentment=res_val,
        public_mask_active=(pm_turns > 0),
        adrenaline_active=(adr_turns > 0),
        control=ctrl_val,
        acute_shame=ac_val,
        tipsy_active=(tipsy_t > 0),
        heavy_drunk=engine.is_heavy_drunk(bundle_state, char_name),
        withdrawal_active=(wd_turns > 0),
        hormone_phase=h_phase,
        has_social_insight=('social_insight' in (_mech_tp.get('host_skills') or ())),
        jealous_rival_in_room=_jealous_rival_tp,
    )


def project_physiology(effective_state, bundle_state, cast):
    # Use the intersection of the actual audience's knowledge in shared prompts.
    for h in save_store.HEROINES:
        statuses = {save_store.physiology_status(bundle_state,h,v) for v in [*cast,'徐志北']}
        public = 'none' if 'none' in statuses else ('observed' if 'observed' in statuses else 'confirmed')
        slot = effective_state['physiology'][h]
        slot['pregnancy_stage'] = public
        if public != 'confirmed' and (
            public == 'observed'
            or slot.get('cycle_phase') == '孕期停经'
            or bool(((bundle_state.get('panels') or {}).get(h) or {}).get('怀孕'))
        ):
            slot.update(
                cycle_phase='', hormone_phase='', hormone_short_tag='', hormone_hint='',
                cycle_day=0, days_to_ovulation=0, days_to_next_phase=0, next_hormone_phase='',
            )
    effective_state['panels'] = [re.sub(r'\s*\| 怀孕 (True|False)', '', line) for line in effective_state['panels']]


def physiology_timelines(state):
    day = int((state['runtime'].get('clock') or {}).get('day') or 1)
    mechanics, knowledge = [], {v:[] for v in save_store.PHYS_VIEWERS}
    for h, rows in state['mechanics']['physiology_history'].items():
        for row in rows:
            if row.get('viewer'):
                knowledge[row['viewer']].append(dict(who=h, **row))
            else:
                mechanics.append(dict(who=h, **row))
    for timeline in [mechanics, *knowledge.values()]:
        timeline.sort(key=lambda r:(r['day'], r['round'], r['seq']))
    return dict(day=day, mechanics=mechanics, knowledge=knowledge)


def _learning_display(plan, intl, name):
    # Only expose an anchored statement already visible in the player's recall.
    recent = []
    slots = (intl.get('body_feedback') or {}).get(name, {})
    for zone, row in plan.get('learning', {}).items():
        slot = slots.get(zone) or {}
        if slot.get('withdrawn'):
            row['withdrawn'] = True
            continue
        if not (slot.get('anchor_id') and slot.get('preference') and row.get('snippet')):
            continue
        for entry in row.get('history', []):
            if entry.get('text') == slot['preference']:
                recent.append((entry['round'], entry.get('message_index', 0), zone, entry['text']))
    if recent:
        turn, _, zone, text = max(recent)
        plan['recalled'] = dict(round=turn, zone=zone, text=text)


def _display_cost(cost, tier, parsed):
    if cost.get('kind') != 'action' or tier not in sp.COSTS:
        return None
    step = (cost.get('before_law') or {}).get(tier)
    price = (cost.get('tier_costs') or {}).get(tier)
    if step is None or price is None:
        return None
    guard = parsed.get('stamina_guard') or {}
    return dict(tier=tier, original=sp.COSTS[tier], before_law=step, quoted=price,
                floor=guard.get('floor') if guard.get('active') else None,
                entry=bool(guard.get('entry_turn')), protected=max(0, price-parsed['net']))


def build_schedule_radar(bundle_state, presence, clock, weekday, player_location):
    """Read-only deterministic schedule radar derived directly from sp.schedule_target (SSOT).

    Unified lightweight fog policy (shared by Phone Memo & World Map):
    - A heroine's future schedule clears when ANY of 4 conditions holds:
      1) 好感 >= 65; 2) 被动 >= Lv.1; 3) host skill `social_insight`;
      4) a live deployed video/audio device covers her current or home location.
    - While in fog, future slots[1..3] are strictly redacted to None and next_shift exposes no
      destination/time/in_min so neither Phone Memo nor World Map leaks unrevealed routines, and
      fog heroines are excluded from opportunity_windows.
    """
    if not weekday or weekday not in sp.WEEKDAYS or not isinstance(clock, dict):
        return None
    try:
        base_min = sp.minute(clock)
    except Exception:
        return None
    hhmm_now = base_min % 1440
    base_wd_idx = sp.WEEKDAYS.index(weekday)
    panels_dict = bundle_state.get('panels') or {}
    mech = bundle_state.get('mechanics') or {}
    has_social_insight = 'social_insight' in (mech.get('host_skills') or [])
    raw_arrivals = bundle_state.get('arrivals') if isinstance(bundle_state.get('arrivals'), dict) else {}
    arrivals_norm = save_store.normalize_arrivals_state(raw_arrivals)
    raw_pending = [e for e in (raw_arrivals.get('pending') or []) if isinstance(e, dict)]
    pending_arrivals = raw_pending if raw_pending else [e for e in (arrivals_norm.get('pending') or []) if isinstance(e, dict)]
    move_locks = arrivals_norm.get('move_locks') if isinstance(arrivals_norm.get('move_locks'), dict) else {}
    deployed_list = ((bundle_state.get('items') or {}).get('deployed') or [])
    live_cam_locs = {
        str(d.get('location') or '').strip()
        for d in deployed_list
        if isinstance(d, dict) and save_store.device_channel(d) in ('video', 'audio') and str(d.get('location') or '').strip()
    }
    home_loc_by_heroine = {'沈知韫': '徐家主宅', '苏婉青': '市中心顶层公寓', '徐念薇': '工作室'}

    offsets = [0, 60, 120, 180]
    slot_labels = []
    for off in offsets:
        tot = hhmm_now + off
        t_str = f'{(tot // 60) % 24:02d}:{tot % 60:02d}'
        slot_labels.append('当下 ' + t_str if off == 0 else f'+{off // 60}h {t_str}')

    def _eta_abs_min(entry):
        raw_eta = entry.get('eta') if isinstance(entry, dict) else None
        if isinstance(raw_eta, dict):
            try:
                return sp.minute(raw_eta)
            except Exception:
                return None
        if isinstance(raw_eta, int):
            return int(raw_eta)
        return None

    heroines_out = []
    slot_occupants = [{} for _ in offsets]
    clarity_by_heroine = {}
    fog_hint_text = '好感≥65、被动Lv.1、局势斡旋或暗镜部署后可见规律'

    for hname in save_store.HEROINES:
        hp = panels_dict.get(hname) or {}
        aff_lv = int(hp.get('好感', 0) or 0)
        passive_lv = int(hp.get('被动', 0) or 0)
        cur_info = presence.get(hname) if isinstance(presence.get(hname), dict) else {}
        cur_loc = str(cur_info.get('location') or '')
        cur_reason = str(cur_info.get('reason') or '')
        has_cam_cover = bool({cur_loc, home_loc_by_heroine.get(hname, '')} & live_cam_locs)
        clear = bool(aff_lv >= 65 or passive_lv >= 1 or has_social_insight or has_cam_cover)
        clarity_by_heroine[hname] = clear

        # Internal simulation ALWAYS uses authoritative reason, move_locks, and pending arrivals (redacted only at output)
        lock_row = move_locks.get(hname) if isinstance(move_locks.get(hname), dict) else None
        pend_for_h = [e for e in pending_arrivals if e.get('who') == hname]
        sim_loc = cur_loc
        sim_info = {'location': cur_loc, 'reason': cur_reason}
        slots_out = []
        for idx, off in enumerate(offsets):
            if off == 0:
                loc_val = cur_loc
            else:
                abs_m = base_min + off
                tot = hhmm_now + off
                day_off = tot // 1440
                wd_slot = sp.WEEKDAYS[(base_wd_idx + day_off) % 7]
                arr_override = None
                for pe in pend_for_h:
                    eta_m = _eta_abs_min(pe)
                    if eta_m is not None and base_min < eta_m <= abs_m:
                        arr_override = (str(pe.get('dest') or ''), str(pe.get('reason') or '赶赴约定'))
                if arr_override and arr_override[0]:
                    loc_val = arr_override[0]
                    sim_loc = loc_val
                    sim_info = {'location': loc_val, 'reason': arr_override[1]}
                elif (
                    not day_off
                    and lock_row
                    and int(lock_row.get('until_min') or 0) > abs_m
                    and lock_row.get('location')
                ):
                    loc_val = str(lock_row['location'])
                    sim_loc = loc_val
                    sim_info = {'location': loc_val, 'reason': str(lock_row.get('reason') or cur_reason)}
                else:
                    tgt = sp.schedule_target(
                        hname, wd_slot, tot % 1440, sim_info,
                        overnight=False, day_crossed=bool(day_off),
                    )
                    loc_val = tgt[0] if tgt else sim_loc
                    sim_loc = loc_val
                    sim_info = {'location': loc_val, 'reason': tgt[1] if tgt else sim_info.get('reason', '')}
            if loc_val:
                slot_occupants[idx].setdefault(loc_val, []).append(hname)
            # Strict fog redaction: slots[1..3] are redacted to None when not clear
            slots_out.append({
                'offset_min': off,
                'location': loc_val if (idx == 0 or clear) else None,
            })

        # Next transition within 240 min (honors pending arrivals & move_locks; redacted to generic marker in fog)
        next_shift = None
        probe_info = {'location': cur_loc, 'reason': cur_reason}
        for delta in range(15, 241, 15):
            abs_p = base_min + delta
            tot = hhmm_now + delta
            day_off = tot // 1440
            wd_p = sp.WEEKDAYS[(base_wd_idx + day_off) % 7]
            if not day_off and lock_row and int(lock_row.get('until_min') or 0) > abs_p and lock_row.get('location') == cur_loc:
                continue
            tgt = sp.schedule_target(
                hname, wd_p, tot % 1440, probe_info,
                overnight=False, day_crossed=bool(day_off),
            )
            if tgt and tgt[0] and tgt[0] != cur_loc:
                if clear:
                    next_shift = {
                        'in_min': delta,
                        'time': f'{(tot // 60) % 24:02d}:{tot % 60:02d}',
                        'destination': tgt[0],
                        'reason': tgt[1],
                    }
                else:
                    next_shift = {
                        'in_min': None,
                        'time': None,
                        'destination': None,
                        'reason': '常规时段转场',
                    }
                break
        if clear and pend_for_h:
            for pe in pend_for_h:
                pe_dest = str(pe.get('dest') or '').strip()
                eta_m = _eta_abs_min(pe)
                if not pe_dest or pe_dest == cur_loc or eta_m is None:
                    continue
                diff_pe = eta_m - base_min
                if 0 < diff_pe <= 240 and (next_shift is None or diff_pe < int(next_shift.get('in_min') or 999)):
                    tot_pe = hhmm_now + diff_pe
                    next_shift = {
                        'in_min': diff_pe,
                        'time': f'{(tot_pe // 60) % 24:02d}:{tot_pe % 60:02d}',
                        'destination': pe_dest,
                        'reason': str(pe.get('reason') or '赶赴约定'),
                    }

        probe_arr = {'location': cur_loc, 'reason': cur_reason}
        arr_min = sp.next_arrival_minutes(hname, weekday, hhmm_now, probe_arr, player_location, limit=90)
        if arr_min is not None and lock_row and lock_row.get('location') == cur_loc and int(lock_row.get('until_min') or 0) > base_min + arr_min:
            arr_min = None
        story_arr = next(
            (e for e in pending_arrivals if e.get('who') == hname and e.get('dest') == player_location and cur_loc != player_location),
            None,
        )
        story_eta_min = None
        if story_arr:
            eta_abs = _eta_abs_min(story_arr)
            if eta_abs is not None:
                diff_m = eta_abs - base_min
                if 0 <= diff_m <= 120:
                    story_eta_min = diff_m

        heroines_out.append({
            'name': hname,
            'clarity': 'clear' if clear else 'fog',
            'unlock_hint': '' if clear else fog_hint_text,
            'current_location': cur_loc,
            'co_present': bool(cur_loc and cur_loc == player_location),
            'slots': slots_out,
            'next_shift': next_shift,
            'arriving_here_min': story_eta_min if story_eta_min is not None else (arr_min if clear else None),
            'arriving_soon': bool(story_eta_min is not None or (arr_min is not None and arr_min <= 60)),
            'story_arrival': bool(story_eta_min is not None),
        })

    xcy_loc = str((presence.get('徐承邺') or {}).get('location') or '').strip()
    if xcy_loc == '徐家住宅':
        xcy_loc = '徐家主宅'
    if not xcy_loc or xcy_loc == '外地':
        xcy_loc = save_store.effective_npc_location(bundle_state, '徐承邺')
    if xcy_loc == '外地':
        xcy_loc = ''
    xcy_pending_locs = set()
    xcy_imminent_locs = set()
    for _xe in pending_arrivals:
        if _xe.get('who') != '徐承邺':
            continue
        _xdest = str(_xe.get('dest') or '').strip()
        if not _xdest:
            continue
        xcy_pending_locs.add(_xdest)
        _xeta = _eta_abs_min(_xe)
        if _xeta is not None and (_xeta - base_min) <= 30:
            xcy_imminent_locs.add(_xdest)
    opportunity_windows = []
    seen_win = set()
    for idx, occ_map in enumerate(slot_occupants):
        for loc_name, who_list in occ_map.items():
            if len(who_list) != 1:
                continue
            if (xcy_loc and loc_name == xcy_loc) or (loc_name in xcy_imminent_locs) or (idx > 0 and loc_name in xcy_pending_locs):
                continue
            solo_who = who_list[0]
            # Strict consistency: fog heroines NEVER leak into opportunity_windows
            if not clarity_by_heroine.get(solo_who):
                continue
            win_key = (loc_name, solo_who)
            if win_key in seen_win:
                continue
            seen_win.add(win_key)
            opportunity_windows.append({
                'kind': 'solo',
                'slot_index': idx,
                'time_label': slot_labels[idx],
                'slot_label': slot_labels[idx],
                'location': loc_name,
                'heroine': solo_who,
                'is_now': idx == 0,
                'is_here': loc_name == player_location,
            })
            if len(opportunity_windows) >= 4:
                break
        if len(opportunity_windows) >= 4:
            break

    pending_arrivals_out = []
    for pa in pending_arrivals[:4]:
        eta_abs = _eta_abs_min(pa)
        in_min = max(0, eta_abs - base_min) if eta_abs is not None else None
        eta_d = pa.get('eta') if isinstance(pa.get('eta'), dict) else {}
        pending_arrivals_out.append({
            'who': str(pa.get('who') or ''),
            'dest': str(pa.get('dest') or ''),
            'eta_time': str(eta_d.get('time') or ''),
            'in_minutes': in_min,
            'reason': str(pa.get('reason') or ''),
            'source': str(pa.get('source') or 'story'),
        })

    return {
        'weekday': weekday,
        'current_time': f'{hhmm_now // 60:02d}:{hhmm_now % 60:02d}',
        'slot_labels': slot_labels,
        'has_social_insight': has_social_insight,
        'fog_hint': fog_hint_text,
        'heroines': heroines_out,
        'opportunity_windows': opportunity_windows,
        'pending_arrivals': pending_arrivals_out,
    }


def view(store, files=None):
    files = files or store._files()
    engine = rr._engine(store.root, store.root)
    memory = (files[rr.FILES[0]] or b'').decode('utf-8')
    bundle_state, _, _ = save_store.load_bundle(store.root, files)
    presence = engine.parse_presence_from_memory(memory)
    location = presence['徐志北']['location']
    cast = scene_cast(presence, memory, location)
    timers = engine.parse_item_timers(memory)
    catalog = (files[rr.FILES[1]] or b'').decode('utf-8')
    active_by_id = {it['id']: it for it in bundle_state['items'].get('active', []) if isinstance(it, dict) and it.get('id')}
    items = []
    for m in engine._ITEM_BLOCK_RE.finditer(engine._active_item_zone(catalog)):
        fields = engine._parse_item_block(m.group(0))
        if not re.fullmatch(r'ITEM-\d+', fields['道具ID']):
            continue
        iid = fields['道具ID']
        t_info = timers.get(iid)
        rec = active_by_id.get(iid) or {}
        giftable = rec.get('giftable', fields.get('可赠予', '是') != '否')
        usage_mode = rec.get('usage_mode') or save_store.infer_usage_mode(
            fields.get('系统效果', ''), bool(giftable), fields.get('使用模式', '')
        )
        paid_p = max(0, int(rec.get('paid_price') or 0))
        is_hl_v = save_store.is_host_law_effect(str(rec.get('system_effect') or fields.get('系统效果', '') or ''))
        unit_rec_v = (
            min(paid_p - 1, max(1, int(round(paid_p * 0.35))))
            if (paid_p > 1 and not is_hl_v)
            else 0
        )
        items.append({'id': iid, 'name': m.group('name').strip(), 'catalog_id':rec.get('catalog_id', ''),
                      'quantity': engine._int_of(fields['数量'], 1),
                      'remaining_turns': t_info['turns'] if t_info else None,
                      'giftable': bool(giftable),
                      'usage_mode': usage_mode,
                      'category': rec.get('category', ''),
                      'grade': str(rec.get('grade') or fields.get('品级', '') or '').strip(),
                      'paid_price': paid_p,
                      'recycle_value': unit_rec_v,
                      'preferred_by': list(rec.get('preferred_by') or [
                          x.strip() for x in re.split(r'[、,，/\s]+', str(fields.get('偏好对象') or ''))
                          if x.strip() in save_store.HEROINES
                      ]),
                      'fused_from': list(rec.get('fused_from') or []),
                      **({'wardrobe': copy.deepcopy(rec['wardrobe'])} if isinstance(rec.get('wardrobe'), dict) else {}),
                      'fields': fields})
    deployed_items = [
        {
            'id': it['id'],
            'name': it['name'],
            'quantity': it.get('quantity', 1),
            'usage_mode': it.get('usage_mode', 'deployable_device'),
            'category': it.get('category', 'covert'),
            'location': it.get('location', ''),
            'sub_location': it.get('sub_location', ''),
            'spot': it.get('spot', '隐蔽角落'),
            'hidden': bool(it.get('hidden', True)),
            'installed_clock': it.get('installed_clock', ''),
            'detected_risk': int(it.get('detected_risk', 0) or 0),
            'signal_live': bool(it.get('signal_live', True)),
            'offline_alert': copy.deepcopy(it.get('offline_alert')) if isinstance(it.get('offline_alert'), dict) else None,
            'desc': it.get('desc', ''),
            'system_effect': it.get('system_effect', ''),
            'usage_record': it.get('usage_record', ''),
            'status': it.get('status', '已部署'),
        }
        for it in bundle_state['items'].get('deployed', [])
        if isinstance(it, dict) and it.get('id')
    ]
    delivered_items = [
        {
            'id': it['id'],
            'name': it['name'],
            'quantity': it['quantity'],
            'target': it.get('target', ''),
            'type': it.get('type', '永久性'),
            'desc': it.get('desc', ''),
            'note': it.get('note') or it.get('remark', ''),
            'status': it.get('status', '已交付'),
            'system_effect': it.get('system_effect', ''),
            'grade': it.get('grade', ''),
            'usage_mode': it.get('usage_mode', ''),
        }
        for it in bundle_state['items'].get('delivered', [])
        if isinstance(it, dict) and it.get('id')
    ]
    panel = memory.split('▶ 上回合历史快照', 1)[0]
    panels = [line for line in panel.splitlines() if line.startswith('[')]
    data = json.loads(files.get('data.json') or b'{}')
    runtime = sp.state(store.root, files) if sp.enabled(store.root) else None
    weekday = sp.derive_weekday(data, memory, (runtime or {}).get('clock'), save_state=bundle_state)
    intl_snap = copy.deepcopy(bundle_state.get('intimate') or save_store.default_intimate())
    profile = sp.cost_profile(store.root,files) if runtime is not None else None
    tier_costs = profile['costs'] if profile else dict(sp.COSTS)
    guard_info = sp.stamina_guard_info(store.root, files) if runtime is not None else {'active': False, 'floor': 10, 'vigor': 100, 'min_vigor': 15}
    host_sta_prof = sp.host_stamina_profile(store.root, files) if runtime is not None else {'base_max': 100, 'bonus_max': 0, 'stamina_max': 100, 'endure_level': 0, 'laws': []}
    intl_snap['active_costs'] = tier_costs
    intl_snap['stamina_guard'] = guard_info
    budget_level_now = sp.item_budget_level(bundle_state) if runtime is not None else 0
    budget_cap_now = sp.item_budget_cap(budget_level_now)
    progression = {'runtime': runtime, 'stamina': sp.stamina(store.root, files),
                   'stamina_max': host_sta_prof['stamina_max'],
                   'stamina_base_max': host_sta_prof['base_max'],
                   'stamina_bonus': host_sta_prof['bonus_max'],
                   'host_endure_level': host_sta_prof['endure_level'],
                   'host_laws': host_sta_prof['laws'],
                   'costs': tier_costs,
                   'minimum':profile['minimum'], 'continuation':profile['continuation'],
                   'before_law':profile['before_law'],
                   'vigor_costs':engine.vigor_loads(bundle_state,sp.config(store.root)['resource']['vigor_costs'],
                                                  save_store.room_actors(intl_snap,cast)),
                   'intimate_mode': bool(intl_snap.get('scene_active')),
                   'stamina_guard': guard_info,
                   'item_budget': max(0, budget_cap_now - runtime['item_recovered']),
                   'item_budget_cap': budget_cap_now,
                   'item_budget_cap_max': sp.ITEM_BUDGET_CAP,
                   'item_budget_level': budget_level_now,
                   'item_budget_max_level': sp.ITEM_BUDGET_MAX_LEVEL,
                   'item_budget_next': sp.item_budget_next(budget_level_now),
                   'item_budget_milestones': sp.item_budget_milestones(budget_level_now)} if runtime is not None else None
    intel_cat = sp.load_intel_catalog(store.root, optional=True)
    _intel_json = bundle_state.get('intel') if isinstance(bundle_state.get('intel'), dict) else {}
    intel_state = {
        'held': list(_intel_json.get('held') or []),
        'consumed': list(_intel_json.get('consumed') or []),
        'su_ab_contacts': int(_intel_json.get('su_ab_contacts') or 0),
        'leverage_armed': str(_intel_json.get('leverage_armed') or ''),
        'leverage_charges': int(_intel_json.get('leverage_charges') or 0),
        'pr_suppress_day': int(_intel_json.get('pr_suppress_day') or 0),
        'leverage_refill_day': int(_intel_json.get('leverage_refill_day') or 0),
    }
    interaction_meta = data.get('interaction')
    if not isinstance(interaction_meta, dict):
        rt_meta = bundle_state.get('runtime') or {}
        interaction_meta = {'count': 0, 'actions': 0}
        if rt_meta.get('last_sequence'):
            interaction_meta['last_sequence'] = rt_meta['last_sequence']
        if rt_meta.get('last_segment_id'):
            interaction_meta['segment_id'] = rt_meta['last_segment_id']
    buffs_v3 = save_store.normalize_buffs_state(bundle_state.get('buffs'))
    parsed_buffs = buffs_v3['actors']
    host_buffs = list(buffs_v3['host'])
    sub_loc_now = str((intl_snap or {}).get('sub_location') or '')
    zone_buffs = [
        z for z in buffs_v3['zones']
        if engine.zone_matches_scene(z, location, sub_loc_now)
    ]
    just_expired_buffs = list(bundle_state.get('just_expired_buffs') or [])
    aura_detail_v = engine.collect_passive_aura_detail(
        bundle_state, active_cast=save_store.room_actors(intl_snap,cast), location=location, sub_location=sub_loc_now,
    )
    aura_map_v = aura_detail_v['levels']
    cur_day = int(((runtime or {}).get('clock') or {}).get('day') or ((bundle_state.get('runtime') or {}).get('clock') or {}).get('day') or 1)
    mech = bundle_state.get('mechanics') or {}
    trace_map = mech.get('masturbation_trace') or {}
    counters_map = bundle_state.get('counters') or {}
    panels_dict = bundle_state.get('panels') or {}
    host_charm_val = int(bundle_state['panels']['系统宿主']['魅力'])
    host_charm_tier = engine.charm_tier_info(host_charm_val)
    physiology = {}
    ag_map_v = intl_snap.get('afterglow_window') if isinstance(intl_snap.get('afterglow_window'), dict) else {}
    ac_map_v = intl_snap.get('acute_shame') if isinstance(intl_snap.get('acute_shame'), dict) else {}
    for hname in save_store.HEROINES:
        hpanel = panels_dict.get(hname) or {}
        stage = save_store.physiology_status(bundle_state,hname,'徐志北')
        is_preg = stage == 'confirmed'
        is_obs_scare = (stage == 'observed')
        c_detail = engine.determine_cycle_detail(hname, cur_day) if hasattr(engine, 'determine_cycle_detail') else {'phase': engine.determine_cycle_phase(hname, cur_day), 'hormone_phase': '', 'short_tag': '', 'hint': ''}
        c_fc = engine.cycle_forecast_info(hname, cur_day) if hasattr(engine, 'cycle_forecast_info') else {'cycle_day': 0, 'days_to_ovulation': 0, 'days_to_next_phase': 0, 'next_hormone_phase': ''}
        c_phase = c_detail.get('phase') or engine.determine_cycle_phase(hname, cur_day)
        fl_turns = 0
        for bitem in (parsed_buffs.get(hname) or []):
            if save_store.is_fluid_lock(bitem):
                fl_turns = int(bitem.get('turns', 0) or 0)
                break
        ag_entry_v = ag_map_v.get(hname) if isinstance(ag_map_v.get(hname), dict) else {}
        ag_turns_v = max(0, int((ag_entry_v.get('turns') or 0)))
        ag_grace_v = bool(ag_turns_v > 0 and ag_entry_v.get('fluid_relief_grace'))
        ac_val_v = max(0, int(ac_map_v.get(hname, 0) or 0))
        adr_v = ((intl_snap.get('adrenaline_window') or {}).get(hname) or {}) if isinstance(intl_snap.get('adrenaline_window'), dict) else {}
        pm_v = ((intl_snap.get('public_mask') or {}).get(hname) or {}) if isinstance(intl_snap.get('public_mask'), dict) else {}
        wd_v = ((intl_snap.get('withdrawal_tracker') or {}).get(hname) or {}) if isinstance(intl_snap.get('withdrawal_tracker'), dict) else {}
        tipsy_v = max(0, int(((intl_snap.get('tipsy_turns') or {}).get(hname)) or 0)) if isinstance(intl_snap.get('tipsy_turns'), dict) else 0
        heavy_drunk_v = bool(engine.is_heavy_drunk(bundle_state, hname)) if tipsy_v > 0 else False
        physiology[hname] = {
            'cycle_phase': '孕期停经' if is_preg else ('' if is_obs_scare else c_phase),
            'hormone_phase': '孕期停经' if is_preg else ('' if is_obs_scare else str(c_detail.get('hormone_phase') or '')),
            'hormone_short_tag': '孕期' if is_preg else ('经期推迟' if is_obs_scare else str(c_detail.get('short_tag') or '')),
            'hormone_hint': '' if is_preg else ('生理节律推迟未至，暂不可按常规周期推算；宜私下核验或善后' if is_obs_scare else str(c_detail.get('hint') or '')),
            'cycle_day': 0 if (is_preg or is_obs_scare) else int(c_fc.get('cycle_day') or 0),
            'days_to_ovulation': 0 if (is_preg or is_obs_scare) else int(c_fc.get('days_to_ovulation') or 0),
            'days_to_next_phase': 0 if (is_preg or is_obs_scare) else int(c_fc.get('days_to_next_phase') or 0),
            'next_hormone_phase': '' if (is_preg or is_obs_scare) else str(c_fc.get('next_hormone_phase') or ''),
            'red_ginseng_active': bool(engine.has_active_red_ginseng_buff(bundle_state, hname)) if hasattr(engine, 'has_active_red_ginseng_buff') else False,
            'afterglow_turns': ag_turns_v,
            'satiated': ag_grace_v,
            'fluid_lock_suspended': bool(fl_turns > 0 and ag_grace_v),
            'acute_shame': ac_val_v,
            'acute_shame_active': bool(ac_val_v >= save_store.ACUTE_SHAME_ACTIVE),
            'adrenaline_turns': max(0, int(adr_v.get('turns') or 0)),
            'adrenaline_source': str(adr_v.get('source') or ''),
            'public_mask_turns': max(0, int(pm_v.get('turns') or 0)),
            'tipsy_turns': tipsy_v,
            'heavy_drunk': heavy_drunk_v,
            'withdrawal_turns': max(0, int(wd_v.get('turns') or 0)),
            'withdrawal_source': str(wd_v.get('source') or ''),
            'pregnancy_stage': stage,
            'creampie_count': int(hpanel.get('内射', 0) or 0),
            'imprint_tier': (4 if int(hpanel.get('内射', 0) or 0) >= 12 else (3 if int(hpanel.get('内射', 0) or 0) >= 6 else (2 if int(hpanel.get('内射', 0) or 0) >= 3 else (1 if int(hpanel.get('内射', 0) or 0) >= 1 else 0)))),
            'cocoon_active': bool(engine.has_active_cocoon_buff(bundle_state, hname)),
            'scare_resolved_count': sum(
                1 for r in ((mech.get('physiology_history') or {}).get(hname) or ())
                if isinstance(r, dict) and r.get('kind') == 'resolve'
            ),
            'unrelieved_streak': int(counters_map.get(f'空耗_连续未纾解_{hname}', 0) or 0),
            'masturbation_trace': int(trace_map.get(hname, 0) or 0),
            'fluid_lock_turns': fl_turns,
            'fluid_lock_floor': engine.fluid_lock_floor_for_turns(fl_turns, creampie_count=int(hpanel.get('内射', 0) or 0)),
        }
    delivered_intimate_gifts = {}
    for hname in save_store.HEROINES:
        glist = list(((intl_snap.get('attire') or {}).get(hname) or {}).get('gifted_items') or [])
        if glist:
            delivered_intimate_gifts[hname] = glist
    # Annotate 8-slot wardrobe owned items with backend-computed wear gate hints (UI zero duplicate logic)
    priv_wd = str((intl_snap or {}).get('privacy') or 'open_public')
    wd_snap = intl_snap.setdefault('wardrobe', save_store.default_wardrobe())
    story_prefs_view = load_story_prefs(store.root)
    daily_rot_on = bool(story_prefs_view.get('daily_outfit_rotation_enabled', True))
    clock_view = (
        (runtime or {}).get('clock')
        or (bundle_state.get('runtime') or {}).get('clock')
        or (bundle_state.get('lifecycle') or {}).get('clock')
        or {}
    )
    daily_outfit_summary = {}
    for hname in save_store.HEROINES:
        hbox = wd_snap.setdefault(hname, save_store.default_wardrobe_heroine())
        for w_item in (hbox.get('owned') or ()):
            if not isinstance(w_item, dict):
                continue
            w_meta = w_item.get('wardrobe') if isinstance(w_item.get('wardrobe'), dict) else {}
            ctx = engine.evaluate_wardrobe_direct_equip_context(
                bundle_state, hname, w_item,
                root=store.root, privacy=priv_wd, active_cast=cast,
            )
            w_item['can_direct_equip'] = bool(ctx['direct_allowed'])
            w_item['gate_hint'] = str(ctx.get('direct_reason') or '')
            w_item['story_stance'] = str(ctx.get('story_stance') or 'flustered_comply')
            w_item['boldness_label'] = save_store.WARDROBE_BOLDNESS_LABELS.get(int(w_meta.get('boldness') or 2), '暧昧贴身')
            w_item['slot_label'] = save_store.WARDROBE_SLOT_LABELS.get(str(w_meta.get('slot') or ''), '')
            w_item['replaced_preview'] = list((ctx.get('conflicts') or {}).get('replaced_names') or [])
            w_item['pinned_conflicts'] = list((ctx.get('conflicts') or {}).get('pinned_conflicts') or [])
            w_item['can_schedule_pending'] = bool(ctx.get('can_schedule_pending'))
        h_loc_v = str((presence.get(hname) or {}).get('location') or '')
        resolved_o = save_store.resolve_heroine_active_outfit(
            bundle_state, hname, root=store.root, location=h_loc_v, clock=clock_view,
            daily_rotation_enabled=daily_rot_on,
        )
        if resolved_o:
            d_entry_v = ((intl_snap.get('daily_outfit') or {}).get(hname) or {})
            action_cue_v = engine.build_heroine_wardrobe_cue(
                bundle_state, hname, root=store.root, active_cast=cast,
            )
            daily_outfit_summary[hname] = {
                'context_kind': resolved_o['context_kind'],
                'base_id': resolved_o['base_set'].get('id', ''),
                'base_name': resolved_o['base_set'].get('name', '默认常服'),
                'summary_line': resolved_o['summary_line'],
                'observable_summary': resolved_o.get('observable_summary', ''),
                'rotation_enabled': daily_rot_on,
                'auto_gifted_name': resolved_o.get('auto_gifted_name', ''),
                'pending_wear': copy.deepcopy(d_entry_v.get('pending_wear')) if isinstance(d_entry_v.get('pending_wear'), dict) else None,
                'action_cue': action_cue_v,
            }
    intl_snap['daily_outfit_summary'] = daily_outfit_summary
    social_insight_hints = {}
    proposals = {}
    room = save_store.room_actors(intl_snap, cast)
    has_remedy_v = any(
        isinstance(it, dict) and it.get('catalog_id') == 'SHOP-038' and int(it.get('quantity', 1) or 0) > 0
        for it in ((bundle_state.get('items') or {}).get('active') or ())
    )
    has_tonic_v = any(
        isinstance(it, dict) and int(it.get('quantity', 1) or 0) > 0 and (
            it.get('catalog_id') == 'SHOP-042'
            or (':medical:actor:' in str(it.get('system_effect') or '') and any(f':{t}:' in str(it.get('system_effect') or '') for t in ('L2', 'L3')))
        )
        for it in ((bundle_state.get('items') or {}).get('active') or ())
    )
    for hn in save_store.HEROINES:
        hp_v = bundle_state['panels'][hn]
        mind_v = bundle_state['npc_mind'][hn]
        priv_v = intl_snap.get('privacy') or 'open_public'
        tp_v = _compute_tension_from_bundle(engine, bundle_state, hn, cur_day=cur_day, privacy=priv_v)
        plan = engine.relation_options(hn, tp_v, affection=hp_v['好感'], shame=hp_v['羞耻'],
            depravity=hp_v['堕落'], passive=hp_v['被动'], energy=hp_v['体力'], privacy=priv_v,
            host_charm=host_charm_val, host_biz=bundle_state['panels']['系统宿主']['商业嗅觉'],
            room=room, mind=mind_v, mechanics=mech, intimate=intl_snap, location=location,
            clock=bundle_state['runtime'].get('clock'), weekday=weekday,
            host_energy=bundle_state['panels']['系统宿主']['体力'], desire=hp_v.get('欲望', 0), orgasm=hp_v.get('高潮', 0),
            pregnancy_stage=physiology[hn]['pregnancy_stage'], hormone_phase=physiology[hn]['hormone_phase'],
            has_remedy_item=has_remedy_v, has_tonic_item=has_tonic_v,
            micro_states=bundle_state.get('micro_states'))
        plan['learning'] = engine.body_learning(intl_snap,hn,hp_v['被动'],plan.get('can_suggest',False) and not tp_v['public_mask_active'] and bundle_state['panels']['系统宿主']['体力']>0 and intl_snap['host_phys']['vigor']>0)
        intl_snap['body_cues'][hn] = [cid for cid in intl_snap['body_cues'][hn]
            if engine._cue_allowed(intl_snap,hn,save_store.HEROINE_BODY_CUE_INDEX[cid])]
        if (plan['available']
                and '空间' not in (mind_v.get('relations',{}).get('pending') or {})
                and sp.apply_impression_rewrite(bundle_state,hn)):
            plan['options'].append(dict(id='rephrase',label='换个说法',snippet=f'（向{hn}重新表达刚才的话，等她决定是否回应）',domain='story'))
        _learning_display(plan, intl_snap, hn)
        proposals[hn] = plan
        if plan['available'] and 'social_insight' in (mech.get('host_skills') or []):
            social_insight_hints[hn] = {'tone': 'caution' if plan['strained'] else 'open', 'label': plan['hint']}
    intl_snap.pop('body_feedback',None)
    rt_prologue = (bundle_state.get('runtime') or {}).get('prologue')
    schedule_radar = build_schedule_radar(
        bundle_state, presence,
        (runtime or {}).get('clock') or (bundle_state.get('runtime') or {}).get('clock'),
        weekday, location,
    )
    _micro_view_now = rr._current_micro(bundle_state)
    _z1_flags_view = sc.compute_zone1_persona_flags(bundle_state)
    _g_stage_map_view = {'stage1': 's1', 'stage2': 's2', 'stage3': 's3'}
    _greeting_stages_view = {
        h: _g_stage_map_view.get((_z1_flags_view.get('char_stage') or {}).get(h, 'stage1'), 's1')
        for h in save_store.HEROINES
    }
    _has_si_view = 'social_insight' in set(mech.get('host_skills') or ())
    _mind_cues_view = {}
    for _k_mc in save_store.HEROINES:
        _v_mc = (bundle_state.get('npc_mind') or {}).get(_k_mc) or {}
        _p_mc = (bundle_state.get('panels') or {}).get(_k_mc) or {}
        _ms_mc = _micro_view_now.get(_k_mc) or {}
        _res_mc = int(_v_mc.get('resentment') or 0)
        _dep_mc = int(_p_mc.get('堕落') or 0)
        _pas_mc = int(_p_mc.get('被动') or 0)
        _coy_mc = str(_v_mc.get('last_shift_kind') or '') == 'coy_fluster'
        _diss_mc = bool(_ms_mc.get('confusion_debt')) or _coy_mc
        _rt_mc = bool(_ms_mc.get('residual_tension'))
        _eased_mc = (int(_v_mc.get('aff_delta_last') or 0) >= 1 and _res_mc < 30) or (bool(_ms_mc.get('momentary_ease')) and _res_mc < 30)
        _rec_mc = int(_v_mc.get('recover_left') or 0) > 0 and _res_mc < 55
        _has_mood_mc = bool(_v_mc.get('mood') and int(_v_mc.get('mood_ttl') or 0) > 0)
        _g_tier = (
            'deep' if _res_mc >= 55 else (
                'resentful_yield' if (_res_mc >= 30 and _dep_mc >= 45) else (
                    'rift' if _res_mc >= 30 else (
                        'mild' if _res_mc >= 10 else 'none'
                    )
                )
            )
        )
        _aura_lbl = ''
        if _pas_mc >= 1 or _has_si_view:
            if _g_tier == 'deep':
                _aura_lbl = '冷拒筑墙'
            elif _g_tier == 'resentful_yield':
                _aura_lbl = '强压芥蒂·身软心冷'
            elif _g_tier == 'rift':
                _aura_lbl = '暗藏芥蒂'
            elif _diss_mc:
                _aura_lbl = '心虚难安'
            elif _rec_mc:
                _aura_lbl = '脆弱可哄'
            elif _rt_mc:
                _aura_lbl = '余悸未平'
            elif _g_tier == 'mild':
                _aura_lbl = '微存别扭'
            elif _has_mood_mc:
                _aura_lbl = '似藏心事'
            elif _eased_mc:
                _aura_lbl = '防线见松'
        _mind_cues_view[_k_mc] = {
            'coy_fluster': _coy_mc,
            'eased': _eased_mc,
            'dissonance': _diss_mc,
            'residual_tension': _rt_mc,
            'guarded_tier': _g_tier,
            'fragile_recover': _rec_mc,
            'has_mood': _has_mood_mc,
            'insight_aura_label': _aura_lbl,
        }
    return {'progression': progression, 'weekday': weekday, 'location': location, 'cast': cast,
            'presence': presence, 'panels': panels, 'items': items,
            'schedule_radar': schedule_radar,
            **({'prologue': copy.deepcopy(rt_prologue)} if isinstance(rt_prologue, dict) else {}),
            'deployed_items': deployed_items,
            'delivered_items': delivered_items,
            'delivered_intimate_gifts': delivered_intimate_gifts,
            'intimate': intl_snap,
            'arrivals': copy.deepcopy(bundle_state.get('arrivals') or save_store.default_arrivals()),
            'host_charm_tier': host_charm_tier,
            'body_zone_meta': {
                'zones': list(save_store.BODY_ZONES),
                'labels': dict(save_store.BODY_ZONE_LABELS),
                'signatures': dict(save_store.HEROINE_SIGNATURE_ZONES),
                'level_labels': [engine.BODY_DEV_LEVEL_LABELS[i] for i in range(4)],
            },
            'body_cue_meta': {
                hname: [
                    {
                        'id': c['id'],
                        'name': c['name'],
                        'zones': list(c['zones']),
                        'min_dev': int(c['min_dev']),
                        'snippet': f"（询问{hname}是否还愿意试试{c['cue_hint'].split('，')[0]}，等她回应）",
                        'cue_hint': c['cue_hint'],
                    }
                    for c in cues
                ]
                for hname, cues in save_store.HEROINE_BODY_CUES.items()
            },
            'keepsake_meta': {
                'kinds': dict(save_store.KEEPSAKE_KIND_LABELS),
                'methods': dict(save_store.KEEPSAKE_METHOD_LABELS),
                'conditions': dict(save_store.KEEPSAKE_CONDITION_LABELS),
                'actions': dict(save_store.KEEPSAKE_ACTION_LABELS),
            },
            'wardrobe_meta': {
                'slots': list(save_store.WARDROBE_SLOTS),
                'slot_labels': dict(save_store.WARDROBE_SLOT_LABELS),
                'slot_state_labels': dict(save_store.WARDROBE_SLOT_STATE_LABELS),
                'boldness_labels': {str(k): v for k, v in save_store.WARDROBE_BOLDNESS_LABELS.items()},
                'trait_labels': dict(save_store.WARDROBE_TRAIT_LABELS),
            },
            'buffs': parsed_buffs,
            'host_buffs': host_buffs,
            'zone_buffs': zone_buffs,
            'just_expired_buffs': just_expired_buffs,
            'effective_auras': aura_detail_v['items'],
            'suspended_auras': aura_detail_v['suspended'],
            'micro_states': _micro_view_now,
            'greeting_stages': _greeting_stages_view,
            'relation_options': proposals,
            'mind_cues': _mind_cues_view,
            'physiology': physiology,
            'visual_assets': scan_visual_assets(store.root),
            'vigilance': parse_public_vigilance(memory, save_state=bundle_state),
            'passive_tiers': [dict(x) for x in sp.passive_levels(store.root)],
            'host_skills': sp.host_skills_view(bundle_state),
            'growth': sp.growth_view(bundle_state),
            'social_insight_hints': social_insight_hints,
            'secrets_unlocked': list(mech.get('secrets_unlocked', [])),
            'spycam_evidence': [
                {'heroine': h, 'location': str(rec.get('location') or ''), 'spot': str(rec.get('spot') or ''), 'channel': str(rec.get('channel') or 'video'), 'summary': str(rec.get('summary') or '')}
                for h, rec in ((mech.get('spycam_evidence') or {}).items() if isinstance(mech.get('spycam_evidence'), dict) else ())
                if isinstance(rec, dict) and not rec.get('used')
            ],
            'spycam_clues': [
                dict(c) for c in (mech.get('spycam_clues') or ())
                if isinstance(c, dict) and c.get('summary')
            ][-8:],
            'intel': {
                **intel_state,
                'su_defection_confirmed': save_store.su_cover_confirmed(bundle_state.get('intel')),
                'cur_day': max(1, cur_day),
                'leverage_min_biz': (
                    min(int(intel_cat.get('leverage_min_biz', 60)), 45)
                    if bool({'biz_mastery', 'biz_leverage_plus'} & set(mech.get('host_skills') or []))
                    else intel_cat.get('leverage_min_biz', 60)
                ),
                'pr_suppress_amount': (
                    28 if int(((bundle_state.get('panels') or {}).get('系统宿主') or {}).get('商业嗅觉', 0) or 0) >= 100
                    else (18 if int(((bundle_state.get('panels') or {}).get('系统宿主') or {}).get('商业嗅觉', 0) or 0) >= 80 else 10)
                ),
                'pr_suppress_breaks_lock': False,
                'pr_suppress_used_today': int((intel_state or {}).get('pr_suppress_day', 0) or 0) >= max(1, cur_day),
                'leverage_refill_used_today': int((intel_state or {}).get('leverage_refill_day', 0) or 0) >= max(1, cur_day),
                'all_catalog_consumed': (
                    bool(intel_cat.get('items'))
                    and all(
                        it.get('id') in set((intel_state or {}).get('consumed') or ())
                        for it in (intel_cat.get('items') or [])
                        if isinstance(it, dict) and it.get('id')
                    )
                ),
                'concierge_biz_discount': sp.concierge_biz_discount(
                    int(((bundle_state.get('panels') or {}).get('系统宿主') or {}).get('商业嗅觉', 0) or 0)
                ),
                'catalog': sp.intel_view(bundle_state,intel_cat.get('items', [])),
            },
            'tasks': engine._parse_task_block(memory),
            'shop_state': {
                'redeemed': copy.deepcopy(((bundle_state.get('shop') or {}).get('redeemed')) or {}),
                'recent': list(((bundle_state.get('shop') or {}).get('recent')) or []),
                'echoes': copy.deepcopy(((bundle_state.get('shop') or {}).get('echoes')) or []),
            },
            'economy': {
                'abyss_temper': save_store.normalize_abyss_temper(mech.get('abyss_temper')),
                'abyss_temper_costs': dict(sp.ABYSS_TEMPER_COSTS),
                'concierge_state': save_store.normalize_concierge_services((bundle_state.get('shop') or {}).get('concierge_services')),
                'fusion_meta': (lambda _ug: {
                    'unlocked_grade': _ug,
                    'unlocked_grade_label': sp.SHOP_GRADE_META[_ug]['label'],
                    'fees': {k: {'points': v[0], 'exp': v[1]} for k, v in sp.FUSION_FEES.items()},
                })(sp.host_unlocked_shop_grade(
                    int(((bundle_state.get('panels') or {}).get('系统宿主') or {}).get('商业嗅觉', 0) or 0),
                    max((int(((bundle_state.get('panels') or {}).get(h) or {}).get('堕落', 0) or 0) for h in save_store.HEROINES), default=0),
                    host_charm_val,
                )),
            },
            'interaction': interaction_meta,
            'policy': policy(store.root)}


def location_aliases(root):
    configured=policy(root);aliases=configured.get('location_aliases',{})
    if (not isinstance(aliases,dict) or any(not isinstance(k,str) or not k.strip() or len(k)>40
            or not isinstance(v,str) or v not in configured['locations']
            or k in configured['locations'] and k!=v for k,v in aliases.items())):
        raise rr.RoundError('地点别名配置无效')
    return aliases


_LEADING_THOUGHT_BRACKET_RE = re.compile(
    r'^\s*[（(]\s*(?:心底|暗忖|内心|暗想|心里|心中|默念|腹诽|心想|OS|os)[^）)\r\n]*[）)]\s*'
)
_LEADING_DASH_SEP_RE = re.compile(r'^[\s—\-–－·,，；;。]+')


def _strip_leading_thought_clauses(text):
    """Strip leading inner-thought parentheticals (e.g. '（心底暗忖：...）——') before travel intent matching."""
    cleaned = str(text or '').strip()
    changed = False
    while cleaned:
        m = _LEADING_THOUGHT_BRACKET_RE.match(cleaned)
        if not m:
            break
        cleaned = cleaned[m.end():]
        changed = True
    if changed:
        cleaned = _LEADING_DASH_SEP_RE.sub('', cleaned)
    if re.fullmatch(r'[（(][^）)\r\n]+[）)]', cleaned):
        cleaned = cleaned[1:-1].strip()
    return cleaned


def _normalize_move_companions(raw_companions, cast_here=None, *, strict=False):
    """Validate and deduplicate optional companion names for move_player (strictly co-present NPCs only)."""
    if raw_companions is None:
        return []
    if not isinstance(raw_companions, (list, tuple)):
        if strict:
            raise rr.RoundError('同行角色列表格式无效')
        return []
    cleaned = []
    seen = set()
    cast_set = set(cast_here) if cast_here is not None else None
    for item in raw_companions:
        if not isinstance(item, str) or not item.strip():
            if strict:
                raise rr.RoundError('同行角色名无效')
            continue
        who = item.strip()
        if who == '徐志北':
            if strict:
                raise rr.RoundError('同行角色列表不可包含主角本人')
            continue
        if cast_set is not None and who not in cast_set:
            if strict:
                raise rr.RoundError('同行角色必须当前与主角同处一地：' + who)
            continue
        if who not in seen:
            seen.add(who)
            cleaned.append(who)
    if strict and len(cleaned) > 4:
        raise rr.RoundError('同行角色数量超出上限')
    return cleaned[:4]


def _effective_move_cast(presence, mem_text, op, origin_loc):
    """Single source of truth for effective scene cast after move_player (destination residents + valid co-present companions)."""
    if isinstance(op, dict) and op.get('code') == 'move_player' and isinstance(op.get('destination'), str) and op['destination'].strip():
        dest_cast = scene_cast(presence, mem_text, op['destination'])
        origin_cast = scene_cast(presence, mem_text, origin_loc)
        comps = _normalize_move_companions(op.get('companions'), origin_cast, strict=False)
        return list(dict.fromkeys([*dest_cast, *comps]))
    return scene_cast(presence, mem_text, origin_loc)


def _extract_companions_from_phrase(phrase, cast_here):
    """Resolve explicit companion references inside a travel-companion clause against current in-scene cast."""
    txt = str(phrase or '').strip()
    cast_list = [c for c in (cast_here or ()) if isinstance(c, str) and c and c != '徐志北']
    if not txt or not cast_list:
        return []
    matched = []
    for who in cast_list:
        aliases = _RECIPIENT_ALIASES.get(who, (who,))
        ordered_aliases = sorted(set((who, *aliases)), key=len, reverse=True)
        for al in ordered_aliases:
            if al and al in txt:
                if who not in matched:
                    matched.append(who)
                break
    if not matched:
        if len(cast_list) == 1 and re.search(r'她|对方|你', txt):
            matched.append(cast_list[0])
        elif len(cast_list) >= 2 and re.search(r'她们|她们俩|两人|两位|一起|一块', txt):
            matched.extend(c for c in cast_list if c in save_store.HEROINES)
    return matched[:4]


_WARDROBE_WEAR_VERB_RE = re.compile(
    r'换上|穿上|戴上|系上|套上|试穿|换穿|披上|帮.{0,6}[戴穿系套换]|替.{0,6}[戴穿系套换]|给.{0,6}[戴穿系套换]|穿给我看|戴给我看'
)
_WARDROBE_WEAR_NEG_RE = re.compile(
    r'(?:不用|不必|别|不要|先不|暂不|不许|别急着).{0,6}(?:换|穿|戴|系|套)|(?:脱掉|脱下|摘下|取下|收起来|放回去)'
)


def wardrobe_intent(root, bundle_state, text, cast_here=None):
    """Deterministically infer equip_wardrobe or transfer_item(wear_after=True) from natural player text."""
    raw = str(text or '').strip()
    if not raw or not _WARDROBE_WEAR_VERB_RE.search(raw) or _WARDROBE_WEAR_NEG_RE.search(raw):
        return None
    heroines_here = [h for h in (cast_here or ()) if h in save_store.HEROINES]
    if not heroines_here:
        return None
    if len(heroines_here) == 1:
        targets = heroines_here
    else:
        targets = [h for h in heroines_here if _recipient_mentioned_in_text(raw, h, heroines_here)]
        if len(targets) != 1:
            return None
    target = targets[0]
    wd_map = ((bundle_state.get('intimate') or {}).get('wardrobe') or {}) if isinstance(bundle_state, dict) else {}
    h_wd = wd_map.get(target) if isinstance(wd_map.get(target), dict) else {}
    owned = [x for x in (h_wd.get('owned') or ()) if isinstance(x, dict) and x.get('id')]
    eq_vals = set((h_wd.get('equipped') or {}).values()) if isinstance(h_wd.get('equipped'), dict) else set()
    # 1. Check heroine's owned wardrobe items not currently worn
    owned_hits = []
    for wi in owned:
        if wi['id'] in eq_vals:
            continue
        if wi['id'] in raw or (wi.get('name') and wi['name'] in raw) or match_item_in_text(raw, wi, owned):
            owned_hits.append(wi)
    if len(owned_hits) == 1:
        return {
            'operation': {'code': 'equip_wardrobe', 'recipient': target, 'item_id': owned_hits[0]['id']},
            'source': 'owned',
        }
    # 2. Check player's active wearable gifts for 1-step gift + wear
    active_list = ((bundle_state.get('items') or {}).get('active') or []) if isinstance(bundle_state, dict) else []
    gift_hits = []
    for it in active_list:
        if not isinstance(it, dict) or it.get('status', '仓库中') != '仓库中' or int(it.get('quantity', 1) or 0) < 1:
            continue
        if it.get('giftable') is False:
            continue
        if not save_store.infer_wardrobe_meta(it):
            continue
        if match_item_in_text(raw, it, active_list):
            gift_hits.append(it)
    if len(gift_hits) == 1:
        return {
            'operation': {
                'code': 'transfer_item',
                'item_id': gift_hits[0]['id'],
                'recipient': target,
                'quantity': 1,
                'wear_after': True,
            },
            'source': 'active',
        }
    return None


def travel_intent(root, text, cast_here=None):
    """Resolve a direct present player travel command (solo or with co-present companions), using registered aliases."""
    cleaned = _strip_leading_thought_clauses(text)
    if not cleaned:
        return None
    names={name:name for name in policy(root)['locations']};names.update(location_aliases(root))
    options='|'.join(re.escape(n) for n in sorted(names,key=len,reverse=True))
    lead=r'(?:(?:我)?(?:起身|站起身|收起[^\n，,。！？?]{0,6}|放下[^\n，,。！？?]{0,6}|喝完[^\n，,。！？?]{0,4}|帮[^\n，,。！？?]{1,12}|替[^\n，,。！？?]{1,12}|告别|告辞|道别|出门|下楼|拿上[^\n，,。！？?]{0,6}|换好[^\n，,。！？?]{0,6})(?:[，,、\s]|告辞|出门|道别)*)?'
    verbs=r'(?:回到|返回|前往|走到|出发去|赶去|赶往|奔赴|直奔|驱车前往|驱车去|驱车回|打车去|打车回|开车去|开车回|坐车去|坐车回|乘车去|乘车回|动身去|动身回|径直前往|径直去|直接去|直接回|溜去|摸去|回|去)'
    boundary=r'(?=$|[\s，,。！!；;、]|看看|查看|看|找|问|探望|确认|一趟|一下|吧|先|再|悄悄|偷偷|直接|推门|敲门|按门铃|进|等|守|潜入|门口|门外|楼下|继续|聊聊|休息)'
    neg_tail_re = r'还是|或者|要不要|是否前往|[？?]|(?:明天|后天|下午|晚上|稍后|以后|待会|等会|如果|假如|到时候)'
    neg_lead_re = r'(?:不|别|先不|没打算|问[^\n，,。]{0,4}要不要)'

    # 1. Direct solo travel match (100% preserves existing exact solo contract)
    match=re.fullmatch(r'\s*'+lead+r'(?:我)?(?:现在|这就|马上|直接|先)?(?:要)?\s*('+verbs+r')\s*('
                       +options+r')'+boundary+r'(.*)',cleaned,re.S)
    if match:
        tail=match[3]
        if re.search(neg_tail_re,tail):return None
        if re.search(verbs+r'\s*(?:'+options+r')',tail):return None
        return {'operation':{'code':'move_player','destination':names[match[2]]},
                'matched_text':match[1]+match[2],'destination_text':match[2],'input':text}

    # 2. Natural companion travel match (only when co-present cast is provided & explicit companion cue precedes verb)
    if cast_here:
        comp_prep = r'(?:拉着|带着|牵着|陪着|挽着|扶着|抱着|顺路送|开车送|打车送|送|陪|带|和|跟|同|邀|叫上)'
        comp_mid = r'(?:一起|一块儿|一块|一同|一并|顺路|下楼|出门|走|去|回|开车|打车|坐车|乘车|驱车|先|直接|这就|马上|\s)*'
        cm = re.fullmatch(
            r'\s*' + lead + r'(?:我)?(?:现在|这就|马上|直接|先)?(?:要)?\s*'
            + r'(' + comp_prep + r'[^\n。！？?]{1,18}?)' + comp_mid + r'(' + verbs + r')\s*('
            + options + r')' + boundary + r'(.*)',
            cleaned,
            re.S,
        )
        if cm:
            prefix_part = cleaned[:cm.start(1)]
            comp_clause = cm.group(1)
            verb_part = cm.group(2)
            dest_text = cm.group(3)
            tail = cm.group(4)
            if (re.search(neg_lead_re, prefix_part) or re.search(neg_lead_re, comp_clause)
                    or re.search(neg_tail_re, tail)
                    or re.search(verbs + r'\s*(?:' + options + r')', tail)):
                return None
            # Search both lead+companion clause so "帮二姐拎起画箱，送她回工作室" resolves 二姐 -> 徐念薇 cleanly
            comps = _extract_companions_from_phrase(comp_clause, cast_here)
            if not comps:
                comps = _extract_companions_from_phrase(prefix_part + ' ' + comp_clause, cast_here)
            if comps:
                op = {'code': 'move_player', 'destination': names[dest_text], 'companions': comps}
                return {
                    'operation': op,
                    'matched_text': comp_clause + verb_part + dest_text,
                    'destination_text': dest_text,
                    'companions': comps,
                    'input': text,
                }
    return None


_RECIPIENT_ALIASES = {
    '沈知韫': ('沈知韫', '知韫', '妈', '妈妈', '母亲', '伯母'),
    '苏婉青': ('苏婉青', '婉青', '嫂子', '大嫂'),
    '徐念薇': ('徐念薇', '念薇', '念薇姐', '姐姐', '姐'),
    '徐承邺': ('徐承邺', '承邺', '大哥', '哥'),
}
humanize_item_effect = sc.humanize_item_effect
match_item_in_text = sc.match_item_in_text
find_mentioned_items = sc.find_mentioned_items


_TRANSFER_VERB_RE = re.compile(
    r'(?:交|送|递|赠|塞|推|留|拿|带|转|放|摆|搁)(?:给|到|向|进|过|出|去|上|予|在|入|与)'
    r'|赠予|转交|奉上|送(?:她|你)|给(?:她|你)|递(?:过去|过来|上前)'
)


def _recipient_mentioned_in_text(text, who, cast_here):
    txt = str(text or '')
    if not txt or not who:
        return False
    if who in txt:
        return True
    aliases = _RECIPIENT_ALIASES.get(who, (who,))
    if any(a in txt for a in aliases):
        # Verify no other in-scene person shares this alias
        other_hits = [
            c for c in (cast_here or ())
            if c != who and any(a in txt for a in _RECIPIENT_ALIASES.get(c, (c,)))
        ]
        if not other_hits:
            return True
    if len(cast_here or ()) == 1 and cast_here[0] == who and re.search(r'她|你|递过去|递上前', txt):
        return True
    return False


def operation(root, files, proposed, text='', explicit=False):
    """Validate player travel, transfer, item usage, device deployment, retrieval, inspection, and keepsake actions."""
    if proposed is None:
        return None
    rr._keys(
        proposed,
        {'code', 'destination', 'companions', 'item_id', 'recipient', 'quantity', 'wear_after', 'target', 'target_kind', 'target_object', 'spot', 'hidden', 'keepsake_id', 'action_type', 'actions'},
        'operation',
        {'code'},
    )
    if proposed['code'] == 'use_recovery_item' and sp.enabled(root):
        rr._keys(proposed, {'code', 'item_id', 'quantity'}, 'use_recovery_item', {'code', 'item_id'})
        match = sp.PURE_ITEM.fullmatch(text)
        if not match or match[1] != proposed['item_id']:
            raise rr.RoundError('道具操作必须是明确ID的纯使用恢复指令')
        qty_rec = int(proposed.get('quantity') or (match[2] if match[2] else 1))
        sp.item_quote(root, files, proposed['item_id'], quantity=qty_rec)
        return copy.deepcopy(proposed)
    engine = rr._engine(root, root)
    mem_text = files[rr.FILES[0]].decode('utf-8')
    presence = engine.parse_presence_from_memory(mem_text)
    player_place = presence['徐志北']['location']
    cast_here = scene_cast(presence, mem_text, player_place)
    code = proposed['code']
    if code == 'move_player':
        rr._keys(proposed, {'code', 'destination', 'companions'}, 'move_player', {'code', 'destination'})
        target = proposed['destination']
        if target not in policy(root)['locations'] or target == player_place:
            raise rr.RoundError('目的地未开放或已经位于该地点')
        comps = _normalize_move_companions(proposed.get('companions'), cast_here, strict=True)
        intent = travel_intent(root, text, cast_here=cast_here) if not explicit else None
        if not explicit and (not intent or intent['operation']['destination'] != target):
            raise rr.RoundError('移动缺少玩家明确目的地与行动依据')
        if not explicit and comps:
            intent_comps = set(intent['operation'].get('companions') or ())
            if not set(comps).issubset(intent_comps):
                raise rr.RoundError('同行移动缺少玩家明确同行依据')
        out = {'code': 'move_player', 'destination': target}
        if comps:
            out['companions'] = comps
        return out
    if code == 'transfer_item':
        rr._keys(proposed, {'code', 'item_id', 'recipient', 'quantity', 'wear_after'}, 'transfer_item', {'code', 'item_id', 'recipient'})
        if 'wear_after' in proposed and proposed['wear_after'] is not None and type(proposed['wear_after']) is not bool:
            raise rr.RoundError('transfer_item.wear_after 须为布尔值')
        who = proposed['recipient']
        if who not in cast_here:
            raise rr.RoundError('接收人必须实际在场')
        catalog = (files[rr.FILES[1]] or b'').decode('utf-8')
        if not isinstance(proposed['item_id'], str) or not re.fullmatch(r'ITEM-\d+', proposed['item_id']):
            raise rr.RoundError('道具编号无效')
        found = engine._find_item_block(catalog, item_id=proposed['item_id'])
        if not found:
            raise rr.RoundError('没有该活跃道具')
        fields = engine._parse_item_block(found['block'])
        if fields['当前状态'] != '仓库中' or fields['使用对象'] not in ('', '无', '未使用', '徐志北'):
            raise rr.RoundError('该道具不属于玩家可交付库存')
        item_name = re.search(r'【道具名称】：([^\n]+)', found['block']).group(1).strip()
        bundle_state, _, _ = save_store.load_bundle(root, files)
        active_list = bundle_state['items'].get('active', [])
        rec = next((it for it in active_list if it.get('id') == proposed['item_id']), None)
        non_giftable = (fields.get('可赠予') == '否') or (isinstance(rec, dict) and rec.get('giftable') is False)
        if rec is None or not save_store.usable_item(rec):
            raise rr.RoundError('物品未持有或已过期')
        if non_giftable:
            raise rr.RoundError('该道具为宿主专用不可赠予物品')
        qty = engine._int_of(fields.get('数量', '1'), 1)
        if 'quantity' in proposed and proposed['quantity'] is not None:
            rr._integer(proposed['quantity'], 'transfer_item.quantity', 1)
            if proposed['quantity'] > qty:
                raise rr.RoundError('交付数量超过当前库存')
        if who in save_store.HEROINES and save_store.infer_wardrobe_meta(rec):
            cap_chk = engine.check_wardrobe_capacity(bundle_state, who, adding=proposed.get('quantity') or qty)
            if not cap_chk['ok']:
                raise rr.RoundError(f"{who}的私人衣橱已满或剩余空位不足（{cap_chk['count']}/{cap_chk['limit']} 件），请先整理衣橱或减少赠予数量")
        item_stub = rec if isinstance(rec, dict) else {'id': proposed['item_id'], 'name': item_name}
        if not explicit:
            if not _recipient_mentioned_in_text(text, who, cast_here):
                raise rr.RoundError('交付缺少玩家明确接收人依据')
            if not _TRANSFER_VERB_RE.search(text):
                raise rr.RoundError('交付缺少玩家明确递送/赠予动作依据')
            if not match_item_in_text(text, item_stub, active_list):
                raise rr.RoundError('交付缺少玩家原文道具名称依据')
            if qty > 1 and proposed.get('quantity') is None and not re.search(r'整组|全部|所有', text):
                raise rr.RoundError('多件库存交付缺少明确数量或整组依据')
        return copy.deepcopy(proposed)
    if code == 'use_item':
        rr._keys(proposed, {'code', 'item_id', 'target', 'target_kind', 'target_object', 'quantity'}, 'use_item', {'code', 'item_id'})
        if not isinstance(proposed['item_id'], str) or not re.fullmatch(r'ITEM-\d+', proposed['item_id']):
            raise rr.RoundError('道具编号无效')
        bundle_state, _, _ = save_store.load_bundle(root, files)
        active_list = bundle_state['items'].get('active', [])
        rec = next((it for it in active_list if it.get('id') == proposed['item_id']), None)
        if rec is None or not save_store.usable_item(rec):
            raise rr.RoundError('该活跃道具不存在或不可使用')
        if rec.get('usage_mode') == 'consumable_host' or str(rec.get('system_effect', '')).startswith('host_stamina:'):
            raise rr.RoundError('宿主体力恢复道具请通过免费恢复入口使用')
        cur_qty = int(rec.get('quantity', 1) or 1)
        req_qty = proposed.get('quantity')
        if req_qty is not None:
            rr._integer(req_qty, 'use_item.quantity', 1)
            if rec.get('usage_mode') == 'reusable_tool' and req_qty > 1:
                raise rr.RoundError('可复用器物单次仅可使用 1 份')
            if req_qty > min(cur_qty, 5):
                raise rr.RoundError('使用数量超过当前库存或单次上限（最多5份）')
        target = str(proposed.get('target') or '').strip()
        raw_kind = proposed.get('target_kind')
        target_kind = str(raw_kind or '').strip().lower()
        if raw_kind is not None and target_kind not in ('actor', 'self', 'zone', 'object'):
            raise rr.RoundError('道具目标类型无效（仅支持 actor/self/zone/object）')
        raw_obj = proposed.get('target_object')
        target_object = ''
        if raw_obj is not None:
            if not isinstance(raw_obj, str):
                raise rr.RoundError('指定目标物件须为文本')
            target_object = raw_obj.strip()
            if target_object and (
                len(target_object) > 30
                or any(ord(ch) < 32 or ch in ('|', '｜', '\u2028', '\u2029', '「', '」') for ch in target_object)
            ):
                raise rr.RoundError('指定目标物件须为 1～30 字单行纯文本，不含竖线、书名引号或控制字符')
        eff_str = str(rec.get('system_effect') or '').strip()
        pb_use = (
            sp.parse_buff_effect_v3(
                eff_str,
                item_category=str(rec.get('category') or ''),
                item_blob=f"{rec.get('name', '')} {rec.get('desc', '')}",
                usage_mode=str(rec.get('usage_mode') or ''),
                target_hint='',
            )
            if eff_str.startswith('buff:')
            else None
        )
        buff_scope = pb_use['scope'] if pb_use else ''
        if save_store.is_host_law_effect(eff_str):
            target = '徐志北'
            target_kind = 'self' if raw_kind is not None else ''
            target_object = ''
        elif target_kind == 'object' or target_object:
            if not target_object:
                raise rr.RoundError('请选择或填写具体要作用的物件或目标（1～30字）')
            if buff_scope == 'actor':
                raise rr.RoundError('该道具仅可作用于具体在场人物，不可改为对物件使用')
            if buff_scope == 'zone' or target_kind == 'zone':
                target = '室内氛围'
                target_kind = 'zone' if raw_kind is not None else ''
            else:
                target = '徐志北'
                target_kind = 'object'
        elif target_kind == 'self' or target in ('徐志北', '系统宿主', '自身', '自己'):
            if buff_scope == 'actor':
                raise rr.RoundError('该道具须对在场人物使用，不可仅作用于自身')
            target = '徐志北'
            if raw_kind is not None:
                target_kind = 'self'
        elif target_kind == 'zone' or target in ('室内', '室内氛围', '当前场景', '全员'):
            if buff_scope == 'actor' and (target_kind == 'zone' or raw_kind is not None):
                raise rr.RoundError('该道具须指定具体在场人物，不可作用于室内氛围')
            target = target or '室内氛围'
            if raw_kind is not None:
                target_kind = 'zone'
        else:
            if target and target not in cast_here:
                raise rr.RoundError('道具作用目标必须实际在场')
            if raw_kind is not None:
                target_kind = 'actor'
        if not explicit and not match_item_in_text(text, rec, active_list):
            raise rr.RoundError('使用道具缺少玩家原文依据')
        out = {'code': 'use_item', 'item_id': proposed['item_id']}
        if target:
            out['target'] = target
        if target_kind:
            out['target_kind'] = target_kind
        if target_object:
            out['target_object'] = target_object
        if req_qty is not None and req_qty > 1:
            out['quantity'] = int(req_qty)
        return out
    if code == 'batch_item_actions':
        rr._keys(proposed, {'code', 'actions'}, 'batch_item_actions', {'code', 'actions'})
        raw_actions = proposed.get('actions')
        if not isinstance(raw_actions, list) or len(raw_actions) < 1 or len(raw_actions) > 4:
            raise rr.RoundError('单轮批量道具动作须包含 1～4 项子操作')
        bundle_state, _, _ = save_store.load_bundle(root, files)
        active_map = {
            it.get('id'): it for it in (bundle_state['items'].get('active') or [])
            if isinstance(it, dict) and it.get('id')
        }
        used_qty_by_id = {}
        wardrobe_reserve_by_heroine = {}
        validated_actions = []
        for sub in raw_actions:
            if not isinstance(sub, dict) or sub.get('code') not in ('transfer_item', 'use_item'):
                raise rr.RoundError('批量道具动作仅支持赠予（transfer_item）与使用（use_item）')
            v_sub = operation(root, files, sub, text, explicit)
            iid = v_sub['item_id']
            rec = active_map.get(iid)
            if not rec:
                raise rr.RoundError(f'批量道具中的 {iid} 不存在')
            cur_stock = max(1, int(rec.get('quantity', 1) or 1))
            if v_sub['code'] == 'transfer_item':
                sub_qty = int(v_sub.get('quantity') or cur_stock)
                rec_h = v_sub.get('recipient')
                if rec_h in save_store.HEROINES and save_store.infer_wardrobe_meta(rec):
                    wardrobe_reserve_by_heroine[rec_h] = wardrobe_reserve_by_heroine.get(rec_h, 0) + sub_qty
                    cap_b = engine.check_wardrobe_capacity(bundle_state, rec_h, adding=wardrobe_reserve_by_heroine[rec_h])
                    if not cap_b['ok']:
                        raise rr.RoundError(
                            f"{rec_h}的私人衣橱剩余空位不足（现有 {cap_b['count']}/{cap_b['limit']} 件，本轮拟赠 {wardrobe_reserve_by_heroine[rec_h]} 件衣饰），请先整理衣橱或减少赠予数量"
                        )
            else:
                um = str(rec.get('usage_mode') or '')
                is_cons = (um == 'consumable_target') or ('消耗品' in str(rec.get('type', '')) and um != 'reusable_tool')
                sub_qty = int(v_sub.get('quantity') or 1) if is_cons else 0
            if sub_qty > 0:
                used_qty_by_id[iid] = used_qty_by_id.get(iid, 0) + sub_qty
                if used_qty_by_id[iid] > cur_stock:
                    raise rr.RoundError(f"批量操作中「{rec.get('name', iid)}」累计数量({used_qty_by_id[iid]})超过当前库存({cur_stock})")
            validated_actions.append(v_sub)
        return {'code': 'batch_item_actions', 'actions': validated_actions}
    if code == 'deploy_item':
        rr._keys(proposed, {'code', 'item_id', 'spot', 'hidden'}, 'deploy_item', {'code', 'item_id'})
        if not isinstance(proposed['item_id'], str) or not re.fullmatch(r'ITEM-\d+', proposed['item_id']):
            raise rr.RoundError('装置编号无效')
        bundle_state, _, _ = save_store.load_bundle(root, files)
        active_list = bundle_state['items'].get('active', [])
        rec = next((it for it in active_list if it.get('id') == proposed['item_id']), None)
        if rec is None or not save_store.usable_item(rec):
            raise rr.RoundError('待部署装置不存在或不可用')
        if rec.get('usage_mode') != 'deployable_device' and not str(rec.get('system_effect', '')).startswith('deploy_device:'):
            raise rr.RoundError('该道具不是可部署的场景装置')
        spot = str(proposed.get('spot') or '隐蔽角落').strip() or '隐蔽角落'
        if len(spot) > 40 or '\n' in spot or '\r' in spot:
            raise rr.RoundError('安装点位须为40字内单行文本')
        hidden = proposed.get('hidden', True)
        if type(hidden) is not bool:
            raise rr.RoundError('隐蔽部署标记须为布尔值')
        if not explicit and not match_item_in_text(text, rec, active_list):
            raise rr.RoundError('部署装置缺少玩家原文依据')
        return {'code': 'deploy_item', 'item_id': proposed['item_id'], 'spot': spot, 'hidden': hidden}
    if code == 'retrieve_item':
        rr._keys(proposed, {'code', 'item_id'}, 'retrieve_item', {'code', 'item_id'})
        if not isinstance(proposed['item_id'], str) or not re.fullmatch(r'ITEM-\d+', proposed['item_id']):
            raise rr.RoundError('已部署装置编号无效')
        bundle_state, _, _ = save_store.load_bundle(root, files)
        deployed_list = bundle_state['items'].get('deployed', [])
        dev = next((it for it in deployed_list if it.get('id') == proposed['item_id']), None)
        if dev is None or not save_store.device_channel(dev):
            raise rr.RoundError('未找到可回收的已部署装置')
        if dev.get('location') != player_place:
            raise rr.RoundError(f"须先回到装置所在地点（{dev.get('location')}）才能拆除回收")
        if not explicit:
            local_devs = [d for d in deployed_list if d.get('location') == player_place]
            has_verb = bool(re.search(r'拆除|回收|拆下|拆掉|收回来|取回|拿回|摘下|取下', text or ''))
            if not match_item_in_text(text, dev, local_devs) and not (has_verb and len(local_devs) == 1):
                raise rr.RoundError('回收装置缺少玩家原文依据')
        return {'code': 'retrieve_item', 'item_id': proposed['item_id']}
    if code == 'inspect_deployed':
        rr._keys(proposed, {'code', 'item_id'}, 'inspect_deployed', {'code', 'item_id'})
        if not isinstance(proposed['item_id'], str) or not re.fullmatch(r'ITEM-\d+', proposed['item_id']):
            raise rr.RoundError('已部署装置编号无效')
        bundle_state, _, _ = save_store.load_bundle(root, files)
        deployed_list = bundle_state['items'].get('deployed', [])
        dev = next((it for it in deployed_list if it.get('id') == proposed['item_id']), None)
        if dev is None or not save_store.device_channel(dev):
            raise rr.RoundError('未找到可远程查看的已部署装置')
        if not explicit:
            has_inspect = bool(re.search(r'远程|监控|画面|针孔|摄像头|录音|监听|窃听|回看|回听|查看.*装置|看一眼.*画面', text or ''))
            if not match_item_in_text(text, dev, deployed_list) and not (has_inspect and len(deployed_list) == 1):
                raise rr.RoundError('远程查看装置缺少玩家原文依据')
        return {'code': 'inspect_deployed', 'item_id': proposed['item_id']}
    if code == 'keepsake_action':
        rr._keys(proposed, {'code', 'keepsake_id', 'action_type'}, 'keepsake_action', {'code', 'keepsake_id', 'action_type'})
        ks_id = str(proposed.get('keepsake_id') or '').strip()
        act_type = str(proposed.get('action_type') or '').strip()
        if not re.fullmatch(r'KS-\d+', ks_id):
            raise rr.RoundError('私密珍藏编号无效')
        if act_type not in save_store.KEEPSAKE_ACTIONS:
            raise rr.RoundError('不支持的私密珍藏互动方式')
        bundle_state, _, _ = save_store.load_bundle(root, files)
        ks_list = (bundle_state.get('intimate') or {}).get('keepsakes') or []
        ks = next((it for it in ks_list if isinstance(it, dict) and it.get('id') == ks_id), None)
        if ks is None:
            raise rr.RoundError('该私密珍藏物品不存在或已归还')
        owner = ks.get('owner', '')
        if ks.get('sealed') and act_type!='return_secret':
            raise rr.RoundError('珍藏已封存')
        if act_type in ('confront', 'use_intimate') and owner not in save_store.room_actors(bundle_state['intimate'],cast_here):
            raise rr.RoundError(f'当面出示或亲密复用须与失主 {owner} 身处同一场景')
        if act_type == 'return_secret':
            owner_loc = (presence.get(owner) or {}).get('location', '')
            home_ok = (owner in ('沈知韫', '徐念薇') and player_place == '徐家主宅') or (owner == '苏婉青' and player_place == '市中心顶层公寓')
            if not (owner in cast_here or player_place == ks.get('location') or player_place == owner_loc or home_ok):
                raise rr.RoundError(f"悄悄放回须在 {owner} 居所或原藏匿处（{ks.get('location') or '失主住处'}）")
        if not explicit:
            kname_op = str(ks.get('name') or '').strip()
            has_ks_cue = bool((ks_id and ks_id in (text or '')) or (kname_op and kname_op in (text or '')))
            if not has_ks_cue:
                raise rr.RoundError('私密珍藏互动缺少玩家原文依据')
        return {'code': 'keepsake_action', 'keepsake_id': ks_id, 'action_type': act_type}
    if code == 'equip_wardrobe':
        rr._keys(proposed, {'code', 'recipient', 'item_id'}, 'equip_wardrobe', {'code', 'recipient', 'item_id'})
        rec = str(proposed.get('recipient') or '').strip()
        wid = str(proposed.get('item_id') or '').strip()
        if rec not in save_store.HEROINES:
            raise rr.RoundError('请指定有效的女主穿戴对象')
        if rec not in cast_here:
            raise rr.RoundError(f'递衣换装须与 {rec} 身处同一场景')
        bundle_state, _, _ = save_store.load_bundle(root, files)
        import injection_core as ic_mod
        w_item = ic_mod.find_wardrobe_owned_item(bundle_state, rec, wid)
        if not w_item:
            raise rr.RoundError(f'{rec} 的私人衣橱中未找到该件衣物')
        if not explicit:
            w_owned = (((bundle_state.get('intimate') or {}).get('wardrobe') or {}).get(rec) or {}).get('owned') or []
            wname_op = str(w_item.get('name') or '').strip()
            has_w_cue = bool((wid and wid in (text or '')) or (wname_op and wname_op in (text or '')) or match_item_in_text(text, w_item, w_owned))
            if not has_w_cue:
                raise rr.RoundError('递衣换装缺少玩家原文依据')
        return {'code': 'equip_wardrobe', 'recipient': rec, 'item_id': w_item['id']}
    raise rr.RoundError('未登记的正式行动；请先明确可执行范围')


def validate(root, request, files, *, check_memory_consistency=False):
    required = {'schema_version', 'entry_mode', 'request_id', 'base_revision', 'input', 'messages', 'operation', 'handoff', 'audit'}
    modern = request.get('schema_version') in (2, 3)
    charged = request.get('schema_version') == 3
    if sp.enabled(root) and not charged:
        raise rr.RoundError('现役收费入口须使用schema3及正式预扣')
    if charged:
        required.add('resolution')
    if modern:
        required |= {'decision', 'selection'}
    rr._keys(request, required, 'continuous_request', required)
    if type(request['schema_version']) is not int or request['schema_version'] not in (1, 2, 3) or request['entry_mode'] != MODE:
        raise rr.RoundError('正式互动协议无效')
    if not isinstance(request['request_id'], str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', request['request_id']):
        raise rr.RoundError('请求编号无效')
    if request['base_revision'] != rr._revision(files):
        raise rr.ConflictError('正式存档已改变，请恢复最新状态')
    rr._text(request['input'], 'input', 2000)
    checked_files = dict(files)
    if charged:
        import base64
        reservation = request.get('audit', {}).get('reservation', {})
        try: checked_files[rr.FILES[0]] = base64.b64decode(reservation['before_memory'], validate=True)
        except (ValueError, KeyError, TypeError) as exc: raise rr.RoundError('预扣原文缺失') from exc
    audit_obj = request.get('audit') if isinstance(request.get('audit'), dict) else {}
    is_cluster_seal = bool(audit_obj.get('cluster_seal') or isinstance(audit_obj.get('cluster_batch'), dict))
    beat_mult_val = max(1, int(audit_obj.get('cluster_beat_count') or ((audit_obj.get('cluster_batch') or {}).get('beat_count')) or 1)) if is_cluster_seal else 1
    req_op = audit_obj.get('requested_operation') if 'requested_operation' in audit_obj else request.get('operation')
    selection(root, checked_files, request.get('selection'), request['input'],
              command=req_op, allow_handoff_drop=bool(request.get('handoff')), cluster_seal=is_cluster_seal)
    if modern:
        decision(request['decision'], valid_locations=policy(root)['locations'])
    audit = request['audit']
    if not isinstance(audit, dict) or audit.get('required_reads_verified') is not True:
        raise rr.RoundError('缺少正式接受依据')
    proposed = operation(root, checked_files, request['operation'], request['input'], audit.get('origin') == 'player_action')
    mem_text = files[rr.FILES[0]].decode('utf-8')
    presence = rr._engine(root, root).parse_presence_from_memory(mem_text)
    location = presence['徐志北']['location']
    eff_loc = proposed['destination'] if (proposed and proposed['code'] == 'move_player') else location
    allowed = set(_effective_move_cast(presence, mem_text, proposed, location))
    messages = request['messages']
    if not isinstance(messages, list) or not 1 <= len(messages) <= (1000 if modern else 12):
        raise rr.RoundError('剧情须为非空节点数组，传输最多1000节点；不作为正文篇幅预算')
    cur_protag_style = load_story_prefs(root)['protagonist_style']
    allow_player_dlg = modern and cur_protag_style != 'silent'
    max_player_dlg = sc.max_player_dialogue_for_style(cur_protag_style) * beat_mult_val
    player_dlg_count = 0
    for m in messages:
        rr._keys(
            m,
            {'kind', 'speaker', 'text', 'voice_script', 'voice_scripts', 'voice_director_polished'},
            'message',
            {'kind', 'speaker', 'text'},
        )
        rr._text(m['text'], 'message.text', 4000)
        if 'voice_script' in m and m['voice_script'] not in (None, ''):
            rr._text(m['voice_script'], 'message.voice_script', 5000)
        if 'voice_scripts' in m and m['voice_scripts'] is not None:
            vmap = m['voice_scripts']
            if not isinstance(vmap, dict) or set(vmap) - set(vd.VALID_TIERS):
                raise rr.RoundError('message.voice_scripts 仅允许 free / pro / drama 键')
            for vk, vv in vmap.items():
                if not isinstance(vv, str) or not vv.strip() or len(vv) > 5000:
                    raise rr.RoundError(f'message.voice_scripts.{vk} 无效')
        if 'voice_director_polished' in m and type(m['voice_director_polished']) is not bool:
            raise rr.RoundError('message.voice_director_polished 须为布尔值')
        if m['kind'] not in ('dialogue', 'action', 'narration', 'thought'):
            raise rr.RoundError('消息类型无效')
        if m['kind'] == 'narration':
            if m['speaker'] != '':
                raise rr.RoundError('旁白不带说话人')
        elif not isinstance(m['speaker'], str):
            raise rr.RoundError('角色不在场或模型代写玩家台词：'+m['kind']+' / '+str(m['speaker']))
        elif m['speaker'] in allowed:
            pass
        elif modern and m['kind'] in ('action', 'thought') and m['speaker'] == '徐志北':
            pass
        elif allow_player_dlg and m['kind'] == 'dialogue' and m['speaker'] == '徐志北':
            player_dlg_count += 1
            if player_dlg_count > max_player_dlg:
                raise rr.RoundError(
                    f'主角台词超出单幕防呆上限（{max_player_dlg} 句），请聚焦本轮核心交锋并及时交还玩家抉择'
                )
        else:
            raise rr.RoundError('角色不在场或模型代写玩家台词：'+m['kind']+' / '+str(m['speaker']))
    if not isinstance(request['handoff'], str) or len(request['handoff']) > 300:
        raise rr.RoundError('待处理说明无效')
    if proposed and request['handoff']:
        raise rr.RoundError('待处理行动不得同时宣称执行')
    if charged:
        sp.resolution(root, files, request, check_memory_consistency=check_memory_consistency)
    else:
        quote(root, files, proposed)
    return copy.deepcopy(request)


def settle(store, body, files, sequence, request_id):
    """No legacy round timers, random rolls, auto tasks, or L1 rotation per message."""
    import shutil
    import tempfile
    stage = Path(tempfile.mkdtemp(prefix='work-', dir=store.runtime))
    try:
        for name, raw in files.items():
            if raw is not None:
                rr._atomic(stage / name, raw)
        engine = rr._engine(store.root, stage)
        before_mem = files[rr.FILES[0]].decode('utf-8')
        before_presence = engine.parse_presence_from_memory(before_mem)
        display_files = dict(files)
        if body['schema_version'] == 3:
            import base64
            display_files[rr.FILES[0]] = base64.b64decode(body['audit']['reservation']['before_memory'],validate=True)
        before_world = view(store, display_files)
        op = body['operation']
        charged = body['schema_version'] == 3
        settlement = None; runtime = None; scene_known_by = None
        if charged:
            parsed = sp.resolution(store.root, files, body)
            cost = parsed['cost']
            runtime, settlement = sp.apply_staged(store, engine, stage, body, files, parsed)
            cost_detail = _display_cost(cost, body['resolution'].get('category'), parsed)
            if cost_detail and isinstance(settlement, dict):
                settlement['cost_detail'] = cost_detail
            if isinstance(settlement, dict) and '_scene_known_by' in settlement:
                scene_known_by = settlement.pop('_scene_known_by')
        else: cost = quote(store.root, files, op)
        if not charged and cost['status'] == 'active':
            st_c, ly_c, _ = save_store.load_bundle(stage)
            if isinstance(st_c.get('panels', {}).get('系统宿主'), dict):
                st_c['panels']['系统宿主'][cost['attribute']] = cost['after']
                save_store.save_bundle(stage, st_c, ly_c)
            else:
                memory_path = stage / rr.FILES[0]
                memory = memory_path.read_text(encoding='utf-8')
                memory = engine._simulate_panel(memory, {'系统宿主': {cost['attribute']: cost['after']}})
                rr._atomic(memory_path, memory.encode('utf-8'))
        if op and not charged:
            rr._engine_call(engine.apply_interaction_operation, op)
        after = {name: (stage / name).read_bytes() if (stage / name).is_file() else None for name in rr.FILES}
        after_mem = after[rr.FILES[0]].decode('utf-8')
        presence = engine.parse_presence_from_memory(after_mem)
        data = json.loads(after['data.json'] or b'{}')
        count = data.get('interaction', {}).get('count', 0) + 1
        actions = data.get('interaction', {}).get('actions', 0) + bool(op)
        data.update(presence=presence, state_version=sequence, request_id=request_id,
                    interaction={'count': count, 'actions': int(actions), 'last_sequence': sequence},
                    sceneTitle=presence['徐志北']['location'], options_text='')
        modern = body['schema_version'] in (2, 3)
        if charged:
            data.update(story_runtime=runtime, last_settlement=settlement, round=runtime['memory_round'])
        if modern:
            data['interaction']['segment_id'] = request_id
        data['storyNodes'] = [{'type': 'dialogue' if m['kind'] == 'dialogue' else 'narration',
                               **({'speaker': m['speaker']} if m['kind'] == 'dialogue' else {}), 'text': m['text']}
                              for m in body['messages']]
        after['data.json'] = rr._json(data)
        # Keep P3 save_state.json / memory_store.json runtime & hashes synced atomically.
        # For non-charged pure chat without state mutation, keep legacy .txt byte-identical.
        mutated_world = bool(charged or op or cost.get('status') == 'active')
        st_bundle, layers_bundle, _ = save_store.load_bundle(stage, after)
        st_bundle['runtime']['last_sequence'] = sequence
        if modern:
            st_bundle['runtime']['last_segment_id'] = request_id
        if charged and isinstance(runtime, dict):
            for k in ('clock', 'memory_round', 'last_closed', 'phase', 'item_recovered', 'action_index', 'closed_by'):
                if k in runtime:
                    st_bundle['runtime'][k] = copy.deepcopy(runtime[k])
        if isinstance(data.get('prologue'), dict):
            st_bundle['runtime']['prologue'] = copy.deepcopy(data['prologue'])
            live_mem = after[rr.FILES[0]].decode('utf-8') if after.get(rr.FILES[0]) else ''
            live_wd = sp.derive_weekday(data, live_mem, st_bundle['runtime'].get('clock'), save_state=st_bundle)
            if live_wd:
                st_bundle['runtime']['weekday'] = live_wd
        if mutated_world:
            rendered = save_store.render_bundle_bytes(st_bundle, layers_bundle, data_dict=data)
            for rel, raw_b in rendered.items():
                if rel in after:
                    after[rel] = raw_b
        else:
            st_bundle = save_store.normalize_state(st_bundle)
            st_bundle['rendered_sha256'] = {
                'memory_txt': save_store._sha256_bytes(after[rr.FILES[0]]),
                'items_txt': save_store._sha256_bytes(after[rr.FILES[1]]),
                'data_runtime': save_store._runtime_sig(data),
            }
            after[save_store.SAVE_STATE_PATH] = save_store._json_bytes(st_bundle)
            after[save_store.MEMORY_STORE_PATH] = save_store._json_bytes(save_store.normalize_memory_store(layers_bundle))
        before_cast_sc = scene_cast(before_presence, before_mem, before_presence['徐志北']['location'])
        before_intl_sc = (before_world.get('intimate') if isinstance(before_world, dict) else None) or {}
        listeners = ['徐志北', *save_store.room_actors(before_intl_sc, before_cast_sc)]
        reply_listeners = ['徐志北', *scene_cast(presence, after_mem, presence['徐志北']['location'])]
        if charged and cost['kind']=='item':
            listeners = reply_listeners = ['徐志北']
        elif scene_known_by is not None:
            reply_listeners = list(scene_known_by)
        slim_audit = copy.deepcopy(body['audit'])
        if isinstance(slim_audit, dict) and isinstance(slim_audit.get('reservation'), dict):
            slim_audit['reservation'].pop('before_memory', None)
            slim_audit['reservation'].pop('before_save_state', None)
        if charged and isinstance(settlement, dict):
            if settlement.get('phone_events'):
                slim_audit['phone_events'] = list(settlement['phone_events'])
            if isinstance(settlement.get('clock'), dict):
                slim_audit['clock'] = dict(settlement['clock'])
        accepted = {'version': 1, 'id': request_id, 'sequence': sequence, 'count': count,
                    'input': body['input'], 'input_kind': 'action' if op else 'dialogue',
                    'messages': body['messages'], 'handoff': body['handoff'], 'operation': op,
                    'known_by': sorted(set(listeners) & set(reply_listeners)),
                    'input_known_by': listeners, 'messages_known_by': reply_listeners,
                    'location': before_presence['徐志北']['location'],
                    'after_location': presence['徐志北']['location'],
                    **({'clock': dict(settlement['clock'])} if (charged and isinstance(settlement, dict) and isinstance(settlement.get('clock'), dict)) else {}),
                    'created_at': time.time(), 'cost': cost, 'audit': slim_audit}
        pb_obj = None
        if modern:
            accepted.update(version=2, decision=body['decision'], selection=body['selection'], before_world=before_world)
            if charged:
                accepted.update(settlement=settlement, resolution=body['resolution'])
            cs_pb = (body.get('audit') or {}).get('cluster_seal_playback') if isinstance(body.get('audit'), dict) else None
            if isinstance(cs_pb, dict):
                tot_msgs_pb = len(body.get('messages') or [])
                rev_pb = max(0, min(tot_msgs_pb, int(cs_pb.get('revealed') or 0)))
                done_pb = bool(cs_pb.get('completed')) and (rev_pb >= tot_msgs_pb)
                # Refresh against live pending-cluster.json so silent background seal never rewinds player progress.
                live_cl_path = store.root / '.round-runtime/story/pending-cluster.json'
                if live_cl_path.is_file():
                    try:
                        live_cl = json.loads(live_cl_path.read_bytes())
                        live_beats = live_cl.get('beats') if isinstance(live_cl, dict) else None
                        if isinstance(live_beats, list) and live_beats:
                            live_last = live_beats[-1] if isinstance(live_beats[-1], dict) else {}
                            live_last_msgs = live_last.get('messages') if isinstance(live_last.get('messages'), list) else []
                            pb_offset = max(0, int(cs_pb.get('offset') or 0))
                            live_rev = pb_offset + max(0, min(len(live_last_msgs), int(live_last.get('revealed') or 0)))
                            rev_pb = max(rev_pb, min(tot_msgs_pb, live_rev))
                            done_pb = (bool(cs_pb.get('completed')) or bool(live_last.get('completed'))) and (rev_pb >= tot_msgs_pb)
                    except (OSError, ValueError, TypeError):
                        pass
                pb_obj = {'version': 1, 'segment_id': request_id, 'revealed': rev_pb, 'completed': done_pb}
            else:
                pb_obj = {'version': 1, 'segment_id': request_id, 'revealed': 0, 'completed': False}
            after[PLAYBACK] = rr._json(pb_obj)
        after[ARCHIVE + '/' + f'{sequence:012d}.json'] = rr._json(accepted)
        # Dual-write rolling recent 12 segments + playback into self-contained 存档/近期演播.json.
        recent_path = store._path(rr.RECENT_PLAYBACK)
        existing_recent = save_store.default_recent()
        if recent_path.is_file():
            try:
                existing_recent = json.loads(recent_path.read_text(encoding='utf-8'))
            except ValueError:
                existing_recent = save_store.default_recent()
        updated_recent = save_store.append_recent_segment(existing_recent, accepted, playback_state=pb_obj)
        after[rr.RECENT_PLAYBACK] = rr._json(updated_recent)
        # Fold staged phone_store mutations (mute_flip / seized / bridge consume / initial phone sync) & cluster/micro cleanup atomically into the same RoundStore 2PC WAL.
        staged_phone = stage / save_store.PHONE_STORE_PATH
        try:
            import micro_interaction as _mi_wal
            ep_file_w = store.root / '.round-runtime/save-epoch.json'
            cur_ep_w = ''
            if ep_file_w.is_file():
                try:
                    cur_ep_w = str(json.loads(ep_file_w.read_bytes()).get('epoch') or '')
                except Exception:
                    cur_ep_w = ''
            if staged_phone.is_file():
                rt_wal = json.loads(staged_phone.read_text(encoding='utf-8'))
                if cur_ep_w and str(rt_wal.get('save_epoch') or '') != cur_ep_w:
                    rt_wal['save_epoch'] = cur_ep_w
                    rt_wal['pending_bridge'] = []
                    rt_wal['sent_in_gap'] = 0
                    rt_wal['pending_sends'] = 0
                    rt_wal['pending_send_locks'] = []
                    rt_wal['gap_anchor_id'] = ''
                    rt_wal['meetup_gap_anchor_id'] = ''
                    rt_wal['pending_mute_flip_adr'] = False
            else:
                rt_wal = _mi_wal.load_phone_runtime(store.root, save_epoch=cur_ep_w or None)
            phone_wal_dirty = staged_phone.is_file()
            is_seal_w = bool((body.get('audit') or {}).get('cluster_seal'))
            cost_kind_w = str((cost or {}).get('kind') or '') if isinstance(cost, dict) else ''
            if modern and not is_seal_w and cost_kind_w not in ('item', 'pause'):
                _mi_wal.consume_phone_bridge(
                    store.root, cur_ep_w, new_anchor_id=str(accepted.get('id') or ''), persist=False, rt_in=rt_wal,
                )
                phone_wal_dirty = True
            elif modern and is_seal_w:
                sealed_ids_w = {
                    str(bid) for bid in ((((body.get('audit') or {}).get('cluster_batch') or {}).get('beat_ids')) or ())
                    if str(bid)
                }
                new_seal_id = str(accepted.get('id') or '')
                if new_seal_id and sealed_ids_w:
                    if str(rt_wal.get('gap_anchor_id') or '') in sealed_ids_w:
                        rt_wal['gap_anchor_id'] = new_seal_id
                        phone_wal_dirty = True
                    if str(rt_wal.get('meetup_gap_anchor_id') or '') in sealed_ids_w:
                        rt_wal['meetup_gap_anchor_id'] = new_seal_id
                        phone_wal_dirty = True
            if modern and isinstance(pb_obj, dict):
                st_for_phone = st_bundle if 'st_bundle' in locals() and isinstance(st_bundle, dict) else save_store.load_bundle(stage)[0]
                if pb_obj.get('completed'):
                    _mi_wal.sync_story_phone_events(store.root, cur_ep_w, [accepted], st_for_phone, persist=False, rt_in=rt_wal)
                    phone_wal_dirty = True
                elif int(pb_obj.get('revealed') or 0) > 0:
                    partial_acc = {
                        **accepted,
                        'messages': list(accepted.get('messages') or [])[:int(pb_obj['revealed'])],
                        '_partial_sync': True,
                    }
                    _mi_wal.sync_story_phone_events(store.root, cur_ep_w, [partial_acc], st_for_phone, persist=False, rt_in=rt_wal)
                    phone_wal_dirty = True
            if phone_wal_dirty:
                rt_wal['version'] = save_store.PHONE_SCHEMA_VERSION
                rt_wal['updated_at'] = time.time()
                after[save_store.PHONE_STORE_PATH] = rr._json(rt_wal)
        except Exception:
            if staged_phone.is_file():
                after[save_store.PHONE_STORE_PATH] = staged_phone.read_bytes()
        if modern:
            if (store.root / '.round-runtime/story/micro-beats.json').exists():
                after['.round-runtime/story/micro-beats.json'] = None
            if bool((body.get('audit') or {}).get('cluster_seal')) and (store.root / '.round-runtime/story/pending-cluster.json').exists():
                after['.round-runtime/story/pending-cluster.json'] = None
        return after
    finally:
        shutil.rmtree(stage)


def _source_ref(memory, entry, offset, layer):
    begin = memory.index(entry,offset)
    return {'layer':layer, 'range':entry.split('】',1)[0]+'】', 'path':rr.FILES[0],
            'start_line':memory.count('\n',0,begin)+1,
            'end_line':memory.count('\n',0,begin+len(entry))+1, 'characters':len(entry)}


def _relevance(text, query):
    chunks = re.findall(r'[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}',query)
    terms = {term for chunk in chunks for term in ([chunk] if chunk.isascii() else [chunk[i:i+2] for i in range(len(chunk)-1)])}
    terms -= {'继续','今天','怎么','一下','这里','当前','剧情','自己','安排'}
    return sum(term in text for term in terms)


def _project_memory_header(header, *, cast=None, is_single=True):
    """Strip redundant snapshot and bulky machine blocks from pre-L1 projection to stay permanently below context_chars//2."""
    if not header:
        return ''
    text = re.sub(r'^#[^\n]*\n+', '', header)
    text = re.sub(r'\n*【当前激活微状态】[\s\S]*?(?=\n={5,}|\n▶ 上回合历史快照|\n【|\Z)', '', text)
    text = re.sub(r'\n*▶ 上回合历史快照[\s\S]*?(?=\n={5,}\n【当前持久化状态与BUFF】|\n【当前持久化状态与BUFF】|\Z)', '', text)
    for anchor in ('【回合计数器】', '【商城与回响状态】', '【商业情报与杠杆状态】', '【世界导演状态】', '【回合生命周期】'):
        text = re.sub(rf'\n*{re.escape(anchor)}[\s\S]*?(?=\n【|\Z)', '', text)
    if not is_single:
        text = re.sub(r'\n*【情欲与空间态势】[\s\S]*?(?=\n【|\Z)', '', text)
        # Foreground writer sanitization: hide raw 发现几率, offstage NPC coordinates, and host points/EXP.
        text = re.sub(r'\s*\|\s*发现几率\s*\d+%?', '', text)
        if cast is not None:
            visible_who = set(cast) | {'徐志北'}
            def _filter_presence(match):
                kept = []
                for line in match.group(1).splitlines():
                    stripped = line.strip()
                    if not stripped:
                        continue
                    who = stripped.split('：', 1)[0].strip()
                    if who in visible_who:
                        kept.append(line)
                return '【人物所在】\n' + '\n'.join(kept) + ('\n' if kept else '')
            text = re.sub(r'【人物所在】\n([\s\S]*?)(?=\n【|\n={5,}|\Z)', _filter_presence, text)
        def _strip_host_points(match):
            parts = [seg.strip() for seg in match.group(1).split('|') if not re.match(r'^(?:积分|经验值)\s+', seg.strip())]
            return '[系统宿主] ' + ' | '.join(parts)
        text = re.sub(r'^\[系统宿主\]\s*(.*)$', _strip_host_points, text, flags=re.M)
    text = re.sub(r'(?:\n={5,}\s*){2,}', '\n==================================================\n', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


_LAYER_PRIORITY = {'L1': 4, 'L2': 3, 'L3': 2, 'L4': 1}


def memory_context(root, memory, query, runtime, *, cast=None, location='', is_single=True):
    """Select complete source entries; omitted entries remain addressable by exact ranges."""
    engine=rr._engine(Path(root),Path(root));layers=engine._parse_memory_layer_items(memory)
    limits=sp.memory_policy(root);budget=limits['context_chars']
    entries=[];cursor=memory.index('▲ 第一层：')
    for layer,items in layers.items():
        for intra_idx, item in enumerate(items):
            ref=_source_ref(memory,item,cursor,layer)
            cursor=memory.index(item,cursor)+len(item)
            entries.append((item,ref,intra_idx))
    raw_header=memory[:memory.index('▲ 第一层：')].strip()
    header=_project_memory_header(raw_header, cast=cast, is_single=is_single)
    chosen=[];used=0
    # Compact projected machine state stays far below budget//2; only a pathological header falls back to explicit read.
    head=header if len(header)<=budget//2 else ''
    used=len(head)
    enriched_query = ' '.join(s for s in (query or '', location or '', ' '.join(cast or ())) if s)
    l4_indices = [i for i, (item, ref, _) in enumerate(entries) if ref['layer'] == 'L4' and len(item) <= 240]
    pinned_l4 = set(l4_indices[-2:])
    rel_scores = [_relevance(item, enriched_query) for item, _, _ in entries]
    raw_query_scores = [_relevance(item, query or '') for item, _, _ in entries]
    ranked=sorted(
        enumerate(entries),
        key=lambda pair:(
            pair[1][1]['layer']=='L1',
            pair[0] in pinned_l4,
            rel_scores[pair[0]],
            _LAYER_PRIORITY.get(pair[1][1]['layer'],0),
            pair[1][2],
        ),
        reverse=True,
    )
    for index,(item,ref,_intra) in ranked:
        if used+len(item)+1<=budget:
            chosen.append(index);used+=len(item)+1
    selected=set(chosen)
    projected='\n'.join(([head] if head else [])+[entries[i][0] for i in sorted(selected)])
    omitted=[ref for i,(_,ref,_intra) in enumerate(entries) if i not in selected]
    index_refs=[entries[i][1] for i,_ in ranked if i not in selected][:limits['index_entries']]
    recalled_old=[
        {'layer': entries[i][1]['layer'], 'range': entries[i][1]['range'], 'body': entries[i][0]}
        for i, _ in ranked
        if i in selected and entries[i][1]['layer'] != 'L1' and raw_query_scores[i] > 0
    ][:3]
    number=runtime['last_closed'] if runtime['phase']=='resting' and runtime['last_closed'] else runtime['memory_round']
    current=next(((item,ref) for item,ref,_intra in entries if ref['layer']=='L1' and item.startswith('【'+str(number)+'】')),None)
    required=[];allowed=list(index_refs)
    def demand(ref):
        if ref not in allowed:allowed.append(ref)
        if ref not in required:required.append(ref)
    if not head and raw_header:
        demand({'path':rr.FILES[0],'start_line':1,'end_line':memory[:memory.index('▲ 第一层：')].count('\n'),'characters':len(raw_header),'layer':'state'})
    current_ref=None
    if current:
        item,current_ref=current
        if current_ref not in [entries[i][1] for i in selected]:demand(current_ref)
    transfer_sources={}
    is_v2_mem_store = (Path(root) / save_store.MEMORY_STORE_PATH).is_file()
    if (not is_v2_mem_store) and current is None and len(layers['L1'])==3:
        for key,layer,source in [('l1_to_l2_condensed','L1',layers['L1'][:1]),
                                  ('l2_to_l3_summary','L2',layers['L2'] if len(layers['L2'])==10 else []),
                                  ('l3_to_l4_summary','L3',layers['L3'] if len(layers['L2'])==10 and len(layers['L3'])==10 else [])]:
            if source:
                refs=[ref for item,ref,_intra in entries if ref['layer']==layer and item in source]
                transfer_sources[key]=refs
                for ref in refs:
                    if ref not in [entries[i][1] for i in selected]:demand(ref)
    return {'text':projected,'selected':[entries[i][1] for i in sorted(selected)],
            'all_entries':[{'source':ref,'preview':item[:80]} for item,ref,_intra in entries],
            'all_refs':[ref for _,ref,_intra in entries],
            'recalled_old_entries': recalled_old,
            'omitted_count':len(omitted),'index':index_refs,'allowed':allowed,'required':required,
            'current':current_ref,'transfers':transfer_sources,'limits':limits}


def bounded_history(candidates, limits):
    chosen=[];used=2
    for path,safe in reversed(candidates):
        size=len(json.dumps(safe,ensure_ascii=False,separators=(',',':')))+1
        if len(chosen)>=limits['history_turns'] or (chosen and used+size>limits['history_chars']):
            break
        chosen.append((path,safe));used+=size
    return list(reversed(chosen))


def encode_live_packet(data):
    """Lossless physical line breaks between JSON tokens, including nested objects."""
    raw=json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    out=[];quoted=False;escaped=False
    for char in raw:
        out.append(char)
        if quoted:
            if escaped:escaped=False
            elif char=='\\':escaped=True
            elif char=='"':quoted=False
        elif char=='"':quoted=True
        elif char in '{[,':out.append('\n')
        elif char in '}]':out.append('\n')
    return (''.join(out).rstrip('\n')+'\n').encode('utf-8')


def packet_read_ranges(raw):
    """Bound returned source text rather than counting many short JSON syntax lines."""
    lines=raw.decode('utf-8').splitlines();ranges=[];begin=1;chars=0;byte_count=0
    for number,line in enumerate(lines,1):
        cost=len(line)+len(str(number))+4
        encoded=len(line.encode('utf-8'))+len(str(number))+4
        if number>begin and (chars+cost>9000 or byte_count+encoded>24000):
            ranges.append({'start_line':begin,'end_line':number-1})
            begin=number;chars=0;byte_count=0
        chars+=cost;byte_count+=encoded
    if lines:ranges.append({'start_line':begin,'end_line':len(lines)})
    return ranges


def _describe_operation_context(resolved, state, bundle_state, mem_text, *, origin_bridge=None):
    """Build rich deterministic context for explicit travel/item/device operations so Stage 1 narrates accurate physical facts."""
    if not isinstance(resolved, dict):
        return None
    code = resolved.get('code')
    if code == 'move_player':
        origin = str((state or {}).get('location') or '')
        dest = str(resolved.get('destination') or '')
        origin_cast = list((state or {}).get('cast') or ())
        comps = _normalize_move_companions(resolved.get('companions'), origin_cast, strict=False)
        dest_residents = [
            c for c in scene_cast((state or {}).get('presence') or {}, mem_text, dest)
            if c not in comps
        ]
        mind_map = (bundle_state.get('npc_mind') or {}) if isinstance(bundle_state, dict) else {}
        resentful_comps = [
            c for c in comps
            if int(((mind_map.get(c) or {}).get('resentment') or 0)) >= 30
        ]
        if comps:
            comp_str = '、'.join(comps)
            res_note = (
                f"；注意：{'、'.join(resentful_comps)}当前对主角存有明显戒备或委屈裂痕，同行途中与落座后须保留冷淡疏离或警惕分寸，严禁强行演成无脑顺从粘人"
                if resentful_comps else ''
            )
            dest_note = (
                f"目的地原住民（已在场）：{'、'.join(dest_residents)}（严禁让原住民凭空知晓出发地或途中仅你与同行人共知的私密对话）。"
                if dest_residents else '目的地当前无其他原住民，抵达后即为你们的同处空间。'
            )
            instr = (
                f"玩家本轮携同在场角色【{comp_str}】从「{origin}」一同前往「{dest}」{res_note}。"
                f"严禁生硬瞬移切图：请先用 1～2 拍自然衔接在「{origin}」的起身收尾、携同出发与路上/车内片刻余温，"
                f"再自然切入推门抵达「{dest}」后的现场互动。{dest_note}"
            )
        else:
            left_behind = [c for c in origin_cast if c != '徐志北']
            depart_note = f"（原地点「{origin}」的 {'、'.join(left_behind)} 留在原地，严禁写成同行或在新地点出场）" if left_behind else ''
            dest_note = (
                f"抵达「{dest}」时原本在场的人物为：{'、'.join(dest_residents)}。"
                if dest_residents else f"抵达「{dest}」时此处暂无其他人物在场。"
            )
            instr = (
                f"玩家本轮独自从「{origin}」前往「{dest}」{depart_note}。"
                f"严禁生硬瞬移切图：请先用 1 拍简短交代离开「{origin}」的动身过渡（不拉原地点角色入新场），"
                f"再自然落入抵达「{dest}」后的实时画面。{dest_note}"
            )
        out_move = {
            'kind': 'move_player',
            'origin': origin,
            'destination': dest,
            'companions': comps,
            'destination_residents': dest_residents,
            'instruction': instr,
        }
        if origin_bridge:
            out_move['origin_bridge'] = origin_bridge
        return out_move
    active_list = (bundle_state.get('items') or {}).get('active') or []
    deployed_list = (bundle_state.get('items') or {}).get('deployed') or []
    if code == 'inspect_deployed':
        dev = next((it for it in deployed_list if it.get('id') == resolved.get('item_id')), None)
        if not dev:
            return None
        dev_loc = dev.get('location', '')
        channel = save_store.device_channel(dev)
        if not channel:
            return None
        import injection_core as ic
        intl = bundle_state.get('intimate') or {}
        sub = intl.get('sub_location','')
        pres_map = bundle_state.get('presence') or {}
        same_room_dev = bool(
            state.get('location') == dev_loc
            and intl.get('room_confirmed')
            and ic.zone_matches_scene(dev, dev_loc, sub)
            and ic.spot_matches_sub_location(dev.get('spot'), sub)
        )
        remote_cast = save_store.resolve_device_remote_cast(
            bundle_state, pres_map, state.get('location', ''), dev, same_room=same_room_dev,
        )
        eff = dev['system_effect']
        if 'aroma' in eff:
            instr = (
                f"玩家正通过手机端查验暗藏于【{dev_loc} · {dev.get('spot') or '隐蔽角落'}】的定时扩香装置「{dev['name']}」的运行状态与香氛余量。"
                "该装置仅在同室互动时自动缓释香氛、无监控画面或拾音功能；请用 1~2 句 [N]/[A:徐志北] 自然描写确认雾化运行正常与余量状态（严禁凭空透视远程人物画面或输出远程对话）。"
            )
            return {
                'kind': 'inspect_deployed',
                'device': {
                    'id': dev['id'], 'name': dev['name'], 'location': dev_loc,
                    'spot': dev.get('spot') or '隐蔽角落', 'hidden': bool(dev.get('hidden', True)),
                    'installed_clock': dev.get('installed_clock', ''), 'desc': dev.get('desc', ''),
                },
                'remote_location': dev_loc,
                'remote_cast': [],
                'instruction': instr,
            }
        rule = '只描述已确认的声音，禁止画面或视觉推断' if channel=='audio' else '只描述已确认的可见动作，禁止声音或台词'
        sub_hint_d = str(dev.get('sub_location') or '').strip()
        spot_scope = f"{dev_loc}·{sub_hint_d + '·' if sub_hint_d else ''}{dev.get('spot') or '隐蔽角落'}"
        return {'kind':'inspect_deployed', 'channel':channel,
                'device':{k:dev.get(k) for k in ('id','name','location','sub_location','spot','hidden','installed_clock')},
                'remote_location':dev_loc,'remote_cast':remote_cast,
                'instruction': f'检查部署于【{spot_scope}】的{dev["name"]}。{rule}。画面/声场仅覆盖该具体点位，勿把同栋其他房间的无关人员硬塞入镜。可观测候选名单：'
                               + ('、'.join(remote_cast) if remote_cast else '缺少同室依据，只描述设备状态，不能推断无人。')}
    if code == 'deploy_item':
        item = next((it for it in active_list if it.get('id') == resolved.get('item_id')), None)
        if not item:
            return None
        spot = resolved.get('spot') or '隐蔽角落'
        hidden = bool(resolved.get('hidden', True))
        return {
            'kind': 'deploy_item',
            'item': {'id': item['id'], 'name': item['name'], 'desc': item.get('desc', ''), 'system_effect': item.get('system_effect', '')},
            'location': state.get('location', ''),
            'spot': spot,
            'hidden': hidden,
            'instruction': (
                f"玩家将「{item['name']}」{'暗中隐蔽' if hidden else '公开'}安装于【{state.get('location', '')} · {spot}】。"
                + ("当前室内有他人在场，须描写主角借动作掩护悄然落位的紧张感与被瞥见风险，不直接戳破。" if (hidden and state.get('cast')) else "可自然描写安装固定与调试成功的触感细节。")
            ),
        }
    if code == 'retrieve_item':
        dev = next((it for it in deployed_list if it.get('id') == resolved.get('item_id')), None)
        if not dev:
            return None
        desc_short = str(dev.get('desc') or '').strip()[:80]
        return {
            'kind': 'retrieve_item',
            'device': {
                'id': dev['id'], 'name': dev['name'], 'location': dev.get('location', ''),
                'spot': dev.get('spot', ''), 'desc': desc_short,
            },
            'instruction': (
                f"玩家在【{dev.get('location', '')} · {dev.get('spot') or '原位'}】将先前部署的「{dev['name']}」"
                + (f"（{desc_short}）" if desc_short else "")
                + "悄然拆除收回随身。"
            ),
        }
    if code == 'batch_item_actions':
        sub_contexts = []
        instructions = []
        for sub_op in (resolved.get('actions') or []):
            if isinstance(sub_op, dict) and sub_op.get('code') in ('transfer_item', 'use_item'):
                sc_ctx = _describe_operation_context(sub_op, state, bundle_state, mem_text)
                if isinstance(sc_ctx, dict):
                    sub_contexts.append(sc_ctx)
                    if sc_ctx.get('instruction'):
                        instructions.append(sc_ctx['instruction'])
        if not sub_contexts:
            return None
        return {
            'kind': 'batch_item_actions',
            'count': len(sub_contexts),
            'items': sub_contexts,
            'instruction': (
                f"玩家在本轮行动中一并执行了 {len(sub_contexts)} 项道具交互（须自然融在同一幕流畅连贯的动作与反应里，切忌生硬拆成流水账）：\n"
                + '\n'.join(f'{i + 1}. {ins}' for i, ins in enumerate(instructions))
            ),
        }
    if code == 'use_recovery_item':
        item = next((it for it in active_list if it.get('id') == resolved.get('item_id')), None)
        if not item:
            return None
        cur_qty = max(1, int(item.get('quantity', 1) or 1))
        use_qty = max(1, min(cur_qty, int(resolved.get('quantity') or 1)))
        after_qty = max(0, cur_qty - use_qty)
        qty_note = f'最后{use_qty}份用尽' if after_qty == 0 else f'消耗{use_qty}份，用后余{after_qty}份'
        desc_txt = str(item.get('desc') or '').strip()[:120]
        return {
            'kind': 'use_recovery_item',
            'item': {'id': item['id'], 'name': item['name'], 'desc': desc_txt, 'quantity': use_qty},
            'quantity_after': after_qty,
            'instruction': (
                f"玩家原地顺手服用/使用了 {use_qty} 份随身提神物品「{item['name']}」（{desc_txt}；{qty_note}）以缓和疲惫、提振精神。"
                "请以1～2句简短日常感官动作（口感、清凉/苦香、呼吸微定）自然带过；"
                "严禁推进游戏时间、严禁凭空推进新剧情或触发数值跳步。"
            ),
        }
    if code == 'use_item':
        item = next((it for it in active_list if it.get('id') == resolved.get('item_id')), None)
        if not item:
            return None
        target = resolved.get('target') or '当前场景'
        target_kind = str(resolved.get('target_kind') or '').strip().lower()
        target_object = str(resolved.get('target_object') or '').strip()
        eff = str(item.get('system_effect') or '')
        is_host_law = save_store.is_host_law_effect(eff)
        if is_host_law:
            target = '徐志北'
            target_kind = 'self'
            target_object = ''
        eff_human = humanize_item_effect(eff)
        umode = str(item.get('usage_mode') or '')
        is_reusable = (umode == 'reusable_tool')
        cur_qty = max(1, int(item.get('quantity', 1) or 1))
        use_qty = 1 if is_reusable else max(1, min(cur_qty, int(resolved.get('quantity') or 1)))
        if is_reusable:
            use_boundary = '随身永久工具，用后保留'
        elif cur_qty <= use_qty:
            use_boundary = f'消耗品，本次最后{use_qty}份用尽'
        else:
            use_boundary = f'消耗品，消耗{use_qty}份，用后余{cur_qty - use_qty}份'
        desc_txt = str(item.get('desc') or '').strip()[:140]
        qty_prefix = f'{use_qty}份' if use_qty > 1 else ''
        if is_host_law:
            use_instr = (
                f"玩家在本轮行动中暗中启运随身宿主法则器物「{item['name']}」（仅作用于徐志北自身；{use_boundary}；质感与用法：{desc_txt}）。"
                f"该器物触发【{eff_human}】，请自然描写徐志北体内气血回涌、呼吸沉稳、疲乏散去与精力充沛的体感（严禁误写为对女主的催情效果，禁直呼机制或数值词）。"
            )
        elif target_kind == 'object' or (target_object and target == '徐志北'):
            use_instr = (
                f"玩家提议由徐志北对具体物件/目标「{target_object}」使用道具「{qty_prefix}{item['name']}」（仅作用于该物件，严禁误写成对在场人物或室内氛围生效；{use_boundary}；质感与用法：{desc_txt}）。"
                + (f"如实际使用，写清徐志北对准或接触该物件的具体动作与所得反馈，仅按已登记用途【{eff_human}】描写，不凭空越权或穿帮。" if eff_human else "请围绕该物件自然描写使用动作与现场结果。")
            )
        elif target_kind == 'self' or target in ('徐志北', '自身', '系统宿主'):
            use_instr = (
                f"玩家提议对徐志北自身使用道具「{qty_prefix}{item['name']}」（仅作用于徐志北自身，严禁误写成对在场女主或室内氛围生效；{use_boundary}；质感与用法：{desc_txt}）。"
                + (f"如实际使用，写清徐志北自用的具体动作与体感反馈，仅按已登记用途【{eff_human}】描写。" if eff_human else "请自然描写徐志北自用该道具的动作与体感。")
            )
        elif target_kind == 'zone' or target in ('室内', '室内氛围', '当前场景'):
            spot_txt = f"；局部落点：{target_object}" if target_object else ''
            use_instr = (
                f"玩家提议在当前空间使用道具「{qty_prefix}{item['name']}」（作用于当前室内环境/氛围{spot_txt}；{use_boundary}；质感与用法：{desc_txt}）。"
                + (f"如实际使用，写清启用动作与空间内的细微变化，仅按已登记用途【{eff_human}】描写，不推断同意、泄密或态度改变。" if eff_human else "请将道具启用后的空间氛围变化自然融入本幕。")
            )
        else:
            use_instr = (
                f"玩家提议使用道具「{qty_prefix}{item['name']}」（目标：{target}；{use_boundary}；质感与用法：{desc_txt}）。"
                + (f"如实际使用，在同一句写清物品、对象和具体动作。拒绝或仅持有不生效。仅按已登记用途【{eff_human}】描写，不推断同意、泄密或态度改变。" if eff_human else "请将道具实物触感与用法自然融入本幕互动。")
            )
        return {
            'kind': 'use_item',
            'item': {
                'id': item['id'], 'name': item['name'], 'usage_mode': umode,
                'quantity': use_qty, 'desc': desc_txt, 'effect': eff_human, 'consumption': use_boundary,
                **({'has_buff': True} if eff.startswith('buff:') else {}),
                **({'is_host_law': True} if is_host_law else {}),
            },
            'target': target,
            **({'target_kind': target_kind} if target_kind else {}),
            **({'target_object': target_object} if target_object else {}),
            'instruction': use_instr,
        }
    if code == 'transfer_item':
        item = next((it for it in active_list if it.get('id') == resolved.get('item_id')), None)
        if not item:
            return None
        qty = resolved.get('quantity') or item.get('quantity', 1)
        recipient = str(resolved.get('recipient') or '')
        cat = str(item.get('category') or '').strip().lower()
        item_blob = f"{item.get('name', '')} {item.get('desc', '')}"
        is_intimate_gift = (
            cat == 'sensual'
            or bool(re.search(r'丝袜|黑丝|白丝|睡裙|睡衣|内衣|内裤|底裤|蕾丝|束缚|项圈|情趣|吊带|香露|催情', item_blob))
        )
        pref_list = list(item.get('preferred_by') or [])
        is_preferred_gift = bool(recipient and recipient in pref_list)
        privacy = str((bundle_state.get('intimate') or {}).get('privacy') or 'open_public')
        react_guide = (
            f'由{recipient}根据当下意愿回应。收下、暂存、推回和试穿分开写清，未发生的步骤留待之后。'
            '同场有其他人或同时交付多件时，写清谁接了哪一件。'
        )
        if is_intimate_gift:
            react_guide += '涉及贴身物品，考虑她此刻的隐私与场合。'
        if is_preferred_gift:
            react_guide += '这件礼物符合她平时的喜好，仍由她决定是否接收。'
        gift_eff = str(item.get('system_effect') or '').strip()
        gift_eff_human = humanize_item_effect(gift_eff) if gift_eff.startswith('buff:') else ''
        fused_from = list(item.get('fused_from') or [])
        if fused_from or gift_eff_human:
            src_note = f"由「{' + '.join(fused_from)}」暗中改制融合，" if fused_from else ''
            eff_note = f"内藏【{gift_eff_human}】；" if gift_eff_human else ''
            react_guide += (
                f"【宿主私下改装暗线·禁NPC凭空读心看穿】该礼{src_note}{eff_note}"
                "外表看似寻常礼赠，若对方收下并凑近嗅闻/贴身接触，可自然写出细微温热、气息发软或防备渐松的隐秘质感（严禁直呼机制词或当场拆穿暗料）。"
            )
        wear_after = bool(resolved.get('wear_after'))
        wear_guide = ''
        if wear_after and recipient in save_store.HEROINES:
            w_meta_tr = save_store.infer_wardrobe_meta(item)
            if w_meta_tr:
                import injection_core as ic_mod
                gate_tr = ic_mod.evaluate_wardrobe_wear_gate(
                    bundle_state, recipient, {'name': item['name'], 'desc': item.get('desc', ''), 'wardrobe': w_meta_tr},
                    privacy=privacy, in_story=True,
                )
                st_tr = gate_tr.get('story_stance', 'flustered_comply')
                vis_tr, _ = save_store.split_wardrobe_sensory_tags(w_meta_tr.get('sensory_tags') or ())
                tags_tr = '、'.join(vis_tr)
                wear_guide = f'玩家请{recipient}试穿或戴上。外观材质{tags_tr or "见物品说明"}（内在效果仅当事人真实穿用后可感，旁人不可见）。'
                if st_tr not in ('willing', 'flustered_comply'):
                    wear_guide += f'当前不宜换穿（{gate_tr.get("story_reason", "")}），收礼与否另判。'
        return {
            'kind': 'transfer_item',
            'item': {
                'id': item['id'], 'name': item['name'], 'desc': item.get('desc', ''),
                **({'fused_from': fused_from} if fused_from else {}),
                **({'effect': gift_eff_human} if gift_eff_human else {}),
                **({'has_buff': True} if gift_eff.startswith('buff:') else {}),
            },
            'recipient': recipient,
            'quantity': qty,
            'wear_after': wear_after,
            'is_intimate_gift': is_intimate_gift,
            'is_preferred_gift': is_preferred_gift,

            'instruction': f"玩家试图将「{item['name']}」×{qty} 亲手赠予在场的 {recipient}（{item.get('desc', '')[:80]}）；{react_guide}{wear_guide}",
        }
    if code == 'keepsake_action':
        ks_list = (bundle_state.get('intimate') or {}).get('keepsakes') or []
        ks = next((it for it in ks_list if isinstance(it, dict) and it.get('id') == resolved.get('keepsake_id')), None)
        if not ks:
            return None
        owner = ks.get('owner', '')
        kname = ks.get('name', '')
        act_type = resolved.get('action_type', '')
        cond_lbl = save_store.KEEPSAKE_CONDITION_LABELS.get(ks.get('condition', ''), '尚带余香')
        method_lbl = save_store.KEEPSAKE_METHOD_LABELS.get(ks.get('method', ''), '私密留存')
        aware_str = '失主此前已知晓' if ks.get('owner_aware') else '失主此前浑然未觉'
        if act_type == 'sniff_play':
            inst = (
                f"玩家取出私密珍藏「{owner}的{kname}」（来源：{method_lbl}；状态：{cond_lbl}；{aware_str}）私下嗅闻把玩。"
                + ("当前室内仍有他人在场，须刻画背身/掩饰的禁忌紧张感与随时被瞥见的窒息节奏；" if state.get('cast') else "独处时刻画布料质感、残留体温/体香与主角欲望急剧上涌的感官细节；")
                + "严禁代打高潮或擅自射精，仅呈现欲望翻涌与把玩张力。"
            )
        elif act_type == 'confront':
            inst = (
                f"玩家当着在场的 {owner} 面亮出私密珍藏「{kname}」（来源：{method_lbl}；状态：{cond_lbl}；{aware_str}）以试探其反应。"
                f"只写 {owner} 实际看见的物品和当下答复，不替她推断来历。"
            )
        elif act_type == 'use_intimate':
            inst = f"玩家拿出「{owner}的{kname}」，询问她是否愿意再用。等她明确回应，可以拒绝、改法或收起。"
        else:
            inst = (
                f"玩家将此前收存的「{owner}的{kname}」（状态：{cond_lbl}；{aware_str}）悄然放回原处或留置在 {owner} 容易发现的隐蔽位置。"
                f"请细腻刻画归还时的潜行动作与布料折痕/微潮痕迹留下的后续悬念。"
            )
        return {
            'kind': 'keepsake_action',
            'keepsake': {
                'id': ks['id'], 'owner': owner, 'name': kname,
                'kind': ks.get('kind', ''), 'method': ks.get('method', ''),
                'condition': ks.get('condition', ''), 'owner_aware': bool(ks.get('owner_aware')),
                'desc': ks.get('desc', ''),
            },
            'action_type': act_type,
            'instruction': inst,
        }
    if code == 'equip_wardrobe':
        import injection_core as ic_mod
        rec = str(resolved.get('recipient') or '').strip()
        wid = str(resolved.get('item_id') or '').strip()
        w_item = ic_mod.find_wardrobe_owned_item(bundle_state, rec, wid)
        if not w_item:
            return None
        w_meta = w_item.get('wardrobe') if isinstance(w_item.get('wardrobe'), dict) else {}
        priv_eq = str(((bundle_state.get('intimate') or {}).get('privacy')) or 'open_public')
        gate = ic_mod.evaluate_wardrobe_wear_gate(bundle_state, rec, w_item, privacy=priv_eq, in_story=True)
        stance = gate['story_stance']
        slot_lbl = save_store.WARDROBE_SLOT_LABELS.get(str(w_meta.get('slot') or ''), '服饰')
        bold_lbl = save_store.WARDROBE_BOLDNESS_LABELS.get(int(w_meta.get('boldness') or 2), '贴身')
        vis_eq, _ = save_store.split_wardrobe_sensory_tags(w_meta.get('sensory_tags') or ())
        tags_str = '、'.join(vis_eq)
        stance_guide = ('由她决定是否换穿，明确拒绝立刻生效。' if stance in ('willing','flustered_comply')
                        else '当前不宜换穿，可以搁置或另作安排。')
        wear_hint = str(w_meta.get('wear_prompt_hint') or w_item.get('desc') or '')[:80]
        collar_note = '（单戴颈环不自动附带牵引限制，须实际接上牵引才有约束）' if 'collar_leash' in (w_meta.get('traits') or ()) else ''
        inst = (
            f"玩家取出 {rec} 私人衣橱中的{slot_lbl}「{save_store.strip_wardrobe_channel_tag(w_item['name'])}」（尺度：{bold_lbl}"
            + (f"；外观质感：{tags_str}" if tags_str else '')
            + (f"；穿着形态：{wear_hint}" if wear_hint else '')
            + f"），请她此刻换上。当前防线判定：{gate['story_reason']}。{stance_guide}{collar_note}"
        )
        return {
            'kind': 'equip_wardrobe',
            'recipient': rec,
            'item': {
                'id': w_item['id'],
                'name': w_item['name'],
                'slot': w_meta.get('slot', ''),
                'boldness': int(w_meta.get('boldness') or 2),
                'sensory_tags': list(w_meta.get('sensory_tags') or []),
                'traits': list(w_meta.get('traits') or []),
            },
            'story_stance': stance,
            'instruction': inst,
        }
    return None


_UNSPOKEN_THOUGHT_RE = re.compile(
    r'[（(]\s*(?:心底暗忖|心底暗想|心下暗忖|内心独白|内心|暗忖|暗想|暗道|心想|心里想)\s*[:：][^）)]*[）)]'
    r'|【\s*(?:内心|心声|暗忖)\s*[:：][^】]*】'
)
_PRIVACY_LOCK_CUE_RE = re.compile(
    r'(?<!未)(?<!没)(?<!没有)(?<!并未)(?<!并没有)(?<!不)(?<!不要)(?<!不用)(?<!别)(?<!不可)(?<!切忌)'
    r'(?:反锁|锁紧门|把门锁上|锁上门|落锁|插上门闩)'
)
_OFFROOM_COVERT_CUE_RE = re.compile(
    r'(?<!未)(?<!没)(?<!没有)(?<!并未)(?<!并没有)(?<!不)(?<!不要)(?<!不用)(?<!别)(?<!不可)(?<!切忌)'
    r'(?:背着.{0,6}(?:说|聊|告诉|问|提|找|给|碰|亲|抱|摸)|'
    r'别让.{0,4}(?:知道|听见|发现)|别告诉|不要告诉|'
    r'悄悄(?:说|道|告诉|问|碰|摸|拉|交代|嘱咐)|压低声音|附耳|贴近耳边|耳语|'
    r'私下(?:商量|谈|聊|说|问|交代|约定)|亲吻|吻她|舌吻|爱抚|摸她|搂腰|揽腰|掀裙|伸进衣|揉捏)'
)


def _strip_unspoken_player_thoughts(text):
    """Strip explicit unspoken inner-monologue brackets so private-taint detection only inspects overt actions/speech."""
    return _UNSPOKEN_THOUGHT_RE.sub(' ', str(text or ''))


def _delivery_scope(state, memory, text):
    """Hash only hard session-rotation boundaries (location + canonical cast) so KV prefix cache survives room moves, lock flips, and intimate transitions."""
    ordered_cast = list(dict.fromkeys((state or {}).get('cast') or ()))
    return rr._digest(rr._json([
        (state or {}).get('location', ''),
        ordered_cast,
    ]))


def build_privacy_guard_meta(state, *, text='', op=None, resolution=None):
    """Compute B2 eavesdrop-leak taint metadata for the current turn (single source for pre/post turn & cluster beats)."""
    st = state if isinstance(state, dict) else {}
    ordered_cast = list(dict.fromkeys(st.get('cast') or ()))
    intl = st.get('intimate') if isinstance(st.get('intimate'), dict) else {}
    room_now = save_store.room_actors(intl, ordered_cast)
    room_set = set(room_now)
    off_room = [c for c in ordered_cast if c not in room_set]
    priv_code = str(intl.get('privacy') or 'open_public')

    taints = []  # list of (reason, set_of_witnesses)
    if priv_code == 'locked_private':
        taints.append(('locked_private', set(room_set)))
    if bool(intl.get('scene_active')):
        raw_parts = [p for p in (intl.get('session_participants') or ()) if p in room_set]
        taints.append(('intimate_active', set(raw_parts) if raw_parts else set(room_set)))

    ops = []
    if isinstance(op, dict):
        if op.get('code') == 'batch_item_actions' and isinstance(op.get('actions'), list):
            ops.extend(a for a in op['actions'] if isinstance(a, dict))
        else:
            ops.append(op)
    for one_op in ops:
        code = str(one_op.get('code') or '')
        if code == 'inspect_deployed':
            taints.append(('inspect_deployed', set()))
        elif code == 'keepsake_action':
            act_t = str(one_op.get('action_type') or '')
            w_ks = set() if act_t in ('sniff_play', 'return_secret') else set(room_set)
            taints.append(('keepsake_action', w_ks))
        elif code == 'equip_wardrobe':
            taints.append(('equip_wardrobe', set(room_set)))

    if isinstance(resolution, dict):
        ss = resolution.get('scene_state')
        if isinstance(ss, dict):
            if ss.get('privacy') == 'locked_private':
                taints.append(('res_locked_private', set(room_set)))
            if ss.get('intimate_active') is True:
                taints.append(('res_intimate_active', set(room_set)))
        evs = resolution.get('events')
        if isinstance(evs, list):
            _sensitive_ds_priv_tags = {
                '刺激_视觉', '刺激_嗅觉', '刺激_听觉', '刺激_物理',
                '临界突破_魅力压迫', '临界突破_心理羞辱',
                '高潮_轻度累积', '高潮_中度累积', '高潮_重度累积',
                '触发高潮_绝顶清算', '自慰_暗中纾解',
            }
            ev_targets = set()
            ev_hit = False
            for ev in evs:
                if not isinstance(ev, dict):
                    continue
                grp = str(ev.get('group') or '')
                tags = ev.get('tags') or ()
                is_priv_ev = (
                    (grp == 'shame_events' and bool(tags))
                    or (grp == 'ds_events' and any(t in _sensitive_ds_priv_tags for t in tags))
                )
                if is_priv_ev:
                    ev_hit = True
                    tgt = str(ev.get('target') or '').strip()
                    if tgt in room_set:
                        ev_targets.add(tgt)
            if ev_hit:
                taints.append(('intimate_events', ev_targets if ev_targets else set(room_set)))

    txt = _strip_unspoken_player_thoughts(text)
    if txt.strip():
        if _PRIVACY_LOCK_CUE_RE.search(txt):
            taints.append(('lock_cue', set(room_set)))
        if off_room and _OFFROOM_COVERT_CUE_RE.search(txt):
            taints.append(('offroom_covert', set(room_set)))

    if not taints:
        return {'sensitive': False, 'witnesses': list(room_now), 'reasons': []}
    allowed = None
    reasons = []
    for reason, wset in taints:
        if reason not in reasons:
            reasons.append(reason)
        allowed = set(wset) if allowed is None else (allowed & set(wset))
    allowed = allowed or set()
    ordered_w = [h for h in ordered_cast if h in allowed]
    return {'sensitive': True, 'witnesses': ordered_w, 'reasons': reasons}


def _trim_continuity_hook_tail(raw_hook, max_chars=360):
    """Keep the newest trailing lines of continuity_hook (up to max_chars), preferring clean line boundaries."""
    text = str(raw_hook or '').strip()
    if len(text) <= max_chars:
        return text
    tail = text[-max_chars:]
    nl = tail.find('\n')
    if 0 < nl <= max_chars // 2:
        tail = tail[nl + 1:].strip()
    return tail.strip()


def packet(story, prepared, key, text, command=None, previous_error='', selected=None, reservation=None, *, lazy_live_txt=False, cluster_seal_meta=None, cluster_director_meta=None):
    """Deterministic source extracts, scoped knowledge and original accepted messages."""
    files = {n: v.encode('utf-8') if v is not None else None for n, v in prepared['snapshot'].items()}
    state = view(story.store, files)
    bundle_state, _, _ = save_store.load_bundle(story.root, files)
    mem_text = (files[rr.FILES[0]] or b'').decode('utf-8')
    intent=travel_intent(story.root,text,cast_here=state['cast'])
    if command is None and intent and intent['operation']['destination']!=state['location']:
        command=copy.deepcopy(intent['operation'])
    if command is None:
        w_intent = wardrobe_intent(story.root, bundle_state, text, cast_here=state['cast'])
        if w_intent:
            command = copy.deepcopy(w_intent['operation'])
    resolved = operation(story.root, files, command, text, explicit=True) if command else None
    all_rows, older_disk_paths = recent_rows_tail(story.store, files, limit=24)
    move_origin_bridge = None
    if resolved and resolved['code'] == 'move_player' and all_rows:
        prev_turn = all_rows[-1][1]
        prev_loc = prev_turn.get('after_location') or prev_turn.get('location') or ''
        if prev_loc == state['location']:
            bridge_lines = []
            for m in (prev_turn.get('messages') or []):
                if isinstance(m, dict) and m.get('kind') != 'thought' and m.get('text'):
                    t_b = re.sub(r'\s+', ' ', sc.strip_dialogue_subtext(str(m['text']))).strip()[:90]
                    if t_b:
                        spk = str(m.get('speaker') or '').strip()
                        bridge_lines.append((f'{spk}：{t_b}' if spk else t_b))
            if bridge_lines:
                move_origin_bridge = bridge_lines[-2:]
    op_detail = _describe_operation_context(resolved, state, bundle_state, mem_text, origin_bridge=move_origin_bridge)
    charged = sp.enabled(story.root)
    preview_cost = reservation['quote'] if charged and reservation else quote(story.root, files, resolved)
    effective = copy.deepcopy(state)
    if resolved and resolved['code'] == 'move_player':
        move_comps = _normalize_move_companions(resolved.get('companions'), state['cast'], strict=False)
        effective['location'] = resolved['destination']
        effective['cast'] = _effective_move_cast(state['presence'], mem_text, resolved, state['location'])
        effective['intimate'] = {
            **(effective.get('intimate') or save_store.default_intimate()),
            'scene_active': False, 'session_beats': 0, 'privacy': 'open_public',
            'sub_location': '', 'room_confirmed': False, 'present_actors': list(effective['cast']) if move_comps else [], 'noise_risk': 0,
        }
    eff_intl = effective.get('intimate') or {}
    history_audience = save_store.room_actors(eff_intl, effective['cast'])
    remote_vitals_targets = (
        [r for r in (op_detail.get('remote_cast') or []) if r in save_store.HEROINES and r not in history_audience]
        if (op_detail and op_detail.get('kind') == 'inspect_deployed' and op_detail.get('channel') in ('video', 'audio'))
        else []
    )
    effective['remote_vitals_targets'] = remote_vitals_targets
    limits=sp.memory_policy(story.root)
    visible_rows = []
    visible_archive_paths = list(older_disk_paths)
    for pair in all_rows:
        path, turn = pair
        input_visible = all(n in turn.get('input_known_by', turn.get('known_by', [])) for n in history_audience)
        reply_visible = all(n in turn.get('messages_known_by', turn.get('known_by', [])) for n in history_audience)
        if '徐志北' not in turn.get('messages_known_by', turn.get('known_by', [])) and save_store.PHYS_RESULT.search(str(turn.get('messages'))):
            reply_visible = False
        if not (input_visible or reply_visible):
            continue
        if path is not None:
            visible_archive_paths.append(path)
        visible_rows.append((pair, input_visible, reply_visible))
    candidates = []
    for (path, turn), input_visible, reply_visible in visible_rows[-limits['history_turns']:]:
        safe = {k: turn[k] for k in ('id', 'input', 'input_kind', 'messages', 'handoff', 'operation', 'location', 'known_by')}
        if isinstance(turn.get('decision'), dict):
            safe['decision'] = turn['decision']
        safe.update(input_known_by=turn.get('input_known_by', turn.get('known_by', [])),
                    messages_known_by=turn.get('messages_known_by', turn.get('known_by', [])))
        if not input_visible:
            safe['input'] = ''
        if not reply_visible:
            safe.update(messages=[], handoff='', operation=None, decision=None)
        seq_num = int(turn.get('sequence', 0)) if isinstance(turn.get('sequence'), int) else (int(path.stem) if path is not None else 0)
        candidates.append(((path, seq_num), safe))
    recent = bounded_history(candidates, limits)
    history = [safe for _, safe in recent]
    # Build epistemic-safe continuity bridge when the immediately preceding turn happened in the same
    # location with a subset of current room actors (e.g. a newcomer just walked in, filtering last turn out of history).
    recent_room_continuity = None
    if all_rows:
        last_turn = all_rows[-1][1]
        last_id = last_turn.get('id')
        last_loc = last_turn.get('after_location') or last_turn.get('location') or ''
        last_kb = [w for w in (last_turn.get('messages_known_by') or last_turn.get('known_by') or []) if w != '徐志北']
        if last_id and not any(h.get('id') == last_id for h in history) and last_loc == effective['location']:
            shared_here = [a for a in history_audience if a in last_kb]
            unseen_here = [a for a in history_audience if a not in last_kb]
            is_solo_to_entry = (not last_kb) and bool(unseen_here)
            if (shared_here and unseen_here) or is_solo_to_entry:
                tail_bits = []
                visible_last = [
                    m for m in (last_turn.get('messages') or [])
                    if isinstance(m, dict) and m.get('kind') != 'thought' and m.get('text')
                ]
                for m in visible_last[-2:]:
                    raw_t = sc.strip_dialogue_subtext(str(m['text']))
                    if save_store.PHYS_RESULT.search(raw_t):
                        continue
                    t_clean = re.sub(r'\s+', ' ', raw_t).strip()[:90]
                    if not t_clean:
                        continue
                    if m.get('kind') == 'dialogue' and m.get('speaker'):
                        tail_bits.append(f"{m['speaker']}：「{t_clean}」")
                    elif m.get('kind') == 'action' and m.get('speaker'):
                        tail_bits.append(f"{m['speaker']}：{t_clean}")
                    else:
                        tail_bits.append(t_clean)
                if tail_bits:
                    if is_solo_to_entry:
                        recent_room_continuity = {
                            'only_known_by': ['徐志北'],
                            'unseen_by': unseen_here,
                            'tail': tail_bits,
                            'rule': f"上一幕紧接此前发生于同地，仅徐志北独自经历；{'、'.join(unseen_here)} 刚入场毫不知情，严禁凭空察觉或主动提及徐志北刚才独处所为。",
                        }
                    else:
                        recent_room_continuity = {
                            'only_known_by': ['徐志北', *shared_here],
                            'unseen_by': unseen_here,
                            'tail': tail_bits,
                            'rule': f"上一幕紧接此前发生于同地，仅 {'、'.join(shared_here)} 与徐志北亲历；{'、'.join(unseen_here)} 刚入场毫不知情，严禁当众说破或让其凭空知晓。",
                        }
    included = {meta[0] for meta, _ in recent if meta[0] is not None}
    omitted_archive = [str(p.relative_to(story.root)) for p in visible_archive_paths if p not in included]
    last_cand_path = candidates[-1][0][0] if candidates else None
    required_history = [str(last_cand_path.relative_to(story.root))] if (last_cand_path is not None and last_cand_path not in included) else []
    refs = extract_references(story.root, text, history)
    if op_detail and op_detail.get('kind') == 'inspect_deployed':
        for rc_name in (op_detail.get('remote_cast') or []):
            if not any(r['name'] == rc_name for r in refs):
                refs.append({'name': rc_name, 'matched_aliases': [], 'basis': 'remote_device_feed'})
    if not any(r['name'] == '徐志北' for r in refs):
        refs.append({'name': '徐志北', 'matched_aliases': [], 'basis': 'host_sovereignty'})
    if lazy_live_txt:
        sources, characters, relationships = {}, [], []
    else:
        sources, characters, relationships = _collect_character_sources(story.root, effective['cast'], refs)
    from relationship_query import RelationshipRegistry
    RelationshipRegistry(story.root).verify_view()
    shop_cat_rel = sp.shop_catalog_path(story.root)
    intel_cat_rel = sp.intel_catalog_path(story.root)
    director_cat_rel = str(sp.director_config(story.root).get('catalog') or sp.DIRECTOR_CATALOG_DEFAULT).strip()
    names = [RULE, CONFIG, 'txt文件/全局执行法典.md',
             'txt文件/知识库/世界观类.json', 'txt文件/知识库/叙事判断.json',
             'txt文件/知识库/系统标签类.json', 'txt文件/知识库/角色类.json', 'txt文件/关系称谓库.json',
             'interaction_runtime.py', 'round_runtime.py', 'injection_core.py',
             'relationship_query.py', *(['story_compiler.py'] if story.store._path('story_compiler.py').is_file() else []),
             *([shop_cat_rel] if story.store._path(shop_cat_rel).is_file() else []),
             *([intel_cat_rel] if story.store._path(intel_cat_rel).is_file() else []),
             *([director_cat_rel] if story.store._path(director_cat_rel).is_file() else []),
             *(['story_progression.py','txt文件/事件注册表.json'] if sp.enabled(story.root) else []), *rr.FILES]
    mutable_save_files = set(rr.FILES)
    for n in names:
        p_obj = story.store._path(n)
        if p_obj.is_file():
            sources[n] = rr._digest(p_obj.read_bytes()) if n in mutable_save_files else _cached_digest(p_obj)
    for (p, _seq), _ in recent:
        if p is not None and p.is_file():
            sources[str(p.relative_to(story.root))] = _cached_digest(p)
    for path in required_history:
        sources[path] = _cached_digest(story.store._path(path))
    memory = prepared['snapshot'][rr.FILES[0]]
    runtime=sp.state(story.root,files) if charged else {'memory_round':1,'last_closed':0,'phase':'ready'}
    if lazy_live_txt:
        projection = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'all_entries': [],
                      'all_refs': [], 'allowed': [], 'required': [], 'current': None, 'transfers': {}}
    else:
        projection=memory_context(story.root,memory,text,runtime,cast=effective['cast'],location=effective['location'])
    is_action_turn = (not charged or preview_cost.get('kind') == 'action')
    is_seal_or_interrupt_settle = bool(
        isinstance(cluster_seal_meta, dict)
        and (cluster_seal_meta.get('cluster_seal') or cluster_seal_meta.get('interrupted_by_player'))
    )
    _cl_dir_meta = cluster_director_meta if isinstance(cluster_director_meta, dict) else {}
    _cl_seen_echo_ids = {str(x).strip() for x in (_cl_dir_meta.get('delivered_echo_ids') or ()) if str(x).strip()}
    _raw_shop_echoes = list(((bundle_state.get('shop') or {}).get('echoes') or []))
    if is_seal_or_interrupt_settle:
        pending_echoes = []
        delivered_echo_ids = list(dict.fromkeys(
            str(x).strip() for x in (cluster_seal_meta.get('delivered_echo_ids') or ()) if str(x).strip()
        ))
    elif is_action_turn:
        pending_echoes = [
            e for e in _raw_shop_echoes
            if isinstance(e, dict) and str(e.get('id') or '').strip() not in _cl_seen_echo_ids
        ]
        delivered_echo_ids = [e['id'] for e in pending_echoes if e.get('id')]
    else:
        pending_echoes = []
        delivered_echo_ids = []
    prior_roll = None
    try:
        ctx_blob = story._blob(key, '.context.json')
        if ctx_blob.is_file():
            old_ctx = json.loads(ctx_blob.read_bytes())
            if isinstance(old_ctx, dict) and isinstance(old_ctx.get('director_roll'), dict):
                prior_roll = old_ctx['director_roll']
    except Exception:
        prior_roll = None
    cluster_director_rolls = []
    _dstate_json = bundle_state.get('director') if isinstance(bundle_state.get('director'), dict) else sp.parse_director_block(memory)
    if prior_roll is not None:
        director_roll = prior_roll
        if is_seal_or_interrupt_settle and isinstance(cluster_seal_meta.get('director_rolls'), list):
            cluster_director_rolls = [copy.deepcopy(r) for r in cluster_seal_meta['director_rolls'] if isinstance(r, dict) and r.get('triggered')]
    elif is_seal_or_interrupt_settle:
        _seal_rolls = [copy.deepcopy(r) for r in (cluster_seal_meta.get('director_rolls') or ()) if isinstance(r, dict) and r.get('triggered')]
        _seal_steps = max(1, int(cluster_seal_meta.get('cluster_beat_count') or ((cluster_seal_meta.get('cluster_batch') or {}).get('beat_count')) or 1))
        _st_cnt_seal = (int(_dstate_json.get('scene_turns') or 0) + _seal_steps) if _dstate_json.get('scene_location') == effective['location'] else _seal_steps
        if _seal_rolls:
            cluster_director_rolls = _seal_rolls
            director_roll = copy.deepcopy(_seal_rolls[-1])
        elif isinstance(cluster_seal_meta.get('director_roll'), dict) and cluster_seal_meta['director_roll'].get('triggered'):
            director_roll = copy.deepcopy(cluster_seal_meta['director_roll'])
        else:
            director_roll = {'triggered': False, 'probability': 0.0, 'scene_turns_in_place': _st_cnt_seal}
    elif is_action_turn:
        _arr_landed_now = [
            e for e in (save_store.normalize_arrivals_state((effective or {}).get('arrivals'))['landed'])
            if int(e.get('action_index') or 0) == max(0, int((runtime or {}).get('action_index') or 0))
        ]
        if _arr_landed_now:
            _st_cnt_l = (int(_dstate_json.get('scene_turns') or 0) + 1) if _dstate_json.get('scene_location') == effective['location'] else 1
            director_roll = {'triggered': False, 'probability': 0.0, 'scene_turns_in_place': _st_cnt_l}
        else:
            _dir_roll_state = {
                **effective,
                'director': copy.deepcopy(bundle_state.get('director') or save_store.default_director()),
                'counters': copy.deepcopy(bundle_state.get('counters') or {}),
            }
            director_roll = sp.roll_director_beat(
                story.root, _dir_roll_state, memory, runtime, state.get('weekday', ''),
                pacing_mode=load_story_prefs(story.root)['director_pacing'],
                virtual_exclude=_cl_dir_meta if _cl_dir_meta else None,
            )
    else:
        st_cnt = (int(_dstate_json.get('scene_turns') or 0) + 1) if _dstate_json.get('scene_location') == effective['location'] else 1
        director_roll = {'triggered': False, 'probability': 0.0, 'scene_turns_in_place': st_cnt}
    if isinstance(director_roll, dict) and director_roll.get('triggered'):
        _dir_actors = []
        for _dk in ('clock_owner', 'target', 'owner'):
            _dv = str(director_roll.get(_dk) or '').strip()
            if _dv in save_store.ACTORS:
                _dir_actors.append(_dv)
        _who_v = director_roll.get('who')
        if isinstance(_who_v, str) and _who_v.strip() in save_store.ACTORS:
            _dir_actors.append(_who_v.strip())
        elif isinstance(_who_v, list):
            for _item_w in _who_v:
                if isinstance(_item_w, str) and _item_w.strip() in save_store.ACTORS:
                    _dir_actors.append(_item_w.strip())
        for _da in _dir_actors:
            if _da not in effective['cast'] and not any(r['name'] == _da for r in refs):
                refs.append({'name': _da, 'matched_aliases': [], 'basis': 'director_roll'})
    cache=READING_CACHE+'/'+hashlib.sha256(key.encode()).hexdigest()[:32]
    if lazy_live_txt:
        archive_index = ''
        memory_index = ''
    else:
        archive_index=cache+'/history-index.json'
        rr._atomic(story.store._path(archive_index),rr._json({'paths':omitted_archive}))
        sources[archive_index]=rr._digest(story.store._path(archive_index).read_bytes())
        memory_index=cache+'/memory-index.json'
        rr._atomic(story.store._path(memory_index),rr._json({'entries':projection['all_entries']}))
        sources[memory_index]=rr._digest(story.store._path(memory_index).read_bytes())
    scenario_meta = {'location': effective['location'], 'cast': effective['cast'],
                     'present_actors': history_audience, 'presence': state['presence'],
                     'remote_vitals_targets': remote_vitals_targets}
    op_meta = {'requested': resolved, 'input_evidence': intent, 'source_location': state['location'],
               **({'detail': op_detail} if op_detail else {})}
    v2_packet_meta = {
        'scenario': scenario_meta,
        'operation': op_meta,
        'accepted_history': history,
        'input': text,
        'selection': selected,
        'cost_preview': preview_cost,
        'previous_validation_error': previous_error,
        'accounting': {'runtime': runtime} if charged else None,
    }
    relative = cache + '/live.txt'
    if lazy_live_txt:
        packet_env = {'path': relative, 'lazy': True, 'through_line': 0, 'read_ranges': []}
        packet_sha = ''
    else:
        relevant = []
        for filename in ('世界观类', '叙事判断', '系统标签类'):
            for entry in sc._load_kb_entries(story.root, filename):
                content = entry['content']
                if charged or filename != '系统标签类' or any(k in content for k in ('※索引key※ sys.runtime_data', '※索引key※ sys.task', '※索引key※ sys.breakout')):
                    relevant.append({'source': 'txt文件/知识库/' + filename + '.json', 'body': content})
        # Legacy memories lack machine-readable knowledge scopes; preserve as player-only continuity.
        data = {'entry_mode': MODE, 'request_id': key, 'source_manifest': sources,
                'rules': (story.root / RULE).read_text(encoding='utf-8'),
                'sovereignty': (story.root / 'txt文件/全局执行法典.md').read_text(encoding='utf-8'),
                'characters': characters, 'relationships': relationships, 'knowledge_rules': relevant,
                'scenario': scenario_meta,
                'operation_policy': {'locations': state['policy']['locations'],'location_aliases':location_aliases(story.root),
                    'templates': [
                        {'code': 'move_player', 'destination': '登记地点'},
                        {'code': 'transfer_item', 'item_id': 'ITEM-编号', 'recipient': '在场人物'},
                        {'code': 'use_item', 'item_id': 'ITEM-编号', 'target': '在场人物或室内'},
                        {'code': 'deploy_item', 'item_id': 'ITEM-编号', 'spot': '安装点位', 'hidden': True},
                        {'code': 'retrieve_item', 'item_id': 'ITEM-编号'},
                        {'code': 'inspect_deployed', 'item_id': 'ITEM-编号'},
                        {'code': 'keepsake_action', 'keepsake_id': 'KS-编号', 'action_type': 'sniff_play|confront|use_intimate|return_secret'},
                        {'code': 'equip_wardrobe', 'recipient': '在场女主', 'item_id': 'WD-编号'},
                    ]},
                'player_private_state': {'memory': projection['text'], 'items': state['items'],
                    'deployed_items': state.get('deployed_items', []), 'tasks': state['tasks'],
                    'memory_context':{'selected':projection['selected'],'omitted_count':projection['omitted_count'],
                        'index':projection['index'],'full_index':memory_index,'required_reads':projection['required'],'limits':limits,
                        'rule':'仅含完整源条目的预算内视图，不代表其余事实消失；旧记忆为玩家私有，不能传播NPC未知秘密。需旧事实时据精确行号补读。'}},
                **({'milestone_echo': {'events': [{'kind': e['kind'], 'summary': sc._sanitize_milestone_echo_for_stage1(e.get('kind'), e.get('summary'))} for e in pending_echoes],
                    'rule': '一次性特定时刻微回响：仅允许在自然间隙或收束处用1句氛围/感官/内心轻顿带过，禁直呼任务/委托/商城/积分/系统词，禁扭转玩家意图，禁泄露给NPC。'}} if pending_echoes else {}),
                **({'surprise_directive': sp.format_surprise_directive(director_roll)} if sp.format_surprise_directive(director_roll) else {}),
                'accepted_history': history, 'input': text, 'selection': selected,
                 'accounting': ({'reservation': {k:v for k,v in reservation.items() if k not in ('before_memory','before_save_state')},
                      'runtime':runtime,'instruction':'面板体力已预扣，原体力见quote.before；不据暂扣判断力竭。按resolution交实际事件与时间；程序决定最终不足5及强制休息。',
                      'event_registry':rr._engine(story.root,story.root)._load_event_registry(),
                      'memory_transfer_sources':{}} if charged else None),
                  'story_pacing': '依据当前人物、既有事务、矛盾及玩家意图推进连贯剧情，在真实抉择处交还；偶尔可短答，不固定一两句，不等整场结束，不按字数填充。',
                'operation': {**op_meta,
                    'rule': '玩家明确操作已预检；仅确认执行后的现场反应，不改参数。自由输入最多提议一个有原文依据的登记操作。'},
                'resource_policy': state['policy']['resource'], 'cost_preview': preview_cost,
                'history_archive': {'paths': omitted_archive[-limits['index_entries']:], 'omitted_count':len(omitted_archive),
                    'index':archive_index,'required_reads':required_history,
                    'rule': '需要旧记录时补读指定原文；更早路径从index取得。按input_known_by/messages_known_by分别核查，禁止扩散未知秘密。'},
                'previous_validation_error': previous_error}
        if charged:
            data['accounting']['memory_transfer_sources'] = {
                'current_round':runtime['last_closed'] if runtime['phase']=='resting' and runtime['last_closed'] else runtime['memory_round'],
                'current_entry':projection['current'],'transfers':projection['transfers'],
                'required_reads':projection['required'],
                'rule':'仅记录有长期因果价值的新fact，重要承诺/关系转折用anchor_ops原子维护；仅在待归档情景批到达时提交chronicle_digest。'}
        raw = encode_live_packet(data)
        rr._atomic(story.store._path(relative), raw)
        packet_env = {'path': relative, 'through_line': len(raw.decode().splitlines()), 'read_ranges': packet_read_ranges(raw)}
        packet_sha = rr._digest(raw)
    contract = {'messages': [{'kind': 'dialogue|action|narration', 'speaker': '在场人物或旁白空串', 'text': '本段剧情'}],
                 'decision': {'prompt': '本段真实抉择', 'options': [{'id': k, 'text': '当前可行的下一步行为'} for k in OPTION_NAMES]},
                'operation': 'null或一个合法move_player/transfer_item/use_item/deploy_item/retrieve_item/inspect_deployed/keepsake_action对象；不填成本或任意状态patch',
                'handoff': '无待处理时空字符串',
                'checks': {'intent': '具体依据', 'knowledge': '本场信息边界', 'action': '操作与正文一致或无动作', 'pace': '本段推进及此处交还控制权的依据'}}
    intimate_mode_now = bool(
        eff_intl.get('scene_active')
        or (is_seal_or_interrupt_settle and isinstance(cluster_seal_meta, dict) and cluster_seal_meta.get('shadow_intimate_active'))
    )
    if charged:
        contract['resolution'] = sp.contract(story.root,preview_cost['kind'], (selected or {}).get('option_id'), intimate_mode=intimate_mode_now)
    envelope = {'entry_mode': MODE, 'packet': packet_env,
                'reading_tools':list(LIVE_READ_TOOLS),'previous_validation_error':previous_error,
                'continuity':{'source':'正式存档与accepted_history','rule':'本次资料包含当前正式记忆、已接受原文及原行动；旧会话未提交草稿不属于事实。重试承接同一冻结点，不跳到下一行动。'},
                'required_memory_reads':projection['required'],'required_history_reads':required_history,
                'operation_context':{**op_meta, 'location_aliases':location_aliases(story.root)},
                **({'resolution_policy':sp.resolution_policy(preview_cost['kind'], (selected or {}).get('option_id'), intimate_mode=intimate_mode_now)} if charged else {}),
                'output_contract': contract, 'instruction': '先执行读取阶段：逐一照用packet.path和packet.read_ranges中的start_line/end_line调用read_file_part，读完每一段；header显示请求范围不代表正文已齐，核对实际返回的末行。需要时补齐截断正文，文件末尾空白不作为未读正文。再读required_memory_reads与required_history_reads，最后生成完整JSON；只允许reading_tools和本任务文件路径，grep_code只定位不计正文覆盖，禁止list_files/find_files或读取许可外文件；其余旧事实按本任务精确行号或归档索引补读。返回单个裸JSON，生成连贯剧情及decision中的A/B/C；无需演完一场戏，不写旧完整回合、L1或SYSTEM_LOG。'}
    if charged:
        envelope['instruction'] += ' 必须同时返回resolution并逐项遵循resolution_policy：普通付费action即使只澄清或未发生移动也必须交完整conditions对象，字段名称不改；SYSTEM才允许无条件。已预检的operation_context.requested直接对应玩家原文与登记别名，不再猜地点。只分类和提供依据，不计算成本/最终面板；女主体力低于35要给减负选项，15及以下禁止高负荷，零只保留无负荷相处与恢复。括号、快捷和补标签同限。停止立即生效。休息回合按玩家所选时长推进，正文写足休息过程与醒来。判档/事件/事实/时间只按当前资料；不能把人物系统数值或玩家私有记忆写成NPC知情。'
    last_seq = int(all_rows[-1][1].get('sequence', 0)) if all_rows else 0
    recent_seqs = [meta[1] for meta, _ in recent]
    bundle_state_scope, memory_scope, _ = save_store.load_bundle(story.root, files)
    all_unlocked_scope = [str(x).strip() for x in ((bundle_state_scope.get('mechanics') or {}).get('secrets_unlocked') or ()) if str(x).strip()]
    sec_reg_scope = sc.load_secret_guard_registry(story.root)
    cast_set_scope = set(effective['cast'])
    active_unlocked_scope = sorted({
        str(sec.get('unlock_key') or '').strip()
        for sec in (sec_reg_scope.get('secrets') or {}).values()
        if isinstance(sec, dict)
        and str(sec.get('unlock_key') or '').strip() in all_unlocked_scope
        and (sec.get('owner') in cast_set_scope or bool(set(sec.get('co_holders') or ()) & cast_set_scope))
    })
    return {'protocol': 3, 'interaction_protocol': 3 if charged else 2, 'entry_mode': MODE, 'audit': sources,
            'packet': {**envelope['packet'], 'sha256': packet_sha},
            'v2_packet_meta': v2_packet_meta,
            'allowed_archive': [*omitted_archive,archive_index,memory_index],
            'allowed_memory_reads':projection['all_refs']+projection['allowed'], 'required_memory_reads':projection['required'],
            'required_history_reads':required_history,
            'command': resolved, 'cast': effective['cast'], 'room_actors': history_audience, 'location': effective['location'],
            'secrets_unlocked': all_unlocked_scope, 'intimate_active': intimate_mode_now,
            'references': refs, 'last_committed_sequence': last_seq, 'recent_sequences': recent_seqs,
            'archive_index': archive_index, 'memory_index': memory_index, 'omitted_archive': omitted_archive,
            'selection': selected, 'previous_validation_error':previous_error,
            'interaction_scope': rr._digest(rr._json([effective['location'], effective['cast'], active_unlocked_scope, _delivery_scope(effective,memory_scope,text)])),
            'cost_preview': preview_cost,
            'delivered_echo_ids': delivered_echo_ids,
            'director_roll': director_roll,
            **({'cluster_director_rolls': cluster_director_rolls} if cluster_director_rolls else {}),
            **({'recent_room_continuity': recent_room_continuity} if recent_room_continuity else {}),
            'reading_policy': {'version': READING_VERSION},
            'turns': [{'kind': 'user', 'content': json.dumps(envelope, ensure_ascii=False)}]}


def required_source_lines(raw, through=None):
    lines=raw.decode('utf-8').splitlines()
    end=min(through if through is not None else len(lines),len(lines))
    while end and not lines[end-1].strip():end-=1
    return set(range(1,end+1))


def missing_read_target(key, path, raw, missing):
    pages=packet_read_ranges(raw);reads=[]
    for page in pages:
        begin=None
        for number in range(page['start_line'],page['end_line']+2):
            if number<=page['end_line'] and number in missing:
                if begin is None:begin=number
            elif begin is not None:
                reads.append({'path':path,'start_line':begin,'end_line':number-1});begin=None
    return {'key':key,'reads':reads}


def material_delivery_v2(story, key, job, chat_id, participant_id, options=None):
    """Freeze Zone 0/1 static prefixes and issue compact per-turn delta + optional settlement spec."""
    opts = options if isinstance(options, dict) else {}
    protocol_mode = opts.get('protocol_mode', 'dual_stream_v2')
    if protocol_mode not in ('dual_stream_v2', 'single_prefix_v2'):
        raise rr.RoundError('不支持的资料交付模式: ' + str(protocol_mode))
    context = json.loads(story._blob(key, '.context.json').read_bytes())
    if context.get('entry_mode') != MODE:
        raise rr.RoundError('资料直送只用于正式互动')
    story._source_check(context)
    wanted = context['packet']
    if wanted.get('lazy') and isinstance(context.get('v2_packet_meta'), dict):
        packet_data = context['v2_packet_meta']
        sources = []
        for src_rel in (rr.FILES[0], CONFIG):
            src_path = story.store._path(src_rel)
            if src_path.is_file():
                sources.append({'path': src_rel, 'source_sha256_at_result': rr._digest(src_path.read_bytes()),
                                'verified_lines': []})
    else:
        raw = story.store._path(wanted['path']).read_bytes()
        if rr._digest(raw) != wanted['sha256']:
            raise rr.ConflictError('本次资料包已经改变')
        packet_data = context['v2_packet_meta'] if isinstance(context.get('v2_packet_meta'), dict) else json.loads(raw)
        sources = [{'path': wanted['path'], 'source_sha256_at_result': rr._digest(raw),
                    'verified_lines': sorted(required_source_lines(raw, wanted['through_line']))}]
    supplements = []
    refs = list(context.get('required_memory_reads', []))
    refs.extend({'path': path, 'start_line': 1,
                 'end_line': len(story.store._path(path).read_bytes().decode().splitlines())}
                for path in context.get('required_history_reads', []))
    seen = set()
    for ref in refs:
        path, begin, end = ref['path'], ref['start_line'], ref['end_line']
        if (path, begin, end) in seen:
            continue
        seen.add((path, begin, end))
        source = story.store._path(path).read_bytes()
        if context['audit'].get(path) != rr._digest(source):
            raise rr.ConflictError('必要补读源未冻结或已经改变: ' + path)
        lines = source.decode().splitlines()
        if not 1 <= begin <= end <= len(lines):
            raise rr.RoundError('必要补读源行号无效')
        supplements.append({'path': path, 'start_line': begin, 'end_line': end,
                            'body': '\n'.join(lines[begin-1:end])})
        sources.append({'path': path, 'source_sha256_at_result': rr._digest(source),
                        'verified_lines': list(range(begin, end+1))})

    envelope = json.loads(context['turns'][0]['content'])
    envelope.pop('instruction', None)
    envelope['output_contract']['operation'] = ''
    envelope['output_contract']['handoff'] = ''
    resolution = envelope['output_contract'].get('resolution')
    if resolution:
        resolution['task'] = ''
        resolution['sleep']['start'] = ''
        if isinstance(resolution.get('conditions'), dict):
            resolution['conditions']['npc'] = ''

    files = story.store._files()
    prompt_files = dict(files)
    res_obj = (job or {}).get('reservation') if isinstance(job, dict) else None
    if isinstance(res_obj, dict) and res_obj.get('status') == 'held' and res_obj.get('before_memory'):
        import base64
        try:
            prompt_files[rr.FILES[0]] = base64.b64decode(res_obj['before_memory'], validate=True)
            if res_obj.get('before_save_state') is not None:
                prompt_files[save_store.SAVE_STATE_PATH] = base64.b64decode(res_obj['before_save_state'], validate=True)
        except Exception:
            prompt_files = dict(files)
    memory_text = (prompt_files[rr.FILES[0]] or b'').decode('utf-8')
    live_state = view(story.store, prompt_files)
    bundle_state, layers_bundle, _ = save_store.load_bundle(story.root, prompt_files)
    scenario = packet_data.get('scenario', {})
    req_op_v2 = (packet_data.get('operation') or {}).get('requested')
    eff_intl_v2 = copy.deepcopy(live_state.get('intimate') or save_store.default_intimate())
    if isinstance(req_op_v2, dict) and req_op_v2.get('code') == 'move_player':
        move_comps_v2 = _normalize_move_companions(req_op_v2.get('companions'), live_state.get('cast'), strict=False)
        eff_intl_v2.update({
            'scene_active': False, 'session_beats': 0, 'privacy': 'open_public',
            'sub_location': '', 'room_confirmed': False, 'present_actors': list(scenario.get('cast') or move_comps_v2) if move_comps_v2 else [], 'noise_risk': 0,
        })
    eff_loc_v2 = scenario.get('location', live_state['location'])
    eff_cast_v2 = scenario.get('cast', live_state['cast'])
    eff_sub_v2 = str(eff_intl_v2.get('sub_location') or '')
    eff_zone_buffs_v2 = live_state.get('zone_buffs', [])
    eff_auras_v2 = live_state.get('effective_auras', [])
    eff_susp_auras_v2 = live_state.get('suspended_auras', [])
    if (
        eff_loc_v2 != live_state['location']
        or eff_cast_v2 != live_state['cast']
        or eff_sub_v2 != str((live_state.get('intimate') or {}).get('sub_location') or '')
    ):
        ic_v2 = rr._engine(story.root, story.root)
        st_for_eff = copy.deepcopy(bundle_state)
        st_for_eff['intimate'] = copy.deepcopy(eff_intl_v2)
        aura_det_eff = ic_v2.collect_passive_aura_detail(
            st_for_eff, active_cast=eff_cast_v2, location=eff_loc_v2, sub_location=eff_sub_v2,
        )
        eff_auras_v2 = aura_det_eff['items']
        eff_susp_auras_v2 = aura_det_eff['suspended']
        eff_zone_buffs_v2 = [
            z for z in (save_store.normalize_buffs_state(bundle_state.get('buffs'))['zones'])
            if ic_v2.zone_matches_scene(z, eff_loc_v2, eff_sub_v2)
        ]
    _last_st_v2 = None
    try:
        _raw_data_v2 = prompt_files.get('data.json')
        if _raw_data_v2:
            _parsed_data_v2 = json.loads(_raw_data_v2)
            if isinstance(_parsed_data_v2, dict) and isinstance(_parsed_data_v2.get('last_settlement'), dict):
                _raw_ls_v2 = _parsed_data_v2['last_settlement']
                _ls_chgs = [
                    {'target': c.get('target'), 'attribute': c.get('attribute'),
                     'before': c.get('before'), 'after': c.get('after'), 'delta': c.get('delta')}
                    for c in (_raw_ls_v2.get('changes') or ())
                    if isinstance(c, dict)
                    and c.get('target') in save_store.HEROINES
                    and (
                        (c.get('attribute') == '欲望' and int(c.get('delta') or 0) > 0)
                        or (c.get('attribute') in ('湿润', '高潮') and int(c.get('delta') or 0) != 0)
                    )
                ]
                if _ls_chgs:
                    _last_st_v2 = {'changes': _ls_chgs}
    except Exception:
        _last_st_v2 = None
    effective_state = {
        **live_state,
        'location': eff_loc_v2,
        'cast': eff_cast_v2,
        'intimate': eff_intl_v2,
        'zone_buffs': eff_zone_buffs_v2,
        'effective_auras': eff_auras_v2,
        'suspended_auras': eff_susp_auras_v2,
        'counters': copy.deepcopy(bundle_state.get('counters') or {}),
        'director': copy.deepcopy(bundle_state.get('director') or save_store.default_director()),
        'remote_vitals_targets': list(scenario.get('remote_vitals_targets') or []),
        **({'last_settlement': _last_st_v2} if _last_st_v2 else {}),
        'mechanics': {
            **{k: copy.deepcopy(v) for k, v in bundle_state['mechanics'].items()
               if k not in ('visits', 'passive_events', 'physiology_history', 'physiology_seed', 'pregnancy_latent_until', 'host_opportunities')},
            'passive_events_brief': {
                h: {
                    **({'misunderstanding_topic': str((pe.get('misunderstanding') or {}).get('topic') or '')}
                       if isinstance(pe.get('misunderstanding'), dict) and (pe.get('misunderstanding') or {}).get('topic') else {}),
                    **({'arrangement_lead': str((pe.get('arrangement') or {}).get('lead') or ''),
                        'arrangement_practiced': bool((pe.get('arrangement') or {}).get('practiced'))}
                       if isinstance(pe.get('arrangement'), dict) and (pe.get('arrangement') or {}).get('lead') else {}),
                }
                for h, pe in ((bundle_state['mechanics'].get('passive_events') or {}).items())
                if h in save_store.HEROINES and isinstance(pe, dict)
            },
        },
        'npc_mind': copy.deepcopy(bundle_state.get('npc_mind') or save_store.default_npc_mind()),
        'shop': {
            'concierge_services': copy.deepcopy((bundle_state.get('shop') or {}).get('concierge_services') or {}),
            'dynamic_catalog': copy.deepcopy((bundle_state.get('shop') or {}).get('dynamic_catalog') or []),
        },
        'prologue_active': bool((layers_bundle or {}).get('prologue_active', False)),
    }
    cast = effective_state['cast']
    audience = save_store.room_actors(eff_intl_v2,cast)
    project_physiology(effective_state, bundle_state, audience)
    # Player-only history and drafts must not enter either model protocol.
    effective_state.pop('growth',None)
    plans = effective_state.pop('relation_options',{})
    if len(audience)==1 and eff_intl_v2.get('privacy')=='locked_private' and not scenario.get('remote_vitals_targets'):
        owner = next(iter(audience))
        methods = {z:row['agreed_method'] for z,row in plans.get(owner,{}).get('learning',{}).items() if row.get('agreed_method')}
        if methods:
            eff_intl_v2['agreed_methods'] = {owner:methods}
    memory_text = re.sub(r' *\| 怀孕 (True|False)', '', memory_text)
    references = context.get('references', [])
    text_input = packet_data.get('input', '')
    story_prefs = load_story_prefs(story.root)
    protagonist_style = story_prefs['protagonist_style']

    synced_z0 = str(opts.get('synced_zone0_sha256') or '')
    synced_z1 = str(opts.get('synced_zone1_sha256') or '')
    is_fresh = bool(opts.get('is_fresh_session', True))
    last_seen_seq = opts.get('last_committed_sequence', 0)
    if type(last_seen_seq) is not int or last_seen_seq < 0:
        last_seen_seq = 0
    stopped = sc.contact_stopped(text_input) or bool(eff_intl_v2.get('scene_active') and
        set(audience) - set(eff_intl_v2.get('session_participants') or audience))
    if stopped:
        effective_state['contact_stopped'] = True
        eff_intl_v2.update(scene_active=False,session_beats=0,agreed_methods={})
    pflags_now = sc.compute_zone1_persona_flags(effective_state, memory_text)
    fresh_z1_flags = dict(
        pflags_now,
        vig=sc._needs_vigilance_rules(effective_state, memory_text),
        intl=sc._needs_intimate_zone1(effective_state, memory_text),
        info_gap=sc._needs_info_gap_zone1({**effective_state, 'cast': list(cast or ())}),
    )
    synced_flags_opt = opts.get('synced_zone1_flags') if isinstance(opts.get('synced_zone1_flags'), dict) else None
    scope = _delivery_scope(effective_state,layers_bundle,text_input)
    prev_hashes_opt = opts.get('prev_state_hashes') if isinstance(opts.get('prev_state_hashes'), dict) else None
    is_dual_v2 = (protocol_mode == 'dual_stream_v2')
    can_reuse_z1_flags = (
        not is_fresh
        and last_seen_seq > 0
        and bool(synced_z1)
        and synced_flags_opt is not None
        and (prev_hashes_opt is None or prev_hashes_opt.get('scope') == scope)
        and {h: (synced_flags_opt.get('char_stage') or {}).get(h) for h in cast if h in save_store.HEROINES}
            == {h: (pflags_now.get('char_stage') or {}).get(h) for h in cast if h in save_store.HEROINES}
        and list(synced_flags_opt.get('unlocked_secrets') or ()) == list(pflags_now.get('unlocked_secrets') or ())
        and (
            is_dual_v2
            or (
                bool(synced_flags_opt.get('vig')) == bool(fresh_z1_flags['vig'])
                and bool(synced_flags_opt.get('intl')) == bool(fresh_z1_flags['intl'])
            )
        )
    )
    if can_reuse_z1_flags:
        zone1_flags = dict(synced_flags_opt)
        if 'info_gap' not in zone1_flags:
            zone1_flags['info_gap'] = fresh_z1_flags['info_gap']
    else:
        zone1_flags = fresh_z1_flags
    anchor_history_mode = story_prefs.get('anchor_history_mode', 'balanced')

    zone0_global = sc.build_zone0_global(
        story.root, mode=protocol_mode, protagonist_style=protagonist_style,
        custom_rules=story_prefs,
    )
    # Freeze strictly within location + cast + persona stage; dynamic room/witness bounds live in Zone 2 room_scope.
    zone1_scene = sc.build_zone1_scene(
        story.root, effective_state, cast, (),
        memory_text=memory_text, extra_text='', mode=protocol_mode,
        protagonist_style=protagonist_style, frozen_flags=zone1_flags,
    )
    zone0_sha = rr._digest(zone0_global.encode('utf-8'))
    zone1_sha = rr._digest(zone1_scene.encode('utf-8'))

    include_full_anchor = (
        is_fresh or last_seen_seq <= 0 or not synced_z0 or not synced_z1
        or (prev_hashes_opt is not None and prev_hashes_opt.get('scope') not in (None, scope))
        or (bool(synced_z0) and synced_z0 != zone0_sha)
        or (bool(synced_z1) and synced_z1 != zone1_sha)
    )
    injected_refs = [x for x in (opts.get('injected_refs') or ()) if isinstance(x, str) and x] if not include_full_anchor else []
    injected_guides = [x for x in (opts.get('injected_guides') or ()) if isinstance(x, str) and x] if not include_full_anchor else []
    injected_memory_fps = [x for x in (opts.get('injected_memory_fps') or ()) if isinstance(x, str) and x] if not include_full_anchor else []
    prev_state_hashes = prev_hashes_opt if (not include_full_anchor and prev_hashes_opt is not None) else None

    raw_accepted_history = [
        turn for turn in packet_data.get('accepted_history', []) if isinstance(turn, dict)
    ]
    raw_history_for_analysis = [
        {k: v for k, v in turn.items() if k not in ('decision', 'handoff')}
        for turn in raw_accepted_history
    ]
    keep_t_v2 = 3 if bool(eff_intl_v2.get('scene_active')) else 2
    history = sc.sanitize_history_for_context(raw_history_for_analysis, keep_thought_turns=keep_t_v2)
    recent_seqs = context.get('recent_sequences', [])
    new_history_only = [
        item for item, seq in zip(history, recent_seqs) if seq > last_seen_seq
    ] if (not include_full_anchor and len(history) == len(recent_seqs)) else []

    charged = sp.enabled(story.root)
    runtime = (packet_data.get('accounting') or {}).get('runtime') or (
        sp.state(story.root, prompt_files) if charged else {'memory_round': 1, 'last_closed': 0, 'phase': 'ready'}
    )
    # dual_stream_v2 consumes structured JSON memory_view directly; skip unused TXT memory_context() scan.
    if protocol_mode == 'dual_stream_v2':
        projection = {'text': '', 'sources': [], 'current': None, 'recalled_old_entries': []}
    else:
        projection = memory_context(
            story.root, memory_text, text_input, runtime,
            cast=cast, location=effective_state['location'], is_single=(protocol_mode == 'single_prefix_v2'),
        )
    room_actors_v2 = save_store.room_actors(eff_intl_v2, cast)
    sel_query_txt = str((packet_data.get('selection') or {}).get('text') or '').strip() if isinstance(packet_data.get('selection'), dict) else ''
    mem_query_v2 = (f'{text_input} {sel_query_txt}').strip()
    body_context_v2 = (
        not stopped
        and eff_intl_v2.get('privacy') == 'locked_private'
        and (
            fresh_z1_flags['intl']
            or bool(eff_intl_v2.get('scene_active'))
            or bool(re.search('手腕|腕部|支点|掌心', mem_query_v2))
        )
    )
    mem_view = save_store.retrieve_memory_view(
        layers_bundle,
        query=mem_query_v2, model_scope=True,
        body_context=body_context_v2,
        cast=cast,
        present_actors=room_actors_v2,
        location=effective_state['location'],
        max_chars=3600 if include_full_anchor else 1400,
        incremental=not include_full_anchor,
        exclude_fingerprints=injected_memory_fps if not include_full_anchor else None,
    )
    is_action_turn = (not charged or (packet_data.get('cost_preview') or {}).get('kind') == 'action')
    if is_action_turn:
        _all_shop_echoes = list(((bundle_state.get('shop') or {}).get('echoes') or []))
        if 'delivered_echo_ids' in context:
            _ctx_echo_ids = {str(x).strip() for x in (context.get('delivered_echo_ids') or ()) if str(x).strip()}
            pending_echoes = [e for e in _all_shop_echoes if isinstance(e, dict) and str(e.get('id') or '').strip() in _ctx_echo_ids]
        else:
            pending_echoes = _all_shop_echoes
    else:
        pending_echoes = []
    breakout_hint = sc.compile_breakout_hint(memory_text, state=effective_state) if is_action_turn else None
    intel_catalog = sp.load_intel_catalog(story.root, optional=True)
    stage1_supplements = () if protocol_mode == 'dual_stream_v2' else supplements
    persona_correction = ''
    if is_action_turn:
        retry_guidance = str((job or {}).get('drift_retry_guidance') or '').strip() if isinstance(job, dict) else ''
        if retry_guidance:
            persona_correction = retry_guidance
        else:
            cur_epoch = (job or {}).get('save_epoch') if isinstance(job, dict) else None
            if not cur_epoch and hasattr(story, '_save_epoch'):
                cur_epoch = story._save_epoch()
            pending_corr = load_persona_correction(story.root, save_epoch=cur_epoch)
            if isinstance(pending_corr, dict) and pending_corr.get('hint'):
                persona_correction = str(pending_corr['hint'])
    is_cluster_seal_mat = bool((isinstance(job, dict) and job.get('cluster_seal')) or context.get('cluster_seal'))
    beat_mult_mat = max(1, int((job or {}).get('cluster_beat_count') or context.get('cluster_beat_count') or 1)) if is_cluster_seal_mat else 1
    is_move_op_mat = isinstance(req_op_v2, dict) and req_op_v2.get('code') == 'move_player'

    stage1_state = effective_state
    stage1_panels_vd = bundle_state.get('panels') or effective_state.get('panels')
    _shadow_beat_cnt = 0
    if not is_cluster_seal_mat and not is_move_op_mat:
        try:
            import scene_cluster as scluster
            _ep_sh = (job or {}).get('save_epoch') if isinstance(job, dict) else None
            if not _ep_sh and hasattr(story, '_save_epoch'):
                _ep_sh = story._save_epoch()
            _cl_sh = scluster.load_cluster(story.root, save_epoch=_ep_sh) if _ep_sh else None
            _cl_loc_ok = (not _cl_sh.get('location') or str(_cl_sh.get('location')) == str(eff_loc_v2)) if isinstance(_cl_sh, dict) else False
            if _cl_sh and _cl_sh.get('beats') and _cl_loc_ok:
                _sh_phys = scluster.compute_shadow_physiology(bundle_state, _cl_sh)
                if _sh_phys:
                    _shadow_beat_cnt = len(_cl_sh.get('beats') or ())
                    stage1_state = scluster.apply_shadow_physiology_to_state(effective_state, _sh_phys)
                    stage1_state.pop('last_settlement', None)
                    _sh_bundle = scluster.apply_shadow_physiology_to_state(bundle_state, _sh_phys)
                    if isinstance(_sh_bundle, dict) and _sh_bundle.get('panels'):
                        stage1_panels_vd = _sh_bundle['panels']
        except Exception:
            stage1_state = effective_state
            stage1_panels_vd = bundle_state.get('panels') or effective_state.get('panels')
            _shadow_beat_cnt = 0
    if stopped and stage1_state is not effective_state:
        _st1_intl_stop = copy.deepcopy(stage1_state.get('intimate') or {})
        _st1_intl_stop['scene_active'] = False
        _st1_intl_stop['climax_held_targets'] = []
        stage1_state = {**stage1_state, 'contact_stopped': True, 'intimate': _st1_intl_stop}

    stage1_intl_active = (not stopped) and bool((stage1_state.get('intimate') or {}).get('scene_active'))
    voice_prof = vd.read_active_voice_profile(story.root)
    voice_director_active = False
    try:
        import agy_story_worker as _agy_w
        agy_cfg = _agy_w.load_config(Path(story.root) / 'agy_worker_config.json')
        vd_ch = _agy_w.resolve_voice_director_channel(agy_cfg)
        vd_mode = str(vd_ch.get('mode') or 'off')
        if vd_ch.get('ready') and (
            vd_mode == 'always'
            or (vd_mode == 'smart' and (voice_prof['tier'] == 'drama' or stage1_intl_active))
        ):
            voice_director_active = True
    except Exception:
        voice_director_active = False
    recent_repeated_voice_tags = vd.extract_recent_repeated_tags(history, max_turns=3, min_repeats=2, limit=3)

    session_delta = {}
    user_delta = sc.build_user_delta(
        story.root, stage1_state, projection, history, new_history_only,
        text_input, packet_data.get('selection'), context.get('command'),
        (packet_data.get('operation') or {}).get('input_evidence'),
        packet_data.get('cost_preview'), runtime, memory_text,
        previous_error=packet_data.get('previous_validation_error', ''),
        include_full_anchor=include_full_anchor, mode=protocol_mode,
        omitted_archive=context.get('omitted_archive', []),
        archive_index=context.get('archive_index', ''),
        memory_index=context.get('memory_index', ''),
        required_sources=stage1_supplements,
        output_contract=envelope['output_contract'],
        resolution_policy=envelope.get('resolution_policy'),
        operation_context=envelope.get('operation_context'),
        pending_echoes=pending_echoes,
        weekday=live_state.get('weekday', ''),
        breakout_hint=breakout_hint,
        intel_catalog=intel_catalog,
        director_roll=context.get('director_roll'),
        protagonist_style=protagonist_style,
        memory_view=mem_view,
        continuity_hook=(_trim_continuity_hook_tail(opts.get('continuity_hook'), 360) if (include_full_anchor and (is_fresh or last_seen_seq <= 0)) else ''),
        recent_room_continuity=context.get('recent_room_continuity'),
        references=references,
        injected_refs=injected_refs,
        zone1_flags=zone1_flags,
        injected_guides=injected_guides,
        session_delta_out=session_delta,
        prev_state_hashes=prev_state_hashes if not include_full_anchor else None,
        anchor_history_mode=anchor_history_mode,
        analysis_history=raw_history_for_analysis,
        persona_correction=persona_correction,
        voice_director_active=voice_director_active,
        custom_rules=story_prefs,
        beat_density=story_prefs.get('beat_density', 'theater'),
        pending_cluster_transcript=context.get('pending_cluster_transcript'),
        interrupt_context=(job.get('interrupt_context') if isinstance(job, dict) else None) or context.get('interrupt_context'),
        micro_beat_bridge=context.get('micro_beat_bridge'),
        phone_bridge=context.get('phone_bridge'),
        pre_turn_verdict=(job.get('wager_verdict') if isinstance(job, dict) else None) or context.get('pre_turn_verdict'),
    )
    total_bytes = len(zone0_global.encode('utf-8')) + len(zone1_scene.encode('utf-8')) + len(user_delta.encode('utf-8'))
    if total_bytes > 2 * 1024 * 1024:
        raise rr.RoundError('资料直送超过2MiB，停止生成，不截断正文')

    settlement_spec = None
    effective_state.pop('last_settlement', None)
    if protocol_mode == 'dual_stream_v2':
        # Stage 2 后台结算使用未裁剪的完整记忆视图（model_scope=False），保障 pending_facts / 锚点 share / 编年史与卷级归档
        mem_view_stage2 = save_store.retrieve_memory_view(
            layers_bundle,
            query=mem_query_v2,
            model_scope=False,
            body_context=body_context_v2,
            cast=cast,
            present_actors=room_actors_v2,
            location=effective_state['location'],
            max_chars=3600,
            incremental=False,
        )
        # Preserve latest turn's decision for Stage 2 _build_prev_turn_brief().prev_options (option_stagnation QA).
        history_for_stage2 = list(history)
        if history_for_stage2 and raw_accepted_history and isinstance(raw_accepted_history[-1].get('decision'), dict):
            history_for_stage2[-1] = {**history_for_stage2[-1], 'decision': raw_accepted_history[-1]['decision']}
        settlement_spec = sc.build_settlement_spec(
            story.root, effective_state, projection, text_input, packet_data.get('selection'),
            context.get('command'), (packet_data.get('operation') or {}).get('input_evidence'),
            packet_data.get('cost_preview'), runtime, memory_text,
            envelope.get('resolution_policy'), envelope['output_contract'],
            envelope.get('operation_context'), required_sources=(),
            intel_catalog=intel_catalog, director_roll=context.get('director_roll'),
            settlement_custom_rules=story_prefs,
            memory_view=mem_view_stage2,
            history=history_for_stage2,
            protagonist_style=protagonist_style,
            cluster_beat_count=beat_mult_mat,
        )
        if isinstance(settlement_spec, dict) and isinstance(settlement_spec.get('user_context'), dict):
            if isinstance(job, dict) and job.get('interrupted_by_player'):
                settlement_spec['user_context']['interrupted_by_player'] = True
            if isinstance(job, dict) and isinstance(job.get('cluster_batch'), dict):
                settlement_spec['user_context']['cluster_batch'] = dict(job['cluster_batch'])
            # Attach lightweight active anchor pool (<=60 items) so worker re-ranks post-Stage-1 against fg_text.
            ms_raw_s2 = (
                layers_bundle.get('memory_store')
                if isinstance(layers_bundle, dict) and isinstance(layers_bundle.get('memory_store'), dict)
                else layers_bundle
            )
            if isinstance(ms_raw_s2, dict) and isinstance(ms_raw_s2.get('anchors'), list):
                _s2_cast_set = {c for c in (room_actors_v2 or ()) if c in save_store.HEROINES or c == '徐承邺'}
                pool_s2 = [
                    a for a in (ms_raw_s2.get('anchors') or ())
                    if isinstance(a, dict) and a.get('status') == 'active'
                    and not (
                        str(a.get('topic_key') or '').startswith('body.')
                        and (
                            not body_context_v2
                            or len(_s2_cast_set) != 1
                            or not _s2_cast_set.issubset(a.get('known_by') or ())
                        )
                    )
                ]
                settlement_spec['anchor_pool'] = pool_s2
                settlement_spec['anchor_select_params'] = {
                    'cast': list(cast),
                    'present_actors': list(room_actors_v2),
                    'query': mem_query_v2,
                    'body_context': bool(body_context_v2),
                    'max_count': 24,
                }

    record = {
        'version': 2, 'kind': 'program_prefix_v2', 'protocol_mode': protocol_mode,
        'id': secrets.token_hex(24), 'request_id': key,
        'lease_sha256': rr._digest(job['lease'].encode()),
        'context_sha256': rr._digest(story._blob(key, '.context.json').read_bytes()),
        'zone0_sha256': zone0_sha, 'zone1_sha256': zone1_sha,
        'input_sha256': rr._digest(user_delta.encode('utf-8')),
        'settlement_system_sha256': settlement_spec['system_sha256'] if settlement_spec else '',
        'chat_id': chat_id, 'participant_id': participant_id, 'sources': sources,
        'is_fresh_session': bool(is_fresh),
    }
    existing = story._blob(key, '.delivery.json')
    if existing.is_file():
        old = json.loads(existing.read_bytes())
        if old.get('lease_sha256') == record['lease_sha256']:
            allow_stale_to_fresh = (old.get('is_fresh_session') is False and bool(is_fresh))
            if not allow_stale_to_fresh:
                if any(old.get(field) != record[field] for field in
                       ('version', 'protocol_mode', 'request_id', 'context_sha256',
                        'zone0_sha256', 'zone1_sha256', 'input_sha256', 'chat_id', 'participant_id', 'sources')):
                    raise rr.ConflictError('同一租约的资料或会话已经改变')
                record = old
    rr._atomic(existing, rr._json(record))
    merged_injected_refs = sorted(set(injected_refs) | set(session_delta.get('newly_injected_refs') or ()))
    new_guides_list = list(session_delta.get('newly_injected_guides') or ())
    updated_stage_chars = {
        g.split(':', 2)[1] for g in new_guides_list
        if isinstance(g, str) and g.startswith('stage:') and len(g.split(':', 2)) == 3
    }
    kept_old_guides = [
        g for g in injected_guides
        if not (isinstance(g, str) and g.startswith('stage:') and len(g.split(':', 2)) == 3 and g.split(':', 2)[1] in updated_stage_chars)
    ]
    merged_injected_guides = sorted(set(kept_old_guides) | set(new_guides_list))
    merged_memory_fps = list(dict.fromkeys([
        *injected_memory_fps,
        *(mem_view.get('selected_fingerprints') or ()),
    ]))[-256:]
    intl_mat = effective_state.get('intimate') if isinstance(effective_state.get('intimate'), dict) else {}
    intl_active_mat = stage1_intl_active
    intl_beats_mat = (int(intl_mat.get('session_beats') or 0) + _shadow_beat_cnt) if intl_active_mat else 0
    intl_level_mat = 0
    if intl_active_mat:
        intl_level_mat = 2 if intl_beats_mat >= 2 else 1
    aux_custom_rules = None
    if (
        story_prefs.get('settlement_custom_rules_enabled')
        and story_prefs.get('settlement_custom_rules_aux_enabled')
        and str(story_prefs.get('settlement_custom_rules_text') or '').strip()
    ):
        aux_custom_rules = {
            'settlement_custom_rules_enabled': True,
            'settlement_custom_rules_aux_enabled': True,
            'settlement_custom_rules_position': story_prefs.get('settlement_custom_rules_position', 'append'),
            'settlement_custom_rules_text': story_prefs.get('settlement_custom_rules_text', ''),
        }
    # Build read-only Turn-N preview buffs/wardrobe traits for Voice Director (eliminates 1-turn lag on use_item/equip_wardrobe)
    vd_privacy_mat = str((effective_state.get('intimate') or {}).get('privacy') or 'open_public')
    preview_buffs_vd = copy.deepcopy(bundle_state.get('buffs') or effective_state.get('buffs') or save_store.default_buffs_state())
    preview_traits_vd = {
        h: set(sc.ic.collect_equipped_wardrobe_traits(effective_state, h))
        for h in save_store.HEROINES
    }
    rel_plans_vd = (live_state.get('relation_options') or {}) if isinstance(live_state, dict) else {}
    if isinstance(req_op_v2, dict) and not stopped:
        vd_use_ops = []
        if req_op_v2.get('code') == 'use_item':
            vd_use_ops = [req_op_v2]
        elif req_op_v2.get('code') == 'batch_item_actions':
            vd_use_ops = [
                sub for sub in (req_op_v2.get('actions') or [])
                if isinstance(sub, dict) and sub.get('code') == 'use_item'
            ]
        active_items_vd = (bundle_state.get('items') or {}).get('active') or []
        for u_vd in vd_use_ops:
            it_vd = next((x for x in active_items_vd if isinstance(x, dict) and x.get('id') == u_vd.get('item_id')), None)
            if not isinstance(it_vd, dict) or not save_store.usable_item(it_vd) or int(it_vd.get('quantity', 1) or 0) < 1:
                continue
            if str(u_vd.get('target_kind') or '').strip().lower() in ('self', 'zone', 'object'):
                continue
            eff_vd = str(it_vd.get('system_effect') or '').strip()
            tgt_vd = str(u_vd.get('target') or '').strip()
            if (
                eff_vd.startswith('buff:')
                and tgt_vd in save_store.HEROINES
                and tgt_vd in room_actors_v2
                and not (rel_plans_vd.get(tgt_vd) or {}).get('strained')
            ):
                pb_vd = sp.parse_buff_effect_v3(
                    eff_vd,
                    item_category=str(it_vd.get('category') or ''),
                    item_blob=f"{it_vd.get('name', '')} {it_vd.get('desc', '')}",
                    usage_mode=str(it_vd.get('usage_mode') or ''),
                    target_hint=tgt_vd,
                )
                if pb_vd and pb_vd.get('scope') == 'actor' and pb_vd.get('effect_id') != 'inactive':
                    mod_vd, _ = sp._resolve_item_buff_modifier(it_vd, effect_str=eff_vd)
                    actors_vd = preview_buffs_vd.setdefault('actors', {h: [] for h in save_store.HEROINES})
                    actors_vd.setdefault(tgt_vd, []).append({
                        'name': pb_vd['name'],
                        'effect_id': pb_vd['effect_id'],
                        'domain': pb_vd['domain'],
                        'tier': pb_vd['tier'],
                        'turns': pb_vd['turns'],
                        'source_item_id': str(it_vd.get('id') or ''),
                        **({'modifier': mod_vd} if mod_vd else {}),
                    })
        if req_op_v2.get('code') == 'equip_wardrobe':
            rec_vd = str(req_op_v2.get('recipient') or '').strip()
            wid_vd = str(req_op_v2.get('item_id') or '').strip()
            if rec_vd in save_store.HEROINES and rec_vd in room_actors_v2 and wid_vd:
                w_owned_vd = ((((bundle_state.get('intimate') or {}).get('wardrobe') or {}).get(rec_vd) or {}).get('owned') or [])
                w_it_vd = next((x for x in w_owned_vd if isinstance(x, dict) and x.get('id') == wid_vd), None)
                if isinstance(w_it_vd, dict):
                    wear_gate_vd = sc.ic.evaluate_wardrobe_wear_gate(
                        bundle_state, rec_vd, w_it_vd, privacy=vd_privacy_mat, in_story=True,
                    )
                    if str((wear_gate_vd or {}).get('story_stance') or '') in ('willing', 'flustered_comply'):
                        w_tr_vd = ((w_it_vd.get('wardrobe') or {}).get('traits')) or ()
                        preview_traits_vd[rec_vd].update(str(t).strip() for t in w_tr_vd if isinstance(t, str) and t.strip())

    res_payload = {
        'delivery_version': 2,
        'protocol_mode': protocol_mode,
        'protagonist_style': protagonist_style,
        'beat_density': story_prefs.get('beat_density', 'theater'),
        'settlement_cadence': story_prefs.get('settlement_cadence', 'cluster'),
        'cluster_seal': is_cluster_seal_mat,
        'skip_stage2': bool(isinstance(job, dict) and job.get('skip_stage2') and not job.get('resume_stage2')),
        'max_player_dialogue': sc.max_player_dialogue_for_style(protagonist_style) * beat_mult_mat,
        'zone0_global': zone0_global,
        'zone0_sha256': zone0_sha,
        'zone1_scene': zone1_scene,
        'zone1_sha256': zone1_sha,
        'input_text': user_delta,
        'include_full_anchor': include_full_anchor,
        'allowed_speakers': cast,
        'last_committed_sequence': context.get('last_committed_sequence', 0),
        'envelope': envelope,
        'settlement_spec': settlement_spec,
        'voice_context': {
            'tier': voice_prof['tier'],
            'heroine_model': voice_prof['heroine_model'],
            'is_xml_native': voice_prof['is_xml_native'],
            'intimate_active': intl_active_mat,
            'intimate_level': intl_level_mat,
            'recent_repeated_tags': recent_repeated_voice_tags,
            'desire_tiers': vd.build_heroine_desire_voice_tiers(stage1_panels_vd, cast),
            'depravity_tiers': vd.build_heroine_depravity_voice_tiers(
                stage1_panels_vd,
                cast,
                privacy=str((stage1_state.get('intimate') or effective_state.get('intimate') or {}).get('privacy') or 'open_public'),
                intimate_active=stage1_intl_active,
            ),
            'shame_tiers': vd.build_heroine_shame_voice_tiers(
                stage1_panels_vd,
                cast,
                acute_shame_map=(stage1_state.get('intimate') or effective_state.get('intimate') or {}).get('acute_shame'),
                intimate_active=stage1_intl_active,
            ),
            'orgasm_tiers': vd.build_heroine_orgasm_voice_tiers(
                stage1_panels_vd,
                stage1_state.get('intimate') or effective_state.get('intimate'),
                cast,
                intimate_active=stage1_intl_active,
            ),
            'wetness_tiers': vd.build_heroine_wetness_voice_tiers(
                stage1_panels_vd,
                stage1_state.get('intimate') or effective_state.get('intimate'),
                cast,
                privacy=str((stage1_state.get('intimate') or effective_state.get('intimate') or {}).get('privacy') or 'open_public'),
                intimate_active=stage1_intl_active,
            ),
            'creampie_tiers': vd.build_heroine_creampie_voice_tiers(
                bundle_state.get('panels') or effective_state.get('panels'),
                bundle_state.get('buffs') or effective_state.get('buffs'),
                effective_state.get('physiology'),
                cast,
                privacy=str((effective_state.get('intimate') or {}).get('privacy') or 'open_public'),
            ),
            'body_dev_tiers': vd.build_heroine_body_dev_voice_tiers(
                bundle_state.get('panels') or effective_state.get('panels'),
                effective_state.get('intimate'),
                cast,
                intimate_active=intl_active_mat,
                privacy=str((effective_state.get('intimate') or {}).get('privacy') or 'open_public'),
            ),
            'stamina_tiers': vd.build_heroine_stamina_voice_tiers(
                stage1_panels_vd,
                stage1_state.get('intimate') or effective_state.get('intimate'),
                cast,
                intimate_active=stage1_intl_active,
            ),
            'control_tiers': vd.build_heroine_control_voice_tiers(
                bundle_state.get('panels') or effective_state.get('panels'),
                effective_state.get('intimate'),
                cast,
                intimate_active=intl_active_mat,
                privacy=str((effective_state.get('intimate') or {}).get('privacy') or 'open_public'),
                has_social_insight=('social_insight' in ((bundle_state.get('mechanics') or {}).get('host_skills') or ())),
            ),
            'vigilance_tiers': vd.build_heroine_vigilance_voice_tiers(
                bundle_state.get('panels') or effective_state.get('panels'),
                bundle_state.get('vigilance') or effective_state.get('vigilance'),
                effective_state.get('intimate'),
                cast,
                location=str(effective_state.get('location') or ''),
                intimate_active=intl_active_mat,
            ),
            'item_tiers': vd.build_heroine_item_voice_tiers(
                bundle_state.get('panels') or effective_state.get('panels'),
                preview_buffs_vd,
                effective_state.get('intimate'),
                cast,
                wardrobe_traits=preview_traits_vd,
                privacy=vd_privacy_mat,
                just_expired_buffs=bundle_state.get('just_expired_buffs') or effective_state.get('just_expired_buffs'),
                abyss_temper=(bundle_state.get('mechanics') or {}).get('abyss_temper'),
            ),
            'cycle_tiers': vd.build_heroine_cycle_voice_tiers(
                bundle_state.get('panels') or effective_state.get('panels'),
                effective_state.get('physiology'),
                effective_state.get('intimate'),
                cast,
                intimate_active=intl_active_mat,
            ),
            'hidden_tiers': vd.build_heroine_hidden_voice_tiers(
                bundle_state.get('panels') or effective_state.get('panels'),
                effective_state.get('intimate'),
                bundle_state.get('mechanics') or effective_state.get('mechanics'),
                cast,
                privacy=vd_privacy_mat,
                operation=req_op_v2,
                npc_mind=bundle_state.get('npc_mind'),
                micro_states=bundle_state.get('micro_states'),
            ),
            **({'aux_custom_rules': aux_custom_rules} if aux_custom_rules else {}),
        },
        'session_meta': {
            'zone1_flags': zone1_flags,
            'injected_refs': merged_injected_refs,
            'injected_guides': merged_injected_guides,
            'memory_fps': merged_memory_fps,
            'state_hashes': {**(session_delta.get('state_hashes') or {}),'scope':scope},
            'privacy_guard': build_privacy_guard_meta(effective_state, text=text_input, op=req_op_v2),
        },
        'delivery': {
            'id': record['id'],
            'input_sha256': record['input_sha256'],
            'zone0_sha256': zone0_sha,
            'zone1_sha256': zone1_sha,
        },
    }
    if protocol_mode == 'dual_stream_v2' and isinstance(job, dict) and job.get('resume_stage2'):
        cp = load_stage1_checkpoint(story, key, job)
        if cp is not None:
            res_payload['stage1_checkpoint'] = {
                'foreground_text': cp['foreground_text'],
                'foreground_messages': cp['foreground_messages'],
                'generation_ms': cp['generation_ms'],
                'base_audit': cp['base_audit'],
                **({'voice_scripts': cp['voice_scripts']} if isinstance(cp.get('voice_scripts'), dict) else {}),
                **({'cluster_batch': cp['cluster_batch']} if isinstance(cp.get('cluster_batch'), dict) else {}),
            }
    return res_payload


def verify_delivery(story, key, context, proof):
    delivered = proof.get('delivery')
    if delivered is None:
        return None
    path = story._blob(key, '.delivery.json')
    if not isinstance(delivered, dict) or not path.is_file():
        raise rr.RoundError('缺少本次程序交付记录')
    record = json.loads(path.read_bytes())
    version = record.get('version')
    job = story._read()['jobs'].get(key, {})
    if (context.get('entry_mode') != MODE or version not in (1, 2) or record.get('request_id') != key
            or job.get('status') not in ('generating', 'validating')
            or (job.get('status') == 'generating' and job.get('lease_until', 0) < time.time())
            or not job.get('lease')
            or record.get('lease_sha256') != rr._digest(job['lease'].encode())
            or record.get('context_sha256') != rr._digest(story._blob(key, '.context.json').read_bytes())):
        raise rr.ConflictError('资料交付属于过期任务或租约')
    expected_keys = {'id', 'input_sha256', 'user_message_timestamp'}
    if version == 2:
        expected_keys |= {'zone0_sha256', 'zone1_sha256'}
    if (set(delivered) != expected_keys
            or delivered.get('id') != record.get('id')
            or delivered.get('input_sha256') != record.get('input_sha256')
            or (version == 2 and (delivered.get('zone0_sha256') != record.get('zone0_sha256')
                                  or delivered.get('zone1_sha256') != record.get('zone1_sha256')))
            or proof.get('chat_id') != record.get('chat_id')
            or proof.get('participant_id') != record.get('participant_id')):
        raise rr.RoundError('程序交付身份、内容或会话不符')
    passes = proof.get('read_passes')
    if passes is not None and (not isinstance(passes, list) or not passes or not isinstance(passes[0], dict)):
        raise rr.RoundError('资料交付阶段回执无效')
    first = passes[0].get('outcome', {}) if passes else proof['outcome']
    if not isinstance(first, dict) or not isinstance(first.get('assistant'), dict):
        raise rr.RoundError('资料交付阶段回执无效')
    stamp = delivered.get('user_message_timestamp')
    if (type(stamp) is not int or stamp <= 0 or first.get('userMessageTimestamp') != stamp
            or stamp > first.get('assistant', {}).get('messageTimestamp', 0)
            or stamp > proof['snapshot_message_timestamp']):
        raise rr.RoundError('程序交付缺少本次用户消息回执')
    for source in record['sources']:
        current = story.store._path(source['path']).read_bytes()
        if rr._digest(current) != source['source_sha256_at_result']:
            raise rr.ConflictError('已交付资料源已经改变')
    return record


LIVE_BRIDGE_APIS = frozenset({'Tools.Chat.sendMessageStreaming', 'agy_local_worker'})


def verify(story, key, proof, allow_missing=False):
    context = json.loads(story._blob(key, '.context.json').read_bytes())
    story._source_check(context)
    if not isinstance(proof, dict) or proof.get('api') not in LIVE_BRIDGE_APIS:
        raise rr.RoundError('缺少Operit正式只读会话审计')
    outcome = proof.get('outcome', {})
    if not isinstance(outcome, dict) or not isinstance(outcome.get('assistant'), dict):
        raise rr.RoundError('会话完成回执结构无效')
    stamp = outcome['assistant'].get('messageTimestamp')
    if (outcome.get('type') != 'committed' or outcome.get('status') != 'completed'
            or type(stamp) is not int or proof.get('snapshot_message_timestamp') != stamp
            or not proof.get('chat_id') or not proof.get('participant_id')):
        raise rr.RoundError('正式会话尚未完成或快照不符')
    delivered = verify_delivery(story, key, context, proof)
    tools = proof.get('tools')
    if not isinstance(tools, list) or not (0 if delivered else 1) <= len(tools) <= 128:
        raise rr.RoundError('读取工具审计无效')
    passes=proof.get('read_passes')
    if passes is not None:
        if not isinstance(passes,list) or not 1<=len(passes)<=2:raise rr.RoundError('正式互动只允许一次提交前补读')
        cursor=0;stamps=set()
        for stage in passes:
            if not isinstance(stage,dict):raise rr.RoundError('补读阶段无效')
            receipt=stage.get('outcome',{});timestamp=stage.get('snapshot_message_timestamp');count=stage.get('tool_count')
            if (not isinstance(receipt,dict) or receipt.get('type')!='committed' or receipt.get('status')!='completed'
                    or not isinstance(receipt.get('assistant'),dict) or type(timestamp) is not int or timestamp in stamps
                    or receipt['assistant'].get('messageTimestamp')!=timestamp or stage.get('tool_start')!=cursor
                    or type(count) is not int or count < (0 if delivered else 1)):
                raise rr.RoundError('补读回执身份或工具范围不符')
            stamps.add(timestamp);cursor+=count
        if cursor!=len(tools) or passes[-1]['outcome']!=outcome or passes[-1]['snapshot_message_timestamp']!=stamp:
            raise rr.RoundError('补读累计工具或最终快照不符')
    wanted = context['packet']; covered = set(); verified = []
    is_lazy_v2 = bool(wanted.get('lazy') and delivered and delivered.get('version') == 2)
    memory_refs=context.get('allowed_memory_reads',[])
    required_memory=context.get('required_memory_reads',[])
    memory_covered=set();history_covered={}
    allowed = ({*context.get('allowed_archive', []), *[ref['path'] for ref in memory_refs]}
               if is_lazy_v2
               else {wanted['path'], *context.get('allowed_archive', []), *[ref['path'] for ref in memory_refs]})
    raw = None
    if not is_lazy_v2:
        raw = story.store._path(wanted['path']).read_bytes()
        if rr._digest(raw) != wanted['sha256']:
            raise rr.ConflictError('本次资料包已经改变')
    if delivered:
        for source in delivered['sources']:
            lines = source['verified_lines']
            path = source['path']
            if path == wanted['path']:
                covered.update(lines)
            if path == rr.FILES[0]:
                memory_covered.update(lines)
            if path in context.get('required_history_reads', []):
                history_covered.setdefault(path, set()).update(lines)
    for call in tools:
        if not isinstance(call, dict) or call.get('name') not in LIVE_READ_TOOLS:
            raise rr.RoundError('正式互动工具未许可：'+str(call.get('name') if isinstance(call,dict) else type(call).__name__)+'；允许 '+','.join(LIVE_READ_TOOLS))
        params = call.get('parameters', {})
        if not isinstance(params, dict) or not isinstance(params.get('path'), str):
            raise rr.RoundError('读取工具参数无效')
        path = params['path'].replace('\\', '/')
        for prefix in (proof.get('workspace'), str(story.root)):
            if isinstance(prefix, str) and prefix:
                norm_pref = prefix.replace('\\', '/').rstrip('/')
                if path.startswith(norm_pref + '/'):
                    path = path[len(norm_pref) + 1:]
                    break
        while path.startswith('./'):
            path = path[2:]
        if path not in allowed:
            raise rr.RoundError('读取了非本任务资料：'+path)
        if path==rr.FILES[0]:
            begin,end=params.get('start_line'),params.get('end_line')
            try:
                if isinstance(begin,bool) or isinstance(end,bool) or not re.fullmatch(r'[0-9]+',str(begin)) or not re.fullmatch(r'[0-9]+',str(end)):raise ValueError()
                begin,end=int(begin),int(end)
            except (ValueError,TypeError):raise rr.RoundError('记忆补读行号须为整数')
            if (call['name']!='read_file_part'
                    or not any(ref['start_line']<=begin<=end<=ref['end_line'] for ref in memory_refs)):
                raise rr.RoundError('记忆补读须使用本任务指定的精确行号，不得整库重读')
        entry = {'name': call['name'], 'path': path, 'status': call.get('status')}
        if call.get('status') == 'success' and call['name'] in ('read_file','read_file_full','read_file_part'):
            source = story.store._path(path).read_bytes()
            total_lines = len(source.decode().splitlines())
            raw_b, raw_e = params.get('start_line'), params.get('end_line')
            begin = 1 if raw_b in (None, '') else raw_b
            end = total_lines if raw_e in (None, '') else raw_e
            try:
                lines = _verified_lines(source, call.get('result_text', ''), int(begin), int(end))
            except (ValueError, TypeError) as exc:
                raise rr.RoundError('读取内容未核验: ' + str(exc)) from exc
            entry.update(verified_lines=lines, source_sha256_at_result=rr._digest(source))
            if path == wanted['path']:
                covered.update(lines)
            if path==rr.FILES[0]:memory_covered.update(lines)
            if path in context.get('required_history_reads',[]):history_covered.setdefault(path,set()).update(lines)
        verified.append(entry)
    targets=[];messages=[]
    if not is_lazy_v2:
        missing=required_source_lines(raw,wanted['through_line'])-covered
        if missing:
            targets.append(missing_read_target('packet',wanted['path'],raw,missing))
            messages.append('正式互动资料包未完整读取；缺少行 '+','.join(str(x) for x in sorted(missing)[:12])+'；截断须补完')
    for index,ref in enumerate(required_memory):
        missing=set(range(ref['start_line'],ref['end_line']+1))-memory_covered
        if missing:
            source=story.store._path(ref['path']).read_bytes()
            targets.append(missing_read_target('memory.'+str(index),ref['path'],source,missing))
            messages.append('必要记忆源未完整补读，不能用截断视图合并或转移')
    for index,path in enumerate(context.get('required_history_reads',[])):
        source=story.store._path(path).read_bytes();missing=required_source_lines(source)-history_covered.get(path,set())
        if missing:
            targets.append(missing_read_target('history.'+str(index),path,source,missing))
            messages.append('最近剧情原文超过自动预算，须完整补读后再续写')
    if targets and not allow_missing:raise rr.RoundError('；'.join(messages))
    delivery_audit = None
    if delivered:
        delivery_audit = {
            'kind': delivered.get('kind', 'program_inline_v1'),
            'id': delivered['id'],
            'input_sha256': delivered['input_sha256'],
            'user_message_timestamp': proof['delivery']['user_message_timestamp'],
            'sources': delivered['sources'],
        }
        if delivered.get('version') == 2:
            delivery_audit.update(
                protocol_mode=delivered.get('protocol_mode'),
                zone0_sha256=delivered.get('zone0_sha256'),
                zone1_sha256=delivered.get('zone1_sha256'),
            )
    settlement_audit = proof.get('settlement_audit')
    origin_kind = 'agy_local_worker' if proof.get('api') == 'agy_local_worker' else 'operit_session'
    return {'required_reads_verified': not targets, 'origin': origin_kind, 'chat_id': proof['chat_id'],
            'verified_tools': verified, 'source_manifest': context['audit'],
            **({'material_delivery': delivery_audit} if delivery_audit else {}),
            **({'settlement_audit': settlement_audit} if isinstance(settlement_audit, dict) else {}),
            'snapshot_message_timestamp': stamp, 'packet_sha256': wanted['sha256'],
            'missing_keys':[item['key'] for item in targets],'read_targets':targets}


def _normalize_fallback_decision(raw_fb, valid_locations, current_location, aliases=None, allowed_companions=None):
    if not isinstance(raw_fb, dict):
        raise rr.RoundError('fallback_decision 必须是包含 prompt 与 options 的对象')
    raw_prompt = raw_fb.get('prompt')
    prompt_text = raw_prompt.strip() if isinstance(raw_prompt, str) and raw_prompt.strip() else sc._DEFAULT_DECISION_PROMPT
    cleaned = {'prompt': prompt_text, 'options': []}
    raw_opts = raw_fb.get('options')
    if not isinstance(raw_opts, list):
        raise rr.RoundError('fallback_decision.options 必须是包含 A/B/C 的数组')
    for item in raw_opts:
        if not isinstance(item, dict):
            raise rr.RoundError('fallback_decision.options 每项必须是对象')
        raw_id = item.get('id')
        norm_item = {
            'id': raw_id.strip().upper() if isinstance(raw_id, str) else raw_id,
            'text': item.get('text').strip() if isinstance(item.get('text'), str) else item.get('text'),
        }
        op = item.get('operation')
        if op not in (None, ''):
            if isinstance(op, dict) and op.get('code') == 'move_player' and isinstance(op.get('destination'), str):
                resolved_op = sc._resolve_option_move(
                    op.get('destination'), valid_locations, aliases, current_location,
                    allowed_companions=allowed_companions,
                    raw_companions=op.get('companions'),
                )
                if resolved_op:
                    norm_item['operation'] = resolved_op
            else:
                norm_item['operation'] = op
        cleaned['options'].append(norm_item)
    return decision(cleaned, valid_locations=valid_locations)


_AUDIT_PLACEHOLDERS = frozenset({'同上', '见前文', '已读取', '通过', '无'})


def _clean_single_line(value):
    if not isinstance(value, str):
        return ''
    return re.sub(r'[\r\n]+', ' ', value).strip()


def _autofill_settlement_audit_lines(settlement, context):
    """Fill missing/placeholder non-core narrative audit strings in dual-stage Stage 2 output.
    Never modifies gameplay-affecting fields (category, clock day/time, events, memory, conditions, etc.)."""
    autofilled = []
    sel = (context or {}).get('selection') or {}
    opt_id = str(sel.get('option_id') or '').strip()

    checks = settlement.get('checks')
    if isinstance(checks, dict):
        defaults = {
            'intent': '按本幕玩家输入与所选意图核验推进。',
            'knowledge': '已按在场人物与知情边界核验本幕正文。',
            'action': '已按前台实际正文动作与对白完成结构化提取。',
            'pace': '已按本幕自然节奏收束并承接段末抉择。',
        }
        for key, fallback in defaults.items():
            cleaned = _clean_single_line(checks.get(key))
            if not cleaned or cleaned in _AUDIT_PLACEHOLDERS:
                checks[key] = fallback
                autofilled.append(f'checks.{key}')
            elif cleaned != checks.get(key):
                checks[key] = cleaned

    res = settlement.get('resolution')
    if isinstance(res, dict):
        cat = str(res.get('category') or '').strip()
        raw_basis = _clean_single_line(res.get('basis'))
        if not raw_basis or raw_basis in _AUDIT_PLACEHOLDERS:
            if cat == 'SYSTEM':
                res['basis'] = '按本幕系统免费操作事实结算。'
            elif opt_id in ('A', 'B', 'C'):
                res['basis'] = f'按玩家选定的固定{opt_id}档选项实际互动结算。'
            elif cat in ('A', 'B', 'C'):
                res['basis'] = f'按本幕玩家实际行为判定{cat}档结算。'
            else:
                res['basis'] = '按本幕前台实际互动事实结算。'
            autofilled.append('resolution.basis')
        elif raw_basis != res.get('basis'):
            res['basis'] = raw_basis

        clk = res.get('clock')
        if isinstance(clk, dict):
            raw_clk_basis = _clean_single_line(clk.get('basis'))
            if not raw_clk_basis or raw_clk_basis in _AUDIT_PLACEHOLDERS:
                day = clk.get('day')
                tm = clk.get('time') or ''
                clk['basis'] = f'本幕互动自然推进至第{day}天 {tm}'.strip()
                autofilled.append('resolution.clock.basis')
            elif raw_clk_basis != clk.get('basis'):
                clk['basis'] = raw_clk_basis
    return autofilled


_FOREGROUND_NON_RETRYABLE_TAGS = (
    '前台演播',
    '前台正文已越过体力负荷红线',
    '不能承担高负荷劳动',
    '红线拦截',
    '角色不在场或代写玩家台词',
    '角色不在场或模型代写玩家台词',
    '主角代写台词过多',
    '主角台词超出单幕防呆上限',
    '动作角色不在场',
    '心声角色不在场',
    '旁白不能携带说话人',
    '旁白不带说话人',
    'message.text',
    'decision.prompt',
    'decision.option.text',
    '消息类型无效',
    '剧情须为非空节点数组',
)


def _effective_guardrail_secrets(bundle_state, settlement_or_result=None, context=None):
    """Merge persisted secrets_unlocked with same-turn intel reveal, personal secret unlock, or director beat."""
    base = [str(x).strip() for x in ((bundle_state.get('mechanics') or {}).get('secrets_unlocked') or ()) if str(x).strip()]
    extra = []
    res_obj = None
    if isinstance(settlement_or_result, dict):
        res_obj = settlement_or_result.get('resolution') if isinstance(settlement_or_result.get('resolution'), dict) else None
    if isinstance(res_obj, dict):
        iu = res_obj.get('intel_used')
        if isinstance(iu, dict) and str(iu.get('id') or '').strip():
            extra.append(str(iu.get('id')).strip())
        ss_obj = res_obj.get('scene_state')
        if isinstance(ss_obj, dict) and isinstance(ss_obj.get('unlock_secrets'), list):
            for x in ss_obj['unlock_secrets']:
                if isinstance(x, str) and x.strip() and not x.strip().startswith('INTEL-'):
                    extra.append(x.strip())
    droll = (context or {}).get('director_roll') if isinstance(context, dict) else None
    if isinstance(droll, dict):
        bid = str(
            droll.get('event_id')
            or droll.get('beat_id')
            or ((droll.get('beat') or {}).get('id') if isinstance(droll.get('beat'), dict) else '')
            or ''
        ).strip()
        if bid in ('BEAT-T2-STUDIO-PAINTING-QUESTION', 'BEAT-T2-STUDIO-MENTOR-CALL'):
            extra.append('SECRET-XNW-PAINTING')
        elif bid == 'BEAT-T2-SHEN-URGENT-AUDIT-CALL':
            extra.append('INTEL-001')
    return list(dict.fromkeys([*base, *extra]))


def is_settlement_retryable_error(msg):
    """Return True if a dual-stage validation error belongs to Stage 2 settlement (or decision-only fallback),
    meaning Stage 1 foreground prose is valid and does not need to be regenerated."""
    text = str(msg or '')
    if not text:
        return False
    if '可补充 fallback_decision' in text:
        return True
    return not any(tag in text for tag in _FOREGROUND_NON_RETRYABLE_TAGS)


def stage1_checkpoint_path(story, key):
    return story._blob(key, '.stage1.json')


def clear_stage1_checkpoint(story, key):
    try:
        stage1_checkpoint_path(story, key).unlink(missing_ok=True)
    except OSError:
        pass


def load_stage1_checkpoint(story, key, job):
    """Return validated Stage 1 checkpoint matching (key, base_revision, save_epoch) or None."""
    path = stage1_checkpoint_path(story, key)
    if not path.is_file() or not isinstance(job, dict):
        return None
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get('version') != 1:
        return None
    if data.get('request_id') != key:
        return None
    if data.get('base_revision') != job.get('base_revision'):
        return None
    if str(data.get('save_epoch') or '') != str(job.get('save_epoch') or ''):
        return None
    fg_text = data.get('foreground_text')
    base_audit = data.get('base_audit')
    if not isinstance(fg_text, str) or not fg_text.strip() or not isinstance(base_audit, dict):
        return None
    return data


def save_stage1_checkpoint(story, key, job, context, checkpoint):
    """Validate foreground prose + Stage 1 receipt and persist checkpoint for Stage-2-only retry."""
    if not isinstance(job, dict) or not isinstance(checkpoint, dict):
        return False
    fg_text = checkpoint.get('foreground_text')
    base_audit = checkpoint.get('base_audit')
    if not isinstance(fg_text, str) or not fg_text.strip() or len(fg_text.encode('utf-8')) > 2 * 1024 * 1024:
        return False
    if not isinstance(base_audit, dict) or base_audit.get('api') not in LIVE_BRIDGE_APIS:
        return False
    outcome = base_audit.get('outcome')
    if (not isinstance(outcome, dict) or outcome.get('type') != 'committed'
            or outcome.get('status') != 'completed' or not isinstance(outcome.get('assistant'), dict)):
        return False
    stamp = outcome['assistant'].get('messageTimestamp')
    user_ts = outcome.get('userMessageTimestamp')
    if type(stamp) is not int or base_audit.get('snapshot_message_timestamp') != stamp:
        return False
    if type(user_ts) is not int or user_ts <= 0:
        return False

    try:
        files = story.store._files()
        mem_text = (files[rr.FILES[0]] or b'').decode('utf-8')
        presence = rr._engine(story.root, story.root).parse_presence_from_memory(mem_text)
        valid_locations = policy(story.root)['locations']
        cur_loc = presence['徐志北']['location']
        cmd = (context or {}).get('command')
        candidate_locs = [cur_loc]
        if isinstance(cmd, dict) and cmd.get('code') == 'move_player' and cmd.get('destination') in valid_locations:
            dest = cmd['destination']
            if dest not in candidate_locs:
                candidate_locs.insert(0, dest)
        protagonist_style = load_story_prefs(story.root)['protagonist_style']
        allow_player_dlg = (protagonist_style != 'silent')
        is_cluster_cp = bool(
            (isinstance(job, dict) and job.get('cluster_seal'))
            or (isinstance(context, dict) and context.get('cluster_seal'))
            or (isinstance(checkpoint, dict) and isinstance(checkpoint.get('cluster_batch'), dict))
        )
        cb_raw = (
            ((checkpoint.get('cluster_batch') or {}).get('beat_count') if isinstance(checkpoint, dict) else None)
            or (job or {}).get('cluster_beat_count')
            or (context or {}).get('cluster_beat_count')
            or 1
        )
        beat_mult_cp = max(1, int(cb_raw or 1)) if is_cluster_cp else 1
        max_player_dlg = sc.max_player_dialogue_for_style(protagonist_style) * beat_mult_cp
        bundle_state, _, _ = save_store.load_bundle(story.root, files)
        held_intel_ids = list(((bundle_state.get('intel') or {}).get('held')) or ())
        secrets_unlocked = list(dict.fromkeys([
            *_effective_guardrail_secrets(bundle_state, checkpoint.get('settlement'), context),
            *held_intel_ids,
        ]))
        parsed_fg = None
        for loc in candidate_locs:
            allowed_cast = (
                _effective_move_cast(presence, mem_text, cmd, cur_loc)
                if (isinstance(cmd, dict) and cmd.get('code') == 'move_player' and loc == cmd.get('destination'))
                else scene_cast(presence, mem_text, loc)
            )
            try:
                fg = sc.parse_stream_story(
                    fg_text,
                    allowed_speakers=allowed_cast,
                    partial=False,
                    valid_destinations=valid_locations,
                    location_aliases=location_aliases(story.root),
                    current_location=loc,
                    allow_missing_decision=True,
                    allow_player_dialogue=allow_player_dlg,
                    max_player_dialogue=max_player_dlg,
                )
                sc.guardrail_check(
                    story.root, loc, allowed_cast, fg['messages'],
                    memory_text=mem_text, secrets_unlocked=secrets_unlocked,
                    allow_player_dialogue=allow_player_dlg,
                    max_player_dialogue=max_player_dlg,
                )
                parsed_fg = fg
                break
            except rr.RoundError:
                continue
        if parsed_fg is None:
            return False
    except Exception:
        return False

    raw_msgs = checkpoint.get('foreground_messages')
    fg_msgs = raw_msgs if isinstance(raw_msgs, list) and raw_msgs else parsed_fg['messages']
    gen_ms = checkpoint.get('generation_ms', 0)
    if type(gen_ms) is not int or gen_ms < 0:
        gen_ms = 0
    sanitized_audit = copy.deepcopy(base_audit)
    sanitized_audit.pop('settlement_audit', None)
    record = {
        'version': 1,
        'request_id': key,
        'base_revision': job.get('base_revision', ''),
        'save_epoch': job.get('save_epoch', ''),
        'foreground_text': fg_text,
        'foreground_messages': fg_msgs,
        'generation_ms': gen_ms,
        'base_audit': sanitized_audit,
        'saved_at': time.time(),
    }
    raw_vs = checkpoint.get('voice_scripts')
    if isinstance(raw_vs, dict) and isinstance(raw_vs.get('scripts'), list) and raw_vs['scripts']:
        record['voice_scripts'] = copy.deepcopy(raw_vs)
    raw_cb = checkpoint.get('cluster_batch') if isinstance(checkpoint.get('cluster_batch'), dict) else (
        job.get('cluster_batch') if isinstance(job, dict) and isinstance(job.get('cluster_batch'), dict) else None
    )
    if isinstance(raw_cb, dict) and raw_cb:
        record['cluster_batch'] = copy.deepcopy(raw_cb)
    rr._atomic(stage1_checkpoint_path(story, key), rr._json(record))
    return True


_EVENT_GROUP_ALIASES = {
    'host': 'host_events',
    'affection': 'affection_events',
    'shame': 'shame_events',
    'depravity': 'depravity_events',
    'ds': 'ds_events',
    'vigilance': 'vigilance_events',
}


_EXPLICIT_FLIRT_OR_EROTIC_RE = re.compile(
    r'亲吻|吻|舔|吮|揉捏|爱抚|摩挲|挑逗|撩拨|调情|暧昧|贴身|紧贴|压近|'
    r'耳侧低语|耳边低语|咬耳朵|轻咬|钻进|伸进|探进|解开|褪|脱衣|脱下|'
    r'丝袜|胸|乳|大腿内侧|腰窝|臀|私密|情欲|勾引|诱惑|色情|吻痕|抱紧|拥入怀|揽进怀|'
    r'抚摸|轻抚|滑过腰|捏住下巴|挑起下巴|指腹摩挲|贴上[^\n。！？]{0,4}唇|'
    r'走光|香肩|赤足|露趾|滑落臂弯|扑进怀|栽.*怀|湿透|失态'
)
_POLITE_OR_ACCIDENTAL_RE = re.compile(
    r'礼仪|礼貌|照料|照顾|拢回|拢披肩|拢了拢|披肩|挪椅|藤椅|椅子|递茶|倒茶|递水|递物|端茶|'
    r'扶|搀|发夹|发卡|袖扣|扣眼|勾住|钩住|挂进|不小心|意外|误碰|擦过手背|客套|递给|帮她|替她|'
    r'添茶|拿药|盖被|关窗|挡风|避风|收拾|整理|接过'
)


def _sanitize_settlement_mechanical_noise(settlement, context, files, root, *, raw_input=''):
    """Deterministically clean unambiguous mechanical/schema noise and daily A/B boundary mis-tags
    in Stage 2 settlement JSON without adding an extra LLM retry round-trip."""
    cleaned = []
    if not isinstance(settlement, dict):
        return cleaned

    # Hoist misplaced resolution-only keys accidentally placed at top level of settlement.
    if isinstance(settlement.get('resolution'), dict):
        for rkey in ('scene_state', 'director_echo', 'intel_used', 'task'):
            if rkey in settlement:
                val = settlement.pop(rkey)
                if val not in (None, '', {}) and settlement['resolution'].get(rkey) in (None, ''):
                    settlement['resolution'][rkey] = val
                    cleaned.append(f'settlement.{rkey}(moved_to_resolution)')
                else:
                    cleaned.append(f'settlement.{rkey}(dropped_misplaced)')

    raw_op = settlement.get('operation')
    if isinstance(raw_op, str):
        op_s = raw_op.strip()
        if not op_s or op_s.lower() in (
            '无', '无操作', 'none', 'null', 'nil', 'n/a', 'false',
            'no_op', 'noop', 'action', 'a', 'b', 'c', 'custom', 'system', 'rest', 'begin',
        ):
            settlement['operation'] = None
            cleaned.append('operation(empty_to_none)')
        else:
            lb, rb = op_s.find('{'), op_s.rfind('}')
            if lb != -1 and rb > lb:
                try:
                    parsed_op = json.loads(op_s[lb:rb + 1])
                except Exception:
                    parsed_op = None
                if isinstance(parsed_op, dict) and parsed_op:
                    settlement['operation'] = parsed_op
                    cleaned.append('operation(unwrapped_json_string)')
    elif isinstance(raw_op, list):
        if not raw_op:
            settlement['operation'] = None
            cleaned.append('operation(empty_list_to_none)')
        elif len(raw_op) == 1 and isinstance(raw_op[0], dict) and raw_op[0]:
            settlement['operation'] = raw_op[0]
            cleaned.append('operation(unwrapped_single_list)')
    elif isinstance(raw_op, dict) and not raw_op:
        settlement['operation'] = None
        cleaned.append('operation(empty_dict_to_none)')

    # Deterministically suppress hallucinated Stage 2 item operations when player neither attached an explicit
    # command nor named the item in raw_input (prevents Stage 1 premature item-use hallucinations from crashing Stage 2).
    dropped_item_ids = set()
    dropped_item_names = set()
    _item_op_codes = (
        'use_item', 'transfer_item', 'deploy_item', 'retrieve_item',
        'inspect_deployed', 'keepsake_action', 'equip_wardrobe', 'batch_item_actions',
    )
    _op_candidate = settlement.get('operation')
    _raw_in_txt = str(raw_input or '').strip()
    if (
        isinstance(_op_candidate, dict)
        and _op_candidate.get('code') in _item_op_codes
        and not (isinstance(context, dict) and context.get('command'))
        and _raw_in_txt
    ):
        try:
            _bst_guard, _, _ = save_store.load_bundle(root, files)
            _act_pool = [it for it in ((_bst_guard.get('items') or {}).get('active') or ()) if isinstance(it, dict)]
            _dep_pool = [it for it in ((_bst_guard.get('items') or {}).get('deployed') or ()) if isinstance(it, dict)]
            _ks_pool = [it for it in ((_bst_guard.get('intimate') or {}).get('keepsakes') or ()) if isinstance(it, dict)]
            _player_loc = str(((_bst_guard.get('presence') or {}).get('徐志北') or {}).get('location') or '')

            def _sub_op_grounded(sub):
                if not isinstance(sub, dict):
                    return False
                sc_code = sub.get('code')
                iid = str(sub.get('item_id') or '').strip()
                if sc_code in ('use_item', 'transfer_item', 'deploy_item'):
                    rec = next((it for it in _act_pool if it.get('id') == iid), None)
                    return bool(rec and match_item_in_text(_raw_in_txt, rec, _act_pool))
                if sc_code == 'retrieve_item':
                    local_devs = [d for d in _dep_pool if d.get('location') == _player_loc]
                    dev = next((d for d in local_devs if d.get('id') == iid), None)
                    if not dev:
                        return False
                    has_v = bool(re.search(r'拆除|回收|拆下|拆掉|收回来|取回|拿回|摘下|取下', _raw_in_txt))
                    return bool(match_item_in_text(_raw_in_txt, dev, local_devs) or (has_v and len(local_devs) == 1))
                if sc_code == 'inspect_deployed':
                    dev = next((d for d in _dep_pool if d.get('id') == iid), None)
                    if not dev:
                        return False
                    has_v = bool(re.search(r'远程|监控|画面|针孔|摄像头|录音|监听|窃听|回看|回听|查看.*装置|看一眼.*画面', _raw_in_txt))
                    return bool(match_item_in_text(_raw_in_txt, dev, _dep_pool) or (has_v and len(_dep_pool) == 1))
                if sc_code == 'keepsake_action':
                    ks_id = str(sub.get('keepsake_id') or '').strip()
                    ks = next((k for k in _ks_pool if k.get('id') == ks_id), None)
                    if not ks:
                        return False
                    kname = str(ks.get('name') or '').strip()
                    return bool((ks_id and ks_id in _raw_in_txt) or (kname and kname in _raw_in_txt))
                if sc_code == 'equip_wardrobe':
                    rec = str(sub.get('recipient') or '').strip()
                    wid = str(sub.get('item_id') or '').strip()
                    w_owned = (((_bst_guard.get('intimate') or {}).get('wardrobe') or {}).get(rec) or {}).get('owned') or []
                    w_rec = next((w for w in w_owned if isinstance(w, dict) and w.get('id') == wid), None)
                    if not w_rec:
                        return False
                    wname = str(w_rec.get('name') or '').strip()
                    return bool((wid and wid in _raw_in_txt) or (wname and wname in _raw_in_txt) or match_item_in_text(_raw_in_txt, w_rec, w_owned))
                return True

            def _collect_dropped(sub):
                if not isinstance(sub, dict):
                    return
                iid = str(sub.get('item_id') or '').strip()
                if iid:
                    dropped_item_ids.add(iid)
                    for pool in (_act_pool, _dep_pool):
                        rec = next((it for it in pool if it.get('id') == iid), None)
                        if rec and rec.get('name'):
                            dropped_item_names.add(str(rec['name']).strip())

            if _op_candidate.get('code') == 'batch_item_actions':
                raw_subs = _op_candidate.get('actions')
                if isinstance(raw_subs, list):
                    kept_subs = []
                    for sub in raw_subs:
                        if _sub_op_grounded(sub):
                            kept_subs.append(sub)
                        else:
                            _collect_dropped(sub)
                    if len(kept_subs) != len(raw_subs):
                        if not kept_subs:
                            settlement['operation'] = None
                            cleaned.append('operation(dropped_unrequested_hallucinated_item_op)')
                        elif len(kept_subs) == 1:
                            settlement['operation'] = kept_subs[0]
                            cleaned.append('operation(trimmed_unrequested_batch_item_op)')
                        else:
                            settlement['operation'] = {'code': 'batch_item_actions', 'actions': kept_subs}
                            cleaned.append('operation(trimmed_unrequested_batch_item_op)')
                        qf = settlement.get('quality_flags')
                        if not isinstance(qf, list):
                            qf = []
                            settlement['quality_flags'] = qf
                        if 'premature_item_op_suppressed' not in qf:
                            qf.append('premature_item_op_suppressed')
            elif not _sub_op_grounded(_op_candidate):
                _collect_dropped(_op_candidate)
                settlement['operation'] = None
                cleaned.append('operation(dropped_unrequested_hallucinated_item_op)')
                qf = settlement.get('quality_flags')
                if not isinstance(qf, list):
                    qf = []
                    settlement['quality_flags'] = qf
                if 'premature_item_op_suppressed' not in qf:
                    qf.append('premature_item_op_suppressed')
        except Exception:
            pass

    fb = settlement.get('fallback_decision')
    if isinstance(fb, dict) and isinstance(fb.get('options'), list):
        for idx, opt in enumerate(fb['options']):
            if isinstance(opt, dict) and opt.get('operation') in ('', None) and 'operation' in opt:
                del opt['operation']
                cleaned.append(f'fallback_decision.options[{idx}].operation(dropped_empty)')

    res = settlement.get('resolution')
    if not isinstance(res, dict):
        return cleaned

    for opt_field in ('task', 'intel_used', 'director_echo', 'scene_state'):
        if res.get(opt_field) == '':
            res[opt_field] = None
            cleaned.append(f'resolution.{opt_field}(empty_to_none)')
    if isinstance(res.get('scene_state'), dict):
        ss_obj = res['scene_state']
        for dkey in ('attire_updates', 'trace_adds', 'trace_clears', 'inter_heroine_deltas', 'body_acts', 'npc_moves', 'npc_arrivals'):
            if dkey in ss_obj and ss_obj[dkey] in ([], ''):
                ss_obj[dkey] = {}
                cleaned.append(f'resolution.scene_state.{dkey}(empty_to_dict)')
        for lkey in ('present_actors', 'keepsake_adds', 'keepsake_updates', 'shop_adds', 'unlock_secrets', 'phone_events', 'spycam_clues'):
            if lkey in ss_obj and ss_obj[lkey] in ({}, ''):
                ss_obj[lkey] = []
                cleaned.append(f'resolution.scene_state.{lkey}(empty_to_list)')
    if res.get('conditions') == '':
        res['conditions'] = None
        cleaned.append('resolution.conditions(empty_to_none)')
    elif isinstance(res.get('conditions'), dict):
        cond_obj = res['conditions']
        raw_npc = cond_obj.get('npc')
        if isinstance(raw_npc, str):
            stripped_npc = raw_npc.strip()
            if stripped_npc == '':
                cond_obj['npc'] = None
                cleaned.append('resolution.conditions.npc(empty_to_none)')
            elif stripped_npc not in rr.CONDITION_NPCS:
                cond_obj['npc'] = None
                cleaned.append(f'resolution.conditions.npc(unregistered_to_none:{stripped_npc})')
            elif stripped_npc != raw_npc:
                cond_obj['npc'] = stripped_npc
        if (cond_obj.get('npc') is None
                and isinstance(cond_obj.get('stress_signals'), int)
                and not isinstance(cond_obj.get('stress_signals'), bool)
                and cond_obj['stress_signals'] > 0):
            cond_obj['stress_signals'] = 0
            cleaned.append('resolution.conditions.stress_signals(zeroed_for_none_npc)')
    if isinstance(res.get('sleep'), dict) and res['sleep'].get('start') == '':
        res['sleep']['start'] = None
        cleaned.append('resolution.sleep.start(empty_to_none)')
    if isinstance(res.get('memory'), dict):
        for _mk in ('chronicle_digest', 'era_digest'):
            if res['memory'].get(_mk) == '':
                res['memory'][_mk] = None
                cleaned.append(f'resolution.memory.{_mk}(empty_to_none)')

    # Normalize resolution.items: drop duplicate consume/archive already handled by operation (or dropped hallucinated op), and rename item_id -> id.
    res_items = res.get('items')
    if isinstance(res_items, list) and res_items:
        op_now = settlement.get('operation')
        op_item_id = ''
        op_item_name = ''
        if isinstance(op_now, dict) and op_now.get('code') in ('transfer_item', 'use_item', 'deploy_item', 'retrieve_item'):
            op_item_id = str(op_now.get('item_id') or '').strip()
            if op_item_id:
                try:
                    bundle_st_it, _, _ = save_store.load_bundle(root, files)
                    for bucket in ('active', 'deployed'):
                        for rec in (bundle_st_it.get('items') or {}).get(bucket, ()):
                            if isinstance(rec, dict) and rec.get('id') == op_item_id:
                                op_item_name = str(rec.get('name') or '').strip()
                                break
                        if op_item_name:
                            break
                except Exception:
                    op_item_name = ''
        kept_items = []
        for idx, item in enumerate(res_items):
            if isinstance(item, dict) and isinstance(item.get('entry'), dict):
                entry = item['entry']
                if 'item_id' in entry and 'id' not in entry:
                    entry['id'] = entry.pop('item_id')
                    cleaned.append(f'resolution.items[{idx}].entry(item_id_to_id)')
                act = str(entry.get('action') or '').strip()
                eid = str(entry.get('id') or '').strip()
                ename = str(entry.get('name') or '').strip()
                if act in ('consume', 'archive') and (
                    (op_item_id and (eid == op_item_id or (op_item_name and ename == op_item_name and not eid)))
                    or (dropped_item_ids and eid in dropped_item_ids)
                    or (dropped_item_names and ename in dropped_item_names)
                ):
                    cleaned.append(f'resolution.items[{idx}](dropped_duplicate_op_item)')
                    continue
            kept_items.append(item)
        if len(kept_items) != len(res_items):
            res['items'] = kept_items

    # Rule 10: disallow new task when free SYSTEM or an active unfinished task already exists.
    if res.get('task') is not None:
        cat = str(res.get('category') or '').strip()
        has_active_task = False
        try:
            bundle_st, _, _ = save_store.load_bundle(root, files)
            cur_t = ((bundle_st.get('tasks') or {}).get('current'))
            has_active_task = isinstance(cur_t, dict) and cur_t.get('status') != '已完成'
        except Exception:
            has_active_task = False
        if cat == 'SYSTEM' or has_active_task:
            res['task'] = None
            cleaned.append('resolution.task(cleared_disallowed)')

    # Normalize short event group aliases, re-route uniquely-owned cross-group registry tags,
    # deduplicate repeated (group, target, tag) entries, and drop strictly no-op monitor-target noise:
    # vigilance_events(target='徐承邺', tags=['无异常回合']).
    # Non-noop vigilance tags on '徐承邺' are intentionally preserved so strict validation rejects & retries them!
    events = res.get('events')
    if isinstance(events, list):
        unique_tag_owner = {}
        valid_groups = set()
        try:
            eng = rr._engine(root, root)
            reg_groups = (eng._load_event_registry() or {}).get('groups') or {}
            valid_groups = set(reg_groups.keys())
            tag_owners = {}
            for gname, gentries in reg_groups.items():
                for gitem in (gentries or ()):
                    tname = gitem.get('tag') if isinstance(gitem, dict) else None
                    if isinstance(tname, str) and tname:
                        tag_owners.setdefault(tname, set()).add(gname)
            unique_tag_owner = {t: next(iter(gs)) for t, gs in tag_owners.items() if len(gs) == 1}
        except Exception:
            unique_tag_owner = {}
            valid_groups = set()

        expanded = []
        for ev in events:
            if isinstance(ev, dict):
                grp = ev.get('group')
                if isinstance(grp, str) and grp.strip() in _EVENT_GROUP_ALIASES:
                    ev['group'] = _EVENT_GROUP_ALIASES[grp.strip()]
                    cleaned.append(f"resolution.events.group({grp.strip()}_to_{ev['group']})")
                grp_now = ev.get('group')
                raw_tags = ev.get('tags')
                tgt_now = ev.get('target')
                if (isinstance(grp_now, str) and grp_now != 'host_events'
                        and isinstance(raw_tags, list) and raw_tags and unique_tag_owner):
                    invalid_grp = bool(valid_groups) and grp_now not in valid_groups
                    same_tags = []
                    rerouted = {}
                    for t in raw_tags:
                        owner_grp = unique_tag_owner.get(t) if isinstance(t, str) else None
                        allow_host_fix = (invalid_grp and owner_grp == 'host_events' and tgt_now == '系统宿主')
                        if owner_grp and owner_grp != grp_now and (owner_grp != 'host_events' or allow_host_fix):
                            rerouted.setdefault(owner_grp, []).append(t)
                            cleaned.append(f'resolution.events.reroute({t}:{grp_now}_to_{owner_grp})')
                        else:
                            same_tags.append(t)
                    if rerouted:
                        if same_tags:
                            ev['tags'] = same_tags
                            expanded.append(ev)
                        for rgrp, rtags in rerouted.items():
                            moved = copy.deepcopy(ev)
                            moved['group'] = rgrp
                            moved['tags'] = rtags
                            expanded.append(moved)
                        continue
            expanded.append(ev)

        kept = []
        seen_tags = set()
        for ev in expanded:
            if (isinstance(ev, dict) and ev.get('group') == 'vigilance_events'
                    and ev.get('target') == '徐承邺'
                    and isinstance(ev.get('tags'), list)
                    and ev['tags']
                    and set(ev['tags']) <= {'无异常回合'}):
                cleaned.append('resolution.events.vigilance(dropped_noop_monitor_target)')
                continue
            if (isinstance(ev, dict) and isinstance(ev.get('group'), str)
                    and isinstance(ev.get('target'), str) and isinstance(ev.get('tags'), list)):
                grp_k = ev['group']
                tgt_k = ev['target']
                dedup_tags = []
                for t in ev['tags']:
                    if isinstance(t, str):
                        sig = (grp_k, tgt_k, t)
                        if sig in seen_tags:
                            cleaned.append(f'resolution.events.dedup({grp_k}:{tgt_k}:{t})')
                            continue
                        seen_tags.add(sig)
                    dedup_tags.append(t)
                if not dedup_tags and ev['tags']:
                    continue
                if len(dedup_tags) != len(ev['tags']):
                    ev['tags'] = dedup_tags
            kept.append(ev)
        # Daily A/B boundary sanitizer: in non-intimate daily turns, silently drop polite-care/accidental
        # false positives on DS_04 (刺激_物理), SHAME_19 (心理破冰_暧昧试探), and orphan AFFECTION_12 (欲拒还迎_嘴硬心软).
        cat_now = str(res.get('category') or '').strip().upper()
        ss_bd = res.get('scene_state') if isinstance(res.get('scene_state'), dict) else {}
        intimate_now = bool(ss_bd.get('intimate_active'))
        active_sensual_mod_targets = set()
        active_phys_device_targets = set()
        try:
            bundle_st_bd, _, _ = save_store.load_bundle(root, files)
            if not intimate_now:
                intimate_now = bool((bundle_st_bd.get('intimate') or {}).get('scene_active'))
            eff_priv_bd = str(
                ss_bd.get('privacy')
                or ((bundle_st_bd.get('intimate') or {}).get('privacy'))
                or 'open_public'
            )
            if not intimate_now and cat_now == 'B' and eff_priv_bd != 'open_public':
                _room_bd = set(
                    ss_bd.get('present_actors')
                    or (bundle_st_bd.get('intimate') or {}).get('present_actors')
                    or (bundle_st_bd.get('cast') or ())
                )
                if '徐承邺' not in _room_bd:
                    _is_cluster_bd = len(sp._split_cluster_inputs(str(raw_input or (context or {}).get('action') or (context or {}).get('text') or ''))) >= 2
                    _intimate_esc_tags = {
                        'C烈度_中度', 'C烈度_深度', 'C烈度_重度',
                        '高潮_轻度累积', '高潮_中度累积', '高潮_重度累积', '触发高潮_绝顶清算',
                        '临界突破_魅力压迫', '临界突破_心理羞辱',
                    }
                    _has_esc_ev = any(
                        isinstance(ev, dict) and isinstance(ev.get('tags'), list) and bool(set(ev['tags']) & _intimate_esc_tags)
                        for ev in kept
                    )
                    _has_body_acts_bd = bool(isinstance(ss_bd.get('body_acts'), dict) and any(ss_bd['body_acts'].values()))
                    if _has_esc_ev or (_is_cluster_bd and _has_body_acts_bd):
                        intimate_now = True
            _bd_actors = ((bundle_st_bd.get('buffs') or {}).get('actors') or {})
            for _bh in save_store.HEROINES:
                _bh_mods = {
                    str(b.get('modifier') or '')
                    for b in (_bd_actors.get(_bh) or ())
                    if isinstance(b, dict) and int(b.get('turns') or 0) > 0 and not b.get('spent')
                }
                _has_mt_bd = ('micro_tease' in _bh_mods) and (eff_priv_bd in ('open_public', 'semi_open', 'thin_wall'))
                if _has_mt_bd or bool(_bh_mods & {'remote_vibe', 'aphrodisiac_potent', 'sensory_lock'}):
                    active_sensual_mod_targets.add(_bh)
                if _has_mt_bd or ('remote_vibe' in _bh_mods):
                    active_phys_device_targets.add(_bh)
            _op_bd = settlement.get('operation')
            _sub_ops_bd = (
                [a for a in (_op_bd.get('actions') or ()) if isinstance(a, dict)]
                if isinstance(_op_bd, dict) and _op_bd.get('code') == 'batch_item_actions'
                else ([_op_bd] if isinstance(_op_bd, dict) else [])
            )
            if _sub_ops_bd:
                _act_items_bd = {
                    str(it.get('id') or ''): it
                    for it in ((bundle_st_bd.get('items') or {}).get('active') or ())
                    if isinstance(it, dict) and it.get('id')
                }
                _room_h_bd = [
                    h for h in (
                        ss_bd.get('present_actors')
                        or (bundle_st_bd.get('intimate') or {}).get('present_actors')
                        or (bundle_st_bd.get('cast') or ())
                    )
                    if h in save_store.HEROINES
                ]
                for _sop_bd in _sub_ops_bd:
                    if _sop_bd.get('code') != 'use_item':
                        continue
                    _it_bd = _act_items_bd.get(str(_sop_bd.get('item_id') or '').strip())
                    if not isinstance(_it_bd, dict):
                        continue
                    _eff_bd = str(_it_bd.get('system_effect') or '').strip()
                    _mod_bd, _ = sp._resolve_item_buff_modifier(_it_bd, effect_str=_eff_bd)
                    _pb_bd = (
                        sp.parse_buff_effect_v3(
                            _eff_bd,
                            item_category=str(_it_bd.get('category') or ''),
                            item_blob=f"{_it_bd.get('name', '')} {_it_bd.get('desc', '')}",
                            usage_mode=str(_it_bd.get('usage_mode') or ''),
                            target_hint=str(_sop_bd.get('target') or ''),
                        )
                        if _eff_bd.startswith('buff:') else None
                    )
                    _pb_scope_bd = str(_pb_bd.get('scope') or '') if isinstance(_pb_bd, dict) else ''
                    if _pb_scope_bd == 'host':
                        continue
                    _is_sensual_it = bool(
                        (_mod_bd in ('remote_vibe', 'aphrodisiac_potent', 'sensory_lock'))
                        or (_mod_bd == 'micro_tease' and eff_priv_bd in ('open_public', 'semi_open', 'thin_wall'))
                        or (isinstance(_pb_bd, dict) and _pb_bd.get('domain') == 'sensual' and _mod_bd != 'wine')
                    )
                    _is_phys_dev_it = bool(
                        _mod_bd == 'remote_vibe'
                        or (_mod_bd == 'micro_tease' and eff_priv_bd in ('open_public', 'semi_open', 'thin_wall'))
                    )
                    if not (_is_sensual_it or _is_phys_dev_it):
                        continue
                    _tgt_bd = str(_sop_bd.get('target') or '').strip()
                    if _pb_scope_bd == 'zone':
                        _targets_bd = list(_room_h_bd)
                    elif _tgt_bd in save_store.HEROINES:
                        _targets_bd = [_tgt_bd]
                    else:
                        # actor 级道具目标缺失或非女主时严禁广播全室
                        continue
                    for _th_bd in _targets_bd:
                        if _is_sensual_it:
                            active_sensual_mod_targets.add(_th_bd)
                        if _is_phys_dev_it:
                            active_phys_device_targets.add(_th_bd)
        except Exception:
            pass
        if not intimate_now and cat_now in ('A', 'B') and kept:
            player_action_txt = str(raw_input or (context or {}).get('action') or (context or {}).get('text') or '')
            _buff_sensory_re = re.compile(r'震|抖|颤|潮热|发软|发烫|喘|失稳|酥麻|湿热|耳热|耳尖|耳根|泛红|绯红|咬唇|暗流|药效|热意|发虚|发颤|燥热|发酥|腿软|失态')
            daily_kept = []
            for ev in kept:
                if (isinstance(ev, dict) and isinstance(ev.get('group'), str)
                        and isinstance(ev.get('tags'), list) and ev['tags']):
                    grp_d = ev['group']
                    ev_tgt = str(ev.get('target') or '')
                    ev_txt = str(ev.get('evidence') or '')
                    haystack = f'{player_action_txt}\n{ev_txt}'
                    has_explicit_flirt = bool(_EXPLICIT_FLIRT_OR_EROTIC_RE.search(haystack))
                    has_polite_ev = bool(_POLITE_OR_ACCIDENTAL_RE.search(ev_txt))
                    has_polite_action_only = bool(
                        _POLITE_OR_ACCIDENTAL_RE.search(player_action_txt)
                        and not re.search(r'试探|暗示|逗|撩|调侃|逼近|贴近|低声|压低|暧昧|有意|刻意|借机|趁机', player_action_txt)
                    )
                    has_polite_or_accidental = has_polite_ev or has_polite_action_only
                    # 道具感官反应只看正文 evidence（ev_txt），严禁拿玩家指令里的「微震器」字样充当女主反应
                    has_buff_sensory_ev = bool(ev_tgt in active_sensual_mod_targets and _buff_sensory_re.search(ev_txt))
                    has_phys_dev_ev = bool(ev_tgt in active_phys_device_targets and _buff_sensory_re.search(ev_txt))
                    new_tags = []
                    for t in ev['tags']:
                        if grp_d == 'ds_events' and t == '刺激_物理':
                            if cat_now == 'A':
                                if not has_phys_dev_ev:
                                    cleaned.append(f'resolution.events.daily_boundary(dropped_刺激_物理_on_{cat_now})')
                                    continue
                            elif (not has_explicit_flirt) and (not has_buff_sensory_ev):
                                cleaned.append(f'resolution.events.daily_boundary(dropped_刺激_物理_on_{cat_now})')
                                continue
                        elif grp_d == 'shame_events' and t == '心理破冰_暧昧试探':
                            if (not has_explicit_flirt) and (not has_buff_sensory_ev) and (cat_now == 'A' or has_polite_or_accidental):
                                cleaned.append(f'resolution.events.daily_boundary(dropped_心理破冰_暧昧试探_on_{cat_now})')
                                continue
                        new_tags.append(t)
                    if not new_tags:
                        continue
                    if len(new_tags) != len(ev['tags']):
                        ev = dict(ev, tags=new_tags)
                daily_kept.append(ev)

            # Drop orphan 欲拒还迎_嘴硬心软 on non-intimate daily A/B turns when target has no remaining flirt/intimate tag
            # and neither player action nor evidence expresses explicit flirting/erotic touch or active buff reaction.
            flirt_context_tags = {
                'C烈度_轻度', 'C烈度_中度', 'C烈度_深度', 'C烈度_重度',
                '心理破冰_暧昧试探', '意外撞破_私密自渎',
                '刺激_视觉', '刺激_嗅觉', '刺激_听觉', '刺激_物理',
                '高潮_轻度累积', '高潮_中度累积', '高潮_重度累积', '触发高潮_绝顶清算',
            }
            targets_with_flirt = set()
            for ev in daily_kept:
                if isinstance(ev, dict) and isinstance(ev.get('target'), str) and isinstance(ev.get('tags'), list):
                    if set(ev['tags']) & flirt_context_tags:
                        targets_with_flirt.add(ev['target'])
            final_daily = []
            for ev in daily_kept:
                if (isinstance(ev, dict) and ev.get('group') == 'affection_events'
                        and isinstance(ev.get('target'), str) and isinstance(ev.get('tags'), list)
                        and '欲拒还迎_嘴硬心软' in ev['tags']
                        and ev['target'] not in targets_with_flirt):
                    ev_txt_orb = str(ev.get('evidence') or '')
                    haystack = f"{player_action_txt}\n{ev_txt_orb}"
                    has_mod_ev = bool(ev['target'] in active_sensual_mod_targets and _buff_sensory_re.search(ev_txt_orb))
                    if (not _EXPLICIT_FLIRT_OR_EROTIC_RE.search(haystack)) and (not has_mod_ev):
                        rem = [t for t in ev['tags'] if t != '欲拒还迎_嘴硬心软']
                        cleaned.append(f'resolution.events.daily_boundary(dropped_orphan_欲拒还迎_嘴硬心软_on_{cat_now})')
                        if not rem:
                            continue
                        ev = dict(ev, tags=rem)
                final_daily.append(ev)
            kept = final_daily

        if kept != events:
            res['events'] = kept

    return cleaned


def normalize_dual_stage(story, context, result, *, raw_input=''):
    """Merge dual-stage foreground script + background SUMMARY settlement into canonical result."""
    if not isinstance(result, dict):
        return result, {}
    if result.get('dual_stage_version') != 1:
        # single_prefix_v2 协议同样按契约允许 "" 表示空可选项；执行核心空串归一化以对齐校验层
        single = copy.deepcopy(result)
        files_s = story.store._files()
        s_notes = _sanitize_settlement_mechanical_noise(
            single, context, files_s, story.root, raw_input=raw_input
        )
        return single, ({'single_stage_sanitized': s_notes} if s_notes else {})
    rr._keys(
        result,
        {'dual_stage_version', 'foreground_text', 'settlement', 'voice_scripts'},
        '双阶段结果',
        {'dual_stage_version', 'foreground_text', 'settlement'},
    )
    settlement = copy.deepcopy(result['settlement'])
    if not isinstance(settlement, dict):
        raise rr.RoundError('后台结算结果须为JSON对象')
    charged = sp.enabled(story.root)
    files = story.store._files()
    sanitized_notes = _sanitize_settlement_mechanical_noise(
        settlement, context, files, story.root, raw_input=raw_input
    )
    allowed_settle = {'operation', 'handoff', 'checks', 'quality_flags', 'fallback_decision'} | ({'resolution'} if charged else set())
    req_settle = {'operation', 'handoff', 'checks'} | ({'resolution'} if charged else set())
    rr._keys(settlement, allowed_settle, '后台结算结果', req_settle)
    autofilled_audit = _autofill_settlement_audit_lines(settlement, context)
    if context.get('command'):
        def _canon_op(val):
            if not isinstance(val, dict):
                return val
            d = {}
            for k, v in val.items():
                if k == 'quantity' and v == 1:
                    continue
                if k == 'companions':
                    comps_c = _normalize_move_companions(v, strict=False)
                    if comps_c:
                        d[k] = sorted(comps_c)
                    continue
                if k == 'actions' and isinstance(v, list):
                    d[k] = [_canon_op(x) for x in v]
                else:
                    d[k] = v
            return d
        if _canon_op(settlement.get('operation')) == _canon_op(context['command']):
            settlement['operation'] = copy.deepcopy(context['command'])
        elif settlement.get('operation') is not None or not isinstance(settlement.get('handoff'), str) or not settlement.get('handoff').strip():
            raise rr.RoundError('后台结算未保留玩家明确操作；不能执行时须明确待处理且不提交操作')
    mem_text = files[rr.FILES[0]].decode('utf-8')
    presence = rr._engine(story.root, story.root).parse_presence_from_memory(mem_text)
    op = settlement.get('operation')
    valid_locations = policy(story.root)['locations']
    origin_loc = presence['徐志北']['location']
    location = origin_loc
    if isinstance(op, dict) and op.get('code') == 'move_player' and op.get('destination') in valid_locations:
        location = op['destination']
    allowed_cast = _effective_move_cast(presence, mem_text, op, origin_loc)
    protagonist_style = load_story_prefs(story.root)['protagonist_style']
    allow_player_dlg = (protagonist_style != 'silent')
    is_cluster_nds = bool(isinstance(context, dict) and context.get('cluster_seal'))
    beat_mult_nds = max(1, int((context or {}).get('cluster_beat_count') or 1)) if is_cluster_nds else 1
    max_player_dlg = sc.max_player_dialogue_for_style(protagonist_style) * beat_mult_nds
    fg = sc.parse_stream_story(
        result['foreground_text'],
        allowed_speakers=allowed_cast,
        partial=False,
        valid_destinations=valid_locations,
        location_aliases=location_aliases(story.root),
        current_location=location,
        allow_missing_decision=True,
        allow_player_dialogue=allow_player_dlg,
        max_player_dialogue=max_player_dlg,
    )
    resolved_decision = fg['decision']
    used_fallback_decision = False
    if resolved_decision is None:
        # Enforce redline guardrails on foreground prose BEFORE allowing any fallback_decision recovery.
        bundle_state, _, _ = save_store.load_bundle(story.root, files)
        secrets_unlocked = _effective_guardrail_secrets(bundle_state, settlement, context)
        sc.guardrail_check(
            story.root, location, allowed_cast, fg['messages'],
            memory_text=mem_text, secrets_unlocked=secrets_unlocked,
            allow_player_dialogue=allow_player_dlg,
            max_player_dialogue=max_player_dlg,
        )
        raw_fb = settlement.get('fallback_decision')
        if raw_fb in (None, ''):
            reason = fg.get('decision_missing_reason') or '未检测到完整抉择'
            raise rr.RoundError(
                f'前台演播缺少完整的 ---DECISION--- 与 A/B/C 三项抉择（{reason}），'
                '后台结算可补充 fallback_decision 字段以完成本幕提交'
            )
        resolved_decision = _normalize_fallback_decision(
            raw_fb, valid_locations, location, aliases=location_aliases(story.root),
            allowed_companions=allowed_cast,
        )
        used_fallback_decision = True
    eff_input = str(raw_input or context.get('action') or context.get('text') or '')
    if charged and sp.detect_shop_custom_request(eff_input):
        ss_chk = (settlement.get('resolution') or {}).get('scene_state')
        has_s2_adds = isinstance(ss_chk, dict) and bool(ss_chk.get('shop_adds'))
        has_prose_adds = bool(sp.extract_shop_adds_from_prose(fg['messages']))
        if not has_s2_adds and not has_prose_adds:
            raise rr.RoundError(
                '本轮触发了【商城定制】，但 resolution.scene_state.shop_adds 为空；'
                '请结合 shop_custom_query 与当前剧情直接构思 1～3 件不重名的适配新道具填入 '
                'resolution.scene_state.shop_adds（优先包含当前已解锁品级立即可用款）'
            )
    raw_vs_bundle = result.get('voice_scripts')
    if isinstance(raw_vs_bundle, dict):
        vs_tier = vd.normalize_tier(raw_vs_bundle.get('tier'), default='free')
        vs_model = str(raw_vs_bundle.get('tts_model') or '').strip()
        vs_entries = raw_vs_bundle.get('scripts')
        if isinstance(vs_entries, list) and vs_entries:
            try:
                vd_checked = vd.validate_and_apply_voice_scripts(
                    fg['messages'],
                    {'scripts': vs_entries},
                    tier=vs_tier,
                    tts_model=vs_model,
                )
                fg['messages'] = vd_checked['patched_messages']
            except Exception:
                pass
    merged = {
        'messages': fg['messages'],
        'decision': resolved_decision,
        'operation': settlement['operation'],
        'handoff': settlement['handoff'],
        'checks': settlement['checks'],
    }
    if charged:
        merged['resolution'] = settlement['resolution']
    extra = {'dual_stage': True}
    if used_fallback_decision:
        extra['decision_fallback'] = True
    if autofilled_audit:
        extra['audit_lines_autofilled'] = autofilled_audit
    if sanitized_notes:
        extra['settlement_sanitized'] = sanitized_notes
    if 'quality_flags' in settlement:
        qf = settlement['quality_flags']
        if not isinstance(qf, list) or len(qf) > 16 or not all(isinstance(x, str) and len(x) <= 200 for x in qf):
            raise rr.RoundError('quality_flags须为字符串数组')
        extra['quality_flags'] = qf
    return merged, extra


def _accepted_checks(checks, raw_input, selection):
    """Bind accepted intent to player evidence, without turning model commentary into player motives."""
    out = dict(checks)
    option = (selection or {}).get('option_id') if isinstance(selection, dict) else None
    label = f'选项{option}，' if option in ('A', 'B', 'C', 'CUSTOM', 'BEGIN', 'REST') else ''
    text = ' '.join(str(raw_input or '').splitlines()).strip()
    prefix = label + '玩家原文 '
    if len(text) > 2000 - len(prefix):
        text = text[:1950] + '…（全文见本幕 input）'
    out['intent'] = prefix + text if text else (label + '无文字输入，操作单列')
    rr._audit_line(out['intent'], 'checks.intent', reason=True)
    return out


def assemble(story, key, job, result, context, audit):
    result, extra_audit = normalize_dual_stage(
        story, context, result, raw_input=str((job or {}).get('action') or ''),
    )
    charged = sp.enabled(story.root)
    fields = {'messages','decision','operation','handoff','checks'} | ({'resolution'} if charged else set())
    rr._keys(result, fields, '互动结果', fields)
    decision(result['decision'], valid_locations=policy(story.root)['locations'])
    rr._keys(result['checks'], {'intent', 'knowledge', 'action', 'pace'}, 'checks', {'intent', 'knowledge', 'action', 'pace'})
    for name, value in result['checks'].items():
        rr._audit_line(value, 'checks.' + name, reason=True)
    if context['command'] and result['operation'] != context['command']:
        if result['operation'] is not None or not isinstance(result['handoff'], str) or not result['handoff'].strip():
            raise rr.RoundError('模型不能变更玩家明确操作；不能执行时须明确待处理且不提交操作')
    # Deterministic zero-cost red-line guardrail check (speaker sovereignty, info-gap secrets, residence lock).
    files = story.store._files()
    mem_text = files[rr.FILES[0]].decode('utf-8')
    presence = rr._engine(story.root, story.root).parse_presence_from_memory(mem_text)
    op = result.get('operation')
    origin_loc_asm = presence['徐志北']['location']
    eff_loc = origin_loc_asm
    if isinstance(op, dict) and op.get('code') == 'move_player' and op.get('destination') in policy(story.root)['locations']:
        eff_loc = op['destination']
    eff_cast = _effective_move_cast(presence, mem_text, op, origin_loc_asm)
    bundle_state, _, _ = save_store.load_bundle(story.root, files)
    effective_unlocked = _effective_guardrail_secrets(bundle_state, result, context)
    held_intel_ids = tuple(str(x).strip() for x in ((bundle_state.get('intel') or {}).get('held') or ()) if str(x).strip())
    protagonist_style = load_story_prefs(story.root)['protagonist_style']
    allow_player_dlg = (protagonist_style != 'silent')
    is_cluster_asm = bool((isinstance(job, dict) and job.get('cluster_seal')) or (isinstance(context, dict) and context.get('cluster_seal')))
    beat_mult_asm = max(1, int((job or {}).get('cluster_beat_count') or (context or {}).get('cluster_beat_count') or 1)) if is_cluster_asm else 1
    max_player_dlg = sc.max_player_dialogue_for_style(protagonist_style) * beat_mult_asm
    intimate_active = bool((bundle_state.get('intimate') or {}).get('scene_active'))
    guard = sc.guardrail_check(
        story.root, eff_loc, eff_cast, result['messages'],
        memory_text=mem_text, secrets_unlocked=effective_unlocked,
        allow_player_dialogue=allow_player_dlg,
        max_player_dialogue=max_player_dlg,
        panels=bundle_state.get('panels'),
        intimate_active=intimate_active,
        decision=result.get('decision'),
        player_input=str(job.get('action') or ''),
        held_intel=held_intel_ids,
    )
    accepted_audit = {**audit, **extra_audit,
                      'checks': _accepted_checks(result['checks'], job.get('action'), job.get('selection'))}
    if is_cluster_asm:
        accepted_audit['cluster_seal'] = True
        accepted_audit['cluster_beat_count'] = beat_mult_asm
        if isinstance(job, dict) and isinstance(job.get('cluster_batch'), dict):
            accepted_audit['cluster_batch'] = copy.deepcopy(job['cluster_batch'])
        if isinstance(job, dict) and isinstance(job.get('cluster_seal_playback'), dict):
            accepted_audit['cluster_seal_playback'] = copy.deepcopy(job['cluster_seal_playback'])
    # Model interpretation is diagnostic only. Never feed it into memory or player intent.
    if result['checks']['intent'] != accepted_audit['checks']['intent']:
        accepted_audit['model_intent_note'] = result['checks']['intent']
    if context.get('delivered_echo_ids'):
        accepted_audit['delivered_echo_ids'] = list(context['delivered_echo_ids'])
    if isinstance(context.get('director_roll'), dict):
        accepted_audit['director_roll'] = copy.deepcopy(context['director_roll'])
    if isinstance(context.get('cluster_director_rolls'), list) and context['cluster_director_rolls']:
        accepted_audit['cluster_director_rolls'] = copy.deepcopy(context['cluster_director_rolls'])
    _wv_list_asm = (job.get('wager_verdicts') if isinstance(job, dict) else None)
    _wv_one_asm = (job.get('wager_verdict') if isinstance(job, dict) else None) or (
        context.get('pre_turn_verdict') if isinstance(context, dict) else None
    )
    if isinstance(_wv_list_asm, list) and _wv_list_asm:
        accepted_audit['wager_verdicts'] = copy.deepcopy(_wv_list_asm)
    elif isinstance(_wv_one_asm, dict) and _wv_one_asm:
        accepted_audit['wager_verdict'] = copy.deepcopy(_wv_one_asm)
    if guard.get('warnings'):
        accepted_audit['guardrail_warnings'] = guard['warnings']
    guard_signals = list(guard.get('review_signals') or ())
    s2_signals = sc.extract_settlement_review_signals(
        story.root, extra_audit.get('quality_flags') or (),
        secrets_unlocked=effective_unlocked,
        panels=bundle_state.get('panels'),
    )
    all_review_signals = guard_signals + s2_signals
    if all_review_signals:
        accepted_audit['review_signals'] = all_review_signals
    if charged:
        if not job.get('reservation') or job['reservation']['status']!='held':raise rr.ConflictError('预扣已结束，拒绝旧结果')
        accepted_audit['reservation'] = copy.deepcopy(job['reservation'])
    accepted_audit['requested_operation'] = copy.deepcopy(context['command'])
    if context['command']:
        accepted_audit['origin'] = 'player_action'
    return {'schema_version': 3 if charged else 2, 'entry_mode': MODE, 'request_id': key,
            **({'resolution':result['resolution']} if charged else {}),
            'base_revision': job.get('working_revision', job['base_revision']), 'input': job['action'],
            **{k: result[k] for k in ('messages', 'decision', 'operation', 'handoff')},
            'selection': job.get('selection'), 'audit': accepted_audit}
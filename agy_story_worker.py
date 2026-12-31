#!/usr/bin/env python3
"""Standalone Termux Story Worker: Antigravity CLI (Stage 1) + Direct Secondary API (Stage 2).

Replaces the Operit 2 bridge for live_interaction (`dual_stream_v2`) while keeping
the exact same local RoundStore transaction, streaming preview, TTS prewarm,
HTML custom rules (via Zone 0 / settlement_spec), and secondary settlement model.

Usage:
    python3 agy_story_worker.py                  # Run worker daemon (uses agy_worker_config.json)
    python3 agy_story_worker.py --check          # Verify agy CLI, secondary API, and local server
    python3 agy_story_worker.py --config path    # Use a custom config JSON path
"""

from __future__ import annotations

import argparse
import copy
import errno
import fcntl
import hashlib
import json
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import save_store  # noqa: E402
import scene_cluster as scluster  # noqa: E402
import story_compiler as sc  # noqa: E402
import voice_director as vd  # noqa: E402

DEFAULT_CONFIG_PATH = ROOT / 'agy_worker_config.json'
STAGE1_CWD = ROOT / '.round-runtime' / 'agy-stage1-cwd'
STAGE1_RULES_DIR = STAGE1_CWD / '.agent' / 'rules'
STAGE2_CWD = ROOT / '.round-runtime' / 'agy-stage2-cwd'
STAGE2_FAILED_DUMP_DIR = ROOT / '日志' / 'stage2_failed_raw'
STAGE2_FAILED_DUMP_KEEP = 30
FUSION_CWD = ROOT / '.round-runtime' / 'agy-fusion-cwd'
MICRO_CWD = ROOT / '.round-runtime' / 'agy-micro-cwd'
VOICE_DIRECTOR_CWD = ROOT / '.round-runtime' / 'agy-voice-director-cwd'
_FUSION_AGY_LOCK = threading.Lock()
_MICRO_AGY_LOCK = threading.Lock()
_VOICE_DIRECTOR_AGY_LOCK = threading.Lock()
QUOTA_AUTO_COOLDOWN_SECONDS = 120.0
QUOTA_MANUAL_COOLDOWN_SECONDS = 30.0
QUOTA_ERROR_COOLDOWN_SECONDS = 15.0
_QUOTA_ERROR_KEYWORDS = ('quota', 'limit', '429', 'resource_exhausted', 'rate_limit')
WORKER_LOCK_FILE = Path(tempfile.gettempdir()) / 'agy_story_worker.lock'
PROJECT_RULES_DIR = ROOT / '.agent' / 'rules'
WORKER_PROTOCOL_VERSION = '2.3.5'
TERMUX_AGY_BIN = '/data/data/com.termux/files/usr/bin/agy'

DEFAULT_AGY_MODELS = [
    ('gemini-4-neon-high', 'Gemini Neon (High)'),
    ('gemini-4-neon-xhigh', 'Gemini Neon (XHigh)'),
    ('gemini-4-neon-medium', 'Gemini Neon (Medium)'),
    ('gemini-4-neon-low', 'Gemini Neon (Low)'),
    ('gemini-4-carbon-high', 'Gemini Carbon (High)'),
    ('gemini-4-carbon-medium', 'Gemini Carbon (Medium)'),
    ('gemini-4-carbon-low', 'Gemini Carbon (Low)'),
    ('gemini-helium-high', 'Gemini Helium (High)'),
    ('gemini-helium-xhigh', 'Gemini Helium (XHigh)'),
    ('gemini-helium-medium', 'Gemini Helium (Medium)'),
    ('gemini-helium-low', 'Gemini Helium (Low)'),
    ('gemini-4-hydrogen-high', 'Gemini Hydrogen (High)'),
    ('gemini-4-hydrogen-xhigh', 'Gemini Hydrogen (XHigh)'),
    ('gemini-4-hydrogen-medium', 'Gemini Hydrogen (Medium)'),
    ('gemini-4-hydrogen-low', 'Gemini Hydrogen (Low)'),
    ('gemini-pro-orchestrator-neon', 'Orchestrator (Neon)'),
    ('gemini-pro-orchestrator', 'Orchestrator (Carbon)'),
    ('claude-opus-5-5-high', 'Claude Opus 5.5 (High)'),
    ('claude-opus-5-5-medium', 'Claude Opus 5.5 (Medium)'),
    ('claude-opus-5-5-low', 'Claude Opus 5.5 (Low)'),
    ('claude-sonnet-5-5-high', 'Claude Sonnet 5.5 (High)'),
    ('claude-sonnet-5-5-medium', 'Claude Sonnet 5.5 (Medium)'),
    ('claude-sonnet-5-5-low', 'Claude Sonnet 5.5 (Low)'),
]

STAGE1_RUNTIME_LOCK_TEXT = """# Stage 1 Foreground Theater Stream Lock

You are executing Stage 1 (foreground story streaming) of a live interactive theater engine.
Follow these runtime constraints with zero exceptions:
1. NEVER invoke any tools (no file reading, no shell commands, no web search, no subagents). All authoritative rules, scene state, and memory for this turn are already provided in your system rules and user prompt.
2. Output ONLY the raw foreground script lines (`[N]...`, `[A:角色名]...`, `[D:在场角色名]...`, `[T:徐志北]...`) followed by `---DECISION---` and the A/B/C decision block as required by the scene rules.
3. NEVER output JSON, markdown code fences (```), preambles, explanations, meta-commentary, or postscripts. Begin directly with the first story tag line.
4. FORMAT & PERSPECTIVE PRECEDENCE: If any supplementary writing rule conflicts with this theater protocol, ALWAYS obey this lock and Zone 0/1: use second-person 「你」 for 徐志北 narration/action, start every line with `[N]`/`[A:...]`/`[D:...]`/`[T:...]`, NEVER use KaTeX/LaTeX math formatting, and ALWAYS end with the `---DECISION---` A/B/C block.
"""

STAGE2_RUNTIME_LOCK_TEXT = """# Stage 2 Backend JSON Settlement Lock

You are executing Stage 2 (stateless structured JSON settlement) of a live interactive theater engine.
Follow these runtime constraints with zero exceptions:
1. NEVER invoke any tools (no file reading, no shell commands, no web search, no subagents). All context and foreground prose for this turn are already inside the user JSON payload.
2. Treat each user message as an independent turn to settle based strictly on the provided JSON payload and your Stage 2 system schema rules.
3. Output ONLY ONE raw, valid JSON object matching the Stage 2 settlement schema. NEVER wrap it in markdown code fences (```), and NEVER add explanations or prose before or after the JSON object.
"""

FUSION_RUNTIME_LOCK_TEXT = """# Item Fusion JSON Synthesis Lock

You are executing a stateless item-fusion synthesis request for a live interactive theater engine.
Follow these runtime constraints with zero exceptions:
1. NEVER invoke any tools (no file reading, no shell commands, no web search, no subagents). All item data and rules are already in your system rules and user JSON payload.
2. Output ONLY ONE raw, valid JSON object matching the requested item fusion schema. NEVER wrap it in markdown code fences (```), and NEVER add explanations or prose before or after the JSON object.
"""

SHOP_FORGE_RUNTIME_LOCK_TEXT = """# Custom Shop Forge JSON Synthesis Lock

You are executing a stateless custom shop / wardrobe forging request for a live interactive theater engine.
Follow these runtime constraints with zero exceptions:
1. NEVER invoke any tools (no file reading, no shell commands, no web search, no subagents). All catalog, scene context, and forge rules are already in your system rules and user JSON payload.
2. Output ONLY ONE raw, valid JSON object matching the custom shop / wardrobe forge schema (`scene_diagnosis`, `existing_recommendations`, `custom_items`). NEVER wrap it in markdown code fences (```), and NEVER add explanations or prose before or after the JSON object.
"""

VOICE_DIRECTOR_RUNTIME_LOCK_TEXT = """# Stage 1.5 Voice Director JSON Polish Lock

You are executing a stateless voice-direction polishing request for a live interactive theater engine.
Follow these runtime constraints with zero exceptions:
1. NEVER invoke any tools (no file reading, no shell commands, no web search, no subagents). All dialogue context and target Fish TTS tier rules are already provided in your system rules and user JSON payload.
2. Output ONLY ONE raw, valid JSON object matching `{"scripts":[{"idx":int,"voice_script":"..."}]}`. NEVER wrap it in markdown code fences (```), NEVER alter spoken words, and NEVER add prose before or after the JSON object.
"""

PHONE_REPLY_RUNTIME_LOCK_TEXT = """# Diegetic Phone Fast Reply JSON Lock

You are executing a stateless fast WeChat reply request for a live interactive theater engine.
Follow these runtime constraints with zero exceptions:
1. NEVER invoke any tools (no file reading, no shell commands, no web search, no subagents). All persona, memory, location, and guardrail context are already provided in your system rules and user JSON payload.
2. Output ONLY ONE raw, valid JSON object matching `{"reply":"...","mood":"calm|warm|guarded|flustered","intent":null or object}`. NEVER wrap it in markdown code fences (```), and NEVER add explanations or prose before or after the JSON object.
"""

MICRO_BEAT_RUNTIME_LOCK_TEXT = """# System 1 Fast Micro-Beat JSON Lock

You are executing a stateless fast in-scene micro-beat reaction for a live interactive theater engine.
Follow these runtime constraints with zero exceptions:
1. NEVER invoke any tools (no file reading, no shell commands, no web search, no subagents). All scene, persona, wardrobe, and guardrail context are already provided in your system rules and user JSON payload.
2. Output ONLY ONE raw, valid JSON object matching `{"messages":[{"kind":"action|dialogue|narration","speaker":"...","text":"..."}],"hint_escalate":false}`. NEVER wrap it in markdown code fences (```), and NEVER add explanations or prose before or after the JSON object.
"""

_ANSI_RE = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')
_THINK_TAG_RE = re.compile(r'<think(?:ing)?>[\s\S]*?</think(?:ing)?>', re.IGNORECASE)
_FENCE_RE = re.compile(r'```(?:json)?\s*([\s\S]*?)```', re.IGNORECASE)
_INLINE_DECISION_RE = re.compile(r'(?:^|\n)\s*---\s*DECISION\s*---', re.IGNORECASE)
_FRONTMATTER_RE = re.compile(r'\A\s*---\r?\n[\s\S]*?\r?\n---\r?\n?')
_SAFE_SLUG_RE = re.compile(r'[^0-9A-Za-z_-]+')


def _log(msg: str) -> None:
    ts = time.strftime('%H:%M:%S')
    print(f'[{ts}] [agy-worker] {msg}', flush=True)


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


DEFAULT_PROJECT_RULE_EXCLUDE = (
    'dev-guardrails.md',
    'main-branch.md',
    'dev-*.md',
    '*-branch.md',
)


def default_config() -> dict:
    return {
        'server_url': 'http://127.0.0.1:5000',
        'primary': {
            'model_id': 'gemini-4-neon-high',
            'agy_bin': 'agy',
            'include_project_rules': True,
            'project_rule_exclude': list(DEFAULT_PROJECT_RULE_EXCLUDE),
            'rule_chunk_bytes': 20000,
            'rules_token_budget': 18500,
            'turn_timeout_seconds': 300,
            'init_timeout_seconds': 35,
        },
        'session': {
            'policy': 'continuous',
            'max_turns': 12,
        },
        'settlement': {
            'protocol': 'openai',
            'agy_model_id': 'gemini-4-carbon-low',
            'agy_max_turns': 8,
            'base_url': 'https://api.openai.com/v1',
            'api_key': '',
            'model_id': '',
            'provider_name': '副模型 API',
            'thinking_mode': 'auto',
            'temperature': 0.2,
            'max_tokens': 4096,
            'timeout_seconds': 120,
            'extra_headers': {},
            'extra_body': {},
        },
        'fusion': {
            'target': 'secondary',
            'timeout_seconds': 90,
        },
        'micro_beat': {
            'provider': 'follow_settlement',
            'agy_model_id': 'gemini-4-carbon-low',
            'protocol': 'openai',
            'base_url': '',
            'api_key': '',
            'model_id': '',
            'max_tokens': 360,
            'temperature': 0.65,
            'timeout_seconds': 24,
        },
        'voice_director': {
            'mode': 'off',
            'provider': 'follow_settlement',
            'agy_model_id': 'gemini-4-carbon-low',
            'protocol': 'openai',
            'base_url': '',
            'api_key': '',
            'model_id': '',
            'timeout_seconds': 12,
            'max_tokens': 1400,
            'temperature': 0.45,
        },
    }


def load_config(path: Path) -> dict:
    cfg = default_config()
    if path.is_file():
        raw = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(raw, dict):
            cfg = _deep_merge(cfg, raw)
            # Upgrade legacy default 16500 budget so 3-heroine Zone 1 never overflows when project rules are enabled.
            if int((cfg.get('primary') or {}).get('rules_token_budget') or 0) == 16500:
                cfg['primary']['rules_token_budget'] = 18500
    # Optional environment variable overrides
    if os.environ.get('AGY_WORKER_SERVER_URL'):
        cfg['server_url'] = os.environ['AGY_WORKER_SERVER_URL'].strip()
    if os.environ.get('AGY_PRIMARY_MODEL'):
        cfg['primary']['model_id'] = os.environ['AGY_PRIMARY_MODEL'].strip()
    if os.environ.get('AGY_SETTLEMENT_PROTOCOL'):
        cfg['settlement']['protocol'] = os.environ['AGY_SETTLEMENT_PROTOCOL'].strip().lower()
    if os.environ.get('AGY_SETTLEMENT_BASE_URL'):
        cfg['settlement']['base_url'] = os.environ['AGY_SETTLEMENT_BASE_URL'].strip()
    if os.environ.get('AGY_SETTLEMENT_API_KEY'):
        cfg['settlement']['api_key'] = os.environ['AGY_SETTLEMENT_API_KEY'].strip()
    if os.environ.get('AGY_SETTLEMENT_MODEL'):
        cfg['settlement']['model_id'] = os.environ['AGY_SETTLEMENT_MODEL'].strip()
    if os.environ.get('AGY_FUSION_TARGET'):
        ft = os.environ['AGY_FUSION_TARGET'].strip().lower()
        if ft in ('secondary', 'primary'):
            cfg['fusion']['target'] = ft
    cfg['server_url'] = str(cfg.get('server_url') or 'http://127.0.0.1:5000').rstrip('/')
    return cfg


def save_config(path: Path, cfg: dict) -> None:
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, path)


def read_expected_plugin_version() -> str:
    return f'{WORKER_PROTOCOL_VERSION}-agy'


def estimate_tokens(text: str) -> int:
    """Conservative token estimator for mixed Chinese/English text."""
    if not text:
        return 0
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    non_ascii = len(text) - ascii_chars
    return int(ascii_chars / 3.4 + non_ascii * 0.9) + 16


def _split_long_line_safely(line: str, limit: int) -> list[str]:
    """Split a single line exceeding `limit` UTF-8 bytes, preferring safe JSON/clause delimiters."""
    # Prefer delimiter-aligned splits for minified JSON or dense rule lines before char fallback.
    delims = ('},', '],', '",', ',', '。', '；', ' ')
    out: list[str] = []
    rest = line
    while len(rest.encode('utf-8')) > limit:
        # Find longest prefix <= limit bytes
        acc = 0
        cut = 0
        for idx, ch in enumerate(rest):
            cb = len(ch.encode('utf-8'))
            if acc + cb > limit:
                break
            acc += cb
            cut = idx + 1
        if cut <= 0:
            cut = 1
        window = rest[:cut]
        min_keep = max(1, int(cut * 0.55))
        best = -1
        for d in delims:
            pos = window.rfind(d)
            if pos >= min_keep:
                best = pos + len(d)
                break
        split_at = best if best > 0 else cut
        out.append(rest[:split_at])
        rest = rest[split_at:]
    if rest:
        out.append(rest)
    return out


def _is_md_boundary_line(line: str) -> bool:
    s = line.lstrip()
    if not s:
        return True
    return s.startswith(('# ', '## ', '### ', '#### ', '【', '---'))


def split_markdown_by_bytes(text: str, max_bytes: int) -> list[str]:
    """Split markdown on semantic section/blank-line boundaries so each UTF-8 chunk stays <= max_bytes."""
    limit = max(2048, int(max_bytes))
    if len(text.encode('utf-8')) <= limit:
        return [text]
    chunks: list[str] = []
    cur_lines: list[str] = []
    cur_bytes = 0

    def _flush_with_preferred_break() -> None:
        nonlocal cur_lines, cur_bytes
        if not cur_lines:
            return
        # Look back up to the last 35% of lines for a clean heading/blank-line boundary
        # so lists/paragraphs aren't sliced mid-item unless necessary.
        if len(cur_lines) >= 4:
            min_bytes = int(limit * 0.60)
            running = 0
            best_idx = -1
            for i, ln in enumerate(cur_lines):
                if i > 0 and running >= min_bytes and _is_md_boundary_line(ln):
                    best_idx = i
                running += len(ln.encode('utf-8'))
            if 0 < best_idx < len(cur_lines):
                chunks.append(''.join(cur_lines[:best_idx]))
                tail = cur_lines[best_idx:]
                cur_lines = tail
                cur_bytes = sum(len(x.encode('utf-8')) for x in tail)
                return
        chunks.append(''.join(cur_lines))
        cur_lines = []
        cur_bytes = 0

    for line in text.splitlines(keepends=True):
        lb = len(line.encode('utf-8'))
        if lb > limit:
            if cur_lines:
                chunks.append(''.join(cur_lines))
                cur_lines = []
                cur_bytes = 0
            pieces = _split_long_line_safely(line, limit)
            if len(pieces) > 1:
                chunks.extend(pieces[:-1])
            if pieces:
                cur_lines = [pieces[-1]]
                cur_bytes = len(pieces[-1].encode('utf-8'))
            continue
        if cur_bytes + lb > limit and cur_lines:
            _flush_with_preferred_break()
            if cur_bytes + lb > limit and cur_lines:
                chunks.append(''.join(cur_lines))
                cur_lines = []
                cur_bytes = 0
        cur_lines.append(line)
        cur_bytes += lb
    if cur_lines:
        chunks.append(''.join(cur_lines))
    return chunks


def ensure_isolated_repo(cwd: Path) -> None:
    """Ensure `cwd` has its own real .git root so agy never climbs up to project AGENTS.md."""
    cwd.mkdir(parents=True, exist_ok=True)
    (cwd / '.agent' / 'rules').mkdir(parents=True, exist_ok=True)
    git_head = cwd / '.git' / 'HEAD'
    if not git_head.is_file():
        subprocess.run(
            ['git', 'init', '-q'],
            cwd=str(cwd),
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def ensure_isolated_stage1_repo() -> None:
    """Ensure STAGE1_CWD has its own real .git root so agy never climbs up to project AGENTS.md."""
    ensure_isolated_repo(STAGE1_CWD)


def prepare_stage2_rules(
    system_prompt: str,
    *,
    cwd: Path = STAGE2_CWD,
    chunk_bytes: int = 20000,
    rules_token_budget: int = 16500,
    lock_text: str = STAGE2_RUNTIME_LOCK_TEXT,
) -> tuple[str, dict]:
    """Write Stage 2 / Aux JSON schema rules under `cwd/.agent/rules/` without 24KB truncation."""
    ensure_isolated_repo(cwd)
    rules_dir = cwd / '.agent' / 'rules'
    for old in rules_dir.glob('*.md'):
        try:
            old.unlink()
        except OSError:
            pass
    for stray in ('GEMINI.md', 'AGENTS.md'):
        p = cwd / stray
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass

    frontmatter = '---\ntrigger: always_on\n---\n'
    fm_bytes = len(frontmatter.encode('utf-8'))
    eff_chunk_bytes = max(4096, min(22000, int(chunk_bytes)) - fm_bytes)

    sections: list[tuple[str, str, bool]] = [
        ('00_stage2_lock', str(lock_text or STAGE2_RUNTIME_LOCK_TEXT).strip(), True),
    ]
    if system_prompt and system_prompt.strip():
        sections.append(('01_stage2_system', system_prompt.strip(), True))

    used_tokens = 0
    written_files = 0
    overflow_parts: list[str] = []
    overflowed = False
    for prefix, content, must_inline in sections:
        parts = split_markdown_by_bytes(content, eff_chunk_bytes)
        for idx, part in enumerate(parts, 1):
            est = estimate_tokens(part)
            if not must_inline and (overflowed or used_tokens + est > rules_token_budget):
                overflowed = True
                overflow_parts.append(part)
                continue
            fname = f'{prefix}_p{idx:02d}.md' if len(parts) > 1 else f'{prefix}.md'
            (rules_dir / fname).write_text(frontmatter + part + '\n', encoding='utf-8')
            used_tokens += est
            written_files += 1

    overflow_text = '\n\n'.join(overflow_parts).strip()
    return overflow_text, {
        'rule_files': written_files,
        'rules_est_tokens': used_tokens,
        'overflow_bytes': len(overflow_text.encode('utf-8')),
    }


def resolve_agy_settlement_model(base_model: str, attempt: int, thinking_mode: str) -> str:
    """Resolve effective Antigravity settlement model with smart retry tier escalation."""
    mid = str(base_model or 'gemini-4-carbon-low').strip() or 'gemini-4-carbon-low'
    mode = str(thinking_mode or 'auto').strip().lower()
    if mode == 'off':
        return mid
    if mode == 'on':
        if mid.endswith('-low'):
            return mid[:-4] + '-medium'
        return mid
    # auto: attempt 1 uses base_model; attempt 2 steps -low -> -medium; attempt 3 -> -high
    if attempt == 2:
        if mid.endswith('-low'):
            return mid[:-4] + '-medium'
        if mid.endswith('-medium'):
            return mid[:-7] + '-high'
    elif attempt >= 3:
        if mid.endswith('-low'):
            return mid[:-4] + '-high'
        if mid.endswith('-medium'):
            return mid[:-7] + '-high'
    return mid


def _is_excluded_project_rule(filename: str, exclude_patterns: tuple[str, ...] | list[str] | None = None) -> bool:
    import fnmatch
    pats = DEFAULT_PROJECT_RULE_EXCLUDE if exclude_patterns is None else tuple(exclude_patterns)
    low = str(filename or '').strip().lower()
    return any(fnmatch.fnmatch(low, str(p or '').strip().lower()) for p in pats if str(p or '').strip())


def collect_project_rule_files(
    exclude_patterns: tuple[str, ...] | list[str] | None = None,
) -> list[tuple[str, str]]:
    """Read non-hidden .md story rule files in <project>/.agent/rules/, excluding dev/git engineering rules."""
    if not PROJECT_RULES_DIR.is_dir():
        return []
    found: list[tuple[str, str]] = []
    for path in sorted(PROJECT_RULES_DIR.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file() or path.name.startswith('.') or path.suffix.lower() != '.md':
            continue
        if _is_excluded_project_rule(path.name, exclude_patterns):
            continue
        raw = path.read_text(encoding='utf-8', errors='replace')
        body = _FRONTMATTER_RE.sub('', raw).strip()
        if body:
            found.append((path.name, body))
    return found


def compute_project_rules_digest(
    exclude_patterns: tuple[str, ...] | list[str] | None = None,
) -> str:
    """Compute a live SHA-256 digest of eligible .agent/rules/*.md files so edits/removals auto-rotate sessions."""
    h = hashlib.sha256()
    for name, body in collect_project_rule_files(exclude_patterns):
        h.update(name.encode('utf-8'))
        h.update(b'\0')
        h.update(body.encode('utf-8'))
        h.update(b'\0')
    return h.hexdigest()


def prepare_stage1_rules(
    zone0_global: str,
    zone1_scene: str,
    *,
    include_project_rules: bool = True,
    exclude_patterns: tuple[str, ...] | list[str] | None = None,
    chunk_bytes: int = 20000,
    rules_token_budget: int = 18500,
) -> tuple[str, dict]:
    """Write system-level always_on rules under STAGE1_CWD/.agent/rules/ without 24KB truncation.

    Zone 0 and Zone 1 are prioritized as `must_inline=True` so supplementary project rules can never
    evict core game rules or scene character cards into Turn 1 user overflow.
    Returns (turn1_overflow_prefix, stats_dict).
    """
    ensure_isolated_stage1_repo()
    for old in STAGE1_RULES_DIR.glob('*.md'):
        try:
            old.unlink()
        except OSError:
            pass
    # Also remove any stray root GEMINI.md / AGENTS.md inside the isolated dir.
    for stray in ('GEMINI.md', 'AGENTS.md'):
        p = STAGE1_CWD / stray
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass

    frontmatter = '---\ntrigger: always_on\n---\n'
    fm_bytes = len(frontmatter.encode('utf-8'))
    eff_chunk_bytes = max(4096, min(22000, int(chunk_bytes)) - fm_bytes)

    # Allocate budget to core runtime lock + Zone 0 + Zone 1 first (must_inline=True),
    # while preserving alphabetical file order (00_lock -> 01_rule_* -> 02_zone0 -> 03_zone1)
    # so Zone 0/1 always appear closest to the user turn and hold higher recency weight.
    sections: list[tuple[str, str, bool]] = [
        ('00_runtime_lock', STAGE1_RUNTIME_LOCK_TEXT.strip(), True),
    ]
    if zone0_global and zone0_global.strip():
        sections.append(('02_zone0_global', zone0_global.strip(), True))
    if zone1_scene and zone1_scene.strip():
        sections.append(('03_zone1_scene', zone1_scene.strip(), True))
    loaded_project_rule_names: list[str] = []
    if include_project_rules:
        for r_idx, (r_name, r_body) in enumerate(collect_project_rule_files(exclude_patterns), 1):
            slug = _SAFE_SLUG_RE.sub('_', Path(r_name).stem).strip('_')[:24] or f'rule{r_idx}'
            sections.append((f'01_rule_{r_idx:02d}_{slug}', r_body, False))
            loaded_project_rule_names.append(r_name)

    used_tokens = 0
    written_files = 0
    overflow_parts: list[str] = []
    overflowed = False

    for prefix, content, must_inline in sections:
        parts = split_markdown_by_bytes(content, eff_chunk_bytes)
        for idx, part in enumerate(parts, 1):
            est = estimate_tokens(part)
            if not must_inline and (overflowed or used_tokens + est > rules_token_budget):
                overflowed = True
                overflow_parts.append(part)
                continue
            fname = f'{prefix}_p{idx:02d}.md' if len(parts) > 1 else f'{prefix}.md'
            (STAGE1_RULES_DIR / fname).write_text(frontmatter + part + '\n', encoding='utf-8')
            used_tokens += est
            written_files += 1

    overflow_text = '\n\n'.join(overflow_parts).strip()
    stats = {
        'rule_files': written_files,
        'project_rules': loaded_project_rule_names,
        'rules_est_tokens': used_tokens,
        'overflow_bytes': len(overflow_text.encode('utf-8')),
    }
    return overflow_text, stats


def resolve_agy_bin(configured: str = 'agy') -> str:
    """Resolve executable path for `agy` cleanly, failing fast outside Termux."""
    cand = str(configured or 'agy').strip() or 'agy'
    if os.path.isabs(cand) and os.path.isfile(cand) and os.access(cand, os.X_OK):
        return cand
    found = shutil.which(cand)
    if found:
        return found
    if os.path.isfile(TERMUX_AGY_BIN) and os.access(TERMUX_AGY_BIN, os.X_OK):
        return TERMUX_AGY_BIN
    raise RuntimeError(
        f'找不到可执行的 agy 程序（当前配置={cand!r}）。请在 Termux 中运行本 Worker，切勿在 Pydroid3 中启动。'
    )


def acquire_single_instance_lock():
    """Ensure only one agy_story_worker.py runs at a time on this device."""
    WORKER_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    fp = open(WORKER_LOCK_FILE, 'a+', encoding='utf-8')
    try:
        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES):
            fp.close()
            raise RuntimeError('已有另一个 agy_story_worker.py 实例正在运行，已退出以避免抢占任务。') from exc
        # Filesystem does not support flock (e.g. FUSE): degrade gracefully without blocking startup.
        return fp
    fp.seek(0)
    fp.truncate()
    fp.write(f'{os.getpid()}\n')
    fp.flush()
    return fp


def fetch_agy_models(agy_bin: str = 'agy', *, fallback_to_default: bool = True) -> list[dict]:
    """Query `agy models` to populate web UI's available_models selector."""
    models: list[tuple[str, str]] = []
    seen: set[str] = set()
    try:
        res = subprocess.run(
            [agy_bin, 'models'],
            capture_output=True,
            text=True,
            timeout=20,
            cwd=str(STAGE1_CWD if STAGE1_CWD.is_dir() else ROOT),
        )
        if res.returncode == 0:
            cleaned = _ANSI_RE.sub('', res.stdout or '')
            for raw_line in cleaned.replace('\r', '\n').splitlines():
                line = raw_line.strip()
                if not line or 'Fetching available models' in line:
                    continue
                m = re.match(r'^([a-z0-9][a-z0-9._-]{2,80})(?:\t+|\s{2,})(.+)$', line)
                if m:
                    mid = m.group(1).strip()
                    if mid not in seen:
                        seen.add(mid)
                        models.append((mid, m.group(2).strip()))
    except Exception as exc:
        if fallback_to_default:
            _log(f'读取 agy models 失败，使用内置列表: {exc}')
        else:
            _log(f'后台刷新 agy models 失败，保留现有列表: {exc}')
    if not models:
        if not fallback_to_default:
            return []
        models = list(DEFAULT_AGY_MODELS)
    return [
        {
            'provider_id': 'antigravity',
            'provider_name': 'Antigravity CLI',
            'model_id': mid,
        }
        for mid, _label in models
    ]


def _extract_agy_usage_payload(raw_text: str) -> dict | None:
    """Extract the official JSON object emitted by `agy usage --json`, skipping leading log noise."""
    cleaned = _ANSI_RE.sub('', raw_text or '').strip()
    if not cleaned:
        return None
    candidates: list[str] = []
    candidates.extend(extract_balanced_json_objects(cleaned))
    first = cleaned.find('{')
    last = cleaned.rfind('}')
    if first >= 0 and last > first:
        sliced = cleaned[first:last + 1]
        if sliced not in candidates:
            candidates.append(sliced)
    parsed: list[dict] = []
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                parsed.append(obj)
        except Exception:
            continue
    for obj in parsed:
        if isinstance(obj.get('command'), dict) or 'status' in obj:
            return obj
    return parsed[0] if parsed else None


def fetch_agy_usage(agy_bin: str = 'agy', timeout: float = 20.0) -> dict:
    """Read official Antigravity remaining quota via read-only CLI `agy usage --json`."""
    fetched_at = round(time.time(), 3)

    def _unavailable(err: str) -> dict:
        return {
            'available': False,
            'fetched_at': fetched_at,
            'refreshing': False,
            'error': str(err or '暂无法读取 Antigravity 官方额度')[:240],
            'groups': [],
        }

    try:
        res = subprocess.run(
            [agy_bin, 'usage', '--json'],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(STAGE1_CWD if STAGE1_CWD.is_dir() else ROOT),
        )
    except subprocess.TimeoutExpired:
        return _unavailable(f'获取 Antigravity 官方额度超时（>{int(timeout)}s）')
    except Exception as exc:
        return _unavailable(f'调用 agy usage 失败：{exc}')

    payload = _extract_agy_usage_payload(res.stdout or '')
    if payload is None and res.stderr:
        payload = _extract_agy_usage_payload(res.stderr)

    if payload is None:
        detail = (_ANSI_RE.sub('', (res.stderr or res.stdout or '')).strip().splitlines() or [''])[-1]
        if res.returncode != 0:
            return _unavailable(f'agy usage 返回异常（exit={res.returncode}）：{detail[:160]}' if detail else f'agy usage 返回异常（exit={res.returncode}）')
        return _unavailable('agy usage 未返回可解析的 JSON 数据')

    status = str(payload.get('status') or '').strip().upper()
    cmd_obj = payload.get('command') if isinstance(payload.get('command'), dict) else {}
    data_obj = cmd_obj.get('data') if isinstance(cmd_obj.get('data'), dict) else {}
    raw_groups = data_obj.get('groups')

    if status and status != 'SUCCESS' and not isinstance(raw_groups, list):
        err_detail = str(payload.get('error') or payload.get('response') or f'status={status}').strip()
        return _unavailable(f'官方额度查询不可用：{err_detail[:180]}')

    if not isinstance(raw_groups, list) or not raw_groups:
        err_detail = str(payload.get('error') or '').strip()
        return _unavailable(
            err_detail[:200]
            if err_detail
            else '当前账号未返回官方额度数据（可能使用 API Key 鉴权或暂不支持额度查询）'
        )

    groups: list[dict] = []
    for raw_g in raw_groups[:10]:
        if not isinstance(raw_g, dict):
            continue
        g_name = str(raw_g.get('name') or '').strip()[:120]
        if not g_name:
            continue
        g_desc = str(raw_g.get('description') or '').strip()[:360]
        raw_buckets = raw_g.get('buckets') if isinstance(raw_g.get('buckets'), list) else []
        buckets: list[dict] = []
        for raw_b in raw_buckets[:8]:
            if not isinstance(raw_b, dict):
                continue
            rf_raw = raw_b.get('remaining_fraction')
            if isinstance(rf_raw, bool) or not isinstance(rf_raw, (int, float)):
                continue
            rf_val = float(rf_raw)
            if not math.isfinite(rf_val):
                continue
            rf_clamped = max(0.0, min(1.0, round(rf_val, 6)))
            buckets.append({
                'id': str(raw_b.get('id') or '').strip()[:80],
                'name': str(raw_b.get('name') or '').strip()[:120],
                'window': str(raw_b.get('window') or '').strip().lower()[:32],
                'remaining_fraction': rf_clamped,
                'reset_time': str(raw_b.get('reset_time') or '').strip()[:64],
                'description': str(raw_b.get('description') or '').strip()[:360],
                'disabled': bool(raw_b.get('disabled', False)),
            })
        groups.append({
            'name': g_name,
            'description': g_desc,
            'buckets': buckets,
        })

    if not groups:
        return _unavailable('官方额度响应中无有效模型分组')

    return {
        'available': True,
        'fetched_at': fetched_at,
        'refreshing': False,
        'error': '',
        'groups': groups,
    }


class AgyPersistentSession:
    """Manages one long-lived `agy --input-format stream-json --output-format stream-json` process."""

    def __init__(
        self,
        agy_bin: str,
        model_id: str,
        init_timeout: float = 35.0,
        *,
        cwd: Path = STAGE1_CWD,
        label: str = 'Stage 1',
    ):
        self.agy_bin = agy_bin
        self.model_id = model_id
        self.init_timeout = init_timeout
        self.cwd = cwd
        self.label = label
        self.proc: subprocess.Popen | None = None
        self.conversation_id: str = ''
        self._events: queue.Queue = queue.Queue()
        self._reader: threading.Thread | None = None
        self._stderr_lines: list[str] = []
        self._stderr_thread: threading.Thread | None = None
        self._closed = False
        self.turns_completed = 0

    def is_alive(self) -> bool:
        return (
            not self._closed
            and self.proc is not None
            and self.proc.poll() is None
            and bool(self.conversation_id)
        )

    def start(self) -> str:
        self.close()
        self._closed = False
        self._events = queue.Queue()
        self._stderr_lines = []
        ensure_isolated_repo(self.cwd)
        cmd = [
            self.agy_bin,
            '--input-format', 'stream-json',
            '--output-format', 'stream-json',
            '--disable-slash-commands',
            '--model', self.model_id,
            '-p', '',
        ]
        _log(f'启动常驻 agy {self.label} 会话: model={self.model_id}')
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(self.cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
            bufsize=1,
        )
        self._reader = threading.Thread(target=self._read_stdout_loop, daemon=True)
        self._reader.start()
        self._stderr_thread = threading.Thread(target=self._read_stderr_loop, daemon=True)
        self._stderr_thread.start()

        # Wait until init event arrives or first turn triggers init.
        # Note: agy emits `init` only AFTER the first user message in stream-json mode,
        # OR immediately depending on CLI version. Peek briefly (0.3s) to see if init already fired.
        try:
            kind, payload = self._events.get(timeout=0.3)
            if kind == 'line' and isinstance(payload, dict) and payload.get('event') == 'init':
                self.conversation_id = str(payload.get('conversation_id') or '')
            elif kind == 'eof':
                raise RuntimeError(f'agy 进程启动即退出: {" | ".join(self._stderr_lines[-4:])}')
            else:
                self._events.put((kind, payload))
        except queue.Empty:
            pass
        return self.conversation_id

    def _read_stdout_loop(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                text = line.strip()
                if not text:
                    continue
                try:
                    obj = json.loads(text)
                except json.JSONDecodeError:
                    self._events.put(('raw', text))
                    continue
                self._events.put(('line', obj))
        finally:
            self._events.put(('eof', None))

    def _read_stderr_loop(self) -> None:
        assert self.proc is not None and self.proc.stderr is not None
        for line in self.proc.stderr:
            s = line.strip()
            if s:
                self._stderr_lines.append(s)
                if len(self._stderr_lines) > 30:
                    self._stderr_lines = self._stderr_lines[-30:]

    def send_turn(
        self,
        prompt_text: str,
        *,
        timeout: float = 300.0,
        cancel_event: threading.Event | None = None,
        on_thinking=None,
        on_delta=None,
    ) -> dict:
        if self.proc is None or self.proc.poll() is not None or self.proc.stdin is None:
            self.start()
        assert self.proc is not None and self.proc.stdin is not None

        user_ts = int(time.time() * 1000)
        started = time.monotonic()
        payload = json.dumps(
            {'event': 'user', 'message': {'content': prompt_text}},
            ensure_ascii=False,
        )
        try:
            self.proc.stdin.write(payload + '\n')
            self.proc.stdin.flush()
        except OSError as exc:
            self.close()
            raise RuntimeError(f'写入 agy stdin 失败: {exc}') from exc

        accumulated = ''
        thinking_fired = False
        deadline = started + max(30.0, float(timeout))
        result_obj = None

        while True:
            if cancel_event is not None and cancel_event.is_set():
                self.close()
                raise RuntimeError('__TASK_CANCELLED__')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.close()
                raise TimeoutError(f'agy Stage 1 生成超过 {int(timeout)} 秒，已重置会话')
            try:
                kind, obj = self._events.get(timeout=min(0.4, remaining))
            except queue.Empty:
                if self.proc.poll() is not None:
                    self.close()
                    raise RuntimeError(f'agy 进程异常退出: {" | ".join(self._stderr_lines[-4:])}')
                continue

            if kind == 'eof':
                self.close()
                raise RuntimeError(f'agy 输出流提前中断: {" | ".join(self._stderr_lines[-4:])}')
            if kind != 'line' or not isinstance(obj, dict):
                continue

            ev = obj.get('event')
            if ev == 'init':
                cid = str(obj.get('conversation_id') or '')
                if cid:
                    self.conversation_id = cid
                continue

            if ev == 'step_update':
                su = obj.get('step_update') or {}
                cid = str(su.get('conversation_id') or '')
                if cid and not self.conversation_id:
                    self.conversation_id = cid
                st = str(su.get('step_type') or '')
                delta = su.get('text_delta')
                if st in ('thinking', 'reasoning') and not thinking_fired:
                    thinking_fired = True
                    if on_thinking:
                        on_thinking()
                elif st == 'agent_response':
                    if isinstance(delta, str) and delta:
                        accumulated += delta
                        if on_delta:
                            on_delta(accumulated)
                    elif not thinking_fired and not accumulated:
                        thinking_fired = True
                        if on_thinking:
                            on_thinking()
                continue

            if ev == 'result':
                result_obj = obj.get('result') or {}
                cid = str(result_obj.get('conversation_id') or obj.get('conversation_id') or '')
                if cid:
                    self.conversation_id = cid
                status = str(result_obj.get('status') or '')
                if status != 'SUCCESS':
                    err = str(result_obj.get('error') or f'agy 返回异常状态: {status}')
                    self.close()
                    raise RuntimeError(err)
                break

        final_text = str((result_obj or {}).get('response') or accumulated or '')
        if not final_text.strip():
            final_text = accumulated
        if not final_text.strip():
            raise RuntimeError('agy Stage 1 返回了空正文')

        assistant_ts = max(user_ts + 1, int(time.time() * 1000))
        elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
        self.turns_completed += 1
        if not self.conversation_id and self.proc is not None and self.proc.poll() is None:
            self.conversation_id = f'agy-{int(time.time())}'
        return {
            'text': final_text,
            'conversation_id': self.conversation_id or f'agy-{int(time.time())}',
            'user_ts': user_ts,
            'assistant_ts': assistant_ts,
            'duration_ms': elapsed_ms,
            'usage': (result_obj or {}).get('usage') or {},
        }

    def close(self) -> None:
        self._closed = True
        proc = self.proc
        self.proc = None
        self.conversation_id = ''
        self.turns_completed = 0
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def extract_balanced_json_objects(source: str) -> list[str]:
    results = []
    depth = 0
    start = -1
    in_str = False
    esc = False
    for idx, ch in enumerate(source):
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == '{':
            if depth == 0:
                start = idx
            depth += 1
        elif ch == '}' and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                results.append(source[start:idx + 1])
                start = -1
    return results


def _scan_json_braces(source: str) -> tuple[int, bool, bool]:
    """Return (unclosed_brace_depth, ended_inside_string, ends_with_close_brace)."""
    depth = 0
    in_str = False
    esc = False
    for ch in source:
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
    stripped = source.rstrip()
    return depth, in_str, stripped.endswith('}')


def _one_line_preview(text: str, limit: int = 160) -> str:
    s = str(text or '').replace('\r', '\\r').replace('\n', '\\n')
    return s[:limit]


_STAGE2_REFUSAL_RE = re.compile(
    r'(?:我无法(?:处理|协助|生成|继续|满足|提供|完成)|(?:我|作为\s*AI|本模型)不能(?:生成|协助|提供|处理|继续)|无法继续执行此请求|'
    r'违反了?(?:安全|内容|使用)?(?:准则|政策|规范|规定)|根据(?:安全|内容)(?:准则|政策)|拒绝(?:生成|处理|回答)|'
    r'I\s+(?:cannot|can\'t|am\s+unable\s+to)\s+(?:assist|help|fulfill|generate|process|comply|complete)|'
    r'safety\s+(?:guidelines|policies|policy)|content\s+policy)',
    re.I,
)


def _diagnose_json_failure(raw_text: str, cleaned: str) -> str:
    """Build compact diagnostic summary for malformed/truncated Stage 2 JSON."""
    target = cleaned
    first_brace = cleaned.find('{')
    if first_brace > 0:
        target = cleaned[first_brace:]
    depth, in_str, ends_brace = _scan_json_braces(target)
    err_part = 'unknown_parse_error'
    near_part = ''
    try:
        obj = json.loads(target)
        err_part = f'parsed_non_dict({type(obj).__name__})'
    except json.JSONDecodeError as exc:
        err_part = f'{exc.msg} @L{exc.lineno}:C{exc.colno}(pos={exc.pos})'
        lo = max(0, exc.pos - 48)
        hi = min(len(target), exc.pos + 64)
        near_part = _one_line_preview(target[lo:hi], 140)
    except Exception as exc:
        err_part = str(exc)[:120]

    _looks_like_non_json_refusal = bool(
        _STAGE2_REFUSAL_RE.search(cleaned)
        and (
            first_brace == -1
            or (
                not cleaned.lstrip().startswith('{')
                and not re.search(r'"(?:resolution|checks|operation)"\s*:', cleaned)
            )
        )
    )
    if _looks_like_non_json_refusal:
        likely_kind = 'likely_refusal'
    elif depth > 0 or in_str or not ends_brace:
        likely_kind = 'likely_truncated'
    else:
        likely_kind = 'likely_syntax_error'
    tail_prev = _one_line_preview(cleaned[-140:], 140)
    head_prev = _one_line_preview(cleaned[:120], 120)
    parts = [
        f'判定={likely_kind}',
        f'len={len(cleaned)}(raw={len(raw_text)})',
        f'brace_depth={depth}',
        f'in_str={in_str}',
        f'end_brace={ends_brace}',
        f'json_err={err_part}',
    ]
    if near_part:
        parts.append(f'出错附近={near_part}')
    parts.append(f'尾部={tail_prev}')
    parts.append(f'头部={head_prev}')
    return ' | '.join(parts)


def _dump_stage2_failure(
    *,
    task_key: str,
    attempt: int,
    protocol: str,
    model_id: str,
    thinking_enabled: bool,
    eff_max_tokens: int,
    error_text: str,
    raw_text: str,
    api_meta: dict | None = None,
    user_payload_len: int = 0,
) -> str:
    """Persist failed Stage 2 raw output & metadata for post-mortem inspection."""
    try:
        STAGE2_FAILED_DUMP_DIR.mkdir(parents=True, exist_ok=True)
        ts = time.strftime('%Y%m%d_%H%M%S')
        slug = _SAFE_SLUG_RE.sub('_', str(task_key or 'unknown'))[:24].strip('_') or 'task'
        fname = f'{ts}_{slug}_try{attempt}.json'
        fpath = STAGE2_FAILED_DUMP_DIR / fname
        meta_clean = dict(api_meta or {})
        raw_snap = str(meta_clean.pop('_raw_text_snapshot', '') or '')
        final_raw = str(raw_text or raw_snap or '')
        payload = {
            'time': time.strftime('%Y-%m-%d %H:%M:%S'),
            'task_key': str(task_key or ''),
            'attempt': int(attempt),
            'protocol': str(protocol or ''),
            'model_id': str(model_id or ''),
            'thinking_enabled': bool(thinking_enabled),
            'eff_max_tokens': int(eff_max_tokens or 0),
            'user_payload_len': int(user_payload_len or 0),
            'error': str(error_text or ''),
            'api_meta': meta_clean,
            'raw_len': len(final_raw),
            'raw_text': final_raw,
        }
        fpath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        # Keep only the latest N dumps to bound disk usage
        dumps = sorted(STAGE2_FAILED_DUMP_DIR.glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in dumps[STAGE2_FAILED_DUMP_KEEP:]:
            try:
                stale.unlink()
            except Exception:
                pass
        try:
            return str(fpath.relative_to(ROOT))
        except Exception:
            return str(fpath)
    except Exception:
        return ''


def _format_api_meta_brief(api_meta: dict | None) -> str:
    if not isinstance(api_meta, dict) or not api_meta:
        return ''
    parts: list[str] = []
    fr = api_meta.get('finish_reason')
    if fr is not None and fr != '':
        parts.append(f'finish={fr}')
    if api_meta.get('max_tokens'):
        parts.append(f'max_tok={api_meta["max_tokens"]}')
    usage = api_meta.get('usage')
    if isinstance(usage, dict) and usage:
        u_items: list[str] = []
        for k, short in (
            ('prompt_tokens', 'in'),
            ('completion_tokens', 'out'),
            ('total_tokens', 'tot'),
        ):
            if usage.get(k) is not None:
                u_items.append(f'{short}={usage[k]}')
        comp_det = usage.get('completion_tokens_details')
        if isinstance(comp_det, dict) and comp_det.get('reasoning_tokens') is not None:
            u_items.append(f'reason={comp_det["reasoning_tokens"]}')
        elif usage.get('reasoning_tokens') is not None:
            u_items.append(f'reason={usage["reasoning_tokens"]}')
        if u_items:
            parts.append('usage(' + ','.join(u_items) + ')')
    if api_meta.get('content_len') is not None:
        parts.append(f'content_len={api_meta["content_len"]}')
    if api_meta.get('reasoning_len'):
        parts.append(f'reasoning_len={api_meta["reasoning_len"]}')
    if api_meta.get('elapsed_ms') is not None:
        parts.append(f'ms={api_meta["elapsed_ms"]}')
    return ' '.join(parts)


def normalize_settlement_json(raw_text: str) -> dict:
    """Parse Stage 2 settlement JSON robustly (mirrors Operit bridge main.js)."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError('副模型返回为空')
    cleaned = _THINK_TAG_RE.sub('', raw_text).strip()
    # Handle DeepSeek/OpenAI-compat gateways that omit the opening <think> tag and emit `...reasoning...</think>{json}`
    close_think = re.search(r'</think(?:ing)?>', cleaned, re.I)
    if close_think:
        after = cleaned[close_think.end():].strip()
        if after:
            cleaned = after
    candidates = [cleaned]
    for m in _FENCE_RE.finditer(cleaned):
        body = m.group(1).strip()
        if body:
            candidates.append(body)
    for cand in list(candidates):
        candidates.extend(extract_balanced_json_objects(cand))

    parsed_dicts: list[dict] = []
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                parsed_dicts.append(obj)
        except Exception:
            continue
    # Prefer a dict matching Stage 2 settlement schema (`resolution` / `checks`) over stray small `{}` snippets
    for obj in parsed_dicts:
        if 'resolution' in obj or 'checks' in obj:
            return obj
    if parsed_dicts:
        return parsed_dicts[0]
    diag = _diagnose_json_failure(raw_text, cleaned)
    raise ValueError(f'副模型未返回合法 JSON 对象（{diag}）')


_URL_SECRET_RE = re.compile(r'([?&](?:key|api_key|apikey|token|access_token)=)[^&\s\'"\]]+', re.I)


def _redact_url_secrets(text: str) -> str:
    return _URL_SECRET_RE.sub(r'\1***', str(text or ''))


def _http_json(
    url: str,
    *,
    method: str = 'GET',
    body: dict | None = None,
    headers: dict | None = None,
    timeout: float = 30.0,
) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    req_headers = {
        'Accept': 'application/json',
        'User-Agent': 'OpenAI-Client/1.0 (compatible; agy-story-worker)',
    }
    if data is not None:
        req_headers['Content-Type'] = 'application/json'
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    safe_url = _redact_url_secrets(url)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        err_body = ''
        try:
            err_body = exc.read().decode('utf-8', errors='replace')
        except Exception:
            pass
        detail = err_body[:400]
        try:
            parsed = json.loads(err_body)
            if isinstance(parsed, dict) and parsed.get('error'):
                detail = str(parsed['error'])
        except Exception:
            pass
        raise RuntimeError(f'HTTP {exc.code} {safe_url}: {_redact_url_secrets(detail)}') from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f'网络连接失败 {safe_url}: {_redact_url_secrets(str(exc.reason))}') from exc


_REASONING_MODEL_HINT_RE = re.compile(
    r'(?:deepseek|reasoner|thinking|\br1\b|\bo1\b|\bo3\b|\bo4\b|qwq|gemini-[234])',
    re.I,
)
_TRUNCATION_ERR_HINTS = (
    'max_tokens',
    'max_completion_tokens',
    'max_output_tokens',
    'output token limit',
    'empty_response',
    'finish_reason=length',
    'reasoning effort',
    '截断',
    '思考耗尽',
)


def _is_reasoning_model_id(model_id: str) -> bool:
    return bool(_REASONING_MODEL_HINT_RE.search(str(model_id or '').strip()))


def _is_truncation_error(err_text: str) -> bool:
    low = str(err_text or '').lower()
    return any(tok in low for tok in _TRUNCATION_ERR_HINTS)


_TIMEOUT_OR_STARVATION_HINTS = (
    'timed out',
    'timeout',
    'output token limit',
    '思考耗尽',
    'finish_reason=length',
    'finishreason=max_tokens',
    'stop_reason=max_tokens',
    'max_tokens=',
    'max_tokens',
    'likely_truncated',
    '截断',
)


def refresh_settlement_anchors_post_stage1(settle_spec: dict, fg_text: str) -> dict:
    """Re-select Stage 2 active_anchors & catalog_index locally after Stage 1 prose is ready (zero extra HTTP)."""
    if not isinstance(settle_spec, dict):
        return {'refreshed': False, 'selected_count': 0, 'catalog_count': 0}
    pool = settle_spec.get('anchor_pool')
    user_ctx = settle_spec.get('user_context')
    if not isinstance(pool, list) or not isinstance(user_ctx, dict):
        return {'refreshed': False, 'selected_count': 0, 'catalog_count': 0}
    params = settle_spec.get('anchor_select_params') if isinstance(settle_spec.get('anchor_select_params'), dict) else {}
    max_count = max(1, int(params.get('max_count') or 24))
    pool_ms = {'anchors': pool}
    cast_p = params['present_actors'] if params.get('present_actors') is not None else (params.get('cast') or ())
    body_ctx_p = bool(params.get('body_context'))
    selected = save_store.select_stage2_anchors(
        pool_ms,
        cast=cast_p,
        query=str(params.get('query') or ''),
        text=str(fg_text or ''),
        body_context=body_ctx_p,
        max_count=max_count,
    )
    sel_ids = {str(a.get('id') or '') for a in selected if isinstance(a, dict) and a.get('id')}
    catalog = save_store.build_stage2_anchor_catalog_index(
        pool_ms,
        excluded_ids=sel_ids,
        cast=cast_p,
        body_context=body_ctx_p,
    )
    mem_ctx = user_ctx.setdefault('memory_store_context', {})
    if isinstance(mem_ctx, dict):
        mem_ctx['active_anchors'] = sc._format_anchors_compact_lossless(selected)
        if catalog:
            mem_ctx['anchor_catalog_index'] = catalog
        else:
            mem_ctx.pop('anchor_catalog_index', None)
    if (
        'phone_events_rule' not in user_ctx
        and fg_text
        and re.search(r'手机|来电|微信|短信|消息|查岗|电话|响铃|亮屏', str(fg_text))
    ):
        user_ctx['phone_events_rule'] = sc.STAGE2_PHONE_EVENTS_RULE
    return {'refreshed': True, 'selected_count': len(selected), 'catalog_count': len(catalog)}


def _is_timeout_or_starvation_error(err_text: str) -> bool:
    low = str(err_text or '').lower()
    return any(tok in low for tok in _TIMEOUT_OR_STARVATION_HINTS)


def resolve_settlement_retry_strategy(
    think_mode: str,
    attempt: int,
    last_err: str,
    *,
    base_max_tokens: int,
    model_id: str = '',
    protocol: str = 'openai',
) -> tuple[bool, int, bool]:
    """Decide (effective_thinking, eff_max_tokens, stepped_down) for Stage 2 settlement attempts.

    Prevents 3x identical retries hitting upstream read timeouts or thinking token starvation.
    """
    raw_thinking = (think_mode == 'on') or (think_mode == 'auto' and attempt > 1)
    stepped_down = False
    if attempt > 1 and _is_timeout_or_starvation_error(last_err):
        # Step down thinking on timeout / output-token starvation retries so JSON returns fast and complete
        effective_thinking = False
        stepped_down = bool(raw_thinking or _is_reasoning_model_id(model_id))
    else:
        effective_thinking = raw_thinking

    eff_max_tokens = _resolve_settlement_max_tokens(
        base_max_tokens,
        model_id=model_id,
        enable_thinking=effective_thinking,
        attempt=attempt,
        last_err=last_err,
    )
    if stepped_down:
        eff_max_tokens = max(eff_max_tokens, 12288 if _is_reasoning_model_id(model_id) else 8192)
    return effective_thinking, eff_max_tokens, stepped_down


def _resolve_settlement_max_tokens(
    base_max_tokens: int,
    *,
    model_id: str = '',
    enable_thinking: bool = False,
    attempt: int = 1,
    last_err: str = '',
) -> int:
    """Compute safe output token ceiling for standalone settlement APIs (prevents reasoning models from starving JSON)."""
    base = max(1024, int(base_max_tokens or 4096))
    is_reasoning = bool(enable_thinking or _is_reasoning_model_id(model_id))
    is_refusal_err = 'likely_refusal' in str(last_err or '').lower()
    trunc_or_json_err = bool(
        attempt > 1
        and not is_refusal_err
        and (_is_truncation_error(last_err) or '合法 json' in str(last_err or '').lower())
    )
    if is_reasoning:
        if trunc_or_json_err:
            return max(base, 16384)
        return max(base, 12288)
    if trunc_or_json_err:
        return max(base, 12288 if attempt >= 3 else 8192)
    return base


def call_settlement_api(
    settle_cfg: dict,
    system_prompt: str,
    user_content: str,
    *,
    enable_thinking: bool = False,
    max_tokens_override: int | None = None,
    meta_out: dict | None = None,
) -> str:
    """Call user's standalone secondary API directly (OpenAI-compatible / Gemini / Anthropic)."""
    t0 = time.monotonic()
    protocol = str(settle_cfg.get('protocol') or 'openai').strip().lower()
    base_url = str(settle_cfg.get('base_url') or '').strip().rstrip('/')
    api_key = str(settle_cfg.get('api_key') or '').strip()
    model_id = str(settle_cfg.get('model_id') or '').strip()
    timeout = float(settle_cfg.get('timeout_seconds') or 120)
    temperature = settle_cfg.get('temperature', 0.2)
    max_tokens = int(max_tokens_override or settle_cfg.get('max_tokens') or 4096)
    extra_headers = dict(settle_cfg.get('extra_headers') or {})
    extra_body = dict(settle_cfg.get('extra_body') or {})
    if isinstance(meta_out, dict):
        meta_out.update({
            'protocol': protocol,
            'model_id': model_id,
            'max_tokens': max_tokens,
            'enable_thinking': bool(enable_thinking),
        })

    if not base_url or not model_id:
        raise RuntimeError('请先在 agy_worker_config.json 中填写副模型的 settlement.base_url 和 settlement.model_id')
    if not api_key:
        raise RuntimeError('请先在 agy_worker_config.json 中填写副模型的 settlement.api_key（或设置环境变量 AGY_SETTLEMENT_API_KEY）')

    if protocol == 'openai':
        endpoint = base_url if base_url.endswith('/chat/completions') else f'{base_url}/chat/completions'
        headers = {'Authorization': f'Bearer {api_key}', **extra_headers}
        payload: dict = {
            'model': model_id,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_content},
            ],
            'temperature': temperature,
            'max_tokens': max_tokens,
            'stream': False,
        }
        # Only pass reasoning/thinking hints when explicitly requested via extra_body or compatible flags.
        if extra_body:
            if not enable_thinking:
                # Strip thinking-forcing overrides during timeout/starvation fallback retries
                clean_extra = {
                    k: v for k, v in extra_body.items()
                    if k not in ('thinking', 'enable_thinking', 'reasoning_effort', 'reasoning')
                }
                payload.update(clean_extra)
            else:
                payload.update(extra_body)
        if not enable_thinking and _is_reasoning_model_id(model_id):
            # Hint OpenAI-compatible gateways that support minimal reasoning effort without breaking unknown gateways
            payload.setdefault('reasoning_effort', 'low')
        res = _http_json(endpoint, method='POST', body=payload, headers=headers, timeout=timeout)
        choices = res.get('choices') or []
        if not choices:
            raise RuntimeError(f'副模型 OpenAI 响应缺少 choices: {str(res)[:240]}')
        choice0 = choices[0] if isinstance(choices[0], dict) else {}
        finish_reason = str(choice0.get('finish_reason') or '').strip().lower()
        msg = choice0.get('message') or {}
        content = msg.get('content')
        if isinstance(content, list):
            text = ''.join(
                str(part.get('text') or '')
                for part in content
                if isinstance(part, dict) and part.get('type') in ('text', 'output_text', None)
            )
        else:
            text = str(content or '')
        rc = str(msg.get('reasoning_content') or msg.get('reasoning') or '').strip()
        if isinstance(meta_out, dict):
            meta_out.update({
                'response_id': str(res.get('id') or ''),
                'finish_reason': finish_reason or 'unknown',
                'usage': res.get('usage') if isinstance(res.get('usage'), dict) else {},
                'content_len': len(text),
                'reasoning_len': len(rc),
                'elapsed_ms': max(0, int((time.monotonic() - t0) * 1000)),
                '_raw_text_snapshot': text,
            })
            if rc:
                meta_out['reasoning_head'] = rc[:240]
                meta_out['reasoning_tail'] = rc[-240:] if len(rc) > 240 else ''
        if not text.strip():
            if rc:
                raise RuntimeError(f'副模型思考耗尽输出配额(max_tokens={max_tokens}, finish_reason={finish_reason or "unknown"})，正文为空')
        if finish_reason == 'length':
            _log(f'警告：副模型 OpenAI 输出触及 max_tokens={max_tokens} 截断上限（finish_reason=length）')
            try:
                normalize_settlement_json(text)
            except Exception as trunc_exc:
                raise RuntimeError(f'副模型输出因 max_tokens={max_tokens} 截断导致 JSON 不完整: {trunc_exc}') from trunc_exc
        return text

    if protocol == 'gemini':
        # Accepts e.g. https://generativelanguage.googleapis.com/v1beta or custom proxy root
        if ':generateContent' in base_url:
            endpoint = base_url
        else:
            root_url = base_url if '/v1' in base_url else f'{base_url}/v1beta'
            endpoint = f'{root_url}/models/{urllib.parse.quote(model_id, safe="")}:generateContent'
        gen_cfg: dict = {
            'temperature': temperature,
            'maxOutputTokens': max_tokens,
            'responseMimeType': 'application/json',
        }
        if not enable_thinking:
            gen_cfg['thinkingConfig'] = {'thinkingBudget': 0}
        payload = {
            'systemInstruction': {'parts': [{'text': system_prompt}]},
            'contents': [{'role': 'user', 'parts': [{'text': user_content}]}],
            'generationConfig': gen_cfg,
        }
        if extra_body:
            if not enable_thinking:
                clean_extra = {}
                for k, v in extra_body.items():
                    if k in ('thinking', 'enable_thinking', 'reasoning_effort', 'reasoning', 'thinkingConfig', 'thinking_config'):
                        continue
                    if k == 'generationConfig' and isinstance(v, dict):
                        v = {gk: gv for gk, gv in v.items() if gk not in ('thinkingConfig', 'thinking_config')}
                    clean_extra[k] = v
                payload = _deep_merge(payload, clean_extra)
            else:
                payload = _deep_merge(payload, extra_body)
        headers = {'x-goog-api-key': api_key, **extra_headers}
        res = _http_json(endpoint, method='POST', body=payload, headers=headers, timeout=timeout)
        cands = res.get('candidates') or []
        if not cands:
            raise RuntimeError(f'副模型 Gemini 响应缺少 candidates: {str(res)[:240]}')
        cand0 = cands[0] if isinstance(cands[0], dict) else {}
        finish_reason = str(cand0.get('finishReason') or 'unknown')
        parts = ((cand0.get('content') or {}).get('parts')) or []
        text = ''.join(
            str(p.get('text') or '')
            for p in parts
            if isinstance(p, dict) and not p.get('thought')
        )
        thought_len = sum(len(str(p.get('text') or '')) for p in parts if isinstance(p, dict) and p.get('thought'))
        if isinstance(meta_out, dict):
            meta_out.update({
                'finish_reason': finish_reason,
                'usage': res.get('usageMetadata') if isinstance(res.get('usageMetadata'), dict) else {},
                'content_len': len(text),
                'reasoning_len': thought_len,
                'elapsed_ms': max(0, int((time.monotonic() - t0) * 1000)),
            })
        if not text.strip() and thought_len > 0:
            raise RuntimeError(f'副模型 Gemini 思考耗尽输出配额(max_tokens={max_tokens}, finishReason={finish_reason})，正文为空')
        if finish_reason.upper() == 'MAX_TOKENS':
            _log(f'警告：副模型 Gemini 输出触及 max_tokens={max_tokens} 截断上限（finishReason=MAX_TOKENS）')
            try:
                normalize_settlement_json(text)
            except Exception as trunc_exc:
                raise RuntimeError(
                    f'副模型 Gemini 输出因 max_tokens={max_tokens} 截断(finishReason=MAX_TOKENS)导致 JSON 不完整: {trunc_exc}'
                ) from trunc_exc
        return text

    if protocol == 'anthropic':
        endpoint = base_url if base_url.endswith('/messages') else f'{base_url}/v1/messages'
        headers = {
            'x-api-key': api_key,
            'anthropic-version': '2023-06-01',
            **extra_headers,
        }
        payload = {
            'model': model_id,
            'system': system_prompt,
            'max_tokens': max_tokens,
            'temperature': temperature,
            'messages': [{'role': 'user', 'content': user_content}],
        }
        if extra_body:
            if not enable_thinking:
                clean_extra = {
                    k: v for k, v in extra_body.items()
                    if k not in ('thinking', 'enable_thinking', 'reasoning_effort', 'reasoning', 'budget_tokens')
                }
                payload.update(clean_extra)
            else:
                payload.update(extra_body)
        res = _http_json(endpoint, method='POST', body=payload, headers=headers, timeout=timeout)
        stop_reason = str(res.get('stop_reason') or 'unknown')
        blocks = res.get('content') or []
        text = ''.join(
            str(b.get('text') or '')
            for b in blocks
            if isinstance(b, dict) and b.get('type') == 'text'
        )
        thought_len = sum(
            len(str(b.get('thinking') or b.get('text') or ''))
            for b in blocks
            if isinstance(b, dict) and b.get('type') == 'thinking'
        )
        if isinstance(meta_out, dict):
            meta_out.update({
                'finish_reason': stop_reason,
                'usage': res.get('usage') if isinstance(res.get('usage'), dict) else {},
                'content_len': len(text),
                'reasoning_len': thought_len,
                'elapsed_ms': max(0, int((time.monotonic() - t0) * 1000)),
            })
        if not text.strip() and thought_len > 0:
            raise RuntimeError(f'副模型 Anthropic 思考耗尽输出配额(max_tokens={max_tokens}, stop_reason={stop_reason})，正文为空')
        if stop_reason.lower() == 'max_tokens':
            _log(f'警告：副模型 Anthropic 输出触及 max_tokens={max_tokens} 截断上限（stop_reason=max_tokens）')
            try:
                normalize_settlement_json(text)
            except Exception as trunc_exc:
                raise RuntimeError(
                    f'副模型 Anthropic 输出因 max_tokens={max_tokens} 截断(stop_reason=max_tokens)导致 JSON 不完整: {trunc_exc}'
                ) from trunc_exc
        return text

    raise RuntimeError(f'不支持的副模型协议: {protocol}（支持 antigravity / openai / gemini / anthropic）')


def call_settlement_via_agy_oneshot(
    agy_bin: str,
    model_id: str,
    system_prompt: str,
    user_content: str,
    *,
    timeout: float = 60.0,
) -> str:
    """Run a single isolated Antigravity CLI settlement call (used by connectivity check / self-test)."""
    probe_cwd = ROOT / '.round-runtime' / 'agy-stage2-probe'
    overflow, _stats = prepare_stage2_rules(system_prompt, cwd=probe_cwd)
    prompt = f'{overflow}\n\n{user_content}' if overflow else user_content
    sess = AgyPersistentSession(agy_bin, model_id, cwd=probe_cwd, label='Stage 2 Test')
    try:
        sess.start()
        res = sess.send_turn(prompt, timeout=timeout)
        return str(res.get('text') or '')
    finally:
        sess.close()


def call_fusion_via_agy_oneshot(
    agy_bin: str,
    model_id: str,
    system_prompt: str,
    user_content: str,
    *,
    timeout: float = 90.0,
    kind: str = 'item_fusion',
) -> str:
    """Run a single isolated Antigravity CLI aux synthesis call (fusion / custom shop forge) without touching Stage 1/2 sessions."""
    is_shop_forge = str(kind or '').strip() in ('shop_custom', 'shop_wardrobe')
    lock_txt = SHOP_FORGE_RUNTIME_LOCK_TEXT if is_shop_forge else FUSION_RUNTIME_LOCK_TEXT
    sess_label = 'Shop Forge' if is_shop_forge else 'Item Fusion'
    with _FUSION_AGY_LOCK:
        overflow, _stats = prepare_stage2_rules(
            system_prompt,
            cwd=FUSION_CWD,
            lock_text=lock_txt,
        )
        prompt = f'{overflow}\n\n{user_content}' if overflow else user_content
        sess = AgyPersistentSession(agy_bin, model_id, cwd=FUSION_CWD, label=sess_label)
        try:
            sess.start()
            res = sess.send_turn(prompt, timeout=timeout)
            return str(res.get('text') or '')
        finally:
            sess.close()


def call_micro_via_agy_oneshot(
    agy_bin: str,
    model_id: str,
    system_prompt: str,
    user_content: str,
    *,
    timeout: float = 32.0,
    kind: str = 'phone_reply',
) -> str:
    """Run an isolated Antigravity CLI fast-lane call (phone_reply / micro_beat) with its own JSON lock and lock mutex."""
    is_phone = str(kind or '').strip() == 'phone_reply'
    lock_txt = PHONE_REPLY_RUNTIME_LOCK_TEXT if is_phone else MICRO_BEAT_RUNTIME_LOCK_TEXT
    sess_label = 'Phone Reply' if is_phone else 'Micro Beat'
    with _MICRO_AGY_LOCK:
        overflow, _stats = prepare_stage2_rules(
            system_prompt,
            cwd=MICRO_CWD,
            lock_text=lock_txt,
        )
        prompt = f'{overflow}\n\n{user_content}' if overflow else user_content
        sess = AgyPersistentSession(agy_bin, model_id, cwd=MICRO_CWD, label=sess_label)
        try:
            sess.start()
            res = sess.send_turn(prompt, timeout=timeout)
            return str(res.get('text') or '')
        finally:
            sess.close()


def call_voice_director_via_agy_oneshot(
    agy_bin: str,
    model_id: str,
    system_prompt: str,
    user_content: str,
    *,
    timeout: float = 25.0,
) -> str:
    """Run an isolated lightweight Antigravity CLI pass for Voice Director (opt-in only)."""
    with _VOICE_DIRECTOR_AGY_LOCK:
        overflow, _stats = prepare_stage2_rules(
            system_prompt,
            cwd=VOICE_DIRECTOR_CWD,
            lock_text=VOICE_DIRECTOR_RUNTIME_LOCK_TEXT,
        )
        prompt = f'{overflow}\n\n{user_content}' if overflow else user_content
        sess = AgyPersistentSession(agy_bin, model_id, cwd=VOICE_DIRECTOR_CWD, label='Voice Director')
        try:
            sess.start()
            res = sess.send_turn(prompt, timeout=timeout)
            return str(res.get('text') or '')
        finally:
            sess.close()


def resolve_micro_beat_channel(cfg: dict) -> dict:
    """Resolve effective inference channel for System 1 micro-beat & Diegetic Phone replies.

    Supports both local Antigravity CLI and external HTTP APIs (OpenAI / Gemini / Anthropic).
    """
    mb_cfg = dict((cfg or {}).get('micro_beat') or {})
    st_cfg = dict((cfg or {}).get('settlement') or {})
    raw_prov = str(mb_cfg.get('provider') or 'follow_settlement').strip().lower()
    if raw_prov == 'custom':
        raw_prov = 'custom_api'
    if raw_prov not in ('follow_settlement', 'custom_api', 'antigravity'):
        raw_prov = 'follow_settlement'
    timeout_sec = max(8.0, min(60.0, float(mb_cfg.get('timeout_seconds') or 24)))
    max_tokens = max(180, min(600, int(mb_cfg.get('max_tokens') or 360)))
    temperature = max(0.0, min(1.0, float(mb_cfg.get('temperature') if mb_cfg.get('temperature') is not None else 0.65)))

    if raw_prov == 'antigravity':
        mid = str(mb_cfg.get('agy_model_id') or 'gemini-4-carbon-low').strip() or 'gemini-4-carbon-low'
        return {
            'ready': True,
            'provider': 'antigravity',
            'kind': 'antigravity',
            'protocol': 'antigravity',
            'model_id': mid,
            'timeout_seconds': max(timeout_sec, 28.0),
            'max_tokens': max_tokens,
            'temperature': temperature,
            'reason': '',
        }

    if raw_prov == 'custom_api':
        proto = str(mb_cfg.get('protocol') or 'openai').strip().lower()
        if proto not in ('openai', 'gemini', 'anthropic'):
            proto = 'openai'
        api_key = str(mb_cfg.get('api_key') or '').strip()
        model_id = str(mb_cfg.get('model_id') or '').strip()
        base_url = str(mb_cfg.get('base_url') or 'https://api.openai.com/v1').strip()
        if not api_key or not model_id:
            return {
                'ready': False,
                'provider': 'custom_api',
                'kind': 'api',
                'protocol': proto,
                'model_id': model_id,
                'reason': '快探/手机独立 API 未填写密钥或模型 ID',
            }
        return {
            'ready': True,
            'provider': 'custom_api',
            'kind': 'api',
            'protocol': proto,
            'model_id': model_id,
            'timeout_seconds': timeout_sec,
            'max_tokens': max_tokens,
            'temperature': temperature,
            'api_cfg': {
                'protocol': proto,
                'base_url': base_url,
                'api_key': api_key,
                'model_id': model_id,
                'temperature': temperature,
                'timeout_seconds': int(timeout_sec),
                'max_tokens': max_tokens,
                'extra_headers': dict(st_cfg.get('extra_headers') or {}),
                'extra_body': dict(st_cfg.get('extra_body') or {}),
            },
            'reason': '',
        }

    # Default: follow_settlement (works seamlessly for BOTH Antigravity CLI and external HTTP API!)
    s_proto = str(st_cfg.get('protocol') or 'openai').strip().lower()
    if s_proto == 'antigravity':
        mid = str(st_cfg.get('agy_model_id') or 'gemini-4-carbon-low').strip() or 'gemini-4-carbon-low'
        return {
            'ready': True,
            'provider': 'follow_settlement',
            'kind': 'antigravity',
            'protocol': 'antigravity',
            'model_id': mid,
            'timeout_seconds': max(timeout_sec, 28.0),
            'max_tokens': max_tokens,
            'temperature': temperature,
            'reason': '',
        }
    s_key = str(st_cfg.get('api_key') or '').strip()
    s_mid = str(st_cfg.get('model_id') or '').strip()
    s_url = str(st_cfg.get('base_url') or 'https://api.openai.com/v1').strip()
    if s_proto not in ('openai', 'gemini', 'anthropic') or not s_key or not s_mid:
        return {
            'ready': False,
            'provider': 'follow_settlement',
            'kind': 'none',
            'protocol': s_proto,
            'model_id': s_mid,
            'reason': '副模型尚未填写外部 API 密钥/模型 ID（可点此切为反重力或补全 API）',
        }
    return {
        'ready': True,
        'provider': 'follow_settlement',
        'kind': 'api',
        'protocol': s_proto,
        'model_id': s_mid,
        'timeout_seconds': timeout_sec,
        'max_tokens': max_tokens,
        'temperature': temperature,
        'api_cfg': {
            'protocol': s_proto,
            'base_url': s_url,
            'api_key': s_key,
            'model_id': s_mid,
            'temperature': temperature,
            'timeout_seconds': int(timeout_sec),
            'max_tokens': max_tokens,
            'extra_headers': dict(st_cfg.get('extra_headers') or {}),
            'extra_body': dict(st_cfg.get('extra_body') or {}),
        },
        'reason': '',
    }


def resolve_voice_director_channel(cfg: dict) -> dict:
    """Resolve effective inference channel for Stage 1.5 Voice Director without silently burning Antigravity quota."""
    vd_cfg = dict((cfg or {}).get('voice_director') or {})
    st_cfg = dict((cfg or {}).get('settlement') or {})
    mode = vd.normalize_mode(vd_cfg.get('mode'), default='off')
    provider = vd.normalize_provider(vd_cfg.get('provider'), default='follow_settlement')
    timeout_sec = max(5.0, min(60.0, float(vd_cfg.get('timeout_seconds') or 12)))
    max_tokens = max(400, min(4096, int(vd_cfg.get('max_tokens') or 1400)))
    temperature = max(0.0, min(1.0, float(vd_cfg.get('temperature') if vd_cfg.get('temperature') is not None else 0.45)))

    if provider == 'antigravity':
        return {
            'ready': True,
            'mode': mode,
            'provider': 'antigravity',
            'kind': 'antigravity',
            'model_id': str(vd_cfg.get('agy_model_id') or 'gemini-4-carbon-low').strip() or 'gemini-4-carbon-low',
            'timeout_seconds': max(timeout_sec, 18.0),
            'max_tokens': max_tokens,
            'temperature': temperature,
            'reason': '',
        }

    if provider == 'custom_api':
        proto = str(vd_cfg.get('protocol') or 'openai').strip().lower()
        if proto not in ('openai', 'gemini', 'anthropic'):
            proto = 'openai'
        api_key = str(vd_cfg.get('api_key') or '').strip()
        model_id = str(vd_cfg.get('model_id') or '').strip()
        base_url = str(vd_cfg.get('base_url') or 'https://api.openai.com/v1').strip()
        if not api_key or not model_id:
            return {
                'ready': False,
                'mode': mode,
                'provider': 'custom_api',
                'kind': 'api',
                'model_id': model_id,
                'reason': '语音导演独立 API 未配置密钥或模型名',
            }
        return {
            'ready': True,
            'mode': mode,
            'provider': 'custom_api',
            'kind': 'api',
            'model_id': model_id,
            'api_cfg': {
                'protocol': proto,
                'base_url': base_url,
                'api_key': api_key,
                'model_id': model_id,
                'temperature': temperature,
                'max_tokens': max_tokens,
                'timeout_seconds': timeout_sec,
                'extra_headers': {},
                'extra_body': {},
            },
            'timeout_seconds': timeout_sec,
            'max_tokens': max_tokens,
            'temperature': temperature,
            'reason': '',
        }

    # Default: follow_settlement — reuse external secondary API with thinking=off; NEVER silently burn Antigravity quota
    st_proto = str(st_cfg.get('protocol') or 'openai').strip().lower()
    if st_proto == 'antigravity':
        return {
            'ready': False,
            'mode': mode,
            'provider': 'follow_settlement',
            'kind': 'none',
            'model_id': '',
            'reason': '副模型当前走 Antigravity，为保护反重力额度默认跳过语音导演（如需消耗反重力请手动切换语音导演通道）',
        }
    api_key = str(st_cfg.get('api_key') or '').strip()
    model_id = str(st_cfg.get('model_id') or '').strip()
    if not api_key or not model_id:
        return {
            'ready': False,
            'mode': mode,
            'provider': 'follow_settlement',
            'kind': 'none',
            'model_id': model_id,
            'reason': '未配置外部副模型 API 密钥或模型名，已自动走底座直出',
        }
    return {
        'ready': True,
        'mode': mode,
        'provider': 'follow_settlement',
        'kind': 'api',
        'model_id': model_id,
        'api_cfg': {
            'protocol': st_proto,
            'base_url': str(st_cfg.get('base_url') or 'https://api.openai.com/v1').strip(),
            'api_key': api_key,
            'model_id': model_id,
            'temperature': temperature,
            'max_tokens': max_tokens,
            'timeout_seconds': timeout_sec,
            'extra_headers': dict(st_cfg.get('extra_headers') or {}),
            'extra_body': dict(st_cfg.get('extra_body') or {}),
        },
        'timeout_seconds': timeout_sec,
        'max_tokens': max_tokens,
        'temperature': temperature,
        'reason': '',
    }


def run_voice_director_pass(
    cfg: dict,
    messages: list[dict],
    *,
    tier: str,
    tts_model: str,
    intimate_level: int = 0,
    recent_tags: list[str] | tuple[str, ...] = (),
    target_indices: list[int] | None = None,
    agy_bin: str = 'agy',
    force: bool = False,
    custom_rules: dict | None = None,
    desire_tiers: dict | None = None,
    depravity_tiers: dict | None = None,
    shame_tiers: dict | None = None,
    orgasm_tiers: dict | None = None,
    wetness_tiers: dict | None = None,
    creampie_tiers: dict | None = None,
    body_dev_tiers: dict | None = None,
    stamina_tiers: dict | None = None,
    control_tiers: dict | None = None,
    vigilance_tiers: dict | None = None,
    item_tiers: dict | None = None,
    cycle_tiers: dict | None = None,
    hidden_tiers: dict | None = None,
) -> dict:
    """Execute one Stage 1.5 Voice Director pass and validate output against zero-tamper & UTF-8 byte locks."""
    channel = resolve_voice_director_channel(cfg)
    if not channel.get('ready'):
        return {
            'ok': False,
            'status': 'skipped_unconfigured',
            'reason': str(channel.get('reason') or '语音导演通道未就绪'),
            'duration_ms': 0,
            'accepted': {},
            'rejected': {},
            'patched_messages': messages,
        }
    if not force and channel.get('mode') == 'off':
        return {
            'ok': False,
            'status': 'skipped_off',
            'reason': '语音导演开关已关闭',
            'duration_ms': 0,
            'accepted': {},
            'rejected': {},
            'patched_messages': messages,
        }

    t0 = time.monotonic()
    sys_prompt, user_json = vd.build_voice_director_prompt(
        messages,
        tier=tier,
        tts_model=tts_model,
        intimate_level=intimate_level,
        target_indices=target_indices,
        recent_tags=recent_tags,
        custom_rules=custom_rules,
        desire_tiers=desire_tiers,
        depravity_tiers=depravity_tiers,
        shame_tiers=shame_tiers,
        orgasm_tiers=orgasm_tiers,
        wetness_tiers=wetness_tiers,
        creampie_tiers=creampie_tiers,
        body_dev_tiers=body_dev_tiers,
        stamina_tiers=stamina_tiers,
        control_tiers=control_tiers,
        vigilance_tiers=vigilance_tiers,
        item_tiers=item_tiers,
        cycle_tiers=cycle_tiers,
        hidden_tiers=hidden_tiers,
    )
    try:
        if channel['kind'] == 'antigravity':
            raw = call_voice_director_via_agy_oneshot(
                agy_bin,
                channel['model_id'],
                sys_prompt,
                user_json,
                timeout=float(channel.get('timeout_seconds') or 25.0),
            )
        else:
            raw = call_settlement_api(
                channel['api_cfg'],
                sys_prompt,
                user_json,
                enable_thinking=False,
                max_tokens_override=int(channel.get('max_tokens') or 1400),
            )
        checked = vd.validate_and_apply_voice_scripts(
            messages,
            raw,
            tier=tier,
            tts_model=tts_model,
            target_indices=target_indices,
        )
        elapsed_ms = max(0, int((time.monotonic() - t0) * 1000))
        ok = bool(checked['accepted'])
        return {
            'ok': ok,
            'status': 'polished' if ok else 'rejected_all',
            'reason': '' if ok else str(checked.get('rejected') or '无通过校验的对白'),
            'duration_ms': elapsed_ms,
            'tier': checked['tier'],
            'tts_model': tts_model,
            'model_id': channel.get('model_id') or '',
            'provider': channel.get('provider') or '',
            'accepted': checked['accepted'],
            'rejected': checked['rejected'],
            'patched_messages': checked['patched_messages'],
            'stats': checked['stats'],
        }
    except Exception as exc:
        elapsed_ms = max(0, int((time.monotonic() - t0) * 1000))
        return {
            'ok': False,
            'status': 'error',
            'reason': str(exc)[:300],
            'duration_ms': elapsed_ms,
            'tier': vd.normalize_tier(tier, default='free'),
            'tts_model': tts_model,
            'model_id': channel.get('model_id') or '',
            'provider': channel.get('provider') or '',
            'accepted': {},
            'rejected': {},
            'patched_messages': messages,
        }


def build_tail_hook(messages: list[dict]) -> str:
    """Build cross-window continuity tail hook (surface beats only; never leaks [T:] thoughts or subtext)."""
    if not messages:
        return ''
    surface_msgs = [
        item for item in messages
        if isinstance(item, dict) and item.get('kind') != 'thought' and str(item.get('text') or '').strip()
    ]
    lines = []
    for item in surface_msgs[-4:]:
        kind = item.get('kind')
        speaker = str(item.get('speaker') or '').strip()
        text = sc.strip_dialogue_subtext(str(item.get('text') or '').strip())
        if not text:
            continue
        if kind == 'dialogue':
            lines.append(f'[D:{speaker}]{text}')
        elif kind == 'action':
            lines.append(f'[A:{speaker}]{text}')
        else:
            lines.append(f'[N]{text}')
    return '\n'.join(lines)[-800:]


def extract_decision_tail(raw_fg: str) -> str:
    """Extract decision tail text for Stage 2 settlement (mirrors main.js)."""
    if not isinstance(raw_fg, str) or not raw_fg.strip():
        return ''
    _body, dec_text, in_dec = sc._split_decision_text(raw_fg.strip())
    if in_dec and dec_text.strip():
        return f'---DECISION---\n{dec_text.strip()}'
    m = _INLINE_DECISION_RE.search(raw_fg)
    if m:
        return raw_fg[m.start():].strip()
    lines = raw_fg.splitlines()
    split_idx = sc._detect_unmarked_decision_tail(lines)
    if split_idx is not None:
        return '\n'.join(lines[split_idx:]).strip()
    return ''


class AgyStoryWorker:
    """Main Termux worker connecting story_service.py, Antigravity CLI, and secondary API."""

    def __init__(self, config_path: Path):
        self.config_path = config_path
        self.cfg = load_config(config_path)
        self._cfg_stat = self._read_cfg_stat()
        self.agy_bin = resolve_agy_bin(self.cfg['primary'].get('agy_bin', 'agy'))
        self.plugin_version = read_expected_plugin_version()
        self.available_models = fetch_agy_models(self.agy_bin)
        self.token: str = ''
        self.stop_event = threading.Event()
        self.paused = False
        self.busy = False
        self.last_error = ''
        self.service_epoch = ''
        self.worker_seq = 0
        self._control_lock = threading.RLock()
        self._quota_lock = threading.Lock()
        self._quota_cache: dict = {
            'available': False,
            'fetched_at': 0.0,
            'refreshing': False,
            'error': '',
            'groups': [],
        }
        self._quota_refreshing = False
        self._quota_last_attempt_at = 0.0
        self.session: AgyPersistentSession | None = None
        self.stage2_session: AgyPersistentSession | None = None
        self.stage2_meta: dict = {
            'model_id': '',
            'sys_sha': '',
            'turns': 0,
        }
        self.live_meta: dict = {
            'identity': '',
            'zone0_sha': '',
            'zone1_sha': '',
            'turn_count': 0,
            'generation': 0,
            'reset_reason': '',
            'last_committed_seq': 0,
            'last_tail_hook': '',
            'last_tail_hook_witnesses': None,
            'zone1_flags': None,
            'injected_refs': [],
            'injected_guides': [],
            'memory_fps': [],
            'state_hashes': {},
            'private_witness_set': None,
            'dirty': True,
        }

    def _model_descriptor(self) -> dict:
        mid = str(self.cfg['primary'].get('model_id') or 'gemini-4-neon-high').strip()
        fn = 'CHAT'
        prov = 'antigravity'
        key = json.dumps([fn, prov, mid], ensure_ascii=False, separators=(',', ':'))
        return {
            'key': key,
            'function_type': fn,
            'provider_id': prov,
            'provider_name': 'Antigravity CLI',
            'model_id': mid,
            'pricing_configured': True,
        }

    def _settlement_descriptor(self) -> dict | None:
        scfg = self.cfg.get('settlement') or {}
        proto = str(scfg.get('protocol') or 'openai').strip().lower()
        if proto == 'antigravity':
            mid = str(scfg.get('agy_model_id') or 'gemini-4-carbon-low').strip()
            fn = 'SUMMARY'
            prov = 'antigravity'
            pname = 'Antigravity CLI'
            key = json.dumps([fn, prov, mid], ensure_ascii=False, separators=(',', ':'))
            return {
                'key': key,
                'function_type': fn,
                'provider_id': prov,
                'provider_name': pname,
                'model_id': mid,
                'pricing_configured': True,
            }
        mid = str(scfg.get('model_id') or '').strip()
        if not mid:
            return None
        fn = 'SUMMARY'
        prov = f'direct_{proto}'
        pname = str(scfg.get('provider_name') or '副模型 API').strip() or '副模型 API'
        key = json.dumps([fn, prov, mid], ensure_ascii=False, separators=(',', ':'))
        return {
            'key': key,
            'function_type': fn,
            'provider_id': prov,
            'provider_name': pname,
            'model_id': mid,
            'pricing_configured': True,
        }

    def _close_stage2_session(self, reason: str = '') -> None:
        if self.stage2_session is not None:
            self.stage2_session.close()
            self.stage2_session = None
        self.stage2_meta = {'model_id': '', 'sys_sha': '', 'save_epoch': '', 'turns': 0}
        if reason:
            _log(f'已重置 Stage 2 agy 会话：{reason}')

    def _call_stage2_via_agy(
        self,
        model_id: str,
        system_prompt: str,
        user_content: str,
        *,
        save_epoch: str = '',
        timeout: float = 120.0,
        cancel_event: threading.Event | None = None,
    ) -> str:
        # Stateless single-turn Stage 2 call: prevents cross-turn settlement history leakage/contamination.
        sys_sha = hashlib.sha256(system_prompt.encode('utf-8')).hexdigest()
        epoch_str = str(save_epoch or '')
        self._close_stage2_session()
        overflow, stats = prepare_stage2_rules(
            system_prompt,
            cwd=STAGE2_CWD,
            chunk_bytes=int(self.cfg['primary'].get('rule_chunk_bytes') or 20000),
            rules_token_budget=int(self.cfg['primary'].get('rules_token_budget') or 18500),
        )
        _log(
            f'已装配 Stage 2 agy 规则(单轮无状态): model={model_id}, '
            f'files={stats["rule_files"]}, est_tokens={stats["rules_est_tokens"]}'
        )
        self.stage2_session = AgyPersistentSession(
            agy_bin=self.agy_bin,
            model_id=model_id,
            init_timeout=float(self.cfg['primary'].get('init_timeout_seconds') or 35),
            cwd=STAGE2_CWD,
            label='Stage 2',
        )
        try:
            self.stage2_session.start()
            self.stage2_meta = {'model_id': model_id, 'sys_sha': sys_sha, 'save_epoch': epoch_str, 'turns': 0}
            prompt = f'{overflow}\n\n{user_content}' if overflow else user_content
            res = self.stage2_session.send_turn(
                prompt,
                timeout=timeout,
                cancel_event=cancel_event,
            )
            self.stage2_meta['turns'] = 1
            u = res.get('usage') or {}
            _log(
                f'Stage 2 (agy/{model_id}) 完成 ({res["duration_ms"]}ms, '
                f'in={u.get("input_tokens", 0)}, cache={u.get("cache_read_tokens", 0)}, out={u.get("output_tokens", 0)})'
            )
            return str(res.get('text') or '')
        finally:
            self._close_stage2_session()

    def _url(self, path: str) -> str:
        return f"{self.cfg['server_url']}{path}"

    def _refresh_token(self) -> str:
        info = _http_json(self._url('/api/story/bridge-info'), method='GET', timeout=10)
        tok = str(info.get('token') or '').strip()
        if not tok:
            raise RuntimeError('无法从 /api/story/bridge-info 获取桥接令牌')
        self.token = tok
        return tok

    def _worker_http(self, path: str, *, method: str = 'POST', body: dict | None = None, timeout: float = 30.0) -> dict:
        if not self.token:
            self._refresh_token()
        headers = {'X-Story-Bridge': self.token}
        try:
            return _http_json(self._url(path), method=method, body=body, headers=headers, timeout=timeout)
        except RuntimeError as exc:
            if 'HTTP 403' in str(exc):
                self._refresh_token()
                headers = {'X-Story-Bridge': self.token}
                return _http_json(self._url(path), method=method, body=body, headers=headers, timeout=timeout)
            raise

    def _reset_session(self, reason: str, *, keep_tail_hook: bool = False, clear_seq: bool = False) -> None:
        if self.session is not None:
            self.session.close()
            self.session = None
        self.live_meta['zone0_sha'] = ''
        self.live_meta['zone1_sha'] = ''
        self.live_meta['turn_count'] = 0
        self.live_meta['generation'] = int(self.live_meta.get('generation') or 0) + 1
        self.live_meta['reset_reason'] = reason[:180]
        self.live_meta['zone1_flags'] = None
        self.live_meta['injected_refs'] = []
        self.live_meta['injected_guides'] = []
        self.live_meta['memory_fps'] = []
        self.live_meta['state_hashes'] = {}
        self.live_meta['private_witness_set'] = None
        if not keep_tail_hook:
            self.live_meta['last_tail_hook'] = ''
            self.live_meta['last_tail_hook_witnesses'] = None
        if clear_seq:
            self.live_meta['last_committed_seq'] = 0
        self.live_meta['dirty'] = True
        self._close_stage2_session(f'随 Stage 1 会话重置（{reason}）')
        _log(f'已重置 Stage 1 会话：{reason}')

    def _get_quota_snapshot(self) -> dict:
        with self._quota_lock:
            snap = dict(self._quota_cache)
            snap['refreshing'] = bool(self._quota_refreshing)
            snap['groups'] = [
                {
                    **g,
                    'buckets': [dict(b) for b in (g.get('buckets') or [])],
                }
                for g in (snap.get('groups') or [])
                if isinstance(g, dict)
            ]
            return snap

    def trigger_quota_refresh(
        self,
        force: bool = False,
        reason: str = '',
        min_cooldown: float | None = None,
        refresh_models: bool | None = None,
    ) -> tuple[bool, str]:
        """Trigger a non-blocking daemon refresh of official `agy usage --json` (and optionally `agy models`) with cooldown protection."""
        cooldown = (
            float(min_cooldown)
            if min_cooldown is not None
            else (QUOTA_MANUAL_COOLDOWN_SECONDS if force else QUOTA_AUTO_COOLDOWN_SECONDS)
        )
        should_refresh_models = bool(force) if refresh_models is None else bool(refresh_models)
        now = time.monotonic()
        with self._quota_lock:
            if self._quota_refreshing:
                return False, '额度正在后台刷新中，请稍候'
            if self._quota_last_attempt_at > 0.0:
                elapsed = now - self._quota_last_attempt_at
                if elapsed < cooldown:
                    wait_s = max(1, int(cooldown - elapsed + 0.99))
                    return False, f'额度刷新冷却中，请 {wait_s} 秒后再试'
            self._quota_refreshing = True
            self._quota_last_attempt_at = now
            self._quota_cache = {**self._quota_cache, 'refreshing': True}

        def _bg_fetch() -> None:
            try:
                snap = fetch_agy_usage(self.agy_bin)
            except Exception as exc:
                snap = {
                    'available': False,
                    'fetched_at': round(time.time(), 3),
                    'refreshing': False,
                    'error': f'刷新官方额度异常：{str(exc)[:180]}',
                    'groups': [],
                }
            if should_refresh_models:
                try:
                    fresh_models = fetch_agy_models(self.agy_bin, fallback_to_default=False)
                except Exception as m_exc:
                    fresh_models = []
                    _log(f'顺带刷新 agy models 异常，保留现有列表: {m_exc}')
                if fresh_models:
                    prev_ids = [m.get('model_id') for m in (self.available_models or [])]
                    next_ids = [m.get('model_id') for m in fresh_models]
                    self.available_models = fresh_models
                    if prev_ids != next_ids:
                        _log(f'已同步更新 Antigravity 可用模型列表: {len(fresh_models)} 个模型')
            with self._quota_lock:
                snap['refreshing'] = False
                self._quota_cache = snap
                self._quota_refreshing = False
            if snap.get('available'):
                _log(f'已同步 Antigravity 官方额度 ({reason or "后台刷新"}): {len(snap.get("groups") or [])} 个模型组')
            else:
                _log(f'Antigravity 官方额度降级 ({reason or "后台刷新"}): {snap.get("error") or "不可用"}')
            if not self.stop_event.is_set():
                try:
                    self.report_control(allow_commands=False)
                except Exception as rep_exc:
                    _log(f'推送额度快照失败: {rep_exc}')

        t = threading.Thread(target=_bg_fetch, name='agy-quota-refresh', daemon=True)
        t.start()
        return True, '已触发后台刷新官方额度'

    def _build_runtime_report(self) -> dict:
        phase = 'paused' if self.paused else ('generating' if self.busy else 'ready')
        settle_mode = str(self.cfg['settlement'].get('thinking_mode') or 'auto')
        if settle_mode not in ('auto', 'off', 'on'):
            settle_mode = 'auto'
        chat_id = (
            f'agy:{self.session.conversation_id}'
            if (self.session and self.session.conversation_id)
            else 'agy:idle'
        )
        max_turns = max(2, min(30, int(self.cfg['session'].get('max_turns') or 12)))
        policy = str(self.cfg['session'].get('policy') or 'continuous')
        if policy not in ('continuous', 'service_restart', 'per_action'):
            policy = 'continuous'
        primary = self._model_descriptor()
        settle = self._settlement_descriptor()
        bindings = [
            {
                'function_type': 'CHAT',
                'provider_id': primary['provider_id'],
                'provider_name': primary['provider_name'],
                'model_id': primary['model_id'],
            }
        ]
        if settle:
            bindings.append({
                'function_type': 'SUMMARY',
                'provider_id': settle['provider_id'],
                'provider_name': settle['provider_name'],
                'model_id': settle['model_id'],
            })
        return {
            'phase': phase,
            'running': not self.paused,
            'busy': self.busy,
            'last_error': self.last_error[:480],
            'plugin_version': self.plugin_version,
            'worker_kind': 'agy',
            'model': primary,
            'dual_stage': True,
            'primary_model_mode': 'fixed',
            'primary_function_type': 'CHAT',
            'settlement_function_type': 'SUMMARY',
            'settlement_model': settle,
            'settlement_fallback': False,
            'settlement_thinking': settle_mode == 'on',
            'settlement_thinking_mode': settle_mode,
            'available_models': self.available_models,
            'function_bindings': bindings,
            'quota': self._get_quota_snapshot(),
            'session': {
                'policy': policy,
                'chat_id': chat_id[:190],
                'generation': int(self.live_meta.get('generation') or 0),
                'reset_reason': str(self.live_meta.get('reset_reason') or '')[:180],
                'turn_count': int(self.live_meta.get('turn_count') or 0),
                'max_turns': max_turns,
                'pending_rollover': bool(self.live_meta.get('pending_rollover')),
            },
        }

    def _apply_control_command(self, cmd: dict) -> tuple[str, str]:
        cmd_id = str(cmd.get('id') or '')
        action = str(cmd.get('action') or '')
        err = ''
        try:
            if action == 'start':
                self.paused = False
                self.last_error = ''
            elif action == 'stop':
                self.paused = True
            elif action == 'reset_session':
                self._reset_session('网页手动重置会话')
            elif action == 'session_policy':
                self.cfg['session']['policy'] = cmd['session_policy']
                self._save_cfg_local({'session': {'policy': cmd['session_policy']}})
                self._reset_session(f'切换会话策略: {cmd["session_policy"]}')
            elif action == 'max_turns':
                self.cfg['session']['max_turns'] = int(cmd['max_turns'])
                self._save_cfg_local({'session': {'max_turns': int(cmd['max_turns'])}})
            elif action == 'settlement_thinking':
                mode = cmd.get('settlement_thinking_mode') or ('on' if cmd.get('settlement_thinking') else 'off')
                self.cfg['settlement']['thinking_mode'] = mode
                self._save_cfg_local({'settlement': {'thinking_mode': mode}})
                _log(f'副模型思考模式切换为: {mode}')
            elif action == 'primary_model':
                new_model = str(cmd.get('primary_model_id') or '').strip()
                if new_model:
                    self.cfg['primary']['model_id'] = new_model
                    self._save_cfg_local({'primary': {'model_id': new_model}})
                    self._reset_session(f'网页切换主模型: {new_model}')
            elif action == 'bind_function_slot':
                slot = str(cmd.get('slot') or '')
                new_model = str(cmd.get('model_id') or '').strip()
                if slot == 'CHAT' and new_model:
                    self.cfg['primary']['model_id'] = new_model
                    self._save_cfg_local({'primary': {'model_id': new_model}})
                    self._reset_session(f'网页改绑主模型: {new_model}')
                else:
                    err = '副模型请在「副模型 · 独立 API」区直接保存配置'
            elif action == 'refresh_quota':
                started, msg = self.trigger_quota_refresh(force=True, reason='网页手动刷新', refresh_models=True)
                if not started:
                    _log(f'手动刷新额度跳过: {msg}')
            elif action in ('dual_stage', 'settlement_slot', 'auto_delete_old_chats', 'cleanup_old_chats'):
                # No-op compatibility for Operit-specific toggles
                pass
            else:
                err = f'不支持的控制动作: {action}'
        except Exception as exc:
            err = str(exc)[:480]
        return cmd_id, err

    def _read_cfg_stat(self) -> tuple[int, int]:
        try:
            st = self.config_path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return (0, 0)

    def _save_cfg_local(self, patch: dict | None = None) -> None:
        # Route config persistence through Flask /api/story/agy-config to serialize writes under RoundStore lock.
        payload = patch if isinstance(patch, dict) and patch else {
            'primary': {'model_id': str((self.cfg.get('primary') or {}).get('model_id') or '')},
            'session': {
                'policy': str((self.cfg.get('session') or {}).get('policy') or 'continuous'),
                'max_turns': int((self.cfg.get('session') or {}).get('max_turns') or 8),
            },
            'settlement': {'thinking_mode': str((self.cfg.get('settlement') or {}).get('thinking_mode') or 'auto')},
        }
        try:
            self._worker_http('/api/story/agy-config', method='POST', body=payload, timeout=10.0)
            self._cfg_stat = self._read_cfg_stat()
            return
        except Exception as exc:
            _log(f'经主服务保存配置失败，降级本地落盘: {exc}')
        save_config(self.config_path, self.cfg)
        self._cfg_stat = self._read_cfg_stat()

    def _maybe_reload_config(self) -> None:
        cur_stat = self._read_cfg_stat()
        if cur_stat == self._cfg_stat or cur_stat == (0, 0):
            return
        try:
            new_cfg = load_config(self.config_path)
        except Exception as exc:
            _log(f'热重载配置文件失败，保留旧配置: {exc}')
            self._cfg_stat = cur_stat
            return
        if self.busy:
            return
        old_p = self.cfg.get('primary') or {}
        new_p = new_cfg.get('primary') or {}
        primary_changed = (
            old_p.get('model_id') != new_p.get('model_id')
            or bool(old_p.get('include_project_rules', True)) != bool(new_p.get('include_project_rules', True))
            or old_p.get('rules_token_budget') != new_p.get('rules_token_budget')
            or old_p.get('rule_chunk_bytes') != new_p.get('rule_chunk_bytes')
        )
        old_s = self.cfg.get('settlement') or {}
        new_s = new_cfg.get('settlement') or {}
        if old_s.get('protocol') != new_s.get('protocol') or old_s.get('agy_model_id') != new_s.get('agy_model_id'):
            if not self.busy:
                self._close_stage2_session('副模型协议或模型热更新')
        self.cfg = new_cfg
        self._cfg_stat = cur_stat
        settle_disp = (
            f'antigravity/{new_s.get("agy_model_id") or "gemini-4-carbon-low"}'
            if str(new_s.get('protocol') or '').lower() == 'antigravity'
            else (new_s.get('model_id') or '(未配置)')
        )
        _log(
            f'已热重载配置: 主模型={new_p.get("model_id")}, '
            f'project_rules={new_p.get("include_project_rules")}, '
            f'副模型={settle_disp}'
        )
        if primary_changed and not self.busy:
            self._reset_session('网页热更新主模型或规则配置')

    def report_control(self, ack_id: str | None = None, ack_error: str = '', *, allow_commands: bool = True) -> None:
        with self._control_lock:
            if allow_commands:
                self._maybe_reload_config()
            body: dict = {'runtime': self._build_runtime_report()}
            if ack_id:
                body['ack_id'] = ack_id
                body['ack_error'] = ack_error
            res = self._worker_http('/api/story/worker/control', method='POST', body=body, timeout=10)
            ep = str(res.get('service_epoch') or '')
            if ep and self.service_epoch and ep != self.service_epoch:
                self.worker_seq = 0
                if allow_commands and self.cfg['session'].get('policy') == 'service_restart':
                    self._reset_session('故事服务重启')
            if ep:
                self.service_epoch = ep
            if not allow_commands:
                return
            cmd = res.get('command')
            if isinstance(cmd, dict) and cmd.get('status') == 'requested' and cmd.get('id') != ack_id:
                cid, cerr = self._apply_control_command(cmd)
                self.report_control(ack_id=cid, ack_error=cerr, allow_commands=True)

    def _merge_privacy_guard(self, guard: dict | None) -> None:
        """Accumulate session-level B2 eavesdrop-leak witness intersection for sensitive turns."""
        if not isinstance(guard, dict) or not guard.get('sensitive'):
            return
        w_turn = {str(x).strip() for x in (guard.get('witnesses') or ()) if str(x).strip()}
        prev = self.live_meta.get('private_witness_set')
        merged = w_turn if prev is None else (set(prev) & w_turn)
        self.live_meta['private_witness_set'] = merged
        prev_thw = self.live_meta.get('last_tail_hook_witnesses')
        if prev_thw is not None:
            self.live_meta['last_tail_hook_witnesses'] = set(prev_thw) & merged
        elif self.live_meta.get('last_tail_hook'):
            self.live_meta['last_tail_hook_witnesses'] = set(merged)

    def _can_forward_tail_hook(self, task: dict) -> bool:
        """Return True iff last_tail_hook can safely bridge into `task`'s room without leaking to unseen actors."""
        if not self.live_meta.get('last_tail_hook'):
            return False
        allowed = self.live_meta.get('last_tail_hook_witnesses')
        if allowed is None:
            return True
        raw_room = task.get('room_actors')
        if not isinstance(raw_room, list):
            return False
        next_room = {str(x).strip() for x in raw_room if str(x).strip()}
        return not bool(next_room - set(allowed))

    def _record_tail_hook(self, tail_hook: str, room_actors) -> None:
        if not tail_hook:
            return
        self.live_meta['last_tail_hook'] = tail_hook
        base_w = (
            {str(x).strip() for x in room_actors if str(x).strip()}
            if isinstance(room_actors, list)
            else None
        )
        priv_w = self.live_meta.get('private_witness_set')
        if priv_w is not None:
            self.live_meta['last_tail_hook_witnesses'] = (
                (base_w & set(priv_w)) if base_w is not None else set(priv_w)
            )
        else:
            self.live_meta['last_tail_hook_witnesses'] = base_w

    def _ensure_session_for_task(self, task: dict) -> bool:
        """Check whether current Stage 1 session must be rotated before claiming material.

        Returns True if this turn will run in a fresh session.
        """
        policy = str(self.cfg['session'].get('policy') or 'continuous')
        max_turns = max(2, min(30, int(self.cfg['session'].get('max_turns') or 12)))
        model_id = str(self.cfg['primary'].get('model_id') or 'gemini-4-neon-high')
        include_pr = bool(self.cfg['primary'].get('include_project_rules', True))
        pr_exclude = self.cfg['primary'].get('project_rule_exclude')
        pr_digest = compute_project_rules_digest(pr_exclude) if include_pr else ''
        save_epoch = str(task.get('save_epoch') or '')
        interaction_scope = str(task.get('interaction_scope') or '')
        session_nonce = str(task.get('session_nonce') or '')
        prev_save_epoch = str(self.live_meta.get('save_epoch') or '')
        prev_scope = str(self.live_meta.get('interaction_scope') or '')
        prev_nonce = str(self.live_meta.get('session_nonce') or '')
        identity = json.dumps([
            save_epoch,
            interaction_scope,
            task.get('prefs_epoch', ''),
            model_id,
            include_pr,
            pr_digest,
        ], ensure_ascii=False)

        save_changed = bool(prev_save_epoch and save_epoch and prev_save_epoch != save_epoch)
        scope_changed = bool(prev_scope and interaction_scope and prev_scope != interaction_scope)
        nonce_changed = bool(session_nonce != prev_nonce and (prev_nonce or session_nonce))

        if self.live_meta.get('dirty') or self.session is None or not self.session.is_alive():
            if self.session is not None:
                self.session.close()
                self.session = None
            prev_priv_guard = self.live_meta.get('private_witness_set')
            raw_room_cold = task.get('room_actors')
            next_room_cold = (
                {str(x).strip() for x in raw_room_cold if str(x).strip()}
                if isinstance(raw_room_cold, list) else None
            )
            eavesdrop_tail_block = (
                (prev_priv_guard is not None and (next_room_cold is None or bool(next_room_cold - set(prev_priv_guard))))
                or (not self._can_forward_tail_hook(task))
            )
            if save_changed:
                self.live_meta['last_tail_hook'] = ''
                self.live_meta['last_tail_hook_witnesses'] = None
                self.live_meta['last_committed_seq'] = 0
            elif scope_changed or nonce_changed or eavesdrop_tail_block:
                self.live_meta['last_tail_hook'] = ''
                self.live_meta['last_tail_hook_witnesses'] = None
            self.live_meta['zone0_sha'] = ''
            self.live_meta['zone1_sha'] = ''
            self.live_meta['turn_count'] = 0
            self.live_meta['zone1_flags'] = None
            self.live_meta['injected_refs'] = []
            self.live_meta['injected_guides'] = []
            self.live_meta['memory_fps'] = []
            self.live_meta['state_hashes'] = {}
            self.live_meta['private_witness_set'] = None
            self.live_meta['pending_rollover'] = False
            self.live_meta['save_epoch'] = save_epoch
            self.live_meta['interaction_scope'] = interaction_scope
            self.live_meta['session_nonce'] = session_nonce
            self.live_meta['identity'] = identity
            return True
        if policy == 'per_action':
            self._reset_session('单次独立会话策略', keep_tail_hook=False, clear_seq=save_changed)
            self.live_meta['pending_rollover'] = False
            self.live_meta['save_epoch'] = save_epoch
            self.live_meta['interaction_scope'] = interaction_scope
            self.live_meta['session_nonce'] = session_nonce
            self.live_meta['identity'] = identity
            return True
        if nonce_changed:
            self._reset_session('撤回或截断未落印剧情，重置干净会话', keep_tail_hook=False)
            self.live_meta['pending_rollover'] = False
            self.live_meta['save_epoch'] = save_epoch
            self.live_meta['interaction_scope'] = interaction_scope
            self.live_meta['session_nonce'] = session_nonce
            self.live_meta['identity'] = identity
            return True
        if self.live_meta.get('identity') != identity:
            if save_changed:
                self._reset_session('存档或时间线切换', keep_tail_hook=False, clear_seq=True)
            elif scope_changed:
                self._reset_session('场景、在场角色或已解锁暗线变更', keep_tail_hook=False)
            else:
                self._reset_session('自定义规则或主模型配置变化', keep_tail_hook=True)
            self.live_meta['pending_rollover'] = False
            self.live_meta['save_epoch'] = save_epoch
            self.live_meta['interaction_scope'] = interaction_scope
            self.live_meta['session_nonce'] = session_nonce
            self.live_meta['identity'] = identity
            return True
        priv_guard = self.live_meta.get('private_witness_set')
        if priv_guard is not None:
            raw_room = task.get('room_actors')
            unseen_or_unknown = (
                (not isinstance(raw_room, list))
                or bool({str(x).strip() for x in raw_room if str(x).strip()} - set(priv_guard))
            )
            if unseen_or_unknown:
                self._reset_session('私密互动后有新听众入场，防串听切干净会话', keep_tail_hook=False)
                self.live_meta['pending_rollover'] = False
                self.live_meta['save_epoch'] = save_epoch
                self.live_meta['interaction_scope'] = interaction_scope
                self.live_meta['session_nonce'] = session_nonce
                self.live_meta['identity'] = identity
                return True
        cur_turns = int(self.live_meta.get('turn_count') or 0)
        if cur_turns >= max_turns:
            cluster_pending = bool(task.get('cluster_pending'))
            hard_cap = max_turns + 6
            if cluster_pending and cur_turns < hard_cap:
                self.live_meta['pending_rollover'] = True
                self.live_meta['save_epoch'] = save_epoch
                self.live_meta['interaction_scope'] = interaction_scope
                self.live_meta['session_nonce'] = session_nonce
                return False
            self._reset_session(f'达到防漂移自动切窗上限（{max_turns}轮）', keep_tail_hook=True)
            self.live_meta['pending_rollover'] = False
            self.live_meta['save_epoch'] = save_epoch
            self.live_meta['interaction_scope'] = interaction_scope
            self.live_meta['session_nonce'] = session_nonce
            self.live_meta['identity'] = identity
            return True
        self.live_meta['save_epoch'] = save_epoch
        self.live_meta['interaction_scope'] = interaction_scope
        self.live_meta['session_nonce'] = session_nonce
        return False

    def _execute_live_task(self, task: dict) -> None:
        key = task['request_id']
        lease = task['lease']
        started_at_ms = int(time.time() * 1000)
        is_stage2_only = bool(task.get('resume_stage2'))
        # Stage-2-only jobs (cluster seal / Stage-2 retry / cut re-settle) MUST NOT touch or close the live Stage-1 primary session!
        is_fresh = True if is_stage2_only else self._ensure_session_for_task(task)

        # Heartbeat daemon keeps lease alive and detects server-side cancellation/interrupt immediately
        hb_stop = threading.Event()
        cancel_event = threading.Event()
        interrupt_state: dict = {'requested': False, 'cut_after': None, 'last_parsed': []}

        def _hb_loop():
            while not hb_stop.wait(10.0):
                try:
                    hb_res = self._worker_http(
                        f'/api/story/worker/{urllib.parse.quote(key, safe="")}/heartbeat',
                        method='POST',
                        body={'lease': lease},
                        timeout=10,
                    )
                    if isinstance(hb_res, dict) and hb_res.get('interrupt_requested'):
                        interrupt_state['requested'] = True
                        interrupt_state['cut_after'] = hb_res.get('interrupt_cut_after')
                        _log(f'任务 {key[:10]} 收到句中打断指令 (cut_after={interrupt_state["cut_after"]})，立即中止剩余 Stage 1 生成')
                        cancel_event.set()
                        return
                    if isinstance(hb_res, dict) and hb_res.get('status') not in (None, 'generating', 'validating'):
                        _log(f'任务 {key[:10]} 状态变为 {hb_res.get("status")}，立即中止当前生成')
                        cancel_event.set()
                        return
                except Exception as exc:
                    if 'HTTP 409' in str(exc) or '已失效' in str(exc):
                        _log(f'任务 {key[:10]} 已取消或租约失效，立即中止当前生成')
                        cancel_event.set()
                        return

        hb_thread = threading.Thread(target=_hb_loop, daemon=True)
        hb_thread.start()

        stage1_checkpoint = None
        quota_err_hit = False
        task_cancelled = False
        try:
            provisional_chat_id = (
                f'agy:{self.session.conversation_id}'
                if (not is_fresh and self.session and self.session.conversation_id)
                else f'agy:pending-{key[:16]}'
            )
            participant_id = 'agy_stage1'

            def _fetch_material(fresh_flag: bool, chat_id_val: str) -> dict:
                m_body: dict = {
                    'lease': lease,
                    'chat_id': chat_id_val,
                    'participant_id': participant_id,
                    'delivery_version': 2,
                    'protocol_mode': 'dual_stream_v2',
                    'synced_zone0_sha256': '' if fresh_flag else str(self.live_meta.get('zone0_sha') or ''),
                    'synced_zone1_sha256': '' if fresh_flag else str(self.live_meta.get('zone1_sha') or ''),
                    'last_committed_sequence': int(self.live_meta.get('last_committed_seq') or 0),
                    'is_fresh_session': fresh_flag,
                }
                if fresh_flag and (not is_stage2_only) and self._can_forward_tail_hook(task):
                    m_body['continuity_hook'] = self.live_meta['last_tail_hook']
                if not fresh_flag:
                    if self.live_meta.get('zone1_flags') is not None:
                        m_body['synced_zone1_flags'] = self.live_meta['zone1_flags']
                    if self.live_meta.get('injected_refs'):
                        m_body['injected_refs'] = self.live_meta['injected_refs']
                    if self.live_meta.get('injected_guides'):
                        m_body['injected_guides'] = self.live_meta['injected_guides']
                    if self.live_meta.get('memory_fps'):
                        m_body['injected_memory_fps'] = self.live_meta['memory_fps']
                    if self.live_meta.get('state_hashes'):
                        m_body['prev_state_hashes'] = self.live_meta['state_hashes']
                return self._worker_http(
                    f'/api/story/worker/{urllib.parse.quote(key, safe="")}/material',
                    method='POST',
                    body=m_body,
                    timeout=30,
                )

            material = _fetch_material(is_fresh, provisional_chat_id)
            if not material or material.get('delivery_version') != 2:
                raise RuntimeError('服务端返回的 v2 资料交付无效')

            z0_sha = str(material.get('zone0_sha256') or '')
            z1_sha = str(material.get('zone1_sha256') or '')
            # If zone0 or zone1 still changed mid-session (e.g., server-side rule edit or non-scope delta),
            # rotate the persistent agy session AND re-fetch material with is_fresh=True so zone1_flags,
            # injected_refs, injected_guides, memory_fps, and `.delivery.json` chat_id are freshly rebuilt.
            if not is_fresh and (z0_sha != self.live_meta.get('zone0_sha') or z1_sha != self.live_meta.get('zone1_sha')):
                self._reset_session('场景或全局前缀变更，切新会话重注规则', keep_tail_hook=False)
                is_fresh = True
                provisional_chat_id = f'agy:pending-{key[:16]}'
                material = _fetch_material(True, provisional_chat_id)
                if not material or material.get('delivery_version') != 2:
                    raise RuntimeError('服务端返回的 v2 资料交付无效')
                z0_sha = str(material.get('zone0_sha256') or '')
                z1_sha = str(material.get('zone1_sha256') or '')

            allowed_speakers = list(material.get('allowed_speakers') or [])
            protag_style = str(material.get('protagonist_style') or 'natural')
            allow_player_dlg = protag_style != 'silent'
            max_player_dlg = int(
                material.get('max_player_dialogue')
                if isinstance(material.get('max_player_dialogue'), int)
                else sc.max_player_dialogue_for_style(protag_style)
            )

            stream_rev = 0
            last_pushed_count = -1
            last_push_at = 0.0
            preview_lock = threading.Lock()

            def push_preview(
                stage: str,
                messages: list[dict],
                cp: dict | None = None,
                *,
                voice_director_pending: bool = False,
            ) -> None:
                nonlocal stream_rev
                if cancel_event.is_set():
                    return
                with preview_lock:
                    stream_rev += 1
                    cur_rev = stream_rev
                    s_body: dict = {
                        'lease': lease,
                        'stage': stage,
                        'messages': messages,
                        'revision': cur_rev,
                    }
                    if cp is not None:
                        s_body['stage1_checkpoint'] = cp
                    if voice_director_pending:
                        s_body['voice_director_pending'] = True
                    try:
                        s_res = self._worker_http(
                            f'/api/story/worker/{urllib.parse.quote(key, safe="")}/stream',
                            method='POST',
                            body=s_body,
                            timeout=10,
                        )
                        if isinstance(s_res, dict) and s_res.get('interrupt_requested'):
                            interrupt_state['requested'] = True
                            interrupt_state['cut_after'] = s_res.get('interrupt_cut_after')
                            _log(f'流式推送收到句中打断指令 (cut_after={interrupt_state["cut_after"]})，立即中止剩余生成')
                            cancel_event.set()
                    except Exception as exc:
                        if 'HTTP 409' in str(exc) or '已失效' in str(exc):
                            if not cancel_event.is_set():
                                _log(f'流式推送收到 409（任务已取消/失效），立即中止当前生成')
                                cancel_event.set()
                            return
                        if cp is not None:
                            s_body.pop('stage1_checkpoint', None)
                            try:
                                self._worker_http(
                                    f'/api/story/worker/{urllib.parse.quote(key, safe="")}/stream',
                                    method='POST',
                                    body=s_body,
                                    timeout=10,
                                )
                            except Exception:
                                pass
                        else:
                            _log(f'流式预览推送跳过: {exc}')

            resume_cp = material.get('stage1_checkpoint')
            if (
                isinstance(resume_cp, dict)
                and isinstance(resume_cp.get('foreground_text'), str)
                and resume_cp['foreground_text'].strip()
                and isinstance(resume_cp.get('base_audit'), dict)
            ):
                _log(f'任务 {key[:10]} 命中 stage1_checkpoint，直接跳过主模型进入 Stage 2 结算')
                fg_text = resume_cp['foreground_text']
                gen_ms = int(resume_cp.get('generation_ms') or 0)
                gen_passes = 0
                final_msgs = list(resume_cp.get('foreground_messages') or [])
                if not final_msgs:
                    final_msgs = sc.parse_stream_story(
                        fg_text,
                        allowed_speakers=allowed_speakers,
                        partial=False,
                        allow_missing_decision=True,
                        allow_player_dialogue=allow_player_dlg,
                        max_player_dialogue=max_player_dlg,
                    )['messages']
                prev_audit = dict(resume_cp['base_audit'])
                prev_user_ts = (
                    (prev_audit.get('delivery') or {}).get('user_message_timestamp')
                    or (prev_audit.get('outcome') or {}).get('userMessageTimestamp')
                    or started_at_ms
                )
                delivered = dict(material['delivery'])
                delivered['user_message_timestamp'] = int(prev_user_ts)
                base_audit = {
                    **prev_audit,
                    'api': 'agy_local_worker',
                    'chat_id': provisional_chat_id,
                    'participant_id': participant_id,
                    'delivery': delivered,
                }
                resumed_stage2 = True
            else:
                resumed_stage2 = False
                overflow_prefix = ''
                if is_fresh:
                    overflow_prefix, rstats = prepare_stage1_rules(
                        material.get('zone0_global', ''),
                        material.get('zone1_scene', ''),
                        include_project_rules=bool(self.cfg['primary'].get('include_project_rules', True)),
                        exclude_patterns=self.cfg['primary'].get('project_rule_exclude'),
                        chunk_bytes=int(self.cfg['primary'].get('rule_chunk_bytes') or 20000),
                        rules_token_budget=int(self.cfg['primary'].get('rules_token_budget') or 18500),
                    )
                    pr_names = ', '.join(rstats.get('project_rules') or ()) or '无'
                    _log(
                        f'已装配隔离规则: files={rstats["rule_files"]}, '
                        f'.agent/rules=[{pr_names}], '
                        f'est_tokens={rstats["rules_est_tokens"]}, overflow={rstats["overflow_bytes"]}B'
                    )
                    self.session = AgyPersistentSession(
                        agy_bin=self.agy_bin,
                        model_id=str(self.cfg['primary'].get('model_id') or 'gemini-4-neon-high'),
                        init_timeout=float(self.cfg['primary'].get('init_timeout_seconds') or 35),
                    )
                    self.session.start()
                    self.live_meta['zone0_sha'] = z0_sha
                    self.live_meta['zone1_sha'] = z1_sha
                    self.live_meta['dirty'] = False

                assert self.session is not None
                turn_prompt = str(material.get('input_text') or '')
                if overflow_prefix:
                    turn_prompt = (
                        f'【以下为本幕补充静态上下文，与系统规则同级有效】\n{overflow_prefix}\n\n'
                        f'---\n\n{turn_prompt}'
                    )

                def _on_thinking():
                    push_preview('thinking', [])

                v_ctx_stream = material.get('voice_context') if isinstance(material.get('voice_context'), dict) else {}
                vd_chan_stream = resolve_voice_director_channel(self.cfg)
                vd_tier_stream = vd.normalize_tier(v_ctx_stream.get('tier'), default='free')
                vd_intimate_stream = bool(v_ctx_stream.get('intimate_active'))

                def _on_delta(acc_text: str):
                    nonlocal last_pushed_count, last_push_at
                    try:
                        parsed = sc.parse_stream_story(
                            acc_text,
                            allowed_speakers=allowed_speakers,
                            partial=True,
                            allow_missing_decision=True,
                            allow_player_dialogue=allow_player_dlg,
                            max_player_dialogue=max_player_dlg,
                        )['messages']
                    except Exception:
                        return
                    now = time.monotonic()
                    if len(parsed) > last_pushed_count or (parsed and now - last_push_at >= 0.18):
                        last_pushed_count = len(parsed)
                        last_push_at = now
                        interrupt_state['last_parsed'] = list(parsed)
                        vd_stream_pending = bool(
                            vd_chan_stream.get('ready')
                            and vd.should_run_voice_director(
                                vd_chan_stream.get('mode'),
                                tier=vd_tier_stream,
                                messages=parsed,
                                intimate_active=vd_intimate_stream,
                                desire_tiers=v_ctx_stream.get('desire_tiers') if isinstance(v_ctx_stream.get('desire_tiers'), dict) else None,
                                depravity_tiers=v_ctx_stream.get('depravity_tiers') if isinstance(v_ctx_stream.get('depravity_tiers'), dict) else None,
                                shame_tiers=v_ctx_stream.get('shame_tiers') if isinstance(v_ctx_stream.get('shame_tiers'), dict) else None,
                                orgasm_tiers=v_ctx_stream.get('orgasm_tiers') if isinstance(v_ctx_stream.get('orgasm_tiers'), dict) else None,
                                wetness_tiers=v_ctx_stream.get('wetness_tiers') if isinstance(v_ctx_stream.get('wetness_tiers'), dict) else None,
                                creampie_tiers=v_ctx_stream.get('creampie_tiers') if isinstance(v_ctx_stream.get('creampie_tiers'), dict) else None,
                                body_dev_tiers=v_ctx_stream.get('body_dev_tiers') if isinstance(v_ctx_stream.get('body_dev_tiers'), dict) else None,
                                stamina_tiers=v_ctx_stream.get('stamina_tiers') if isinstance(v_ctx_stream.get('stamina_tiers'), dict) else None,
                                control_tiers=v_ctx_stream.get('control_tiers') if isinstance(v_ctx_stream.get('control_tiers'), dict) else None,
                                vigilance_tiers=v_ctx_stream.get('vigilance_tiers') if isinstance(v_ctx_stream.get('vigilance_tiers'), dict) else None,
                                item_tiers=v_ctx_stream.get('item_tiers') if isinstance(v_ctx_stream.get('item_tiers'), dict) else None,
                                cycle_tiers=v_ctx_stream.get('cycle_tiers') if isinstance(v_ctx_stream.get('cycle_tiers'), dict) else None,
                                hidden_tiers=v_ctx_stream.get('hidden_tiers') if isinstance(v_ctx_stream.get('hidden_tiers'), dict) else None,
                            )
                        )
                        push_preview('streaming', parsed, voice_director_pending=vd_stream_pending)

                push_preview('thinking', [])
                stage1_interrupted = False
                try:
                    turn_res = self.session.send_turn(
                        turn_prompt,
                        timeout=float(self.cfg['primary'].get('turn_timeout_seconds') or 300),
                        cancel_event=cancel_event,
                        on_thinking=_on_thinking,
                        on_delta=_on_delta,
                    )
                    fg_text = turn_res['text']
                    gen_ms = int(turn_res['duration_ms'])
                    gen_passes = 1
                    usage = turn_res.get('usage') or {}
                    _log(
                        f'Stage 1 完成 ({gen_ms}ms, in={usage.get("input_tokens", 0)}, '
                        f'cache={usage.get("cache_read_tokens", 0)}, out={usage.get("output_tokens", 0)})'
                    )
                    final_msgs = sc.parse_stream_story(
                        fg_text,
                        allowed_speakers=allowed_speakers,
                        partial=False,
                        allow_missing_decision=True,
                        allow_player_dialogue=allow_player_dlg,
                        max_player_dialogue=max_player_dlg,
                    )['messages']
                except Exception as st1_exc:
                    if interrupt_state.get('requested') and interrupt_state.get('last_parsed'):
                        stage1_interrupted = True
                        cut_n = interrupt_state.get('cut_after')
                        raw_lp = list(interrupt_state['last_parsed'])
                        if isinstance(cut_n, int) and 0 <= cut_n < len(raw_lp):
                            final_msgs = raw_lp[:cut_n + 1]
                        else:
                            final_msgs = raw_lp
                        now_ms = int(time.time() * 1000)
                        turn_res = {'user_ts': started_at_ms, 'assistant_ts': now_ms, 'duration_ms': max(1, now_ms - started_at_ms)}
                        gen_ms = int(turn_res['duration_ms'])
                        gen_passes = 1
                        fg_text = '\n'.join(
                            ('[N] ' if m.get('kind') == 'narration' else f'[{str(m.get("kind","a"))[0].upper()}:{m.get("speaker","")}] ') + str(m.get('text') or '')
                            for m in final_msgs
                        )
                        _log(f'Stage 1 句中打断截断完成 (kept={len(final_msgs)} 句，已省去后续生成)')
                    else:
                        raise st1_exc

                delivered = dict(material['delivery'])
                delivered['user_message_timestamp'] = int(turn_res['user_ts'])
                outcome = {
                    'type': 'committed',
                    'status': 'completed',
                    'userMessageTimestamp': int(turn_res['user_ts']),
                    'assistant': {'messageTimestamp': int(turn_res['assistant_ts'])},
                }
                base_audit = {
                    'api': 'agy_local_worker',
                    'chat_id': provisional_chat_id,
                    'participant_id': participant_id,
                    'workspace': str(STAGE1_CWD),
                    'outcome': outcome,
                    'snapshot_message_timestamp': int(turn_res['assistant_ts']),
                    'started_at': started_at_ms,
                    'completed_at': int(time.time() * 1000),
                    'read_passes': [{
                        'outcome': outcome,
                        'snapshot_message_timestamp': int(turn_res['assistant_ts']),
                        'tool_start': 0,
                        'tool_count': 0,
                        'started_at': int(turn_res['user_ts']),
                        'completed_at': int(turn_res['assistant_ts']),
                    }],
                    'repair_keys': [],
                    'tools': [],
                    'delivery': delivered,
                }

            stage1_checkpoint = {
                'foreground_text': fg_text,
                'foreground_messages': final_msgs,
                'generation_ms': gen_ms,
                'base_audit': base_audit,
            }

            if interrupt_state.get('requested') and final_msgs:
                cut_n_post = interrupt_state.get('cut_after')
                if isinstance(cut_n_post, int) and 0 <= cut_n_post < len(final_msgs):
                    final_msgs = list(final_msgs[:cut_n_post + 1])
                    fg_text = scluster.rebuild_foreground_script(final_msgs, None)
                    stage1_checkpoint = {
                        'foreground_text': fg_text,
                        'foreground_messages': final_msgs,
                        'generation_ms': gen_ms,
                        'base_audit': base_audit,
                    }

            # ---- M1/M2 Fast Cluster Path: skip Stage 2 ONLY when skip_stage2 is authorized (cluster mode) ----
            if (not resumed_stage2) and bool(material.get('skip_stage2')):
                parsed_full = sc.parse_stream_story(
                    fg_text,
                    allowed_speakers=allowed_speakers,
                    partial=False,
                    allow_missing_decision=True,
                    allow_player_dialogue=allow_player_dlg,
                    max_player_dialogue=max_player_dlg,
                )
                # Stage 1.5 Voice Director on fast cluster beat (bounded timeout so fast pace stays snappy)
                cl_voice_bundle = None
                if not interrupt_state.get('requested'):
                    v_ctx_cl = material.get('voice_context') if isinstance(material.get('voice_context'), dict) else {}
                    vd_tier_cl = vd.normalize_tier(v_ctx_cl.get('tier'), default='free')
                    vd_tts_model_cl = str(v_ctx_cl.get('heroine_model') or 's3-pro-free').strip()
                    vd_channel_cl = resolve_voice_director_channel(self.cfg)
                    vd_should_cl = bool(
                        vd_channel_cl.get('ready')
                        and vd.should_run_voice_director(
                            vd_channel_cl.get('mode'),
                            tier=vd_tier_cl,
                            messages=final_msgs,
                            intimate_active=bool(v_ctx_cl.get('intimate_active')),
                            desire_tiers=v_ctx_cl.get('desire_tiers') if isinstance(v_ctx_cl.get('desire_tiers'), dict) else None,
                            depravity_tiers=v_ctx_cl.get('depravity_tiers') if isinstance(v_ctx_cl.get('depravity_tiers'), dict) else None,
                            shame_tiers=v_ctx_cl.get('shame_tiers') if isinstance(v_ctx_cl.get('shame_tiers'), dict) else None,
                            orgasm_tiers=v_ctx_cl.get('orgasm_tiers') if isinstance(v_ctx_cl.get('orgasm_tiers'), dict) else None,
                            wetness_tiers=v_ctx_cl.get('wetness_tiers') if isinstance(v_ctx_cl.get('wetness_tiers'), dict) else None,
                            creampie_tiers=v_ctx_cl.get('creampie_tiers') if isinstance(v_ctx_cl.get('creampie_tiers'), dict) else None,
                            body_dev_tiers=v_ctx_cl.get('body_dev_tiers') if isinstance(v_ctx_cl.get('body_dev_tiers'), dict) else None,
                            stamina_tiers=v_ctx_cl.get('stamina_tiers') if isinstance(v_ctx_cl.get('stamina_tiers'), dict) else None,
                            control_tiers=v_ctx_cl.get('control_tiers') if isinstance(v_ctx_cl.get('control_tiers'), dict) else None,
                            vigilance_tiers=v_ctx_cl.get('vigilance_tiers') if isinstance(v_ctx_cl.get('vigilance_tiers'), dict) else None,
                            item_tiers=v_ctx_cl.get('item_tiers') if isinstance(v_ctx_cl.get('item_tiers'), dict) else None,
                            cycle_tiers=v_ctx_cl.get('cycle_tiers') if isinstance(v_ctx_cl.get('cycle_tiers'), dict) else None,
                            hidden_tiers=v_ctx_cl.get('hidden_tiers') if isinstance(v_ctx_cl.get('hidden_tiers'), dict) else None,
                        )
                    )
                    if vd_should_cl:
                        vd_cl_box: dict = {}
                        vd_cfg_cl = copy.deepcopy(self.cfg)

                        def _run_cl_vd():
                            try:
                                vd_cl_box['res'] = run_voice_director_pass(
                                    vd_cfg_cl,
                                    final_msgs,
                                    tier=vd_tier_cl,
                                    tts_model=vd_tts_model_cl,
                                    intimate_level=int(v_ctx_cl.get('intimate_level') or 0),
                                    recent_tags=list(v_ctx_cl.get('recent_repeated_tags') or ()),
                                    agy_bin=self.agy_bin,
                                    custom_rules=v_ctx_cl.get('aux_custom_rules') if isinstance(v_ctx_cl.get('aux_custom_rules'), dict) else None,
                                    desire_tiers=v_ctx_cl.get('desire_tiers') if isinstance(v_ctx_cl.get('desire_tiers'), dict) else None,
                                    depravity_tiers=v_ctx_cl.get('depravity_tiers') if isinstance(v_ctx_cl.get('depravity_tiers'), dict) else None,
                                    shame_tiers=v_ctx_cl.get('shame_tiers') if isinstance(v_ctx_cl.get('shame_tiers'), dict) else None,
                                    orgasm_tiers=v_ctx_cl.get('orgasm_tiers') if isinstance(v_ctx_cl.get('orgasm_tiers'), dict) else None,
                                    wetness_tiers=v_ctx_cl.get('wetness_tiers') if isinstance(v_ctx_cl.get('wetness_tiers'), dict) else None,
                                    creampie_tiers=v_ctx_cl.get('creampie_tiers') if isinstance(v_ctx_cl.get('creampie_tiers'), dict) else None,
                                    body_dev_tiers=v_ctx_cl.get('body_dev_tiers') if isinstance(v_ctx_cl.get('body_dev_tiers'), dict) else None,
                                    stamina_tiers=v_ctx_cl.get('stamina_tiers') if isinstance(v_ctx_cl.get('stamina_tiers'), dict) else None,
                                    control_tiers=v_ctx_cl.get('control_tiers') if isinstance(v_ctx_cl.get('control_tiers'), dict) else None,
                                    vigilance_tiers=v_ctx_cl.get('vigilance_tiers') if isinstance(v_ctx_cl.get('vigilance_tiers'), dict) else None,
                                    item_tiers=v_ctx_cl.get('item_tiers') if isinstance(v_ctx_cl.get('item_tiers'), dict) else None,
                                    cycle_tiers=v_ctx_cl.get('cycle_tiers') if isinstance(v_ctx_cl.get('cycle_tiers'), dict) else None,
                                    hidden_tiers=v_ctx_cl.get('hidden_tiers') if isinstance(v_ctx_cl.get('hidden_tiers'), dict) else None,
                                )
                            except Exception:
                                vd_cl_box['res'] = None

                        t_cl_vd = threading.Thread(target=_run_cl_vd, daemon=True)
                        t_cl_vd.start()
                        _vd_deadline = time.monotonic() + 4.5
                        while t_cl_vd.is_alive() and time.monotonic() < _vd_deadline:
                            if cancel_event.is_set() or interrupt_state.get('requested'):
                                break
                            t_cl_vd.join(timeout=min(0.2, max(0.01, _vd_deadline - time.monotonic())))
                        if interrupt_state.get('requested'):
                            cut_n_vd = interrupt_state.get('cut_after')
                            if isinstance(cut_n_vd, int) and 0 <= cut_n_vd < len(final_msgs):
                                final_msgs = list(final_msgs[:cut_n_vd + 1])
                                fg_text = scluster.rebuild_foreground_script(final_msgs, None)
                        else:
                            res_cl_vd = vd_cl_box.get('res')
                            if isinstance(res_cl_vd, dict) and res_cl_vd.get('ok') and res_cl_vd.get('accepted'):
                                final_msgs = res_cl_vd['patched_messages']
                                cl_voice_bundle = {
                                    'tier': vd_tier_cl,
                                    'tts_model': vd_tts_model_cl,
                                    'scripts': [
                                        {'idx': idx, 'voice_script': script}
                                        for idx, script in sorted(res_cl_vd['accepted'].items())
                                        if isinstance(idx, int) and 0 <= idx < len(final_msgs)
                                    ],
                                }
                cl_body: dict = {
                    'lease': lease,
                    'cluster_stage1_only': True,
                    'foreground_text': fg_text,
                    'foreground_messages': final_msgs,
                    **({'voice_scripts': cl_voice_bundle} if cl_voice_bundle else {}),
                    'decision': parsed_full.get('decision'),
                    'interrupted': bool(interrupt_state.get('requested')),
                    'conversation_audit': {
                        **base_audit,
                        'completed_at': int(time.time() * 1000),
                    },
                    'timing': {
                        'generation_ms': gen_ms,
                        'settlement_ms': 0,
                        'preflight_ms': 0,
                        'generation_passes': gen_passes,
                        'settlement_passes': 1,
                    },
                }
                cl_res = self._worker_http(
                    f'/api/story/worker/{urllib.parse.quote(key, safe="")}/result',
                    method='POST',
                    body=cl_body,
                    timeout=30,
                )
                _log(f'场次连拍快出完成 (跳过 Stage 2, msgs={len(final_msgs)}, interrupted={bool(interrupt_state.get("requested"))})')
                if isinstance(material.get('session_meta'), dict):
                    sm = material['session_meta']
                    self.live_meta['zone1_flags'] = sm.get('zone1_flags')
                    self.live_meta['injected_refs'] = sm.get('injected_refs') or []
                    self.live_meta['injected_guides'] = sm.get('injected_guides') or []
                    self.live_meta['memory_fps'] = sm.get('memory_fps') or []
                    self.live_meta['state_hashes'] = sm.get('state_hashes')
                    self._merge_privacy_guard(sm.get('privacy_guard'))
                if isinstance(cl_res, dict):
                    self._merge_privacy_guard(cl_res.get('after_privacy_guard'))
                self.live_meta['turn_count'] = int(self.live_meta.get('turn_count') or 0) + 1
                # Do NOT advance last_committed_seq on unsealed cluster beats; keep it aligned with RoundStore ledger.
                tail_hook_cl = build_tail_hook(final_msgs)
                if tail_hook_cl:
                    self._record_tail_hook(tail_hook_cl, task.get('room_actors'))
                self.live_meta['dirty'] = False
                self.last_error = ''
                return cl_res

            if (not resumed_stage2) and bool(interrupt_state.get('requested')):
                raise RuntimeError('__TASK_CANCELLED__')

            # ---- Stage 1.5: Parallel Zero-Block Voice Director ----
            is_silent_seal = bool(
                material.get('cluster_seal')
                or (isinstance(resume_cp, dict) and isinstance(resume_cp.get('cluster_batch'), dict))
            )
            v_ctx = material.get('voice_context') if isinstance(material.get('voice_context'), dict) else {}
            vd_tier = vd.normalize_tier(v_ctx.get('tier'), default='free')
            vd_tts_model = str(v_ctx.get('heroine_model') or 's3-pro-free').strip()
            vd_intimate_active = bool(v_ctx.get('intimate_active'))
            vd_intimate_level = int(v_ctx.get('intimate_level') or 0)
            vd_recent_tags = list(v_ctx.get('recent_repeated_tags') or ())
            vd_desire_tiers = v_ctx.get('desire_tiers') if isinstance(v_ctx.get('desire_tiers'), dict) else None
            vd_depravity_tiers = v_ctx.get('depravity_tiers') if isinstance(v_ctx.get('depravity_tiers'), dict) else None
            vd_shame_tiers = v_ctx.get('shame_tiers') if isinstance(v_ctx.get('shame_tiers'), dict) else None
            vd_orgasm_tiers = v_ctx.get('orgasm_tiers') if isinstance(v_ctx.get('orgasm_tiers'), dict) else None
            vd_wetness_tiers = v_ctx.get('wetness_tiers') if isinstance(v_ctx.get('wetness_tiers'), dict) else None
            vd_creampie_tiers = v_ctx.get('creampie_tiers') if isinstance(v_ctx.get('creampie_tiers'), dict) else None
            vd_body_dev_tiers = v_ctx.get('body_dev_tiers') if isinstance(v_ctx.get('body_dev_tiers'), dict) else None
            vd_stamina_tiers = v_ctx.get('stamina_tiers') if isinstance(v_ctx.get('stamina_tiers'), dict) else None
            vd_control_tiers = v_ctx.get('control_tiers') if isinstance(v_ctx.get('control_tiers'), dict) else None
            vd_vigilance_tiers = v_ctx.get('vigilance_tiers') if isinstance(v_ctx.get('vigilance_tiers'), dict) else None
            vd_item_tiers = v_ctx.get('item_tiers') if isinstance(v_ctx.get('item_tiers'), dict) else None
            vd_cycle_tiers = v_ctx.get('cycle_tiers') if isinstance(v_ctx.get('cycle_tiers'), dict) else None
            vd_hidden_tiers = v_ctx.get('hidden_tiers') if isinstance(v_ctx.get('hidden_tiers'), dict) else None
            vd_custom_rules = v_ctx.get('aux_custom_rules') if isinstance(v_ctx.get('aux_custom_rules'), dict) else None
            vd_channel = resolve_voice_director_channel(self.cfg)
            prev_cp_bundle = (
                resume_cp.get('voice_scripts')
                if (resumed_stage2 and isinstance(resume_cp, dict) and isinstance(resume_cp.get('voice_scripts'), dict))
                else None
            )
            vd_should_run = bool(
                (not is_silent_seal)
                and prev_cp_bundle is None
                and vd_channel.get('ready')
                and vd.should_run_voice_director(
                    vd_channel.get('mode'),
                    tier=vd_tier,
                    messages=final_msgs,
                    intimate_active=vd_intimate_active,
                    desire_tiers=vd_desire_tiers,
                    depravity_tiers=vd_depravity_tiers,
                    shame_tiers=vd_shame_tiers,
                    orgasm_tiers=vd_orgasm_tiers,
                    wetness_tiers=vd_wetness_tiers,
                    creampie_tiers=vd_creampie_tiers,
                    body_dev_tiers=vd_body_dev_tiers,
                    stamina_tiers=vd_stamina_tiers,
                    control_tiers=vd_control_tiers,
                    vigilance_tiers=vd_vigilance_tiers,
                    item_tiers=vd_item_tiers,
                    cycle_tiers=vd_cycle_tiers,
                    hidden_tiers=vd_hidden_tiers,
                )
            )
            if prev_cp_bundle is not None:
                stage1_checkpoint['voice_scripts'] = prev_cp_bundle
            # Silent cluster-seal / interrupt re-settle jobs already played on screen:
            # push empty messages so frontend never jumps back to Beat 1 Line 1 during Stage 2.
            push_preview(
                'settling',
                [] if is_silent_seal else final_msgs,
                stage1_checkpoint,
                voice_director_pending=vd_should_run,
            )

            vd_state: dict = {
                'done': not vd_should_run,
                'status': (
                    'reused_checkpoint' if prev_cp_bundle is not None
                    else ('pending' if vd_should_run else ('skipped_off' if vd_channel.get('mode') == 'off' else 'skipped'))
                ),
                'duration_ms': 0,
                'tier': vd_tier,
                'tts_model': vd_tts_model,
                'bundle': prev_cp_bundle,
                'patched_msgs': final_msgs,
                'current_stage': 'settling',
            }
            vd_thread: threading.Thread | None = None
            if vd_should_run:
                vd_cfg_snap = copy.deepcopy(self.cfg)

                def _run_vd_worker():
                    res_vd = run_voice_director_pass(
                        vd_cfg_snap,
                        final_msgs,
                        tier=vd_tier,
                        tts_model=vd_tts_model,
                        intimate_level=vd_intimate_level,
                        recent_tags=vd_recent_tags,
                        agy_bin=self.agy_bin,
                        custom_rules=vd_custom_rules,
                        desire_tiers=vd_desire_tiers,
                        depravity_tiers=vd_depravity_tiers,
                        shame_tiers=vd_shame_tiers,
                        orgasm_tiers=vd_orgasm_tiers,
                        wetness_tiers=vd_wetness_tiers,
                        creampie_tiers=vd_creampie_tiers,
                        body_dev_tiers=vd_body_dev_tiers,
                        stamina_tiers=vd_stamina_tiers,
                        control_tiers=vd_control_tiers,
                        vigilance_tiers=vd_vigilance_tiers,
                        item_tiers=vd_item_tiers,
                        cycle_tiers=vd_cycle_tiers,
                        hidden_tiers=vd_hidden_tiers,
                    )
                    vd_state['duration_ms'] = int(res_vd.get('duration_ms') or 0)
                    vd_state['status'] = str(res_vd.get('status') or 'error')
                    if res_vd.get('ok') and res_vd.get('accepted'):
                        vd_state['patched_msgs'] = res_vd['patched_messages']
                        vd_state['bundle'] = {
                            'tier': vd_tier,
                            'tts_model': vd_tts_model,
                            'scripts': [
                                {'idx': idx, 'voice_script': script}
                                for idx, script in sorted(res_vd['accepted'].items())
                            ],
                        }
                        stage1_checkpoint['foreground_messages'] = vd_state['patched_msgs']
                        stage1_checkpoint['voice_scripts'] = vd_state['bundle']
                        st = res_vd.get('stats') or {}
                        _log(
                            f'Stage 1.5 语音导演完成 ({vd_state["duration_ms"]}ms, tier={vd_tier}, '
                            f'accepted={st.get("accepted", 0)}/{st.get("targets", 0)}, '
                            f'bytes={st.get("bytes_before", 0)}->{st.get("bytes_after", 0)})'
                        )
                        if not cancel_event.is_set():
                            cur_stg = str(vd_state.get('current_stage') or 'settling')
                            push_preview(cur_stg, vd_state['patched_msgs'], voice_director_pending=False)
                    else:
                        _log(f'Stage 1.5 语音导演回退原句 ({vd_state["status"]}): {res_vd.get("reason") or ""}')
                        if not cancel_event.is_set():
                            cur_stg = str(vd_state.get('current_stage') or 'settling')
                            push_preview(cur_stg, final_msgs, voice_director_pending=False)
                    vd_state['done'] = True

                vd_thread = threading.Thread(target=_run_vd_worker, daemon=True)
                vd_thread.start()

            # ---- Stage 2: Direct Secondary Model Settlement ----
            settle_spec = material.get('settlement_spec') or {}
            settle_system = str(settle_spec.get('system_prompt') or '')
            if not settle_system:
                raise RuntimeError('服务端缺少 settlement_spec.system_prompt')
            # Post-Stage-1 local anchor re-selection against actual foreground prose (eliminates Top-K blind spots).
            refresh_settlement_anchors_post_stage1(settle_spec, fg_text)

            settle_cfg = self.cfg.get('settlement') or {}
            settle_proto = str(settle_cfg.get('protocol') or 'openai').strip().lower()
            think_mode = str(settle_cfg.get('thinking_mode') or 'auto')
            base_agy_settle_model = str(settle_cfg.get('agy_model_id') or 'gemini-4-carbon-low').strip()
            settle_model_id = base_agy_settle_model if settle_proto == 'antigravity' else str(settle_cfg.get('model_id') or '')
            settle_started = time.monotonic()
            last_settle_err = ''
            fg_dec_tail = extract_decision_tail(fg_text)
            try:
                _parsed_dec_check = sc.parse_stream_story(
                    fg_text,
                    allowed_speakers=allowed_speakers,
                    partial=False,
                    allow_missing_decision=True,
                    allow_player_dialogue=allow_player_dlg,
                    max_player_dialogue=max_player_dlg,
                ).get('decision')
            except Exception:
                _parsed_dec_check = None
            fg_dec_missing = (_parsed_dec_check is None)
            base_settle_max_tokens = int(settle_cfg.get('max_tokens') or 4096)
            retry_err_history: list[str] = []
            refusal_hits = 0

            for attempt in range(1, 4):
                if cancel_event.is_set():
                    raise RuntimeError('__TASK_CANCELLED__')
                if 'fallback_decision' in last_settle_err:
                    fg_dec_missing = True
                effective_thinking, eff_max_tokens, stepped_down = resolve_settlement_retry_strategy(
                    think_mode,
                    attempt,
                    last_settle_err,
                    base_max_tokens=base_settle_max_tokens,
                    model_id=settle_model_id,
                    protocol=settle_proto,
                )
                if stepped_down:
                    _log(
                        f'Stage 2 检测到超时/思考耗尽，第 {attempt}/3 次重试自动降级思考档位'
                        f'（thinking=False, max_tokens={eff_max_tokens}）'
                    )
                eff_settle_model = (
                    resolve_agy_settlement_model(base_agy_settle_model, attempt, 'off' if stepped_down else think_mode)
                    if settle_proto == 'antigravity'
                    else settle_model_id
                )
                if attempt > 1:
                    vd_state['current_stage'] = 'settling_retry'
                    push_preview(
                        'settling_retry',
                        [] if is_silent_seal else vd_state['patched_msgs'],
                        voice_director_pending=not vd_state['done'],
                    )
                settle_user_obj = {
                    'context': settle_spec.get('user_context'),
                    'foreground_messages': final_msgs,
                    'foreground_decision_missing': fg_dec_missing,
                }
                if fg_dec_tail:
                    settle_user_obj['foreground_decision_tail'] = fg_dec_tail
                if not final_msgs:
                    settle_user_obj['foreground_script'] = fg_text
                if last_settle_err:
                    settle_user_obj['previous_settlement_error'] = last_settle_err
                    if len(retry_err_history) > 1:
                        settle_user_obj['previous_settlement_errors'] = list(retry_err_history)
                    settle_user_obj['retry_attempt'] = attempt
                settle_user_str = json.dumps(settle_user_obj, ensure_ascii=False)
                settle_user_tail = str(settle_spec.get('user_tail') or '').strip()
                if settle_user_tail:
                    settle_user_str = f'{settle_user_str}\n\n{settle_user_tail}'

                raw_settle = ''
                api_meta: dict = {}
                try:
                    if settle_proto == 'antigravity':
                        raw_settle = self._call_stage2_via_agy(
                            eff_settle_model,
                            settle_system,
                            settle_user_str,
                            save_epoch=str(task.get('save_epoch') or self.live_meta.get('save_epoch') or ''),
                            timeout=float(settle_cfg.get('timeout_seconds') or 120),
                            cancel_event=cancel_event,
                        )
                    else:
                        raw_settle = call_settlement_api(
                            settle_cfg,
                            settle_system,
                            settle_user_str,
                            enable_thinking=effective_thinking,
                            max_tokens_override=eff_max_tokens,
                            meta_out=api_meta,
                        )
                    settlement_obj = normalize_settlement_json(raw_settle)
                except Exception as exc:
                    if str(exc) == '__TASK_CANCELLED__' or cancel_event.is_set():
                        raise RuntimeError('__TASK_CANCELLED__') from exc
                    last_settle_err = str(exc)
                    meta_brief = _format_api_meta_brief(api_meta)
                    dump_rel = _dump_stage2_failure(
                        task_key=key,
                        attempt=attempt,
                        protocol=settle_proto,
                        model_id=eff_settle_model,
                        thinking_enabled=effective_thinking,
                        eff_max_tokens=eff_max_tokens,
                        error_text=last_settle_err,
                        raw_text=raw_settle,
                        api_meta=api_meta,
                        user_payload_len=len(settle_user_str),
                    )
                    diag_suffix_parts: list[str] = []
                    if meta_brief:
                        diag_suffix_parts.append(meta_brief)
                    if dump_rel:
                        diag_suffix_parts.append(f'dump={dump_rel}')
                    diag_suffix = f" [{' | '.join(diag_suffix_parts)}]" if diag_suffix_parts else ''
                    if last_settle_err not in retry_err_history:
                        retry_err_history.append(last_settle_err)
                    _log(f'Stage 2 第 {attempt}/3 次调用失败: {last_settle_err}{diag_suffix}')
                    if settle_proto == 'antigravity':
                        self._close_stage2_session()
                    if '判定=likely_refusal' in last_settle_err:
                        refusal_hits += 1
                        _log(f'Stage 2 疑似触发副模型安全拒答（非截断/语法错，累计 {refusal_hits} 次），不盲目扩容 token')
                        if refusal_hits >= 2:
                            if not bool(task.get('cluster_seal') or material.get('cluster_seal')):
                                self.live_meta['dirty'] = True
                            raise RuntimeError(f'后台结算触发副模型安全拒答（建议切换副模型）：{last_settle_err}{diag_suffix}') from exc
                    if attempt < 3:
                        continue
                    if not bool(task.get('cluster_seal') or material.get('cluster_seal')):
                        self.live_meta['dirty'] = True
                    raise RuntimeError(f'后台结算失败：{last_settle_err}{diag_suffix}') from exc

                settle_ms = max(0, int((time.monotonic() - settle_started) * 1000))
                if vd_thread is not None and vd_thread.is_alive():
                    vd_thread.join(timeout=1.5)
                dual_payload: dict = {
                    'dual_stage_version': 1,
                    'foreground_text': fg_text,
                    'settlement': settlement_obj,
                }
                if isinstance(vd_state.get('bundle'), dict):
                    dual_payload['voice_scripts'] = vd_state['bundle']
                dual_text = json.dumps(dual_payload, ensure_ascii=False)
                submit_body: dict = {
                    'lease': lease,
                    'text': dual_text,
                    'conversation_audit': {
                        **base_audit,
                        'completed_at': int(time.time() * 1000),
                        'settlement_audit': {
                            'function_type': 'SUMMARY',
                            'model_id': eff_settle_model,
                            'fallback': False,
                            'attempts': attempt,
                            'thinking_mode': think_mode,
                            'thinking_enabled': effective_thinking,
                            'duration_ms': settle_ms,
                            'resumed_stage2': resumed_stage2,
                        },
                    },
                    'timing': {
                        'generation_ms': gen_ms,
                        'settlement_ms': settle_ms,
                        'preflight_ms': 0,
                        'generation_passes': gen_passes,
                        'settlement_passes': attempt,
                        'settlement_model_id': eff_settle_model,
                        'voice_director_ms': int(vd_state.get('duration_ms') or 0),
                        'voice_director_tier': str(vd_state.get('tier') or ''),
                        'voice_director_status': str(vd_state.get('status') or ''),
                    },
                }
                if attempt < 3:
                    submit_body['allow_settlement_retry'] = True

                res = self._worker_http(
                    f'/api/story/worker/{urllib.parse.quote(key, safe="")}/result',
                    method='POST',
                    body=submit_body,
                    timeout=30,
                )
                if res.get('retryable_settlement') is True and attempt < 3:
                    last_settle_err = str(res.get('error') or '后台结算校验未通过')
                    if last_settle_err not in retry_err_history:
                        retry_err_history.append(last_settle_err)
                    _log(f'Stage 2 第 {attempt}/3 次服务端退回重试: {last_settle_err}')
                    if settle_proto == 'antigravity':
                        self._close_stage2_session('副模型校验退回，清空会话重试')
                    continue

                res_task = res.get('task') or {}
                status = str(res_task.get('status') or '')
                if status == 'committed':
                    receipt = res_task.get('receipt') or res.get('receipt') or {}
                    seq = receipt.get('state_version')
                    if not isinstance(seq, int):
                        seq = int(material.get('last_committed_sequence') or 0) + 1
                    smeta = material.get('session_meta') or {}
                    is_cluster_seal_commit = bool(
                        task.get('cluster_seal')
                        or material.get('cluster_seal')
                        or (isinstance(resume_cp, dict) and isinstance(resume_cp.get('cluster_batch'), dict))
                    )
                    if not is_cluster_seal_commit:
                        self.live_meta['turn_count'] = int(self.live_meta.get('turn_count') or 0) + 1
                    self.live_meta['last_committed_seq'] = seq
                    if not is_cluster_seal_commit:
                        if 'zone1_flags' in smeta:
                            self.live_meta['zone1_flags'] = smeta['zone1_flags']
                        if isinstance(smeta.get('injected_refs'), list):
                            self.live_meta['injected_refs'] = smeta['injected_refs']
                        if isinstance(smeta.get('injected_guides'), list):
                            self.live_meta['injected_guides'] = smeta['injected_guides']
                        if isinstance(smeta.get('memory_fps'), list):
                            self.live_meta['memory_fps'] = smeta['memory_fps']
                        if isinstance(smeta.get('state_hashes'), dict):
                            self.live_meta['state_hashes'] = smeta['state_hashes']
                        self._merge_privacy_guard(smeta.get('privacy_guard'))
                        self._merge_privacy_guard(res.get('after_privacy_guard'))
                    else:
                        self._merge_privacy_guard(res.get('after_privacy_guard'))
                    tail_hook = build_tail_hook(final_msgs)
                    if tail_hook:
                        after_pg_w = (res.get('after_privacy_guard') or {}).get('witnesses') if isinstance(res.get('after_privacy_guard'), dict) else None
                        th_room = after_pg_w if isinstance(after_pg_w, list) else task.get('room_actors')
                        self._record_tail_hook(tail_hook, th_room)
                    if is_cluster_seal_commit:
                        max_t = max(2, min(30, int(self.cfg['session'].get('max_turns') or 12)))
                        if self.live_meta.get('pending_rollover') or int(self.live_meta.get('turn_count') or 0) >= max_t:
                            self._reset_session('已于落印安全边界完成防漂移切窗', keep_tail_hook=True)
                            self.live_meta['pending_rollover'] = False
                        else:
                            self.live_meta['dirty'] = False
                    else:
                        self.live_meta['dirty'] = bool(resumed_stage2)
                    self.last_error = ''
                    _log(f'回合已提交 committed (seq={seq}, stage1={gen_ms}ms, stage2={settle_ms}ms, cluster_seal={is_cluster_seal_commit})')
                else:
                    is_cluster_seal_fail = bool(task.get('cluster_seal') or material.get('cluster_seal'))
                    if not is_cluster_seal_fail:
                        self.live_meta['dirty'] = True
                    _log(f'回合结束状态={status}' + ('（保持主会话热缓存）' if is_cluster_seal_fail else '，已标记下轮切干净会话'))
                return

        except Exception as exc:
            err_msg = str(exc)
            if not bool(task.get('cluster_seal')):
                self.live_meta['dirty'] = True
            if err_msg == '__TASK_CANCELLED__' or cancel_event.is_set():
                task_cancelled = True
                if interrupt_state.get('requested') and stage1_checkpoint is not None:
                    kept_msgs = list(stage1_checkpoint.get('foreground_messages') or [])
                    cut_n_err = interrupt_state.get('cut_after')
                    if isinstance(cut_n_err, int) and 0 <= cut_n_err < len(kept_msgs):
                        kept_msgs = kept_msgs[:cut_n_err + 1]
                    cut_fg = (
                        scluster.rebuild_foreground_script(kept_msgs, None)
                        if kept_msgs else str(stage1_checkpoint.get('foreground_text') or '')
                    )
                    int_body: dict = {
                        'lease': lease,
                        'interrupt_handled': True,
                        'stage1_only': True,
                        'status': 'interrupted',
                        'foreground_text': cut_fg,
                        'foreground_messages': kept_msgs,
                        'stage1_checkpoint': {
                            **stage1_checkpoint,
                            'foreground_text': cut_fg,
                            'foreground_messages': kept_msgs,
                        },
                        'conversation_audit': {
                            **stage1_checkpoint['base_audit'],
                            'completed_at': int(time.time() * 1000),
                        },
                        'timing': {
                            'generation_ms': int(stage1_checkpoint.get('generation_ms') or 0),
                            'settlement_ms': 0,
                            'preflight_ms': 0,
                            'generation_passes': 1,
                            'settlement_passes': 1,
                        },
                    }
                    try:
                        self._worker_http(
                            f'/api/story/worker/{urllib.parse.quote(key, safe="")}/result',
                            method='POST',
                            body=int_body,
                            timeout=30,
                        )
                        _log(f'任务 {key[:10]} 句中打断后置 Stage 1 截断已上报服务端 (kept={len(kept_msgs)})')
                    except Exception as rep_exc:
                        _log(f'上报句中打断截断结果失败: {rep_exc}')
                    return
                _log(f'任务 {key[:10]} 已随取消请求中止并释放待命')
                return
            low_err = err_msg.lower()
            if any(k in low_err for k in _QUOTA_ERROR_KEYWORDS):
                quota_err_hit = True
            self.last_error = err_msg[:480]
            _log(f'任务 {key[:10]} 执行失败: {err_msg}')
            err_body: dict = {'lease': lease, 'error': err_msg[:500]}
            if stage1_checkpoint is not None:
                err_body['stage1_checkpoint'] = stage1_checkpoint
            try:
                self._worker_http(
                    f'/api/story/worker/{urllib.parse.quote(key, safe="")}/result',
                    method='POST',
                    body=err_body,
                    timeout=15,
                )
            except Exception as rep_exc:
                _log(f'上报失败状态时出错: {rep_exc}')
        finally:
            hb_stop.set()
            if quota_err_hit:
                self.trigger_quota_refresh(
                    force=True,
                    reason='命中额度限制异常',
                    min_cooldown=QUOTA_ERROR_COOLDOWN_SECONDS,
                )
            elif not task_cancelled:
                self.trigger_quota_refresh(force=False, reason='回合结束自动同步')

    def _execute_aux_task(self, aux_task: dict) -> None:
        aux_id = str(aux_task.get('id') or '').strip()
        if not aux_id:
            return
        self._maybe_reload_config()
        target = str(aux_task.get('target') or (self.cfg.get('fusion') or {}).get('target') or 'secondary').strip().lower()
        if target not in ('secondary', 'primary'):
            target = 'secondary'
        sys_prompt = str(aux_task.get('system_prompt') or '')
        user_content = str(aux_task.get('user_content') or '')
        timeout = max(15.0, min(180.0, float(aux_task.get('timeout') or 90.0)))
        attempt = max(1, int(aux_task.get('attempt') or 1))
        kind = str(aux_task.get('kind') or 'item_fusion')
        t0 = time.monotonic()
        try:
            if kind in ('micro_beat', 'phone_reply'):
                ch = resolve_micro_beat_channel(self.cfg)
                if not ch.get('ready'):
                    raise RuntimeError('fast_api_unconfigured')
                proto = str(ch.get('protocol') or 'openai')
                model_id = str(ch.get('model_id') or '').strip()
                if ch.get('kind') == 'antigravity':
                    _log(f'System 1 轻通道[{kind}] -> antigravity/{model_id}')
                    text = call_micro_via_agy_oneshot(
                        self.agy_bin,
                        model_id,
                        sys_prompt,
                        user_content,
                        timeout=max(28.0, float(ch.get('timeout_seconds') or 28.0)),
                        kind=kind,
                    )
                else:
                    eff_cfg = dict(ch.get('api_cfg') or {})
                    mb_max_tok = max(180, min(600, int(ch.get('max_tokens') or 360)))
                    _log(f'System 1 轻通道[{kind}] -> {proto}/{model_id} (thinking=False, max_tokens={mb_max_tok})')
                    text = call_settlement_api(
                        eff_cfg,
                        sys_prompt,
                        user_content,
                        enable_thinking=False,
                        max_tokens_override=mb_max_tok,
                    )
            elif target == 'primary':
                model_id = str((self.cfg.get('primary') or {}).get('model_id') or 'gemini-4-neon-high').strip()
                proto = 'antigravity'
                _log(f'旁路任务[{kind}] 使用主模型 antigravity/{model_id} (attempt={attempt})')
                text = call_fusion_via_agy_oneshot(
                    self.agy_bin,
                    model_id,
                    sys_prompt,
                    user_content,
                    timeout=timeout,
                    kind=kind,
                )
            else:
                scfg = dict(self.cfg.get('settlement') or {})
                proto = str(scfg.get('protocol') or 'openai').strip().lower()
                think_mode = str(scfg.get('thinking_mode') or 'auto').strip().lower()
                if proto == 'antigravity':
                    base_mid = str(scfg.get('agy_model_id') or 'gemini-4-carbon-low').strip()
                    model_id = resolve_agy_settlement_model(base_mid, attempt, think_mode)
                    _log(f'旁路任务[{kind}] 使用副模型 antigravity/{model_id} (attempt={attempt})')
                    text = call_fusion_via_agy_oneshot(
                        self.agy_bin,
                        model_id,
                        sys_prompt,
                        user_content,
                        timeout=timeout,
                        kind=kind,
                    )
                else:
                    model_id = str(scfg.get('model_id') or '').strip()
                    enable_thinking = (think_mode == 'on') or (think_mode == 'auto' and attempt >= 2)
                    scfg['timeout_seconds'] = min(int(timeout), int(scfg.get('timeout_seconds') or 120))
                    _log(f'旁路任务[{kind}] 使用副模型 {proto}/{model_id} (attempt={attempt})')
                    aux_max_tokens = (
                        max(8192, int(scfg.get('max_tokens') or 4096))
                        if (enable_thinking or _is_reasoning_model_id(model_id))
                        else max(2048, min(4096, int(scfg.get('max_tokens') or 2048)))
                    )
                    text = call_settlement_api(
                        scfg,
                        sys_prompt,
                        user_content,
                        enable_thinking=enable_thinking,
                        max_tokens_override=aux_max_tokens,
                    )
            dur_ms = max(1, int((time.monotonic() - t0) * 1000))
            _log(f'旁路任务[{kind}] 完成 ({dur_ms}ms, {proto}/{model_id})')
            self._worker_http(
                f'/api/story/worker/aux/{urllib.parse.quote(aux_id, safe="")}/result',
                method='POST',
                body={
                    'text': text,
                    'model_id': model_id,
                    'protocol': proto,
                    'target': target,
                    'duration_ms': dur_ms,
                },
                timeout=15,
            )
        except Exception as exc:
            err_msg = str(exc)[:480]
            _log(f'旁路任务[{kind}] 失败: {err_msg}')
            try:
                self._worker_http(
                    f'/api/story/worker/aux/{urllib.parse.quote(aux_id, safe="")}/result',
                    method='POST',
                    body={'error': err_msg, 'target': target},
                    timeout=15,
                )
            except Exception as rep_exc:
                _log(f'上报旁路任务失败结果出错: {rep_exc}')

    def run_forever(self) -> None:
        scfg = self.cfg.get('settlement') or {}
        s_proto = str(scfg.get('protocol') or 'openai').strip().lower()
        s_disp = (
            f'antigravity/{scfg.get("agy_model_id") or "gemini-4-carbon-low"}'
            if s_proto == 'antigravity'
            else (scfg.get('model_id') or '(未配置)')
        )
        f_target = str((self.cfg.get('fusion') or {}).get('target') or 'secondary')
        _log(
            f'启动完成 | server={self.cfg["server_url"]} '
            f'| 主模型={self.cfg["primary"]["model_id"]} '
            f'| project_rules={self.cfg["primary"].get("include_project_rules")} '
            f'| 副模型={s_disp} '
            f'| 融合模型={f_target}'
        )
        if s_proto != 'antigravity' and (not scfg.get('api_key') or not scfg.get('model_id')):
            _log('提醒：agy_worker_config.json 中尚未填写副模型 settlement.api_key / model_id，请在网页或配置文件中补齐，或将副模型切换为 antigravity！')

        self.trigger_quota_refresh(force=False, reason='Worker 启动初始化')

        while not self.stop_event.is_set():
            try:
                self.report_control()
                if self.last_error:
                    # 轮询已恢复正常通信，清除瞬态错误，避免永久误判桥接未连接
                    self.last_error = ''
                    self.report_control(allow_commands=False)
                if not self.paused:
                    # 1. Prioritize lightweight auxiliary tasks (e.g., seamless AI item fusion)
                    try:
                        aux_claimed = self._worker_http(
                            '/api/story/worker/aux/claim',
                            method='POST',
                            body={},
                            timeout=10,
                        )
                        aux_task = aux_claimed.get('aux_task') if isinstance(aux_claimed, dict) else None
                    except Exception:
                        aux_task = None
                    if aux_task:
                        self._execute_aux_task(aux_task)
                        continue

                    # 2. Claim formal story interaction turn
                    claimed = self._worker_http(
                        '/api/story/worker/claim',
                        method='POST',
                        body={'model': self._model_descriptor()},
                        timeout=15,
                    )
                    task = claimed.get('task') if isinstance(claimed, dict) else None
                    if task:
                        if task.get('entry_mode') != 'live_interaction':
                            self._worker_http(
                                f'/api/story/worker/{urllib.parse.quote(task["request_id"], safe="")}/result',
                                method='POST',
                                body={'lease': task['lease'], 'error': 'agy_story_worker 仅处理正式 live_interaction 任务'},
                                timeout=10,
                            )
                            continue
                        self.busy = True
                        self.report_control()
                        try:
                            self._execute_live_task(task)
                        finally:
                            self.busy = False
                            self.report_control()
                        continue

                wait_res = self._worker_http(
                    f'/api/story/worker/wait?since={self.worker_seq}&timeout=20&runner=agy',
                    method='GET',
                    timeout=30,
                )
                if isinstance(wait_res, dict) and isinstance(wait_res.get('seq'), int):
                    self.worker_seq = wait_res['seq']
            except KeyboardInterrupt:
                break
            except Exception as exc:
                self.last_error = str(exc)[:480]
                _log(f'轮询等待重试 (3s): {exc}')
                self.stop_event.wait(3.0)

        self.shutdown()

    def shutdown(self) -> None:
        self.stop_event.set()
        if self.session is not None:
            self.session.close()
            self.session = None
        self._close_stage2_session()
        _log('Worker 已安全退出。')


def run_self_check(config_path: Path) -> int:
    cfg = load_config(config_path)
    ok = True
    print('=== 1. 检查本地故事服务 ===')
    try:
        info = _http_json(f"{cfg['server_url']}/api/story/bridge-info", method='GET', timeout=5)
        print(f'  [OK] 服务在线: {cfg["server_url"]} (token_len={len(str(info.get("token") or ""))})')
    except Exception as exc:
        print(f'  [WARN] 服务未启动或不可达 ({cfg["server_url"]}): {exc}')

    print('=== 2. 检查 agy 主模型隔离注入与流式输出 ===')
    try:
        z0 = '测试规则：收到测试指令时，直接输出两行剧本文本。'
        z1 = '当前场景：书房。在场人物：沈知韫。'
        overflow, stats = prepare_stage1_rules(
            z0,
            z1,
            include_project_rules=bool(cfg['primary'].get('include_project_rules', True)),
            exclude_patterns=cfg['primary'].get('project_rule_exclude'),
            chunk_bytes=int(cfg['primary'].get('rule_chunk_bytes') or 20000),
            rules_token_budget=int(cfg['primary'].get('rules_token_budget') or 18500),
        )
        print(f'  [OK] 规则分片装配成功: {stats}, overflow={len(overflow)} chars')
        sess = AgyPersistentSession(
            agy_bin=str(cfg['primary'].get('agy_bin') or 'agy'),
            model_id=str(cfg['primary'].get('model_id') or 'gemini-4-neon-high'),
        )
        try:
            sess.start()
            res = sess.send_turn(
                '【自检】不要调用任何工具，直接按格式输出两行：\n[N]窗外雨声渐歇。\n[D:沈知韫]准备好了吗？',
                timeout=60,
            )
            preview = res['text'].strip().replace('\n', ' / ')[:140]
            print(f'  [OK] agy 流式返回成功 ({res["duration_ms"]}ms): {preview}')
        finally:
            sess.close()
    except Exception as exc:
        ok = False
        print(f'  [FAIL] agy 自检失败: {exc}')

    print('=== 3. 检查副模型独立 API ===')
    scfg = cfg.get('settlement') or {}
    if not scfg.get('api_key') or not scfg.get('model_id'):
        print('  [WARN] 尚未填写 agy_worker_config.json 中的 settlement.api_key / settlement.model_id，跳过副模型连通测试')
    else:
        try:
            raw = call_settlement_api(
                scfg,
                'You are a JSON echo validator. Return ONLY valid JSON: {"ok": true}',
                'Return {"ok": true}',
                enable_thinking=False,
            )
            obj = normalize_settlement_json(raw)
            print(f'  [OK] 副模型 API 连通正常 ({scfg["protocol"]} / {scfg["model_id"]}): {obj}')
        except Exception as exc:
            ok = False
            print(f'  [FAIL] 副模型 API 连通失败: {exc}')
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description='Antigravity CLI + 独立副模型 API 故事 Worker')
    parser.add_argument('--config', default=str(DEFAULT_CONFIG_PATH), help='配置文件路径（默认 agy_worker_config.json）')
    parser.add_argument('--check', action='store_true', help='仅执行环境、agy 流式与副模型连通性自检')
    args = parser.parse_args()
    cfg_path = Path(args.config).expanduser().resolve()

    if args.check:
        return run_self_check(cfg_path)

    lock_fp = acquire_single_instance_lock()
    try:
        worker = AgyStoryWorker(cfg_path)

        def _handle_sig(_signum, _frame):
            worker.stop_event.set()

        signal.signal(signal.SIGINT, _handle_sig)
        signal.signal(signal.SIGTERM, _handle_sig)
        worker.run_forever()
    finally:
        try:
            lock_fp.close()
        except Exception:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

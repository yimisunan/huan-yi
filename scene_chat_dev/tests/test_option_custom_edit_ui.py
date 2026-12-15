from pathlib import Path
import json
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def test_option_custom_edit_markup_and_styles():
    html = (ROOT / 'main_template.html').read_text(encoding='utf-8')
    css = (ROOT / 'story_client.css').read_text(encoding='utf-8')
    js = (ROOT / 'story_client.js').read_text(encoding='utf-8')

    for marker in ('id="inlineOptionEditBar"', 'id="sheetOptionEditBar"'):
        assert marker in html, f'missing HTML container: {marker}'

    for marker in (
        '.option-aside',
        '.option-edit-btn',
        '.option-edit-bar',
        '.option-edit-pill',
        '.story-option.is-editing',
        'html[data-theme="ivory"] .option-edit-btn',
        'html[data-theme="neon"] .story-option .option-aside',
    ):
        assert marker in css, f'missing CSS rule: {marker}'

    for marker in (
        'function cleanOptionDisplayText',
        'function sameOptionOperation',
        'function resolveComposerSubmissionMeta',
        'function loadOptionForCustomEdit',
        'function renderOptionEditBars',
        'editBtn.dataset.editOption = opt.id',
        "e.target.closest?.('.option-edit-btn')",
    ):
        assert marker in js, f'missing JS helper/hook: {marker}'


def test_option_custom_edit_js_syntax_and_submission_resolution():
    js_path = ROOT / 'story_client.js'
    syntax = subprocess.run(['node', '--check', str(js_path)], capture_output=True, text=True)
    assert syntax.returncode == 0, syntax.stderr

    src = js_path.read_text(encoding='utf-8')
    start = src.index('  function cleanOptionDisplayText(rawText)')
    end = src.index('  function applyOptionBaseOperation(optOp)')
    snippet = src[start:end]

    harness = f"""
const PURE_RECOVERY_RE = /^使用道具[:：]/;
const COSTS = {{ A: 2, B: 5, C: 8 }};
let curSegId = 'seg-1';
let customOptionBase = null;
let pendingItemAttachment = null;
let snapshot = {{ world: {{}} }};
function current() {{ return {{ id: curSegId }}; }}
function optionCost(id) {{ return COSTS[id] || 0; }}
function customReserveCost() {{ return 8; }}

{snippet}

const results = {{}};

// 1. Display text cleaning strips redundant stamina tags
results.cleaned = cleanOptionDisplayText('（2体力）顺势接过茶杯轻声应下（2体力）');

// 2. Unmodified option A preserves optionId A & exact A-tier cost
customOptionBase = {{
  segmentId: 'seg-1',
  id: 'A',
  originalText: '（2体力）顺势接过茶杯轻声应下',
  displayText: '顺势接过茶杯轻声应下',
  operation: null
}};
pendingItemAttachment = null;
results.unmodifiedA = resolveComposerSubmissionMeta('顺势接过茶杯轻声应下', null);

// 3. Adding content switches to CUSTOM with reserve cost
results.addedA = resolveComposerSubmissionMeta('顺势接过茶杯轻声应下，顺手多问一句昨晚的事', null);

// 4. Reducing content switches to CUSTOM
results.reducedA = resolveComposerSubmissionMeta('接过茶杯应下', null);

// 5. Unmodified move option preserves optionId B & move_player operation
customOptionBase = {{
  segmentId: 'seg-1',
  id: 'B',
  originalText: '借口去厨房看看汤火',
  displayText: '借口去厨房看看汤火',
  operation: {{ code: 'move_player', destination: '主宅厨房' }}
}};
const moveAttach = {{
  operation: {{ code: 'move_player', destination: '主宅厨房' }},
  label: '📍 本轮转场 → 主宅厨房',
  defaultAction: '前往主宅厨房',
  items: null,
  fromOptionEdit: true
}};
results.unmodifiedMoveB = resolveComposerSubmissionMeta('借口去厨房看看汤火', moveAttach);

// 6. Keeping text but dropping move attachment switches to CUSTOM without move op
results.droppedMoveB = resolveComposerSubmissionMeta('借口去厨房看看汤火', null);

// 7. Modifying text while keeping move attachment submits CUSTOM WITH move_player op
results.editedMoveB = resolveComposerSubmissionMeta('借口去厨房看看汤火，顺道带两块点心', moveAttach);

// 8. Segment change invalidates stale customOptionBase
curSegId = 'seg-2';
results.staleSeg = resolveComposerSubmissionMeta('借口去厨房看看汤火', moveAttach);

console.log(JSON.stringify(results));
"""
    proc = subprocess.run(['node', '-e', harness], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)

    assert data['cleaned'] == '顺势接过茶杯轻声应下'

    assert data['unmodifiedA']['isUnmodified'] is True
    assert data['unmodifiedA']['optionId'] == 'A'
    assert data['unmodifiedA']['submitText'] == '（2体力）顺势接过茶杯轻声应下'
    assert data['unmodifiedA']['cost'] == 2

    assert data['addedA']['isUnmodified'] is False
    assert data['addedA']['optionId'] == 'CUSTOM'
    assert data['addedA']['submitText'] == '顺势接过茶杯轻声应下，顺手多问一句昨晚的事'
    assert data['addedA']['cost'] == 8

    assert data['reducedA']['isUnmodified'] is False
    assert data['reducedA']['optionId'] == 'CUSTOM'
    assert data['reducedA']['submitText'] == '接过茶杯应下'

    assert data['unmodifiedMoveB']['isUnmodified'] is True
    assert data['unmodifiedMoveB']['optionId'] == 'B'
    assert data['unmodifiedMoveB']['cost'] == 5
    assert data['unmodifiedMoveB']['submitOp'] == {'code': 'move_player', 'destination': '主宅厨房'}

    assert data['droppedMoveB']['isUnmodified'] is False
    assert data['droppedMoveB']['optionId'] == 'CUSTOM'
    assert data['droppedMoveB']['submitOp'] is None

    assert data['editedMoveB']['isUnmodified'] is False
    assert data['editedMoveB']['optionId'] == 'CUSTOM'
    assert data['editedMoveB']['submitOp'] == {'code': 'move_player', 'destination': '主宅厨房'}

    assert data['staleSeg']['base'] is None
    assert data['staleSeg']['optionId'] == 'CUSTOM'


if __name__ == '__main__':
    test_option_custom_edit_markup_and_styles()
    test_option_custom_edit_js_syntax_and_submission_resolution()
    print('test_option_custom_edit_ui: OK')

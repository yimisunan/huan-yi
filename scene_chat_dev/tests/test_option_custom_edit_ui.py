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
{next(line for line in src.splitlines() if 'const PURE_PAUSE_RE =' in line)}
{next(line for line in src.splitlines() if 'const PURE_RECOVERY_RE =' in line)}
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


def test_wardrobe_return_and_batch_cancel():
    harness = r"""
const assert = require('node:assert/strict');
const src = require('node:fs').readFileSync(0, 'utf8');
function part(start,end) {const i=src.indexOf('  function '+start+'(');const j=src.indexOf(end,i+1);assert(i>0&&j>i);return src.slice(i,j);}
let cache={epoch:'one'}, shopEntryContext, pendingItemAttachment, selectedChar='沈知韫', wardrobeSelectedSlot={}, rosterFoldOpenState={}, lastHub, confirmResult, bagPickerState=null, snapshot={world:{items:[{id:'a',quantity:1},{id:'b',quantity:1}]}};
const input={value:''}, worldContent={scrollTop:0}, $=id=>({input,worldContent})[id];
const requestAnimationFrame=f=>f(), renderSheetAttachBar=()=>{}, save=()=>{}, syncDraftInputs=v=>input.value=v, openHub=(...args)=>lastHub=args, leaveWardrobeShop=()=>shopEntryContext=null, window={confirm:()=>confirmResult}, openComposerSheet=()=>{}, renderWorld=()=>{}, controls=()=>{}, toast=()=>{};
const [go,attach]=eval(`(function(){${part('returnFromShopContext','  async function directUnequipWardrobe')}${part('buildCombinedDefaultAction','  async function handleShopUpdatedEvent')} return [returnFromShopContext,attachOperationToComposer];})()`);
const ctx={epoch:'one',returnHeroine:'徐念薇',returnSlot:'waist_hand',returnScrollTop:123,savedComposerText:'画稿先放这儿',savedAttachment:{label:'原动作',operation:{code:'equip_wardrobe'}}};
for(const replace of [false,true]){
  input.value='新内容';pendingItemAttachment={label:'新动作'};shopEntryContext=ctx;confirmResult=replace;go();
  assert.equal(input.value,replace?ctx.savedComposerText:'新内容');assert.equal(pendingItemAttachment.label,replace?'原动作':'新动作');assert.deepEqual(lastHub,['roster','徐念薇']);assert.equal(worldContent.scrollTop,123);assert.equal(rosterFoldOpenState['徐念薇:wardrobe'],true);
}
shopEntryContext={...ctx,epoch:'old'};input.value='新档';pendingItemAttachment=null;go();assert.equal(input.value,'新档');assert.equal(pendingItemAttachment,null);
const op=id=>({operation:{code:'transfer_item',item_id:id},label:id,defaultAction:id});
pendingItemAttachment={...op('a'),items:[op('a')]};const original=pendingItemAttachment;confirmResult=false;attach(op('b'));assert.equal(pendingItemAttachment,original);assert.equal(input.value,'新档');confirmResult=true;attach(op('b'));assert.equal(pendingItemAttachment.items.length,2);assert.equal(pendingItemAttachment.operation.code,'batch_item_actions');
"""
    subprocess.run(['node', '-e', harness], input=(ROOT / 'story_client.js').read_text(encoding='utf-8'),
                   text=True, check=True)


if __name__ == '__main__':
    test_option_custom_edit_markup_and_styles()
    test_option_custom_edit_js_syntax_and_submission_resolution()
    test_wardrobe_return_and_batch_cancel()
    print('test_option_custom_edit_ui: OK')

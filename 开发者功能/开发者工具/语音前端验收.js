/* 定向验收：模拟网络与音频资源，检查取消、超时、资源上限和管理页离线初始化。 */
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert').strict;
const root = path.resolve(__dirname, '..', '..');
const clientSource = fs.readFileSync(path.join(root, 'voice_client.js'), 'utf8');
const managerSource = fs.readFileSync(path.join(root, 'voice_manager.html'), 'utf8').match(/<script>([\s\S]*?)<\/script>/)[1];
function deferred() {
    let resolve, reject;
    const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
    return { promise, resolve, reject };
}
function response(body, status = 200, type = 'application/json') {
    return { ok: status >= 200 && status < 300, status,
        headers: { get: () => type }, json: async () => body, blob: async () => new Blob([body], { type }) };
}
const tick = () => new Promise(resolve => setImmediate(resolve));
function makeContext(fetcher) {
    let sequence = 0;
    const revoked = [];
    const context = vm.createContext({ console, setTimeout, clearTimeout, AbortController, DOMException, Blob,
        URL: { createObjectURL: () => 'blob:test-' + (++sequence), revokeObjectURL: url => revoked.push(url) },
        fetch: fetcher, globalThis: null });
    context.globalThis = context;
    vm.runInContext(clientSource, context);
    return { context, client: context.VoiceClient, revoked };
}
async function run() {
    let pending = [];
    const { client, revoked, context } = makeContext((url, options) => new Promise((resolve, reject) => {
        pending.push({ resolve, reject, signal: options.signal });
        options.signal.addEventListener('abort', () => reject(new DOMException('cancelled', 'AbortError')), { once: true });
    }));
    const body = client.buildPayload('[whispers] 测试', { voice: 'fish:test', temperature: 0, volume: 0, min_chunk_length: 0, tts_model: 's2.1-pro-free' });
    assert.equal(body.temperature, 0); assert.equal(body.volume, 0); assert.equal(body.min_chunk_length, 0);
    assert.equal(body.text, '[whispers] 测试'); assert.equal(body.tts_model, 's2.1-pro-free');
    const first = client.requestAudio(body, { channel: 'test' }).catch(error => error);
    const second = client.requestAudio(body, { channel: 'test' });
    assert.equal(pending[0].signal.aborted, true);
    pending[1].resolve(response('audio', 200, 'audio/mpeg'));
    assert.equal((await first).name, 'AbortError'); assert.equal((await second).size, 5);
    const timeout = await client.requestAudio(body, { channel: 'timeout', timeoutMs: 5 }).catch(error => error);
    assert.equal(timeout.name, 'TimeoutError');
    const failure = client.requestAudio(body, { channel: 'failure' }).catch(error => error);
    pending[pending.length - 1].resolve(response({ error: '配置读取失败，原文件已保留。' }, 503));
    assert.match((await failure).message, /原文件已保留/);
    const store = new client.AudioUrlStore(3, 12);
    const pinned = store.add(new Blob(['1234'])); store.pin(pinned);
    for (let i = 0; i < 20; i++) store.add(new Blob(['1234']));
    assert.ok(store.entries.size <= 3); assert.ok(store.bytes <= 12); assert.ok(store.has(pinned));
    assert.ok(revoked.length >= 18); store.clear(); assert.equal(store.entries.size, 0);
    console.log('PASS shared client: payload, cancellation, timeout, error feedback, bounded URL release');

    const remote = deferred();
    const saved = deferred();
    const elements = new Map();
    function element(id) {
        if (!elements.has(id)) elements.set(id, { textContent: '', disabled: false, classList: { toggle() {} }, replaceChildren() {}, append() {} });
        return elements.get(id);
    }
    const config = { __settings__: { fish_tts_model: 's2.1-pro' }, 旁白: { voice: 'fish:sample', tts_model: 's2.1-pro-free', temperature: 0.58 }, default: { voice: 'fish:' } };
    const manager = makeContext((url, options = {}) => {
        if (url === '/api/config' && options.method === 'POST') return saved.promise;
        if (url === '/api/config') return Promise.resolve(response(config));
        if (url === '/api/voices' || url === '/api/edge_voices') return remote.promise;
        return Promise.resolve(response({ items: [] }));
    }).context;
    manager.window = manager;
    manager.addEventListener = () => {};
    manager.document = { getElementById: element, querySelectorAll: () => [], querySelector: () => null, activeElement: null,
        createElement: () => ({ append() {}, classList: { toggle() {} } }) };
    manager.alert = () => {}; manager.confirm = () => false;
    vm.runInContext(managerSource, manager);
    vm.runInContext('var renders=0; renderEditor=()=>{renders++;updateSaveState();}; refreshEditorPreservingDraft=()=>{};', manager);
    await tick();
    assert.equal(vm.runInContext('configReady', manager), true);
    assert.equal(vm.runInContext('renders', manager), 1);
    assert.equal(element('save-all-button').disabled, false);
    remote.resolve(response({ voices: [] })); await tick();
    const saving = vm.runInContext('configData["旁白"].speed=0.9; saveAllConfig();', manager);
    saved.resolve(response({ error: '存储不可写' }, 503)); await saving;
    assert.equal(vm.runInContext('isDirty()', manager), true);
    assert.match(element('manager-status').textContent, /存储不可写/);
    console.log('PASS manager: local config renders while remote pending; failed save remains dirty');

    const sentHeaders = [];
    const csrfCtx = makeContext((url, options = {}) => {
        sentHeaders.push({ url, method: options.method || 'GET', headers: options.headers || {}, body: options.body || '' });
        if (url === '/api/fish_key' && options.method === 'POST') return Promise.resolve(response({ ok: true, configured: true, masked: 'sk-****1234' }));
        if (url === '/api/fish_key' && options.method === 'DELETE') return Promise.resolve(response({ ok: true, configured: false }));
        if (url === '/api/voice_tier' && options.method === 'POST') return Promise.resolve(response({ ok: true, voice_tier: 'pro' }));
        if (url === '/api/voice_routing' && options.method === 'POST') return Promise.resolve(response({ status: 'success', routing: { protagonist_voice_enabled: true, action_voice_mode: 'separate', action_voice_scope: 'all' } }));
        return Promise.resolve(response({ configured: false }));
    });
    const defaultPayload = csrfCtx.client.buildPayload('测试文本', { voice: 'fish:abc' }, {}, '', '沈知韫');
    assert.equal(defaultPayload.tts_model, 's3-pro-free');
    assert.equal(defaultPayload.speaker, '沈知韫');
    assert.equal(defaultPayload.language, 'zh-CN');
    assert.equal(defaultPayload.latency, 'balanced');
    assert.equal(defaultPayload.chunk_length, 180);
    assert.equal(defaultPayload.quality_guard, true);
    await csrfCtx.client.saveFishKey('test-key-12345678', false);
    await csrfCtx.client.setVoiceTier('pro');
    await csrfCtx.client.setVoiceRouting({ protagonist_voice_enabled: true, action_voice_mode: 'separate', action_voice_scope: 'all' });
    await csrfCtx.client.prefetchBatch([{ text: '预热测试', speaker: '沈知韫' }]);
    await csrfCtx.client.clearFishKey();
    assert.ok(sentHeaders.some(r => r.url === '/api/voice_routing' && r.headers['X-Voice-Client'] === '1'), 'setVoiceRouting must hit /api/voice_routing with X-Voice-Client');
    assert.ok(sentHeaders.some(r => r.url === '/api/tts/prefetch' && r.headers['X-Voice-Client'] === '1'), 'prefetchBatch must hit /api/tts/prefetch with X-Voice-Client');
    assert.ok(sentHeaders.every(r => r.headers['X-Voice-Client'] === '1'), 'X-Voice-Client header required on all key/tier/routing/prefetch calls');
    console.log('PASS voice_client: s2.1-pro-free + balanced/180 default, prefetchBatch, speaker passthrough, key/tier/routing APIs & X-Voice-Client');

    const storySource = fs.readFileSync(path.join(root, 'story_client.js'), 'utf8');
    const stripFn = storySource.match(/function stripVoiceTags\([\s\S]*?\n  \}/)[0];
    const allowBlock = storySource.match(/const VOICED_SPEAKERS = [\s\S]*?function resolveEffectiveVoiceCfg\([\s\S]*?\n  \}/)[0];
    const whisperFn = storySource.match(/function isWhisperLine\([\s\S]*?\n  \}/)[0];
    const storyCtx = vm.createContext({});
    vm.runInContext(stripFn + '\n' + allowBlock + '\n' + whisperFn, storyCtx);
    // Default (no voiceConfigCache): narration->旁白, heroines->speaker, action(heroines+徐志北)->旁白, 徐志北 dialogue->''
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'narration', speaker: '', text: '雨停了。' }), '旁白');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'dialogue', speaker: '沈知韫', text: '过来。' }), '沈知韫');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'dialogue', speaker: '苏婉青', text: '先坐吧。' }), '苏婉青');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'dialogue', speaker: '徐念薇', text: '进来。' }), '徐念薇');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'action', speaker: '沈知韫', text: '她放下笔。' }), '旁白');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'dialogue', speaker: '徐志北', text: '怎么了？' }), '');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'action', speaker: '徐志北', text: '他走近一步。' }), '旁白');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'dialogue', speaker: '徐承邺', text: '妈！' }), '');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'action', speaker: '徐承邺', text: '他推开门。' }), '');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'dialogue', speaker: '顾律师', text: '沈董您好。' }), '');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'action', speaker: '主宅管家', text: '他轻敲房门。' }), '');

    // Protagonist voice enabled + bound vs unbound vs isPlayerInput guard
    const cfgProtagBound = {
        __settings__: { protagonist_voice_enabled: true, action_voice_mode: 'separate', action_voice_scope: 'all' },
        旁白: { voice: 'fish:narr123', speed: 0.94 },
        动作: { voice: '', speed: 1.03, volume: -1.5 },
        徐志北: { voice: 'edge:zh-CN-YunxiNeural', rate: '-2%' }
    };
    const cfgProtagUnbound = {
        __settings__: { protagonist_voice_enabled: true, action_voice_mode: 'muted', action_voice_scope: 'heroines' },
        旁白: { voice: 'edge:zh-CN-YunyangNeural' },
        动作: { voice: '', speed: 1.03, volume: -1.5 },
        徐志北: { voice: 'fish:' }
    };
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'dialogue', speaker: '徐志北', text: '妈，我回来了。' }, cfgProtagBound), '徐志北');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'dialogue', speaker: '徐志北', text: '玩家输入气泡', isPlayerInput: true }, cfgProtagBound), '');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'action', speaker: '徐志北', text: '玩家动作气泡', isPlayerInput: true }, cfgProtagBound), '');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'action', speaker: '沈知韫', text: '她放下笔。' }, cfgProtagBound), '动作');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'action', speaker: '徐志北', text: '你接过茶杯。' }, cfgProtagBound), '动作');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'dialogue', speaker: '徐志北', text: '未绑定音色不发声' }, cfgProtagUnbound), '');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'action', speaker: '沈知韫', text: '动作静音模式' }, cfgProtagUnbound), '');
    assert.equal(storyCtx.resolveVoiceSpeaker({ kind: 'action', speaker: '徐志北', text: '仅三女主范围' }, { __settings__: { action_voice_mode: 'separate', action_voice_scope: 'heroines' } }), '');
    // Inherit narrator voice (Fish & Edge) for 动作 when voice is empty
    const effActionFish = storyCtx.resolveEffectiveVoiceCfg('动作', cfgProtagBound);
    assert.equal(effActionFish.voice, 'fish:narr123');
    assert.equal(effActionFish.speed, 1.03);
    assert.equal(effActionFish.volume, -1.5);
    const effActionEdge = storyCtx.resolveEffectiveVoiceCfg('动作', cfgProtagUnbound);
    assert.equal(effActionEdge.voice, 'edge:zh-CN-YunyangNeural');
    assert.equal(effActionEdge.rate, '+0%');
    assert.equal(effActionEdge.volume, '-10%');

    // Voice manager preserves voice_ids on Edge<->Fish toggle & sorts pages canonically
    const mgrTest = makeContext(() => Promise.resolve(response({}))).context;
    mgrTest.window = mgrTest; mgrTest.addEventListener = () => {};
    mgrTest.document = { getElementById: () => ({ textContent: '', disabled: false, classList: { toggle() {} }, replaceChildren() {}, append() {} }), querySelectorAll: () => [], querySelector: () => null, activeElement: null, createElement: () => ({ append() {}, classList: { toggle() {} } }) };
    mgrTest.alert = () => {}; mgrTest.confirm = () => false;
    vm.runInContext(managerSource, mgrTest);
    vm.runInContext('renderEditor = () => {}; updateSaveState = () => {};', mgrTest);
    vm.runInContext(`
        configData = {
            __settings__: { fish_tts_model: 's2.1-pro-free' },
            徐志北: { voice: 'fish:male111111111111111111111111', voice_ids: ['male111111111111111111111111'], tts_model: 's2.1-pro-free' },
            苏婉青: { voice: 'fish:su1' },
            动作: { voice: '', voice_ids: [], tts_model: 's2.1-pro-free' },
            沈知韫: { voice: 'fish:shen1' },
            旁白: { voice: 'fish:narr111111111111111111111111', voice_ids: ['narr111111111111111111111111'], tts_model: 's2.1-pro-free' },
            徐念薇: { voice: 'fish:wei1' },
            default: { voice: 'fish:' }
        };
    `, mgrTest);
    assert.deepEqual(Array.from(vm.runInContext('editablePageNames()', mgrTest)), ['旁白', '动作', '沈知韫', '苏婉青', '徐念薇', '徐志北']);
    vm.runInContext("switchRoleToEdge('徐志北'); switchRoleToFishFree('徐志北');", mgrTest);
    assert.deepEqual(Array.from(vm.runInContext("configData['徐志北'].voice_ids", mgrTest)), ['male111111111111111111111111']);
    assert.equal(vm.runInContext("sanitizeConfigForSave(configData)['动作'].voice", mgrTest), '');

    assert.equal(
        storyCtx.stripVoiceTags('沈知<|phoneme_start|>yun4<|phoneme_end|>韫[low restrained voice]<whisper>低声</whisper><chinese>问好</chinese>'),
        '沈知韫低声问好'
    );
    assert.equal(storyCtx.isWhisperLine('<whisper>别出声</whisper>'), true);
    assert.equal(storyCtx.isWhisperLine('[低声] 过来'), true);
    assert.equal(storyCtx.isWhisperLine('普通对话'), false);
    assert.match(storySource, /name === '苏婉青' && loc === '市中心顶层公寓'/);
    assert.match(storySource, /name === '沈知韫' \|\| name === '徐念薇'.*loc === '徐家主宅'/);
    assert.match(storySource, /3:\s*'目击锁定'.*4:\s*'实锤'/);
    assert.match(storySource, /=== '徐家主宅'/);
    const mainHtml = fs.readFileSync(path.join(root, 'main_template.html'), 'utf8');
    assert.equal((mainHtml.match(/<\/html>/gi) || []).length, 1, 'main_template.html should have exactly one closing </html>');
    assert.ok(!mainHtml.includes('id="commitDialog"'), 'legacy #commitDialog modal must be removed');
    assert.ok(mainHtml.includes('id="inkCommitDock"'), '#inkCommitDock container must exist inside #stream');

    // Verify free-form English & Chinese Drama 3 director cues (up to 180 chars) are hidden from dialogue display (zero screen leak)
    const classifyFn = storySource.match(/function classifyVoiceTag\([\s\S]*?\n  \}/)[0];
    const zhReBlock = storySource.match(/const ZH_VOICE_TAG_TOKEN_RE = [\s\S]*?function isFishBracketTag\([\s\S]*?\n  \}/)[0];
    vm.runInContext(classifyFn + '\n' + zhReBlock, storyCtx);
    assert.equal(storyCtx.isFishBracketTag('像在强忍眼泪，却努力笑着', 'dialogue'), true);
    assert.equal(storyCtx.isFishBracketTag('声音发沉，带着点冷淡的提醒', 'dialogue'), true);
    assert.equal(
        storyCtx.isFishBracketTag('icy boardroom control, clipped pacing, holding back a sharp sigh before dropping her voice into an intimate warning', 'dialogue'),
        true
    );
    assert.equal(storyCtx.isFishBracketTag('MOVE:公司', 'dialogue'), false);
    assert.equal(storyCtx.isFishBracketTag('ITEM-001', 'dialogue'), false);
    assert.equal(storyCtx.classifyVoiceTag('压着倦意，声音微冷')?.mood, 'exhausted');
    assert.equal(storyCtx.classifyVoiceTag('轻哂，语速放慢半拍')?.mood, 'restrained');
    assert.equal(storyCtx.classifyVoiceTag('sharp, biting sarcasm')?.mood, 'sharp');
    assert.equal(storyCtx.classifyVoiceTag('warm playful, light chuckle')?.mood, 'playful');
    assert.equal(storyCtx.classifyVoiceTag('flustered, stammering nervously')?.mood, 'flustered');

    // Verify audioCache model-keying + invalidation on tier switch + Scheme A/B confirmation hooks + Drama 3 retake & subtext forwarding
    assert.match(storySource, /function clearAudioCache\(\)[\s\S]*?audioCache\.clear\(\)/);
    assert.match(storySource, /function invalidateVoiceConfig\(\)[\s\S]*?clearAudioCache\(\)/);
    assert.match(storySource, /function audioCacheKey\(id,\s*who,\s*cfg,\s*settings,\s*prosodyMod\s*=\s*null,\s*contextHint\s*=\s*'',\s*subtextHint\s*=\s*''(?:,\s*isThought\s*=\s*false)?(?:,\s*voiceScript\s*=\s*''(?:,\s*skipAutoCue\s*=\s*false)?)?\)/);
    assert.match(storySource, /function findAdjacentActionHint\(messages,\s*index,\s*speaker\)/);
    assert.doesNotMatch(storySource, /function findAdjacentThoughtHint\(/, 'dead findAdjacentThoughtHint must remain removed to prevent inner-thought TTS leakage');
    assert.match(storySource, /msg-retake-btn/);
    assert.match(storySource, /voice-d3-pill/);
    assert.match(storySource, /confirmMode:\s*'inline'/);
    assert.match(storySource, /function bindChoiceGesture\(b,\s*opt\)/);
    assert.match(storySource, /function stageInkCommit\(/);
    assert.match(storySource, /function recallInkCommit\(/);

    // Verify VoiceClient extras (context_hint, subtext_hint, retake, raw_params, voice_script), designVoice API & voice_manager studio tools
    assert.equal(typeof csrfCtx.client.getAudioAssets, 'function', 'VoiceClient.getAudioAssets must be exported');
    assert.equal(typeof csrfCtx.client.designVoice, 'function', 'VoiceClient.designVoice must be exported');
    const prosPayload = csrfCtx.client.buildPayload(
        '测试', { voice: 'fish:abc', speed: 1.0 }, {}, '', '沈知韫',
        { speed_scale: 0.95, expressive_boost: 0.08 },
        { context_hint: '她轻轻合上文件', subtext_hint: '心跳怎么乱成这样', retake: true, raw_params: true, voice_script: '[sharp] 测试' }
    );
    assert.equal(prosPayload.speed_scale, 0.95);
    assert.equal(prosPayload.expressive_boost, 0.08);
    assert.equal(prosPayload.context_hint, '她轻轻合上文件');
    assert.equal(prosPayload.subtext_hint, '心跳怎么乱成这样');
    assert.equal(prosPayload.retake, true);
    assert.equal(prosPayload.raw_params, true);
    assert.equal(prosPayload.voice_script, '[sharp] 测试');
    const calmPayload = csrfCtx.client.buildPayload('测试', { voice: 'fish:abc', speed: 1.0 }, {}, '', '沈知韫', null);
    assert.equal(calmPayload.speed_scale, undefined);
    await csrfCtx.client.designVoice({ description: 'Warm female voice', text: '试音脚本测试', count: 3 });
    assert.ok(
        sentHeaders.some(r => r.url === '/api/voice_design' && r.method === 'POST' && r.headers['X-Voice-Client'] === '1'),
        'designVoice must POST /api/voice_design with X-Voice-Client header'
    );
    assert.match(managerSource, /AB_BENCHMARK_SCRIPTS/);
    assert.match(managerSource, /VOICE_DESIGN_TEMPLATES/);
    assert.match(managerSource, /function renderAbPanelHtml\(/);
    assert.match(managerSource, /function runAbCompare\(/);
    assert.match(managerSource, /function renderVoiceDesignPanelHtml\(/);
    assert.match(managerSource, /function runVoiceDesign\(/);
    assert.match(storySource, /ambientAudio:\s*true/);
    assert.match(storySource, /function syncAmbientSoundscape\(\)/);
    assert.match(storySource, /function duckAmbient\(speakingNow\)/);
    assert.doesNotMatch(storySource, /function playSfx\(/);
    assert.doesNotMatch(storySource, /function playVoiceSample\(/);
    assert.match(storySource, /function computeProsodyMod\(m,\s*who\)/);

    // Verify v3 Archive Center, option resonance, multi-banner Disco checks, Lv.4 防线支配, <=15, save_epoch & CSS integrity
    assert.match(storySource, /function deriveOptionResonance\(/);
    assert.ok(!storySource.includes("'绝对掌控'"), 'Lv.4 passive name must be 深渊支配, not 绝对掌控');
    assert.match(storySource, /'深渊支配'/);
    assert.match(storySource, /深渊支配 Lv\.4/);
    assert.match(storySource, /心防瓦解 Lv\.3/);
    assert.match(storySource, /局势研判/);
    assert.match(storySource, /biz_mastery/);
    assert.match(storySource, /\['natural',\s*'鲜活互动'\]/);
    assert.match(storySource, /\['faithful',\s*'克制简练'\]/);
    assert.match(storySource, /\['natural',\s*'鲜活互动'\],\s*\['faithful',\s*'克制简练'\],\s*\['silent',\s*'静默视角'\]/);
    assert.match(storySource, /if \(npcStam <= 15\)/);
    assert.match(storySource, /const physChecks = \[\];[\s\S]*?const passiveChecks = \[\];/);
    assert.match(storySource, /const prevEpoch = cache\.epoch;[\s\S]*?shopCatalog = null;[\s\S]*?clearAudioCache\(\);[\s\S]*?if \(intentionalEpochSwitch\)/);
    assert.match(storySource, /api\('prologues'\)/);
    assert.match(storySource, /api\('saves'\)/);
    assert.match(storySource, /api\('saves\/snapshot'/);
    assert.match(storySource, /api\('saves\/restore'/);

    for (const id of [
        'newGameDialog', 'archiveTabs', 'archiveTabNewGame', 'archiveTabSaves',
        'archiveRandomCard', 'archiveScenarioGrid', 'rerollPrologueBtn',
        'saveSlotLabelInput', 'saveSlotCreateBtn', 'archiveSlotList',
        'sceneAtmospherePills', 'archiveQuickBtn'
    ]) {
        assert.ok(mainHtml.includes(`id="${id}"`), `main_template.html missing #${id}`);
    }
    assert.match(storySource, /function appendChangePillContent\(/);
    assert.match(storySource, /pill-after/);
    const cssSource = fs.readFileSync(path.join(root, 'story_client.css'), 'utf8');
    assert.equal((cssSource.match(/\{/g) || []).length, (cssSource.match(/\}/g) || []).length, 'story_client.css braces must be balanced');
    assert.match(cssSource, /\.msg(?::not\(\.thought\))?\[data-defense="melted"\]/);
    assert.match(cssSource, /\.msg(?::not\(\.thought\))?\[data-defense="guarded"\]/);
    assert.match(cssSource, /\.archive-dialog/);
    assert.match(cssSource, /\.audio-vol-slider/);
    assert.match(cssSource, /\.reward-pill \.pill-after/);

    assert.match(storySource, /function stageInkCommit\([^)]*cost\s*=\s*customReserveCost\(\)/);
    const enqueueSrc = storySource.match(/async function enqueue\([\s\S]*?\n  \}/);
    assert.ok(enqueueSrc, 'story_client.js missing enqueue()');
    assert.match(enqueueSrc[0], /customReserveCost\(\)/, 'enqueue() must use customReserveCost() for CUSTOM reserve check');
    assert.doesNotMatch(enqueueSrc[0], /\?\s*0\s*:\s*15\b/, 'enqueue() must not hardcode 15 stamina reserve');

    // Verify item fusion, rename, multi-quantity recovery & batch item tray contracts
    assert.match(storySource, /api\('item\/combine'/);
    assert.match(storySource, /api\('item\/rename'/);
    assert.match(storySource, /code:\s*'batch_item_actions'/);
    assert.match(storySource, /bag-batch-tray/);
    assert.match(storySource, /PURE_RECOVERY_RE/);
    assert.match(cssSource, /\.bag-batch-tray/);
    assert.match(cssSource, /\.bag-fusion-preview/);
    assert.match(cssSource, /\.item-tag\.is-fused/);
    assert.match(cssSource, /\.item-qty-pill\s*\{[^}]*white-space:\s*nowrap/);

    // Verify character greeting voice system (prefs, stage selector, fallback chain, anti-repeat, night weight, UI hooks)
    assert.ok(mainHtml.includes('id="portraitVoiceBtn"'), 'main_template.html missing #portraitVoiceBtn');
    assert.match(storySource, /charGreetings:\s*true/);
    assert.match(storySource, /charGreetingVolume:\s*0\.9/);
    assert.match(storySource, /GREETING_COOLDOWN_MS\s*=\s*20000/);
    assert.match(storySource, /function resolveGreetingStage\(/);
    assert.match(storySource, /function pickGreetingClip\(/);
    assert.match(storySource, /function playCharGreeting\(/);
    assert.match(storySource, /function stopCharGreeting\(/);
    assert.match(storySource, /!isSpeaking\s*&&\s*!isGreetingSpeaking/);
    assert.match(storySource, /addEventListener\('close',\s*\(\)\s*=>\s*stopCharGreeting\(\)\)/);
    assert.match(cssSource, /\.char-banner-actions\s*\{/);
    assert.match(cssSource, /\.greeting-voice-btn\.is-playing/);

    const greetCtx = vm.createContext({
        audioAssets: {
            greetings: {
                '沈知韫': {
                    s1: [{ id: 's1_01', url: '/g/s1_01.mp3' }, { id: 's1_02', url: '/g/s1_02.mp3' }],
                    s2: [{ id: 's2_01', url: '/g/s2_01.mp3' }],
                    s3: [],
                    night: [{ id: 'night_01', url: '/g/night_01.mp3' }],
                    default: [{ id: 'def_01', url: '/g/def_01.mp3' }],
                },
            },
        },
        snapshot: { world: { panels: [] } },
        greetingLastUrl: Object.create(null),
        parsePanels(panels) {
            return panels || {};
        },
    });
    for (const fnName of ['isGreetingNightClock', 'getGreetingBuckets', 'countGreetingClips', 'resolveGreetingStage', 'pickGreetingClip']) {
        const m = storySource.match(new RegExp(`function ${fnName}\\([\\s\\S]*?\\n  \\}`));
        assert.ok(m, `story_client.js missing ${fnName}()`);
        vm.runInContext(m[0], greetCtx);
    }
    assert.equal(greetCtx.isGreetingNightClock('23:15'), true);
    assert.equal(greetCtx.isGreetingNightClock('03:00'), true);
    assert.equal(greetCtx.isGreetingNightClock('14:30'), false);
    // Stage logic mirrors story_compiler.compute_zone1_persona_flags: high initial affection with intact shame stays s1
    assert.equal(greetCtx.resolveGreetingStage('沈知韫', { panels: { '沈知韫': { stats: { '好感': { num: 83 }, '堕落': { num: 0 }, '羞耻': { num: 100 }, '欲望': { num: 4 } } } } }), 's1');
    assert.equal(greetCtx.resolveGreetingStage('苏婉青', { panels: { '苏婉青': { stats: { '好感': { num: 40 }, '堕落': { num: 0 }, '羞耻': { num: 92 }, '欲望': { num: 0 } } } } }), 's1');
    // s2 when shame softens (<75) or depravity >=15 or coy_unlock triggers
    assert.equal(greetCtx.resolveGreetingStage('沈知韫', { panels: { '沈知韫': { stats: { '好感': { num: 83 }, '堕落': { num: 0 }, '羞耻': { num: 68 }, '欲望': { num: 10 } } } } }), 's2');
    assert.equal(greetCtx.resolveGreetingStage('沈知韫', { panels: { '沈知韫': { stats: { '好感': { num: 83 }, '堕落': { num: 20 }, '羞耻': { num: 82 }, '欲望': { num: 10 } } } } }), 's2');
    assert.equal(greetCtx.resolveGreetingStage('沈知韫', { panels: { '沈知韫': { stats: { '好感': { num: 83 }, '堕落': { num: 0 }, '羞耻': { num: 82 }, '欲望': { num: 35 } } } } }), 's2');
    // s3 when depravity >= 30 or (depravity >= 25 && shame < 45)
    assert.equal(greetCtx.resolveGreetingStage('沈知韫', { panels: { '沈知韫': { stats: { '好感': { num: 83 }, '堕落': { num: 35 }, '羞耻': { num: 70 }, '欲望': { num: 10 } } } } }), 's3');
    assert.equal(greetCtx.resolveGreetingStage('沈知韫', { panels: { '沈知韫': { stats: { '好感': { num: 83 }, '堕落': { num: 26 }, '羞耻': { num: 40 }, '欲望': { num: 10 } } } } }), 's3');
    assert.equal(greetCtx.resolveGreetingStage('沈知韫', { panels: { '沈知韫': { stats: { '好感': { num: 83 }, '堕落': { num: 10 }, '羞耻': { num: 40 }, '欲望': { num: 10 } } } } }), 's2');
    // s3 empty falls back to s2
    const fbClip = greetCtx.pickGreetingClip('沈知韫', {
        world: { panels: { '沈知韫': { stats: { '好感': { num: 85 }, '堕落': { num: 40 }, '羞耻': { num: 40 } } } }, progression: { runtime: { clock: { time: '14:00' } } } },
        randomFn: () => 0.5,
    });
    assert.equal(fbClip.id, 's2_01', 'empty s3 bucket should fall back to s2');
    // night weighted pick when clock is 23:00 and random < 0.35
    const nightClip = greetCtx.pickGreetingClip('沈知韫', {
        world: { panels: { '沈知韫': { stats: { '好感': { num: 83 }, '堕落': { num: 0 }, '羞耻': { num: 100 } } } }, progression: { runtime: { clock: { time: '23:00' } } } },
        randomFn: () => 0.1,
    });
    assert.equal(nightClip.id, 'night_01', 'night clock with roll < 0.35 should prefer night bucket');
    // anti-repeat excludes greetingLastUrl when pool has >=2 clips
    greetCtx.greetingLastUrl['沈知韫'] = '/g/s1_01.mp3';
    const nextClip = greetCtx.pickGreetingClip('沈知韫', {
        world: { panels: { '沈知韫': { stats: { '好感': { num: 83 }, '堕落': { num: 0 }, '羞耻': { num: 100 } } } }, progression: { runtime: { clock: { time: '14:00' } } } },
        randomFn: () => 0.0,
    });
    assert.equal(nextClip.id, 's1_02', 'anti-repeat should skip previously played clip in multi-clip bucket');

    // Phase 1/2 regressions: prefetchBatch intimate_level passthrough & clamp, Edge rate/pitch preservation, requestStream TimeoutError & HTTP 429 status fidelity
    await csrfCtx.client.prefetchBatch([
        { text: '亲密预热', speaker: '沈知韫', intimate_level: 2 },
        { text: '越界夹紧', speaker: '苏婉青', intimate_level: 9 },
    ]);
    const pfIntReq = sentHeaders.filter(r => r.url === '/api/tts/prefetch').pop();
    const pfIntItems = JSON.parse(pfIntReq.body).items;
    assert.equal(pfIntItems[0].intimate_level, 2, 'prefetchBatch must forward intimate_level');
    assert.equal(pfIntItems[1].intimate_level, 3, 'prefetchBatch must clamp intimate_level to <= 3');

    vm.runInContext(`
        configData['旁白'] = { voice: 'edge:zh-CN-YunyangNeural', rate: '+5%', pitch: '-2Hz', volume: '+0%', emotion: '' };
    `, mgrTest);
    const sanitizedEdge = vm.runInContext("sanitizeConfigForSave(configData)['旁白']", mgrTest);
    assert.equal(sanitizedEdge.rate, '+5%', 'sanitizeConfigForSave must not clobber user Edge rate +5%');
    assert.equal(sanitizedEdge.pitch, '-2Hz', 'sanitizeConfigForSave must not clobber user Edge pitch -2Hz');

    class MockSourceBuffer {
        constructor() { this.updating = false; this.listeners = {}; }
        addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
        removeEventListener(ev, fn) {
            if (!this.listeners[ev]) return;
            this.listeners[ev] = this.listeners[ev].filter(f => f !== fn);
        }
        appendBuffer() { setImmediate(() => (this.listeners.updateend || []).forEach(f => f())); }
    }
    class MockMediaSource {
        constructor() {
            this.readyState = 'open'; this.ended = []; this.listeners = {};
            setImmediate(() => (this.listeners.sourceopen || []).forEach(f => f()));
        }
        addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
        addSourceBuffer() { return new MockSourceBuffer(); }
        endOfStream(reason) { this.ended.push(reason || 'ok'); this.readyState = 'ended'; }
        static isTypeSupported() { return true; }
    }
    let lastStreamMs = null;
    const stream429Ctx = vm.createContext({
        console, setTimeout, clearTimeout, AbortController, DOMException, Blob,
        MediaSource: class extends MockMediaSource { constructor() { super(); lastStreamMs = this; } },
        URL: { createObjectURL: () => 'blob:stream-429', revokeObjectURL: () => {} },
        fetch: async () => ({
            ok: false, status: 429,
            headers: { get: () => 'application/json' },
            text: async () => JSON.stringify({ error: 'rate limited' }),
        }),
        globalThis: null,
    });
    stream429Ctx.globalThis = stream429Ctx;
    vm.runInContext(clientSource, stream429Ctx);
    const s429 = await stream429Ctx.VoiceClient.requestStream({ text: '测试' }, { channel: 'live', timeoutMs: 2000 });
    const err429 = await s429.done.catch(e => e);
    assert.equal(err429.status, 429, 'requestStream must preserve HTTP 429 status');
    assert.equal(lastStreamMs.ended.length, 0, 'requestStream must not endOfStream(network) before first audio chunk');
    s429.dispose();

    const streamToCtx = vm.createContext({
        console, setTimeout, clearTimeout, AbortController, DOMException, Blob,
        MediaSource: MockMediaSource,
        URL: { createObjectURL: () => 'blob:stream-to', revokeObjectURL: () => {} },
        fetch: (_u, opts) => new Promise((_res, rej) => {
            opts.signal.addEventListener('abort', () => rej(new DOMException('aborted', 'AbortError')), { once: true });
        }),
        globalThis: null,
    });
    streamToCtx.globalThis = streamToCtx;
    vm.runInContext(clientSource, streamToCtx);
    const sTo = await streamToCtx.VoiceClient.requestStream({ text: '超时测试' }, { channel: 'live', timeoutMs: 20 });
    const errTo = await sTo.done.catch(e => e);
    assert.equal(errTo.name, 'TimeoutError', 'requestStream timeout must throw TimeoutError, not AbortError');
    assert.equal(errTo.timeoutStage, 'ttfb', 'first-byte stall should classify as ttfb timeout');
    sTo.dispose();

    // Voice pipeline hardening checks: free role fallback in buildPayload, LRU touch, MSE onComplete cache backfill, MSE->Blob same-stream fallback, and diagnostics redaction
    const freeFallbackPayload = csrfCtx.client.buildPayload('动作句', { voice: 'fish:narr1' }, { fish_tts_model: 'drama-3' }, '', '动作');
    assert.equal(freeFallbackPayload.tts_model, 's3-pro-free', 'Free default role 动作 must never inherit paid drama-3 fallback');
    await csrfCtx.client.prefetchBatch([{ text: '对齐预热', speaker: '动作', voice: 'fish:narr1', tts_model: 's3-pro-free', temperature: 0.64 }]);
    const pfFull = JSON.parse(sentHeaders.filter(r => r.url === '/api/tts/prefetch').pop().body).items[0];
    assert.equal(pfFull.voice, 'fish:narr1');
    assert.equal(pfFull.tts_model, 's3-pro-free');
    assert.equal(pfFull.temperature, 0.64);

    // LRU touch preserves recently replayed entry
    const lruStore = new client.AudioUrlStore(2, 100);
    const u1 = lruStore.add(new Blob(['aa']));
    const u2 = lruStore.add(new Blob(['bb']));
    lruStore.touch(u1);
    const u3 = lruStore.add(new Blob(['cc']));
    assert.equal(lruStore.has(u1), true, 'Touched u1 should stay in LRU cache');
    assert.equal(lruStore.has(u2), false, 'Untouched u2 should be evicted first');
    assert.equal(lruStore.has(u3), true);
    lruStore.clear();

    // MSE stream completes -> backfills Blob via onComplete; MSE append error -> drains SAME stream to onFallbackBlob with 1 fetch
    function makeChunkReader(chunks) {
        let idx = 0;
        return {
            async read() {
                if (idx >= chunks.length) return { done: true, value: undefined };
                return { done: false, value: new Uint8Array(Buffer.from(chunks[idx++])) };
            },
            cancel: async () => {},
            releaseLock() {}
        };
    }
    let okBackfillBlob = null;
    const streamOkCtx = vm.createContext({
        console, setTimeout, clearTimeout, AbortController, DOMException, Blob, Uint8Array,
        MediaSource: MockMediaSource,
        URL: { createObjectURL: () => 'blob:stream-ok', revokeObjectURL: () => {} },
        fetch: async () => ({
            ok: true, status: 200,
            headers: { get: k => (String(k).toLowerCase() === 'content-type' ? 'audio/mpeg' : (k === 'X-TTS-Cache' ? 'inflight_stream' : (k === 'X-TTS-Key' ? 'abcdef123456' : ''))) },
            body: { getReader: () => makeChunkReader(['ID3-', 'AUDIO']) }
        }),
        globalThis: null,
    });
    streamOkCtx.globalThis = streamOkCtx;
    vm.runInContext(clientSource, streamOkCtx);
    const sOk = await streamOkCtx.VoiceClient.requestStream({ text: '回填测试', speaker: '旁白' }, {
        channel: 'live',
        onComplete: b => { okBackfillBlob = b; }
    });
    await sOk.done;
    assert.ok(okBackfillBlob && okBackfillBlob.size === 9, 'Completed MSE stream must backfill full Blob for instant replay');
    const okDiag = streamOkCtx.VoiceClient.getDiagnostics(4)[0];
    assert.equal(okDiag.cache_hit, 'inflight_stream');
    assert.equal(okDiag.server_key_prefix, 'abcdef123456');
    sOk.dispose();

    class FailingSourceBuffer extends MockSourceBuffer {
        appendBuffer() { setImmediate(() => (this.listeners.error || []).forEach(f => f())); }
    }
    class FailingMediaSource extends MockMediaSource {
        addSourceBuffer() { return new FailingSourceBuffer(); }
    }
    let fbFetchCount = 0;
    let fbReceivedBlob = null;
    const streamFbCtx = vm.createContext({
        console, setTimeout, clearTimeout, AbortController, DOMException, Blob, Uint8Array,
        MediaSource: FailingMediaSource,
        URL: { createObjectURL: () => 'blob:stream-fb', revokeObjectURL: () => {} },
        fetch: async () => {
            fbFetchCount += 1;
            return {
                ok: true, status: 200,
                headers: { get: k => (String(k).toLowerCase() === 'content-type' ? 'audio/mpeg' : '') },
                body: { getReader: () => makeChunkReader(['ID3-A', 'ID3-B']) }
            };
        },
        globalThis: null,
    });
    streamFbCtx.globalThis = streamFbCtx;
    vm.runInContext(clientSource, streamFbCtx);
    const sFb = await streamFbCtx.VoiceClient.requestStream({ text: '降级测试', speaker: '沈知韫', tts_model: 'drama-3' }, {
        channel: 'live',
        onFallbackBlob: async b => { fbReceivedBlob = b; }
    });
    await sFb.done;
    assert.equal(fbFetchCount, 1, 'MSE decode error must drain SAME stream without issuing a second paid HTTP request');
    assert.ok(fbReceivedBlob && fbReceivedBlob.size === 10, 'Fallback blob must contain full drained audio');
    assert.equal(streamFbCtx.VoiceClient.getDiagnostics(2)[0].mode, 'mse_fallback_blob');
    sFb.dispose();

    // Diagnostics redacts credentials
    streamOkCtx.VoiceClient.recordDiag({ channel: 'live', detail: 'Authorization: Bearer sk-secret-abcdef123456 failed' });
    assert.doesNotMatch(streamOkCtx.VoiceClient.getDiagnostics(1)[0].detail, /sk-secret-abcdef123456/);
    assert.match(streamOkCtx.VoiceClient.getDiagnostics(1)[0].detail, /\[REDACTED\]/);

    // Timeout calibration, buffered no-premature-TTFB, isPrefetch passthrough, post-fetch MSE open timer & 26-byte ID3 header guard
    assert.ok(client.TTS_TTFB_TIMEOUT_MS >= 40000, 'TTS_TTFB_TIMEOUT_MS must tolerate Fish free-tier queue latency');
    assert.ok(client.TTS_CHUNK_IDLE_TIMEOUT_MS >= 25000, 'TTS_CHUNK_IDLE_TIMEOUT_MS must tolerate inter-chunk pauses');
    const seenPrefetchBodies = [];
    const bufDelayCtx = makeContext((url, opts = {}) => {
        if (opts.body) seenPrefetchBodies.push(JSON.parse(opts.body));
        return new Promise((resolve, reject) => {
            const t = setTimeout(() => resolve(response('AUDIO-OK', 200, 'audio/mpeg')), 45);
            opts.signal.addEventListener('abort', () => { clearTimeout(t); reject(new DOMException('aborted', 'AbortError')); }, { once: true });
        });
    });
    const bufOk = await bufDelayCtx.client.requestAudio({ text: '缓冲不早退' }, { channel: 'buf1', timeoutMs: 300, isPrefetch: true });
    assert.equal(bufOk.size, 8, 'Buffered requestAudio without explicit ttfbTimeoutMs should wait up to timeoutMs');
    assert.equal(seenPrefetchBodies[0].prefetch, true, 'isPrefetch:true must forward prefetch:true to backend');
    const bufShortTtfb = await bufDelayCtx.client.requestAudio({ text: '落幕短超时' }, { channel: 'buf2', timeoutMs: 300, ttfbTimeoutMs: 15 }).catch(e => e);
    assert.equal(bufShortTtfb.name, 'TimeoutError');
    assert.equal(bufShortTtfb.timeoutStage, 'ttfb');

    // MSE onReady waits for playable audio (>=256 bytes) instead of firing on a 26-byte ID3 header alone
    const id3ChunkEvents = [];
    const secondChunkGate = deferred();
    let id3ReadyCount = 0;
    const id3Ctx = vm.createContext({
        console, setTimeout, clearTimeout, AbortController, DOMException, Blob, Uint8Array,
        MediaSource: class extends MockMediaSource {
            constructor() {
                super();
                this.readyState = 'closed';
                this.listeners = {};
                setTimeout(() => {
                    this.readyState = 'open';
                    (this.listeners.sourceopen || []).forEach(f => f());
                }, 25);
            }
        },
        URL: { createObjectURL: () => 'blob:stream-id3', revokeObjectURL: () => {} },
        fetch: async () => {
            await new Promise(r => setTimeout(r, 40));
            return {
                ok: true, status: 200,
                headers: { get: k => (String(k).toLowerCase() === 'content-type' ? 'audio/mpeg' : '') },
                body: {
                    getReader() {
                        let step = 0;
                        return {
                            async read() {
                                if (step === 0) {
                                    step = 1;
                                    id3ChunkEvents.push('id3_sent');
                                    return { done: false, value: new Uint8Array(26) };
                                }
                                if (step === 1) {
                                    step = 2;
                                    await secondChunkGate.promise;
                                    id3ChunkEvents.push('frame_sent');
                                    return { done: false, value: new Uint8Array(512) };
                                }
                                return { done: true, value: undefined };
                            },
                            cancel: async () => {},
                            releaseLock() {}
                        };
                    }
                }
            };
        },
        globalThis: null,
    });
    id3Ctx.globalThis = id3Ctx;
    vm.runInContext(clientSource, id3Ctx);
    const sId3 = await id3Ctx.VoiceClient.requestStream({ text: 'ID3帧保护', speaker: '沈知韫' }, {
        channel: 'live',
        onReady: () => { id3ReadyCount += 1; }
    });
    await new Promise(r => setTimeout(r, 80));
    assert.equal(id3ReadyCount, 0, '26-byte ID3 header alone must not trigger onReady prematurely');
    secondChunkGate.resolve();
    await sId3.done;
    assert.equal(id3ReadyCount, 1, 'Playable audio chunk (>=256B) must trigger onReady once');
    sId3.dispose();

    // Verify story_client per-line deferral (prevents paid double-billing on settling+voice_director_pending while letting free narration play immediately) & free gain helper
    const deferCtx = vm.createContext({
        VOICED_SPEAKERS: new Set(['沈知韫', '苏婉青', '徐念薇']),
        FREE_DEFAULT_VOICE_ROLES: new Set(['旁白', '动作', '徐志北', '徐志北·心声']),
        activeVoiceTier: 'drama',
        voiceConfigCache: {
            __settings__: { voice_tier: 'drama', fish_tts_model: 'drama-3', action_voice_mode: 'separate', action_voice_scope: 'all' },
            旁白: { voice: 'fish:narr1', tts_model: 's3-pro-free', volume: 0 },
            动作: { voice: '', tts_model: 's3-pro-free', volume: -1.5 },
            沈知韫: { voice: 'fish:shen1', tts_model: 'drama-3', volume: 0 },
        },
        getNpcThoughtAccess: () => ({ canReveal: false }),
    });
    vm.runInContext(allowBlock, deferCtx);
    for (const fnName of ['resolveEffectiveVoiceScript', 'resolveVoiceModelKey', 'isPaidHeroineVoiceTier', 'isPaidVoiceModelName', 'shouldDeferPreviewLineAudio', 'computeClientGainForVoice', 'formatVoiceErrorStatus']) {
        const m = storySource.match(new RegExp(`function ${fnName}\\([\\s\\S]*?\\n  \\}`));
        assert.ok(m, `story_client.js missing ${fnName}()`);
        vm.runInContext(m[0], deferCtx);
    }
    const pvStream = { stage: 'streaming', voice_director_pending: false };
    const pvSettleVd = { stage: 'settling', voice_director_pending: true };
    const pvSettleDone = { stage: 'settling', voice_director_pending: false };
    assert.equal(deferCtx.shouldDeferPreviewLineAudio({ kind: 'narration', speaker: '', text: '雨停了。' }, pvStream), false, 'Free narration must NOT wait during streaming on drama tier');
    assert.equal(deferCtx.shouldDeferPreviewLineAudio({ kind: 'action', speaker: '沈知韫', text: '她合上文件。' }, pvStream), false, 'Free action must NOT wait during streaming on drama tier');
    assert.equal(deferCtx.shouldDeferPreviewLineAudio({ kind: 'dialogue', speaker: '沈知韫', text: '过来。' }, pvStream), true, 'Paid heroine line MUST defer during streaming');
    assert.equal(deferCtx.shouldDeferPreviewLineAudio({ kind: 'dialogue', speaker: '沈知韫', text: '过来。' }, pvSettleVd), true, 'Unpolished heroine line MUST defer while voice_director_pending=true in settling');
    assert.equal(deferCtx.shouldDeferPreviewLineAudio({ kind: 'dialogue', speaker: '沈知韫', text: '过来。', voice_script: '[cool] 过来。', voice_director_polished: true }, pvSettleVd), false, 'Polished heroine line may play immediately');
    assert.equal(deferCtx.shouldDeferPreviewLineAudio({ kind: 'dialogue', speaker: '沈知韫', text: '过来。' }, pvSettleDone), false);
    assert.ok(deferCtx.computeClientGainForVoice('动作', { voice: 'fish:narr1', tts_model: 's3-pro-free', volume: -1.5 }, {}) < 0.9, 'Free action with -1.5dB must apply client gain');
    assert.equal(deferCtx.computeClientGainForVoice('沈知韫', { voice: 'fish:shen1', tts_model: 'drama-3', volume: -1.5 }, {}), 1.0, 'Paid model keeps full gain (handled upstream)');
    assert.match(deferCtx.formatVoiceErrorStatus({ status: 429, code: 'rate_limit', retryAfter: 6 }).text, /限流冷却\(6s\)/);
    assert.match(deferCtx.formatVoiceErrorStatus({ name: 'TimeoutError', timeoutStage: 'ttfb' }).text, /首包超时/);
    assert.match(deferCtx.formatVoiceErrorStatus({ status: 400, code: 'upstream_400' }).text, /400/);

    // Regression: mid-playback move_player turn uses destination location, destination cast & home outfit (not stale before_world)
    const stageMoveCtx = vm.createContext({
        PEOPLE: ['沈知韫', '苏婉青', '徐念薇'],
        VISUAL_SLOT_LABELS: { fullbody: '外出立绘', fullbody2: '居家立绘', into: '近景特写' },
        snapshot: {
            world: {
                location: '市中心顶层公寓',
                cast: ['苏婉青'],
                presence: { '徐志北': { location: '市中心顶层公寓' }, '苏婉青': { location: '市中心顶层公寓' }, '沈知韫': { location: '徐家主宅' } },
                progression: { runtime: { clock: { day: 1, time: '21:41' } } },
                panels: [], micro_states: {}, buffs: {}, vigilance: { targets: [] },
            },
            playback: { segment_id: 'seg-move-1', revealed: 2, total: 5, completed: false },
            task: null,
        },
        cache: { pending: null },
        lastSpeaker: '徐志北',
        activeReaderPreview: () => null,
        current: () => ({
            id: 'seg-move-1',
            operation: { code: 'move_player', destination: '徐家主宅' },
            messages_known_by: ['徐志北', '沈知韫'],
            messages: [
                { kind: 'dialogue', speaker: '沈知韫', text: '回来了？' },
                { kind: 'thought', speaker: '徐志北', text: '她在家穿着真丝吊带。' },
            ],
        }),
        hasCharacterPortrait: n => ['沈知韫', '苏婉青', '徐念薇'].includes(n),
        getCharacterSlots: n => ({ fullbody: `/img/${n}/fullbody.png`, fullbody2: `/img/${n}/fullbody2.png` }),
        timeOfDay: () => ({ phase: 'night' }),
        parsePanels: () => ({}),
        characterBuffList: () => [],
        deriveHeroineMindCues: () => ({}),
    });
    for (const fnName of ['getActiveStageContext', 'resolveCharacterAsset', 'primaryPortraitHero']) {
        const m = storySource.match(new RegExp(`function ${fnName}\\([\\s\\S]*?\\n  \\}`));
        assert.ok(m, `story_client.js missing ${fnName}()`);
        vm.runInContext(m[0], stageMoveCtx);
    }
    const moveStage = stageMoveCtx.getActiveStageContext(stageMoveCtx.snapshot.world);
    assert.equal(moveStage.location, '徐家主宅', 'mid-playback move_player must resolve destination location');
    assert.deepEqual(Array.from(moveStage.cast), ['沈知韫'], 'mid-playback move_player must resolve destination room cast');
    assert.equal(stageMoveCtx.primaryPortraitHero(stageMoveCtx.snapshot.world), '沈知韫', 'hero must stay on 沈知韫 during 徐志北 thought');
    assert.equal(stageMoveCtx.resolveCharacterAsset('沈知韫').slot, 'fullbody2', '沈知韫 at destination 徐家主宅 must resolve home outfit fullbody2');

    // Verify new AudioUrlStore.pruneOlderTurns, >6 prefetchBatch + turn_id, turn_status/cursor/clear APIs & heroine thought unlock gate
    const prunedStore = new client.AudioUrlStore(12, 1024 * 1024);
    const uT1 = prunedStore.add({ size: 100 }, 'turn-1');
    const uT2 = prunedStore.add({ size: 100 }, 'turn-2');
    const uT3 = prunedStore.add({ size: 100 }, 'turn-3');
    prunedStore.pin(uT2);
    const prunedCount = prunedStore.pruneOlderTurns(['turn-2', 'turn-3']);
    assert.equal(prunedCount, 1, 'pruneOlderTurns must revoke Turn 1 blob');
    assert.equal(prunedStore.has(uT1), false);
    assert.equal(prunedStore.has(uT2), true);
    assert.equal(prunedStore.has(uT3), true);
    prunedStore.clear();

    const newApiCalls = [];
    const newApiCtx = vm.createContext({
        AbortController, Blob, URL: { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} },
        setTimeout, clearTimeout,
        fetch: async (url, init = {}) => {
            newApiCalls.push({ url, method: init.method || 'GET', headers: init.headers || {}, body: init.body ? JSON.parse(init.body) : null });
            return { ok: true, status: 200, headers: new Map(), json: async () => ({ ok: true, scheduled: 10, total: 10, ready: 5 }) };
        }
    });
    newApiCtx.globalThis = newApiCtx;
    vm.runInContext(clientSource, newApiCtx);
    const tenItems = Array.from({ length: 10 }, (_, i) => ({ text: `第${i + 1}句`, speaker: '旁白', seq_index: i, priority: i < 2 ? 1 : 2, kind: 'narration' }));
    await newApiCtx.VoiceClient.prefetchBatch(tenItems, { turn_id: 'turn-10', cursor: 1 });
    assert.equal(newApiCalls[0].body.items.length, 10, 'prefetchBatch must accept >6 items for full-turn prewarm');
    assert.equal(newApiCalls[0].body.turn_id, 'turn-10');
    assert.equal(newApiCalls[0].body.cursor, 1);
    await newApiCtx.VoiceClient.getTurnTtsStatus('turn-10', 1);
    assert.match(newApiCalls[1].url, /^\/api\/tts\/turn_status\?turn_id=turn-10&cursor=1/);
    await newApiCtx.VoiceClient.updateTurnCursor('turn-10', 3);
    assert.equal(newApiCalls[2].url, '/api/tts/turn_cursor');
    assert.equal(newApiCalls[2].headers['X-Voice-Client'], '1');
    assert.equal(newApiCalls[2].body.cursor, 3);
    await newApiCtx.VoiceClient.clearTtsCache('free');
    assert.equal(newApiCalls[3].url, '/api/tts/cache/clear');
    assert.equal(newApiCalls[3].headers['X-Voice-Client'], '1');
    assert.equal(newApiCalls[3].body.scope, 'free');

    // Verify heroine thought auto-play gate (speakOptsForMessage + resolveVoiceSpeaker): unlocked speaks, locked NEVER speaks
    const thoughtGateCtx = vm.createContext({
        VOICED_SPEAKERS: new Set(['沈知韫', '苏婉青', '徐念薇']),
        FREE_DEFAULT_VOICE_ROLES: new Set(['旁白', '动作', '徐志北', '徐志北·心声']),
        isNpcThoughtMsg: m => Boolean(m && m.kind === 'thought' && m.speaker !== '徐志北'),
        getNpcThoughtAccess: spk => ({ canReveal: spk === '沈知韫' }),
        voiceConfigCache: {
            __settings__: { voice_tier: 'drama', free_tts_model: 's3-pro-free' },
            沈知韫: { voice: 'fish:shen1', tts_model: 'drama-3' },
            苏婉青: { voice: 'fish:su1', tts_model: 'drama-3' },
        },
    });
    vm.runInContext(allowBlock, thoughtGateCtx);
    const spOptsM = storySource.match(/function speakOptsForMessage\([\s\S]*?\n  \}/);
    assert.ok(spOptsM, 'story_client.js missing speakOptsForMessage()');
    vm.runInContext(spOptsM[0], thoughtGateCtx);
    const unlockedTh = { kind: 'thought', speaker: '沈知韫', text: '原来他在试探我。' };
    const lockedTh = { kind: 'thought', speaker: '苏婉青', text: '未解锁绝不能播放。' };
    assert.deepEqual(Array.from(Object.keys(thoughtGateCtx.speakOptsForMessage(unlockedTh))), ['allowNpcThought']);
    assert.deepEqual(Array.from(Object.keys(thoughtGateCtx.speakOptsForMessage(lockedTh))), []);
    assert.equal(thoughtGateCtx.resolveVoiceSpeaker(unlockedTh, thoughtGateCtx.voiceConfigCache, thoughtGateCtx.speakOptsForMessage(unlockedTh)), '沈知韫');
    assert.equal(thoughtGateCtx.resolveVoiceSpeaker(lockedTh, thoughtGateCtx.voiceConfigCache, { allowNpcThought: true }), '', 'Locked heroine thought MUST be rejected even if allowNpcThought=true');
    assert.ok(mainHtml.includes('id="curtainSkipAudioBtn"'), 'main_template.html must contain curtainSkipAudioBtn');
    assert.ok(mainHtml.includes('id="curtainRetryAudioBtn"'), 'main_template.html must contain curtainRetryAudioBtn');
    assert.ok(mainHtml.includes('id="curtainAudioMeter"'), 'main_template.html must contain curtainAudioMeter');
    assert.ok(mainHtml.includes('id="curtainAudioBarFill"'), 'main_template.html must contain curtainAudioBarFill');
    assert.ok(mainHtml.includes('跳过等待 · 直接揭幕'), 'curtainSkipAudioBtn must display 跳过等待 · 直接揭幕');
    assert.match(cssSource, /\.curtain-audio-bar-fill[\s\S]*?transform:\s*scaleX\(0\)/, 'curtain progress bar must animate compositor-only scaleX');
    assert.match(cssSource, /#curtainSkipAudioBtn[\s\S]*?min-height:\s*40px/, 'curtain audio action buttons must keep >=40px mobile touch height');

    // Verify aligned frontend timeout floors (free 78s > backend 75s, paid 55s > backend 50s, total 130s)
    assert.equal(client.TTS_TTFB_TIMEOUT_MS, 78000, 'Free TTFB timeout must exceed backend 75s');
    assert.equal(client.TTS_PAID_TTFB_TIMEOUT_MS, 55000, 'Paid TTFB timeout must exceed backend 50s');
    assert.equal(client.TTS_TIMEOUT_MS, 130000, 'Total TTS timeout must allow long free-queue lines');

    // Verify pure 26B ID3v2.4 header without audio frames is rejected as invalid_audio on both buffered & stream paths
    const id3Only26 = new Uint8Array(26);
    id3Only26.set([0x49, 0x44, 0x33, 0x04, 0x00, 0x00, 0x00, 0x00, 0x00, 0x10], 0);
    const id3BufCtx = vm.createContext({
        console, setTimeout, clearTimeout, AbortController, DOMException, Blob, Uint8Array,
        URL: { createObjectURL: () => 'blob:id3-buf', revokeObjectURL: () => {} },
        fetch: async () => ({
            ok: true, status: 200,
            headers: { get: k => (String(k).toLowerCase() === 'content-type' ? 'audio/mpeg' : '') },
            blob: async () => new Blob([id3Only26], { type: 'audio/mpeg' })
        }),
        globalThis: null
    });
    id3BufCtx.globalThis = id3BufCtx;
    vm.runInContext(clientSource, id3BufCtx);
    const id3BufErr = await id3BufCtx.VoiceClient.requestAudio({ text: '坏包测试' }, { channel: 'bad-id3' }).catch(e => e);
    assert.equal(id3BufErr.code, 'invalid_audio', 'Pure 26B ID3 header must be rejected by requestAudio');

    const id3StreamCtx = vm.createContext({
        console, setTimeout, clearTimeout, AbortController, DOMException, Blob, Uint8Array,
        MediaSource: MockMediaSource,
        URL: { createObjectURL: () => 'blob:id3-stream', revokeObjectURL: () => {} },
        fetch: async () => ({
            ok: true, status: 200,
            headers: { get: k => (String(k).toLowerCase() === 'content-type' ? 'audio/mpeg' : '') },
            body: {
                getReader() {
                    let done = false;
                    return {
                        async read() {
                            if (done) return { done: true, value: undefined };
                            done = true;
                            return { done: false, value: id3Only26 };
                        },
                        cancel: async () => {},
                        releaseLock() {}
                    };
                }
            }
        }),
        globalThis: null
    });
    id3StreamCtx.globalThis = id3StreamCtx;
    vm.runInContext(clientSource, id3StreamCtx);
    let badStreamReady = false;
    const sBadId3 = await id3StreamCtx.VoiceClient.requestStream({ text: '流式ID3残包' }, {
        channel: 'bad-stream',
        onReady: () => { badStreamReady = true; }
    });
    const badStreamErr = await sBadId3.done.catch(e => e);
    assert.equal(badStreamReady, false, 'Pure ID3 stream must never trigger onReady');
    assert.equal(badStreamErr.code, 'invalid_audio', 'Pure ID3 stream must reject with invalid_audio');
    sBadId3.dispose();

    // Verify >=256B pure-ID3v2 MSE stream is rejected before onComplete (never cached as corrupt blob)
    const bigId3Size = 320; // syncsafe 0x00, 0x00, 0x02, 0x40 => 2*128 + 64 = 320
    const bigId3StreamBytes = new Uint8Array(10 + bigId3Size);
    bigId3StreamBytes.set([0x49, 0x44, 0x33, 0x04, 0x00, 0x00, 0x00, 0x00, 0x02, 0x40], 0);
    const bigId3Ctx = vm.createContext({
        console, setTimeout, clearTimeout, AbortController, DOMException, Blob, Uint8Array,
        MediaSource: MockMediaSource,
        URL: { createObjectURL: () => 'blob:big-id3-stream', revokeObjectURL: () => {} },
        fetch: async () => ({
            ok: true, status: 200,
            headers: { get: k => (String(k).toLowerCase() === 'content-type' ? 'audio/mpeg' : '') },
            body: {
                getReader() {
                    let sent = false;
                    return {
                        async read() {
                            if (sent) return { done: true, value: undefined };
                            sent = true;
                            return { done: false, value: bigId3StreamBytes };
                        },
                        cancel: async () => {},
                        releaseLock() {}
                    };
                }
            }
        }),
        globalThis: null
    });
    bigId3Ctx.globalThis = bigId3Ctx;
    vm.runInContext(clientSource, bigId3Ctx);
    let bigId3Completed = false;
    const sBigId3 = await bigId3Ctx.VoiceClient.requestStream({ text: '超256字节纯ID3流' }, {
        channel: 'big-id3-stream',
        onComplete: () => { bigId3Completed = true; }
    });
    const bigId3Err = await sBigId3.done.catch(e => e);
    assert.equal(bigId3Completed, false, '>=256B pure-ID3 MSE stream must NEVER invoke onComplete');
    assert.equal(bigId3Err.code, 'invalid_audio', '>=256B pure-ID3 MSE stream must reject with invalid_audio');
    sBigId3.dispose();

    // Verify retryTurnFailedTts posts /api/tts/turn_retry_failed with X-Voice-Client: 1
    await newApiCtx.VoiceClient.retryTurnFailedTts('turn-10');
    const retryFailedCall = newApiCalls[newApiCalls.length - 1];
    assert.equal(retryFailedCall.url, '/api/tts/turn_retry_failed');
    assert.equal(retryFailedCall.method, 'POST');
    assert.equal(retryFailedCall.headers['X-Voice-Client'], '1');
    assert.equal(retryFailedCall.body.turn_id, 'turn-10');

    // Verify strict full-curtain gate vs staged soft-barrier, cross-turn SSE isolation & single-line auto-retry classifier
    const gateCtx = vm.createContext({
        turnTtsProgress: { turn_id: 't-curtain', verified_ready: 5, required_total: 10 },
        curtainAudioGate: { turnId: 't-curtain', mode: 'curtain', targetK: 1 },
        fullCurtainAudioHoldingId: 't-curtain',
        stagedPrewarmingReqId: '',
        releaseCurtainAudioGate: () => { gateCtx._released = true; },
        updateStageCurtain: () => { gateCtx._updated = true; },
        _released: false,
        _updated: false
    });
    for (const fnName of ['isCurtainGateSatisfied', 'isAutoRetryableVoiceError', 'checkCurtainAudioGate']) {
        const m = storySource.match(new RegExp(`function ${fnName}\\([\\s\\S]*?\\n  \\}`));
        assert.ok(m, `story_client.js missing ${fnName}()`);
        vm.runInContext(m[0], gateCtx);
    }
    // Stale SSE from another turn must NOT clobber active turnTtsProgress
    gateCtx.checkCurtainAudioGate({ turn_id: 't-old-turn', verified_ready: 1, required_total: 1, all_verified_ready: true });
    assert.equal(gateCtx.turnTtsProgress.turn_id, 't-curtain', 'Cross-turn SSE must not overwrite active turnTtsProgress');
    assert.equal(gateCtx._released, false, 'Cross-turn SSE must not release active curtain gate');
    assert.equal(gateCtx._updated, false);
    const curtainGate = { turnId: 't-curtain', mode: 'curtain', targetK: 1 };
    const stagedGate = { turnId: 't-curtain', mode: 'staged', targetK: 2 };
    // Full curtain MUST NOT pass on head_ready_count=1, cooldown, or failed>0 with pending=0!
    assert.equal(gateCtx.isCurtainGateSatisfied({ turn_id: 't-curtain', head_ready_count: 1, free_head_ready_count: 1, required_total: 10, verified_ready: 1, remaining: 9, pending: 9, inflight: 0, failed: 0, all_verified_ready: false }, curtainGate), false, 'Full curtain must not release on targetK=1 head ready');
    assert.equal(gateCtx.isCurtainGateSatisfied({ turn_id: 't-curtain', total: 10, ready: 9, pending: 0, inflight: 0, retrying: 0, failed: 1, required_total: 10, verified_ready: 9, remaining: 1, required_failed: 1, all_verified_ready: false, curtain_failed_terminal: true }, curtainGate), false, 'Full curtain must hold when failed>0');
    assert.equal(gateCtx.isCurtainGateSatisfied({ turn_id: 't-curtain', cooldown_remaining_sec: 5, inflight: 0, required_total: 10, verified_ready: 4, all_verified_ready: false }, curtainGate), false, 'Full curtain must not bypass on 429 cooldown');
    assert.equal(gateCtx.isCurtainGateSatisfied({ turn_id: 't-curtain', required_total: 10, verified_ready: 10, remaining: 0, failed: 0, all_verified_ready: true }, curtainGate), true, 'Full curtain must release when all_verified_ready=true');
    assert.equal(gateCtx.isCurtainGateSatisfied({ turn_id: 't-curtain', required_total: 0, plan_sealed: true, all_verified_ready: false }, curtainGate), true, 'Full curtain must release immediately for sealed 0-line silent turn');
    // Staged mode retains soft-barrier fast launch
    assert.equal(gateCtx.isCurtainGateSatisfied({ turn_id: 't-curtain', free_total: 10, free_ready: 2, free_head_ready_count: 2, pending: 8, inflight: 0, all_verified_ready: false }, stagedGate), true, 'Staged mode must keep fast 2-line soft barrier');
    // Retryable vs non-retryable single-line errors
    assert.equal(gateCtx.isAutoRetryableVoiceError({ name: 'TimeoutError', code: 'timeout' }), true);
    assert.equal(gateCtx.isAutoRetryableVoiceError({ status: 504, code: 'timeout' }), true);
    assert.equal(gateCtx.isAutoRetryableVoiceError({ status: 429, code: 'rate_limit' }), true);
    assert.equal(gateCtx.isAutoRetryableVoiceError({ code: 'invalid_audio' }), true);
    assert.equal(gateCtx.isAutoRetryableVoiceError({ status: 402, code: 'quota' }), false);
    assert.equal(gateCtx.isAutoRetryableVoiceError({ status: 401, code: 'auth' }), false);
    assert.equal(gateCtx.isAutoRetryableVoiceError({ status: 503, code: 'missing_key' }), false);
    assert.equal(gateCtx.isAutoRetryableVoiceError({ name: 'AbortError' }), false);
    assert.equal(gateCtx.isAutoRetryableVoiceError({ name: 'NotAllowedError' }), false);
    // Verify structural guards added by adversarial audit: cluster_seal guard, paid blob eviction, async skip re-check & revealed=0 full-curtain hold
    assert.ok(storySource.includes('!fresh.task?.cluster_seal && !fresh.playback?.completed'), 'cluster_seal silent commit must not re-open full curtain audio gate');
    assert.ok(storySource.includes('const cachedUrl = (isRetake || paidCachePickupOnly) ? null : audioCache.get(cacheKey);'), 'paid cache pickup retry must bypass broken local blob');
    assert.ok(storySource.split('curtainSkipRequestedTurnId && curtainSkipRequestedTurnId === turnId').length >= 3, 'waitCurtainAudioGate must re-check curtainSkipRequestedTurnId after awaits');
    assert.ok(storySource.includes('Math.max(committedTurn.messages?.length || 0, Number(fresh.playback?.total) || 0)'), 'Full curtain audio gate must still hold when revealed===0 truncates committedTurn.messages to []');
    assert.ok(storySource.includes('cursor: revIdx >= 0 ? revIdx : 0'), 'Full curtain waitCurtainAudioGate must fall back to cursor 0 when revealed===0');

    // Verify waitCurtainAudioGate handles empty msgs=[] (revealed===0) for both pure-Edge and Fish configs
    const waitGateMatch = storySource.match(/async function waitCurtainAudioGate\([\s\S]*?\n  \}/);
    assert.ok(waitGateMatch, 'story_client.js missing waitCurtainAudioGate()');
    const makeWaitCtx = ({ fishKeyOk = true, turnStatus = { turn_id: 't-rev0', plan_sealed: true, required_total: 10, verified_ready: 10, all_verified_ready: true } } = {}) => {
        const calls = [];
        const ctx = vm.createContext({
            cache: { voice: true },
            gesture: true,
            document: { hidden: false },
            curtainSkipRequestedTurnId: '',
            curtainAudioGate: null,
            turnTtsProgress: null,
            VoiceClient: {
                getTurnTtsStatus: async (tid, cur) => {
                    calls.push({ tid, cur });
                    return turnStatus;
                }
            },
            resolveEffectiveVoiceCfg: () => null,
            resolveVoiceSpeaker: () => '',
            ensureFishKeyReady: async () => fishKeyOk,
            releaseCurtainAudioGate: () => {},
            isCurtainGateSatisfied: (st, g) => gateCtx.isCurtainGateSatisfied(st, g),
            updateStageCurtain: () => {},
            checkCurtainAudioGate: () => {},
            setTimeout, clearTimeout, setInterval, clearInterval,
            calls
        });
        vm.runInContext(waitGateMatch[0], ctx);
        return ctx;
    };
    const fishRev0Ctx = makeWaitCtx({ fishKeyOk: true });
    const fishRev0Res = await fishRev0Ctx.waitCurtainAudioGate({
        turnId: 't-rev0', mode: 'curtain', cursor: 0, msgs: [],
        config: { __settings__: {}, 旁白: { voice: 'fish:abc' } }
    });
    assert.equal(fishRev0Res, 'ready', 'Full curtain with revealed===0 (msgs=[]) and Fish key must query turn_status and wait');
    assert.equal(fishRev0Ctx.calls.length, 1, 'Full curtain with revealed===0 must call getTurnTtsStatus');
    assert.equal(fishRev0Ctx.calls[0].cur, 0);

    const edgeRev0Ctx = makeWaitCtx({ fishKeyOk: false });
    const edgeRev0Res = await edgeRev0Ctx.waitCurtainAudioGate({
        turnId: 't-rev0', mode: 'curtain', cursor: 0, msgs: [],
        config: { __settings__: {}, 旁白: { voice: 'edge:zh-CN-YunxiNeural' } }
    });
    assert.equal(edgeRev0Res, 'ready', 'Full curtain with revealed===0 (msgs=[]) and pure-Edge config must not return no_key');
    assert.equal(edgeRev0Ctx.calls.length, 1);

    const fishNoKeyRev0Ctx = makeWaitCtx({ fishKeyOk: false });
    const fishNoKeyRev0Res = await fishNoKeyRev0Ctx.waitCurtainAudioGate({
        turnId: 't-rev0', mode: 'curtain', cursor: 0, msgs: [],
        config: { __settings__: {}, 旁白: { voice: 'fish:abc' } }
    });
    assert.equal(fishNoKeyRev0Res, 'no_key', 'Full curtain with Fish config and missing key must still return no_key');
    assert.equal(fishNoKeyRev0Ctx.calls.length, 0);

    console.log('PASS story_client & main_template: 4-speaker allowlist, Drama 3 director tag hiding, cache invalidation, ambient soundscape/ducking/prosody, character greetings, Scheme A+B confirm, v3 Archive Center & item fusion/batch tray');
    console.log('All frontend checks passed; external requests: 0');
}
run().catch(error => { console.error(error.stack); process.exitCode = 1; });

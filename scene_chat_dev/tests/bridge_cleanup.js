'use strict';
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const path = require('path');

const source = fs.readFileSync(path.join(__dirname, '../local.story.operit_bridge/main.js'), 'utf8');

function createHarness() {
  const chats = new Map();
  const extensions = new Map();
  const deletedIds = [];
  const busyIds = new Set();
  let seq = 0;

  const config = {
    enabled: false,
    endpoint: 'http://127.0.0.1:5000',
    functionType: 'CHAT',
    outbox: null,
    lastRejection: null,
    workspacePath: '/fixture',
    chatId: '',
    participantId: 'model:chat',
    inFlight: null,
    liveSessionPolicy: 'continuous',
    dualStageEnabled: true,
    settlementFunctionType: 'SUMMARY',
    settlementThinking: false,
    settlementThinkingMode: 'auto',
    maxTurnsPerSession: 10,
    sanitizeOperitBoilerplate: true,
    autoDeleteOldChats: true,
    lastCleanup: null,
  };

  const box = {
    exports: {},
    console,
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    config,
    chats,
    extensions,
    deletedIds,
    busyIds,
    ToolPkg: {
      ipc: { on() {} },
    },
    PluginConfig: {
      use: async () => config,
      flush: async () => {},
    },
    Tools: {
      Chat: {
        listAll: async () => ({
          totalCount: chats.size,
          currentChatId: null,
          chats: Array.from(chats.values()),
        }),
        listChats: async ({ chat_ids } = {}) => ({
          chats: (chat_ids || []).filter(id => chats.has(id)).map(id => chats.get(id)),
        }),
        agentStatus: async id => ({ isIdle: !busyIds.has(id) }),
        createNew: async () => {
          const id = 'bridge-' + (++seq);
          chats.set(id, { id, title: '新对话', messageCount: 0, isCurrent: false });
          return { chatId: id };
        },
        updateTitle: async (id, title) => {
          const rec = chats.get(id);
          if (rec) rec.title = title;
        },
        deleteChat: async id => {
          if (!chats.has(id)) throw new Error('chat not found: ' + id);
          chats.delete(id);
          extensions.delete(id);
          deletedIds.push(id);
          return { chatId: id, deletedAt: Date.now() };
        },
        writeExtension: async (target, val) => {
          extensions.set(target.chatId, val);
          return { extension: val };
        },
        readExtension: async target => ({ extension: extensions.get(target.chatId) || null }),
        cancel: async () => {},
      },
      SoftwareSettings: {
        exec: async args => {
          if (args[0] === 'model' && args[1] === 'function-show') {
            return JSON.stringify({ providerId: 'prov-1', modelId: 'model-1' });
          }
          if (args[0] === 'model' && args[1] === 'show') {
            return JSON.stringify({ providerId: 'prov-1', modelId: 'model-1', providerName: 'TestProv', pricing: null });
          }
          return JSON.stringify({ success: true });
        },
      },
      Net: {
        http: async () => ({ statusCode: 404, content: '{"error":"offline"}' }),
      },
    },
  };
  vm.createContext(box);
  vm.runInContext(source, box);
  return box;
}

async function run() {
  // 1. Auto-delete replaced bridge chat on save_epoch rollover (undo / restore) and reset_session
  {
    const h = createHarness();
    h.model = { key: 'prov-1:model-1', provider_id: 'prov-1', model_id: 'model-1' };
    h.task = { request_id: 'r1', save_epoch: 'epoch-1', interaction_scope: 'loc|cast', service_epoch: 'boot-1', material_delivery_v2: 1 };

    const s1 = await vm.runInContext('liveSession(config, model, task)', h);
    assert.equal(s1.chatId, 'bridge-1');
    assert.equal(h.chats.has('bridge-1'), true);

    // Simulate undo rotating save_epoch -> epoch-2
    h.task = { ...h.task, request_id: 'r2', save_epoch: 'epoch-2' };
    const s2 = await vm.runInContext('liveSession(config, model, task)', h);
    assert.equal(s2.chatId, 'bridge-2');
    assert.equal(s2.isFresh, true);
    assert.equal(h.chats.has('bridge-1'), false, 'old chat must be auto-deleted on undo/save_epoch change');
    assert.deepEqual(h.deletedIds, ['bridge-1']);

    // Simulate manual resetLiveSession -> bridge-2 auto-deleted
    await vm.runInContext('resetLiveSession(config, "玩家手动重建")', h);
    assert.equal(h.chats.has('bridge-2'), false, 'old chat must be auto-deleted on resetLiveSession');
    assert.deepEqual(h.deletedIds, ['bridge-1', 'bridge-2']);

    // Disable autoDeleteOldChats -> rollover keeps old chat
    await vm.runInContext('receive({ action: "auto_delete_old_chats", autoDeleteOldChats: false, _fromMonitor: true })', h);
    assert.equal(h.config.autoDeleteOldChats, false);
    const s3 = await vm.runInContext('liveSession(config, model, task)', h);
    assert.equal(s3.chatId, 'bridge-3');
    h.task = { ...h.task, request_id: 'r3', save_epoch: 'epoch-3' };
    const s4 = await vm.runInContext('liveSession(config, model, task)', h);
    assert.equal(s4.chatId, 'bridge-4');
    assert.equal(h.chats.has('bridge-3'), true, 'old chat must be preserved when autoDeleteOldChats is false');
    console.log('PASS 1: autoDeleteOldChats deletes old bridge chat on undo/save_epoch & reset_session, respects opt-out');
  }

  // 2. Bulk cleanup of 80+ dead bridge chats while strictly preserving active, busy, locked, and personal chats
  {
    const h = createHarness();
    // Seed 80 legacy abandoned bridge chats (like user's 80+ accumulated sidebar windows)
    for (let i = 1; i <= 75; i++) {
      h.chats.set('old-live-' + i, { id: 'old-live-' + i, title: '故事生成 · 项目工作区', messageCount: 6 });
    }
    for (let i = 1; i <= 5; i++) {
      h.chats.set('old-scene-' + i, { id: 'old-scene-' + i, title: '场景交流 · 项目工作区', messageCount: 2 });
    }
    // 1 renamed bridge chat that still carries bridge extension marker
    h.chats.set('old-renamed-ext', { id: 'old-renamed-ext', title: '临时改名窗口', messageCount: 4 });
    h.extensions.set('old-renamed-ext', { bridge: 'local.story.operit_bridge', role: 'live' });

    // Active protected chats (MUST NEVER BE DELETED)
    h.chats.set('active-live', { id: 'active-live', title: '故事生成 · 项目工作区', messageCount: 8 });
    h.chats.set('active-scene', { id: 'active-scene', title: '场景交流 · 项目工作区', messageCount: 3 });
    h.config.liveSession = { chatId: 'active-live', generation: 5 };
    h.config.sceneSession = { chatId: 'active-scene' };

    // Busy & locked bridge chats (MUST BE SKIPPED)
    h.chats.set('busy-bridge', { id: 'busy-bridge', title: '故事生成 · 项目工作区', messageCount: 1 });
    h.busyIds.add('busy-bridge');
    h.chats.set('locked-bridge', { id: 'locked-bridge', title: '故事生成 · 项目工作区', messageCount: 1, locked: true });

    // Personal user chats (MUST NEVER BE DELETED)
    h.chats.set('personal-1', { id: 'personal-1', title: '我的私人日记', messageCount: 20 });
    h.chats.set('personal-2', { id: 'personal-2', title: '写代码助手', messageCount: 15 });
    h.chats.set('personal-3', { id: 'personal-3', title: '日常聊天', messageCount: 5 });

    const snap = await vm.runInContext('receive({ action: "cleanup_old_chats", _fromMonitor: true })', h);
    assert.ok(snap.lastCleanup, 'lastCleanup must be returned');
    assert.equal(snap.lastCleanup.deleted, 81, 'must delete all 80 title-matched + 1 extension-matched dead bridge chats');
    assert.equal(snap.lastCleanup.skipped_busy, 2, 'must skip 1 busy + 1 locked bridge chat');
    assert.equal(snap.lastCleanup.error, '');

    // Verify all protected & personal chats survived
    for (const keepId of ['active-live', 'active-scene', 'busy-bridge', 'locked-bridge', 'personal-1', 'personal-2', 'personal-3']) {
      assert.equal(h.chats.has(keepId), true, 'must preserve ' + keepId);
    }
    assert.equal(h.chats.size, 7);

    // Verify /storybridge cleanup CLI command works cleanly when 0 remain
    const cmdRes = await vm.runInContext('bridgeCommand({ eventPayload: { args: ["cleanup"] } })', h);
    assert.ok(cmdRes.stdout.includes('已清理 0 个历史废弃剧情窗口'), 'CLI stdout must report 0 deleted');
    assert.ok(cmdRes.stdout.includes('跳过 2 个'), 'CLI stdout must report 2 skipped');

    // Verify /storybridge auto-delete off|on CLI command
    const offRes = await vm.runInContext('bridgeCommand({ eventPayload: { args: ["auto-delete", "off"] } })', h);
    assert.equal(h.config.autoDeleteOldChats, false);
    assert.ok(offRes.stdout.includes('已关闭'));
    const onRes = await vm.runInContext('bridgeCommand({ eventPayload: { args: ["auto-delete", "on"] } })', h);
    assert.equal(h.config.autoDeleteOldChats, true);
    assert.ok(onRes.stdout.includes('已开启'));

    console.log('PASS 2: cleanup_old_chats purged 81 dead bridge chats (80 legacy + 1 ext), skipped 2 busy/locked, preserved active & 3 personal chats');
  }
}

run().catch(err => {
  console.error(err);
  process.exit(1);
});

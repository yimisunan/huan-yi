'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const sheetCloseControllers = new WeakMap();
  const KEY = 'abyss_official_live_v1';
  const PREF_KEY = 'abyss_ui_prefs_v1';
  const PEOPLE = ['沈知韫', '苏婉青', '徐念薇'];
  const LABELS = { A: '日常互动', B: '社交接触', C: '主动行为' };
  const INTIMATE_LABELS = { A: '缓拍温存', B: '肢体加深', C: '强势冲刺' };
  const COSTS = { A: 2, B: 5, C: 8 };
  const PRIVACY_LABELS = {
    open_public: '',
    semi_open: '半私密',
    thin_wall: '隔墙潜行',
    under_cover: '同席暗触',
    locked_private: '反锁私密'
  };
  const ATTIRE_STATE_LABELS = {
    neat: '',
    disheveled: '衣着凌乱',
    half_undressed: '半褪轻敞',
    nude: '褪尽裸露',
    wet: '水渍濡湿',
    torn: '衣料破损'
  };
  const BUFF_DOMAIN_META = {
    sensual: { label: '官能', tone: 'is-intimate', accent: 'rose', icon: 'spark' },
    physiology: { label: '生理锁定', tone: 'is-intimate', accent: 'rose', icon: 'lock' },
    medical: { label: '医疗舒缓', tone: 'is-medical', accent: 'gold', icon: 'ease' },
    stealth: { label: '潜行法则', tone: 'is-stealth', accent: 'gold', icon: 'shield' },
    proxy: { label: '代行法则', tone: 'is-proxy', accent: 'gold', icon: 'chess' },
    mental: { label: '心神专注', tone: 'is-mental', accent: 'gold', icon: 'mind' }
  };
  const BUFF_SCOPE_LABELS = { actor: '', host: '宿主', zone: '房间' };
  const SENSUAL_ITEM_RE = /精油|香薰|眼罩|滚轮|黑丝|睡裙|丝袜|按摩|催情|润滑|束缚|情趣|温热/;
  const HUD_RING_C = 2 * Math.PI * 14;
  const BIG_RING_C = 2 * Math.PI * 52;
  const INNER_RING_C = 2 * Math.PI * 41;

  const CHAR_META = {
    '徐志北': {
      role: '主角 · 20岁',
      relation: '你 · 徐家亲生独子',
      shortBadge: '你',
      accent: '#d6b278',
      hasPortrait: true,
      fullbody: false,
      firstGlance: '二十岁徐家亲生独子，藏锋低调，距遗嘱审核仅余一年。',
      dossierLine: '你（徐志北），20岁大学生，徐家唯一亲生独子。8岁起遭生母十二年刻意冷落，人前藏锋低调；亡父瑞士不可撤销遗嘱写明满21岁通过审核即可继承家业，而你心底真正压抑的，是对冷艳生母的隐秘占有执念。'
    },
    '沈知韫': {
      role: '徐氏代掌人 · 40岁',
      relation: '亲生母亲',
      shortBadge: '生母',
      accent: '#e5c388',
      hasPortrait: true,
      fullbody: true,
      firstGlance: '台面冷艳严苛的掌权生母，独处卸防时藏着极强熟女反差。',
      dossierLine: '你的亲生母亲（40岁，外貌似二十八九），徐氏集团代掌董事长。26岁丧夫、28岁独掌集团并收养徐承邺与徐念薇作台前挡箭牌；对你常以严苛冷漠筑壳，实则内里护犊极深。',
      secretKey: 'INTEL-001',
      secretReveal: '深圳分部账目存在私下调度，且她早已看穿并暗中反利用宅内眼线。'
    },
    '苏婉青': {
      role: '徐家少奶奶 · 24岁',
      relation: '大嫂 · 养兄之妻',
      shortBadge: '大嫂',
      accent: '#e49c8d',
      hasPortrait: true,
      fullbody: true,
      firstGlance: '养兄徐承邺之妻，独守顶层公寓、常回主宅请安的温软少奶奶。',
      dossierLine: '你的大嫂（24岁），养兄徐承邺之妻。婚后徐承邺搬离主宅在外忙资本扩张、对她日渐冷漠，她平日独居市中心顶层公寓，按规矩每周回徐家主宅向母亲请安。',
      secretKey: 'INTEL-002',
      secretReveal: '实为徐承邺安插在主宅盯梢婆婆的眼线，却不知沈知韫早已看穿；她本人亦渐生清醒权衡之心。'
    },
    '徐念薇': {
      role: '徐家二姐 · 23岁独立画家',
      relation: '二姐 · 养姐',
      shortBadge: '二姐',
      accent: '#9bc0d6',
      hasPortrait: true,
      fullbody: true,
      firstGlance: '长你三岁的清冷养姐，美院硕士/独立画家，沉默敏锐。',
      dossierLine: '你的二姐（23岁，11岁与徐承邺同批被收养，长你三岁），美院硕士兼独立青年画家，校外租有私人画室。平日清冷疏离、不涉商战，却总在安静处洞悉人心。',
      secretKey: 'SECRET-XNW-PAINTING',
      secretReveal: '画室角落蒙布旧画藏着她未曾示人的隐秘执念，且她早已隐约察觉你并非表面那般怯懦。'
    },
    '徐承邺': {
      role: '徐家养长子 · 25岁',
      relation: '大哥 · 养兄',
      shortBadge: '大哥',
      accent: '#aba396',
      hasPortrait: false,
      fullbody: false,
      firstGlance: '13岁被收养的长兄，搬离主宅在外资本围剿逼宫。',
      dossierLine: '你的养兄（大哥，25岁，13岁被收养），苏婉青之夫。主动搬离主宅、常年在资本市场围剿集团核心产业逼宫，急于靠实绩接权；他不知瑞士遗嘱真相，向来轻视你。',
      secretKey: 'INTEL-003',
      secretReveal: '其外部并购盘子暗藏合规与估值盲区，可成为反制他逼宫的关键筹码。'
    }
  };

  const LORE_GLOSSARY = {
    '沈知韫': { kind: 'char', charName: '沈知韫', title: '沈知韫', badge: '亲生母亲 · 40岁', summary: CHAR_META['沈知韫'].dossierLine, secretKey: 'INTEL-001', secretReveal: CHAR_META['沈知韫'].secretReveal },
    '苏婉青': { kind: 'char', charName: '苏婉青', title: '苏婉青', badge: '大嫂 · 24岁', summary: CHAR_META['苏婉青'].dossierLine, secretKey: 'INTEL-002', secretReveal: CHAR_META['苏婉青'].secretReveal },
    '徐念薇': { kind: 'char', charName: '徐念薇', title: '徐念薇', badge: '二姐(养姐) · 23岁', summary: CHAR_META['徐念薇'].dossierLine, secretKey: 'SECRET-XNW-PAINTING', secretReveal: CHAR_META['徐念薇'].secretReveal },
    '徐承邺': { kind: 'char', charName: '徐承邺', title: '徐承邺', badge: '大哥(养兄) · 25岁', summary: CHAR_META['徐承邺'].dossierLine, secretKey: 'INTEL-003', secretReveal: CHAR_META['徐承邺'].secretReveal },
    '瑞士遗嘱': { kind: 'lore', title: '瑞士不可撤销遗嘱', badge: '核心局势 · 仅你与生母知情', summary: '亡父生前立于瑞士的不可撤销遗嘱：你满 21 岁通过家族话事人资质审核后，将唯一合法继承徐氏集团控制权。如今距审核仅剩最后一年，外人（包括徐承邺）一无所知。' },
    '徐家主宅': { kind: 'place', title: '徐家主宅', badge: '常住据点', summary: '徐家老宅别墅，你与亲生母亲沈知韫常住于此；二姐徐念薇周末归宅，大嫂苏婉青按周二、周五请安窗与周日家宴窗往返。' },
    '顶层公寓': { kind: 'place', title: '市中心顶层公寓', badge: '苏婉青独居', summary: '徐承邺与苏婉青的婚房。徐承邺常年在外扩张极少归家，大嫂苏婉青平日独自留守于此，空间私密冷清。' },
    '校外画室': { kind: 'place', title: '校外私人画室（工作室）', badge: '徐念薇据点', summary: '二姐徐念薇在老街校外租下的独立画室，弥漫松节油与纸墨清香，是她工作日傍晚独处作画的私密领地。' },
    '深圳分部': { kind: 'lore', title: '深圳对账与分部事务', badge: '集团暗流', summary: '沈知韫近来深夜频频复核的集团红签要务，牵涉徐氏华南资金线与外部资本围剿的暗中角力。', secretKey: 'INTEL-001', secretReveal: '深圳分部账目存在沈知韫暗中留出的独立资金调度，可作为撬动信任或商战博弈的突破口。' }
  };

  const LORE_ALIAS_MAP = {
    '沈知韫': '沈知韫',
    '苏婉青': '苏婉青',
    '徐念薇': '徐念薇',
    '徐承邺': '徐承邺',
    '承邺': '徐承邺',
    '瑞士遗嘱': '瑞士遗嘱',
    '徐家主宅': '徐家主宅',
    '主宅': '徐家主宅',
    '市中心顶层公寓': '顶层公寓',
    '顶层公寓': '顶层公寓',
    '校外画室': '校外画室',
    '深圳对账': '深圳分部',
    '深圳分部': '深圳分部'
  };

  const LORE_TERM_RE = /(市中心顶层公寓|徐家主宅|校外画室|顶层公寓|瑞士遗嘱|深圳对账|深圳分部|沈知韫|苏婉青|徐念薇|徐承邺|承邺|主宅)/g;

  function getUnlockedSecretSet(w) {
    const out = new Set();
    if (Array.isArray(w?.secrets_unlocked)) {
      for (const k of w.secrets_unlocked) if (k) out.add(String(k));
    }
    if (Array.isArray(w?.intel?.consumed)) {
      for (const k of w.intel.consumed) if (k) out.add(String(k));
    }
    return out;
  }

  function resolveLoreEntry(rawKey, w) {
    const canonical = LORE_ALIAS_MAP[rawKey] || rawKey;
    const base = LORE_GLOSSARY[canonical];
    if (!base) return null;
    const unlocked = getUnlockedSecretSet(w);
    const hasSecret = Boolean(base.secretKey && base.secretReveal && unlocked.has(base.secretKey));
    return {
      key: canonical,
      ...base,
      unlockedSecret: hasSecret ? base.secretReveal : ''
    };
  }

  const QUEST_TIERS = {
    small: '日常委托',
    medium: '进阶契约',
    large: '核心委托'
  };

  const QUEST_REWARDS = {
    small: '积分+20 · 经验+12 · 小道具×1',
    medium: '积分+45 · 经验+30 · 魅力+1 · 小道具×1',
    large: '积分+80 · 经验+50 · 魅力+1 · 小道具×1'
  };

  const SHOP_CATEGORY_ORDER = ['ai_restock', 'sensual', 'covert', 'daily'];
  const SHOP_CATEGORY_LABELS = {
    ai_restock: '深渊定制',
    sensual: '官能奇物',
    covert: '诡秘法则',
    daily: '黑卡私采'
  };
  const USAGE_MODE_LABELS = {
    gift: '可赠予',
    consumable_host: '体力恢复',
    consumable_target: '消耗生效',
    reusable_tool: '反复工具',
    deployable_device: '可部署装置'
  };
  const DEPLOY_SPOT_PRESETS = ['床头暗槽', '衣柜缝隙', '梳妆台背', '书架角落', '沙发侧缝'];

  const MAP_COORDS = {
    '徐家主宅':       { x: 180, y: 46,  short: '徐家主宅' },
    '市中心顶层公寓': { x: 86,  y: 112, short: '顶层公寓' },
    '公司':           { x: 274, y: 112, short: '集团公司' },
    '大学':           { x: 112, y: 176, short: '艺术大学' },
    '工作室':         { x: 248, y: 176, short: '画室工坊' }
  };

  const SVG_NS = 'http://www.w3.org/2000/svg';

  let cache = { epoch: '', draft: '', pending: null, voice: true };
  let prefs = { theme: 'noir', stageMode: 'galgame', font: 'normal', textReveal: 'soft', galTelemetry: 'compact', stageMotion: 'on', haptics: true, backdrop: true, cinemaPlates: true, readingDof: true, displayMode: 'staged', insightThoughts: true, subtextMode: 'veil', spatialAudio: true, confirmMode: 'inline', ambientAudio: true, ambientVolume: 0.32, charGreetings: true, charGreetingVolume: 0.9, uiSfx: true, uiSfxVolume: 0.55, uiSfxStyle: 'gilded' };
  const revealedSubtextKeys = new Set();
  let whisperPanSign = 1;
  let galgameAttachedThoughts = [];
  let lastViewportMobile = null;
  let activeGalBuffId = '';
  let galBuffRailExpanded = false;
  let seenGalBuffIds = new Set();
  let galBuffCacheItems = [];
  let lastGalFocalId = '';
  let lastGalFocalText = '';
  let lastGalCurrentEl = null;
  let lastGalPrevEl = null;
  let lastGalScrollAt = 0;
  let lastGalGestureAt = 0;
  let galHeroLoadSeq = 0;
  let galHeroPrevTimer = null;
  let galTwRaf = 0;
  let galTwState = null;
  const numTweenRafs = typeof WeakMap === 'function' ? new WeakMap() : null;
  let snapshot = null, online = false, posting = false, polling = false, progressing = false;
  let storageOK = true, error = '', missing = false, mismatch = false;
  let portraitName = '', signature = '', worldSignature = '', lastSpeaker = '', backdropTarget = '';
  let desktopFocusName = '', topPeekOpen = false, gazeLensLocked = false, parallaxRaf = 0;
  let galgameExpanded = false, galgameOutfitFile = '', galgameHeroTarget = '', galgameHeroSrc = '';
  let gazeHoldActive = false, gazeHoldCleanup = null;
  const LIVE_HISTORY_WINDOW = 14;
  const MAX_HISTORY_TURNS = 40;
  let history = [], hasOlder = false, olderCursor = null, resetRequest = null;
  let intentionalEpochSwitch = false;
  let archiveTab = 'newgame', archivePrologues = null, archiveSaves = null;
  let archiveFilterHero = 'all', archiveSelectedScenario = 'random', archiveBusy = false;
  let archiveArmKey = '', archiveArmTimer = null;
  let audioSerial = 0, audioMessage = null, audioStatus = '', isSpeaking = false;
  let gesture = false, configPromise = null, voiceConfigCache = null, activeVoiceTier = 'free', lastTap = 0;
  let audioAssets = { ambient: {}, greetings: {} };
  let audioAssetsLoaded = false, ambientTrackKey = '', ambientActiveIdx = 0;
  let ambientPlayers = null, ambientFadeRaf = 0, ambientDuckTimer = null, ambientDucked = false;
  let ambientSlotPick = { slot: '', key: '' }, ambientStingerEl = null, ambientStingerAt = 0, ambientStingerStopTimer = null, ambientEvtPrev = null, ambientEmptyMode = null;
  const ambientLastVariant = Object.create(null);
  // 背景音槽位目录：唯一事实源，与 txt文件/audio/ambient/ 的 scene/mood/theme/stinger 子目录及 README.md 一一对应。
  // 文件名主干即槽位 key；同槽位变体用数字后缀（calm_home_02 / calm_home2），进入槽位时随机择一并避开上次。
  const AMBIENT_CATALOG = {
    scene: { label: '场景', slots: ['calm_home', 'rain_night', 'dawn_soft', 'office_pressure', 'studio_turpentine', 'penthouse_night', 'campus_day'] },
    mood: { label: '心绪', slots: ['tension_stealth', 'tension_peak', 'intimate_warm', 'aftermath_quiet'] },
    theme: { label: '主题', slots: ['theme_shen', 'theme_su', 'theme_xu', 'title_theme'] },
    stinger: { label: '提示音', slots: ['stinger_alert', 'stinger_resolve', 'stinger_reveal'] }
  };
  const AMBIENT_LOOP_SLOTS = [...AMBIENT_CATALOG.scene.slots, ...AMBIENT_CATALOG.mood.slots, ...AMBIENT_CATALOG.theme.slots];
  const AMBIENT_ALL_SLOTS = [...AMBIENT_LOOP_SLOTS, ...AMBIENT_CATALOG.stinger.slots];
  const AMBIENT_HEROINE_THEME = { '沈知韫': 'theme_shen', '苏婉青': 'theme_su', '徐念薇': 'theme_xu' };
  let greetingAudio = null, greetingSerial = 0, isGreetingSpeaking = false, greetingSpeaker = '';
  const greetingLastPlayedAt = Object.create(null);
  const greetingLastUrl = Object.create(null);
  const GREETING_COOLDOWN_MS = 20000;
  let armedChoice = null, inkCommit = null;
  let activeHubTab = 'host', selectedChar = '', selectedMapPlace = '', historyFilter = 'all';
  let inspectedHostStat = '', inspectedCharStat = '';
  let activeBagSubTab = '', activeBagHeldCat = 'all', bagHeldSearch = '', activeKeepsakeOwner = 'all', keepsakeConfirmDiscardId = '';
  let activeShopShelf = 'abyss', activeShopCat = 'all', activeShopFilter = 'all', activeSystemSubTab = 'display', activeActionTab = 'move';
  let settlementFolded = true, settlementDismissedId = '', deckCollapsed = false, customComposerExpanded = false, lastUiMode = '';
  let activeStream = null, speakingMessageId = '', lastVectorLocation = '';
  let streamPreview = null, earlyStreamPreview = null, handoffPreview = null, sse = null, sseOpen = false, sseRetryTimer = null;
  let stagedRevealReqId = '', stagedPrewarmingReqId = '', stagedPrewarmToken = 0;
  let pendingDeferredAudioKey = '', clusterIdleTimer = null, clusterSealBusy = false;
  let clusterSealPromise = null, enqueueBusy = false;
  let sealTaskNotify = null;
  let interruptSheetOpen = false, interruptBusy = false;
  let activeLiveCut = null;
  let composerBranchMode = 'action', microBeatBusy = false;
  let phoneActiveTab = 'messages', phoneCacheData = null, phoneBusy = false;
  let wagerCtx = null, wagerBusy = false, wagerRollTimer = null, wagerRollToken = 0;
  let retainedPreview = null, resumeRetainedContext = null, waitingAtPreviewEnd = false;
  let inlineSettleOpen = false, reviewOverlayRequested = false, inlineSettleDiagLoadedReqId = '';
  let bgSettleToastText = '', bgSettleToastTimer = null;
  let lastSseSeq = 0, sseRetryAttempt = 0, initialSyncDone = false, voicePrefBootSynced = false;
  let fishKeyStatusPromise = null, fishKeyConfigured = null, fishMissingToastShown = false;
  let restoreTimer = null, restoreQueued = false, prefetchTimer = null, catchingUp = false;
  let curtainTrackedReqId = '', curtainHideTimer = null, backendPrefBusy = false;
  let curtainWhisperTimer = null, curtainWhisperSwapTimer = null, curtainEnterTimer = null, curtainNudgeTimer = null;
  let curtainWhisperList = [], curtainWhisperIdx = 0, curtainActiveKey = '';
  let curtainStageReqId = '', curtainMaxStage = 0;
  let customRuleTab = 'primary', customRuleFoldOpen = false;
  let customRuleDrafts = { primary: null, settlement: null };
  let bridgePrimaryTargetSig = '', bridgePrimarySyncedKey = '', bridgeSettleSlotSig = '', bridgeBindModelSig = '', bridgeBindSyncedKey = '';
  let agyConfigCache = null, agyConfigLoading = false, agyConfigBusy = false, agyFormSyncedSig = '', agySettleModelSig = '', agyVdFormSyncedSig = '', agyVdModelSig = '';
  let agyQuotaCooldownUntil = 0, agyQuotaCooldownTimer = null, agyQuotaBodySig = '';
  const AGY_PROTOCOL_LABELS = { antigravity: 'Antigravity CLI', openai: 'OpenAI 兼容', gemini: 'Gemini 原生', anthropic: 'Anthropic' };
  const AGY_FALLBACK_MODELS = [
    'gemini-4-neon-high', 'gemini-4-neon-xhigh', 'gemini-4-neon-medium', 'gemini-4-neon-low',
    'gemini-4-carbon-high', 'gemini-4-carbon-medium', 'gemini-4-carbon-low',
    'gemini-4-hydrogen-high', 'gemini-4-hydrogen-medium', 'gemini-4-hydrogen-low',
    'claude-opus-5-5-high', 'claude-opus-5-5-medium', 'claude-opus-5-5-low',
    'claude-sonnet-5-5-high', 'claude-sonnet-5-5-medium', 'claude-sonnet-5-5-low'
  ].map(id => ({ provider_id: 'antigravity', provider_name: 'Antigravity CLI', model_id: id }));

  function isAgyBridgeMode(state = snapshot) {
    const b = state?.bridge;
    if (b?.active_runner === 'operit') return false;
    if (b?.active_runner === 'agy') return true;
    const bm = state?.bridge_model || b?.model;
    const pver = String(b?.plugin_version || '');
    if (b?.worker_kind === 'agy' || pver.endsWith('-agy') || bm?.provider_id === 'antigravity') return true;
    if (b?.present && pver && !pver.endsWith('-agy')) return false;
    return Boolean(agyConfigCache?.config_exists);
  }

  async function loadAgyConfig(force = false) {
    if (agyConfigLoading && !force) return agyConfigCache;
    agyConfigLoading = true;
    try {
      const data = await api('agy-config');
      if (data && typeof data === 'object') {
        const prevVdReady = Boolean(agyConfigCache?.voice_director?.channel_ready);
        const nextVdReady = Boolean(data?.voice_director?.channel_ready);
        agyConfigCache = data;
        agyFormSyncedSig = '';
        agyVdFormSyncedSig = '';
        controls();
        if (prevVdReady !== nextVdReady && snapshot) {
          segmentDomCache.clear();
          signature = '';
          render();
        }
        if ($('worldDialog')?.open && activeHubTab === 'system') renderWorld();
      }
      return agyConfigCache;
    } catch (_) {
      return agyConfigCache;
    } finally {
      agyConfigLoading = false;
    }
  }

  function resolveQuotaModelGroup(modelId, groups) {
    if (!Array.isArray(groups) || !groups.length) return null;
    const mid = String(modelId || '').trim().toLowerCase();
    if (mid) {
      const isGemini = mid.startsWith('gemini') || mid.includes('gemini') || mid.includes('orchestrator');
      const isClaudeGpt = mid.startsWith('claude') || mid.includes('claude') || mid.startsWith('gpt') || mid.includes('gpt') || /^o[134](?:-|$)/.test(mid);
      if (isGemini) {
        const hit = groups.find(g => /gemini/i.test(String(g?.name || '')) || /gemini/i.test(String(g?.description || '')));
        if (hit) return hit;
      }
      if (isClaudeGpt) {
        const hit = groups.find(g => /claude|gpt/i.test(String(g?.name || '')) || /claude|gpt/i.test(String(g?.description || '')));
        if (hit) return hit;
      }
      const family = mid.split(/[-_/\s]+/)[0];
      if (family && family.length >= 3) {
        const hit = groups.find(g => String(g?.name || '').toLowerCase().includes(family) || String(g?.description || '').toLowerCase().includes(family));
        if (hit) return hit;
      }
    }
    return groups[0];
  }

  function shortQuotaGroupName(name) {
    const s = String(name || '').trim();
    if (/gemini/i.test(s)) return 'Gemini 组';
    if (/claude/i.test(s)) return 'Claude 组';
    if (/gpt/i.test(s)) return 'GPT 组';
    return s || '默认模型组';
  }

  function pickQuotaLowestBucket(group) {
    const buckets = Array.isArray(group?.buckets) ? group.buckets.filter(b => b && typeof b.remaining_fraction === 'number') : [];
    if (!buckets.length) return null;
    const active = buckets.filter(b => !b.disabled);
    const pool = active.length ? active : buckets;
    let best = pool[0];
    for (const b of pool.slice(1)) {
      if (b.remaining_fraction < best.remaining_fraction) best = b;
    }
    return {
      bucket: best,
      fraction: Math.max(0, Math.min(1, Number(best.remaining_fraction) || 0)),
      window: String(best.window || '').toLowerCase()
    };
  }

  function formatQuotaPct(frac, compact = false) {
    const pct = Math.max(0, Math.min(100, (Number(frac) || 0) * 100));
    if (compact) return Math.round(pct) + '%';
    if (pct <= 0) return '0%';
    if (pct < 10) {
      const rounded = Math.round(pct * 10) / 10;
      return (Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1)) + '%';
    }
    return Math.round(pct) + '%';
  }

  function formatQuotaUpdatedAt(quota, bridgePresent) {
    if (quota?.refreshing) return '刷新中…';
    const ts = Number(quota?.fetched_at || 0);
    if (ts > 0) {
      const ageSec = Math.max(0, Math.floor(Date.now() / 1000 - ts));
      let rel = '刚刚';
      if (ageSec >= 86400) rel = Math.floor(ageSec / 86400) + ' 天前';
      else if (ageSec >= 3600) rel = Math.floor(ageSec / 3600) + ' 小时前';
      else if (ageSec >= 45) rel = Math.floor(ageSec / 60) + ' 分钟前';
      return '上次更新：' + rel + (bridgePresent ? '' : '（离线缓存）');
    }
    return bridgePresent ? '等待同步…' : '引擎离线';
  }

  function formatQuotaReset(bucket) {
    if (!bucket) return '';
    if (bucket.disabled) return '受周限额暂停';
    const rt = String(bucket.reset_time || '').trim();
    const frac = Math.max(0, Math.min(1, Number(bucket.remaining_fraction) || 0));
    if (!rt) return frac >= 0.999 ? '满额' : '';
    const ms = Date.parse(rt);
    if (!Number.isFinite(ms)) return '';
    const diffMs = ms - Date.now();
    if (diffMs <= 0) return '即将重置';
    const totalMin = Math.max(1, Math.ceil(diffMs / 60000));
    const days = Math.floor(totalMin / 1440);
    const hours = Math.floor((totalMin % 1440) / 60);
    const mins = totalMin % 60;
    if (days > 0) return hours > 0 ? (days + ' 天 ' + hours + ' 小时后重置') : (days + ' 天后重置');
    if (hours > 0) return mins > 0 ? (hours + ' 小时 ' + mins + ' 分钟后重置') : (hours + ' 小时后重置');
    return mins + ' 分钟后重置';
  }

  function buildQuotaSummaryLine(state = snapshot) {
    const bridge = state?.bridge;
    const quota = bridge?.quota;
    const groups = Array.isArray(quota?.groups) ? quota.groups : [];
    if (quota?.available && groups.length) {
      const curPrimary = state?.bridge_model?.model_id || agyConfigCache?.primary?.model_id || '';
      const grp = resolveQuotaModelGroup(curPrimary, groups) || groups[0];
      const buckets = Array.isArray(grp?.buckets) ? grp.buckets : [];
      const b5h = buckets.find(b => String(b?.window || '').toLowerCase() === '5h');
      const bWk = buckets.find(b => String(b?.window || '').toLowerCase() === 'weekly');
      const parts = [shortQuotaGroupName(grp?.name)];
      if (b5h) parts.push('5h ' + (b5h.disabled ? '暂停' : formatQuotaPct(b5h.remaining_fraction)));
      if (bWk) parts.push('周额 ' + formatQuotaPct(bWk.remaining_fraction));
      const low = pickQuotaLowestBucket(grp);
      const tone = !low ? '' : (low.fraction <= 0.05 ? 'critical' : low.fraction <= 0.20 ? 'warn' : '');
      return { text: parts.join(' · '), tone };
    }
    if (quota?.refreshing) return { text: '正在同步 Antigravity 官方额度…', tone: 'muted' };
    if (quota?.error) return { text: '暂不可用 · ' + String(quota.error).slice(0, 42), tone: 'muted' };
    return { text: bridge?.present ? '等待引擎同步官方额度' : '引擎离线（启动后自动同步）', tone: 'muted' };
  }

  function syncAgyQuotaRefreshBtn(bridge, quota) {
    const btn = $('agyQuotaRefreshBtn');
    if (!btn) return;
    const remainSec = Math.max(0, Math.ceil((agyQuotaCooldownUntil - Date.now()) / 1000));
    const online = Boolean(bridge?.present);
    const refreshing = Boolean(quota?.refreshing);
    if (!online) {
      btn.disabled = true;
      btn.textContent = '刷新额度';
      return;
    }
    if (refreshing) {
      btn.disabled = true;
      btn.textContent = remainSec > 0 ? ('刷新中 (' + remainSec + 's)') : '刷新中…';
      return;
    }
    if (remainSec > 0) {
      btn.disabled = true;
      btn.textContent = '冷却中 (' + remainSec + 's)';
      return;
    }
    btn.disabled = false;
    btn.textContent = '刷新额度';
  }

  function startAgyQuotaCooldown(seconds = 30) {
    agyQuotaCooldownUntil = Date.now() + Math.max(1, Number(seconds) || 30) * 1000;
    if (agyQuotaCooldownTimer) clearInterval(agyQuotaCooldownTimer);
    syncAgyQuotaRefreshBtn(snapshot?.bridge, snapshot?.bridge?.quota);
    agyQuotaCooldownTimer = setInterval(() => {
      syncAgyQuotaRefreshBtn(snapshot?.bridge, snapshot?.bridge?.quota);
      if (Date.now() >= agyQuotaCooldownUntil) {
        clearInterval(agyQuotaCooldownTimer);
        agyQuotaCooldownTimer = null;
      }
    }, 1000);
  }

  function renderAgyQuotaUi(isAgy) {
    const bridge = snapshot?.bridge;
    const quota = bridge?.quota;
    const groups = Array.isArray(quota?.groups) ? quota.groups : [];
    const curPrimaryMid = snapshot?.bridge_model?.model_id || agyConfigCache?.primary?.model_id || '';
    const settleIsAgy = agyConfigCache?.settlement?.protocol === 'antigravity'
      || bridge?.settlement_model?.provider_id === 'antigravity';
    const curSettleMid = settleIsAgy
      ? (agyConfigCache?.settlement?.agy_model_id || bridge?.settlement_model?.model_id || '')
      : '';
    const activeGroup = groups.length ? resolveQuotaModelGroup(curPrimaryMid, groups) : null;
    const settleGroup = (groups.length && curSettleMid) ? resolveQuotaModelGroup(curSettleMid, groups) : null;

    // 1. Ultra-compact Top HUD Quota Pill (Quiet when healthy; surfaces automatically on <=20% warn/critical)
    const hudBtn = $('hudQuotaBtn');
    const hudVal = $('hudQuotaVal');
    if (hudBtn && hudVal) {
      const low = activeGroup ? pickQuotaLowestBucket(activeGroup) : null;
      const frac = low ? low.fraction : 1;
      const isWarn = frac <= 0.20 && frac > 0.05;
      const isCrit = frac <= 0.05;
      const showPill = Boolean(isAgy && quota?.available && activeGroup && (isWarn || isCrit));
      hudBtn.hidden = !showPill;
      if (showPill) {
        hudVal.textContent = formatQuotaPct(frac, true);
        hudBtn.classList.toggle('is-warn', isWarn);
        hudBtn.classList.toggle('is-critical', isCrit);
        const summary = buildQuotaSummaryLine(snapshot).text;
        const tip = 'Antigravity 官方额度预警（' + summary + '）· 点击查看详情';
        hudBtn.title = tip;
        hudBtn.setAttribute('aria-label', tip);
      }
    }

    // 2. Connection Dialog Quota Card (Agy mode only)
    const card = $('agyQuotaCard');
    if (!card) return;
    card.hidden = !isAgy;
    if (!isAgy) return;

    const updatedEl = $('agyQuotaUpdated');
    if (updatedEl) updatedEl.textContent = formatQuotaUpdatedAt(quota, Boolean(bridge?.present));
    syncAgyQuotaRefreshBtn(bridge, quota);

    const body = $('agyQuotaBody');
    const tipEl = $('agyQuotaTip');
    if (!body) return;

    const minuteTick = Math.floor(Date.now() / 60000);
    const sig = JSON.stringify({
      present: Boolean(bridge?.present),
      primary: curPrimaryMid,
      settle: curSettleMid,
      quota: quota || null,
      m: minuteTick
    });
    if (agyQuotaBodySig === sig) return;
    agyQuotaBodySig = sig;
    body.replaceChildren();

    if (!bridge?.present && (!quota?.available || !groups.length)) {
      body.append(node('div', 'agy-quota-empty', 'Antigravity 引擎当前未在线，启动本地 Worker 后将自动同步官方剩余额度。'));
      if (tipEl) tipEl.hidden = true;
      return;
    }

    if (!quota || (!quota.available && !groups.length)) {
      const msg = quota?.refreshing
        ? '正在通过本地官方 CLI（agy usage）读取剩余额度…'
        : (quota?.error || '当前暂无法读取 Antigravity 官方额度（可能改用 API Key 鉴权或 CLI 暂未返回数据），不影响正常剧情演播与结算。');
      body.append(node('div', 'agy-quota-empty', msg));
      if (tipEl) tipEl.hidden = true;
      return;
    }

    const ordered = [...groups].sort((a, b) => {
      const score = g => {
        if (activeGroup && g.name === activeGroup.name) return 0;
        if (settleGroup && g.name === settleGroup.name) return 1;
        return 2;
      };
      return score(a) - score(b);
    });

    for (const grp of ordered) {
      const isPrimaryGrp = Boolean(activeGroup && grp.name === activeGroup.name);
      const isSettleGrp = Boolean(settleGroup && grp.name === settleGroup.name);
      const grpEl = node('div', 'agy-quota-group' + (isPrimaryGrp ? ' is-active-group' : ''));
      const head = node('div', 'agy-quota-group-head');
      const nameWrap = node('div', 'agy-quota-group-title');
      nameWrap.append(node('strong', '', grp.name || '未命名分组'));
      if (isPrimaryGrp && isSettleGrp) {
        nameWrap.append(node('span', 'agy-quota-badge is-primary', '当前主/副模型'));
      } else if (isPrimaryGrp) {
        nameWrap.append(node('span', 'agy-quota-badge is-primary', '当前主模型'));
      } else if (isSettleGrp) {
        nameWrap.append(node('span', 'agy-quota-badge is-secondary', '当前副模型'));
      }
      head.append(nameWrap);
      grpEl.append(head);

      const rawBuckets = Array.isArray(grp.buckets) ? grp.buckets : [];
      const bucketOrder = w => (w === '5h' ? 0 : w === 'weekly' ? 1 : 2);
      const sortedBuckets = [...rawBuckets].sort((a, b) => bucketOrder(String(a?.window || '').toLowerCase()) - bucketOrder(String(b?.window || '').toLowerCase()));

      if (!sortedBuckets.length) {
        grpEl.append(node('p', 'muted', '该分组暂无细分窗口数据'));
      } else {
        const list = node('div', 'agy-quota-buckets');
        for (const b of sortedBuckets) {
          const win = String(b.window || '').toLowerCase();
          const label = win === '5h' ? '5 小时限额' : (win === 'weekly' ? '周限额' : (b.name || b.window || '限额'));
          const frac = Math.max(0, Math.min(1, Number(b.remaining_fraction) || 0));
          const pctText = b.disabled ? '暂停' : formatQuotaPct(frac, false);
          const resetText = formatQuotaReset(b);
          const toneCls = b.disabled ? 'is-disabled' : (frac <= 0.05 ? 'is-critical' : frac <= 0.20 ? 'is-warn' : 'is-ok');

          const row = node('div', 'agy-quota-bucket');
          const meta = node('div', 'agy-quota-bucket-meta');
          meta.append(node('span', 'agy-quota-bucket-label', label));
          const rightMeta = node('span', 'agy-quota-bucket-val-wrap');
          if (resetText) rightMeta.append(node('span', 'agy-quota-reset', resetText));
          rightMeta.append(node('strong', 'agy-quota-pct ' + toneCls, pctText));
          meta.append(rightMeta);

          const track = node('div', 'agy-quota-bar-track');
          const fill = node('span', 'agy-quota-bar-fill ' + toneCls);
          fill.style.width = b.disabled ? '0%' : (Math.max(frac > 0 ? 1.5 : 0, frac * 100)).toFixed(2) + '%';
          track.append(fill);

          row.append(meta, track);
          list.append(row);
        }
        grpEl.append(list);
      }
      body.append(grpEl);
    }

    // Smart switch suggestion when active group <= 10% and another group >= 30%
    if (tipEl) {
      const primaryLow = activeGroup ? pickQuotaLowestBucket(activeGroup) : null;
      let altGroup = null;
      if (primaryLow && primaryLow.fraction <= 0.10) {
        for (const g of groups) {
          if (activeGroup && g.name === activeGroup.name) continue;
          const gLow = pickQuotaLowestBucket(g);
          if (gLow && gLow.fraction >= 0.30) {
            altGroup = g;
            break;
          }
        }
      }
      if (altGroup && primaryLow) {
        const winLbl = primaryLow.window === 'weekly' ? '周额' : (primaryLow.window === '5h' ? ' 5 小时额度' : '额度');
        tipEl.textContent = '当前模型组' + winLbl + '将尽（剩 ' + formatQuotaPct(primaryLow.fraction) + '），可在下方切换至 ' + shortQuotaGroupName(altGroup.name) + '模型继续游玩。';
        tipEl.hidden = false;
      } else {
        tipEl.hidden = true;
      }
    }
  }
  let shopCatalog = null, shopBusy = false, shopLoading = false, shopError = '', fusionBusy = false, fusionActiveTarget = 'secondary';

  function isIntimateActive(w = snapshot?.world) {
    return Boolean(w?.intimate?.scene_active || w?.progression?.intimate_mode);
  }

  function activeCosts(w = snapshot?.world) {
    const src = w?.intimate?.active_costs || w?.progression?.costs;
    if (src && typeof src === 'object') {
      return {
        A: Number.isFinite(Number(src.A)) ? Number(src.A) : COSTS.A,
        B: Number.isFinite(Number(src.B)) ? Number(src.B) : COSTS.B,
        C: Number.isFinite(Number(src.C)) ? Number(src.C) : COSTS.C
      };
    }
    return { ...COSTS };
  }

  function staminaGuard(w = snapshot?.world) {
    const g = w?.intimate?.stamina_guard || w?.progression?.stamina_guard;
    if (g && typeof g === 'object') {
      return {
        active: Boolean(g.active),
        floor: Number.isFinite(Number(g.floor)) ? Number(g.floor) : 10,
        vigor: Number.isFinite(Number(g.vigor)) ? Number(g.vigor) : 100,
        min_vigor: Number.isFinite(Number(g.min_vigor)) ? Number(g.min_vigor) : 15
      };
    }
    return { active: false, floor: 10, vigor: 100, min_vigor: 15 };
  }

  function applyStaminaFloorClient(rawCost, w = snapshot?.world) {
    const cost = Math.max(0, Number(rawCost) || 0);
    const g = staminaGuard(w);
    if (!g.active) return cost;
    const pg = w?.progression;
    if (!pg) return cost;
    const cur = effectiveStamina(w);
    if (cur <= g.floor) return 0;
    return Math.min(cost, Math.max(0, cur - g.floor));
  }

  function optionCost(optId, w = snapshot?.world) {
    const c = activeCosts(w);
    const raw = c[optId] ?? COSTS[optId] ?? 0;
    return applyStaminaFloorClient(raw, w);
  }

  function customReserveCost(w = snapshot?.world) {
    const c = activeCosts(w);
    return applyStaminaFloorClient(c.C, w);
  }

  function optionLabel(optId, w = snapshot?.world) {
    if (isIntimateActive(w) && INTIMATE_LABELS[optId]) return INTIMATE_LABELS[optId];
    return LABELS[optId] || optId;
  }

  let bagPickerState = null;
  const bagExpandedIds = new Set();
  let justAcquiredItemId = '';
  let justAcquiredTimer = 0;
  let shopEntryContext = null;
  const freshForge = () => ({
    open: false,
    query: '',
    itemKind: 'auto',
    targetHeroine: '',
    targetSlot: '',
    sourceItemId: '',
    sourceItemName: '',
    maxBudget: '',
    noMagic: false,
    keepOriginal: true,
    includeScene: true,
    shelf: 'auto',
    target: '',
    busy: false,
    error: '',
    draft: null,
    committingIdx: -1,
    reviseIdx: -1,
    reviseQuery: ''
  });
  let shopForgeState = freshForge();
  let forgeSequence = 0, shopSequence = 0;
  function leaveWardrobeShop() {
    if (!shopEntryContext) return;
    const prior = shopEntryContext.filters;
    if (prior) [activeShopShelf, activeShopCat, activeShopFilter] = prior;
    ++forgeSequence;
    shopEntryContext = null;
    shopForgeState = freshForge();
  }
  let wardrobeBusy = false;
  const wardrobeSelectedSlot = {};
  const rosterFoldOpenState = {};
  const WARDROBE_SLOT_ORDER = ['head_face', 'neck', 'outer', 'bra', 'panties', 'waist_hand', 'legs', 'feet'];
  const WARDROBE_SLOT_LABELS = {
    head_face: '头面饰', neck: '颈项', outer: '外装', bra: '上贴',
    panties: '下贴', waist_hand: '腰腕', legs: '腿袜', feet: '鞋履'
  };
  const WARDROBE_SLOT_ICONS = {
    head_face: '🎭', neck: '⛓', outer: '👗', bra: '🎀',
    panties: '🩸', waist_hand: '🧤', legs: '🧦', feet: '👠'
  };
  const WARDROBE_STATE_LABELS = { intact: '整洁', displaced: '微乱', removed: '已褪', torn: '撕裂' };
  const WARDROBE_BOLDNESS_LABELS = { 1: '端庄', 2: '贴身', 3: '情趣', 4: '支配' };
  const WARDROBE_TRAIT_LABELS = {
    sheer: '半透', open_crotch: '开档', tight_fit: '紧身', blindfold: '盲视',
    hood_muffle: '闷哑', collar_leash: '项圈', high_heel: '高跟', garter: '吊带', fragile: '易撕'
  };

  function collectHeroineEquippedWardrobe(w, name) {
    const box = w?.intimate?.wardrobe?.[name];
    if (!box || !box.equipped || !Array.isArray(box.owned)) return [];
    const byId = new Map();
    for (const it of box.owned) {
      if (it && it.id) byId.set(it.id, it);
    }
    const seen = new Set();
    const out = [];
    for (const sl of WARDROBE_SLOT_ORDER) {
      const iid = String(box.equipped[sl] || '').trim();
      if (!iid || seen.has(iid)) continue;
      const item = byId.get(iid);
      if (!item) continue;
      seen.add(iid);
      const primarySlot = item.wardrobe?.slot || sl;
      const st = String(box.slot_state?.[sl] || 'intact');
      out.push({ slot: primarySlot, state: st, item });
    }
    return out;
  }

  async function directEquipWardrobe(heroine, itemId, itemObj = null) {
    if (wardrobeBusy || shopBusy || !canTransactDeterministic()) return;
    const repNames = Array.isArray(itemObj?.replaced_preview) ? itemObj.replaced_preview : [];
    const pinConfs = Array.isArray(itemObj?.pinned_conflicts) ? itemObj.pinned_conflicts : [];
    let confirmPinned = false;
    if (pinConfs.length || repNames.length) {
      const msgParts = [];
      if (repNames.length) msgParts.push('将替换当前穿着：' + repNames.join('、'));
      if (pinConfs.length) msgParts.push('包含已固定衣饰：' + pinConfs.map(c => c.name).join('、') + '（确认将覆盖固定件）');
      if (typeof window !== 'undefined' && typeof window.confirm === 'function') {
        if (!window.confirm(msgParts.join('\n') + '\n确认继续换穿吗？')) return;
      }
      confirmPinned = pinConfs.length > 0;
    }
    haptic(12);
    uiCue('tap');
    wardrobeBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('wardrobe/equip', {
        request_id: makeReqId('wd_eq'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        heroine,
        item_id: itemId,
        ...(confirmPinned ? { confirm_replace_pinned: true } : {})
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('reward', { force: true });
      const rcpt = res?.receipt || {};
      const rep = Array.isArray(rcpt.replaced) && rcpt.replaced.length ? `（已替下「${rcpt.replaced.join('、')}」）` : '';
      toast(`👗 ${heroine}已换上「${rcpt.item_name || '衣饰'}」${rep}`);
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e?.message || '换穿未能生效');
    } finally {
      wardrobeBusy = false;
      renderWorld(true);
    }
  }

  async function setWardrobePendingWear(heroine, itemId = '', context = 'next_change') {
    if (wardrobeBusy || shopBusy || !canTransactDeterministic()) return;
    haptic(10);
    uiCue('tap');
    wardrobeBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('wardrobe/pending-wear', {
        request_id: makeReqId('wd_pw'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        heroine,
        item_id: itemId || '',
        context
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      const rcpt = res?.receipt || {};
      toast(rcpt.cleared ? `已取消${heroine}的下次更衣候选` : `已将「${rcpt.item_name || '衣饰'}」留作${heroine}下次更衣候选`);
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e?.message || '未能更新更衣候选');
    } finally {
      wardrobeBusy = false;
      renderWorld(true);
    }
  }

  function openShopFromWardrobe({ heroine, slot = '', sourceItem = null, reasonQuote = '', openForge = false } = {}) {
    haptic(8);
    const curInputVal = $('input')?.value || '';
    const savedAtt = pendingItemAttachment ? JSON.parse(JSON.stringify(pendingItemAttachment)) : null;
    leaveWardrobeShop();
    ++forgeSequence;
    const preference = sourceItem?.followup?.preference;
    if (!preference?.known_by?.includes('徐志北') || !preference.known_by.includes(heroine) || preference.resolved) reasonQuote = '';
    shopEntryContext = {
      filters: [activeShopShelf, activeShopCat, activeShopFilter],
      heroine: heroine || '',
      slot: slot || '',
      sourceItemId: sourceItem?.id || '',
      sourceItemName: sourceItem?.name || '',
      reasonQuote: reasonQuote || '',
      strictWearable: Boolean(slot),
      relaxToGift: false,
      returnTab: 'roster',
      returnHeroine: heroine || selectedChar || '沈知韫',
      returnSlot: slot || '',
      returnScrollTop: $('worldContent')?.scrollTop || 0,
      savedComposerText: curInputVal,
      savedAttachment: savedAtt,
      epoch: cache.epoch
    };
    activeShopCat = activeShopFilter = 'all';
    const defaultQuery = sourceItem ? ('基于「' + sourceItem.name + '」局部改款，原件保留') : '';
    shopForgeState = {
      ...freshForge(), includeScene: shopForgeState.includeScene,
      open: Boolean(openForge || sourceItem),
      itemKind: 'wardrobe',
      targetHeroine: heroine || '',
      targetSlot: slot || '',
      sourceItemId: sourceItem?.id || '',
      sourceItemName: sourceItem?.name || '',
      keepOriginal: true,
      query: defaultQuery,
      draft: null,
      error: '',
      committingIdx: -1,
      reviseIdx: -1,
      reviseQuery: ''
    };
    openHub('shop', '', { preserveShopContext: true });
  }

  function returnFromShopContext() {
    const ctx = shopEntryContext;
    if (!ctx || ctx.epoch !== cache.epoch) {
      shopEntryContext = null;
      openHub('roster');
      return;
    }
    const targetChar = ctx.returnHeroine || selectedChar;
    const targetSlot = ctx.returnSlot || '';
    const scrollPos = Number(ctx.returnScrollTop || 0);
    const currentText = $('input')?.value || '';
    const changed = (currentText !== (ctx.savedComposerText || '')) ||
      (JSON.stringify(pendingItemAttachment || null) !== JSON.stringify(ctx.savedAttachment || null));
    if ((ctx.savedComposerText || ctx.savedAttachment) && (!changed ||
        window.confirm('当前草稿或动作已更改。确定恢复进商城前的输入与动作，取消保留当前内容。'))) {
      syncDraftInputs(ctx.savedComposerText);
      pendingItemAttachment = ctx.savedAttachment;
      renderSheetAttachBar();
      save();
    }
    if (targetChar && targetSlot) {
      wardrobeSelectedSlot[targetChar] = targetSlot;
      rosterFoldOpenState[targetChar + ':wardrobe'] = true;
    }
    leaveWardrobeShop();
    openHub(ctx.returnTab || 'roster', targetChar);
    requestAnimationFrame(() => {
      if ($('worldContent')) $('worldContent').scrollTop = scrollPos;
    });
  }

  async function directUnequipWardrobe(heroine, slot) {
    if (wardrobeBusy || shopBusy || !canTransactDeterministic()) return;
    haptic(10);
    uiCue('tap');
    wardrobeBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('wardrobe/unequip', {
        request_id: makeReqId('wd_un'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        heroine,
        slot
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      const rcpt = res?.receipt || {};
      toast(`已将「${rcpt.item_name || '衣饰'}」收回${heroine}的衣橱`);
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e?.message || '未能收回衣橱');
    } finally {
      wardrobeBusy = false;
      renderWorld(true);
    }
  }

  async function moveWardrobeToKeepsake(heroine, itemId) {
    if (wardrobeBusy || shopBusy || !canTransactDeterministic()) return;
    haptic(14);
    uiCue('tap');
    wardrobeBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('wardrobe/to-keepsake', {
        request_id: makeReqId('wd_ks'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        heroine,
        item_id: itemId
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('reward', { force: true });
      const rcpt = res?.receipt || {};
      toast(`🎀 已将「${rcpt.item_name || '贴身衣物'}」收入私密珍藏盒（${rcpt.condition_label || '尚带余温'}）`);
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e?.message || '暂无法收入私密珍藏盒');
    } finally {
      wardrobeBusy = false;
      renderWorld(true);
    }
  }

  function isWearableBagItem(item) {
    if (!item || typeof item !== 'object') return false;
    if (item.wardrobe && item.wardrobe.slot) return true;
    const nm = String(item.name || '');
    const ds = String(item.desc || '');
    if (/(香氛|香薰|香水|口红|咖啡|手办|相机|监听|针孔|录音|药|补剂|饮料|红酒|茶|鲜花|捧花|零食|蛋糕|手账|钢笔|画笔|印章|傀儡)/.test(nm)
      && !/(丝袜|睡裙|睡衣|内衣|内裤|高跟|项圈|眼罩|头套|套装|裙|袜|鞋|手套|束腰|颈环|颈链|颈带|项链|锁骨链|腕链|手链|手镯|脚链|踝链|耳环|耳坠|发簪|发夹)/.test(nm)) {
      return false;
    }
    return /(头套|面罩|眼罩|面纱|发饰|发箍|发卡|发夹|发簪|发带|耳环|耳坠|耳钉|耳饰|项圈|颈环|颈链|颈带|颈饰|锁骨链|choker|丝巾|围巾|项链|吊坠|丝袜|黑丝|白丝|渔网袜|过膝袜|连裤袜|长筒袜|腿环|内裤|底裤|丁字裤|文胸|胸罩|内衣|抹胸|高跟|红底鞋|漆皮鞋|凉鞋|玛丽珍|短靴|长靴|脚链|踝链|束腰|腰封|腰链|手套|臂环|手铐|腕带|腕链|手链|手镯|手环|吊袜带|戒指|指环|睡裙|睡衣|真丝裙|吊带裙|连衣裙|旗袍|礼服|衬衫|风衣|外套|短裙|百褶裙|制服|套装)/i.test(nm + ' ' + ds);
  }

  function buildWardrobeCarryPrompt(heroine, itemName, slot, boldness, isGift = false) {
    const b = Number(boldness || 2);
    const isAcc = ['neck', 'head_face', 'waist_hand'].includes(String(slot || ''));
    if (isAcc && b <= 1) {
      return isGift
        ? `（取出「${itemName}」递到${heroine}面前，带着笑意替她戴上）挑给你的，挺衬你，先戴着看看。`
        : `（拿出「${itemName}」走到${heroine}身侧，轻声笑着替她戴好）挺衬你的，戴着看看。`;
    }
    if (b <= 2 && !['bra', 'panties'].includes(String(slot || ''))) {
      return isGift
        ? `（把装好的「${itemName}」递给${heroine}，目光温和带笑）特地给你挑的，方便的话换上试试看？`
        : `（把收好的「${itemName}」递给${heroine}，眼含笑意）这件很合你的气质，换上试试看？`;
    }
    return isGift
      ? `（将「${itemName}」轻轻递到${heroine}手边，俯身压低嗓音）送你的，换上给我看看。`
      : `（将收好的「${itemName}」递到${heroine}手边，俯身低声道）此刻换上它给我看。`;
  }

  async function cycleHeroineDailyOutfit(heroine) {
    if (wardrobeBusy || shopBusy || !canTransactDeterministic()) return;
    haptic(8);
    uiCue('tap');
    wardrobeBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('wardrobe/cycle-daily', {
        request_id: makeReqId('wd_day'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        heroine
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      const rcpt = res?.receipt || {};
      toast(`👗 ${heroine}今日常服已切换为「${rcpt.outfit_name || '新常服'}」`);
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e?.message || '切换今日常服失败');
    } finally {
      wardrobeBusy = false;
      renderWorld(true);
    }
  }

  async function toggleWardrobePin(heroine, itemId) {
    if (wardrobeBusy || shopBusy || !canTransactDeterministic()) return;
    haptic(8);
    uiCue('tap');
    wardrobeBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('wardrobe/pin', {
        request_id: makeReqId('wd_pin'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        heroine,
        item_id: itemId
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      const rcpt = res?.receipt || {};
      toast(rcpt.pinned ? `已固定「${rcpt.item_name || '该衣饰'}」，跨日不自动换走` : `已取消固定「${rcpt.item_name || '该衣饰'}」`);
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e?.message || '固定穿戴切换失败');
    } finally {
      wardrobeBusy = false;
      renderWorld(true);
    }
  }
  let panelsCacheSig = '', panelsCacheVal = null;
  let lastFocusedBeats = [];
  const visiblePlates = new Set();
  let plateObserver = null;
  const segmentDomCache = new Map();
  let segmentDomCacheEpoch = '', segmentDomCachePlates = null, segmentDomCacheVaSig = '';

  const BRIDGE_SLOT_LABELS = {
    CHAT: 'CHAT（主聊天）',
    SUMMARY: 'SUMMARY（摘要总结）',
    TRANSLATION: 'TRANSLATION（翻译）',
    TITLE_GENERATION: 'TITLE_GENERATION（标题生成）',
    MEMORY: 'MEMORY（记忆整理）',
    GREP: 'GREP（快速检索）',
    ROLE_RESPONSE_PLANNER: 'ROLE_RESPONSE_PLANNER（角色规划）',
  };
  const BRIDGE_BASE_SLOTS = ['SUMMARY', 'TRANSLATION', 'TITLE_GENERATION', 'MEMORY', 'GREP', 'ROLE_RESPONSE_PLANNER', 'CHAT'];

  const urls = new VoiceClient.AudioUrlStore(8, 16 * 1024 * 1024);
  const audioCache = new Map();
  const prosodyModCache = new Map();
  function rememberProsodyMod(id, mod) {
    if (!id) return;
    if (prosodyModCache.has(id)) prosodyModCache.delete(id);
    prosodyModCache.set(id, mod);
    while (prosodyModCache.size > 160) {
      const oldest = prosodyModCache.keys().next().value;
      if (oldest === undefined) break;
      prosodyModCache.delete(oldest);
    }
  }

  let legacyConfirmOff = false;
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || '{}');
    if (typeof v.epoch === 'string') cache.epoch = v.epoch;
    if (typeof v.draft === 'string') cache.draft = v.draft;
    if (typeof v.expression === 'string') cache.expression = v.expression.slice(0, 160);
    if (typeof v.voice === 'boolean') cache.voice = v.voice;
    if (v.confirmCommit === false) legacyConfirmOff = true;
    if (v.pending && typeof v.pending.request_id === 'string'
        && typeof v.pending.action === 'string'
        && typeof v.pending.base_revision === 'string') {
      cache.pending = v.pending;
    }
  } catch (_) {
    storageOK = false;
  }

  try {
    const p = JSON.parse(localStorage.getItem(PREF_KEY) || '{}');
    if (p.uiRev === 'editorial_dark_v1') {
      if (p.theme === 'neon' || p.theme === 'noir' || p.theme === 'ivory') prefs.theme = p.theme;
      if (p.stageMode === 'galgame' || p.stageMode === 'stream') prefs.stageMode = p.stageMode;
    } else {
      prefs.theme = p.theme === 'ivory' ? 'ivory' : 'noir';
      if (p.stageMode === 'galgame' || p.stageMode === 'stream') prefs.stageMode = p.stageMode;
      else prefs.stageMode = 'galgame';
    }
    if (p.font === 'normal' || p.font === 'large') prefs.font = p.font;
    if (p.textReveal === 'soft' || p.textReveal === 'instant') prefs.textReveal = p.textReveal;
    if (p.galTelemetry === 'compact' || p.galTelemetry === 'full') prefs.galTelemetry = p.galTelemetry;
    if (p.stageMotion === 'on' || p.stageMotion === 'off') prefs.stageMotion = p.stageMotion;
    if (typeof p.haptics === 'boolean') prefs.haptics = p.haptics;
    if (typeof p.backdrop === 'boolean') prefs.backdrop = p.backdrop;
    if (typeof p.cinemaPlates === 'boolean') prefs.cinemaPlates = p.cinemaPlates;
    if (typeof p.readingDof === 'boolean') prefs.readingDof = p.readingDof;
    if (p.displayMode === 'staged' || p.displayMode === 'curtain') prefs.displayMode = p.displayMode;
    else if (p.displayMode === 'stream') prefs.displayMode = 'staged';
    if (typeof p.insightThoughts === 'boolean') prefs.insightThoughts = p.insightThoughts;
    else if (p.thoughtMode === 'host_only') prefs.insightThoughts = false;
    if (p.confirmMode === 'inline' || p.confirmMode === 'critical' || p.confirmMode === 'off') {
      prefs.confirmMode = p.confirmMode;
    } else if (legacyConfirmOff) {
      prefs.confirmMode = 'off';
    }
    if (typeof p.ambientAudio === 'boolean') prefs.ambientAudio = p.ambientAudio;
    if (Number.isFinite(Number(p.ambientVolume))) {
      prefs.ambientVolume = Math.max(0.05, Math.min(0.85, Number(p.ambientVolume)));
    }
    if (typeof p.charGreetings === 'boolean') prefs.charGreetings = p.charGreetings;
    if (Number.isFinite(Number(p.charGreetingVolume))) {
      prefs.charGreetingVolume = Math.max(0.2, Math.min(1, Number(p.charGreetingVolume)));
    }
    if (typeof p.uiSfx === 'boolean') prefs.uiSfx = p.uiSfx;
    if (typeof p.uiSfxVolume !== 'undefined' && Number.isFinite(Number(p.uiSfxVolume))) {
      prefs.uiSfxVolume = Math.max(0.1, Math.min(1, Number(p.uiSfxVolume)));
    }
    if (p.uiSfxStyle === 'gilded' || p.uiSfxStyle === 'paper') prefs.uiSfxStyle = p.uiSfxStyle;
    if (p.subtextMode === 'veil' || p.subtextMode === 'direct') prefs.subtextMode = p.subtextMode;
    if (typeof p.spatialAudio === 'boolean') prefs.spatialAudio = p.spatialAudio;
  } catch (_) {}

  function reducedMotion() {
    return matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  function applyPrefs() {
    document.documentElement.dataset.theme = prefs.theme;
    document.documentElement.dataset.stageMode = prefs.stageMode || 'galgame';
    document.documentElement.dataset.font = prefs.font;
    document.documentElement.dataset.textReveal = prefs.textReveal === 'instant' ? 'instant' : 'soft';
    document.documentElement.dataset.galTelemetry = prefs.galTelemetry === 'full' ? 'full' : 'compact';
    document.documentElement.dataset.stageMotion = prefs.stageMotion === 'off' ? 'off' : 'on';
    if (prefs.textReveal === 'instant' && typeof finishGalTypewriter === 'function') finishGalTypewriter();
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      metaTheme.setAttribute('content', prefs.theme === 'ivory' ? '#f5f2eb' : (prefs.theme === 'neon' ? '#0b090c' : '#0b0b0d'));
    }
    updateBackdrop();
    applyReadingFocus();
    if (typeof renderGalgameStage === 'function') renderGalgameStage(snapshot?.world);
    syncAmbientSoundscape();
    if (!prefs.charGreetings) stopCharGreeting();
    else if (greetingAudio) greetingAudio.volume = Math.max(0.2, Math.min(1, Number(prefs.charGreetingVolume) || 0.9));
  }

  function savePrefs() {
    try { localStorage.setItem(PREF_KEY, JSON.stringify({ ...prefs, uiRev: 'editorial_dark_v1' })); } catch (_) {}
    applyPrefs();
  }

  function haptic(ms = 10) {
    if (!prefs.haptics || reducedMotion()) return;
    try { if (navigator.vibrate) navigator.vibrate(ms); } catch (_) {}
  }

  const HAPTIC_PATTERNS = {
    heartbeat: [22, 95, 18],
    tease: [14, 48, 12],
    edge: [18, 55, 18, 42, 22, 32],
    climax: [55, 38, 110, 55, 36],
    meltdown: [42, 70, 42, 90, 28],
    alert: [38, 110, 38],
  };
  let lastHapticCueAt = 0;
  let lastHapticCueKind = '';
  function hapticCue(kind = 'heartbeat') {
    if (!prefs.haptics || reducedMotion()) return;
    const pat = HAPTIC_PATTERNS[kind];
    if (!pat) return;
    const nowMs = Date.now();
    if (kind === lastHapticCueKind && nowMs - lastHapticCueAt < 120) return;
    lastHapticCueAt = nowMs;
    lastHapticCueKind = kind;
    try { if (navigator.vibrate) navigator.vibrate(pat); } catch (_) {}
  }

  /* ========================================================================
     Zero-Asset Web Audio Procedural Game Foley Engine (触感拟真音效)
     Pure Web Audio API synthesis: 0 external files, 0 network latency,
     auto-unlocks on first gesture, softly ducks during Fish/Edge TTS.
     ======================================================================== */
  function createUiSoundEngine(getOpts) {
    let ctx = null;
    let master = null;
    let noiseBuf = null;
    let lastStamp = 0;
    let lastKind = '';
    let idleSuspendTimer = null;

    function clearIdleSuspend() {
      if (idleSuspendTimer !== null) {
        if (typeof clearTimeout === 'function') clearTimeout(idleSuspendTimer);
        idleSuspendTimer = null;
      }
    }

    function scheduleIdleSuspend() {
      clearIdleSuspend();
      if (typeof setTimeout !== 'function') return;
      idleSuspendTimer = setTimeout(() => {
        idleSuspendTimer = null;
        suspend();
      }, 3500);
    }

    function getCtor() {
      return (typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext))
        || (typeof globalThis !== 'undefined' && (globalThis.AudioContext || globalThis.webkitAudioContext))
        || null;
    }

    function ensureContext() {
      clearIdleSuspend();
      if (ctx) {
        if (ctx.state === 'suspended' && typeof ctx.resume === 'function') {
          try { const p = ctx.resume(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
        }
        return ctx;
      }
      const Ctor = getCtor();
      if (!Ctor) return null;
      try {
        ctx = new Ctor();
        const comp = typeof ctx.createDynamicsCompressor === 'function' ? ctx.createDynamicsCompressor() : null;
        master = ctx.createGain();
        master.gain.value = 0.55;
        if (comp) {
          comp.threshold.value = -14;
          comp.knee.value = 18;
          comp.ratio.value = 4;
          comp.attack.value = 0.003;
          comp.release.value = 0.12;
          master.connect(comp);
          comp.connect(ctx.destination);
        } else {
          master.connect(ctx.destination);
        }
        if (ctx.state === 'suspended' && typeof ctx.resume === 'function') {
          const p = ctx.resume();
          if (p && p.catch) p.catch(() => {});
        }
      } catch (_) {
        ctx = null;
        master = null;
        return null;
      }
      return ctx;
    }

    function ensureNoise(c) {
      if (noiseBuf && noiseBuf.sampleRate === c.sampleRate) return noiseBuf;
      try {
        const len = Math.max(1024, Math.floor((c.sampleRate || 44100) * 0.28));
        const buf = c.createBuffer(1, len, c.sampleRate || 44100);
        const ch = buf.getChannelData(0);
        for (let i = 0; i < len; i++) {
          ch[i] = (Math.random() * 2 - 1) * Math.exp(-i / (len * 0.65));
        }
        noiseBuf = buf;
      } catch (_) {
        return null;
      }
      return noiseBuf;
    }

    function tone(c, dst, opts) {
      const {
        type = 'sine',
        f0 = 440,
        f1 = f0,
        start = 0,
        dur = 0.08,
        gain = 0.14,
        attack = 0.004,
        filterFreq = 0
      } = opts;
      const t0 = c.currentTime + start;
      const osc = c.createOscillator();
      const g = c.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(Math.max(24, f0), t0);
      if (f1 !== f0) {
        osc.frequency.exponentialRampToValueAtTime(Math.max(24, f1), t0 + Math.max(0.012, dur));
      }
      g.gain.setValueAtTime(0.0001, t0);
      g.gain.linearRampToValueAtTime(Math.max(0.0005, gain), t0 + attack);
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + Math.max(attack + 0.01, dur));
      let flt = null;
      if (filterFreq > 0 && typeof c.createBiquadFilter === 'function') {
        flt = c.createBiquadFilter();
        flt.type = 'lowpass';
        flt.frequency.setValueAtTime(filterFreq, t0);
        osc.connect(flt);
        flt.connect(g);
      } else {
        osc.connect(g);
      }
      g.connect(dst);
      osc.onended = () => {
        try { osc.disconnect(); } catch (_) {}
        if (flt) { try { flt.disconnect(); } catch (_) {} }
        try { g.disconnect(); } catch (_) {}
      };
      osc.start(t0);
      osc.stop(t0 + dur + 0.025);
    }

    function brush(c, dst, opts) {
      const nb = ensureNoise(c);
      if (!nb) return;
      const {
        start = 0,
        dur = 0.04,
        gain = 0.09,
        f0 = 1200,
        f1 = f0,
        q = 1.6,
        filterType = 'bandpass'
      } = opts;
      const t0 = c.currentTime + start;
      const src = c.createBufferSource();
      src.buffer = nb;
      const flt = c.createBiquadFilter();
      flt.type = filterType;
      flt.frequency.setValueAtTime(Math.max(80, f0), t0);
      if (f1 !== f0) {
        flt.frequency.exponentialRampToValueAtTime(Math.max(80, f1), t0 + Math.max(0.015, dur));
      }
      flt.Q.value = q;
      const g = c.createGain();
      g.gain.setValueAtTime(0.0001, t0);
      g.gain.linearRampToValueAtTime(Math.max(0.0005, gain), t0 + Math.min(0.012, dur * 0.25));
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + Math.max(0.018, dur));
      src.connect(flt);
      flt.connect(g);
      g.connect(dst);
      src.onended = () => {
        try { src.disconnect(); } catch (_) {}
        try { flt.disconnect(); } catch (_) {}
        try { g.disconnect(); } catch (_) {}
      };
      src.start(t0);
      src.stop(t0 + dur + 0.02);
    }

    function trigger(kind = 'tap', extra = {}) {
      const cfg = (typeof getOpts === 'function' ? getOpts() : null) || {};
      if (cfg.enabled === false) return false;
      if (typeof document !== 'undefined' && document.hidden) return false;
      const nowMs = Date.now();
      if (!extra.force && nowMs - lastStamp < 42 && (kind === lastKind || kind === 'tap')) {
        return false;
      }
      const c = ensureContext();
      if (!c || !master) return false;
      scheduleIdleSuspend();
      lastStamp = nowMs;
      lastKind = kind;

      const baseVol = Math.max(0.1, Math.min(1, Number(cfg.volume ?? 0.55)));
      const duck = cfg.speaking ? 0.68 : 1;
      const style = cfg.style === 'paper' ? 'paper' : 'gilded';
      const isPaper = style === 'paper';
      const jitter = 0.97 + Math.random() * 0.06;
      const vol = +(baseVol * duck * (isPaper ? 0.86 : 1)).toFixed(3);
      try {
        master.gain.setValueAtTime(vol, c.currentTime);
      } catch (_) {
        master.gain.value = vol;
      }

      try {
        switch (kind) {
          case 'advance':
            // Warm parchment leaf brush + soft ivory body tap
            brush(c, master, {
              dur: isPaper ? 0.036 : 0.028,
              gain: isPaper ? 0.14 : 0.1,
              f0: (isPaper ? 1650 : 1350) * jitter,
              f1: (isPaper ? 2400 : 980) * jitter,
              q: isPaper ? 1.4 : 1.9
            });
            tone(c, master, {
              type: 'triangle',
              f0: (isPaper ? 680 : 820) * jitter,
              f1: (isPaper ? 420 : 480) * jitter,
              dur: 0.038,
              gain: isPaper ? 0.085 : 0.115,
              attack: 0.002,
              filterFreq: 1900
            });
            break;

          case 'tab':
            // Tactile walnut / ivory detent slide
            tone(c, master, {
              type: 'triangle',
              f0: 520 * jitter,
              f1: 720 * jitter,
              dur: 0.052,
              gain: 0.125,
              attack: 0.003,
              filterFreq: 1800
            });
            tone(c, master, {
              type: 'sine',
              f0: 250 * jitter,
              f1: 185 * jitter,
              dur: 0.04,
              gain: 0.09,
              attack: 0.002
            });
            break;

          case 'sheet_open':
            // Velvet folio opening sweep + subtle warm glint
            brush(c, master, { dur: 0.115, gain: 0.12, f0: 360, f1: 1280, q: 1.3 });
            tone(c, master, {
              type: 'sine',
              f0: isPaper ? 440 : 523.25,
              f1: isPaper ? 523.25 : 659.25,
              start: 0.025,
              dur: 0.11,
              gain: isPaper ? 0.065 : 0.095,
              attack: 0.008
            });
            break;

          case 'sheet_close':
            // Soft closing folio brush
            brush(c, master, { dur: 0.09, gain: 0.11, f0: 980, f1: 310, q: 1.4 });
            tone(c, master, {
              type: 'sine',
              f0: 380,
              f1: 240,
              dur: 0.065,
              gain: 0.075,
              attack: 0.004
            });
            break;

          case 'veil_peel':
            // Soft silk-brush veil peel + subtle warm shimmer
            brush(c, master, {
              dur: 0.088,
              gain: isPaper ? 0.12 : 0.095,
              f0: 960 * jitter,
              f1: 2150 * jitter,
              q: 1.9
            });
            tone(c, master, {
              type: 'sine',
              f0: 523.25 * jitter,
              f1: 659.25 * jitter,
              start: 0.018,
              dur: 0.11,
              gain: isPaper ? 0.045 : 0.06,
              attack: 0.012
            });
            break;

          case 'choice_arm':
            // Antique brass scale beam pivot clink + muted weight thock
            tone(c, master, {
              type: 'sine',
              f0: 230 * jitter,
              f1: 135 * jitter,
              dur: 0.055,
              gain: 0.14,
              attack: 0.002
            });
            tone(c, master, {
              type: 'triangle',
              f0: (isPaper ? 587.33 : 659.25) * jitter,
              f1: (isPaper ? 587.33 : 659.25) * jitter,
              start: 0.006,
              dur: 0.095,
              gain: isPaper ? 0.09 : 0.13,
              attack: 0.003
            });
            if (!isPaper) {
              tone(c, master, {
                type: 'sine',
                f0: 1318.5 * jitter,
                f1: 1318.5 * jitter,
                start: 0.01,
                dur: 0.085,
                gain: 0.055,
                attack: 0.003
              });
            }
            break;

          case 'choice_commit':
            // Signature "天平落印": deep wax-seal stamp + warm gilded triad bloom
            tone(c, master, {
              type: 'sine',
              f0: 148,
              f1: 48,
              dur: 0.145,
              gain: 0.24,
              attack: 0.003
            });
            brush(c, master, { dur: 0.032, gain: 0.11, f0: 900, f1: 420, q: 1.2 });
            tone(c, master, {
              type: 'triangle',
              f0: 523.25,
              f1: 523.25,
              start: 0.014,
              dur: 0.24,
              gain: isPaper ? 0.1 : 0.135,
              attack: 0.005,
              filterFreq: 2100
            });
            tone(c, master, {
              type: 'sine',
              f0: 783.99,
              f1: 783.99,
              start: 0.032,
              dur: 0.29,
              gain: isPaper ? 0.075 : 0.11,
              attack: 0.008
            });
            if (!isPaper) {
              tone(c, master, {
                type: 'sine',
                f0: 987.77,
                f1: 987.77,
                start: 0.056,
                dur: 0.34,
                gain: 0.075,
                attack: 0.01
              });
            }
            break;

          case 'undo':
            // Gentle descending recall chime
            tone(c, master, { type: 'sine', f0: 783.99, f1: 760, dur: 0.1, gain: 0.11, attack: 0.005 });
            tone(c, master, { type: 'triangle', f0: 587.33, f1: 523.25, start: 0.058, dur: 0.14, gain: 0.11, attack: 0.006, filterFreq: 1600 });
            break;

          case 'settle':
            // Crystalline scale balance single bell
            tone(c, master, { type: 'sine', f0: 880, f1: 880, dur: 0.22, gain: 0.11, attack: 0.004 });
            if (!isPaper) {
              tone(c, master, { type: 'sine', f0: 1760, f1: 1760, start: 0.008, dur: 0.15, gain: 0.04, attack: 0.004 });
            }
            break;

          case 'reward':
            // Lush golden harp ascending arpeggio (shop buy / reward claim / milestone)
            [523.25, 659.25, 783.99, 1046.5].forEach((freq, idx) => {
              tone(c, master, {
                type: idx === 0 ? 'triangle' : 'sine',
                f0: freq,
                f1: freq,
                start: idx * 0.052,
                dur: 0.26 + idx * 0.04,
                gain: (isPaper ? 0.085 : 0.115) * (1 - idx * 0.1),
                attack: 0.006,
                filterFreq: 2600
              });
            });
            break;

          case 'warn':
            // Muted low cello/brass tension double pulse
            tone(c, master, { type: 'sawtooth', f0: 196, f1: 164, dur: 0.11, gain: 0.12, attack: 0.006, filterFreq: 380 });
            tone(c, master, { type: 'sawtooth', f0: 164, f1: 138, start: 0.095, dur: 0.14, gain: 0.11, attack: 0.006, filterFreq: 340 });
            break;

          case 'curtain_lift':
            // Silky theatrical reveal lift
            brush(c, master, { dur: 0.15, gain: 0.095, f0: 480, f1: 1550, q: 1.5 });
            tone(c, master, { type: 'sine', f0: 659.25, f1: 659.25, start: 0.04, dur: 0.22, gain: 0.075, attack: 0.012 });
            break;

          case 'tap':
          default:
            // Precision brass watch-crown / wood detent click
            brush(c, master, { dur: 0.016, gain: 0.08, f0: 2100 * jitter, f1: 1500 * jitter, q: 2.0 });
            tone(c, master, {
              type: 'sine',
              f0: (isPaper ? 1020 : 1380) * jitter,
              f1: (isPaper ? 680 : 860) * jitter,
              dur: 0.028,
              gain: isPaper ? 0.075 : 0.105,
              attack: 0.0015
            });
            break;
        }
        return true;
      } catch (_) {
        return false;
      }
    }

    function suspend() {
      clearIdleSuspend();
      if (ctx && ctx.state === 'running' && typeof ctx.suspend === 'function') {
        try { const p = ctx.suspend(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
      }
    }

    function warmup() {
      ensureContext();
    }

    return { trigger, suspend, warmup };
  }

  const uiSound = createUiSoundEngine(() => ({
    enabled: prefs.uiSfx,
    volume: prefs.uiSfxVolume,
    style: prefs.uiSfxStyle,
    speaking: isSpeaking
  }));

  function uiCue(kind = 'tap', opts = {}) {
    return uiSound.trigger(kind, opts);
  }

  function toast(message) {
    const host = $('toastHost');
    if (!host || !message) return;
    while (host.children.length >= 2) host.firstElementChild.remove();
    const item = node('div', 'toast-item');
    item.append(icon('sparkle', 'chip-svg'), node('span', '', message));
    host.append(item);
    if (typeof host.showPopover === 'function') {
      try {
        if (host.matches?.(':popover-open')) host.hidePopover();
        host.showPopover();
      } catch (_) {}
    }
    setTimeout(() => {
      item.remove();
      if (!host.children.length && typeof host.hidePopover === 'function') {
        try { if (host.matches?.(':popover-open')) host.hidePopover(); } catch (_) {}
      }
    }, 2200);
  }

  function node(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
  }

  function svgEl(tag, attrs = {}) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
    return el;
  }

  function stripVoiceTags(text) {
    return String(text || '')
      .replace(/[｛{]([^｜|}\r\n]+)[｜|][^｝}\r\n]+[｝}]/g, '$1')
      .replace(/\[[^\]\r\n]+\]/g, '')
      .replace(/<\/?(?:whisper|emphasis|soft|fast|slow|stress|forceful|chinese|english|japanese|korean|cantonese|french|german|spanish)>/gi, '')
      .replace(/<\|phoneme_start\|>[^<\r\n]{1,40}<\|phoneme_end\|>/g, '')
      .replace(/<\|[^|\r\n]+\|>/g, '')
      .trim();
  }

  function icon(name, cls = 'game-icon') {
    const svg = svgEl('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true', focusable: 'false' });
    svg.classList.add(...cls.split(' ').filter(Boolean));
    const paths = {
      energy:  'M13 2 4 14h7l-1 8 10-13h-7l1-7Z',
      coin:    'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm0 4v10m3-8c-1-2-6-2-6 1 0 3 6 1 6 4 0 3-5 3-6 1',
      heart:   'M12 20 3.8 11.8C1.2 9.1 3 4.6 6.8 4.6c2.1 0 3.8 1.1 5.2 2.9 1.4-1.8 3.1-2.9 5.2-2.9 3.8 0 5.6 4.5 3 7.2L12 20Z',
      moon:    'M20 14.5A8 8 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z',
      sun:     'M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10Zm0-4v2m0 14v2M3 12h2m14 0h2m-3.4-6.6-1.4 1.4M7.8 16.2l-1.4 1.4m0-12.2 1.4 1.4m8.4 8.4 1.4 1.4',
      dawn:    'M4 17h16M7 17a5 5 0 0 1 10 0M12 6v3m-6.4 1.6 1.8 1.8m11-1.8-1.8 1.8',
      dusk:    'M3 16h18M7 16a5 5 0 0 1 10 0M6 20h12M12 7v3',
      check:   'M4 12.5 9.2 17.5 20 6.5',
      bag:     'M5 7.5h14l1.6 12.5a1.5 1.5 0 0 1-1.5 1.5H4.9a1.5 1.5 0 0 1-1.5-1.5L5 7.5Zm3.5 0V6a3.5 3.5 0 0 1 7 0v1.5',
      refund:  'M8 4 3 9l5 5M3 9h11a6 6 0 0 1 0 12',
      clock:   'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm0 4v5.5l3.8 2.2',
      sparkle: 'M12 3 14.2 9.8 21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2L12 3Z',
      flame:   'M12 3c2.5 3.4 6 6.2 6 10.2a6 6 0 1 1-12 0c0-2.4 1.3-4.6 2.8-6.4.1 1.7 1.1 2.9 2.2 3.2C10.8 7.5 11.4 5 12 3Z',
      shield:  'M12 3 5 6v5.5c0 4.6 3 8 7 9.5 4-1.5 7-4.9 7-9.5V6l-7-3Z',
      map:     'M12 21s6-5.6 6-10.5a6 6 0 1 0-12 0C6 15.4 12 21 12 21Z',
      scroll:  'M6 4h11a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H7a3 3 0 0 1-3-3V6a2 2 0 0 1 2-2Zm3 4h6m-6 4h6m-6 4h4',
      gift:    'M4 10h16v10H4V10Zm-1-3h18v3H3V7Zm9 0v13m0-13c-1.5-3-5-3-5-1s3.5 1 5 1Zm0 0c1.5-3 5-3 5-1s-3.5 1-5 1Z',
      volume:  'M11 5 6 9H3v6h3l5 4V5Zm4.5 3.5a5 5 0 0 1 0 7',
      retake:  'M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5',
      close:   'M6 6 18 18M18 6 6 18',
      scales:  'M12 4v15M8 19h8M5 9h14M5 9 3.5 14h3L5 9Zm14 0-1.5 5h3L19 9Z',
      shop:    'M4 9.5 5.5 4h13L20 9.5M4 9.5h16M4 9.5v1.5a2.5 2.5 0 0 0 5 0 2.5 2.5 0 0 0 5 0 2.5 2.5 0 0 0 5 0V9.5M6 14v6h12v-6',
      eye:     'M2 12s3.8-6 10-6 10 6 10 6-3.8 6-10 6-10-6-10-6Zm10-2.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5Z',
      droplet: 'M12 3.2C9.5 7 6 10.6 6 14a6 6 0 1 0 12 0c0-3.4-3.5-7-6-10.8Z'
    };
    const path = svgEl('path', {
      d: paths[name] || paths.check,
      fill: 'none',
      stroke: 'currentColor',
      'stroke-width': '1.65',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round'
    });
    svg.append(path);
    return svg;
  }

  function renderSceneVector(location) {
    const loc = String(location || '');
    document.documentElement.dataset.location = loc;
    const host = $('sceneVectorLayer');
    if (!host || lastVectorLocation === loc) return;
    lastVectorLocation = loc;

    const svg = svgEl('svg', {
      viewBox: '0 0 400 800',
      preserveAspectRatio: 'xMidYMid slice',
      class: 'scene-vector-svg',
      'aria-hidden': 'true',
      focusable: 'false'
    });
    const stroke = { fill: 'none', stroke: 'currentColor', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' };

    if (loc.includes('公寓')) {
      // Penthouse floor-to-ceiling rain-kissed glass & skyline horizon
      svg.append(
        svgEl('path', { ...stroke, 'stroke-width': '0.9', 'stroke-opacity': '0.35', d: 'M36 0v800M152 0v800M248 0v800M364 0v800M0 175h400M0 545h400' }),
        svgEl('path', { ...stroke, 'stroke-width': '0.8', 'stroke-opacity': '0.26', d: 'M0 510h42v-48h28v24h34v-72h26v96h38v-34h24v-66h34v100h30v-58h36v32h30v-80h32v106h46' }),
        svgEl('line', { ...stroke, 'stroke-width': '1.05', 'stroke-opacity': '0.52', class: 'rain-streak', x1: 78, y1: 60, x2: 72, y2: 148 }),
        svgEl('line', { ...stroke, 'stroke-width': '0.9', 'stroke-opacity': '0.42', class: 'rain-streak r2', x1: 196, y1: 30, x2: 190, y2: 112 }),
        svgEl('line', { ...stroke, 'stroke-width': '1.0', 'stroke-opacity': '0.48', class: 'rain-streak r3', x1: 312, y1: 90, x2: 306, y2: 178 }),
        svgEl('line', { ...stroke, 'stroke-width': '0.85', 'stroke-opacity': '0.38', class: 'rain-streak r4', x1: 128, y1: 220, x2: 122, y2: 298 }),
        svgEl('line', { ...stroke, 'stroke-width': '0.85', 'stroke-opacity': '0.36', class: 'rain-streak r2', x1: 274, y1: 260, x2: 268, y2: 344 }),
        svgEl('circle', { ...stroke, 'stroke-width': '0.8', 'stroke-opacity': '0.32', class: 'arch-shimmer', cx: 200, cy: 112, r: 44 })
      );
    } else if (loc.includes('主宅')) {
      // Neo-classical manor grand arches & chandelier silhouette
      svg.append(
        svgEl('path', { ...stroke, 'stroke-width': '1', 'stroke-opacity': '0.34', d: 'M46 800V240a154 154 0 0 1 308 0v560' }),
        svgEl('path', { ...stroke, 'stroke-width': '0.8', 'stroke-opacity': '0.24', d: 'M82 800V256a118 118 0 0 1 236 0v544M200 0v98M146 130h108' }),
        svgEl('path', { ...stroke, 'stroke-width': '0.85', 'stroke-opacity': '0.38', class: 'arch-shimmer', d: 'M200 98c-24 18-50 24-72 24m72-24c24 18 50 24 72 24M162 122v18m38-42v48m38-24v18' }),
        svgEl('path', { fill: 'currentColor', 'fill-opacity': '0.28', class: 'arch-shimmer', d: 'M200 144 205 154 200 164 195 154ZM162 138 165 144 162 150 159 144ZM238 138 241 144 238 150 235 144Z' })
      );
    } else if (loc.includes('公司')) {
      // Executive tower glass curtain wall & crisp diagonal light shaft
      svg.append(
        svgEl('path', { ...stroke, 'stroke-width': '0.85', 'stroke-opacity': '0.3', d: 'M50 0v800M100 0v800M200 0v800M300 0v800M350 0v800M0 140h400M0 320h400M0 500h400' }),
        svgEl('path', { ...stroke, 'stroke-width': '1.05', 'stroke-opacity': '0.4', class: 'arch-shimmer', d: 'M400 40 120 440M400 110 180 420M360 0 60 420' })
      );
    } else if (loc.includes('大学')) {
      // Academy classical colonnade arches & gallery sunlight
      svg.append(
        svgEl('path', { ...stroke, 'stroke-width': '0.95', 'stroke-opacity': '0.34', d: 'M18 800V240a56 56 0 0 1 112 0v560M144 800V240a56 56 0 0 1 112 0v560M270 800V240a56 56 0 0 1 112 0v560' }),
        svgEl('path', { ...stroke, 'stroke-width': '0.8', 'stroke-opacity': '0.24', d: 'M0 154h400M0 172h400' }),
        svgEl('circle', { ...stroke, 'stroke-width': '0.85', 'stroke-opacity': '0.36', class: 'arch-shimmer', cx: 200, cy: 110, r: 34 })
      );
    } else if (loc.includes('工作室')) {
      // Atelier pitched skylight rafters & canvas geometric frame
      svg.append(
        svgEl('path', { ...stroke, 'stroke-width': '0.95', 'stroke-opacity': '0.34', d: 'M0 170 200 32 400 170M60 128 200 32M340 128 200 32M200 32v96' }),
        svgEl('rect', { ...stroke, 'stroke-width': '0.85', 'stroke-opacity': '0.26', x: 76, y: 210, width: 248, height: 340, rx: 4 }),
        svgEl('path', { ...stroke, 'stroke-width': '0.9', 'stroke-opacity': '0.38', class: 'arch-shimmer', d: 'M200 128 112 310M200 128 288 310' })
      );
    } else {
      // Default Abyss Scales meridian arcs
      svg.append(
        svgEl('circle', { ...stroke, 'stroke-width': '0.85', 'stroke-opacity': '0.28', cx: 200, cy: 230, r: 140, 'stroke-dasharray': '4 8' }),
        svgEl('circle', { ...stroke, 'stroke-width': '0.8', 'stroke-opacity': '0.22', class: 'arch-shimmer', cx: 200, cy: 230, r: 92 }),
        svgEl('path', { ...stroke, 'stroke-width': '0.8', 'stroke-opacity': '0.24', d: 'M200 40v380M50 230h300' })
      );
    }
    host.replaceChildren(svg);
  }

  function spawnTapRipple(x, y, variant = '') {
    if (reducedMotion()) return;
    const layer = $('tapRippleLayer');
    if (!layer) return;
    const cls = variant ? ('tap-ripple is-' + variant) : 'tap-ripple';
    const svg = svgEl('svg', { viewBox: '0 0 80 80', class: cls });
    svg.style.left = x + 'px';
    svg.style.top = y + 'px';
    if (variant && variant.startsWith('commit-')) {
      svg.append(
        svgEl('circle', { cx: 40, cy: 40, r: 28, fill: 'none', stroke: 'currentColor', 'stroke-width': '1.35', 'stroke-opacity': '0.92' }),
        svgEl('circle', { cx: 40, cy: 40, r: 17, fill: 'none', stroke: 'currentColor', 'stroke-width': '0.95', 'stroke-dasharray': '3 4', 'stroke-opacity': '0.72' }),
        svgEl('path', { d: 'M40 16 45 35 64 40 45 45 40 64 35 45 16 40 35 35Z', fill: 'currentColor', 'fill-opacity': '0.38' })
      );
      layer.append(svg);
      setTimeout(() => svg.remove(), 760);
      return;
    }
    svg.append(
      svgEl('circle', { cx: 40, cy: 40, r: 22, fill: 'none', stroke: 'currentColor', 'stroke-width': '1.4', 'stroke-opacity': '0.9' }),
      svgEl('circle', { cx: 40, cy: 40, r: 10, fill: 'none', stroke: 'currentColor', 'stroke-width': '1', 'stroke-opacity': '0.55' }),
      svgEl('path', { d: 'M40 24 43 37 56 40 43 43 40 56 37 43 24 40 37 37Z', fill: 'currentColor', 'fill-opacity': '0.32' })
    );
    layer.append(svg);
    setTimeout(() => svg.remove(), 620);
  }

  function save() {
    try {
      localStorage.setItem(KEY, JSON.stringify(cache));
      storageOK = true;
    } catch (_) {
      storageOK = false;
    }
    $('saveHint').textContent = storageOK
      ? (progression() ? '阅读与存档进度自动保存 · 点按演播不耗体力' : '阅读与存档进度自动保存')
      : '浏览器存储不可用，提交已暂停';
    return storageOK;
  }

  function isFluidLock(b) {
    return b?.effect_id === 'fluid_lock' && b.domain === 'physiology' && !b.source_item_id && Number(b.turns) > 0;
  }

  function physiologyDetails(name) {
    const box = node('details', 'stat-guide-panel');
    const rows = node('div', '');
    box.append(node('summary', '', '玩家机制页 · 生理与知情时间轴'), rows);
    box.ontoggle = async () => {
      rows.replaceChildren();
      if (!box.open) return;
      try {
        const data = await api('physiology');
        if (!box.isConnected || !box.open) return;
        const add = text => rows.append(node('p', '', text));
        const stamp = r => `第 ${r.day} 天 · 行动 ${r.round}`;
        const labels = {ready: '已到最早可检测日', early: '检测未确认', test: '检测已确认，知情另记',
          observe: '观察到变化', learn: '本人读到结果', tell: '收到本人告知'};
        rows.append(node('b', '', `${name} · 仅玩家可见`));
        add('游戏机会为低 3%、常规 10%、高 20%。命中后最早两天可检测。');
        const events = data.mechanics.filter(r => r.who === name);
        if (!events.length) add('暂无记录');
        for (const r of events) {
          if (r.kind !== 'event') { add(`${stamp(r)} · ${labels[r.kind]}`); continue; }
          const detail = r.protected ? '措施生效，跳过判定' : !r.roll ? '已有结果，不再判定' :
            `无已确认措施 · ${r.chance}% · 骰值 ${r.roll} · ` + (r.roll <= r.chance ? `命中，最早第 ${r.day + 2} 天可检测` : '未命中');
          add(`${stamp(r)} · 第 ${r.count} 次 · ${detail}`);
        }
        rows.append(node('b', '', '各角色实际知情时间轴'));
        for (const [viewer, history] of Object.entries(data.knowledge)) {
          const facts = history.filter(r => r.who === name).map(r => `${stamp(r)} ${labels[r.kind]}`);
          add(viewer + ' · ' + (facts.join(' / ') || '无已知迹象'));
        }
      } catch (error) { rows.textContent = error.message || '暂时无法读取时间轴'; }
    };
    return box;
  }

  async function api(path, body, method = null, timeoutMs = 12000) {
    const reqMethod = method || (body === undefined ? 'GET' : 'POST');
    const headers = reqMethod === 'GET' ? {} : { 'X-Story-Client': '1' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    return VoiceClient.requestJson('/api/story/' + path, {
      cache: 'no-store',
      ...(reqMethod === 'GET' ? {} : {
        method: reqMethod,
        headers,
        ...(body === undefined ? {} : { body: JSON.stringify(body) })
      })
    }, timeoutMs);
  }

  function queuedBridgeIssue(state) {
    if (state?.task?.status !== 'queued') return '';
    const b = state.bridge;
    const isAgy = isAgyBridgeMode(state);
    const name = isAgy ? 'Antigravity 引擎' : 'Operit 桥接';
    const controlError = b?.control?.status === 'failed' ? b.control.error : '';
    if (b?.last_error || controlError) return '行动尚未开始 · ' + name + '错误：' + (b.last_error || controlError);
    if (!b?.present) return isAgy
      ? '行动尚未开始 · Antigravity 引擎未连接，请点手机桌面「深渊天平-一键启动」或启动 agy_story_worker.py；可取消退还。'
      : '行动尚未开始 · Operit 桥接未连接，请在 Operit 开启故事桥接；可取消退还。';
    if (b.phase === 'starting') return '行动尚未开始 · ' + name + '正在启动……';
    if (!b.running || b.phase === 'paused') return '行动尚未开始 · ' + name + '未启动或已暂停；可取消退还。';
    if (b.phase === 'error') return '行动尚未开始 · ' + name + '运行异常，请查看连接详情。';
    return '';
  }

  const isFullCurtainMode = () => prefs.displayMode === 'curtain';
  const isStagedMode = () => prefs.displayMode !== 'curtain';
  const isCurtainMode = isFullCurtainMode;
  const active = () => ['preparing', 'queued', 'generating', 'validating', 'awaiting_review', 'refund_pending'].includes(snapshot?.task?.status);
  const hasPreview = () => !!(streamPreview && active() && streamPreview.request_id === snapshot?.task?.request_id);
  const hasStagedActivePreview = () => isStagedMode() && hasPreview()
    && stagedRevealReqId === streamPreview.request_id
    && Array.isArray(streamPreview.messages) && streamPreview.messages.length > 0;
  const hasRetainedPreview = () => isStagedMode()
    && Boolean(retainedPreview && Array.isArray(retainedPreview.messages) && retainedPreview.messages.length > 0);
  const activeReaderPreview = () => hasStagedActivePreview()
    ? streamPreview
    : (hasRetainedPreview() ? retainedPreview : null);
  const hasPreviewNodes = () => Boolean(activeReaderPreview());
  const isNpcThoughtMsg = m => Boolean(
    m && m.kind === 'thought' && m.speaker !== '徐志北'
  );
  const isGalgameMobileActive = () => Boolean(
    (prefs.stageMode || 'galgame') === 'galgame' && isMobileViewport()
  );
  const isHiddenNpcThoughtMsg = m => isNpcThoughtMsg(m) && !getNpcThoughtAccess(m.speaker).canReveal;
  function getNpcThoughtAccess(speaker) {
    const who = String(speaker || '').trim();
    const isHeroine = Boolean(who && PEOPLE.includes(who));
    const cStats = isHeroine ? getLiveCharStats(who) : null;
    const passiveLv = cStats?.passiveLv || 0;
    const unlocked = passiveLv >= 1;
    const enabled = prefs.insightThoughts !== false;
    return { speaker: who, isHeroine, cStats, passiveLv, unlocked, enabled, canReveal: unlocked && enabled };
  }
  function hasAnyUnlockedInsight() {
    return PEOPLE.some(name => (getLiveCharStats(name)?.passiveLv || 0) >= 1);
  }
  function insightAccessSig() {
    const on = prefs.insightThoughts !== false ? '1' : '0';
    return on + ':' + PEOPLE.map(n => ((getLiveCharStats(n)?.passiveLv || 0) >= 1 ? '1' : '0')).join('');
  }
  const isSkippedFocalBeatMsg = m => Boolean(
    isGalgameMobileActive() && isNpcThoughtMsg(m)
  );
  function firstVisibleMessageIndex(msgs) {
    if (!Array.isArray(msgs) || !msgs.length) return 0;
    const idx = msgs.findIndex(m => !isSkippedFocalBeatMsg(m));
    return idx >= 0 ? idx : 0;
  }
  function countTrailingNpcThoughts(msgs, startIdx) {
    if (!Array.isArray(msgs) || startIdx < 0) return 0;
    let count = 0;
    while (startIdx + count < msgs.length && isNpcThoughtMsg(msgs[startIdx + count])) {
      count += 1;
    }
    return count;
  }
  function packGalgameRevealed(msgs, baseRevealed) {
    if (!Array.isArray(msgs) || !msgs.length) return 0;
    let rev = Math.max(1, Math.min(msgs.length, Number(baseRevealed) || 1));
    if (!isGalgameMobileActive()) return rev;
    while (rev < msgs.length && isNpcThoughtMsg(msgs[rev - 1])) {
      rev += 1;
    }
    if (!isNpcThoughtMsg(msgs[rev - 1])) {
      rev += countTrailingNpcThoughts(msgs, rev);
    }
    return Math.min(msgs.length, rev);
  }
  function resolveFocalAudioIndex(msgs, revealedCount) {
    if (!Array.isArray(msgs) || !msgs.length) return -1;
    const end = Math.min(msgs.length, Math.max(0, Number(revealedCount) || 0)) - 1;
    if (end < 0) return -1;
    if (isGalgameMobileActive()) {
      for (let i = end; i >= 0; i -= 1) {
        if (!isNpcThoughtMsg(msgs[i])) return i;
      }
    }
    return end;
  }
  function clearStagedState({ keepToast = false } = {}) {
    stagedRevealReqId = '';
    stagedPrewarmingReqId = '';
    stagedPrewarmToken += 1;
    retainedPreview = null;
    resumeRetainedContext = null;
    waitingAtPreviewEnd = false;
    inlineSettleOpen = false;
    reviewOverlayRequested = false;
    inlineSettleDiagLoadedReqId = '';
    if (!keepToast) {
      bgSettleToastText = '';
      if (bgSettleToastTimer !== null) {
        clearTimeout(bgSettleToastTimer);
        bgSettleToastTimer = null;
      }
    }
  }
  function showBgSettleDoneToast(text = '天平已落印 ✓') {
    bgSettleToastText = text;
    if (bgSettleToastTimer !== null) clearTimeout(bgSettleToastTimer);
    syncBgSettleUI();
    bgSettleToastTimer = setTimeout(() => {
      bgSettleToastTimer = null;
      bgSettleToastText = '';
      syncBgSettleUI();
    }, 2200);
  }
  function migratePreviewAudioKeys(fromReqId, toPrefix) {
    if (!fromReqId || !toPrefix) return false;
    const oldPrefix = 'preview:' + fromReqId + ':';
    if (oldPrefix === toPrefix) return false;
    for (const [k, v] of [...audioCache.entries()]) {
      if (k.startsWith(oldPrefix)) {
        audioCache.set(toPrefix + k.slice(oldPrefix.length), v);
      }
    }
    for (const [k, v] of [...prosodyModCache.entries()]) {
      if (k.startsWith(oldPrefix)) {
        rememberProsodyMod(toPrefix + k.slice(oldPrefix.length), v);
      }
    }
    let migratedSpeaking = false;
    if (speakingMessageId && speakingMessageId.startsWith(oldPrefix)) {
      speakingMessageId = toPrefix + speakingMessageId.slice(oldPrefix.length);
      migratedSpeaking = true;
    }
    if (audioMessage && audioMessage.id && audioMessage.id.startsWith(oldPrefix)) {
      audioMessage.id = toPrefix + audioMessage.id.slice(oldPrefix.length);
    }
    return migratedSpeaking;
  }
  function resolveEffectiveVoiceScript(m, config) {
    if (!m || typeof m !== 'object') return { script: '', polished: false };
    const tier = String(config?.__settings__?.voice_tier || activeVoiceTier || 'free').trim().toLowerCase();
    const vmap = (m.voice_scripts && typeof m.voice_scripts === 'object') ? m.voice_scripts : null;
    const tiered = (vmap && typeof vmap[tier] === 'string' && vmap[tier].trim()) ? vmap[tier].trim() : '';
    const direct = (typeof m.voice_script === 'string' && m.voice_script.trim()) ? m.voice_script.trim() : '';
    const script = tiered || direct;
    const polished = Boolean(script && (m.voice_director_polished === true || Boolean(tiered)));
    return { script, polished };
  }

  async function prewarmFirstLineForCurtain(msgs, reqId, firstIdx = 0, timeoutMs = 2600) {
    if (!cache.voice || !gesture || document.hidden || !Array.isArray(msgs) || !msgs[firstIdx]) return false;
    try {
      const config = await loadVoiceConfig();
      if (!config || !cache.voice || document.hidden) return false;
      const m = withContextHint(msgs[firstIdx], msgs, firstIdx);
      const who = resolveVoiceSpeaker(m, config);
      if (!who) return false;
      const cfg = resolveEffectiveVoiceCfg(who, config, m);
      if (!cfg) return false;
      const isEdge = String(cfg.voice).startsWith('edge:');
      if (!isEdge && !(await ensureFishKeyReady())) return false;
      const id = 'preview:' + reqId + ':' + firstIdx;
      const prosodyMod = resolveFrozenProsodyMod(id, m, who);
      const { script: effScript, polished: effPolished } = resolveEffectiveVoiceScript(m, config);
      if (streamPreview && streamPreview.request_id === reqId && streamPreview.voice_director_pending && m.kind === 'dialogue' && VOICED_SPEAKERS.has(m.speaker) && !effPolished) {
        return false;
      }
      const contextHint = effPolished ? '' : String(m.context_hint || '');
      const subtextHint = effPolished ? '' : String(m.subtext_hint || '');
      const cacheKey = audioCacheKey(id, who, cfg, config.__settings__ || {}, prosodyMod, contextHint, subtextHint, m.kind === 'thought', effScript, effPolished);
      const existing = audioCache.get(cacheKey);
      if (existing && urls.has(existing)) return true;
      const extra = {};
      if (contextHint) extra.context_hint = contextHint;
      if (subtextHint) extra.subtext_hint = subtextHint;
      if (effScript) extra.voice_script = effScript;
      if (effPolished) extra.skip_auto_cue = true;
      const thoughtEmo = (!isEdge && cfg._thoughtEmotion) ? cfg._thoughtEmotion : '';
      const payload = VoiceClient.buildPayload(effScript || m.text, cfg, config.__settings__ || {}, thoughtEmo, who, prosodyMod, extra);
      const blob = await VoiceClient.requestAudio(payload, { channel: 'curtain', timeoutMs, maxBytes: 16 * 1024 * 1024 }).catch(() => null);
      if (blob && cache.voice && !document.hidden) {
        const blobUrl = urls.add(blob);
        audioCache.set(cacheKey, blobUrl);
        for (const [key, value] of audioCache) if (!urls.has(value)) audioCache.delete(key);
        return true;
      }
    } catch (_) {}
    return false;
  }
  function isPaidHeroineVoiceTier() {
    const tier = String(activeVoiceTier || 'free').trim().toLowerCase();
    return tier === 'pro' || tier === 'drama';
  }
  function armStagedReveal(pv) {
    if (!isStagedMode() || !pv || !pv.request_id) return;
    const isEarly = pv.stage === 'streaming' && pv.early_ready === true;
    const isSettlingReady = ['settling', 'settling_retry'].includes(pv.stage) && pv.stage1_ready !== false;
    if (!isEarly && !isSettlingReady) return;
    if (!Array.isArray(pv.messages) || !pv.messages.length) return;
    if (stagedRevealReqId === pv.request_id) {
      if (isGalgameMobileActive() && streamPreview && streamPreview.request_id === pv.request_id) {
        const packed = packGalgameRevealed(streamPreview.messages, Math.max(1, streamPreview.revealed || 1));
        if (packed !== streamPreview.revealed) {
          streamPreview.revealed = packed;
          render();
        }
      }
      if (isSettlingReady && pendingDeferredAudioKey && !pv.voice_director_pending && streamPreview && streamPreview.request_id === pv.request_id) {
        const curFocus = resolveFocalAudioIndex(streamPreview.messages, streamPreview.revealed);
        const curKey = 'preview:' + pv.request_id + ':' + curFocus;
        if (curKey === pendingDeferredAudioKey && curFocus >= 0 && speakingMessageId !== curKey) {
          const curMsg = streamPreview.messages[curFocus];
          pendingDeferredAudioKey = '';
          if (curMsg && !isHiddenNpcThoughtMsg(curMsg)) {
            void speak(withContextHint(curMsg, streamPreview.messages, curFocus), curKey);
          }
        }
      }
      controls();
      return;
    }
    if (resumeRetainedContext || retainedPreview) {
      const carry = resumeRetainedContext || retainedPreview;
      if (carry?.request_id && carry.request_id !== pv.request_id) {
        migratePreviewAudioKeys(carry.request_id, 'preview:' + pv.request_id + ':');
      }
      const baseCarryRev = Math.min(pv.messages.length, Math.max(1, carry?.revealed || 1));
      const keepRev = isGalgameMobileActive() ? packGalgameRevealed(pv.messages, baseCarryRev) : baseCarryRev;
      if (streamPreview && streamPreview.request_id === pv.request_id) {
        streamPreview.revealed = keepRev;
      }
      stagedRevealReqId = pv.request_id;
      stagedPrewarmingReqId = '';
      retainedPreview = null;
      resumeRetainedContext = null;
      inlineSettleOpen = false;
      reviewOverlayRequested = false;
      render();
      controls();
      return;
    }
    if (stagedPrewarmingReqId === pv.request_id) return;
    const token = ++stagedPrewarmToken;
    stagedPrewarmingReqId = pv.request_id;
    updateStageCurtain();
    void (async () => {
      const firstIdx = firstVisibleMessageIndex(pv.messages);
      const preBaseRev = Math.min(pv.messages.length, Math.max(pv.revealed || 0, firstIdx + 1));
      const prePackedRev = isGalgameMobileActive()
        ? packGalgameRevealed(pv.messages, preBaseRev)
        : preBaseRev;
      const preTargetIdx = resolveFocalAudioIndex(pv.messages, prePackedRev);
      const deferPaidEarly = Boolean(isEarly && (isPaidHeroineVoiceTier() || pv.voice_director_pending));
      if (!deferPaidEarly) {
        await prewarmFirstLineForCurtain(pv.messages, pv.request_id, preTargetIdx >= 0 ? preTargetIdx : firstIdx, isEarly ? 1400 : 2600);
      }
      if (token !== stagedPrewarmToken || !isStagedMode()) return;
      if (!streamPreview || streamPreview.request_id !== pv.request_id || !active()) {
        if (stagedPrewarmingReqId === pv.request_id) stagedPrewarmingReqId = '';
        return;
      }
      stagedPrewarmingReqId = '';
      stagedRevealReqId = pv.request_id;
      const baseFirstRev = Math.min(streamPreview.messages.length, Math.max(streamPreview.revealed || 0, firstIdx + 1));
      streamPreview.revealed = isGalgameMobileActive()
        ? packGalgameRevealed(streamPreview.messages, baseFirstRev)
        : baseFirstRev;
      waitingAtPreviewEnd = false;
      uiCue('curtain_lift');
      render();
      controls();
      latest();
      const focusIdx = resolveFocalAudioIndex(streamPreview.messages, streamPreview.revealed);
      const firstMsg = focusIdx >= 0 ? streamPreview.messages[focusIdx] : null;
      if (firstMsg && !isHiddenNpcThoughtMsg(firstMsg)) {
        const firstId = 'preview:' + pv.request_id + ':' + focusIdx;
        if (deferPaidEarly) {
          pendingDeferredAudioKey = firstId;
        } else if (speakingMessageId !== firstId) {
          pendingDeferredAudioKey = '';
          void speak(withContextHint(firstMsg, streamPreview.messages, focusIdx), firstId);
        }
      }
      if (!deferPaidEarly && streamPreview.messages.length > streamPreview.revealed) {
        schedulePrefetchWindow(streamPreview.messages, 'preview:' + pv.request_id, streamPreview.revealed);
      }
    })();
  }
  async function loadInlineSettleDiagnostics(reqId) {
    const pre = $('inlineSettleLogPre');
    if (!pre) return;
    const key = String(reqId || '').trim();
    if (key && inlineSettleDiagLoadedReqId === key && pre.textContent && !pre.textContent.startsWith('正在读取')) return;
    pre.textContent = '正在读取失败诊断日志…';
    try {
      const qs = key ? ('?request_id=' + encodeURIComponent(key)) : '';
      const res = await fetch('/api/story/diagnostics' + qs, { cache: 'no-store' });
      const data = await res.json();
      const text = (data && typeof data.copy_text === 'string' && data.copy_text.trim())
        ? data.copy_text
        : ('【异常摘要】\n错误：' + (retainedPreview?.error || snapshot?.task?.error || '未知异常') + '\n请求：' + (key || '无'));
      pre.textContent = text;
      inlineSettleDiagLoadedReqId = key;
    } catch (err) {
      pre.textContent = '读取诊断日志失败：' + (err?.message || err) + '\n错误摘要：' + (retainedPreview?.error || snapshot?.task?.error || '未知异常');
    }
  }
  function syncBgSettleUI() {
    const pill = $('bgSettlePill');
    const sheet = $('inlineSettleSheet');
    const isAct = active();
    const hasRet = hasRetainedPreview();
    const hasActPv = hasStagedActivePreview();

    if (pill) {
      pill.classList.remove('is-settling', 'is-done', 'is-error', 'is-review');
      if (hasRet && !isAct && ['failed', 'interrupted'].includes(retainedPreview.status)) {
        pill.hidden = false;
        pill.classList.add('is-error');
        pill.textContent = '! 记录受阻';
        pill.title = '本幕记录受阻 · 点击查看详情或续接';
        pill.setAttribute('aria-label', '本幕记录受阻，点击查看详情或续接');
      } else if (hasRet && retainedPreview.status === 'awaiting_review') {
        pill.hidden = false;
        pill.classList.add('is-review');
        pill.textContent = '! 脉络待定';
        pill.title = '脉络待定 · 点击展开审阅裁夺';
        pill.setAttribute('aria-label', '脉络待定，点击展开审阅裁夺');
      } else if (hasRet && isAct) {
        pill.hidden = false;
        pill.classList.add('is-settling');
        pill.textContent = '⟳ 重新整理…';
        pill.title = '正在重新整理本幕因果，可继续阅读';
        pill.setAttribute('aria-label', '重新整理因果中');
      } else if (hasActPv) {
        const retrying = streamPreview.stage === 'settling_retry';
        pill.hidden = false;
        pill.classList.add('is-settling');
        pill.textContent = retrying ? '⟳ 细校细节…' : '⟳ 记入因果…';
        pill.title = retrying ? '正在细致校对本幕因果细节' : '正在将本幕记入因果，读完后无缝展开抉择';
        pill.setAttribute('aria-label', retrying ? '细致校对因果中' : '记入因果中');
      } else if (bgSettleToastText) {
        pill.hidden = false;
        pill.classList.add('is-done');
        pill.textContent = bgSettleToastText;
        pill.title = '本幕因果已记入';
        pill.setAttribute('aria-label', bgSettleToastText);
      } else {
        pill.hidden = true;
      }
    }

    if (sheet) {
      const canShowSheet = Boolean(
        inlineSettleOpen && hasRet && !isAct && ['failed', 'interrupted'].includes(retainedPreview.status)
      );
      if (!canShowSheet) {
        sheet.hidden = true;
        if ($('inlineSettleLogDetails')) $('inlineSettleLogDetails').open = false;
      } else {
        sheet.hidden = false;
        const hasCp = Boolean(retainedPreview.has_stage1_checkpoint || snapshot?.task?.has_stage1_checkpoint);
        if ($('inlineSettleBadge')) {
          $('inlineSettleBadge').textContent = '!';
        }
        if ($('inlineSettleTitle')) {
          $('inlineSettleTitle').textContent = hasCp
            ? '本幕已保留 · 仅因果记录受阻'
            : '本幕记录中断 · 已退还体力';
        }
        if ($('inlineSettleSub')) {
          const errText = retainedPreview.error || snapshot?.task?.error || '因果核验未能完成';
          $('inlineSettleSub').textContent = hasCp
            ? (errText + ' · 本幕剧情已妥善留存，点击下方即可续接记录，无需重新演绎。')
            : (errText + ' · 体力已全额退还，可展开详情或重试。');
        }
        const busy = baseBlocked();
        if ($('inlineSettleRetryBtn')) {
          $('inlineSettleRetryBtn').textContent = hasCp ? '续接记录（保留本幕）' : '重新尝试本幕';
          $('inlineSettleRetryBtn').disabled = busy;
        }
        if ($('inlineSettleFullRetryBtn')) {
          $('inlineSettleFullRetryBtn').hidden = !hasCp;
          $('inlineSettleFullRetryBtn').disabled = busy;
        }
        if ($('inlineSettleCopyDiagBtn')) {
          $('inlineSettleCopyDiagBtn').disabled = false;
        }
      }
    }
  }
  const baseBlocked = () => posting || polling || progressing || catchingUp || fusionBusy || shopBusy || wardrobeBusy || enqueueBusy || !online || !storageOK || ![2, 3].includes(snapshot?.interaction_protocol) || !!cache.pending || !!inkCommit || active();
  const canDecide = () => !!snapshot?.playback?.segment_id && snapshot.playback.completed;
  const blocked = () => baseBlocked() || !canDecide();
  const current = () => history.find(t => t.id === snapshot?.playback?.segment_id);
  const progression = () => snapshot?.world?.progression;
  const provisionalStaminaUsed = () => Math.max(0, Number(snapshot?.cluster?.provisional_stamina_used || 0));
  const effectiveStamina = (w = snapshot?.world) => {
    const pg = w?.progression;
    const raw = Number(pg?.stamina);
    const base = Number.isFinite(raw) ? raw : 100;
    return Math.max(0, base - provisionalStaminaUsed());
  };
  const resting = () => !!progression() && (progression().runtime.phase === 'resting' || (snapshot?.task?.reservation?.status !== 'held' && effectiveStamina() < (progression().minimum ?? COSTS.A)));
  const PURE_RECOVERY_RE = /^\s*使用恢复道具\s*[：:]?\s*ITEM-\d+(?:\s*[×xX*]\s*[1-9]\d*)?\s*[。！!]?\s*$/;
  const PURE_PAUSE_RE = /^\s*[（(]?\s*(?:我|请)?(?:先)?(?:停一下|停下来|停下|停手|停|住手|别继续|不要了|放开我|到此为止|暂停|结束|停止)(?:接触|亲吻|拥抱|动作|互动)?[吧。！!…\s]*[）)]?[。！!\s]*$/;
  function recoveryPreview(effect, pg, quantity = 1) {
    const budget = Math.max(0, Number(pg?.item_budget || 0));
    const room = Math.max(0, Number(pg?.stamina_max || 100) - Number(pg?.stamina || 0));
    if (!room) return '体力已满 · 不消耗';
    if (!budget) return '额度已用完 · 不消耗';
    const nominal = effect * Math.min(quantity, Math.ceil(Math.min(room, budget) / effect));
    const gain = Math.min(room, budget, nominal);
    return `回体 +${gain} · 余 ${budget - gain}` + (gain < nominal ? ` · 溢出 ${nominal - gain}` : '');
  }
  function energyHint(w) {
    const pg = w.progression, g = staminaGuard(w);
    const effSt = effectiveStamina(w);
    if (pg.runtime?.phase === 'resting' || effSt < (pg.minimum ?? COSTS.A)) {
      return `体力 ${effSt}/${pg.stamina_max || 100} · 补给余额 ${pg.item_budget} · 可暂停、休息或恢复`;
    }
    const tiers = ['A','B','C'];
    const fees = tiers.map(k => `${k} ${optionCost(k,w)}`).join(' · ');
    const notes = [fees + ' 体力', `自定义暂扣 ${customReserveCost(w)}，按实退差`];
    if (pg.continuation) notes.push('续拍');
    if (pg.host_endure_level) notes.push(`续航 L${pg.host_endure_level}`);
    if (g.active) notes.push(`护底 ${g.floor}`);
    if (isIntimateActive(w) && pg.vigor_costs) {
      notes.push('下一拍基础耗耐 ' + tiers.map(k => pg.vigor_costs[k]).join('/'));
      if (w.intimate?.host_phys?.climax >= 80) notes.push('维持时进度增量减半，体耗照计，可免费停下');
      if (w.intimate?.host_phys?.refractory) notes.push('恢复中，可交流或休息');
    }
    return notes.join(' · ');
  }
  function energyControls(ready, rest, previewOn) {
    let row = $('energyChoices');
    if (!row) {
      row = node('div', 'item-card-actions');
      row.id = 'energyChoices';
      const hint = node('small', 'recovery-hint');
      hint.id = 'energySummary';
      hint.style.flexBasis = '100%';
      row.append(hint);
      for (const [label,text,id] of [['停一下 · 免费','停一下。','CUSTOM'],['休息 · 免费','继续休息','REST']]) {
        const btn = node('button','btn-outline',label);
        btn.type = 'button';
        btn.onclick = () => void enqueue(text,null,id);
        row.append(btn);
      }
      $('resourceStatus').after(row);
    }
    row.hidden = !ready || previewOn || !progression();
    row.style.display = row.hidden ? 'none' : '';
    row.lastElementChild.hidden = rest;
    if (!row.hidden) {
      const label = energyHint(snapshot.world);
      if (row.firstElementChild.textContent !== label) row.firstElementChild.textContent = label;
    }
    for (const b of row.querySelectorAll('button')) b.disabled = blocked();
  }
  const afford = n => !progression() || effectiveStamina() >= n;
  const ordinaryBlocked = () => blocked() || resting();
  const canTransactDeterministic = () => online && !posting && !progressing && !catchingUp
    && !active() && !shopBusy && !clusterSealBusy && !enqueueBusy && !cache.pending && !inkCommit && !!snapshot?.revision
    && (!snapshot?.playback?.segment_id || snapshot.playback.completed);

  function isClusterSealRequiredError(err) {
    const msg = String(err?.message || err || '');
    return err?.status === 409 && (msg.includes('cluster_seal_required') || msg.includes('未落印'));
  }

  async function runWithClusterSealRetry(fn, { reason = 'auto_before_op' } = {}) {
    try {
      return await fn();
    } catch (err) {
      if (!isClusterSealRequiredError(err)) throw err;
      toast('本场尚有未落印交锋，正在自动汇总落印…');
      const sealed = await ensureClusterSealedBeforeOp(reason, { quiet: true, force: true });
      if (!sealed) {
        const abortErr = new Error(err?.message || '自动落印未完成');
        abortErr.__sealHandled = true;
        throw abortErr;
      }
      return await fn();
    }
  }

  function transactBlockReason() {
    if (!online) return '未连接本地服务';
    if (shopBusy) return '正在处理…';
    if (inkCommit) return '正在提交行动…';
    if (posting || progressing || catchingUp || active() || cache.pending) return '当前有行动处理中';
    if (!snapshot?.revision) return '正在同步存档状态…';
    if (snapshot?.playback?.segment_id && !snapshot.playback.completed) return '请先演播完本段';
    return '';
  }

  function makeReqId(prefix) {
    return prefix + '-' + (crypto.randomUUID
      ? crypto.randomUUID()
      : Date.now().toString(36) + '-' + Math.random().toString(36).slice(2));
  }

  function describeSystemEffect(eff, usageMode = '') {
    const s = String(eff || '').trim();
    if (!s) return '';
    let m = /^host_stamina:([1-9]\d*)$/.exec(s);
    if (m) return '体力 +' + m[1];
    m = /^host_cap:stamina:([1-9]\d*)(?::(.*))?$/.exec(s);
    if (m) return '♾ 随身常驻 · 宿主体力上限 +' + m[1];
    m = /^host_endure:(L[1-3]):(.+)$/.exec(s);
    if (m) {
      const lvDesc = m[1] === 'L3' ? 'L3 恒息省耗+耐力减半+休整回体' : (m[1] === 'L2' ? 'L2 行动省耗+耐力减半' : 'L1 行动省耗');
      return '♾ 随身常驻 · 宿主续航 ' + lvDesc;
    }
    m = /^host_vital:([1-9]\d*):(L[1-3]):(.+)$/.exec(s);
    if (m) {
      const lvDesc = m[2] === 'L3' ? 'L3 恒息' : (m[2] === 'L2' ? 'L2 省耗减半' : 'L1 省耗');
      return '♾ 随身常驻 · 体力上限 +' + m[1] + ' & ' + lvDesc;
    }
    m = /^aura:([^:]{1,20}):(L[1-2]):(.+)$/.exec(s);
    if (m) {
      const lvText = m[2] === 'L2' ? 'L2 催化 · ' : 'L1 轻氛 · ';
      return '♾ 长期常驻 · ' + lvText + m[1];
    }
    m = /^buff:([^:]{1,20}):([1-9]\d*):(L[1-3]):(sensual|physiology|medical|stealth|proxy|mental):(actor|host|zone):(.+)$/.exec(s);
    if (m) {
      const bName = m[1];
      const turns = m[2];
      const lv = m[3];
      const dom = m[4];
      const scope = m[5];
      const domMeta = BUFF_DOMAIN_META[dom] || { label: '状态' };
      const scopeTxt = BUFF_SCOPE_LABELS[scope] ? ('·' + BUFF_SCOPE_LABELS[scope]) : '';
      const prefix = dom === 'sensual'
        ? (lv === 'L3' ? 'L3 强效 · ' : (lv === 'L2' ? 'L2 催化 · ' : 'L1 轻氛 · '))
        : (domMeta.label + ' · ');
      const suffix = '（' + turns + '回合' + scopeTxt + '）';
      if (usageMode === 'reusable_tool') return '♾ 永久器物 · 每次 ' + prefix + bName + suffix;
      if (usageMode === 'gift') return '赠予触发 · ' + prefix + bName + suffix;
      return prefix + bName + suffix;
    }
    m = /^buff:([^:]{1,20}):([1-9]\d*)(?::(L[1-3]):(.*)|:(.*))?$/.exec(s);
    if (m) {
      const lv = m[3] || '';
      const lvText = lv === 'L3' ? 'L3 强效 · ' : (lv === 'L2' ? 'L2 催化 · ' : (lv === 'L1' ? 'L1 轻氛 · ' : '增益：'));
      if (usageMode === 'reusable_tool') {
        return '♾ 永久器物 · 每次 ' + lvText + m[1] + '（' + m[2] + '回合）';
      }
      if (usageMode === 'gift') {
        return '赠予触发 · ' + lvText + m[1] + '（' + m[2] + '回合）';
      }
      return lvText + m[1] + '（' + m[2] + '回合）';
    }
    m = /^(?:deploy_device|device):(camera_pro|camera|audio|aroma)$/.exec(s);
    if (m) {
      if (m[1] === 'camera_pro') return '抗扫描加密监控（永久）';
      if (m[1] === 'camera') return '远程隐蔽画面（永久）';
      if (m[1] === 'audio') return '远程隐蔽拾音（永久）';
      return '♾ 同室被动扩香光环（永久）';
    }
    m = /^costume:(.+)$/.exec(s);
    if (m) return '穿搭效果：' + m[1];
    return '';
  }

  function buildCombinedDefaultAction(items) {
    if (!Array.isArray(items) || !items.length) return '';
    if (items.length === 1) return items[0].defaultAction || '';
    const parts = items.map(it => String(it.defaultAction || it.label || '').replace(/^[（(]|[）)]$/g, '').trim()).filter(Boolean);
    return parts.length ? ('（' + parts.join('，并顺手') + '）') : '';
  }

  function rebuildBatchAttachment(items) {
    const clean = (items || []).filter(x => x && x.operation);
    if (!clean.length) return null;
    if (clean.length === 1) {
      return { operation: clean[0].operation, label: clean[0].label, defaultAction: clean[0].defaultAction || '', items: [clean[0]] };
    }
    return {
      operation: { code: 'batch_item_actions', actions: clean.map(x => x.operation) },
      label: '🎒 组合道具（' + clean.length + ' 项）',
      defaultAction: buildCombinedDefaultAction(clean),
      items: clean
    };
  }

  function removeAttachedItemAt(idx) {
    if (!pendingItemAttachment) return;
    if (Array.isArray(pendingItemAttachment.items) && pendingItemAttachment.items.length > 1) {
      const next = pendingItemAttachment.items.filter((_, i) => i !== idx);
      pendingItemAttachment = rebuildBatchAttachment(next);
    } else {
      pendingItemAttachment = null;
    }
    renderSheetAttachBar();
    renderWorld(true);
    controls();
  }

  function attachOperationToComposer({ operation, label, defaultAction, append = false }) {
    const prevInput = String($('input')?.value || '');
    const prevAttach = pendingItemAttachment;
    const isBatchable = operation && (operation.code === 'transfer_item' || operation.code === 'use_item');
    const existingList = (
      pendingItemAttachment && Array.isArray(pendingItemAttachment.items)
      && pendingItemAttachment.items.every(x => x?.operation && (x.operation.code === 'transfer_item' || x.operation.code === 'use_item'))
    ) ? pendingItemAttachment.items.slice() : [];

    if (isBatchable && (append || existingList.length > 0)) {
      if (existingList.length >= 4) {
        toast('单轮最多组合挂载 4 项道具动作');
        return;
      }
      const stockMap = new Map((snapshot?.world?.items || []).map(it => [it.id, Number(it.quantity) || 1]));
      const nextEntry = { operation, label, defaultAction: defaultAction || '' };
      const candidate = [...existingList, nextEntry];
      const usedById = new Map();
      for (const ent of candidate) {
        const op = ent.operation;
        const stock = stockMap.get(op.item_id) || 1;
        const q = Math.max(1, Number(op.quantity) || 1);
        const sum = (usedById.get(op.item_id) || 0) + q;
        if (sum > stock) {
          toast('该道具累计挂载数量已达库存上限（现有 ' + stock + ' 份）');
          return;
        }
        usedById.set(op.item_id, sum);
      }
      if (prevAttach && !existingList.length && !window.confirm('替换当前挂载？取消可保留原输入与动作。')) return;
      const nextAttachment = rebuildBatchAttachment(candidate);
      const combinedDraft = nextAttachment.defaultAction || '';
      if (!append && combinedDraft && prevInput.trim() && prevInput.trim() !== combinedDraft.trim() &&
          !window.confirm('用组合动作替换未发送的草稿？取消会保留原输入和原挂载。')) return;
      pendingItemAttachment = nextAttachment;
      bagPickerState = null;
      if (append) {
        renderSheetAttachBar();
        renderWorld(true);
        controls();
        toast('已加入本轮道具组合（当前 ' + candidate.length + '/4 项），可继续添加或一键去发送');
        return;
      }
      if (combinedDraft) {
        syncDraftInputs(combinedDraft);
        save();
      }
    } else {
      if (prevAttach && JSON.stringify(prevAttach.operation) !== JSON.stringify(operation) && typeof window !== 'undefined' && typeof window.confirm === 'function') {
        const okSwap = window.confirm('当前已挂载「' + prevAttach.label + '」。是否替换为「' + label + '」？（点取消将保持原挂载与原输入不变）');
        if (!okSwap) return;
      }
      pendingItemAttachment = {
        operation,
        label,
        defaultAction: defaultAction || '',
        items: isBatchable ? [{ operation, label, defaultAction: defaultAction || '' }] : null
      };
      bagPickerState = null;
      if (!prevInput.trim() && defaultAction) {
        syncDraftInputs(defaultAction);
        save();
      }
    }
    renderSheetAttachBar();
    if ($('worldDialog')?.open) $('worldDialog').close();
    openComposerSheet({ focus: true });
  }

  async function handleShopUpdatedEvent() {
    await loadShop(true);
    scheduleRestore(30);
  }

  async function deleteDynamicShopItem(item) {
    if (!item || !item.id || !canTransactDeterministic()) return;
    if (typeof window !== 'undefined' && typeof window.confirm === 'function' && !window.confirm('确认从动态货架下架「' + (item.name || item.id) + '」吗？')) return;
    haptic(10);
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('shop/dynamic/' + encodeURIComponent(item.id), {
        save_epoch: cache.epoch,
        base_revision: snapshot?.revision || '',
        request_id: makeReqId('shopdel')
      }, 'DELETE'));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      toast('已下架动态商品「' + item.name + '」');
      await loadShop(true);
    } catch (e) {
      if (!e?.__sealHandled) toast(e.message || '下架失败，已刷新商城');
      await loadShop(true);
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function loadShop(force = false, { silentStart = false } = {}) {
    if (shopLoading && !force) return;
    if (!force && shopCatalog && shopCatalog.revision === snapshot?.revision && shopCatalog.save_epoch === cache.epoch) return;
    const seq = ++shopSequence, epoch = cache.epoch;
    shopLoading = true;
    shopError = '';
    if (!silentStart && $('worldDialog')?.open && activeHubTab === 'shop') renderWorld(true);
    try {
      const data = await api('shop');
      if (seq === shopSequence && epoch === cache.epoch && data.save_epoch === epoch) shopCatalog = data;
    } catch (e) {
      if (seq !== shopSequence) return;
      shopError = e.message || '商城目录加载失败';
    } finally {
      if (seq !== shopSequence) return;
      shopLoading = false;
      if ($('worldDialog')?.open && activeHubTab === 'shop') renderWorld(true);
    }
  }

  function locateItemInBag(itemId, { openActionPicker = false, tacticalTip = '' } = {}) {
    if (!itemId) return;
    justAcquiredItemId = itemId;
    if (justAcquiredTimer) clearTimeout(justAcquiredTimer);
    justAcquiredTimer = setTimeout(() => {
      justAcquiredItemId = '';
      document.querySelectorAll('.item-card.is-just-acquired').forEach(el => el.classList.remove('is-just-acquired'));
    }, 6500);
    if (openActionPicker) {
      const w = snapshot?.world;
      const found = (w?.items || []).find(it => it && it.id === itemId);
      const castHere = (w?.cast || []).filter(n => n && n !== '徐志北' && n !== '徐承邺');
      const eff = String(found?.fields?.['系统效果'] || '');
      const isHostLaw = /^host_(?:cap|endure|vital):/.test(eff);
      const mode = found?.usage_mode || found?.fields?.['使用模式'] || '';
      if (isHostLaw) {
        toast('♾ 宿主体能法则随身持有即永久生效，无需额外启用');
      } else if (mode === 'deployable_device' || /^(?:deploy_device|device):/.test(eff)) {
        bagPickerState = { mode: 'deploy', itemId, spot: DEPLOY_SPOT_PRESETS[0], hidden: true };
      } else if (mode === 'consumable_target' || mode === 'reusable_tool') {
        bagPickerState = { mode: 'use', itemId, target: castHere[0] || '室内氛围', qty: 1 };
      } else if (castHere.length && found?.giftable !== false) {
        bagPickerState = { mode: 'gift', itemId, recipient: castHere[0], qty: 1 };
      }
    }
    activeBagSubTab = 'held';
    activeBagHeldCat = 'all';
    bagHeldSearch = '';
    openHub('bag');
    requestAnimationFrame(() => {
      const targetEl = document.querySelector('#worldContent .item-card[data-item-id="' + CSS.escape(itemId) + '"]');
      if (targetEl) targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
    if (tacticalTip) {
      toast('💡 破局用法：' + tacticalTip);
    }
  }

  function showItemAcquiredModal(receipt = {}, meta = {}) {
    const dlg = $('itemAcquiredDialog');
    const body = $('itemAcquiredBody');
    if (!dlg || !body) return;
    const kind = meta.kind || receipt.kind || 'shop_redeem';
    const eyebrowMap = {
      item_combine: '炼制工坊 · AI 融合炼成',
      shop_custom_buy: '深渊定制工坊 · 炼成并入囊',
      shop_custom_list: '深渊定制工坊 · 已上架货架',
      shop_redeem: '系统商城 · 购入回执'
    };
    const titleMap = {
      item_combine: '融合炼成新道具',
      shop_custom_buy: '定制奇物已入囊',
      shop_custom_list: '定制方案已上架',
      shop_redeem: '道具已入囊'
    };
    if ($('itemAcquiredEyebrow')) $('itemAcquiredEyebrow').textContent = eyebrowMap[kind] || '深渊天平 · 收获回执';
    if ($('itemAcquiredHeading')) $('itemAcquiredHeading').textContent = titleMap[kind] || '道具已入囊';
    body.innerHTML = '';

    const itemName = receipt.item_name || meta.item_name || '未命名道具';
    const itemId = receipt.item_id || '';
    const shopId = receipt.shop_id || '';
    const itemDesc = receipt.item_desc || meta.item_desc || '';
    const grade = receipt.grade || meta.grade || '';
    const usageMode = receipt.usage_mode || meta.usage_mode || '';
    const eff = receipt.system_effect || meta.system_effect || '';
    const qty = Number(receipt.quantity || meta.quantity || 1);
    const prefs = Array.isArray(receipt.preferred_by) ? receipt.preferred_by : (Array.isArray(meta.preferred_by) ? meta.preferred_by : []);
    const locationLabel = receipt.location_label || (kind === 'shop_custom_list' ? '深渊典籍 → 商城动态货架' : '委托·行囊 → 随身仓库');
    const tacticalTip = receipt.tactical_tip || meta.tactical_tip || '';

    const heroCard = node('div', 'acquired-hero-card');
    const top = node('div', 'acquired-hero-top');
    top.append(
      node('strong', 'acquired-hero-name', itemName),
      qty > 1 ? node('span', 'item-qty-pill', '× ' + qty) : node('span', 'item-tag', itemId || shopId || '已入库')
    );
    heroCard.append(top);
    if (/^host_(cap|vital):/.test(eff) && Number.isFinite(receipt.cap_gain)) {
      heroCard.append(node('p','',`实际扩容 +${receipt.cap_gain} · 当前体力不变`));
    }

    const tags = node('div', 'item-tags');
    if (grade) tags.append(node('span', 'item-tag is-grade-' + grade.toLowerCase(), grade));
    if (USAGE_MODE_LABELS[usageMode]) {
      tags.append(node('span', 'item-tag' + (usageMode === 'deployable_device' ? ' is-device' : ''), USAGE_MODE_LABELS[usageMode]));
    }
    if (kind === 'item_combine') tags.append(node('span', 'item-tag is-fused', '✦ AI 融合炼制'));
    if (prefs.length) tags.append(node('span', 'item-tag is-effect', '💝 偏好：' + prefs.join(' / ')));
    const wdMeta = receipt.wardrobe || meta.wardrobe || null;
    if (wdMeta && wdMeta.slot) {
      const wSl = WARDROBE_SLOT_LABELS[wdMeta.slot] || wdMeta.slot;
      const wBd = WARDROBE_BOLDNESS_LABELS[wdMeta.boldness || 2] || '贴身';
      tags.append(node('span', 'item-tag is-effect', '👗 ' + wSl + ' · ' + wBd));
    }
    const effLabel = describeSystemEffect(eff, usageMode);
    if (effLabel) tags.append(node('span', 'item-tag is-effect', effLabel));
    heroCard.append(tags);

    if (itemDesc) heroCard.append(node('p', 'acquired-hero-desc', itemDesc));

    if (kind === 'item_combine' && (receipt.base_item_name || receipt.material_item_name)) {
      const recipeLine = node('p', 'acquired-meta-line',
        '⚗️ 融合原料：「' + (receipt.base_item_name || '?') + '」 + 「' + (receipt.material_item_name || '?') + '」'
        + (receipt.ai_remark ? (' · ' + receipt.ai_remark) : '')
      );
      heroCard.append(recipeLine);
    }
    if (tacticalTip) {
      heroCard.append(node('p', 'acquired-tip-box', '💡 破局用法：' + tacticalTip));
    }
    if (Array.isArray(receipt.evicted) && receipt.evicted.length) {
      heroCard.append(node('p', 'acquired-meta-line muted', '♻️ 动态货架已达上限，已自动移出最早定制品：' + receipt.evicted.join('、')));
    }

    const locBox = node('div', 'acquired-loc-box');
    const locLine = '📍 存放位置：' + locationLabel + (itemId ? ('（编号 ' + itemId + '）') : (shopId ? ('（编号 ' + shopId + '）') : ''));
    locBox.append(node('div', 'acquired-loc-main', locLine));
    if (receipt.price !== undefined && kind !== 'shop_custom_list') {
      const ptLine = '消耗 ' + receipt.price + ' 积分' + (receipt.points_after !== undefined ? (' · 剩余积分 ' + receipt.points_after) : '');
      locBox.append(node('div', 'acquired-loc-sub muted', ptLine));
    }
    heroCard.append(locBox);
    body.append(heroCard);

    const actions = node('div', 'confirm-actions acquired-actions');
    const isHostLawModal = /^host_(?:cap|endure|vital):/.test(String(eff || ''));
    const castNowModal = Array.isArray(snapshot?.world?.cast) ? snapshot.world.cast.filter(c => PEOPLE.includes(c)) : [];
    const quickGiftHero = (wdMeta && itemId && kind !== 'shop_custom_list' && castNowModal.length)
      ? (prefs.find(p => castNowModal.includes(p)) || castNowModal[0])
      : '';
    if (quickGiftHero && !ordinaryBlocked()) {
      const quickWearBtn = node('button', 'btn-gold', '👗 直接送给' + quickGiftHero + '并试穿');
      quickWearBtn.type = 'button';
      quickWearBtn.onclick = () => {
        haptic(12);
        dlg.close();
        attachOperationToComposer({
          operation: { code: 'transfer_item', item_id: itemId, recipient: quickGiftHero, quantity: 1, wear_after: true },
          label: '👗 赠予并请' + quickGiftHero + '试穿「' + itemName + '」',
          defaultAction: buildWardrobeCarryPrompt(quickGiftHero, itemName, wdMeta.slot, wdMeta.boldness, true),
        });
      };
      actions.append(quickWearBtn);
    }
    if (itemId && kind !== 'shop_custom_list') {
      const locateBtn = node('button', 'btn-outline', '前往行囊定位查看');
      locateBtn.type = 'button';
      locateBtn.onclick = () => {
        haptic(10);
        dlg.close();
        locateItemInBag(itemId, { openActionPicker: false });
      };
      actions.append(locateBtn);
      if (!isHostLawModal) {
        const useNowBtn = node('button', 'cta-gold', '立刻选用此道具');
        useNowBtn.type = 'button';
        useNowBtn.onclick = () => {
          haptic(12);
          dlg.close();
          locateItemInBag(itemId, { openActionPicker: true, tacticalTip });
        };
        actions.append(useNowBtn);
      }
    }
    const okBtn = node('button', itemId && kind !== 'shop_custom_list' ? 'btn-outline' : 'cta-gold', '知道了');
    okBtn.type = 'button';
    okBtn.onclick = () => dlg.close();
    actions.append(okBtn);
    body.append(actions);

    openSheetDialog(dlg);
  }

  async function previewCustomShopDraft({ reviseIndex = -1, reviseQuery = '' } = {}) {
    if (shopForgeState.busy || shopBusy) return;
    const isRevise = Number.isInteger(reviseIndex) && reviseIndex >= 0 && Boolean(shopForgeState.draft?.draft_id);
    const q = String(isRevise ? reviseQuery : (shopForgeState.query || '')).trim();
    if (q.length < 2) {
      toast(isRevise ? '请输入要局部修改的具体内容（至少2字）' : '请先输入想要定制的效果或眼前遇到的难题');
      return;
    }
    if (shopForgeState.maxBudget !== '' && (!Number.isInteger(Number(shopForgeState.maxBudget)) || Number(shopForgeState.maxBudget) < 1 || Number(shopForgeState.maxBudget) > 9999)) {
      toast('请填写 1 至 9999 的整数预算，或留空'); return;
    }
    const seq = ++forgeSequence;
    const reqEpoch = cache.epoch;
    haptic(14);
    uiCue('tap');
    shopForgeState = { ...shopForgeState, open: true, busy: true, error: '', committingIdx: -1 };
    renderWorld(true);
    try {
      const effTarget = shopForgeState.target === 'primary' ? 'primary'
        : (shopForgeState.target === 'secondary' ? 'secondary' : (agyConfigCache?.fusion?.target === 'primary' ? 'primary' : 'secondary'));
      const lockedConstraints = {};
      if (shopForgeState.targetSlot) lockedConstraints.slot = shopForgeState.targetSlot;
      if (shopForgeState.noMagic) lockedConstraints.no_magic = true;
      if (shopForgeState.sourceItemId && shopForgeState.keepOriginal !== false) lockedConstraints.keep_original = true;
      const mbNum = Number(shopForgeState.maxBudget);
      const hasBudget = Number.isFinite(mbNum) && mbNum > 0;
      if (hasBudget) lockedConstraints.max_budget = Math.floor(mbNum);

      const reqBody = {
        query: q,
        item_kind: shopForgeState.itemKind || 'auto',
        target_heroine: (shopForgeState.itemKind === 'wardrobe' || shopForgeState.targetSlot) ? (shopForgeState.targetHeroine || '') : '',
        include_scene_context: shopForgeState.includeScene !== false,
        preferred_shelf: shopForgeState.shelf || 'auto',
        model_target: effTarget,
        save_epoch: reqEpoch,
        ...(shopForgeState.targetSlot ? { target_slot: shopForgeState.targetSlot } : {}),
        ...(shopForgeState.sourceItemId ? { source_item_id: shopForgeState.sourceItemId } : {}),
        ...(hasBudget ? { max_budget: Math.floor(mbNum) } : {}),
        ...(Object.keys(lockedConstraints).length ? { locked_constraints: lockedConstraints } : {}),
        ...(isRevise ? { revise_draft_id: shopForgeState.draft.draft_id, revise_index: reviseIndex } : {})
      };
      const res = await api('shop/custom-draft', reqBody, 'POST', 195000);
      // Discard late response if save_epoch changed while request was in flight
      if (reqEpoch !== cache.epoch || seq !== forgeSequence) return;
      shopForgeState = { ...shopForgeState, busy: false, error: '', draft: res, reviseIdx: -1, reviseQuery: '' };
      uiCue('reward', { force: true });
      toast(isRevise ? '✦ 已仅更新该款方案，另一款保持不变' : '✦ 定制方案已拟就（0回合 · 0积分），请预览后选择买下或上架');
    } catch (e) {
      if (reqEpoch !== cache.epoch || seq !== forgeSequence) return;
      uiCue('warn', { force: true });
      const msg = e?.message || '定制推演失败（未消耗积分与回合）';
      shopForgeState = { ...shopForgeState, busy: false, error: msg };
      toast(msg);
    } finally {
      renderWorld(true);
    }
  }

  async function shopTransaction(path, payload) {
    const current = () => cache.epoch === payload.save_epoch;
    try {
      const result = await api(path, payload);
      return current() ? result : null;
    } catch (err) {
      if (!current()) return null;
      if (err.status && err.status < 500) throw err;
      // A timeout may follow a successful commit. Query before retrying the identical request.
      const found = await api('shop/receipt', payload);
      if (!current()) return null;
      if (found.status === 'committed') return found;
      const result = await api(path, payload);
      return current() ? result : null;
    }
  }

  async function decideProposal(index, decision) {
    const item = shopCatalog?.pending_proposals?.[index];
    if (!item || !canTransactDeterministic()) return;
    const leaving = decision === 'list' ? (shopCatalog.next_eviction || []) : [];
    const action = decision === 'list' ? '仅上架' : '放弃提案';
    if (!window.confirm(action + '「' + item.name + '」' + (leaving.length ? '，将移出「' + leaving.map(x => x.name).join('、') + '」' : '') + '？')) return;
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(async () => {
        if (!shopCatalog || shopCatalog.revision !== snapshot.revision) await loadShop(true);
        const curEvict = decision === 'list' ? (shopCatalog?.next_eviction || leaving) : [];
        return shopTransaction('shop/proposal', {
          request_id: makeReqId('proposal'), base_revision: shopCatalog.revision, save_epoch: shopCatalog.save_epoch,
          index, name: item.name, decision, confirmed_eviction_ids: curEvict.map(x => x.id)
        });
      });
      if (!res) return;
      if (res.snapshot) absorb(res.snapshot); else await restore();
      toast(decision === 'list' ? '已上架，未扣积分' : '已放弃提案');
    } catch (e) { if (!e?.__sealHandled) toast(e.message); await restore(); }
    finally { shopBusy = false; await loadShop(true); renderWorld(true); }
  }

  async function commitCustomShopDraft(draftIndex, mode = 'buy') {
    const draft = shopForgeState.draft;
    if (!draft || !draft.draft_id || shopBusy || shopForgeState.busy || !canTransactDeterministic()) return;
    const targetDraftItem = draft.items?.[draftIndex];
    if (!targetDraftItem || draft.save_epoch !== cache.epoch) return;
    if (!shopCatalog || shopCatalog.revision !== snapshot.revision) {
      await loadShop(true); toast('货架已刷新，请重新核对后确认'); return;
    }
    const listed = shopCatalog.items.some(x => x.name === targetDraftItem.name);
    const leaving = listed ? [] : (shopCatalog.next_eviction || []);
    if (leaving.length && !window.confirm('继续将移出「' + leaving.map(x => x.name).join('、') + '」，已购物品不受影响。确认继续？')) return;
    haptic(14);
    uiCue('tap');
    shopBusy = true;
    shopForgeState = { ...shopForgeState, committingIdx: draftIndex };
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(async () => {
        if (!shopCatalog || shopCatalog.revision !== snapshot.revision) await loadShop(true);
        const curLeaving = listed ? [] : (shopCatalog?.next_eviction || leaving);
        return shopTransaction('shop/custom-commit', {
          request_id: makeReqId('custom'),
          base_revision: snapshot.revision,
          save_epoch: cache.epoch,
          draft_id: draft.draft_id,
          draft_index: draftIndex,
          confirmed_eviction_ids: curLeaving.map(x => x.id),
          mode,
          ...(mode === 'buy' && targetDraftItem?.effective_price != null ? { expected_price: Number(targetDraftItem.effective_price) } : {})
        });
      });
      if (!res) return;
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      await loadShop(true);
      uiCue('reward', { force: true });
      const rcpt = res?.receipt || {};
      if (draft.save_epoch !== cache.epoch || shopForgeState.draft !== draft) return;
      if (mode === 'buy') {
        shopForgeState = { ...shopForgeState, committingIdx: -1, draft: null, query: '' };
        renderWorld(true);
        showItemAcquiredModal(rcpt, { kind: 'shop_custom_buy' });
      } else {
        shopForgeState = { ...shopForgeState, committingIdx: -1 };
        renderWorld(true);
        showItemAcquiredModal(rcpt, { kind: 'shop_custom_list' });
      }
    } catch (e) {
      uiCue('warn', { force: true });
      shopForgeState = { ...shopForgeState, committingIdx: -1, ...(/已过期|已失效|报价已变动/.test(e?.message) ? { draft: null } : {}) };
      if (!e?.__sealHandled) toast(e?.message || '定制确认未完成，已刷新状态');
      await restore();
      await loadShop(true);
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function undoLastShopPurchase() {
    if (shopBusy || !canTransactDeterministic()) return;
    const su = shopCatalog?.shop_undo;
    if (!su || !su.available) {
      toast(su?.reason || '当前没有可撤销的最近购买');
      return;
    }
    if (typeof window !== 'undefined' && typeof window.confirm === 'function') {
      if (!window.confirm('确认撤销最近一笔购买「' + (su.item_name || '') + '」（退回 ' + (su.price_paid || 0) + ' 积分，不占用剧情撤回名额）吗？')) return;
    }
    haptic(12);
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(async () => {
        if (!shopCatalog || shopCatalog.revision !== snapshot.revision) await loadShop(true);
        return shopTransaction('shop/undo-purchase', {
          request_id: makeReqId('shopundo'),
          base_revision: shopCatalog.revision,
          purchase_request_id: su.purchase_request_id,
          save_epoch: cache.epoch
        });
      });
      if (!res) return;
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      await loadShop(true);
      const rcpt = res?.receipt || {};
      toast('已撤销购买「' + (rcpt.item_name || su.item_name || '') + '」，积分与货架已精确恢复');
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e?.message || '未能撤销最近购买，已刷新状态');
      await restore();
      await loadShop(true);
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function redeemShopItem(item) {
    if (!item || !canTransactDeterministic()) return;
    haptic(14);
    uiCue('tap');
    shopBusy = true;
    renderWorld(true);
    try {
      const effP = item.effective_price ?? item.price;
      const res = await runWithClusterSealRetry(() => shopTransaction('shop/redeem', {
        request_id: makeReqId('shop'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        item_id: item.id,
        ...(effP != null ? { expected_price: Number(effP) } : {})
      }));
      if (!res) return;
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('reward', { force: true });
      await loadShop(true);
      const rcpt = res?.receipt || {};
      showItemAcquiredModal(rcpt, {
        kind: 'shop_redeem',
        item_name: item.name,
        item_desc: item.desc,
        grade: item.grade,
        usage_mode: item.usage_mode,
        system_effect: item.system_effect,
        preferred_by: item.preferred_by
      });
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e.message || '兑换未完成，已刷新状态');
      await restore();
      await loadShop(true);
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function claimTaskReward() {
    if (!canTransactDeterministic()) return;
    haptic(14);
    uiCue('tap');
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('task/claim', {
        request_id: makeReqId('claim'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('reward', { force: true });
      toast('已领取委托奖励「' + (res?.receipt?.item_name || '纪念小物') + '」入囊');
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e.message || '领取未完成，已刷新状态');
      await restore();
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function combineItems({ base_item_id, material_item_id, custom_name = '', fusion_hint = '', fusion_model_target = '' }) {
    if (!base_item_id || !material_item_id || shopBusy || fusionBusy || !canTransactDeterministic()) return;
    haptic(16);
    uiCue('tap');
    const effTarget = fusion_model_target === 'primary' ? 'primary' : (fusion_model_target === 'secondary' ? 'secondary' : (agyConfigCache?.fusion?.target === 'primary' ? 'primary' : 'secondary'));
    fusionActiveTarget = effTarget;
    fusionBusy = true;
    shopBusy = true;
    if (bagPickerState && bagPickerState.mode === 'combine') {
      bagPickerState = { ...bagPickerState, fusionError: '' };
    }
    renderWorld(true);
    try {
      const cleanName = String(custom_name || '').trim();
      const cleanHint = String(fusion_hint || '').trim();
      const res = await runWithClusterSealRetry(() => {
        const payload = {
          request_id: makeReqId('fuse'),
          base_revision: snapshot.revision,
          save_epoch: cache.epoch,
          base_item_id,
          material_item_id,
          fusion_model_target: effTarget
        };
        if (cleanName) payload.custom_name = cleanName;
        if (cleanHint) payload.fusion_hint = cleanHint;
        return api('item/combine', payload, 'POST', 120000);
      });
      bagPickerState = null;
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('reward', { force: true });
      const rcpt = res?.receipt || {};
      showItemAcquiredModal(rcpt, { kind: 'item_combine' });
    } catch (e) {
      uiCue('warn', { force: true });
      const msg = e?.message || '融合未完成，未消耗材料';
      if (bagPickerState && bagPickerState.mode === 'combine') {
        bagPickerState = { ...bagPickerState, fusionError: msg };
      }
      if (!e?.__sealHandled) toast(msg);
      await restore();
    } finally {
      fusionBusy = false;
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function renameItem({ item_id, new_name }) {
    const cleanName = String(new_name || '').trim();
    if (!item_id || !cleanName || !canTransactDeterministic()) return;
    haptic(10);
    uiCue('tap');
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('item/rename', {
        request_id: makeReqId('rname'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        item_id,
        new_name: cleanName
      }));
      bagPickerState = null;
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('tap');
      toast('已重命名为「' + (res?.receipt?.new_name || cleanName) + '」');
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e.message || '重命名未完成');
      await restore();
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function discardItem({ item_id, quantity }) {
    if (!item_id || !canTransactDeterministic()) return;
    haptic(12);
    uiCue('tap');
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => {
        const payload = {
          request_id: makeReqId('disc'),
          base_revision: snapshot.revision,
          save_epoch: cache.epoch,
          item_id
        };
        if (quantity !== undefined && quantity !== null) payload.quantity = Number(quantity);
        return api('item/discard', payload);
      });
      bagPickerState = null;
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('tap');
      const rcpt = res?.receipt || {};
      const qtyTxt = Number(rcpt.discarded_qty || 1) > 1 ? (' ×' + rcpt.discarded_qty) : '';
      toast('已清理「' + (rcpt.item_name || '道具') + '」' + qtyTxt);
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e.message || '清理道具未完成');
      await restore();
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function manageKeepsake({ keepsake_id, action }) {
    if (!keepsake_id || !action || !canTransactDeterministic()) return;
    haptic(10);
    uiCue('tap');
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('keepsake/manage', {
        request_id: makeReqId('ksm'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        keepsake_id,
        action
      }));
      keepsakeConfirmDiscardId = '';
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('tap');
      const rcpt = res?.receipt || {};
      const nm = rcpt.name || '私密珍藏';
      if (action === 'discard') toast('已毁迹处理「' + nm + '」');
      else if (action === 'seal') toast('已将「' + nm + '」封存至密盒');
      else toast('已从密盒取出「' + nm + '」');
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e.message || '珍藏操作未完成');
      await restore();
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  function formatGameClock(clock, weekday = '') {
    if (!clock || !clock.day || !clock.time) return '';
    return '第' + clock.day + '天 · ' + (weekday ? (weekday + ' ') : '') + clock.time;
  }

  async function unlockHostSkill(skill) {
    if (!skill || !skill.id || !canTransactDeterministic()) return;
    haptic(14);
    uiCue('tap');
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('skill/unlock', {
        request_id: makeReqId('hskill'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        skill_id: skill.id
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('reward', { force: true });
      const charmMsg = Number(res?.receipt?.charm_gain || 0) > 0 ? ('，魅力 +' + res.receipt.charm_gain) : '';
      toast('已解锁全局专长「' + skill.name + '」（-' + skill.cost + ' EXP' + charmMsg + '）');
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e.message || '解锁未完成，已刷新状态');
      await restore();
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function upgradePassiveSkill(target) {
    if (!target || !canTransactDeterministic()) return;
    haptic(14);
    uiCue('tap');
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('passive/upgrade', {
        request_id: makeReqId('passive'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        target
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      const rc = res?.receipt || {};
      const charmTxt = Number(rc.charm_gain) > 0 ? (' · 魅力 +' + rc.charm_gain) : '';
      uiCue('reward', { force: true });
      toast('已对 ' + target + ' 解锁 ' + (rc.level_after || '') + '「' + (rc.skill_name || '定向被动') + '」（-' + (rc.cost_exp ?? '') + ' 经验' + charmTxt + '）');
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e.message || '被动解锁未完成，已刷新状态');
      await restore();
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function acquireIntel(intelId) {
    if (!intelId || !canTransactDeterministic()) return;
    haptic(14);
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('intel/acquire', {
        request_id: makeReqId('intel'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        intel_id: intelId
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      toast('已整理掌握商业情报「' + (res?.receipt?.intel_name || intelId) + '」');
    } catch (e) {
      if (!e?.__sealHandled) toast(e.message || '情报入库未完成，已刷新状态');
      await restore();
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function toggleBusinessLeverage(action, intelId = '') {
    if (!canTransactDeterministic()) return;
    haptic(14);
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('intel/leverage', {
        request_id: makeReqId('lev'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        action,
        intel_id: intelId || ''
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      if (action === 'arm') {
        const hasLevPlus = Array.isArray(snapshot?.world?.host_skills) && snapshot.world.host_skills.some(s => (s.id === 'biz_mastery' || s.id === 'biz_leverage_plus') && s.unlocked);
        toast('已预备商业杠杆「' + (res?.receipt?.intel_name || intelId) + '」（下次 C 烈度展开 ' + (hasLevPlus ? 4 : 3) + ' 次越界护盾并压制非目击警惕）');
      } else {
        toast('已取消商业杠杆预备');
      }
    } catch (e) {
      if (!e?.__sealHandled) toast(e.message || '商业杠杆切换未完成，已刷新状态');
      await restore();
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function prSuppressVigilance() {
    if (!canTransactDeterministic() || shopBusy) return;
    haptic(16);
    uiCue('tap');
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('intel/pr-suppress', {
        request_id: makeReqId('pr'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('reward', { force: true });
      const rcpt = res?.receipt || {};
      toast('🛡️ 资本公关生效，警惕最多降低 ' + (rcpt.drop_amount || 10) + '，保留目击记录');
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e.message || '资本公关未完成，已刷新状态');
      await restore();
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  async function refillBusinessLeverage() {
    if (!canTransactDeterministic() || shopBusy) return;
    haptic(16);
    uiCue('tap');
    shopBusy = true;
    renderWorld(true);
    try {
      const res = await runWithClusterSealRetry(() => api('intel/leverage-refill', {
        request_id: makeReqId('levrefill'),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch
      }));
      if (res?.snapshot) absorb(res.snapshot);
      else await restore();
      uiCue('reward', { force: true });
      const ch = res?.receipt?.charges || 3;
      toast('⚖️ 再生商战暗牌就绪：已直接展开 ' + ch + ' 次商业杠杆越界护盾');
    } catch (e) {
      uiCue('warn', { force: true });
      if (!e?.__sealHandled) toast(e.message || '再生暗牌充能未完成，已刷新状态');
      await restore();
    } finally {
      shopBusy = false;
      renderWorld(true);
    }
  }

  function parsePanels(lines = []) {
    const arr = Array.isArray(lines) ? lines : [];
    const sig = arr.join('\n');
    if (panelsCacheVal && sig === panelsCacheSig) return panelsCacheVal;
    const result = {};
    for (const raw of arr) {
      const m = /^\[([^\]]+)\]\s*(.*)$/.exec(String(raw).trim());
      if (!m) continue;
      const key = m[1].trim();
      const stats = {};
      const ordered = [];
      for (const seg of m[2].split('|')) {
        const s = seg.trim();
        if (!s) continue;
        const idx = s.search(/\s+/);
        if (idx < 0) continue;
        const k = s.slice(0, idx).trim();
        const vRaw = s.slice(idx).trim();
        const numMatch = /^-?\d+(?:\.\d+)?/.exec(vRaw);
        const entry = {
          key: k,
          raw: vRaw,
          num: numMatch ? Number(numMatch[0]) : null,
          bool: vRaw === 'True' ? true : vRaw === 'False' ? false : null,
          isPercent: vRaw.endsWith('%'),
          isCount: vRaw.endsWith('次'),
          isLevel: vRaw.startsWith('Lv.')
        };
        stats[k] = entry;
        ordered.push(entry);
      }
      result[key] = { key, raw, stats, ordered };
    }
    panelsCacheSig = sig;
    panelsCacheVal = result;
    return result;
  }

  function timeOfDay(timeStr) {
    const m = /^(\d{1,2}):(\d{2})$/.exec(String(timeStr || ''));
    if (!m) return { phase: 'day', icon: 'sun' };
    const h = Number(m[1]);
    if (h >= 5 && h < 9) return { phase: 'dawn', icon: 'dawn' };
    if (h >= 9 && h < 17) return { phase: 'day', icon: 'sun' };
    if (h >= 17 && h < 20) return { phase: 'dusk', icon: 'dusk' };
    return { phase: 'night', icon: 'moon' };
  }

  const VISUAL_SLOT_LABELS = {
    fullbody: '外出立绘',
    fullbody2: '居家立绘',
    into: '近景特写',
    mood_blush: '微醺羞怯',
    mood_desire: '高欲沉溺',
    mood_sleep: '深夜余韵',
    mood_cold: '冷艳审视'
  };

  const VISUAL_SLOT_ORDER = ['fullbody', 'fullbody2', 'into', 'mood_blush', 'mood_desire', 'mood_sleep', 'mood_cold'];

  function image(name, file = 'into.png') {
    const slot = String(file || 'into.png').replace(/\.[a-z0-9]+$/i, '');
    const charSlots = snapshot?.world?.visual_assets?.characters?.[name];
    if (charSlots?.[slot]) return charSlots[slot];
    if (charSlots) {
      const any = Object.values(charSlots)[0];
      if (any) return any;
    }
    return '/txt文件/image/' + encodeURIComponent(name) + '/' + file;
  }

  function withThumb(url, mode = 'avatar') {
    if (!url || !mode || !String(url).startsWith('/txt文件/image/')) return url || '';
    if (/[?&]thumb=/.test(url)) return url;
    return url + (url.includes('?') ? '&' : '?') + 'thumb=' + encodeURIComponent(mode);
  }

  function getVisualAssets() {
    return snapshot?.world?.visual_assets || { scenes: {}, characters: {} };
  }

  function hasCharacterPortrait(name) {
    if (!name) return false;
    const va = snapshot?.world?.visual_assets;
    if (va && va.characters) {
      const slots = va.characters[name];
      return Boolean(slots && Object.keys(slots).length > 0);
    }
    return Boolean(CHAR_META[name]?.hasPortrait);
  }

  function getCharacterSlots(name) {
    const va = getVisualAssets().characters?.[name];
    if (va && Object.keys(va).length > 0) return va;
    const meta = CHAR_META[name];
    if (!meta?.hasPortrait) return {};
    if (meta.fullbody) {
      return {
        fullbody: '/txt文件/image/' + encodeURIComponent(name) + '/fullbody.png',
        fullbody2: '/txt文件/image/' + encodeURIComponent(name) + '/fullbody2.png',
        into: '/txt文件/image/' + encodeURIComponent(name) + '/into.png'
      };
    }
    return { into: '/txt文件/image/' + encodeURIComponent(name) + '/into.png' };
  }

  function resolveSceneStill(location, timeStr = null) {
    const loc = String(location || '').trim();
    if (!loc) return null;
    const slots = getVisualAssets().scenes?.[loc];
    if (!slots || !Object.keys(slots).length) return null;
    const tStr = timeStr || snapshot?.world?.progression?.runtime?.clock?.time || '';
    const phase = timeOfDay(tStr).phase;
    const order = (phase === 'night' || phase === 'dusk')
      ? ['night', 'dusk', 'default', 'day', 'dawn']
      : ['day', 'dawn', 'default', 'night', 'dusk'];
    for (const k of order) {
      if (slots[k]) return { url: slots[k], slot: k, phase };
    }
    const firstKey = Object.keys(slots)[0];
    return firstKey ? { url: slots[firstKey], slot: firstKey, phase } : null;
  }

  function characterBuffList(w, name) {
    const buffs = w?.buffs;
    if (!buffs) return [];
    if (Array.isArray(buffs)) return buffs;
    if (name) return Array.isArray(buffs[name]) ? buffs[name] : [];
    return Object.values(buffs).flat().filter(Boolean);
  }

  function getActiveStageContext(w = snapshot?.world) {
    const baseLoc = w?.location || '';
    const baseCast = Array.isArray(w?.cast) ? w.cast : [];
    const activePv = typeof activeReaderPreview === 'function' ? activeReaderPreview() : null;
    const curTurn = typeof current === 'function' ? current() : null;
    const inFlightSeg = !activePv && Boolean(snapshot?.playback?.segment_id && !snapshot.playback.completed && curTurn);

    let activeOp = null;
    if (activePv) {
      activeOp = activePv.operation
        || (snapshot?.task?.request_id === activePv.request_id ? snapshot.task.operation : null)
        || (cache?.pending?.request_id === activePv.request_id ? cache.pending.operation : null)
        || null;
      if (!activeOp && activePv.selection?.option_id && Array.isArray(curTurn?.decision?.options)) {
        const picked = curTurn.decision.options.find(o => o && o.id === activePv.selection.option_id);
        if (picked?.operation) activeOp = picked.operation;
      }
    } else if (inFlightSeg) {
      activeOp = curTurn?.operation || null;
    }

    let loc = baseLoc;
    if (inFlightSeg && curTurn?.after_location) {
      loc = curTurn.after_location;
    } else if (activeOp?.code === 'move_player' && activeOp.destination) {
      loc = activeOp.destination;
    }
    const moved = Boolean(loc && baseLoc && loc !== baseLoc);

    let visMsgs = [];
    if (activePv) {
      const rev = Math.max(1, Number(activePv.revealed) || 1);
      visMsgs = Array.isArray(activePv.messages) ? activePv.messages.slice(0, rev) : [];
    } else if (curTurn && Array.isArray(curTurn.messages)) {
      visMsgs = curTurn.messages;
    }

    const visSpeakers = [];
    const seenVis = new Set();
    for (const m of visMsgs) {
      const spk = String(m?.speaker || '').trim();
      if (spk && spk !== '徐志北' && !seenVis.has(spk)) {
        seenVis.add(spk);
        visSpeakers.push(spk);
      }
    }

    let lastVisPortraitHero = '';
    for (let i = visMsgs.length - 1; i >= 0; i--) {
      const spk = String(visMsgs[i]?.speaker || '').trim();
      if (spk && PEOPLE.includes(spk) && hasCharacterPortrait(spk)) {
        lastVisPortraitHero = spk;
        break;
      }
    }

    let cast = [];
    if (moved) {
      const seeded = [];
      if (inFlightSeg && Array.isArray(curTurn?.messages_known_by) && curTurn.messages_known_by.length) {
        for (const n of curTurn.messages_known_by) {
          if (n && n !== '徐志北') seeded.push(n);
        }
      } else if (w?.presence && typeof w.presence === 'object') {
        for (const [n, info] of Object.entries(w.presence)) {
          if (n && n !== '徐志北' && info?.location === loc) seeded.push(n);
        }
      }
      cast = [...new Set([...seeded, ...visSpeakers])];
    } else if (activePv || inFlightSeg) {
      cast = [...new Set([...baseCast, ...visSpeakers])];
    } else {
      cast = baseCast.slice();
    }

    return {
      location: loc,
      cast,
      moved,
      visMsgs,
      lastVisPortraitHero,
      isTransitional: Boolean(activePv || inFlightSeg)
    };
  }

  function resolveCharacterAsset(name, opts = {}) {
    if (!hasCharacterPortrait(name)) return null;
    const slots = getCharacterSlots(name);
    const w = snapshot?.world;
    const pick = (slotKey, tagText) => slots[slotKey]
      ? {
          url: slots[slotKey],
          slot: slotKey,
          label: tagText || VISUAL_SLOT_LABELS[slotKey] || slotKey,
          pos: slotKey === 'into' || slotKey.startsWith('mood_') ? '50% 16%' : '50% 6%'
        }
      : null;

    if (opts.slot) {
      const cleanSlot = String(opts.slot).replace(/\.[a-z0-9]+$/i, '');
      const exact = pick(cleanSlot, VISUAL_SLOT_LABELS[cleanSlot]);
      if (exact) return exact;
    }

    const loc = opts.location || getActiveStageContext(w).location || w?.location || '';
    const tStr = opts.time || w?.progression?.runtime?.clock?.time || '';
    const tod = timeOfDay(tStr).phase;
    const isHome = (name === '苏婉青' && loc === '市中心顶层公寓')
      || ((name === '沈知韫' || name === '徐念薇') && loc === '徐家主宅')
      || (name === '徐念薇' && loc === '工作室');
    const isNight = tod === 'night' || tod === 'dusk' || tod === 'dawn';

    if (opts.preferMood !== false && w && PEOPLE.includes(name)) {
      const panels = parsePanels(w.panels || []);
      const st = panels[name]?.stats || {};
      const cues = deriveHeroineMindCues(w, name);
      const desire = st['欲望']?.num ?? 0;
      const shame = st['羞耻']?.num ?? 100;
      const npcStam = st['体力']?.num ?? 100;
      const hasFluidLock = characterBuffList(w, name).some(b => isFluidLock(b));
      const vigRow = (w.vigilance?.targets || []).find(t => t.name === name);
      const highVig = (vigRow?.vigilance || 0) >= 50;

      if (npcStam <= 15) {
        const hit = pick('mood_sleep', '深夜余韵');
        if (hit) return hit;
      }
      if (desire >= 70 || cues.afterglow) {
        const hit = pick('mood_desire', '高欲沉溺');
        if (hit) return hit;
      }
      if (cues.eased || cues.coyFluster || (shame >= 30 && shame <= 65)) {
        const hit = pick('mood_blush', '微醺羞怯');
        if (hit) return hit;
      }
      if (highVig) {
        const hit = pick('mood_cold', '冷艳审视');
        if (hit) return hit;
      }
    }

    if (opts.whisper) {
      return pick('mood_blush', '微距耳语') || pick('into', '近景特写') || pick('fullbody2', '居家立绘') || pick('fullbody', '外出立绘');
    }

    if (isHome) {
      const tag = isNight ? '居家立绘 · 夜间匹配' : '居家立绘';
      return pick('fullbody2', tag) || pick('into', '近景特写') || pick('fullbody', '外出立绘');
    }
    return pick('fullbody', '外出立绘') || pick('into', '近景特写') || pick('fullbody2', '居家立绘');
  }

  function deriveHeroineMindCues(w, name) {
    const mc = w?.mind_cues?.[name] || {};
    const afterglow = Number(w?.physiology?.[name]?.afterglow_turns || 0) > 0;
    const coyFluster = Boolean(mc.coy_fluster);
    const relation = w?.relation_options?.[name];
    const eased = Boolean(mc.eased && relation?.available && !relation.strained && !afterglow && !coyFluster);
    return { afterglow, coyFluster, eased, ready: Boolean(relation?.ready), clarify: relation?.options?.some(o => o.id === 'clarify') };
  }

  function peakVigilance(w) {
    return Math.max(0, ...(w?.vigilance?.targets || []).map(t => Number(t?.vigilance) || 0));
  }

  function deriveAtmosphereMood(w) {
    if (!w) return 'calm';
    const cast = w.cast || [];
    if (cast.includes('徐承邺')) return 'vigilance';
    if (peakVigilance(w) >= 50) return 'vigilance';
    const panels = parsePanels(w.panels || []);
    for (const name of cast) {
      if (!PEOPLE.includes(name)) continue;
      const st = panels[name]?.stats || {};
      const cues = deriveHeroineMindCues(w, name);
      const hasFluidLock = characterBuffList(w, name).some(b => isFluidLock(b));
      if ((st['欲望']?.num ?? 0) >= 65 || cues.afterglow || cues.coyFluster || hasFluidLock) {
        return 'intimate';
      }
    }
    return 'calm';
  }

  function initAmbientRain() {
    const box = $('ambientRain');
    if (!box || box.childElementCount > 0) return;
    for (let i = 0; i < 16; i++) {
      const d = node('span', 'ambient-rain-drop');
      d.style.left = (4 + (i * 5.9) % 92) + '%';
      d.style.top = (-18 - (i * 17) % 65) + '%';
      d.style.animationDuration = (3.0 + (i % 5) * 0.55) + 's';
      d.style.animationDelay = (-i * 0.45) + 's';
      box.append(d);
    }
  }

  function updateBackdrop() {
    const img = $('stageBackdrop');
    const stage = $('ambientStage');
    const rain = $('ambientRain');
    if (!img) return;
    const w = snapshot?.world;
    document.documentElement.dataset.mood = deriveAtmosphereMood(w);
    syncAmbientSoundscape();
    const stageLoc = getActiveStageContext(w).location;
    const still = prefs.backdrop ? resolveSceneStill(stageLoc) : null;

    if (rain) {
      const tod = timeOfDay(w?.progression?.runtime?.clock?.time || '').phase;
      const loc = stageLoc || '';
      const shouldRain = Boolean(prefs.backdrop && !reducedMotion() && prefs.stageMotion !== 'off' && (tod === 'night' || tod === 'dusk') && (loc === '徐家主宅' || loc === '市中心顶层公寓'));
      if (shouldRain && !isGalgameMobileActive()) initAmbientRain();
      rain.classList.toggle('is-raining', shouldRain);
    }

    if (!still) {
      img.classList.remove('is-ready');
      stage?.classList.remove('has-scene-still');
      backdropTarget = '';
      return;
    }
    if (backdropTarget === still.url) {
      if (img.complete && img.naturalWidth) {
        img.classList.add('is-ready');
        stage?.classList.add('has-scene-still');
      }
      return;
    }
    backdropTarget = still.url;
    img.classList.remove('is-ready');
    img.onload = () => {
      if (backdropTarget === still.url && prefs.backdrop) {
        img.classList.add('is-ready');
        stage?.classList.add('has-scene-still');
      }
    };
    img.onerror = () => {
      img.classList.remove('is-ready');
      stage?.classList.remove('has-scene-still');
    };
    img.src = withThumb(still.url, 'plate');
  }

  function buildNpcDossierData(name) {
    const w = snapshot?.world;
    const meta = CHAR_META[name];
    const isHere = (w?.cast || []).includes(name);
    const seal = (name || '客').slice(0, 1);

    if (name === '徐承邺') {
      const pos = w?.vigilance?.position || '外地';
      const maxVig = Math.max(0, ...(w?.vigilance?.targets || []).map(t => Number(t.vigilance) || 0));
      const maxDisc = Math.max(0, ...(w?.vigilance?.targets || []).map(t => Number(t.discovery) || 0));
      return {
        name,
        seal: '邺',
        role: '徐家养长子 · 25岁',
        tags: [
          (pos === '徐家主宅' || pos === '徐家住宅') ? '此刻在主宅' : ('行踪：' + pos),
          '最高警惕 ' + maxVig,
          '发现阶段 ' + maxDisc
        ],
        summary: '13岁被收养的徐家养子，主动搬离主宅在外资本围剿逼宫，急于靠实绩堂堂正正接权；自始至终不知瑞士遗嘱，对弟弟彻底轻视。'
      };
    }

    return {
      name,
      seal,
      role: meta?.role || '临场登场人物',
      tags: [isHere ? '此刻同场' : '剧情角色', '当前地点：' + (w?.location || '未知')],
      summary: '当前剧情中自然登场的角色，以统一文学排版与场景空镜自然承接，无需预制立绘。'
    };
  }

  function renderNpcDossierCard(dossier, sceneStill) {
    const card = node('div', 'npc-dossier-card');
    const hero = node('div', 'npc-dossier-hero');
    if (sceneStill?.url) {
      const bg = node('img');
      bg.src = withThumb(sceneStill.url, 'plate');
      bg.alt = '';
      bg.loading = 'lazy';
      bg.decoding = 'async';
      hero.append(bg);
    }
    hero.append(node('div', 'npc-dossier-scrim'));
    const head = node('div', 'npc-dossier-head');
    head.append(node('span', 'npc-dossier-seal', dossier.seal));
    const headTxt = node('div');
    headTxt.append(node('strong', '', dossier.name), node('span', '', dossier.role));
    head.append(headTxt);
    hero.append(head);

    const body = node('div', 'npc-dossier-body');
    const tags = node('div', 'npc-dossier-tags');
    for (const t of dossier.tags) tags.append(node('span', 'npc-dossier-tag', t));
    body.append(tags, node('p', 'npc-dossier-text', dossier.summary));
    card.append(hero, body);
    return card;
  }

  const DEFAULT_HEROINE_CONTROL = { '沈知韫': -60, '徐念薇': -35, '苏婉青': -15 };

  function heroineControlValue(w, name) {
    const raw = w?.intimate?.control?.[name];
    const fallback = Object.prototype.hasOwnProperty.call(DEFAULT_HEROINE_CONTROL, name)
      ? DEFAULT_HEROINE_CONTROL[name]
      : -30;
    const n = Number(raw);
    const val = raw != null && Number.isFinite(n) ? Math.round(n) : fallback;
    return Math.max(-100, Math.min(100, val));
  }

  function controlTierLabel(val) {
    const n = Number(val) || 0;
    if (n <= -45) return '她稳占上位';
    if (n <= -16) return '她略占主导';
    if (n <= 15) return '势均力敌·危险拉锯';
    if (n <= 44) return '你渐占上风';
    return '你主导节奏';
  }

  function heroineUnlockedBodyCues(w, name) {
    const ids = Array.isArray(w?.intimate?.body_cues?.[name]) ? w.intimate.body_cues[name] : [];
    if (!ids.length) return [];
    const metaList = Array.isArray(w?.body_cue_meta?.[name]) ? w.body_cue_meta[name] : [];
    const byId = new Map(metaList.map(c => [c.id, c]));
    const cd = Number(w?.intimate?.body_cue_cooldown?.[name] || 0);
    return ids.map(id => {
      const m = byId.get(id);
      if (!m) return null;
      return { ...m, cooldown: cd };
    }).filter(Boolean);
  }

  function getLiveCharStats(name) {
    const w = snapshot?.world;
    if (!w || !name || !PEOPLE.includes(name)) return null;
    const panels = parsePanels(w.panels || []);
    const st = panels[name]?.stats || {};
    const mindCues = deriveHeroineMindCues(w, name);
    const buffs = characterBuffList(w, name);
    const hasFluidLock = buffs.some(b => isFluidLock(b));
    const passiveRaw = st['被动']?.raw || 'Lv.0';
    const passiveMatch = /Lv\.(\d+)/i.exec(passiveRaw);
    const phys = w.physiology?.[name] || {};
    return {
      name,
      affection: st['好感']?.num ?? 0,
      shame: st['羞耻']?.num ?? 100,
      depravity: st['堕落']?.num ?? 0,
      desire: st['欲望']?.num ?? 0,
      stamina: st['体力']?.num ?? 100,
      orgasm: st['高潮']?.num ?? 0,
      creampie: st['内射']?.num ?? (phys.creampie_count || 0),
      passiveLv: passiveMatch ? Number(passiveMatch[1]) : 0,
      pregnant: st['怀孕']?.bool === true || phys.pregnancy_stage === 'confirmed',
      phys,
      mindCues,
      buffs,
      hasFluidLock,
      wetness: Number(w?.intimate?.wetness?.[name] || 0),
      control: heroineControlValue(w, name),
      bodyCues: heroineUnlockedBodyCues(w, name)
    };
  }

  function buildGazeVitalsHud(name) {
    const st = getLiveCharStats(name);
    if (!st) return null;
    const hud = node('div', 'gaze-vitals-hud');
    const tagsRow = node('div', 'gaze-vitals-tags');
    const passiveNames = ['无被动', '洞察之瞳', '认知欺诈滤镜', '心防瓦解', '深渊支配'];
    tagsRow.append(node('span', 'gaze-vital-chip is-passive', `被动 Lv.${st.passiveLv} · ${passiveNames[st.passiveLv] || '洞察'}`));
    tagsRow.append(node('span', 'gaze-vital-chip' + (st.stamina <= 15 ? ' is-alert' : ''), `体力 ${st.stamina}`));
    if (st.pregnant) {
      tagsRow.append(node('span', 'gaze-vital-chip is-pregnant', '已确诊怀孕'));
    } else if (st.phys?.pregnancy_stage === 'observed') {
      tagsRow.append(node('span', 'gaze-vital-chip is-latent', '尚未确认'));
    } else if (st.phys?.hormone_phase === '排卵高欲期' || st.phys?.cycle_phase === '危险期') {
      tagsRow.append(node('span', 'gaze-vital-chip is-danger', st.phys?.hormone_short_tag || '排卵高敏'));
    } else if (st.phys?.hormone_phase === '温养休整期') {
      tagsRow.append(node('span', 'gaze-vital-chip is-ease', st.phys?.hormone_short_tag || '温养微倦'));
    } else if (st.phys?.hormone_phase === '黄体敏倦期') {
      tagsRow.append(node('span', 'gaze-vital-chip is-tension', st.phys?.hormone_short_tag || '黄体细腻'));
    }
    if (st.depravity > 0) {
      tagsRow.append(node('span', 'gaze-vital-chip is-depravity', `堕落 ${st.depravity}`));
    }
    if (st.creampie > 0) {
      tagsRow.append(node('span', 'gaze-vital-chip is-desire', `内射 ${st.creampie}次`));
    }
    if (st.wetness >= 80) {
      tagsRow.append(node('span', 'gaze-vital-chip is-desire', '泛滥湿透'));
    } else if (st.wetness >= 50) {
      tagsRow.append(node('span', 'gaze-vital-chip is-desire', '明显泛水'));
    } else if (st.wetness >= 20) {
      tagsRow.append(node('span', 'gaze-vital-chip', '微微濡湿'));
    }
    if (st.hasFluidLock) {
      if (st.phys?.fluid_lock_suspended) {
        tagsRow.append(node('span', 'gaze-vital-chip is-ease', '体液锁定(余温暂缓)'));
      } else {
        const flFloor = st.phys?.fluid_lock_floor ? ` ≥${st.phys.fluid_lock_floor}` : '';
        tagsRow.append(node('span', 'gaze-vital-chip is-desire', `重启输入${flFloor}`));
      }
    }
    if (st.phys?.satiated) {
      tagsRow.append(node('span', 'gaze-vital-chip is-ease', '绝顶饱足'));
    } else if (st.phys?.masturbation_trace > 0) {
      tagsRow.append(node('span', 'gaze-vital-chip is-tension', '自渎余韵'));
    } else if (st.phys?.unrelieved_streak >= 1 && st.stamina > 15) {
      tagsRow.append(node('span', 'gaze-vital-chip is-desire', '连续投入'));
    }
    if (!st.phys?.satiated && (st.mindCues.afterglow || Number(st.phys?.afterglow_turns || 0) > 0)) {
      tagsRow.append(node('span', 'gaze-vital-chip is-tension', '余韵未平'));
    } else if (!st.phys?.satiated && st.mindCues.coyFluster) {
      tagsRow.append(node('span', 'gaze-vital-chip is-confusion', '心绪失守'));
    } else if (!st.phys?.satiated && st.mindCues.eased) {
      tagsRow.append(node('span', 'gaze-vital-chip is-ease', '戒备微松'));
    }
    if (st.control >= -15 && st.control <= 15) {
      tagsRow.append(node('span', 'gaze-vital-chip is-tension', '⚖ 危险拉锯'));
    } else if (st.control >= 16) {
      tagsRow.append(node('span', 'gaze-vital-chip is-passive', `⚖ 天平占优 +${st.control}`));
    }
    if (Array.isArray(st.bodyCues) && st.bodyCues.length) {
      tagsRow.append(node('span', 'gaze-vital-chip is-passive', `✦ 记忆锚点 ×${st.bodyCues.length}`));
    }
    hud.append(tagsRow);

    const grid = node('div', 'gaze-vitals-grid');
    const metrics = [
      { label: '好感', val: st.affection, suffix: '', tone: 'affection' },
      { label: '羞耻', val: st.shame, suffix: '', tone: 'shame' },
      { label: '欲望', val: st.desire, suffix: '', tone: 'desire' },
      { label: '高潮', val: st.orgasm, suffix: '%', tone: 'orgasm' }
    ];
    for (const m of metrics) {
      const cell = node('div', 'gaze-vital-cell is-' + m.tone);
      const top = node('div', 'gaze-vital-head');
      top.append(node('span', '', m.label), node('strong', '', m.val + m.suffix));
      const track = node('div', 'gaze-vital-track');
      const fill = node('span', 'gaze-vital-fill');
      fill.style.width = Math.max(0, Math.min(100, m.val)) + '%';
      track.append(fill);
      cell.append(top, track);
      grid.append(cell);
    }
    hud.append(grid);
    return hud;
  }

  function closeGazeLens() {
    gazeLensLocked = false;
    gazeHoldActive = false;
    const lens = $('gazeLens');
    if (!lens) return;
    lens.classList.remove('is-open');
    lens.setAttribute('aria-hidden', 'true');
  }

  function openGazeLens(name, { isHold = false, whisper = false, slot = '' } = {}) {
    const lens = $('gazeLens');
    if (!lens) return;
    const w = snapshot?.world;
    const hasImg = hasCharacterPortrait(name);
    gazeLensLocked = !isHold;
    gazeHoldActive = isHold;

    $('gazeLensClose').hidden = isHold;
    const fullBtn = $('gazeLensFullBtn');
    const body = $('gazeLensBody');
    body.replaceChildren();

    if (hasImg) {
      const resolved = resolveCharacterAsset(name, { slot, whisper });
      $('gazeLensMode').textContent = isHold ? '按住凝视中 · 松手即回正文' : '同席凝视 · 电影剧照';
      $('gazeLensTitle').textContent = name + (CHAR_META[name]?.role ? (' · ' + CHAR_META[name].role) : '');
      const im = node('img', 'gaze-lens-portrait');
      im.src = resolved?.url || image(name, 'into.png');
      im.alt = name;
      im.decoding = 'async';
      body.append(im);
      const vitalsHud = buildGazeVitalsHud(name);
      if (vitalsHud) body.append(vitalsHud);
      $('gazeLensFoot').textContent = (w?.location ? w.location + ' · ' : '') + (resolved?.label || '剧照');
      if (fullBtn) {
        fullBtn.hidden = isHold;
        fullBtn.onclick = () => {
          closeGazeLens();
          showPortrait(name, resolved?.slot || '');
        };
      }
    } else {
      const dossier = buildNpcDossierData(name);
      const still = resolveSceneStill(w?.location);
      $('gazeLensMode').textContent = isHold ? '按住速览人物档案 · 松手即回正文' : '人物档案卡';
      $('gazeLensTitle').textContent = dossier.name;
      body.append(renderNpcDossierCard(dossier, still));
      $('gazeLensFoot').textContent = '以同场景电影空镜与暗金人物手记自然承接';
      if (fullBtn) fullBtn.hidden = true;
    }

    lens.classList.add('is-open');
    lens.setAttribute('aria-hidden', 'false');
  }

  function openSceneLens(location, timeStr = null) {
    const lens = $('gazeLens');
    if (!lens) return;
    const w = snapshot?.world;
    const loc = location || w?.location || '当前场景';
    const still = resolveSceneStill(loc, timeStr);
    gazeLensLocked = true;
    gazeHoldActive = false;
    $('gazeLensMode').textContent = '场景电影空镜';
    $('gazeLensTitle').textContent = loc;
    $('gazeLensClose').hidden = false;
    if ($('gazeLensFullBtn')) $('gazeLensFullBtn').hidden = true;
    const body = $('gazeLensBody');
    body.replaceChildren();
    if (still?.url) {
      const im = node('img', 'gaze-lens-portrait');
      im.src = still.url;
      im.alt = loc;
      im.decoding = 'async';
      body.append(im);
    } else {
      body.append(renderNpcDossierCard({
        name: loc,
        seal: loc.slice(0, 1),
        role: '当前空间坐标',
        tags: [(w?.cast?.length ? '同席：' + w.cast.join('、') : '此刻独处')],
        summary: '该地点尚未配置自定义空镜图，将自动以建筑线稿呈现氛围；放入 txt文件/image/scenes/' + loc + '_night.webp 后刷新即刻生效。'
      }, null));
    }
    const clockStr = w?.progression?.runtime?.clock ? formatGameClock(w.progression.runtime.clock, w?.weekday || '') : '';
    const castStr = w?.cast?.length ? ('同席：' + w.cast.join('、')) : '此刻独处';
    $('gazeLensFoot').textContent = [clockStr, castStr].filter(Boolean).join(' · ');
    lens.classList.add('is-open');
    lens.setAttribute('aria-hidden', 'false');
  }

  function bindHoldGaze(el, speaker, opts = {}) {
    let timer = null;
    let openedByHold = false;
    let suppressClick = false;
    let startX = 0;
    let startY = 0;
    const clearHold = () => {
      if (timer) { clearTimeout(timer); timer = null; }
      if (openedByHold) {
        openedByHold = false;
        suppressClick = true;
        setTimeout(() => { suppressClick = false; }, 320);
        closeGazeLens();
      }
    };
    el.addEventListener('pointerdown', ev => {
      if (ev.button && ev.button !== 0) return;
      ev.stopPropagation();
      openedByHold = false;
      suppressClick = false;
      startX = ev.clientX || 0;
      startY = ev.clientY || 0;
      if (gazeHoldCleanup) gazeHoldCleanup();
      gazeHoldCleanup = clearHold;
      timer = setTimeout(() => {
        timer = null;
        openedByHold = true;
        haptic(8);
        openGazeLens(speaker, { isHold: true, whisper: !!opts.whisper, slot: opts.slot || '' });
      }, 190);
    });
    el.addEventListener('pointermove', ev => {
      if (!timer) return;
      if (Math.hypot((ev.clientX || 0) - startX, (ev.clientY || 0) - startY) > 10) {
        clearTimeout(timer);
        timer = null;
      }
    });
    el.addEventListener('click', ev => {
      ev.stopPropagation();
      if (timer) { clearTimeout(timer); timer = null; }
      if (openedByHold || suppressClick) {
        openedByHold = false;
        suppressClick = false;
        closeGazeLens();
        return;
      }
      haptic(8);
      if (hasCharacterPortrait(speaker)) showPortrait(speaker, opts.slot || '');
      else openGazeLens(speaker, { isHold: false });
    });
  }

  function primaryPortraitHero(w) {
    const stageCtx = getActiveStageContext(w);
    if (stageCtx.lastVisPortraitHero) return stageCtx.lastVisPortraitHero;
    const cast = stageCtx.cast || [];
    if (lastSpeaker && cast.includes(lastSpeaker) && hasCharacterPortrait(lastSpeaker)) return lastSpeaker;
    return cast.find(n => hasCharacterPortrait(n)) || '';
  }

  function renderTopPeekDrawer() {
    const drawer = $('topPeekDrawer');
    if (!drawer) return;
    const w = snapshot?.world;
    const stageCtx = getActiveStageContext(w);
    const stageLoc = stageCtx.location;
    const hero = primaryPortraitHero(w);
    const still = resolveSceneStill(stageLoc);

    const hudCast = $('hudCast');
    if (hudCast) {
      const tipText = topPeekOpen
        ? '收起剧照预览'
        : (hero ? ('凝视 · ' + hero + '（轻触展开剧照）') : '环顾场景空镜');
      let btn = hudCast.querySelector('.hud-gaze-pill');
      if (!btn) {
        btn = node('button', 'hud-gaze-pill is-avatar-orb');
        btn.type = 'button';
        btn.onclick = () => {
          haptic(8);
          topPeekOpen = !topPeekOpen;
          renderTopPeekDrawer();
        };
        hudCast.replaceChildren(btn);
      }
      const nextKey = (hero ? 'H:' + hero : 'S:' + (still ? '1' : '0')) + '|' + (topPeekOpen ? '1' : '0');
      if (btn.dataset.gazeKey !== nextKey) {
        btn.dataset.gazeKey = nextKey;
        btn.className = 'hud-gaze-pill is-avatar-orb' + (hero ? ' has-hero' : ' is-empty-still') + (topPeekOpen ? ' is-open' : '');
        const nodes = [];
        if (hero) {
          const av = node('img', 'hud-gaze-avatar');
          av.src = withThumb(image(hero, 'into.png'), 'avatar');
          av.alt = '';
          av.decoding = 'async';
          nodes.push(av);
        } else {
          const ic = svgEl('svg', { viewBox: '0 0 24 24', class: 'hud-gaze-lens-svg', 'aria-hidden': 'true', focusable: 'false' });
          ic.append(
            svgEl('path', { d: 'M2.5 12s3.8-6 9.5-6 9.5 6 9.5 6-3.8 6-9.5 6-9.5-6-9.5-6Z', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.6', 'stroke-linejoin': 'round' }),
            svgEl('circle', { cx: '12', cy: '12', r: '2.6', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.6' })
          );
          nodes.push(ic);
        }
        nodes.push(node('span', 'hud-gaze-caret', topPeekOpen ? '▴' : '▾'));
        btn.replaceChildren(...nodes);
      }
      btn.title = tipText;
      btn.setAttribute('aria-label', tipText);
      btn.setAttribute('aria-expanded', String(topPeekOpen));
    }

    drawer.classList.toggle('is-open', topPeekOpen);
    drawer.setAttribute('aria-hidden', String(!topPeekOpen));
    if (!topPeekOpen) return;

    const img = $('topPeekImg');
    const expandBtn = $('topPeekExpand');
    if (hero) {
      const asset = resolveCharacterAsset(hero, { location: stageLoc });
      img.src = withThumb(asset?.url || image(hero, 'into.png'), 'plate');
      img.style.objectPosition = asset?.pos || '50% 16%';
      $('topPeekTitle').textContent = hero;
      $('topPeekSub').textContent = (stageLoc ? stageLoc + ' · ' : '') + (asset?.label || '剧照');
      expandBtn.hidden = false;
      expandBtn.onclick = () => {
        haptic(8);
        topPeekOpen = false;
        renderTopPeekDrawer();
        showPortrait(hero, asset?.slot || '');
      };
    } else if (still) {
      img.src = withThumb(still.url, 'plate');
      img.style.objectPosition = '50% 50%';
      $('topPeekTitle').textContent = stageLoc || '当前场景';
      $('topPeekSub').textContent = stageCtx.cast.length ? ('同席：' + stageCtx.cast.join('、')) : '此刻独处 · 电影空镜';
      expandBtn.hidden = false;
      expandBtn.onclick = () => {
        haptic(8);
        topPeekOpen = false;
        renderTopPeekDrawer();
        openSceneLens(stageLoc);
      };
    } else {
      topPeekOpen = false;
      drawer.classList.remove('is-open');
      openSceneLens(stageLoc);
    }
  }

  const isNpcThoughtEl = el => Boolean(
    el && el.classList?.contains('msg') && el.classList?.contains('thought') && !el.classList?.contains('player')
  );
  function msgTurnPrefix(el) {
    const id = String(el?.dataset?.messageId || '');
    const idx = id.lastIndexOf(':');
    return idx > 0 ? id.slice(0, idx) : '';
  }
  function isPlayerInputEl(el) {
    return String(el?.dataset?.messageId || '').endsWith(':input');
  }
  function collectAttachedNpcThoughts(msgs, curIdx) {
    if (!Array.isArray(msgs) || curIdx < 0 || curIdx >= msgs.length) return [];
    const cur = msgs[curIdx];
    if (!cur || isNpcThoughtEl(cur)) return [];
    const curTurn = msgTurnPrefix(cur);
    const leading = [];
    const trailing = [];

    for (let i = curIdx + 1; i < msgs.length; i += 1) {
      const el = msgs[i];
      if (msgTurnPrefix(el) !== curTurn || !isNpcThoughtEl(el)) break;
      if (el._thoughtMeta) trailing.push(el._thoughtMeta);
    }

    if (!isPlayerInputEl(cur)) {
      let hasEarlierMainBeat = false;
      for (let i = curIdx - 1; i >= 0; i -= 1) {
        const el = msgs[i];
        if (msgTurnPrefix(el) !== curTurn) break;
        if (isPlayerInputEl(el)) continue;
        if (!isNpcThoughtEl(el)) {
          hasEarlierMainBeat = true;
          break;
        }
      }
      if (!hasEarlierMainBeat) {
        for (let i = curIdx - 1; i >= 0; i -= 1) {
          const el = msgs[i];
          if (msgTurnPrefix(el) !== curTurn) break;
          if (isNpcThoughtEl(el) && el._thoughtMeta) {
            leading.unshift(el._thoughtMeta);
          } else if (!isPlayerInputEl(el)) {
            break;
          }
        }
      }
    }
    return [...leading, ...trailing];
  }

  function ensureGalgameThoughtRail() {
    const msgBox = $('messages');
    if (!msgBox || !msgBox.parentNode) return $('galgameThoughtRail');
    let rail = $('galgameThoughtRail');
    if (!rail) {
      rail = node('div', 'galgame-thought-rail');
      rail.id = 'galgameThoughtRail';
      rail.setAttribute('aria-label', '洞察心声副字幕');
      rail.hidden = true;
      rail.addEventListener('scroll', () => {
        if (isGalgameMobileActive()) lastGalScrollAt = Date.now();
      }, { passive: true });
    }
    if (rail.parentNode !== msgBox.parentNode || msgBox.nextSibling !== rail) {
      msgBox.parentNode.insertBefore(rail, msgBox.nextSibling);
    }
    return rail;
  }

  function syncGalMessagesScrollState() {
    const msgBox = $('messages');
    if (!msgBox) return;
    if (!isGalgameMobileActive()) {
      msgBox.classList.remove('has-more-below');
      return;
    }
    const overflow = (msgBox.scrollHeight || 0) - (msgBox.clientHeight || 0);
    const hasMore = overflow > 8 && ((msgBox.scrollTop || 0) + (msgBox.clientHeight || 0) < (msgBox.scrollHeight || 0) - 10);
    msgBox.classList.toggle('has-more-below', hasMore);
  }

  let thoughtPopoverAnchor = null;
  let thoughtPopoverPlaying = false;
  let thoughtPopoverQueue = [];
  let thoughtPopoverQueueIdx = 0;

  function syncThoughtPopoverAudioUI() {
    const pop = $('thoughtPopover');
    if (!pop || pop.hidden) return;
    const playBtn = pop.querySelector('.thought-pop-speak');
    if (playBtn) {
      const playingThis = thoughtPopoverPlaying && isSpeaking;
      playBtn.classList.toggle('is-speaking', playingThis);
      playBtn.title = playingThis ? '停止朗读心声' : '朗读心声（免费 S3 Pro Free）';
      playBtn.setAttribute('aria-label', playingThis ? '停止朗读心声' : '朗读心声');
    }
    pop.querySelectorAll('.thought-pop-item').forEach(row => {
      const rowId = row.dataset.thoughtId || '';
      row.classList.toggle('is-speaking', Boolean(thoughtPopoverPlaying && isSpeaking && speakingMessageId === rowId));
    });
  }

  function closeThoughtPopover({ stopAudio = true } = {}) {
    const pop = $('thoughtPopover');
    if (pop) {
      pop.hidden = true;
      pop.replaceChildren();
    }
    if (thoughtPopoverAnchor) {
      thoughtPopoverAnchor.classList.remove('is-active');
      thoughtPopoverAnchor = null;
    }
    thoughtPopoverQueue = [];
    thoughtPopoverQueueIdx = 0;
    if (stopAudio && thoughtPopoverPlaying) {
      thoughtPopoverPlaying = false;
      stopVoice();
    }
  }

  function playThoughtPopoverQueue(startIdx = 0, { forceUnmute = false } = {}) {
    const item = thoughtPopoverQueue[startIdx];
    if (!item) {
      thoughtPopoverPlaying = false;
      syncThoughtPopoverAudioUI();
      return;
    }
    thoughtPopoverQueueIdx = startIdx;
    unlock();
    if (forceUnmute && !cache.voice) {
      cache.voice = true;
      save();
      syncVoicePlaybackPref(true);
    }
    if (!cache.voice) {
      thoughtPopoverPlaying = false;
      syncThoughtPopoverAudioUI();
      return;
    }
    thoughtPopoverPlaying = true;
    syncThoughtPopoverAudioUI();
    void speak(
      { kind: 'thought', speaker: item.speaker || '', text: item.text || '' },
      item.id || ('thought:' + startIdx),
      { allowNpcThought: true, fromThoughtPopover: true }
    );
  }

  function openThoughtPopover(items, anchorEl) {
    const pop = $('thoughtPopover');
    if (!pop || !Array.isArray(items) || !items.length) return;
    if (thoughtPopoverAnchor === anchorEl && !pop.hidden) {
      closeThoughtPopover({ stopAudio: true });
      return;
    }
    if ($('lorePopover') && !$('lorePopover').hidden) closeLorePopover();
    if ($('galgameBuffPopover') && !$('galgameBuffPopover').hidden) closeGalBuffPopover();
    closeThoughtPopover({ stopAudio: true });
    thoughtPopoverAnchor = anchorEl || null;
    if (anchorEl) anchorEl.classList.add('is-active');

    const speakers = [...new Set(items.map(it => it.speaker).filter(Boolean))];
    const primarySpeaker = speakers[0] || '她';
    const titleText = speakers.length > 1 ? speakers.join(' / ') : primarySpeaker;
    const anyVoiced = items.some(it => VOICED_SPEAKERS.has(it.speaker));
    thoughtPopoverQueue = items.slice();
    thoughtPopoverQueueIdx = 0;

    const head = node('div', 'lore-pop-head');
    const titleWrap = node('div', 'lore-pop-titles');
    titleWrap.append(
      node('strong', 'lore-pop-title', titleText),
      node('span', 'lore-pop-badge thought-pop-badge', '洞察心声')
    );

    const headActions = node('div', 'thought-pop-head-actions');
    if (anyVoiced) {
      const speakBtn = node('button', 'thought-pop-speak');
      speakBtn.type = 'button';
      speakBtn.setAttribute('aria-label', '朗读心声');
      speakBtn.title = '朗读心声（免费 S3 Pro Free）';
      speakBtn.append(icon('volume', 'chip-svg'));
      speakBtn.onclick = ev => {
        ev.stopPropagation();
        haptic(8);
        if (thoughtPopoverPlaying && isSpeaking) {
          thoughtPopoverPlaying = false;
          stopVoice();
          syncThoughtPopoverAudioUI();
        } else {
          playThoughtPopoverQueue(0, { forceUnmute: true });
        }
      };
      headActions.append(speakBtn);
    }
    const closeBtn = node('button', 'lore-pop-close', '×');
    closeBtn.type = 'button';
    closeBtn.setAttribute('aria-label', '关闭心声');
    closeBtn.onclick = ev => {
      ev.stopPropagation();
      closeThoughtPopover({ stopAudio: true });
    };
    headActions.append(closeBtn);
    head.append(titleWrap, headActions);
    pop.append(head);

    const list = node('div', 'thought-pop-list');
    const popLoreSeen = new Set();
    items.forEach((item, idx) => {
      const row = node('div', 'thought-pop-item');
      row.dataset.thoughtId = item.id || ('thought:' + idx);
      if (item.speaker) row.dataset.speaker = item.speaker;
      if (items.length > 1) {
        const sub = node('div', 'thought-pop-item-head');
        sub.append(node('span', 'thought-pop-item-who', (item.speaker || '她') + ' · 第 ' + (idx + 1) + ' 念'));
        if (VOICED_SPEAKERS.has(item.speaker)) {
          const itemPlay = node('button', 'thought-pop-mini-speak');
          itemPlay.type = 'button';
          itemPlay.setAttribute('aria-label', '朗读该条心声');
          itemPlay.title = '朗读此条心声';
          itemPlay.append(icon('volume', 'chip-svg'));
          itemPlay.onclick = ev => {
            ev.stopPropagation();
            haptic(6);
            playThoughtPopoverQueue(idx, { forceUnmute: true });
          };
          sub.append(itemPlay);
        }
        row.append(sub);
      }
      const p = node('div', 'lore-pop-body thought-pop-text');
      appendNpcRichText(p, item.text, item.speaker, 'thought', item.cStats, popLoreSeen);
      row.append(p);
      list.append(row);
    });
    pop.append(list);

    const foot = node('div', 'lore-pop-foot thought-pop-foot');
    const hintText = !anyVoiced
      ? '轻触空白处关闭'
      : (cache.voice ? '免费 S3 Pro 轻声显影 · 关闭即停' : '当前语音已静音 · 点上方喇叭收听');
    foot.append(node('span', 'thought-pop-hint', hintText));
    if (speakers.length === 1 && PEOPLE.includes(primarySpeaker)) {
      const jumpBtn = node('button', 'lore-pop-jump', '查看 ' + primarySpeaker + ' 档案 →');
      jumpBtn.type = 'button';
      jumpBtn.onclick = ev => {
        ev.stopPropagation();
        haptic(8);
        closeThoughtPopover({ stopAudio: true });
        openHub('roster', primarySpeaker);
      };
      foot.append(jumpBtn);
    }
    pop.append(foot);

    pop.hidden = false;
    const vw = window.innerWidth || 390;
    const vh = window.innerHeight || 844;
    const popW = Math.min(324, vw - 24);
    pop.style.width = popW + 'px';
    const realH = pop.getBoundingClientRect().height || 156;
    if (anchorEl && typeof anchorEl.getBoundingClientRect === 'function') {
      const r = anchorEl.getBoundingClientRect();
      let left = r.left + r.width / 2 - popW / 2;
      left = Math.max(12, Math.min(vw - popW - 12, left));
      let top = r.top - realH - 10;
      if (top < 54) {
        top = Math.min(vh - realH - 86, r.bottom + 8);
      }
      pop.style.left = Math.round(left) + 'px';
      pop.style.top = Math.round(Math.max(54, top)) + 'px';
    } else {
      pop.style.left = Math.round((vw - popW) / 2) + 'px';
      pop.style.top = Math.round(Math.max(68, vh * 0.24)) + 'px';
    }

    if (anyVoiced && cache.voice) {
      playThoughtPopoverQueue(0, { forceUnmute: false });
    } else {
      syncThoughtPopoverAudioUI();
    }
  }

  function renderGalgameThoughtRail(items = galgameAttachedThoughts) {
    const rail = ensureGalgameThoughtRail();
    const msgBox = $('messages');
    if (rail) {
      rail.hidden = true;
      if (rail.dataset.sig) {
        rail.dataset.sig = '';
        rail.replaceChildren();
      }
    }
    msgBox?.classList.remove('has-thought-below');
    if (!msgBox) return;

    msgBox.querySelectorAll('.gal-thought-pill').forEach(el => el.remove());

    const hasStory = Boolean(snapshot?.playback?.segment_id || hasPreviewNodes());
    if (!isGalgameMobileActive() || !hasStory || !Array.isArray(items) || !items.length) {
      return;
    }
    const cur = msgBox.querySelector('.msg.is-gal-current');
    if (!cur) return;
    const headerHost = cur.querySelector('.message-heading') || cur.querySelector('.narration-mark');
    if (!headerHost) return;

    const resolved = items.map(it => ({ ...it, ...getNpcThoughtAccess(it.speaker) }));
    const revealed = resolved.filter(x => x.canReveal);
    const anyUnlocked = resolved.some(x => x.unlocked);
    const first = revealed[0] || resolved[0];
    const curSpeaker = cur.dataset.speaker || '';

    const pill = node('button', 'gal-thought-pill');
    pill.type = 'button';
    if (first?.speaker) pill.dataset.speaker = first.speaker;

    if (revealed.length > 0) {
      const sameSpeaker = Boolean(curSpeaker && revealed.every(x => x.speaker === curSpeaker));
      const baseLabel = sameSpeaker ? '心声' : ((first.speaker || '她') + '·心声');
      const countSuffix = revealed.length > 1 ? (' ×' + revealed.length) : '';
      pill.classList.add('is-ready');
      pill.setAttribute('aria-label', '展开' + (first.speaker || '她') + '的洞察心声并朗读');
      pill.title = '点击展开心声悬浮卡并轻声朗读';
      pill.append(
        node('span', 'gal-thought-pill-dot'),
        node('span', '', baseLabel + countSuffix)
      );
      pill.onclick = ev => {
        ev.stopPropagation();
        haptic(8);
        uiCue('tap');
        openThoughtPopover(revealed, pill);
      };
    } else if (anyUnlocked) {
      pill.classList.add('is-muted');
      pill.setAttribute('aria-label', '洞察之瞳已关闭，点击开启查看心声');
      pill.title = '洞察已关 · 点击开启心声显影';
      pill.append(
        node('span', 'gal-thought-pill-dot'),
        node('span', '', '心声·已关')
      );
      pill.onclick = ev => {
        ev.stopPropagation();
        haptic(6);
        prefs.insightThoughts = true;
        savePrefs();
        segmentDomCache.clear();
        signature = '';
        render();
        toast('洞察之瞳 · 心声显影已开启');
      };
    } else {
      pill.classList.add('is-locked');
      const lockWho = first?.speaker || '对方';
      const lockMsg = first?.isHeroine
        ? `${lockWho}心绪暗涌 · 需解锁 Lv.1 洞察之瞳`
        : `${lockWho}心绪未明`;
      pill.setAttribute('aria-label', lockMsg);
      pill.title = lockMsg;
      pill.append(
        node('span', 'gal-thought-pill-dot'),
        node('span', '', '心绪暗涌')
      );
      pill.onclick = ev => {
        ev.stopPropagation();
        haptic(6);
        toast(lockMsg);
      };
    }

    const actionsEl = headerHost.querySelector('.msg-head-actions');
    if (actionsEl) {
      headerHost.insertBefore(pill, actionsEl);
    } else {
      headerHost.append(pill);
    }
  }

  function animateNumberText(el, targetVal, suffix = '') {
    if (!el) return;
    const target = Math.round(Number(targetVal));
    if (!Number.isFinite(target)) {
      el.textContent = '--';
      return;
    }
    const finalTxt = String(target) + suffix;
    if (reducedMotion() || prefs.stageMotion === 'off'
      || typeof requestAnimationFrame !== 'function'
      || typeof performance === 'undefined') {
      el.textContent = finalTxt;
      return;
    }
    const rawCur = String(el.textContent || '').replace(/[^\d-]/g, '');
    const from = rawCur ? parseInt(rawCur, 10) : NaN;
    if (!Number.isFinite(from) || from === target) {
      el.textContent = finalTxt;
      return;
    }
    if (numTweenRafs && numTweenRafs.has(el) && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(numTweenRafs.get(el));
    }
    const duration = Math.min(360, Math.max(180, Math.abs(target - from) * 14));
    const startAt = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - startAt) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      const val = Math.round(from + (target - from) * eased);
      el.textContent = String(val) + suffix;
      if (t < 1) {
        const id = requestAnimationFrame(step);
        if (numTweenRafs) numTweenRafs.set(el, id);
      } else {
        el.textContent = finalTxt;
        if (numTweenRafs) numTweenRafs.delete(el);
      }
    };
    const id = requestAnimationFrame(step);
    if (numTweenRafs) numTweenRafs.set(el, id);
  }

  function collectRevealTextNodes(root) {
    const out = [];
    const walk = (n) => {
      if (!n) return;
      if (n.nodeType === 3) {
        const v = String(n.nodeValue || '');
        if (v.length > 0) out.push({ node: n, full: v });
        return;
      }
      if (n.nodeType === 1) {
        const cl = n.classList;
        if (cl && (cl.contains('subtext-rt') || cl.contains('sr-only') || cl.contains('thought-locked-trace'))) return;
      }
      const kids = n.childNodes;
      if (!kids || !kids.length) return;
      for (let i = 0; i < kids.length; i += 1) walk(kids[i]);
    };
    walk(root);
    return out;
  }

  function isGalTypewriting() {
    return Boolean(galTwState && galTwState.active);
  }

  function finishGalTypewriter() {
    if (galTwRaf && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(galTwRaf);
    }
    galTwRaf = 0;
    const st = galTwState;
    galTwState = null;
    if (!st) return false;
    for (const seg of st.nodes) {
      try { seg.node.nodeValue = seg.full; } catch (_) {}
    }
    if (st.msgEl) st.msgEl.classList.remove('is-typewriting');
    if (typeof requestAnimationFrame === 'function') {
      requestAnimationFrame(syncGalMessagesScrollState);
    }
    return true;
  }

  function startGalTypewriter(msgEl) {
    finishGalTypewriter();
    if (!msgEl || !isGalgameMobileActive() || prefs.textReveal === 'instant' || reducedMotion()) return false;
    if (typeof requestAnimationFrame !== 'function' || typeof performance === 'undefined') return false;
    const vw = typeof window !== 'undefined' ? Number(window.innerWidth || 0) : 0;
    if (!(vw > 0 && vw < 860)) return false;
    const textEl = msgEl.querySelector('.text');
    if (!textEl) return false;
    const nodes = collectRevealTextNodes(textEl);
    let totalLen = 0;
    for (const seg of nodes) totalLen += seg.full.length;
    if (totalLen < 2) return false;

    for (const seg of nodes) seg.node.nodeValue = '';
    msgEl.classList.add('is-typewriting');
    const baseMs = totalLen > 100 ? Math.max(12, Math.round(2600 / totalLen)) : 25;
    const state = {
      active: true,
      msgEl,
      nodes,
      totalLen,
      shown: 0,
      baseMs,
      lastTs: performance.now(),
      carryMs: 0,
      pauseUntil: 0,
    };
    galTwState = state;

    const applyProgress = (count) => {
      let rem = count;
      let lastChar = '';
      for (const seg of state.nodes) {
        const len = seg.full.length;
        if (rem >= len) {
          if (seg.node.nodeValue !== seg.full) seg.node.nodeValue = seg.full;
          rem -= len;
          if (len > 0) lastChar = seg.full[len - 1];
        } else if (rem > 0) {
          const slice = seg.full.slice(0, rem);
          seg.node.nodeValue = slice;
          lastChar = slice[slice.length - 1] || '';
          rem = 0;
        } else if (seg.node.nodeValue !== '') {
          seg.node.nodeValue = '';
        }
      }
      return lastChar;
    };

    const tick = (now) => {
      if (galTwState !== state || !state.active) return;
      if (now < state.pauseUntil) {
        state.lastTs = now;
        galTwRaf = requestAnimationFrame(tick);
        return;
      }
      const dt = Math.min(80, Math.max(0, now - state.lastTs));
      state.lastTs = now;
      state.carryMs += dt;
      const stepChars = Math.floor(state.carryMs / state.baseMs);
      if (stepChars > 0) {
        state.carryMs -= stepChars * state.baseMs;
        state.shown = Math.min(state.totalLen, state.shown + stepChars);
        const ch = applyProgress(state.shown);
        if (state.shown >= state.totalLen) {
          finishGalTypewriter();
          return;
        }
        if (/[。！？…—]/.test(ch)) state.pauseUntil = now + 85;
        else if (/[，、；：]/.test(ch)) state.pauseUntil = now + 38;
      }
      galTwRaf = requestAnimationFrame(tick);
    };
    galTwRaf = requestAnimationFrame(tick);
    return true;
  }

  function spawnGalGhostExit(msgBox, prevText) {
    if (!msgBox || !prevText || reducedMotion() || prefs.stageMotion === 'off') return;
    const vw = typeof window !== 'undefined' ? Number(window.innerWidth || 0) : 0;
    if (!(vw > 0 && vw < 860)) return;
    msgBox.querySelectorAll(':scope > .gal-ghost-exit').forEach(el => el.remove());
    const clean = String(prevText).replace(/\s+/g, ' ').trim();
    if (!clean) return;
    const ghost = node('div', 'gal-ghost-exit', clean.length > 68 ? (clean.slice(0, 68) + '…') : clean);
    ghost.setAttribute('aria-hidden', 'true');
    msgBox.append(ghost);
    setTimeout(() => { try { ghost.remove(); } catch (_) {} }, 230);
  }

  function applyGalgameFocalState() {
    const msgBox = $('messages');
    if (lastGalCurrentEl) {
      lastGalCurrentEl.classList?.remove('is-gal-current', 'is-gal-prev');
      lastGalCurrentEl = null;
    }
    if (lastGalPrevEl) {
      lastGalPrevEl.classList?.remove('is-gal-current', 'is-gal-prev');
      lastGalPrevEl = null;
    }
    if (!msgBox) {
      finishGalTypewriter();
      galgameAttachedThoughts = [];
      seenGalBuffIds.clear();
      revealedSubtextKeys.clear();
      resetIntimateConsoleState(false);
      resetDailyTacticState('');
      galBuffRailExpanded = false;
      closeGalBuffPopover();
      renderGalgameThoughtRail([]);
      return;
    }
    const isGal = (prefs.stageMode || 'galgame') === 'galgame';
    const isGalMobile = isGalgameMobileActive();
    if (!isGal) {
      finishGalTypewriter();
      galgameAttachedThoughts = [];
      seenGalBuffIds.clear();
      galBuffRailExpanded = false;
      closeGalBuffPopover();
      renderGalgameThoughtRail([]);
      return;
    }
    const children = msgBox.children || [];
    const msgs = [];
    for (let i = 0; i < children.length; i += 1) {
      const el = children[i];
      if (el?.classList?.contains('msg')) msgs.push(el);
    }
    if (!msgs.length) {
      finishGalTypewriter();
      galgameAttachedThoughts = [];
      seenGalBuffIds.clear();
      revealedSubtextKeys.clear();
      resetIntimateConsoleState(false);
      resetDailyTacticState('');
      galBuffRailExpanded = false;
      closeGalBuffPopover();
      renderGalgameThoughtRail([]);
      return;
    }
    let curIdx = msgs.length - 1;
    if (isGalMobile) {
      let foundMain = -1;
      for (let i = msgs.length - 1; i >= 0; i -= 1) {
        if (!isNpcThoughtEl(msgs[i])) {
          foundMain = i;
          break;
        }
      }
      if (foundMain >= 0) curIdx = foundMain;
    }
    const cur = msgs[curIdx];
    cur.classList.add('is-gal-current');
    lastGalCurrentEl = cur;
    if (curIdx > 0) {
      let prevIdx = curIdx - 1;
      if (isGalMobile) {
        while (prevIdx >= 0 && isNpcThoughtEl(msgs[prevIdx])) prevIdx -= 1;
      }
      if (prevIdx >= 0) {
        msgs[prevIdx].classList.add('is-gal-prev');
        lastGalPrevEl = msgs[prevIdx];
      }
    }
    galgameAttachedThoughts = isGalMobile ? collectAttachedNpcThoughts(msgs, curIdx) : [];
    renderGalgameThoughtRail(galgameAttachedThoughts);
    if (isGalMobile) {
      const curId = cur.id || (String(curIdx) + ':' + (cur.textContent || '').slice(0, 24));
      if (curId !== lastGalFocalId) {
        const prevText = lastGalFocalId ? lastGalFocalText : '';
        lastGalFocalId = curId;
        closeThoughtPopover({ stopAudio: true });
        msgBox.scrollTop = 0;
        if ($('stream')) $('stream').scrollTop = 0;
        finishGalTypewriter();
        const curTextNow = (cur.querySelector('.text')?.textContent || '').trim();
        lastGalFocalText = curTextNow;
        if (prevText) spawnGalGhostExit(msgBox, prevText);
        if (!canDecide() || hasPreviewNodes()) {
          startGalTypewriter(cur);
        }
      }
      requestAnimationFrame(syncGalMessagesScrollState);
    } else {
      finishGalTypewriter();
      lastGalFocalId = '';
      lastGalFocalText = '';
      closeThoughtPopover({ stopAudio: true });
      msgBox.classList.remove('has-more-below', 'has-thought-below');
    }
  }

  function renderGalgameStage(w = snapshot?.world) {
    const stage = $('galgameStage');
    const strip = $('galgameTelemetryStrip');
    if (!stage) return;
    const hasStory = Boolean(snapshot?.playback?.segment_id || hasPreviewNodes());
    const enabled = (prefs.stageMode || 'galgame') === 'galgame' && hasStory;
    stage.hidden = !enabled;
    if (strip) strip.hidden = !enabled;
    const existingBuffBar = $('galgameBuffBar');
    if (existingBuffBar && !enabled) {
      existingBuffBar.hidden = true;
      closeGalBuffPopover();
    }
    document.body.classList.toggle('is-galgame-gaze', Boolean(enabled && galgameExpanded));
    if (galgameExpanded) closeGalBuffPopover();
    if (!enabled) {
      renderGalgameThoughtRail([]);
      return;
    }

    const stageCtx = getActiveStageContext(w);
    const stageLoc = stageCtx.location;
    const cast = stageCtx.cast;
    const focalMsg = $('messages')?.querySelector('.msg.is-gal-current');
    const focalSpeaker = focalMsg?.dataset?.speaker || lastSpeaker || '';
    const hero = (focalSpeaker && PEOPLE.includes(focalSpeaker) && hasCharacterPortrait(focalSpeaker))
      ? focalSpeaker
      : (stageCtx.lastVisPortraitHero || primaryPortraitHero(w) || (cast.find(n => PEOPLE.includes(n)) || ''));
    const still = resolveSceneStill(stageLoc);

    if (hero !== galgameHeroTarget) {
      galgameHeroTarget = hero;
      galgameOutfitFile = '';
    }

    stage.dataset.hero = hero || '';
    stage.classList.toggle('is-expanded', galgameExpanded);

    const heroImg = $('galgameHeroImg');
    const heroImgPrev = $('galgameHeroImgPrev');
    const heroBg = $('galgameHeroBg');
    const emptyCrest = $('galgameEmptyCrest');
    const outfitsEl = $('galgameOutfits');
    const fullBtn = $('galgameFullPortraitBtn');

    let targetSrc = '';
    let targetPos = '50% 8%';
    let isPortrait = false;
    let resolvedOutfitFile = 'fullbody2.png';
    if (hero && hasCharacterPortrait(hero)) {
      isPortrait = true;
      const asset = resolveCharacterAsset(hero, { location: stageLoc });
      if (asset?.slot) resolvedOutfitFile = asset.slot + '.png';
      const chosenUrl = galgameOutfitFile ? image(hero, galgameOutfitFile) : (asset?.url || image(hero, 'fullbody2.png'));
      targetSrc = withThumb(chosenUrl, 'plate');
      targetPos = (galgameOutfitFile || resolvedOutfitFile) === 'into.png' ? '50% 10%' : '50% 8%';
    } else if (still?.url) {
      targetSrc = withThumb(still.url, 'plate');
      targetPos = '50% 45%';
    }

    if (targetSrc) {
      if (galgameHeroSrc !== targetSrc) {
        galgameHeroSrc = targetSrc;
        const loadToken = ++galHeroLoadSeq;
        const hadPrev = Boolean(heroImgPrev && heroImg.classList.contains('is-loaded') && heroImg.getAttribute('src'));
        if (hadPrev) {
          if (galHeroPrevTimer) { clearTimeout(galHeroPrevTimer); galHeroPrevTimer = null; }
          heroImgPrev.src = heroImg.src;
          heroImgPrev.style.objectPosition = heroImg.style.objectPosition || '50% 8%';
          heroImgPrev.classList.toggle('is-scene-still', heroImg.classList.contains('is-scene-still'));
          heroImgPrev.classList.remove('is-leaving');
          heroImgPrev.classList.add('is-holding');
        }
        const commitFront = () => {
          if (loadToken !== galHeroLoadSeq) return;
          heroImg.classList.remove('is-loaded');
          heroImg.style.objectPosition = targetPos;
          heroImg.classList.toggle('is-scene-still', !isPortrait);
          heroImg.src = targetSrc;
          if (heroBg) {
            if (galgameExpanded) heroBg.src = targetSrc;
            else if (heroBg.getAttribute('src')) heroBg.removeAttribute('src');
          }
          const reveal = () => {
            if (loadToken !== galHeroLoadSeq) return;
            heroImg.classList.add('is-loaded');
            if (hadPrev && heroImgPrev) {
              heroImgPrev.classList.remove('is-holding');
              heroImgPrev.classList.add('is-leaving');
              galHeroPrevTimer = setTimeout(() => {
                heroImgPrev.classList.remove('is-leaving', 'is-holding');
                heroImgPrev.removeAttribute('src');
                galHeroPrevTimer = null;
              }, 540);
            }
          };
          if (typeof requestAnimationFrame === 'function') {
            requestAnimationFrame(() => requestAnimationFrame(reveal));
          } else {
            reveal();
          }
        };
        if (typeof Image === 'function') {
          const preloader = new Image();
          preloader.decoding = 'async';
          preloader.onload = () => {
            if (typeof preloader.decode === 'function') {
              preloader.decode().then(commitFront, commitFront);
            } else {
              commitFront();
            }
          };
          preloader.onerror = () => {
            if (loadToken !== galHeroLoadSeq) return;
            heroImg.classList.remove('is-loaded');
            if (heroImgPrev) heroImgPrev.classList.remove('is-holding', 'is-leaving');
            if (emptyCrest) emptyCrest.hidden = false;
          };
          preloader.src = targetSrc;
        } else {
          heroImg.classList.remove('is-loaded');
          heroImg.onload = () => heroImg.classList.add('is-loaded');
          heroImg.onerror = () => {
            heroImg.classList.remove('is-loaded');
            if (emptyCrest) emptyCrest.hidden = false;
          };
          heroImg.style.objectPosition = targetPos;
          heroImg.classList.toggle('is-scene-still', !isPortrait);
          heroImg.src = targetSrc;
          if (heroBg) {
            if (galgameExpanded) heroBg.src = targetSrc;
            else if (heroBg.getAttribute('src')) heroBg.removeAttribute('src');
          }
        }
      } else {
        if (heroImg.complete && heroImg.naturalWidth) heroImg.classList.add('is-loaded');
        heroImg.style.objectPosition = targetPos;
        heroImg.classList.toggle('is-scene-still', !isPortrait);
        if (heroBg) {
          if (galgameExpanded) {
            if (heroBg.getAttribute('src') !== targetSrc) heroBg.src = targetSrc;
          } else if (heroBg.getAttribute('src')) {
            heroBg.removeAttribute('src');
          }
        }
      }
      if (emptyCrest) emptyCrest.hidden = true;
    } else {
      galgameHeroSrc = '';
      galHeroLoadSeq += 1;
      heroImg.removeAttribute('src');
      if (heroBg) heroBg.removeAttribute('src');
      heroImg.classList.remove('is-loaded');
      if (heroImgPrev) {
        if (galHeroPrevTimer) { clearTimeout(galHeroPrevTimer); galHeroPrevTimer = null; }
        heroImgPrev.removeAttribute('src');
        heroImgPrev.classList.remove('is-holding', 'is-leaving');
      }
      if (emptyCrest) {
        emptyCrest.hidden = false;
        if ($('galgameEmptyLabel')) $('galgameEmptyLabel').textContent = (stageLoc || '霓夜剧场') + (hero ? (' · ' + hero) : '');
      }
    }

    if ($('galgameHeroName')) {
      $('galgameHeroName').textContent = hero || (stageLoc || '当前现场');
    }
    if ($('galgameHeroRole')) {
      const meta = hero ? CHAR_META[hero] : null;
      $('galgameHeroRole').textContent = meta?.role || (cast.length ? ('同席：' + cast.join(' · ')) : '独处现场');
    }

    const im = (!stageCtx.moved && w?.intimate && typeof w.intimate === 'object') ? w.intimate : {};
    const privTag = $('galgamePrivacyTag');
    if (privTag) {
      const privMap = {
        locked_private: '反锁独处',
        private: '私密独处',
        thin_wall: '一墙之隔',
        under_cover: '暗中遮掩',
        semi_open: '半敞门廊',
        open_public: '众人眼前',
        public: '众人眼前'
      };
      const pTxt = privMap[im.privacy] || (im.scene_active ? '贴身升温' : '');
      privTag.hidden = !pTxt;
      privTag.textContent = pTxt;
      privTag.dataset.level = im.privacy || (im.scene_active ? 'intimate' : '');
    }

    const cStats = hero ? getLiveCharStats(hero) : null;
    const barsWrap = $('galgameTelemetryBars');
    const bpmValEl = $('galgameBpmVal');
    const bpmPill = $('galgameBpmPill');
    if (cStats) {
      const shame = Math.max(0, Math.min(100, Number(cStats.shame) || 0));
      const desire = Math.max(0, Math.min(100, Number(cStats.desire) || 0));
      const depravity = Math.max(0, Math.min(100, Number(cStats.depravity) || 0));
      const useDesire = Boolean(im.scene_active || desire > depravity);
      const secVal = useDesire ? desire : depravity;
      const bpm = Math.round(Math.max(68, Math.min(148,
        72 + desire * 0.34 + depravity * 0.16 + (100 - shame) * 0.12
        + (im.scene_active ? 14 : 0)
        + (cStats.mindCues?.afterglow ? 8 : 0)
      )));
      if (bpmValEl) animateNumberText(bpmValEl, bpm);
      if (bpmPill) bpmPill.classList.toggle('is-high', bpm >= 108);
      if (barsWrap) barsWrap.hidden = false;
      if ($('galgameShameVal')) $('galgameShameVal').textContent = shame + '%';
      if ($('galgameShameFill')) $('galgameShameFill').style.width = shame + '%';
      if ($('galgameDesireLbl')) $('galgameDesireLbl').textContent = useDesire ? '欲望' : '沉沦';
      if ($('galgameDesireVal')) $('galgameDesireVal').textContent = secVal + '%';
      if ($('galgameDesireFill')) $('galgameDesireFill').style.width = secVal + '%';
    } else {
      if (bpmValEl) animateNumberText(bpmValEl, im.scene_active ? 106 : 76);
      if (bpmPill) bpmPill.classList.toggle('is-high', Boolean(im.scene_active));
      if (barsWrap) barsWrap.hidden = true;
    }

    if (outfitsEl) {
      outfitsEl.hidden = !(galgameExpanded && isPortrait);
      const activeOutfitFile = galgameOutfitFile || resolvedOutfitFile;
      outfitsEl.querySelectorAll('button[data-gal-outfit]').forEach(btn => {
        const isAct = activeOutfitFile === btn.dataset.galOutfit;
        btn.setAttribute('aria-pressed', String(isAct));
      });
    }
    if (fullBtn) {
      fullBtn.hidden = !(galgameExpanded && (isPortrait || !!still));
    }

    // Quick Insight toggle on telemetry hairline (appears once any heroine unlocks Lv.1 洞察之瞳)
    const rightBar = strip?.querySelector('.galgame-hairline-right');
    if (rightBar) {
      let insightBtn = $('galgameInsightToggle');
      if (!insightBtn) {
        insightBtn = node('button', 'galgame-text-btn galgame-insight-btn', '洞察');
        insightBtn.id = 'galgameInsightToggle';
        insightBtn.type = 'button';
        insightBtn.onclick = ev => {
          ev.stopPropagation();
          haptic(6);
          uiCue('tap');
          prefs.insightThoughts = prefs.insightThoughts === false;
          savePrefs();
          segmentDomCache.clear();
          signature = '';
          render();
          toast(prefs.insightThoughts ? '洞察之瞳 · 心声显影已开启' : '洞察之瞳 · 心声显影已关闭');
        };
        rightBar.insertBefore(insightBtn, $('galgameBriefBtn') || rightBar.firstChild);
      }
      const anyUnlocked = hasAnyUnlockedInsight();
      const insightOn = prefs.insightThoughts !== false;
      insightBtn.hidden = !anyUnlocked;
      insightBtn.classList.toggle('is-active', anyUnlocked && insightOn);
      insightBtn.setAttribute('aria-pressed', String(anyUnlocked && insightOn));
      insightBtn.title = insightOn ? '洞察之瞳已开启 · 点此暂时隐藏心声' : '洞察之瞳已关闭 · 点此开启心声显影';
    }

    // Left-Edge Vertical RPG Sigil Rail (position: fixed on document.body, zero face/bottom crowding)
    renderGalgameBuffRail(collectActiveStageBuffs(w, stageCtx, hero), enabled && !galgameExpanded);
    renderGalgameThoughtRail(galgameAttachedThoughts);
  }

  function hasHostSkill(w, skillId) {
    const list = w?.host_skills;
    if (!Array.isArray(list)) return false;
    return list.some(s => (typeof s === 'string' ? s === skillId : Boolean(s && s.id === skillId && s.unlocked)));
  }

  function stripAuraSymbols(txt) {
    return String(txt || '')
      .replace(/^[♥✦❀♛♾◈♟️⌛·•]+\s*/u, '')
      .replace(/^(?:持续|临时|常驻|状态)_+/u, '')
      .trim();
  }

  function formatAuraDuration(item, groupKey) {
    if (Number.isFinite(item?.turns)) {
      return item.turns <= 1 ? '将散 · 末刻' : `尚余 ${item.turns} 刻`;
    }
    const rawBadge = String(item?.badge || '').trim();
    if (rawBadge) {
      if (rawBadge === '常驻') return '长驻';
      return rawBadge;
    }
    if (groupKey === 'passive') return '长驻';
    return '';
  }

  function auraDomainClass(item) {
    if (!item) return '';
    if (['is-medical', 'is-stealth', 'is-proxy', 'is-mental', 'is-zone-buff'].includes(item.tone)) {
      return item.tone;
    }
    return isGalBuffRoseTone(item) ? 'is-rose' : 'is-gold';
  }

  function sortStageBuffs(items) {
    const grpRank = { core: 0, timed: 1, passive: 2 };
    const tierRank = { core: 0, aura: 1, subtle: 2 };
    return (Array.isArray(items) ? items : []).slice().sort((a, b) => {
      const gd = (grpRank[classifyGalBuffGroup(a)] ?? 2) - (grpRank[classifyGalBuffGroup(b)] ?? 2);
      if (gd !== 0) return gd;
      return (tierRank[a.tier] ?? 2) - (tierRank[b.tier] ?? 2);
    });
  }

  function closeGalBuffPopover() {
    activeGalBuffId = '';
    const pop = $('galgameBuffPopover');
    if (pop) pop.hidden = true;
    const bar = $('galgameBuffBar');
    if (bar) {
      bar.querySelectorAll('.gal-tag-strip.is-active,.gal-tag-summary.is-active').forEach(b => {
        b.classList.remove('is-active');
        b.setAttribute('aria-expanded', 'false');
      });
    }
    const ribbon = $('streamAuraRibbon');
    if (ribbon) {
      ribbon.querySelectorAll('.stream-aura-chip.is-active,.stream-aura-more.is-active').forEach(b => {
        b.classList.remove('is-active');
        b.setAttribute('aria-expanded', 'false');
      });
    }
  }

  function classifyGalBuffGroup(item) {
    if (!item) return 'passive';
    if (item.group === 'core' || item.group === 'timed' || item.group === 'passive') return item.group;
    const id = String(item.id || '');
    if (id === 'intimate:beat' || id === 'host:climax' || (id.startsWith('buff:') && String(item.shortTitle || '').includes('体液锁定'))) {
      return 'core';
    }
    if (id.startsWith('wet:') && item.tier === 'core') return 'core';
    if (id.startsWith('buff:') || id.startsWith('hostbuff:') || id.startsWith('zonebuff:') || id.startsWith('micro:') || id.startsWith('attire:') || id.startsWith('trace:') || id.startsWith('wet:') || id === 'host:desire') {
      return 'timed';
    }
    return 'passive';
  }

  function isGalBuffRoseTone(item) {
    if (!item) return false;
    if (item.accent === 'rose') return true;
    if (item.accent === 'gold') return false;
    return item.tone === 'is-intimate' || item.tone === 'is-peak' || item.tone === 'is-host';
  }

  function isGalBuffPinned(item) {
    if (!item) return false;
    if (typeof item.pinned === 'boolean') return item.pinned;
    const grp = classifyGalBuffGroup(item);
    if (grp === 'core') return true;
    const id = String(item.id || '');
    if (id.startsWith('buff:') || id.startsWith('hostbuff:') || id.startsWith('zonebuff:')) return true;
    return false;
  }

  function openGalBuffPopover(focusItem, anchorBtn) {
    const list = Array.isArray(galBuffCacheItems) ? galBuffCacheItems : [];
    if (!list.length) return;
    const triggerKey = focusItem?.id || '__summary__';
    if (activeGalBuffId === triggerKey && $('galgameBuffPopover') && !$('galgameBuffPopover').hidden) {
      closeGalBuffPopover();
      return;
    }
    if ($('lorePopover') && !$('lorePopover').hidden) closeLorePopover();
    if ($('thoughtPopover') && !$('thoughtPopover').hidden) closeThoughtPopover({ stopAudio: true });
    activeGalBuffId = triggerKey;

    let pop = $('galgameBuffPopover');
    if (!pop) {
      pop = node('aside', 'gal-sigil-popover');
      pop.id = 'galgameBuffPopover';
      pop.setAttribute('role', 'dialog');
      pop.setAttribute('aria-label', '现场态息总览');
      pop.onclick = ev => ev.stopPropagation();
      document.body.append(pop);
    }
    pop.className = 'gal-sigil-popover';

    const head = node('div', 'gal-sheet-head');
    const titleWrap = node('div', 'gal-sheet-title-wrap');
    titleWrap.append(
      node('span', 'gal-sheet-title', '此刻态息'),
      node('span', 'gal-sheet-count', `场间余韵 · ${list.length}`)
    );
    const closeBtn = node('button', 'gal-sheet-close', '×');
    closeBtn.type = 'button';
    closeBtn.setAttribute('aria-label', '收起此刻态息');
    closeBtn.onclick = ev => {
      ev.stopPropagation();
      closeGalBuffPopover();
    };
    head.append(titleWrap, closeBtn);

    const groups = { core: [], timed: [], passive: [] };
    for (const it of list) {
      groups[classifyGalBuffGroup(it)].push(it);
    }
    const groupDefs = [
      ['core', '炽热焦点', true],
      ['timed', '此刻暗涌', false],
      ['passive', '长留气韵', false]
    ];

    const body = node('div', 'gal-sheet-body');
    for (const [gk, gLabel, isRoseHead] of groupDefs) {
      const rows = groups[gk];
      if (!rows.length) continue;
      // Put clicked focus item first inside its group for effortless reading
      const ordered = focusItem
        ? rows.slice().sort((a, b) => (b.id === focusItem.id ? 1 : 0) - (a.id === focusItem.id ? 1 : 0))
        : rows;
      const sec = node('section', 'gal-sheet-group');
      sec.append(node('div', 'gal-sheet-ghead' + (isRoseHead ? ' is-rose' : ''), gLabel));
      for (const it of ordered) {
        const isRose = isGalBuffRoseTone(it);
        const isExp = Number.isFinite(it.turns) && it.turns <= 1;
        const isFoc = Boolean(focusItem && it.id === focusItem.id);
        const domTone = ['is-medical', 'is-stealth', 'is-proxy', 'is-mental', 'is-zone-buff'].includes(it.tone) ? (' ' + it.tone) : '';
        const row = node(
          'div',
          'gal-sheet-row'
            + (isRose ? ' is-rose' : '')
            + domTone
            + (isExp ? ' is-expiring' : '')
            + (isFoc ? ' is-focused' : '')
        );
        const top = node('div', 'gal-sheet-row-top');
        const cleanTitle = stripAuraSymbols(it.shortTitle || it.label);
        const nameEl = node('span', 'gal-sheet-row-name', cleanTitle);
        if (it.speaker && !cleanTitle.includes(it.speaker.slice(-2))) {
          nameEl.append(node('span', 'gal-sheet-row-who', it.speaker));
        }
        top.append(nameEl);
        const rightMeta = formatAuraDuration(it, gk);
        if (rightMeta) top.append(node('span', 'gal-sheet-row-tag', rightMeta));
        row.append(top);
        if (it.detail) {
          row.append(node('p', 'gal-sheet-row-desc', it.detail));
        }
        sec.append(row);
      }
      body.append(sec);
    }

    const ctxPop = getActiveStageContext(snapshot?.world);
    const recentExpired = visibleExpired(snapshot?.world,ctxPop);
    const castNowPop = (ctxPop.cast || []).filter(n => snapshot?.world?.relation_options?.[n]?.available !== false);
    const wdRowsPop = [];
    for (const hName of castNowPop) {
      if (!PEOPLE.includes(hName)) continue;
      const eqList = collectHeroineEquippedWardrobe(snapshot?.world, hName);
      if (eqList.length) wdRowsPop.push({ name: hName, eqList });
    }
    if (wdRowsPop.length) {
      const wdSec = node('section', 'gal-sheet-group');
      wdSec.append(node('div', 'gal-sheet-ghead is-rose', '此刻衣着'));
      for (const { name: hn, eqList } of wdRowsPop) {
        const row = node('div', 'gal-sheet-row is-rose');
        const top = node('div', 'gal-sheet-row-top');
        top.append(
          node('span', 'gal-sheet-row-name', hn),
          node('span', 'gal-sheet-row-tag', `${eqList.length} 件贴身`)
        );
        const summaryTxt = eqList.map(e => {
          const sl = WARDROBE_SLOT_LABELS[e.slot] || e.slot;
          const st = e.state && e.state !== 'intact' ? `(${WARDROBE_STATE_LABELS[e.state] || e.state})` : '';
          return `${sl}·${e.item.name}${st}`;
        }).join(' / ');
        row.append(top, node('p', 'gal-sheet-row-desc', summaryTxt));
        wdSec.append(row);
      }
      body.append(wdSec);
    }
    if (recentExpired.length) {
      const expSec = node('section', 'gal-sheet-group');
      expSec.append(node('div', 'gal-sheet-ghead is-muted', '方才散去'));
      for (const eb of recentExpired.slice(0, 4)) {
        if (!eb || !eb.name) continue;
        const row = node('div', 'gal-sheet-row is-expired');
        const top = node('div', 'gal-sheet-row-top');
        const whoLbl = eb.target || (eb.scope === 'host' ? '你' : '本室');
        const nameEl = node('span', 'gal-sheet-row-name', stripAuraSymbols(eb.name));
        if (whoLbl) nameEl.append(node('span', 'gal-sheet-row-who', whoLbl));
        top.append(nameEl, node('span', 'gal-sheet-row-tag', '余温渐散'));
        row.append(top);
        if (eb.effect) row.append(node('p', 'gal-sheet-row-desc', eb.effect));
        expSec.append(row);
      }
      body.append(expSec);
    }

    const foot = node('div', 'gal-sigil-pop-foot');
    foot.append(node('span', 'gal-sigil-pop-cat', '轻触笺外收起'));
    const allBtn = node('button', 'gal-sigil-pop-all', '展卷观局势 ›');
    allBtn.type = 'button';
    allBtn.onclick = ev => {
      ev.stopPropagation();
      closeGalBuffPopover();
      openSceneBriefDialog();
    };
    foot.append(allBtn);

    pop.replaceChildren(head, body, foot);
    pop.hidden = false;

    const vvw = window.visualViewport?.width || window.innerWidth || 390;
    const vvh = window.visualViewport?.height || window.innerHeight || 720;
    const rect = anchorBtn?.getBoundingClientRect ? anchorBtn.getBoundingClientRect() : { left: 12, bottom: 112, top: 84 };
    const popW = Math.min(312, Math.max(240, vvw - 24));
    const estH = Math.min(pop.offsetHeight || 290, Math.round(vvh * 0.56));
    let topPx = Math.round((rect.bottom || 112) + 8);
    if (topPx + estH > vvh - 18) {
      topPx = Math.max(54, vvh - estH - 18);
    }
    let leftPx = Math.round(rect.left || 12);
    if (leftPx + popW > vvw - 12) {
      leftPx = Math.max(12, vvw - popW - 12);
    }
    pop.style.top = topPx + 'px';
    pop.style.left = Math.max(12, leftPx) + 'px';

    const bar = $('galgameBuffBar');
    if (bar) {
      bar.querySelectorAll('.gal-tag-strip,.gal-tag-summary').forEach(b => {
        const isAct = b.dataset.triggerKey === triggerKey;
        b.classList.toggle('is-active', isAct);
        b.setAttribute('aria-expanded', String(isAct));
      });
    }
    const ribbon = $('streamAuraRibbon');
    if (ribbon) {
      ribbon.querySelectorAll('.stream-aura-chip,.stream-aura-more').forEach(b => {
        const isAct = b.dataset.triggerKey === triggerKey;
        b.classList.toggle('is-active', isAct);
        b.setAttribute('aria-expanded', String(isAct));
      });
    }
  }

  function renderStreamAuraRibbon(w, stageCtx) {
    const ribbon = $('streamAuraRibbon');
    if (!ribbon) return;
    const showInStream = Boolean(w && typeof w === 'object' && !isGalgameMobileActive());
    if (!showInStream) {
      ribbon.hidden = true;
      if (ribbon.dataset.sig) {
        ribbon.dataset.sig = '';
        ribbon.replaceChildren();
      }
      return;
    }
    const ctx = stageCtx || getActiveStageContext(w);
    const items = collectActiveStageBuffs(w, ctx, primaryPortraitHero(w));
    if (!items.length) {
      ribbon.hidden = true;
      if (ribbon.dataset.sig) {
        ribbon.dataset.sig = '';
        ribbon.replaceChildren();
      }
      if (!isGalgameMobileActive()) {
        galBuffCacheItems = [];
        closeGalBuffPopover();
      }
      return;
    }

    const sorted = sortStageBuffs(items);
    const effectSig = JSON.stringify([sorted,snapshot?.revision,snapshot?.world?.cast,snapshot?.world?.just_expired_buffs]);
    galBuffCacheItems = sorted;
    if (activeGalBuffId && activeGalBuffId !== '__summary__' && !sorted.some(x => x.id === activeGalBuffId)) {
      closeGalBuffPopover();
    }

    const hasIntimateHeader = Boolean(!ctx.moved && w?.intimate?.scene_active);
    const surfaced = sorted
      .filter(it => {
        if (!isGalBuffPinned(it)) return false;
        if (hasIntimateHeader && (it.id === 'intimate' || /^亲密\s*·\s*第\d+拍/.test(stripAuraSymbols(it.surfaceText || it.shortTitle || it.label)))) {
          return false;
        }
        return true;
      })
      .slice(0, 2);
    const hasRoseAny = sorted.some(isGalBuffRoseTone);
    const ribSig = [
      'SR1', effectSig,
      sorted.length,
      hasRoseAny ? 'R1' : 'R0',
      ...surfaced.map(x => x.id + ':' + (x.shortTitle || '') + ':' + (x.turns ?? ''))
    ].join('|');
    ribbon.hidden = false;
    if (ribbon.dataset.sig === ribSig) return;
    if (activeGalBuffId) closeGalBuffPopover();
    ribbon.dataset.sig = ribSig;

    const nodes = [];
    if (surfaced.length) {
      const track = node('div', 'stream-aura-track');
      for (const it of surfaced) {
        const isExp = Number.isFinite(it.turns) && it.turns <= 1;
        const domCls = auraDomainClass(it);
        const titleTxt = stripAuraSymbols(it.surfaceText || it.shortTitle || it.label);
        const btn = node(
          'button',
          'stream-aura-chip ' + domCls
            + (activeGalBuffId === it.id ? ' is-active' : '')
            + (isExp ? ' is-expiring' : '')
        );
        btn.type = 'button';
        btn.dataset.buffId = it.id;
        btn.dataset.triggerKey = it.id;
        btn.setAttribute('aria-label', `此刻态息：${titleTxt}`);
        btn.setAttribute('aria-expanded', String(activeGalBuffId === it.id));
        btn.append(
          node('span', 'stream-aura-dot', ''),
          node('span', 'stream-aura-name', titleTxt)
        );
        if (isExp) {
          btn.append(node('span', 'stream-aura-fade', '将散'));
        }
        btn.onclick = ev => {
          ev.stopPropagation();
          haptic(6);
          uiCue('tap');
          openGalBuffPopover(it, btn);
        };
        track.append(btn);
      }
      nodes.push(track);

      const restCount = Math.max(0, sorted.length - surfaced.length);
      const moreLbl = restCount > 0 ? `+${restCount} 缕余韵 ▾` : '余韵 ▾';
      const moreBtn = node(
        'button',
        'stream-aura-more'
          + (hasRoseAny ? ' has-rose' : '')
          + (activeGalBuffId === '__summary__' ? ' is-active' : ''),
        moreLbl
      );
      moreBtn.type = 'button';
      moreBtn.dataset.triggerKey = '__summary__';
      moreBtn.setAttribute('aria-label', `展开全部 ${sorted.length} 缕场间态息`);
      moreBtn.setAttribute('aria-expanded', String(activeGalBuffId === '__summary__'));
      moreBtn.onclick = ev => {
        ev.stopPropagation();
        haptic(6);
        uiCue('tap');
        openGalBuffPopover(null, moreBtn);
      };
      nodes.push(moreBtn);
    } else {
      const quietBtn = node(
        'button',
        'stream-aura-more is-ambient-only'
          + (hasRoseAny ? ' has-rose' : '')
          + (activeGalBuffId === '__summary__' ? ' is-active' : '')
      );
      quietBtn.type = 'button';
      quietBtn.dataset.triggerKey = '__summary__';
      quietBtn.setAttribute('aria-label', `查看场间暗蕴的 ${sorted.length} 缕余韵`);
      quietBtn.setAttribute('aria-expanded', String(activeGalBuffId === '__summary__'));
      quietBtn.append(
        node('span', 'stream-aura-dot', ''),
        node('span', '', `场间暗蕴 ${sorted.length} 缕余韵`),
        node('span', 'stream-aura-chev', '▾')
      );
      quietBtn.onclick = ev => {
        ev.stopPropagation();
        haptic(6);
        uiCue('tap');
        openGalBuffPopover(null, quietBtn);
      };
      nodes.push(quietBtn);
    }

    ribbon.replaceChildren(...nodes);
  }

  function renderGalgameBuffRail(items, showRail) {
    let buffBar = $('galgameBuffBar');
    if (!buffBar) {
      buffBar = node('div', 'galgame-buff-bar');
      buffBar.id = 'galgameBuffBar';
      buffBar.setAttribute('aria-label', '此刻态息微印');
      buffBar.hidden = true;
      document.body.append(buffBar);
    } else if (buffBar.parentNode !== document.body) {
      document.body.append(buffBar);
    }
    const visible = Boolean(showRail && isGalgameMobileActive() && Array.isArray(items) && items.length > 0);
    if (!visible) {
      buffBar.hidden = true;
      if (isGalgameMobileActive()) {
        closeGalBuffPopover();
        galBuffCacheItems = [];
      }
      if (buffBar.dataset.sig) {
        buffBar.dataset.sig = '';
        buffBar.replaceChildren();
      }
      return;
    }
    const sorted = sortStageBuffs(items);
    const effectSig = JSON.stringify([sorted,snapshot?.revision,snapshot?.world?.cast,snapshot?.world?.just_expired_buffs]);
    galBuffCacheItems = sorted;
    if (activeGalBuffId && activeGalBuffId !== '__summary__' && !sorted.some(x => x.id === activeGalBuffId)) {
      closeGalBuffPopover();
    }

    // Surface at most 2 high-tension dynamic/core whisper traces; passive-only scenes tuck into a single luminous orb
    const surfaced = sorted.filter(isGalBuffPinned).slice(0, 2);
    const hasRoseAny = sorted.some(isGalBuffRoseTone);
    const barSig = [
      'BC2', effectSig,
      sorted.length,
      hasRoseAny ? 'R1' : 'R0',
      ...surfaced.map(x => x.id + ':' + (x.shortTitle || '') + ':' + (x.turns ?? ''))
    ].join('|');
    buffBar.hidden = false;
    if (buffBar.dataset.sig === barSig) return;
    if (activeGalBuffId) closeGalBuffPopover();
    buffBar.dataset.sig = barSig;

    const nodes = [];
    for (const it of surfaced) {
      const isNew = seenGalBuffIds.size > 0 && !seenGalBuffIds.has(it.id);
      const isExpiring = Number.isFinite(it.turns) && it.turns <= 1;
      const domCls = auraDomainClass(it);
      const cls = [
        'gal-tag-strip',
        domCls,
        activeGalBuffId === it.id ? 'is-active' : '',
        isNew ? 'is-just-added' : '',
        isExpiring ? 'is-expiring' : ''
      ].filter(Boolean).join(' ');
      const btn = node('button', cls);
      btn.type = 'button';
      btn.dataset.buffId = it.id;
      btn.dataset.triggerKey = it.id;
      const titleTxt = stripAuraSymbols(it.surfaceText || it.shortTitle || it.label);
      btn.setAttribute('aria-label', titleTxt + (isExpiring ? '（将散）' : ''));
      btn.setAttribute('aria-expanded', String(activeGalBuffId === it.id));
      btn.append(
        node('span', 'gal-tag-aura-dot', ''),
        node('span', 'gal-tag-name', titleTxt)
      );
      if (isExpiring) {
        btn.append(node('span', 'gal-tag-fade', '将散'));
      }
      btn.onclick = ev => {
        ev.stopPropagation();
        haptic(6);
        uiCue('tap');
        openGalBuffPopover(it, btn);
      };
      nodes.push(btn);
    }

    const orbOnly = surfaced.length === 0;
    const sumBtn = node(
      'button',
      'gal-tag-summary'
        + (orbOnly ? ' is-orb-only' : '')
        + (hasRoseAny ? ' has-rose' : '')
        + (activeGalBuffId === '__summary__' ? ' is-active' : '')
    );
    sumBtn.type = 'button';
    sumBtn.dataset.triggerKey = '__summary__';
    sumBtn.setAttribute('aria-label', `展开全部 ${sorted.length} 缕此刻态息`);
    sumBtn.setAttribute('aria-expanded', String(activeGalBuffId === '__summary__'));
    sumBtn.append(node('span', 'gal-tag-dot', ''));
    if (orbOnly) {
      sumBtn.append(node('span', 'gal-tag-orb-lbl', `余韵 · ${sorted.length}`));
    } else {
      sumBtn.append(
        node('span', '', '余韵'),
        node('em', 'gal-tag-summary-cnt', String(sorted.length))
      );
    }
    sumBtn.onclick = ev => {
      ev.stopPropagation();
      haptic(6);
      uiCue('tap');
      openGalBuffPopover(null, sumBtn);
    };
    nodes.push(sumBtn);

    buffBar.replaceChildren(...nodes);
    seenGalBuffIds = new Set(sorted.map(x => x.id));
  }

  function visibleExpired(w, ctx) {
    return (w?.just_expired_buffs || []).filter(b => {
      if (!b?.name) return false;
      if (b.scope === 'host') return true;
      if (ctx.moved) return false;
      if (b.scope === 'zone') return (!b.location || b.location === (ctx.location || w.location)) &&
        (!b.sub_location || b.sub_location === w.intimate?.sub_location);
      return ctx.cast?.includes(b.target) && w.relation_options?.[b.target]?.available !== false;
    });
  }

  function effectInfo(b, target) {
    const clock = {global_turn:'全局拍',presence_or_clock:'在场或计时',overnight_decay:'过夜衰减'}[b.decay_mode];
    const phase = {ordered:'待接单',accepted:'已接单',returned:'待核实',verified:'已核实'}[b.phase];
    return [target, b.source_item_id && `来源 ${b.source_item_id}`, clock, phase, b.effect].filter(Boolean).join(' · ');
  }

  function collectActiveStageBuffs(w, stageCtx = getActiveStageContext(w), focusHero = '', opts = null) {
    if (!w || typeof w !== 'object') return [];
    const im = (!stageCtx.moved && w.intimate && typeof w.intimate === 'object') ? w.intimate : {};
    const heroCast = (stageCtx.cast || []).filter(n => PEOPLE.includes(n) && w.relation_options?.[n]?.available !== false);
    const watchHeroes = focusHero && heroCast.includes(focusHero)
      ? [focusHero, ...heroCast.filter(n => n !== focusHero)]
      : heroCast;
    const multiHero = watchHeroes.length > 1;
    const out = [];
    const seen = new Set();
    const push = (label, detail, tone, meta = {}) => {
      const key = meta.id || label;
      if (!label || seen.has(key)) return;
      seen.add(key);
      out.push({
        id: meta.id || (tone + ':' + label),
        label,
        shortTitle: meta.shortTitle || label.replace(/^[♥✦❀♛♾◈♟️]\s*/, ''),
        surfaceText: meta.surfaceText || '',
        detail: detail || '',
        tone: tone || 'is-buff',
        icon: meta.icon || 'spark',
        badge: meta.badge || '',
        turns: meta.turns != null && Number.isFinite(Number(meta.turns)) ? Number(meta.turns) : null,
        category: meta.category || '生效状态',
        tier: meta.tier || 'aura',
        group: meta.group || '',
        pinned: typeof meta.pinned === 'boolean' ? meta.pinned : undefined,
        accent: meta.accent || '',
        speaker: meta.speaker || ''
      });
    };

    if (im.scene_active) {
      const beat = Math.max(1, Number(im.session_beats) || 1);
      const c = Object.fromEntries(['A','B','C'].map(k => [k,optionCost(k,w)]));
      const disc = (c.B < COSTS.B || c.C < COSTS.C) ? ` · ${c.A}/${c.B}/${c.C} 体力` : '';
      push(`♥ 亲密第${beat}拍${disc}`, `亲密慢燃护航中，当前 A/B/C 预扣体力 ${c.A}/${c.B}/${c.C}`, 'is-intimate', {
        id: 'intimate:beat',
        shortTitle: `亲密第 ${beat} 拍`,
        surfaceText: `亲密 · 第${beat}拍`,
        icon: 'heart',
        badge: `${beat}拍`,
        category: '亲密节奏',
        tier: 'core',
        group: 'core',
        pinned: true,
        accent: 'rose'
      });
    }

    const hostLaws = Array.isArray(w.progression?.host_laws) ? w.progression.host_laws : [];
    for (const law of hostLaws) {
      if (!law || !law.item_name) continue;
      const capB = Number(law.cap_bonus || 0);
      const endLv = Number(law.endure_level || 0);
      const badgeBits = [];
      if (capB > 0) badgeBits.push(`+${capB}上限`);
      if (endLv > 0) badgeBits.push(`续航L${endLv}`);
      push('♾ ' + law.item_name, law.desc || '宿主体能法则随身常驻生效', 'is-aroma', {
        id: 'hostlaw:' + (law.item_id || law.item_name),
        shortTitle: law.item_name,
        icon: 'shield',
        badge: badgeBits.join(' · ') || '常驻',
        category: '宿主法则',
        tier: 'aura',
        group: 'passive',
        pinned: false,
        accent: 'gold'
      });
    }

    const maxVigStage = Math.max(0, ...(w.vigilance?.targets || []).map(t => Number(t.vigilance) || 0));
    const privStage = String(im.privacy || '');
    if (hasHostSkill(w, 'stealth_cover') && (['thin_wall', 'under_cover', 'semi_open', 'open_public'].includes(privStage) || maxVigStage >= 30)) {
      push('✦ 暗线风声掩护', '非目击警惕增幅降低25%，目击仍有效', 'is-aroma', {
        id: 'skill:stealth_cover',
        shortTitle: '风声掩护',
        icon: 'shield',
        badge: '隐',
        category: '暗线护航',
        tier: 'aura'
      });
    }
    if (hasHostSkill(w, 'social_insight') && (stageCtx.cast || []).length >= 2) {
      push('✦ 局势斡旋控场', '可接手招呼或另约时间，等在场人回应', 'is-ease', {
        id: 'skill:social_insight',
        shortTitle: '局势斡旋',
        icon: 'chess',
        badge: '控场',
        category: '社交控场',
        tier: 'aura'
      });
    }
    const bizStage = Number(parsePanels(w.panels)['系统宿主']?.stats?.['商业嗅觉']?.num ?? 0);
    if (bizStage >= 100) {
      push('♛ 继承者威压 (100)', '徐家实际话事人威压：越界减罚 25%、资本公关每日 -28 警惕且保留目击、买手 6.5 折、三女主直面掌局气场', 'is-peak', {
        id: 'biz:tier100',
        shortTitle: '继承者威压',
        icon: 'crown',
        badge: '100',
        category: '资本权力',
        tier: 'core'
      });
    } else if (bizStage >= 80) {
      push('♟️ 上位者气场 (80+)', '资本上位者反差压迫：越界减罚 15%、商业轨收益 +15%、装置降险、资本公关每日 -18 警惕、买手 7.5 折', 'is-ease', {
        id: 'biz:tier80',
        shortTitle: '上位者气场',
        icon: 'chess',
        badge: '80+',
        category: '资本权力',
        tier: 'aura'
      });
    }
    if (bizStage >= 60 && ['open_public', 'semi_open', 'thin_wall'].includes(privStage)) {
      push('◈ 商界清场调度', '单据冲突可向经手人核实，独处需旁人实际离开', 'is-aroma', {
        id: 'biz:tier60_clear',
        shortTitle: '清场调度',
        icon: 'shield',
        badge: '清场',
        category: '资本权力',
        tier: 'aura'
      });
    }
    const strongest = (rows, target) => {
      const byEffect = new Map();
      for (const b of rows || []) {
        if (!b || b.turns <= 0 || b.spent || b.effect_id === 'inactive') continue;
        const key = b.effect_id || b.id || b.name;
        const prev = byEffect.get(key);
        if (!prev || b.tier > prev.tier || (b.tier === prev.tier && b.turns > prev.turns)) byEffect.set(key, b);
      }
      const winners = [...byEffect.values()];
      for (const b of rows || []) {
        if (!b?.name || b.turns <= 0 || b.effect_id === 'inactive') continue;
        const covered = b.effect_id === 'sensory' && PEOPLE.includes(target) && passiveLevel(target) > sensoryLevel(target);
        if (!covered && winners.includes(b)) continue;
        const status = b.spent ? '已用完' : '被覆盖';
        push(`${target} · ${b.name} · ${status}`,effectInfo(b,target),'is-buff',{
          id:`reserve:${target}:${b.id}:${b.source_item_id}`, turns:b.turns, pinned:false, group:'timed', speaker:target
        });
      }
      return winners;

    };
    const sensoryLevel = who => Math.max(0, ...characterBuffList(w, who)
      .filter(b => b.effect_id === 'sensory' && b.turns > 0).map(b => Number(b.tier?.[1]) || 0));
    const passiveLevel = who => Math.max(0, ...(w.effective_auras || [])
      .filter(a => a.targets?.includes(who) && !stageCtx.moved).map(a => Number(a.level) || 0));
    // Host active scoped buffs (Schema v3: buffs.host)
    const hostBuffs = Array.isArray(w.host_buffs) ? w.host_buffs : [];
    for (const hb of strongest(hostBuffs,'宿主')) {
      if (!hb || !hb.name) continue;
      const hasTurns = Number.isFinite(Number(hb.turns));
      const turnsNum = hasTurns ? Number(hb.turns) : null;
      const turnsTxt = hasTurns ? `·${turnsNum}轮` : '';
      const domMeta = BUFF_DOMAIN_META[hb.domain] || BUFF_DOMAIN_META.proxy;
      push(`◈ ${hb.name}${turnsTxt}`, effectInfo(hb,'宿主'), domMeta.tone, {
        id: `hostbuff:${hb.name}`,
        shortTitle: hb.name,
        surfaceText: `${hb.name}`,
        icon: domMeta.icon,
        badge: hasTurns ? `${turnsNum}轮` : domMeta.label,
        turns: turnsNum,
        category: '宿主法则',
        tier: 'aura',
        group: 'timed',
        accent: domMeta.accent,
        speaker: '你'
      });
    }

    // Current room zone buffs (Schema v3: buffs.zones filtered by location + sub_location)
    const zoneBuffs = (!stageCtx.moved && Array.isArray(w.zone_buffs)) ? w.zone_buffs : [];
    for (const zb of strongest(zoneBuffs,'本室')) {
      if (!zb || !zb.name) continue;
      const hasTurns = Number.isFinite(Number(zb.turns));
      const turnsNum = hasTurns ? Number(zb.turns) : null;
      const turnsTxt = hasTurns ? `·${turnsNum}轮` : '';
      const domMeta = BUFF_DOMAIN_META[zb.domain] || BUFF_DOMAIN_META.stealth;
      const roomTag = zb.sub_location ? `${zb.location || stageCtx.location}·${zb.sub_location}` : (zb.location || stageCtx.location || '当前房间');
      push(`◈ ${zb.name}${turnsTxt}`, effectInfo(zb,roomTag), 'is-zone-buff', {
        id: `zonebuff:${zb.name}`,
        shortTitle: zb.name,
        surfaceText: `${zb.name}`,
        icon: domMeta.icon,
        badge: hasTurns ? `${turnsNum}轮` : '房间',
        turns: turnsNum,
        category: '空间法则',
        tier: 'aura',
        group: 'timed',
        accent: domMeta.accent,
        speaker: '本室'
      });
    }

    // Single-source passive auras from backend (already enforces spot/room isolation, slot exclusivity & attire suspension)
    const castSetAura = new Set(watchHeroes);
    if (!stageCtx.moved) for (const a of w.suspended_auras || []) {
      if (!a.name || (a.target && !castSetAura.has(a.target))) continue;
      push(`${a.name} · 暂停`,a.reason,'is-buff',{id:`suspended:${a.target || ''}:${a.item_id || a.name}`, speaker:a.target || '本室', pinned:false});
    }
    if (!stageCtx.moved && Array.isArray(w.effective_auras)) {
      for (const ea of w.effective_auras) {
        if (!ea || !ea.name || stageCtx.moved) continue;
        const targets = (ea.targets || []).filter(n => castSetAura.has(n));
        for (const n of targets) if (ea.level < passiveLevel(n) || ea.level <= sensoryLevel(n)) {
          push(`${ea.name} · 被覆盖`,`${n} · ${ea.item_id || ea.name} · 同类效果取最高有效强度`,'is-buff',{
            id:`covered:${n}:${ea.item_id || ea.name}`, speaker:n, pinned:false});
        }
        const activeNames = targets.filter(n => ea.level >= passiveLevel(n) && ea.level > sensoryLevel(n)).join('、');
        if (!activeNames) continue;
        if (ea.kind === 'deployed_aroma') {
          if (stageCtx.moved) continue;
          const spotLbl = ea.spot ? `${ea.location || stageCtx.location}·${ea.spot}` : (ea.location || stageCtx.location || '本室');
          push(`❀ ${ea.name}`, activeNames + ' · ' + (ea.desc || `安置于${spotLbl}，同室生效`), 'is-aroma', {
            id: `aroma:${ea.item_id || ea.name}`,
            shortTitle: ea.name,
            icon: 'aroma',
            badge: '同室香',
            category: '空间扩香',
            tier: 'aura',
            group: 'passive'
          });
        } else if (ea.kind === 'delivered_aura' || ea.kind === 'wardrobe_aura') {
          if (ea.target && !castSetAura.has(String(ea.target))) continue;
          const tLv = ea.tier || ('L' + (ea.level || 1));
          const aName = ea.aura_name || ea.name;
          push('♾ ' + ea.name + ' (' + tLv + ')', activeNames + ' · ' + ea.name + ' · ' + aName + (ea.desc ? (' — ' + ea.desc) : ''), 'is-aroma', {
            id: 'aura:deliv:' + activeNames + ':' + (ea.item_id || ea.name),
            shortTitle: String(aName).slice(0, 6),
            icon: 'aroma',
            badge: '常驻',
            category: '常置器物',
            tier: 'aura',
            group: 'passive',
            speaker: ea.target || ''
          });
        } else if (ea.kind === 'carried_aura') {
          const tLv = ea.tier || ('L' + (ea.level || 1));
          const aName = ea.aura_name || ea.name;
          push('♾ ' + ea.name + ' (' + tLv + ')', activeNames + ' · ' + ea.name + ' · ' + aName + (ea.desc ? (' — ' + ea.desc) : ''), 'is-aroma', {
            id: 'aura:carry:' + (ea.item_id || ea.name),
            shortTitle: String(aName).slice(0, 6),
            icon: 'aroma',
            badge: '随身',
            category: '随身器物',
            tier: 'aura',
            group: 'passive'
          });
        }
      }
    }

    for (const who of watchHeroes) {
      const pfx = multiHero ? (who.slice(-2) + '·') : '';
      const hStats = getLiveCharStats(who);
      if (hStats && hStats.passiveLv >= 4) {
        const lv4Ready = hStats.mindCues.ready;
        push(`♛ ${pfx}深渊支配 Lv.4`, lv4Ready
          ? '可提出主导方案，也可以请她带领。具体配合由双方商量。'
          : '锁门独处、状态合适，天平达到 +16 或堕落达到 30 时可提议主导。', 'is-peak', {
          id: `passive:${who}:lv4`,
          shortTitle: `${pfx}深渊支配`,
          icon: 'crown',
          badge: 'Lv.4',
          category: '终盘支配',
          tier: 'core',
          speaker: who
        });
      } else if (hStats && hStats.passiveLv >= 3) {
        push(`✦ ${pfx}心防瓦解 Lv.3`, '可商量偏好微调，有效动作湿润+20%/开发+15%，实际交出主导权时天平+4', 'is-intimate', {
          id: `passive:${who}:lv3`,
          shortTitle: `${pfx}心防瓦解`,
          icon: 'mind',
          badge: 'Lv.3',
          category: '心防质变',
          tier: 'aura',
          speaker: who
        });
      }
      for (const b of strongest(characterBuffList(w, who),who)) {
        if (!b || !b.name || (b.effect_id === 'sensory' && passiveLevel(who) > sensoryLevel(who))) continue;
        const hasTurns = Number.isFinite(Number(b.turns));
        const turnsNum = hasTurns ? Number(b.turns) : null;
        const turnsTxt = hasTurns ? `·${turnsNum}轮` : '';
        const isFluid = isFluidLock(b);
        const domKey = isFluid ? 'physiology' : (BUFF_DOMAIN_META[b.domain] ? b.domain : 'sensual');
        const domMeta = BUFF_DOMAIN_META[domKey];
        push(`✦ ${pfx}${b.name} ${b.tier || ""}${turnsTxt}`, effectInfo(b,who) + (isFluid && w.physiology?.[who]?.fluid_lock_suspended ? ' · 余温中暂缓' : b.effect_id === 'rephrase' ? ' · 待触发' : ''), domMeta.tone, {
          id: `buff:${who}:${b.effect_id || b.id}:${b.source_item_id || b.id}`,
          shortTitle: `${pfx}${b.name}`,
          icon: domMeta.icon,
          badge: hasTurns ? `${turnsNum}轮` : domMeta.label,
          turns: turnsNum,
          category: domMeta.label,
          tier: isFluid ? 'core' : 'aura',
          group: isFluid ? 'core' : 'timed',
          accent: domMeta.accent,
          speaker: who
        });
      }
    }

    for (const who of watchHeroes) {
      const pfx = multiHero ? (who.slice(-2) + '·') : '';
      const cues = deriveHeroineMindCues(w, who);
      if (cues.afterglow) {
        push(`${pfx}余韵未平`, '生理余韵尚在，情感与感官更易触动', 'is-micro', {
          id: `micro:${who}:residual`,
          shortTitle: `${pfx}余韵未平`,
          icon: 'mind',
          category: '心防微态',
          tier: 'subtle',
          speaker: who
        });
      } else if (cues.coyFluster) {
        push(`${pfx}心绪失守`, '仍有些羞窘，听她怎么说', 'is-micro', {
          id: `micro:${who}:confusion`,
          shortTitle: `${pfx}心绪失守`,
          icon: 'mind',
          category: '心防微态',
          tier: 'subtle',
          speaker: who
        });
      } else if (cues.eased) {
        push(`${pfx}戒备微松`, '近期互动有所缓和，当下意愿另看回应', 'is-ease', {
          id: `micro:${who}:ease`,
          shortTitle: `${pfx}戒备微松`,
          icon: 'ease',
          category: '心防微态',
          tier: 'subtle',
          speaker: who
        });
      }

      const att = im.attire?.[who];
      const attLabel = att ? (ATTIRE_STATE_LABELS[att.state] || '') : '';
      if (attLabel) {
        push(`${pfx}${attLabel}`, att.outfit && att.outfit !== 'default' ? att.outfit : '衣着状态发生变化', 'is-attire', {
          id: `attire:${who}:${att.state}`,
          shortTitle: `${pfx}${attLabel}`,
          icon: 'attire',
          category: '着装状态',
          tier: 'subtle',
          speaker: who
        });
      }

      const traces = Array.isArray(im.traces?.[who]) ? im.traces[who] : [];
      for (const tr of traces.slice(0, 2)) {
        if (tr?.kind) {
          push(`${pfx}${tr.kind}`, tr.desc || '身上留有明显痕迹', 'is-trace', {
            id: `trace:${who}:${tr.kind}`,
            shortTitle: `${pfx}${tr.kind}`,
            icon: 'trace',
            category: '留痕印记',
            tier: 'subtle',
            speaker: who
          });
        }
      }

      const wet = Number(im.wetness?.[who] || 0);
      if (wet >= 50) {
        const wetTitle = wet >= 80 ? '泛滥湿透' : '明显泛水';
        push(`${pfx}${wetTitle}`, `当前生理湿润度 ${wet}%`, 'is-intimate', {
          id: `wet:${who}`,
          shortTitle: `${pfx}${wetTitle}`,
          icon: 'drop',
          badge: `${wet}%`,
          category: '生理湿润',
          tier: wet >= 80 ? 'core' : 'aura',
          speaker: who
        });
      }
    }

    const hp = im.host_phys;
    if (hp && typeof hp === 'object') {
      const hDes = Number(hp.desire) || 0;
      const hClimax = Number(hp.climax) || 0;
      const hVigor = Number.isFinite(Number(hp.vigor)) ? hp.vigor : 100;
      if (hClimax >= 75) {
        push(`临射 ${hClimax}%`, `临界值 ${hClimax}% · 耐力 ${hVigor}，已临近边缘由你掌控节奏`, 'is-peak', {
          id: 'host:climax',
          shortTitle: '射精临界',
          icon: 'flame',
          badge: `${hClimax}%`,
          category: '主角状态',
          tier: 'core'
        });
      } else if (im.scene_active || hDes >= 40) {
        push(`宿主欲 ${hDes}`, `主角欲火 ${hDes} · 当前耐力 ${hVigor}`, hDes >= 85 ? 'is-peak' : 'is-host', {
          id: 'host:desire',
          shortTitle: '主角欲火',
          icon: 'flame',
          badge: `${hDes}`,
          category: '主角状态',
          tier: hDes >= 85 ? 'core' : 'subtle'
        });
      }
    }

    // 冰山水上收敛：默认返回完整列表供「现场态息单 / 局势札记卡」零丢失展示；仅当调用方传入 maxPerHero > 0（表面 HUD 收敛）时按优先级截断
    if (!out.length && visibleExpired(w,stageCtx).length) {
      push('刚到期','查看下方到期记录','is-buff',{id:'expiry', group:'timed', badge:'到期', pinned:false});
    }
    const MAX_HERO_STAGE_CHIPS = 3;
    const capPerHero = Number(opts?.maxPerHero || 0);
    if (!(capPerHero > 0)) return out;
    const limitPerHero = Math.min(MAX_HERO_STAGE_CHIPS, capPerHero);
    const heroCounts = Object.create(null);
    const chipPriority = it => {
      const id = String(it?.id || '');
      if (it?.tier === 'core' || id.includes('体液锁定') || id.startsWith('passive:')) return 1;
      if (id.startsWith('buff:')) return 2;
      if (id.startsWith('micro:')) return 3;
      if (id.startsWith('wet:')) return 4;
      if (id.startsWith('attire:')) return 5;
      return 6;
    };
    const speakerBuckets = Object.create(null);
    for (const it of out) {
      if (it && it.speaker && PEOPLE.includes(it.speaker)) {
        (speakerBuckets[it.speaker] ||= []).push(it);
      }
    }
    const allowedSpeakerIds = new Set();
    for (const spk of Object.keys(speakerBuckets)) {
      const ranked = speakerBuckets[spk].slice().sort((a, b) => chipPriority(a) - chipPriority(b));
      for (const kept of ranked.slice(0, limitPerHero)) {
        allowedSpeakerIds.add(kept.id);
      }
    }
    const trimmed = [];
    for (const it of out) {
      if (it && it.speaker && PEOPLE.includes(it.speaker)) {
        if (!allowedSpeakerIds.has(it.id)) continue;
        const c = heroCounts[it.speaker] || 0;
        if (c >= limitPerHero) continue;
        heroCounts[it.speaker] = c + 1;
      }
      trimmed.push(it);
    }
    return trimmed;
  }

  function spawnSensoryStamps(s) {
    const host = $('sensoryStampHost');
    if (!host || !s || reducedMotion()) return;
    const labels = [];
    const changes = Array.isArray(s.changes) ? s.changes : [];
    for (const ch of changes) {
      if (!ch || !ch.attribute || !Number.isFinite(Number(ch.delta)) || Number(ch.delta) === 0) continue;
      const d = Number(ch.delta);
      const sign = d > 0 ? '+' : '';
      const who = ch.target && ch.target !== '徐志北' ? (ch.target.slice(-2) + '·') : '';
      const tone = (ch.attribute === '羞耻' || ch.attribute === '欲望' || ch.attribute === '堕落' || ch.attribute === '沉沦')
        ? 'is-rose'
        : (ch.attribute === '好感' ? 'is-fuchsia' : 'is-cyan');
      labels.push({ text: `${who}${ch.attribute} ${sign}${d}`, tone });
      if (labels.length >= 4) break;
    }
    if (!labels.length && Array.isArray(s.state_notes)) {
      for (const n of s.state_notes.slice(0, 2)) {
        if (n?.label || n?.text) labels.push({ text: n.label || n.text, tone: 'is-fuchsia' });
      }
    }
    labels.forEach((item, idx) => {
      const pill = node('div', 'sensory-stamp ' + item.tone, item.text);
      pill.style.animationDelay = (idx * 150) + 'ms';
      host.append(pill);
      setTimeout(() => pill.remove(), 2500 + idx * 150);
    });
  }

  function renderDesktopSideFocus() {
    const box = $('sideFocusCard');
    if (!box) return;
    if (isMobileViewport()) return;
    const w = snapshot?.world;
    if (!w) {
      if (box.dataset.focusSig !== '') {
        box.dataset.focusSig = '';
        box.replaceChildren();
      }
      return;
    }
    const stageCtx = getActiveStageContext(w);
    const stageLoc = stageCtx.location;
    const cast = stageCtx.cast || [];
    const focus = (desktopFocusName && cast.includes(desktopFocusName))
      ? desktopFocusName
      : (primaryPortraitHero(w) || cast[0] || '');

    const still = resolveSceneStill(stageLoc);
    const hasPort = Boolean(focus && hasCharacterPortrait(focus));
    const asset = hasPort ? resolveCharacterAsset(focus, { location: stageLoc }) : null;
    const clockTxt = w.progression?.runtime?.clock ? formatGameClock(w.progression.runtime.clock, w.weekday || '') : '当前场景';
    const focusSig = [
      hasPort ? 'P' : 'D',
      focus,
      stageLoc || '',
      asset?.url || '',
      asset?.slot || '',
      still?.url || '',
      hasPort ? '' : clockTxt
    ].join('|');
    if (box.dataset.focusSig === focusSig) return;
    box.dataset.focusSig = focusSig;
    box.replaceChildren();

    if (hasPort) {
      const btn = node('button', 'side-focus-portrait');
      btn.type = 'button';
      const im = node('img');
      im.src = withThumb(asset?.url || image(focus, 'into.png'), 'plate');
      im.alt = focus;
      im.style.objectPosition = asset?.pos || '50% 16%';
      im.loading = 'lazy';
      im.decoding = 'async';
      const meta = node('div', 'side-focus-meta');
      meta.append(node('strong', '', focus), node('span', '', asset?.label || CHAR_META[focus]?.role || ''));
      btn.append(im, node('div', 'side-focus-scrim'), meta);
      btn.onclick = () => { haptic(8); showPortrait(focus, asset?.slot || ''); };
      box.append(btn);
      return;
    }

    // Flip seamlessly to Location Empty Still + Dossier Card for 徐承邺, AI NPCs, or Solo!
    const dossier = focus
      ? buildNpcDossierData(focus)
      : {
          name: stageLoc || '此刻独处',
          seal: (stageLoc || '静').slice(0, 1),
          role: clockTxt,
          summary: '此刻四下安静，无人同席。可轻触查看场景空镜或移步前往他处。'
        };
    const btn = node('button', 'side-focus-dossier');
    btn.type = 'button';
    const head = node('div', 'side-focus-scene-head');
    if (still?.url) {
      const im = node('img');
      im.src = withThumb(still.url, 'plate');
      im.alt = stageLoc || '';
      im.loading = 'lazy';
      im.decoding = 'async';
      head.append(im);
    }
    const meta = node('div', 'side-focus-meta');
    meta.append(node('strong', '', dossier.name), node('span', '', dossier.role));
    head.append(node('div', 'side-focus-scrim'), meta);
    btn.append(head, node('div', 'side-focus-dossier-body', dossier.summary));
    btn.onclick = () => {
      haptic(8);
      if (focus) openGazeLens(focus, { isHold: false });
      else openSceneLens(stageLoc);
    };
    box.append(btn);
  }

  function previewChoiceWeight(optId) {
    const beam = $('hudScalesBeam');
    const hold = $('hudStaminaHold');
    const fill = $('hudStaminaFill');
    const valEl = $('hudStaminaVal');
    const pg = progression();
    const tiltMap = { A: -5, B: 0, C: 9 };

    if (!optId) {
      if (beam) {
        beam.classList.remove('is-weighted');
        beam.style.transform = '';
      }
      updateHudVitals();
      return;
    }
    if (beam) {
      beam.classList.add('is-weighted');
      beam.style.transform = 'rotate(' + (tiltMap[optId] || 0) + 'deg)';
    }
    if (pg && fill && hold && valEl) {
      const st = Math.max(0, Math.min(100, pg.stamina));
      const cost = optionCost(optId) || 0;
      const after = Math.max(0, st - cost);
      hold.setAttribute('stroke-dashoffset', String(HUD_RING_C * (1 - st / 100)));
      fill.setAttribute('stroke-dashoffset', String(HUD_RING_C * (1 - after / 100)));
      valEl.textContent = String(after);
    }
  }

  let composerSheetOpen = false;
  let pendingItemAttachment = null; // Reserved for Phase 3 item attachment capsule
  let customOptionBase = null; // { segmentId, id, originalText, displayText, operation }
  let stashedDraftBeforeOptionLoad = null; // { text, attached } for 1-click restore when overwriting free draft
  let lastOptionEditBarSig = '';
  let movePickerOpenInline = false;
  let movePickerOpenSheet = false;
  let dismissedMoveSuggestDest = '';
  let selectedMoveCompanions = [];

  const INTIMATE_CONSOLE_TACTICS = [
    { id: 'soothe', label: '温存缓气', tag: '轻柔', tilt: -5, haptic: 'tease', desc: '放慢呼吸温存安抚，护住体力与余温', prose: '放缓力道轻柔摩挲安抚，顺着她的呼吸节奏给她片刻喘息与温存' },
    { id: 'tease', label: '轻挑慢磨', tag: '升温', tilt: 0, haptic: 'tease', desc: '贴合敏感带细碎挑逗，积蓄湿润与欲念', prose: '指腹若有似无地绕着敏感边缘细碎打转，不急着深入，只一点点撩起她的湿热与轻颤' },
    { id: 'whisper_press', label: '贴耳攻心', tag: '破防', tilt: 4, haptic: 'heartbeat', desc: '俯身低语戳破嘴硬，撬动羞耻防线', prose: '俯身贴近耳畔压低嗓音，用温热吐息与笃定低语一点点戳破她的强装镇定' },
    { id: 'edge_hold', label: '悬停折磨', tag: '控欲', tilt: 6, haptic: 'edge', desc: '逼近临界边缘刻意放缓，叠加连潮张力', prose: '故意将刺激精准推到临界边缘却骤然放慢半拍，吊着她的呼吸不肯轻易给个痛快' },
    { id: 'dominate', label: '强势压迫', tag: '主导', tilt: 9, haptic: 'climax', desc: '收紧掌控深度推进，撬动天平冲刺绝顶', prose: '稳稳扣住她的节奏毫不退让地加深力道与频率，强势主导这一拍的起伏直到她再难自持' },
  ];

  let intimateConsoleState = {
    mode: 'console',
    wasIntimate: false,
    target: '',
    zone: '',
    cueId: '',
    outfitHookId: '',
    tactic: 'tease',
    whisper: '',
  };

  function resetIntimateConsoleState(keepMode = false) {
    intimateConsoleState = {
      mode: keepMode ? intimateConsoleState.mode : 'console',
      wasIntimate: false,
      target: '',
      zone: '',
      cueId: '',
      outfitHookId: '',
      tactic: 'tease',
      whisper: '',
    };
  }

  function collectIntimateOutfitHooks(w, who) {
    const equipped = collectHeroineEquippedWardrobe(w, who);
    const out = [];
    const seen = new Set();
    for (const entry of equipped) {
      if (!entry || !entry.item || entry.state === 'removed') continue;
      const item = entry.item;
      const name = String(item.name || '').trim();
      if (!name) continue;
      const traits = Array.isArray(item.wardrobe?.traits) ? item.wardrobe.traits : [];
      const slot = String(entry.slot || '');
      let id = item.id + ':' + slot;
      let label = '';
      let prose = '';
      if (traits.includes('collar_leash') || slot === 'neck') {
        label = '轻牵 · ' + name;
        prose = `顺势轻牵颈间那枚「${name}」将她微微拉近`;
      } else if (traits.includes('blindfold')) {
        label = '盲视 · ' + name;
        prose = `指尖轻按覆在她眼前的「${name}」收紧她的感官聚焦`;
      } else if (traits.includes('open_crotch')) {
        label = '探触 · ' + name;
        prose = `顺着「${name}」预留的贴身缝隙直接探指轻触`;
      } else if (slot === 'legs' || slot === 'feet' || traits.includes('garter') || traits.includes('high_heel')) {
        label = '隔衣摩挲 · ' + name;
        prose = `掌心隔着「${name}」细腻的织物纹理缓缓游走摩挲`;
      } else if (slot === 'panties' || slot === 'bra' || slot === 'outer' || slot === 'waist_hand') {
        label = '轻拨边缘 · ' + name;
        prose = `指尖勾住「${name}」的贴身边缘轻轻拨弄试探`;
      } else {
        continue;
      }
      if (seen.has(id)) continue;
      seen.add(id);
      out.push({ id, label, prose });
      if (out.length >= 3) break;
    }
    return out;
  }

  function buildIntimateConsoleAction({ target, zoneLabel, cue, outfitHook, tacticObj, whisper }) {
    const parts = [`将手与注意力落在${target}的「${zoneLabel}」`];
    if (outfitHook?.prose) parts.push(outfitHook.prose);
    if (cue?.name) parts.push(`顺势唤起她铭刻过的「${cue.name}」记忆反应`);
    parts.push(`以「${tacticObj.label}」的节奏${tacticObj.prose}`);
    const body = '（' + parts.join('，') + '）';
    const wTxt = String(whisper || '').trim();
    if (!wTxt) return body;
    const cleanW = wTxt.replace(/^["“「]+|["”」]+$/g, '').trim();
    return cleanW ? (body + '“' + cleanW + '”') : body;
  }

  function previewIntimateTacticWeight(tacticId, w = snapshot?.world) {
    const tac = INTIMATE_CONSOLE_TACTICS.find(x => x.id === tacticId) || INTIMATE_CONSOLE_TACTICS[1];
    const beam = $('hudScalesBeam');
    const hold = $('hudStaminaHold');
    const fill = $('hudStaminaFill');
    const valEl = $('hudStaminaVal');
    const pg = progression();
    if (beam) {
      beam.classList.add('is-weighted');
      beam.style.transform = 'rotate(' + (tac?.tilt || 0) + 'deg)';
    }
    if (pg && fill && hold && valEl) {
      const st = Math.max(0, Math.min(100, pg.stamina));
      const cost = customReserveCost(w);
      const after = Math.max(0, st - cost);
      hold.setAttribute('stroke-dashoffset', String(HUD_RING_C * (1 - st / 100)));
      fill.setAttribute('stroke-dashoffset', String(HUD_RING_C * (1 - after / 100)));
      valEl.textContent = String(after);
    }
  }

  function renderIntimateConsole(w, canShow) {
    const sw = $('intimateModeSwitch');
    const deck = $('intimateConsoleDeck');
    const choicesEl = $('choices');
    if (!sw || !deck || !choicesEl) return;

    const intimateOn = Boolean(canShow && isIntimateActive(w));
    const roomActors = Array.isArray(w?.intimate?.present_actors) && w.intimate.present_actors.length
      ? w.intimate.present_actors
      : (w?.cast || []);
    const heroinesHere = (w?.cast || []).filter(n => PEOPLE.includes(n) && roomActors.includes(n));
    const eligible = intimateOn && heroinesHere.length > 0;

    if (!eligible) {
      if (intimateConsoleState.wasIntimate) resetIntimateConsoleState(false);
      sw.hidden = true;
      deck.hidden = true;
      choicesEl.hidden = false;
      return;
    }

    if (!intimateConsoleState.wasIntimate) {
      intimateConsoleState.wasIntimate = true;
      intimateConsoleState.mode = 'console';
      intimateConsoleState.cueId = '';
      intimateConsoleState.outfitHookId = '';
      intimateConsoleState.whisper = '';
    }
    if (!heroinesHere.includes(intimateConsoleState.target)) {
      intimateConsoleState.target = heroinesHere[0];
      intimateConsoleState.zone = '';
      intimateConsoleState.cueId = '';
      intimateConsoleState.outfitHookId = '';
    }

    sw.hidden = false;
    sw.querySelectorAll('.intimate-mode-btn').forEach(btn => {
      const m = btn.dataset.icMode === 'cards' ? 'cards' : 'console';
      const activeBtn = intimateConsoleState.mode === m;
      btn.setAttribute('aria-selected', String(activeBtn));
      btn.classList.toggle('is-active', activeBtn);
      btn.onclick = () => {
        if (intimateConsoleState.mode === m) return;
        haptic(8);
        uiCue('tab');
        disarmChoice();
        intimateConsoleState.mode = m;
        if (m === 'console') previewIntimateTacticWeight(intimateConsoleState.tactic, w);
        else previewChoiceWeight(null);
        renderIntimateConsole(snapshot?.world, canShow);
        sizing();
      };
    });

    const showConsole = intimateConsoleState.mode === 'console';
    choicesEl.hidden = showConsole;
    deck.hidden = !showConsole;
    if (!showConsole) return;

    const who = intimateConsoleState.target;
    const st = getLiveCharStats(who) || { desire: 0, orgasm: 0, stamina: 100, shame: 100 };
    const zones = Array.isArray(w?.body_zone_meta?.zones) && w.body_zone_meta.zones.length
      ? w.body_zone_meta.zones
      : ['mouth', 'chest', 'waist', 'legs', 'core'];
    const zoneLabels = w?.body_zone_meta?.labels || {
      mouth: '唇舌与颈侧', chest: '胸口与敏感尖', waist: '腰腹与脊线', legs: '腿根与足踝', core: '私密核心'
    };
    const sigZones = new Set(w?.body_zone_meta?.signatures?.[who] || []);
    const devMap = w?.intimate?.body_dev?.[who] || {};
    if (!zones.includes(intimateConsoleState.zone)) {
      const firstSig = zones.find(z => sigZones.has(z));
      intimateConsoleState.zone = firstSig || zones[0];
    }

    const heldTargets = Array.isArray(w?.intimate?.climax_held_targets) ? w.intimate.climax_held_targets : [];
    const isEdged = heldTargets.includes(who) || Number(st.orgasm || 0) >= 95;
    const hostVigor = Number(w?.intimate?.host_phys?.vigor ?? 100);
    const reserveCost = customReserveCost(w);
    const guardInfo = staminaGuard(w);
    const guardOn = Boolean(guardInfo.active && reserveCost === 0);
    const canSubmit = !ordinaryBlocked() && afford(reserveCost);
    const cues = heroineUnlockedBodyCues(w, who).filter(c => !c.cooldown);
    const zoneCues = cues.filter(c => !Array.isArray(c.zones) || !c.zones.length || c.zones.includes(intimateConsoleState.zone));
    const activeCue = zoneCues.find(c => c.id === intimateConsoleState.cueId) || null;
    if (intimateConsoleState.cueId && !activeCue) intimateConsoleState.cueId = '';

    const outfitHooks = collectIntimateOutfitHooks(w, who);
    const activeHook = outfitHooks.find(h => h.id === intimateConsoleState.outfitHookId) || null;
    if (intimateConsoleState.outfitHookId && !activeHook) intimateConsoleState.outfitHookId = '';

    const tacticObj = INTIMATE_CONSOLE_TACTICS.find(t => t.id === intimateConsoleState.tactic) || INTIMATE_CONSOLE_TACTICS[1];
    const hasHoldSpec = (w?.growth?.choices || []).some(c => c && c.id === 'hold');

    const consoleSig = JSON.stringify([
      heroinesHere,
      who,
      st.desire,
      st.orgasm,
      st.stamina,
      isEdged,
      hostVigor,
      reserveCost,
      guardOn,
      canSubmit,
      intimateConsoleState.zone,
      intimateConsoleState.cueId,
      intimateConsoleState.outfitHookId,
      intimateConsoleState.tactic,
      hasHoldSpec,
      zones.map(z => Number(devMap[z] || 0)),
      zoneCues.map(c => c.id),
      outfitHooks.map(h => h.id),
    ]);
    if (deck.dataset.sig === consoleSig && deck.childElementCount > 0) {
      return;
    }
    deck.dataset.sig = consoleSig;
    deck.replaceChildren();

    // Target switcher (when multiple heroines share the intimate scene)
    if (heroinesHere.length > 1) {
      const tRow = node('div', 'ic-target-row');
      for (const hName of heroinesHere) {
        const tb = node('button', 'ic-target-pill' + (hName === who ? ' is-selected' : ''), hName);
        tb.type = 'button';
        tb.setAttribute('aria-pressed', String(hName === who));
        tb.onclick = () => {
          hapticCue('tease');
          uiCue('tap');
          intimateConsoleState.target = hName;
          intimateConsoleState.zone = '';
          intimateConsoleState.cueId = '';
          intimateConsoleState.outfitHookId = '';
          renderIntimateConsole(snapshot?.world, canShow);
        };
        tRow.append(tb);
      }
      deck.append(tRow);
    }

    // Live Physiological Telemetry Strip
    const vitals = node('div', 'ic-vitals-bar');
    vitals.append(
      node('span', 'ic-vital-pill is-desire', `${who} · 欲 ${st.desire}`),
      node('span', 'ic-vital-pill ' + (isEdged ? 'is-edge' : 'is-orgasm'), isEdged ? '99% · 临界悬停' : `高潮 ${st.orgasm}%`),
      node('span', 'ic-vital-pill' + (st.stamina <= 15 ? ' is-warn' : ''), st.stamina <= 15 ? '她已断电' : `她体 ${st.stamina}`),
      node('span', 'ic-vital-pill', `耐力 ${hostVigor}`),
      node('span', 'ic-vital-pill is-cost', guardOn ? '护航 0 体力' : (guardInfo.active ? `预扣 ${reserveCost}（护底 ${guardInfo.floor}）` : `预扣 ${reserveCost} 退差`))
    );
    deck.append(vitals);

    // Step 1: Zone Selector
    const zSec = node('div', 'ic-section');
    zSec.append(node('div', 'ic-section-title', '一 · 锁定部位与触点'));
    const zGrid = node('div', 'ic-zone-grid');
    for (const z of zones) {
      const val = Number(devMap[z] || 0);
      const isSig = sigZones.has(z);
      const selected = intimateConsoleState.zone === z;
      const zb = node('button', 'ic-zone-btn' + (selected ? ' is-selected' : '') + (isSig ? ' is-sig' : ''));
      zb.type = 'button';
      zb.setAttribute('aria-pressed', String(selected));
      const topLine = node('span', 'ic-zone-name', (isSig ? '✦ ' : '') + (zoneLabels[z] || z));
      const subLine = node('small', 'ic-zone-dev', `开发 ${val}`);
      zb.append(topLine, subLine);
      zb.onclick = () => {
        hapticCue('tease');
        uiCue('choice_arm');
        intimateConsoleState.zone = z;
        intimateConsoleState.cueId = '';
        renderIntimateConsole(snapshot?.world, canShow);
      };
      zGrid.append(zb);
    }
    zSec.append(zGrid);

    if (zoneCues.length || outfitHooks.length) {
      const subRow = node('div', 'ic-sub-hooks');
      for (const c of zoneCues.slice(0, 2)) {
        const picked = intimateConsoleState.cueId === c.id;
        const cb = node('button', 'ic-hook-chip is-cue' + (picked ? ' is-selected' : ''), (picked ? '✓ ' : '✦ 锚点 · ') + c.name);
        cb.type = 'button';
        cb.title = c.cue_hint || '';
        cb.setAttribute('aria-pressed', String(picked));
        cb.onclick = () => {
          hapticCue('heartbeat');
          uiCue('tap');
          intimateConsoleState.cueId = picked ? '' : c.id;
          renderIntimateConsole(snapshot?.world, canShow);
        };
        subRow.append(cb);
      }
      for (const hk of outfitHooks) {
        const picked = intimateConsoleState.outfitHookId === hk.id;
        const hb = node('button', 'ic-hook-chip is-outfit' + (picked ? ' is-selected' : ''), (picked ? '✓ ' : '◈ ') + hk.label);
        hb.type = 'button';
        hb.setAttribute('aria-pressed', String(picked));
        hb.onclick = () => {
          hapticCue('tease');
          uiCue('tap');
          intimateConsoleState.outfitHookId = picked ? '' : hk.id;
          renderIntimateConsole(snapshot?.world, canShow);
        };
        subRow.append(hb);
      }
      zSec.append(subRow);
    }
    deck.append(zSec);

    // Step 2: Rhythm / Tactic Selector
    const tSec = node('div', 'ic-section');
    tSec.append(node('div', 'ic-section-title', '二 · 控场节奏'));
    const tGrid = node('div', 'ic-tactic-grid');
    for (const tac of INTIMATE_CONSOLE_TACTICS) {
      const selected = intimateConsoleState.tactic === tac.id;
      const bonus = tac.id === 'edge_hold' && (isEdged || hasHoldSpec);
      const tb = node('button', 'ic-tactic-btn' + (selected ? ' is-selected' : '') + (bonus ? ' is-highlight' : ''));
      tb.type = 'button';
      tb.dataset.tactic = tac.id;
      tb.setAttribute('aria-pressed', String(selected));
      tb.title = tac.desc;
      tb.append(
        node('span', 'ic-tactic-name', tac.label),
        node('small', 'ic-tactic-tag', bonus ? '临界契合' : tac.tag)
      );
      tb.onclick = () => {
        hapticCue(tac.haptic);
        uiCue('choice_arm');
        intimateConsoleState.tactic = tac.id;
        previewIntimateTacticWeight(tac.id, w);
        renderIntimateConsole(snapshot?.world, canShow);
      };
      tGrid.append(tb);
    }
    tSec.append(tGrid, node('p', 'ic-tactic-desc', tacticObj.desc));
    deck.append(tSec);

    // Step 3: Optional Whisper + Action Buttons
    const actRow = node('div', 'ic-action-row');
    const wInput = node('input', 'ic-whisper-input');
    wInput.type = 'text';
    wInput.maxLength = 120;
    wInput.placeholder = '可选：附一句贴耳低语或称呼…';
    wInput.value = intimateConsoleState.whisper || '';
    wInput.oninput = () => { intimateConsoleState.whisper = wInput.value; };

    const btnWrap = node('div', 'ic-action-btns');
    const composePayload = () => buildIntimateConsoleAction({
      target: who,
      zoneLabel: zoneLabels[intimateConsoleState.zone] || intimateConsoleState.zone,
      cue: activeCue,
      outfitHook: activeHook,
      tacticObj,
      whisper: intimateConsoleState.whisper,
    });

    const editBtn = node('button', 'btn-outline ic-edit-btn', '带入编辑');
    editBtn.type = 'button';
    editBtn.disabled = ordinaryBlocked();
    editBtn.onclick = () => {
      if (ordinaryBlocked()) return;
      haptic(8);
      uiCue('tap');
      const curRaw = ($('input')?.value || '').trim();
      if (curRaw && !stashedDraftBeforeOptionLoad) {
        stashedDraftBeforeOptionLoad = { text: curRaw, attached: pendingItemAttachment ? { ...pendingItemAttachment } : null };
      }
      const composed = composePayload();
      cache.draft = composed;
      syncDraftInputs(composed);
      save();
      customComposerExpanded = true;
      intimateConsoleState.whisper = '';
      if (isMobileViewport()) openComposerSheet({ focus: true });
      else {
        controls();
        $('input')?.focus();
      }
      toast(curRaw ? '已带入自由编辑（原草稿已暂存）' : '已带入自由编辑，可继续精修');
    };

    const commitBtn = node('button', 'cta-gold ic-commit-btn', guardOn ? '落定本拍 · 护航免费' : `落定本拍 · 预扣 ${reserveCost}`);
    commitBtn.type = 'button';
    commitBtn.disabled = !canSubmit;
    commitBtn.onclick = () => {
      if (!canSubmit) {
        if (!afford(reserveCost)) toast('体力不足，需先补给或切换轻拍');
        return;
      }
      const composed = composePayload();
      hapticCue(tacticObj.haptic);
      uiCue('choice_commit', { force: true });
      intimateConsoleState.whisper = '';
      previewChoiceWeight(null);
      stageInkCommit({
        text: composed,
        rawDraft: composed,
        op: null,
        optionId: 'CUSTOM',
        source: 'intimate_console',
        attached: null,
        optionBase: null,
        cost: reserveCost,
      });
    };

    btnWrap.append(editBtn, commitBtn);
    actRow.append(wInput, btnWrap);
    deck.append(actRow);
  }

  const DAILY_STANCE_OPTS = [
    { id: 'restrained', label: '克制试探', tilt: -4, note: '为所选选项附加收敛试探语气，降低越界摩擦', clause: '（刻意收着分寸与语气，保持礼貌距离温和试探对方反应）' },
    { id: 'balanced', label: '中正', tilt: 0, note: '按选项原意与原档体力直接落子；切「克制/越界」可微调下一拍选项语气', clause: '' },
    { id: 'bold', label: '露骨越界', tilt: 5, note: '为所选选项附加压近越界张力，破冰收益更高（高防线对象易戒备）', clause: '（故意压近半步放缓语调，目光与语气都带着毫不掩饰的越界试探与压迫感）' },
  ];

  let dailyTacticState = { segmentId: '', stance: 'balanced', stakeKey: '' };

  function resetDailyTacticState(segId = '') {
    dailyTacticState = { segmentId: segId || '', stance: 'balanced', stakeKey: '' };
  }

  function syncDecisionCardsForDailyTactic(w = snapshot?.world) {
    const choicesEl = $('choices');
    if (!choicesEl) return;
    const active = isDailyTacticActive(w);
    const reserveCost = customReserveCost(w);
    choicesEl.classList.toggle('has-daily-tactic', active);
    choicesEl.querySelectorAll('.story-option').forEach(card => {
      const isPause = card.dataset.pause === '1';
      const isMove = Boolean(card.querySelector('.option-move-badge'));
      const costSpan = card.querySelector('.option-cost > span');
      const optId = card.dataset.option || '';
      if (!costSpan || isPause || isMove || !optId) return;
      if (active) {
        costSpan.textContent = `附态预扣 ${reserveCost}`;
      } else {
        const origCost = optionCost(optId, w);
        costSpan.textContent = `预扣 ${origCost}`;
      }
    });
  }

  function collectDailyStakes(w, heroinesHere = []) {
    if (!w || !heroinesHere.length) return [];
    const out = [];
    const heldIds = Array.isArray(w.intel?.held) ? w.intel.held : [];
    const catalog = Array.isArray(w.intel?.catalog) ? w.intel.catalog : [];
    for (const iid of heldIds) {
      const item = catalog.find(x => x && x.id === iid);
      const label = item?.name || iid;
      for (const target of heroinesHere) {
        if (!item?.effects?.[target]) continue;
        out.push({
          key: `intel:${iid}:${target}`,
          kind: 'intel',
          target,
          label: `亮牌 · ${label}`,
          clause: `（顺势点出暗中掌握的「${label}」细节向${target}试探施压，观察她的神色变化）`,
          op: null,
        });
      }
    }
    const keepsakes = Array.isArray(w.intimate?.keepsakes) ? w.intimate.keepsakes.filter(k => k && !k.sealed && k.id && k.name) : [];
    for (const ks of keepsakes) {
      if (!heroinesHere.includes(ks.owner)) continue;
      out.push({
        key: `ks:${ks.id}`,
        kind: 'keepsake',
        target: ks.owner,
        label: `出示珍藏 · ${ks.name}`,
        clause: `（指尖微动，有意无意地亮出暗中收存的那件「${ks.name}」在${ks.owner}视线边缘一掠）`,
        op: { code: 'keepsake_action', keepsake_id: ks.id, action_type: 'confront' },
      });
      if (out.length >= 4) break;
    }
    for (const who of heroinesHere) {
      if (Number(w.physiology?.[who]?.masturbation_trace || 0) > 0) {
        out.push({
          key: `trace:${who}`,
          kind: 'trace',
          target: who,
          label: `暗指余韵 · ${who}`,
          clause: `（话锋若有似无地擦过刚才撞见的私密失态，观察${who}藏不住的慌乱）`,
          op: null,
        });
      }
    }
    return out.slice(0, 4);
  }

  function isDailyTacticActive(w = snapshot?.world) {
    if (!w || isIntimateActive(w)) return false;
    return dailyTacticState.stance !== 'balanced' || Boolean(dailyTacticState.stakeKey);
  }

  function renderDailyTacticStrip(w, canShow, segId = '') {
    const strip = $('dailyTacticStrip');
    if (!strip) return;
    if (segId && dailyTacticState.segmentId && dailyTacticState.segmentId !== segId) {
      resetDailyTacticState(segId);
    } else if (segId && !dailyTacticState.segmentId) {
      dailyTacticState.segmentId = segId;
    }

    const roomActors = Array.isArray(w?.intimate?.present_actors) && w.intimate.present_actors.length
      ? w.intimate.present_actors
      : (w?.cast || []);
    const heroinesHere = (w?.cast || []).filter(n => PEOPLE.includes(n) && roomActors.includes(n));
    const show = Boolean(canShow && w && !isIntimateActive(w) && heroinesHere.length > 0);
    if (!show) {
      strip.hidden = true;
      return;
    }

    const stakes = collectDailyStakes(w, heroinesHere);
    if (dailyTacticState.stakeKey && !stakes.some(s => s.key === dailyTacticState.stakeKey)) {
      dailyTacticState.stakeKey = '';
    }
    const activeStance = DAILY_STANCE_OPTS.find(x => x.id === dailyTacticState.stance) || DAILY_STANCE_OPTS[1];
    const activeStake = stakes.find(s => s.key === dailyTacticState.stakeKey) || null;
    const tacticOn = activeStance.id !== 'balanced' || Boolean(activeStake);
    const reserveCost = customReserveCost(w);

    strip.hidden = false;
    strip.replaceChildren();

    const row = node('div', 'daily-tactic-row');
    row.append(node('span', 'daily-tactic-label', '落子姿态'));
    const stanceWrap = node('div', 'daily-tactic-pills');
    for (const sOpt of DAILY_STANCE_OPTS) {
      const picked = dailyTacticState.stance === sOpt.id;
      const btn = node('button', 'tactic-pill' + (picked ? ' is-selected' : '') + (sOpt.id === 'bold' ? ' is-bold' : ''), sOpt.label);
      btn.type = 'button';
      btn.dataset.sfxHandled = '1';
      btn.setAttribute('aria-pressed', String(picked));
      btn.onclick = ev => {
        ev.stopPropagation();
        if (baseBlocked() || inkCommit) return;
        haptic(sOpt.id === 'bold' ? 12 : 7);
        uiCue('tap');
        dailyTacticState.stance = sOpt.id;
        if (sOpt.tilt) {
          const beam = $('hudScalesBeam');
          if (beam) {
            beam.classList.add('is-weighted');
            beam.style.transform = `rotate(${sOpt.tilt}deg)`;
          }
        } else {
          previewChoiceWeight(null);
        }
        renderDailyTacticStrip(snapshot?.world, canShow, segId);
        syncDecisionCardsForDailyTactic(snapshot?.world);
        if (sOpt.id !== 'balanced') {
          toast(`已切「${sOpt.label}」· 点选上方选项将附带此语气（按自定义预扣退差）`);
          try { strip.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch (_) {}
        } else {
          toast('已恢复「中正」· 按选项原意与原档体力落子');
        }
      };
      stanceWrap.append(btn);
    }
    row.append(stanceWrap);

    if (stakes.length) {
      const stakeWrap = node('div', 'daily-tactic-stakes');
      for (const sk of stakes) {
        const picked = dailyTacticState.stakeKey === sk.key;
        const sb = node('button', 'tactic-stake-pill' + (picked ? ' is-selected' : ''), (picked ? '✓ ' : '◆ ') + sk.label);
        sb.type = 'button';
        sb.dataset.sfxHandled = '1';
        sb.setAttribute('aria-pressed', String(picked));
        sb.onclick = ev => {
          ev.stopPropagation();
          if (baseBlocked() || inkCommit) return;
          hapticCue('heartbeat');
          uiCue('choice_arm');
          dailyTacticState.stakeKey = picked ? '' : sk.key;
          renderDailyTacticStrip(snapshot?.world, canShow, segId);
          syncDecisionCardsForDailyTactic(snapshot?.world);
          if (!picked) {
            toast(`已押筹码「${sk.label}」· 点选上方选项一并亮出`);
            try { strip.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch (_) {}
          }
        };
        stakeWrap.append(sb);
      }
      row.append(stakeWrap);
    }
    strip.append(row);

    const notes = [];
    if (activeStance.note) notes.push(activeStance.note);
    if (activeStake) notes.push(`已压筹码「${activeStake.label}」`);
    if (tacticOn) notes.push(`点选选项按自定义提交（预扣 ${reserveCost} 体力，按实档退差）`);
    strip.append(node('p', 'tactic-hint-line' + (tacticOn ? ' is-active' : ''), notes.join(' · ')));
    syncDecisionCardsForDailyTactic(w);
  }

  function submitDecisionOption(opt) {
    const w = snapshot?.world;
    const isPause = !opt.operation && PURE_PAUSE_RE.test(opt.text);
    const isMove = opt.operation?.code === 'move_player';
    if (!isDailyTacticActive(w) || isPause || isMove) {
      void enqueue(opt.text, opt.operation || null, opt.id);
      return;
    }
    const cost = customReserveCost(w);
    if (!afford(cost)) {
      uiCue('warn');
      toast(`启用姿态/筹码微调需预扣 ${cost} 体力（当前体力不足），可切回「中正」直接落子`);
      return;
    }
    const roomActors = Array.isArray(w?.intimate?.present_actors) && w.intimate.present_actors.length
      ? w.intimate.present_actors
      : (w?.cast || []);
    const heroinesHere = (w?.cast || []).filter(n => PEOPLE.includes(n) && roomActors.includes(n));
    const stakes = collectDailyStakes(w, heroinesHere);
    const activeStance = DAILY_STANCE_OPTS.find(x => x.id === dailyTacticState.stance) || DAILY_STANCE_OPTS[1];
    const activeStake = stakes.find(s => s.key === dailyTacticState.stakeKey) || null;
    const extraParts = [];
    if (activeStance.clause) extraParts.push(activeStance.clause);
    if (activeStake?.clause) extraParts.push(activeStake.clause);
    const finalText = cleanOptionDisplayText(opt.text) + (extraParts.length ? (' ' + extraParts.join('')) : '');
    const op = activeStake?.op ? cloneSimpleObj(activeStake.op) : (opt.operation || null);
    const savedTacticSnapshot = { ...dailyTacticState };
    resetDailyTacticState(current()?.id || '');
    syncDecisionCardsForDailyTactic(w);
    stageInkCommit({
      text: finalText,
      rawDraft: finalText,
      op,
      optionId: 'CUSTOM',
      source: 'daily_tactic',
      attached: null,
      optionBase: null,
      cost,
      savedTactic: savedTacticSnapshot,
    });
  }

  const MOVE_COMPANION_ALIASES = {
    '沈知韫': ['沈知韫', '知韫', '沈董', '董事长', '妈', '妈妈', '母亲'],
    '苏婉青': ['苏婉青', '婉青', '嫂子', '大嫂', '少奶奶'],
    '徐念薇': ['徐念薇', '念薇', '二姐', '姐姐', '姐'],
    '徐承邺': ['徐承邺', '承邺', '大哥', '徐总']
  };
  const MOVE_COMPANION_CUE_RE = /(?:拉着|带着|牵着|陪着|挽着|扶着|抱着|顺路送|开车送|打车送|送|陪|带|和|跟|同|邀|叫上)[^。！？?\r\n]{1,16}(?:一起|一块儿|一块|一同|一并|顺路|下楼|出门|开车|打车|坐车|乘车|驱车|前往|回到|返回|回|去)/;

  function normalizeMoveCompanions(list, w = snapshot?.world) {
    const castHere = new Set((w?.cast || []).filter(c => c && c !== '徐志北'));
    const out = [];
    for (const raw of (Array.isArray(list) ? list : [])) {
      const name = String(raw || '').trim();
      if (!name || name === '徐志北' || !castHere.has(name) || out.includes(name)) continue;
      out.push(name);
      if (out.length >= 4) break;
    }
    return out;
  }

  function buildMoveOperation(dest, companions = [], w = snapshot?.world) {
    const target = String(dest || '').trim();
    const comps = normalizeMoveCompanions(companions, w);
    return comps.length
      ? { code: 'move_player', destination: target, companions: comps }
      : { code: 'move_player', destination: target };
  }

  function formatMoveAttachLabel(dest, companions = []) {
    const comps = Array.isArray(companions) ? companions.filter(Boolean) : [];
    return '📍 本轮转场 → ' + dest + (comps.length ? ('（携' + comps.join('、') + '同行）') : '');
  }

  function formatMoveDefaultAction(dest, companions = []) {
    const comps = Array.isArray(companions) ? companions.filter(Boolean) : [];
    return comps.length ? ('和' + comps.join('、') + '一起前往' + dest) : ('前往' + dest);
  }

  function formatMoveBadgeText(op) {
    const dest = String(op?.destination || '').trim();
    if (!dest) return '';
    const comps = Array.isArray(op?.companions) ? op.companions.filter(Boolean) : [];
    return '前往 · ' + dest + (comps.length ? ('（同行：' + comps.join('、') + '）') : '');
  }

  function toggleMoveCompanion(who, w = snapshot?.world) {
    const name = String(who || '').trim();
    if (!name || name === '徐志北') return;
    const validNow = normalizeMoveCompanions(selectedMoveCompanions, w);
    const next = validNow.includes(name)
      ? validNow.filter(x => x !== name)
      : [...validNow, name].slice(0, 4);
    selectedMoveCompanions = next;
    if (pendingItemAttachment?.operation?.code === 'move_player' && pendingItemAttachment.operation.destination) {
      attachMoveToComposer(pendingItemAttachment.operation.destination, {
        openSheet: false,
        focusInput: false,
        companions: next,
        keepPickerOpen: true,
        silent: true
      });
    } else {
      renderMoveQuickPickers(w);
      renderMoveChips((w?.policy?.locations || []).filter(p => p && p !== w?.location));
      renderBracketChips(w, true);
    }
  }

  function buildMoveCompanionRow(w = snapshot?.world) {
    const castHere = (w?.cast || []).filter(c => c && c !== '徐志北');
    if (!castHere.length) return null;
    const active = normalizeMoveCompanions(
      pendingItemAttachment?.operation?.code === 'move_player'
        ? (pendingItemAttachment.operation.companions || selectedMoveCompanions)
        : selectedMoveCompanions,
      w
    );
    const row = node('div', 'move-companion-row');
    row.append(node('span', 'move-companion-label', '🤝 携同同行（可选）'));
    const list = node('div', 'move-companion-list');
    for (const name of castHere) {
      const picked = active.includes(name);
      const chip = node('button', 'move-companion-chip' + (picked ? ' is-selected' : ''), (picked ? '✓ ' : '＋ ') + name);
      chip.type = 'button';
      chip.setAttribute('aria-pressed', String(picked));
      chip.onclick = () => {
        haptic(8);
        uiCue('tap');
        toggleMoveCompanion(name, w);
      };
      list.append(chip);
    }
    row.append(list);
    return row;
  }

  function placeShortLabel(place) {
    const p = String(place || '').trim();
    return MAP_COORDS[p]?.short || p;
  }

  function placeOccupants(w, place) {
    if (!w || !place) return [];
    const pres = w.presence || {};
    const names = [];
    for (const [name, info] of Object.entries(pres)) {
      if (name === '徐志北' || !info) continue;
      if (info.location === place) names.push(name);
    }
    return names;
  }

  function attachMoveToComposer(dest, { openSheet = false, focusInput = true, companions = null, keepPickerOpen = false, silent = false } = {}) {
    composerBranchMode = 'action';
    const target = String(dest || '').trim();
    const w = snapshot?.world;
    if (!target || !w) return;
    if (target === w.location) {
      toast('你当前已在「' + placeShortLabel(target) + '」');
      return;
    }
    const hadItem = pendingItemAttachment && pendingItemAttachment.operation?.code !== 'move_player';
    const comps = companions !== null
      ? normalizeMoveCompanions(companions, w)
      : normalizeMoveCompanions(selectedMoveCompanions, w);
    selectedMoveCompanions = comps;
    pendingItemAttachment = {
      operation: buildMoveOperation(target, comps, w),
      label: formatMoveAttachLabel(target, comps),
      defaultAction: formatMoveDefaultAction(target, comps),
      items: null
    };
    if (!keepPickerOpen) {
      movePickerOpenInline = false;
      movePickerOpenSheet = false;
    }
    dismissedMoveSuggestDest = '';
    customComposerExpanded = true;
    renderSheetAttachBar();
    renderMoveQuickPickers(w);
    renderMoveChips((w.policy?.locations || []).filter(p => p && p !== w.location));
    renderMoveSuggestionBars();
    renderBracketChips(w, true);
    controls();
    sizing();
    if (!silent) {
      const compSuffix = comps.length ? ('（携' + comps.join('、') + '同行）') : '';
      toast(hadItem
        ? ('已切换为本轮转场 → ' + placeShortLabel(target) + compSuffix + '（转场与道具操作请分两轮使用）')
        : ('已绑定本轮转场 → ' + placeShortLabel(target) + compSuffix + '，可继续自由输入剧情'));
    }
    if (openSheet && !composerSheetOpen) {
      openComposerSheet({ focus: focusInput });
    } else if (focusInput) {
      const inp = activeComposerInput();
      if (inp) {
        inp.focus();
        syncInputHeight(inp);
      }
    }
  }

  function scrollSheetMovePickerIntoView() {
    const sheet = $('composerSheet');
    const picker = $('sheetMovePicker');
    if (!sheet || !picker || sheet.hidden || picker.hidden) return;
    requestAnimationFrame(() => {
      if (sheet.hidden || picker.hidden) return;
      const maxScroll = Math.max(0, (sheet.scrollHeight || 0) - (sheet.clientHeight || 0));
      if (maxScroll <= 0) return;
      const targetTop = Math.max(0, (picker.offsetTop || 0) - 48);
      const nextTop = Math.min(maxScroll, targetTop);
      if (typeof sheet.scrollTo === 'function') {
        const reduceMotion = document.documentElement?.dataset?.stageMotion === 'off'
          || (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
        sheet.scrollTo({ top: nextTop, behavior: reduceMotion ? 'auto' : 'smooth' });
      } else {
        sheet.scrollTop = nextTop;
      }
    });
  }

  function renderMoveQuickPickers(w = snapshot?.world) {
    const configs = [
      { el: $('inlineMovePicker'), open: movePickerOpenInline, isSheet: false },
      { el: $('sheetMovePicker'), open: movePickerOpenSheet, isSheet: true }
    ];
    const places = (w?.policy?.locations || []).filter(p => p && p !== w.location);
    const armedDest = pendingItemAttachment?.operation?.code === 'move_player'
      ? pendingItemAttachment.operation.destination
      : '';
    const castHere = (w?.cast || []).filter(c => c && c !== '徐志北');
    const activeComps = normalizeMoveCompanions(
      armedDest ? (pendingItemAttachment.operation.companions || selectedMoveCompanions) : selectedMoveCompanions,
      w
    );
    selectedMoveCompanions = activeComps;
    const sheetEl = $('composerSheet');
    if (sheetEl) {
      sheetEl.classList.toggle('has-move-picker', Boolean(movePickerOpenSheet && places.length));
    }
    let sheetJustOpened = false;
    for (const cfg of configs) {
      if (!cfg.el) continue;
      if (!cfg.open || !places.length) {
        if (!cfg.el.hidden) cfg.el.hidden = true;
        if (cfg.el.childElementCount > 0) cfg.el.replaceChildren();
        cfg.el.dataset.sig = '';
        continue;
      }
      const wasHidden = cfg.el.hidden;
      const pickerSig = [
        w?.location || '',
        armedDest,
        'cast:' + castHere.join(','),
        'comp:' + activeComps.join(','),
        ...places.map(p => p + ':' + placeOccupants(w, p).join(','))
      ].join('|');
      if (!cfg.el.hidden && cfg.el.dataset.sig === pickerSig) continue;
      cfg.el.dataset.sig = pickerSig;
      cfg.el.hidden = false;
      if (cfg.isSheet && wasHidden) sheetJustOpened = true;
      cfg.el.replaceChildren();
      const head = node('div', 'move-picker-head');
      head.append(
        node('span', 'move-picker-title', '选择本轮前往地点（当前：' + placeShortLabel(w.location) + '）'),
        node('span', 'move-picker-tip', castHere.length ? '可勾选下方在场人物一同同行' : '绑定后可自由写剧情一起发')
      );
      const grid = node('div', 'move-picker-grid');
      for (const place of places) {
        const occ = placeOccupants(w, place);
        const btn = node('button', 'move-quick-btn' + (armedDest === place ? ' is-armed' : ''));
        btn.type = 'button';
        btn.setAttribute('aria-pressed', String(armedDest === place));
        btn.append(node('span', 'move-quick-name', '📍 ' + placeShortLabel(place)));
        btn.append(node('span', 'move-quick-who', occ.length ? occ.join('·') : '当前无人'));
        btn.onclick = () => {
          haptic(10);
          uiCue('tap');
          if (armedDest === place) {
            pendingItemAttachment = null;
            selectedMoveCompanions = [];
            movePickerOpenInline = false;
            movePickerOpenSheet = false;
            renderSheetAttachBar();
            renderMoveQuickPickers(w);
            renderMoveSuggestionBars();
            renderBracketChips(w, true);
            controls();
            toast('已取消转场绑定');
            return;
          }
          attachMoveToComposer(place, { openSheet: false, focusInput: castHere.length === 0, keepPickerOpen: castHere.length > 0 });
        };
        grid.append(btn);
      }
      cfg.el.append(head, grid);
      const compRow = buildMoveCompanionRow(w);
      if (compRow) cfg.el.append(compRow);
    }
    if (composerSheetOpen && $('sheetInput')) syncInputHeight($('sheetInput'));
    if (composerSheetOpen && sheetJustOpened) scrollSheetMovePickerIntoView();
  }

  const MOVE_SUGGEST_VERB_RE = /(?:前往|回到|返回|驱车|开车|打车|坐车|乘车|直奔|赶去|赶往|奔赴|出发|动身|溜去|摸去|潜入|转场|换地图|去|回|过去|找|去见)/;
  const MOVE_SUGGEST_NEG_RE = /(?:不去|不回|别去|别回|先不去|先不回|明天|后天|稍后|等会|待会|改天|要不要|是否前往|还是去|或者去|[？?])/;

  function detectDraftMoveSuggestion(text, w) {
    const raw = String(text || '').trim();
    if (!raw || !w || !w.location) return null;
    if (pendingItemAttachment?.operation?.code === 'move_player') return null;
    if (!MOVE_SUGGEST_VERB_RE.test(raw) || MOVE_SUGGEST_NEG_RE.test(raw)) return null;
    const locations = Array.isArray(w.policy?.locations) ? w.policy.locations : [];
    const curLoc = w.location;
    const aliasMap = Object.assign({}, w.policy?.location_aliases || {});
    for (const loc of locations) aliasMap[loc] = loc;
    const extraAliases = {
      '顶层公寓': '市中心顶层公寓',
      '嫂子家': '市中心顶层公寓',
      '大嫂家': '市中心顶层公寓',
      '婉青家': '市中心顶层公寓',
      '找嫂子': '市中心顶层公寓',
      '找大嫂': '市中心顶层公寓',
      '找婉青': '市中心顶层公寓',
      '老宅': '徐家主宅',
      '徐家主宅': '徐家主宅',
      '找妈': '徐家主宅',
      '找妈妈': '徐家主宅',
      '找母亲': '徐家主宅',
      '画室': '工作室',
      '念薇画室': '工作室',
      '集团': '公司',
      '集团大楼': '公司',
      '学校': '大学'
    };
    for (const [k, v] of Object.entries(extraAliases)) {
      if (!aliasMap[k] && locations.includes(v)) aliasMap[k] = v;
    }
    // 忽略纯心理描写括号，但若全文只在括号外提及则优先匹配括号外
    const stripped = raw.replace(/[（(]\s*(?:心底|暗忖|内心|暗想|心里|心中|默念|腹诽|心想|OS|os)[^）)\r\n]*[）)]/g, ' ').trim();
    const scanText = stripped || raw;
    if (!MOVE_SUGGEST_VERB_RE.test(scanText) || MOVE_SUGGEST_NEG_RE.test(scanText)) return null;
    const keys = Object.keys(aliasMap).filter(k => k && k.length >= 2).sort((a, b) => b.length - a.length);
    const hits = new Set();
    for (const k of keys) {
      const dest = aliasMap[k];
      if (!dest || dest === curLoc || !locations.includes(dest)) continue;
      if (scanText.includes(k)) hits.add(dest);
    }
    if (hits.size !== 1) return null;
    const dest = [...hits][0];
    if (dismissedMoveSuggestDest && dismissedMoveSuggestDest === dest) return null;
    // Detect optional companion cue against current in-scene cast
    const companions = [];
    const castHere = (w.cast || []).filter(c => c && c !== '徐志北');
    if (castHere.length && MOVE_COMPANION_CUE_RE.test(scanText)) {
      const mCue = scanText.match(MOVE_COMPANION_CUE_RE);
      const cueSlice = mCue ? mCue[0] : scanText;
      for (const who of castHere) {
        const als = MOVE_COMPANION_ALIASES[who] || [who];
        if (als.some(a => cueSlice.includes(a))) companions.push(who);
      }
      if (!companions.length && castHere.length === 1 && /她|对方|你/.test(cueSlice)) {
        companions.push(castHere[0]);
      }
    }
    return { dest, companions };
  }

  function renderMoveSuggestionBars() {
    const w = snapshot?.world;
    const draft = composerSheetOpen ? ($('sheetInput')?.value || '') : ($('input')?.value || cache.draft || '');
    if (!String(draft || '').trim()) dismissedMoveSuggestDest = '';
    const sug = detectDraftMoveSuggestion(draft, w);
    const dest = sug?.dest || '';
    const comps = Array.isArray(sug?.companions) ? sug.companions : [];
    const bars = [$('inlineMoveSuggest'), $('sheetMoveSuggest')];
    const hasOtherOp = Boolean(pendingItemAttachment && pendingItemAttachment.operation?.code !== 'move_player');
    const suggestSig = dest ? (dest + '|' + comps.join(',') + '|' + (hasOtherOp ? '1' : '0')) : '';
    for (const bar of bars) {
      if (!bar) continue;
      if (!dest) {
        if (!bar.hidden) bar.hidden = true;
        if (bar.childElementCount > 0) bar.replaceChildren();
        bar.dataset.sig = '';
        continue;
      }
      if (!bar.hidden && bar.dataset.sig === suggestSig) continue;
      bar.dataset.sig = suggestSig;
      bar.hidden = false;
      bar.replaceChildren();
      const label = node('span', 'move-suggest-label',
        hasOtherOp ? '写到换地图？点此切换坐标：' : (comps.length ? '检测到携同换地图意图，点此同步坐标：' : '检测到换地图意图，点此同步坐标：'));
      const btnText = '📍 绑定前往 · ' + placeShortLabel(dest) + (comps.length ? ('（同行：' + comps.join('、') + '）') : '');
      const bindBtn = node('button', 'move-suggest-btn', btnText);
      bindBtn.type = 'button';
      bindBtn.onclick = () => {
        haptic(10);
        uiCue('tap');
        attachMoveToComposer(dest, { openSheet: false, focusInput: true, companions: comps });
      };
      const dismissBtn = node('button', 'move-suggest-close', '×');
      dismissBtn.type = 'button';
      dismissBtn.setAttribute('aria-label', '忽略此转场提示');
      dismissBtn.onclick = () => {
        dismissedMoveSuggestDest = dest;
        renderMoveSuggestionBars();
      };
      bar.append(label, bindBtn, dismissBtn);
    }
    if (composerSheetOpen && $('sheetInput')) syncInputHeight($('sheetInput'));
  }

  function isMobileViewport() {
    if (typeof window.matchMedia === 'function') {
      return window.matchMedia('(max-width: 859px)').matches;
    }
    return (window.innerWidth || 1024) < 860;
  }

  function activeComposerInput() {
    if (composerSheetOpen && $('sheetInput')) return $('sheetInput');
    return $('input');
  }

  function getSheetInputCap(el) {
    const sheet = $('composerSheet');
    const wrap = el?.parentElement;
    const pickerOpen = Boolean(movePickerOpenSheet && $('sheetMovePicker') && !$('sheetMovePicker').hidden);
    if (sheet && !sheet.hidden && typeof window.getComputedStyle === 'function') {
      const cs = window.getComputedStyle(sheet);
      const vvh = Math.round(window.visualViewport?.height || window.innerHeight || 0);
      const parsedMax = parseFloat(cs.maxHeight);
      const fallbackCap = pickerOpen ? 640 : 380;
      const maxSheetH = (Number.isFinite(parsedMax) && parsedMax > 0)
        ? parsedMax
        : (vvh > 0 ? Math.min(fallbackCap, Math.max(180, vvh - 18)) : fallbackCap);
      const padY = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
      const gap = parseFloat(cs.rowGap || cs.gap) || 7;
      let fixedH = 0;
      let visCount = 0;
      for (const child of Array.from(sheet.children || [])) {
        if (child.hidden) continue;
        visCount += 1;
        if (child === wrap) continue;
        fixedH += child.offsetHeight || 0;
      }
      const wrapCs = wrap ? window.getComputedStyle(wrap) : null;
      const wrapExtra = wrapCs
        ? (parseFloat(wrapCs.paddingTop) || 0) + (parseFloat(wrapCs.paddingBottom) || 0)
          + (parseFloat(wrapCs.borderTopWidth) || 0) + (parseFloat(wrapCs.borderBottomWidth) || 0)
        : 14;
      const avail = Math.floor(maxSheetH - padY - Math.max(0, visCount - 1) * gap - fixedH - wrapExtra);
      if (pickerOpen) {
        return Math.max(56, Math.min(120, Number.isFinite(avail) ? avail : 84));
      }
      if (Number.isFinite(avail)) {
        return Math.max(56, Math.min(240, avail));
      }
    }
    return pickerOpen ? 84 : 210;
  }

  function syncInputHeight(el = $('input')) {
    if (!el || !el.style) return;
    el.style.height = 'auto';
    const isSheet = el === $('sheetInput');
    const cap = isSheet ? getSheetInputCap(el) : 180;
    const h = el.scrollHeight || (isSheet ? 92 : 36);
    const floor = isSheet ? Math.min(92, cap) : 36;
    el.style.height = Math.max(floor, Math.min(h, cap)) + 'px';
  }

  function cleanOptionDisplayText(rawText) {
    return String(rawText || '')
      .replace(/^\s*[（(]\s*\d+\s*体力\s*[）)]\s*/, '')
      .replace(/\s*[（(]\s*\d+\s*体力\s*[）)]\s*$/, '')
      .trim() || String(rawText || '');
  }

  function cloneSimpleObj(obj) {
    if (!obj || typeof obj !== 'object') return obj ?? null;
    try { return JSON.parse(JSON.stringify(obj)); } catch { return { ...obj }; }
  }

  function sameOptionOperation(optOp, attached) {
    if (!optOp) return !attached;
    if (!attached || (Array.isArray(attached.items) && attached.items.length)) return false;
    const curOp = attached.operation;
    if (!curOp || curOp.code !== optOp.code) return false;
    if (optOp.code === 'move_player') {
      if (String(curOp.destination || '') !== String(optOp.destination || '')) return false;
      const a = Array.isArray(optOp.companions) ? [...optOp.companions].sort().join(',') : '';
      const b = Array.isArray(curOp.companions) ? [...curOp.companions].sort().join(',') : '';
      return a === b;
    }
    try { return JSON.stringify(curOp) === JSON.stringify(optOp); } catch { return false; }
  }

  function getActiveOptionBase() {
    const turnId = current()?.id || '';
    if (!customOptionBase || !turnId || customOptionBase.segmentId !== turnId) {
      return null;
    }
    return customOptionBase;
  }

  function resolveComposerSubmissionMeta(rawText, attached = pendingItemAttachment, w = snapshot?.world) {
    const trimmed = String(rawText || '').trim();
    const base = getActiveOptionBase();
    const matchesBaseText = Boolean(
      base && trimmed && (trimmed === base.displayText.trim() || trimmed === String(base.originalText || '').trim())
    );
    const isUnmodified = Boolean(matchesBaseText && sameOptionOperation(base.operation, attached));
    if (isUnmodified) {
      return {
        base,
        isUnmodified: true,
        optionId: base.id,
        submitText: base.originalText,
        submitOp: base.operation ? cloneSimpleObj(base.operation) : null,
        isPause: !base.operation && PURE_PAUSE_RE.test(base.originalText),
        cost: !base.operation && PURE_PAUSE_RE.test(base.originalText) ? 0 : optionCost(base.id, w),
        isPureRec: false
      };
    }
    const submitText = trimmed || (attached?.defaultAction || '');
    const isPause = !attached && PURE_PAUSE_RE.test(submitText);
    const isPureRec = !attached && PURE_RECOVERY_RE.test(submitText);
    return {
      base,
      isUnmodified: false,
      optionId: 'CUSTOM',
      submitText,
      submitOp: attached?.operation ? cloneSimpleObj(attached.operation) : null,
      isPause,
      cost: isPureRec || isPause ? 0 : customReserveCost(w),
      isPureRec
    };
  }

  function applyOptionBaseOperation(optOp) {
    if (optOp && optOp.code === 'move_player' && optOp.destination) {
      const dest = String(optOp.destination).trim();
      const w = snapshot?.world;
      if (dest && (!w || dest !== w.location)) {
        const comps = normalizeMoveCompanions(optOp.companions, w);
        selectedMoveCompanions = comps;
        pendingItemAttachment = {
          operation: buildMoveOperation(dest, comps, w),
          label: formatMoveAttachLabel(dest, comps),
          defaultAction: formatMoveDefaultAction(dest, comps),
          items: null,
          fromOptionEdit: true
        };
        return;
      }
    }
    if (pendingItemAttachment?.fromOptionEdit) {
      pendingItemAttachment = null;
      selectedMoveCompanions = [];
    }
  }

  function clearCustomOptionBase({ clearStash = true } = {}) {
    customOptionBase = null;
    if (clearStash) stashedDraftBeforeOptionLoad = null;
    lastOptionEditBarSig = '';
    renderOptionEditBars(true);
  }

  function restoreStashedFreeDraft() {
    if (!stashedDraftBeforeOptionLoad) return;
    const saved = stashedDraftBeforeOptionLoad;
    stashedDraftBeforeOptionLoad = null;
    customOptionBase = null;
    pendingItemAttachment = saved.attached ? cloneSimpleObj(saved.attached) : null;
    syncDraftInputs(saved.text || '');
    save();
    renderSheetAttachBar();
    renderMoveQuickPickers(snapshot?.world);
    renderBracketChips(snapshot?.world, true);
    renderOptionEditBars(true);
    controls();
    sizing();
    const inp = activeComposerInput();
    if (inp) {
      inp.focus();
      const len = (inp.value || '').length;
      if (typeof inp.setSelectionRange === 'function') inp.setSelectionRange(len, len);
      syncInputHeight(inp);
    }
    haptic(8);
    uiCue('undo');
    toast('已恢复原草稿');
  }

  function loadOptionForCustomEdit(opt, { openSheet = isMobileViewport(), focus = true } = {}) {
    composerBranchMode = 'action';
    if (!opt || !opt.id) return;
    const turn = current();
    if (!turn?.id) return;
    disarmChoice();
    const displayText = cleanOptionDisplayText(opt.text);
    const curText = $('input')?.value ?? cache.draft ?? '';
    if (!getActiveOptionBase() && curText.trim() && curText.trim() !== displayText) {
      stashedDraftBeforeOptionLoad = {
        text: curText,
        attached: pendingItemAttachment ? cloneSimpleObj(pendingItemAttachment) : null
      };
    }
    customOptionBase = {
      segmentId: turn.id,
      id: opt.id,
      originalText: String(opt.text || ''),
      displayText,
      operation: opt.operation ? cloneSimpleObj(opt.operation) : null
    };
    applyOptionBaseOperation(customOptionBase.operation);
    movePickerOpenInline = false;
    movePickerOpenSheet = false;
    dismissedMoveSuggestDest = '';
    if (!openSheet) customComposerExpanded = true;
    syncDraftInputs(displayText);
    save();
    renderSheetAttachBar();
    renderMoveQuickPickers(snapshot?.world);
    renderBracketChips(snapshot?.world, true);
    renderOptionEditBars(true);
    controls();
    sizing();
    haptic(10);
    uiCue('tap');
    toast('已载入选项 ' + opt.id + '，可自由增删内容');
    if (openSheet && !composerSheetOpen) {
      openComposerSheet({ focus });
    } else if (focus) {
      const inp = activeComposerInput();
      if (inp) {
        requestAnimationFrame(() => {
          inp.focus();
          const len = (inp.value || '').length;
          if (typeof inp.setSelectionRange === 'function') inp.setSelectionRange(len, len);
          syncInputHeight(inp);
        });
      }
    }
  }

  function renderOptionEditBars(force = false) {
    const inlineBar = $('inlineOptionEditBar');
    const sheetBar = $('sheetOptionEditBar');
    if (!inlineBar && !sheetBar) return;
    const turn = current();
    const opts = Array.isArray(turn?.decision?.options) ? turn.decision.options : [];
    const base = getActiveOptionBase();
    const draft = $('input')?.value ?? cache.draft ?? '';
    const meta = resolveComposerSubmissionMeta(draft, pendingItemAttachment);
    const pg = progression();
    const insufficient = Boolean(pg && !meta.isPureRec && !afford(meta.cost));
    const sig = [
      turn?.id || '',
      opts.map(o => o.id).join(','),
      base?.id || '',
      meta.isUnmodified ? '1' : '0',
      stashedDraftBeforeOptionLoad ? '1' : '0',
      draft.trim() ? '1' : '0',
      insufficient ? ('low:' + meta.cost) : 'ok'
    ].join('|');
    if (!force && sig === lastOptionEditBarSig) return;
    lastOptionEditBarSig = sig;

    const handleResetBase = () => {
      if (!base) return;
      haptic(8);
      uiCue('undo');
      applyOptionBaseOperation(base.operation);
      syncDraftInputs(base.displayText);
      save();
      renderSheetAttachBar();
      renderMoveQuickPickers(snapshot?.world);
      renderBracketChips(snapshot?.world, true);
      renderOptionEditBars(true);
      controls();
      sizing();
      const inp = activeComposerInput();
      if (inp) {
        inp.focus();
        const len = (inp.value || '').length;
        if (typeof inp.setSelectionRange === 'function') inp.setSelectionRange(len, len);
        syncInputHeight(inp);
      }
    };

    const handleClearAll = () => {
      haptic(8);
      uiCue('tap');
      customOptionBase = null;
      stashedDraftBeforeOptionLoad = null;
      if (pendingItemAttachment?.fromOptionEdit) pendingItemAttachment = null;
      syncDraftInputs('');
      save();
      renderSheetAttachBar();
      renderMoveQuickPickers(snapshot?.world);
      renderBracketChips(snapshot?.world, true);
      renderOptionEditBars(true);
      controls();
      sizing();
      const inp = activeComposerInput();
      if (inp) {
        inp.focus();
        syncInputHeight(inp);
      }
    };

    if (inlineBar) {
      if (!base && !stashedDraftBeforeOptionLoad) {
        inlineBar.hidden = true;
        inlineBar.replaceChildren();
      } else {
        inlineBar.hidden = false;
        inlineBar.replaceChildren();
        const left = node('div', 'option-edit-bar-left');
        if (base) {
          const badge = node('span', 'option-edit-badge is-opt-' + String(base.id || '').toLowerCase(), '✎ 基于选项 ' + base.id + ' 改写');
          const hintText = insufficient
            ? ('需预扣 ' + meta.cost + ' 体力（当前体力不足）')
            : (meta.isUnmodified ? ('原样 · 按 ' + base.id + ' 档提交') : '已增删 · 按自由行动结算');
          const hint = node('span', 'option-edit-hint' + (insufficient ? ' is-warn' : ''), hintText);
          left.append(badge, hint);
        } else if (stashedDraftBeforeOptionLoad) {
          left.append(node('span', 'option-edit-hint', '原草稿已暂存'));
        }
        const actions = node('div', 'option-edit-bar-actions');
        if (base && !meta.isUnmodified) {
          const resetBtn = node('button', 'option-edit-mini-btn', '还原原文');
          resetBtn.type = 'button';
          resetBtn.onclick = handleResetBase;
          actions.append(resetBtn);
        }
        if (stashedDraftBeforeOptionLoad) {
          const undoBtn = node('button', 'option-edit-mini-btn', '恢复旧草稿');
          undoBtn.type = 'button';
          undoBtn.onclick = restoreStashedFreeDraft;
          actions.append(undoBtn);
        }
        const closeBtn = node('button', 'option-edit-mini-btn is-close', '×');
        closeBtn.type = 'button';
        closeBtn.title = meta.isUnmodified ? '取消改写并清空' : '退出改写标记（保留当前文本）';
        closeBtn.setAttribute('aria-label', closeBtn.title);
        closeBtn.onclick = () => {
          if (meta.isUnmodified) {
            handleClearAll();
            return;
          }
          haptic(6);
          uiCue('tap');
          clearCustomOptionBase();
          controls();
          sizing();
        };
        actions.append(closeBtn);
        inlineBar.append(left, actions);
      }
    }

    if (sheetBar) {
      if (!opts.length && !base && !stashedDraftBeforeOptionLoad) {
        sheetBar.hidden = true;
        sheetBar.replaceChildren();
      } else {
        sheetBar.hidden = false;
        sheetBar.replaceChildren();
        const left = node('div', 'option-edit-bar-left');
        if (opts.length) {
          left.append(node('span', 'option-edit-prefix', '改写选项'));
          const pills = node('div', 'option-edit-pills');
          for (const opt of opts) {
            const active = Boolean(base && base.id === opt.id);
            const pill = node('button', 'option-edit-pill is-opt-' + String(opt.id || '').toLowerCase() + (active ? ' is-active' : ''), opt.id);
            pill.type = 'button';
            pill.setAttribute('aria-pressed', String(active));
            const preview = cleanOptionDisplayText(opt.text);
            pill.title = '载入选项 ' + opt.id + '：' + (preview.length > 48 ? preview.slice(0, 48) + '…' : preview);
            pill.onclick = () => loadOptionForCustomEdit(opt, { openSheet: false, focus: true });
            pills.append(pill);
          }
          left.append(pills);
        }
        if (base) {
          const statusText = insufficient
            ? ('需 ' + meta.cost + ' 体力')
            : (meta.isUnmodified ? (base.id + '档原样') : '已增删');
          left.append(node('span', 'option-edit-hint' + (insufficient ? ' is-warn' : ''), statusText));
        }
        const actions = node('div', 'option-edit-bar-actions');
        if (base && !meta.isUnmodified) {
          const resetBtn = node('button', 'option-edit-mini-btn', '还原');
          resetBtn.type = 'button';
          resetBtn.onclick = handleResetBase;
          actions.append(resetBtn);
        }
        if (stashedDraftBeforeOptionLoad) {
          const undoBtn = node('button', 'option-edit-mini-btn', '旧草稿');
          undoBtn.type = 'button';
          undoBtn.onclick = restoreStashedFreeDraft;
          actions.append(undoBtn);
        }
        if (draft.trim()) {
          const clearBtn = node('button', 'option-edit-mini-btn', '清空');
          clearBtn.type = 'button';
          clearBtn.onclick = handleClearAll;
          actions.append(clearBtn);
        }
        sheetBar.append(left, actions);
      }
    }
  }

  function syncDraftInputs(val, sourceEl = null) {
    const text = String(val ?? '');
    if ($('input') && sourceEl !== $('input')) $('input').value = text;
    if ($('sheetInput') && sourceEl !== $('sheetInput')) $('sheetInput').value = text;
    if ($('sheetCharCount')) $('sheetCharCount').textContent = text.length + ' / 2000';
    cache.draft = text;
    renderMoveSuggestionBars();
    renderOptionEditBars();
  }

  function getLatestContextLine() {
    const turn = current();
    const msgs = turn?.messages || [];
    for (let i = msgs.length - 1; i >= 0; i--) {
      const m = msgs[i];
      if (!m || !m.text) continue;
      const prefix = m.speaker ? (m.speaker + '：') : '旁白：';
      const clean = String(m.text)
        .replace(/\[[^\]]{1,180}\]/g, '')
        .replace(/[｛{]([^｜|}\r\n]+)[｜|][^｝}\r\n]+[｝}]/g, '$1')
        .trim();
      if (clean) return prefix + clean;
    }
    return '';
  }

  function renderSheetContextPeek() {
    const peek = $('sheetContextPeek');
    if (!peek) return;
    const line = getLatestContextLine();
    if (!line) {
      peek.hidden = true;
      peek.textContent = '';
      return;
    }
    peek.hidden = false;
    peek.textContent = line;
    peek.classList.remove('is-expanded');
  }

  function renderSheetAttachBar() {
    const bars = [$('sheetAttachBar'), $('inlineAttachBar')].filter(Boolean);
    if (!bars.length) return;
    if (!pendingItemAttachment) {
      for (const bar of bars) {
        bar.hidden = true;
        bar.replaceChildren();
      }
      renderMoveSuggestionBars();
      return;
    }
    const list = (Array.isArray(pendingItemAttachment.items) && pendingItemAttachment.items.length)
      ? pendingItemAttachment.items
      : [pendingItemAttachment];
    for (const bar of bars) {
      bar.hidden = false;
      bar.replaceChildren();
      list.forEach((ent, idx) => {
        const isMove = ent?.operation?.code === 'move_player';
        const pill = node('span', 'sheet-attach-pill' + (isMove ? ' is-move' : ''));
        pill.append(node('span', '', ent.label || (isMove ? '📍 本轮转场' : '已挂载道具')));
        const rm = node('button', '', '×');
        rm.type = 'button';
        rm.setAttribute('aria-label', isMove ? '取消转场绑定' : '取消挂载道具');
        rm.onclick = () => {
          if (Array.isArray(pendingItemAttachment?.items) && pendingItemAttachment.items.length) {
            removeAttachedItemAt(idx);
          } else {
            pendingItemAttachment = null;
            renderSheetAttachBar();
            renderMoveQuickPickers(snapshot?.world);
            renderBracketChips(snapshot?.world, true);
            controls();
            sizing();
          }
        };
        pill.append(rm);
        bar.append(pill);
      });
    }
    renderMoveSuggestionBars();
  }

  function openComposerSheet(opts = {}) {
    const sheet = $('composerSheet');
    const bd = $('composerSheetBackdrop');
    if (!sheet || !bd) return;
    composerSheetOpen = true;
    movePickerOpenInline = false;
    renderMoveQuickPickers(snapshot?.world);
    uiCue('sheet_open');
    syncDraftInputs($('input')?.value ?? cache.draft ?? '');
    renderSheetContextPeek();
    renderOptionEditBars(true);
    renderSheetAttachBar();
    renderBracketChips(snapshot?.world, true);
    renderMoveSuggestionBars();
    bd.hidden = false;
    sheet.hidden = false;
    document.body.classList.add('sheet-composer-open');
    controls();
    const target = $('sheetInput');
    if (target) {
      if (opts.insertBracket !== undefined) {
        insertInputBracket(opts.insertBracket, target);
      } else if (opts.focus !== false) {
        requestAnimationFrame(() => {
          target.focus();
          const len = (target.value || '').length;
          if (typeof target.setSelectionRange === 'function') target.setSelectionRange(len, len);
          syncInputHeight(target);
        });
      } else {
        syncInputHeight(target);
      }
    }
  }

  function closeComposerSheet() {
    if (!composerSheetOpen) return;
    composerSheetOpen = false;
    movePickerOpenSheet = false;
    renderMoveQuickPickers(snapshot?.world);
    uiCue('sheet_close');
    if ($('composerSheet')) $('composerSheet').hidden = true;
    if ($('composerSheetBackdrop')) $('composerSheetBackdrop').hidden = true;
    document.body.classList.remove('sheet-composer-open');
    $('sheetInput')?.blur?.();
    syncInputHeight($('input'));
    controls();
    sizing();
  }

  function insertInputBracket(prefix = '', targetOverride = null) {
    const inp = targetOverride || activeComposerInput();
    if (!inp) return;
    haptic(6);
    uiCue('tap');
    const val = inp.value || '';
    const start = inp.selectionStart ?? val.length;
    const end = inp.selectionEnd ?? start;
    const selected = val.slice(start, end);
    const snippet = '（' + prefix + selected + '）';
    const nextVal = val.slice(0, start) + snippet + val.slice(end);
    syncDraftInputs(nextVal);
    save();
    inp.focus();
    const caret = start + 1 + prefix.length + selected.length;
    if (typeof inp.setSelectionRange === 'function') inp.setSelectionRange(caret, caret);
    syncInputHeight(inp);
    controls();
    sizing();
  }

  function heldSensualItems(w) {
    const items = Array.isArray(w?.items) ? w.items : [];
    return items.filter(it => {
      if (!it || it.fields?.['当前状态'] !== '仓库中') return false;
      const cat = String(it.category || it.fields?.['分类'] || '').toLowerCase();
      if (cat === 'sensual') return true;
      const blob = `${it.name || ''} ${it.fields?.['系统效果'] || ''} ${it.fields?.['说明'] || ''}`;
      return SENSUAL_ITEM_RE.test(blob);
    }).slice(0, 4);
  }

  function insertChipSnippet(snippet, isSheetBar, fromRoster = false) {
    const input = activeComposerInput();
    if (!input || input.disabled || !snippet) return toast('请在本段读完、可编辑时再添加');
    const cur = input.value || '';
    const removeLast = !fromRoster && cur.endsWith(snippet);
    if (!removeLast && cur.includes(snippet)) return toast('这条提议已在草稿里');
    const nextVal = removeLast ? cur.slice(0, -snippet.length).trimEnd() : cur ? (cur.trimEnd() + (cur.trimEnd().endsWith('）') ? '' : ' ') + snippet) : snippet;
    if (nextVal.length > 2000) return toast('加入后超过 2000 字，请缩短草稿');
    haptic(8);
    if (fromRoster && $('worldDialog')?.open) $('worldDialog').close();
    syncDraftInputs(nextVal);
    save();
    if (fromRoster) toast('已加入草稿，可修改或删掉，尚未提交');
    if (!isSheetBar && isMobileViewport() && !composerSheetOpen) {
      openComposerSheet({ focus: true });
    } else {
      const inp = isSheetBar ? $('sheetInput') : activeComposerInput();
      if (inp) {
        inp.focus();
        syncInputHeight(inp);
      }
      controls();
      sizing();
    }
  }

  function collectSkillActionChips(w, castHere = []) {
    if (!w || typeof w !== 'object') return [];
    const out = [];
    const presentHeroines = castHere.filter(n => PEOPLE.includes(n) && w.relation_options?.[n]?.available);
    const priv = String(w.intimate?.privacy || '');

    for (const sk of w.growth?.choices || []) {
      if (!sk.snippet || presentHeroines.length !== 1) continue;
      if (sk.id === 'hold' && (priv !== 'locked_private' || !w.intimate?.scene_active)) continue;
      out.push({id:'spec:'+sk.id,cls:'is-skill',label:sk.name,title:sk.snippet,snippet:'（'+sk.snippet+'）'});
    }
    for (const who of presentHeroines) {
      const plan = w.relation_options[who];
      for (const opt of plan.options || []) {
        out.push({ id: `relation:${who}:${opt.id}`, cls: opt.id.startsWith('lv4') ? 'is-skill is-dom' : 'is-skill',
          label: `${who} · ${opt.label}`, title: plan.hint, snippet: opt.snippet });
      }
      if (plan.can_suggest && !plan.ready && getLiveCharStats(who)?.passiveLv >= 3) {
        out.push({ id: `sk:lv3:${who}`, cls: 'is-skill is-intimate', label: `${who.slice(-2)} · 商量轻重`,
          title: '请她指出需要调整的地方', snippet: `（问${who}想让我怎样调整力度，等她示意）` });
      }
    }
    for (const hName of presentHeroines) {
      if (!w.relation_options[hName].can_suggest) continue;
      const cues = heroineUnlockedBodyCues(w, hName);
      const readyCue = cues.find(c => !c.cooldown);
      if (readyCue) {
        out.push({
          id: 'cue:' + hName + ':' + readyCue.id,
          cls: 'is-skill is-intimate',
          label: `${hName} · ${readyCue.name}`,
          title: `${hName}已铭刻身体记忆锚点：${readyCue.cue_hint}`,
          snippet: `（向${hName}询问是否愿意再试${readyCue.name}，等她答复）`
        });
      }
    }
    return out;
  }

  function populateQuickChipsInto(bar, heldIds, catalog, sensualItems, isSheetBar, keepsakes = [], castHere = [], skillChips = [], curLoc = '', otherPlacesCount = 0) {
    if (!bar) return;
    const sIds = (sensualItems || []).map(x => x.id + ':' + x.name).join(',');
    const kIds = (keepsakes || []).slice(0, 2).map(k => (k.id || '') + ':' + (k.name || '') + ':' + (castHere.includes(k.owner) ? '1' : '0')).join(',');
    const skIds = JSON.stringify([skillChips, customReserveCost()]);
    const armedMoveDest = pendingItemAttachment?.operation?.code === 'move_player'
      ? String(pendingItemAttachment.operation.destination || '')
      : '';
    const armedMoveComps = pendingItemAttachment?.operation?.code === 'move_player'
      ? (pendingItemAttachment.operation.companions || [])
      : [];
    const pickerOpen = isSheetBar ? movePickerOpenSheet : movePickerOpenInline;
    const sig = heldIds.join(',') + '|' + sIds + '|' + kIds + '|' + skIds
      + '|loc:' + curLoc + '|mv:' + armedMoveDest + ':' + armedMoveComps.join(',') + '|open:' + (pickerOpen ? '1' : '0') + '|cnt:' + otherPlacesCount
      + (isSheetBar ? ':s' : ':b');
    if (bar.dataset.sig === sig && bar.childElementCount > 0) return;
    bar.dataset.sig = sig;
    bar.replaceChildren();

    if (otherPlacesCount > 0) {
      const compTag = armedMoveComps.length ? ('·携' + armedMoveComps.length + '人') : '';
      const moveLabel = armedMoveDest
        ? ('📍 本轮→' + placeShortLabel(armedMoveDest) + compTag + (pickerOpen ? ' ▴' : ' ▾'))
        : ('📍 换地点' + (curLoc ? ('·' + placeShortLabel(curLoc)) : '') + (pickerOpen ? ' ▴' : ' ▾'));
      const moveChip = node('button', 'bracket-chip is-move' + (armedMoveDest ? ' is-armed' : '') + (pickerOpen ? ' is-open' : ''), moveLabel);
      moveChip.type = 'button';
      moveChip.title = '换地图前先点此绑定目标地点，可继续自由输入剧情一起发送';
      moveChip.setAttribute('aria-expanded', String(pickerOpen));
      moveChip.onclick = () => {
        haptic(8);
        uiCue('tap');
        if (isSheetBar) {
          movePickerOpenSheet = !movePickerOpenSheet;
        } else {
          movePickerOpenInline = !movePickerOpenInline;
          if (movePickerOpenInline) customComposerExpanded = true;
        }
        renderMoveQuickPickers(snapshot?.world);
        renderBracketChips(snapshot?.world, true);
        controls();
        sizing();
      };
      bar.append(moveChip);
    }

    const actChip = node('button', 'bracket-chip is-primary', '＋（）括号动作');
    actChip.type = 'button';
    actChip.onclick = () => {
      if (!isSheetBar && isMobileViewport() && !composerSheetOpen) {
        openComposerSheet({ focus: true, insertBracket: '' });
      } else {
        insertInputBracket('', isSheetBar ? $('sheetInput') : null);
      }
    };

    const thChip = node('button', 'bracket-chip', '＋（）内心想法');
    thChip.type = 'button';
    thChip.onclick = () => {
      if (!isSheetBar && isMobileViewport() && !composerSheetOpen) {
        openComposerSheet({ focus: true, insertBracket: '心底暗忖：' });
      } else {
        insertInputBracket('心底暗忖：', isSheetBar ? $('sheetInput') : null);
      }
    };

    bar.append(actChip, thChip);

    for (const sk of (skillChips || [])) {
      const chip = node('button', 'bracket-chip ' + (sk.cls || 'is-skill'), sk.label);
      chip.type = 'button';
      chip.dataset.skill = sk.id;
      const stopNow = PURE_PAUSE_RE.test(sk.snippet);
      chip.append(node('small','chip-fee',stopNow ? '立即暂停 · 免费' : '草稿 · 自定义预扣 ' + customReserveCost()));
      chip.title = (sk.title || '') + ' · 可编辑，再点一次撤回末尾草稿';
      if (PURE_PAUSE_RE.test(sk.snippet)) {
        chip.title = '立即停下，保留输入框里的草稿';
        chip.onclick = () => { if (!blocked()) void enqueue(sk.snippet, null, 'CUSTOM'); };
      } else {
        chip.onclick = () => {
          const w = snapshot?.world;
          if (!collectSkillActionChips(w, w?.cast || []).some(x => x.id === sk.id && x.snippet === sk.snippet)) return toast('对象或条件已改变');
          insertChipSnippet(sk.snippet, isSheetBar);
        };
      }
      bar.append(chip);
    }

    for (const item of (sensualItems || [])) {
      const chip = node('button', 'bracket-chip is-sensual', '✦ 道具：' + item.name);
      chip.type = 'button';
      chip.onclick = () => insertChipSnippet('（取用随身「' + item.name + '」）', isSheetBar);
      bar.append(chip);
    }

    for (const ks of (keepsakes || []).slice(0, 2)) {
      if (!ks || !ks.id || !ks.name) continue;
      const ownerHere = castHere.includes(ks.owner);
      const actType = ownerHere ? 'confront' : 'sniff_play';
      const chip = node('button', 'bracket-chip is-keepsake', '🎀 私藏：' + ks.owner + '·' + ks.name);
      chip.type = 'button';
      chip.onclick = () => {
        haptic(8);
        attachOperationToComposer({
          operation: { code: 'keepsake_action', keepsake_id: ks.id, action_type: actType },
          label: (ownerHere ? '👀 当面出示「' : '🫧 私下嗅闻「') + ks.owner + '的' + ks.name + '」',
          defaultAction: ownerHere
            ? ('（指尖勾出暗中藏着的那件「' + ks.name + '」，在' + ks.owner + '眼前轻轻一晃）')
            : ('（避开视线取出暗中收存的「' + ks.owner + '的' + ks.name + '」，指腹摩挲着布料凑近轻嗅）')
        });
      };
      bar.append(chip);
    }

    for (const iid of heldIds) {
      const item = catalog.find(x => x.id === iid);
      const label = item?.name || iid;
      for (const target of castHere.filter(name => item?.effects?.[name])) {
        const chip = node('button', 'bracket-chip is-intel', `◆ ${target} · ${label}`);
        chip.type = 'button';
        chip.onclick = () => insertChipSnippet(`（打算向${target}出示「${label}」，听听对方的解释）`, isSheetBar);
        bar.append(chip);
      }
    }
  }

  function renderBracketChips(w, forceSheet = false) {
    const heldIds = w?.intel?.held || [];
    const catalog = w?.intel?.catalog || [];
    const sensual = heldSensualItems(w);
    const keepsakes = Array.isArray(w?.intimate?.keepsakes) ? w.intimate.keepsakes.filter(k => k && !k.sealed) : [];
    const roomExplicit = Boolean(w?.intimate?.room_confirmed || (Array.isArray(w?.intimate?.present_actors) && w.intimate.present_actors.length));
    const castPool = roomExplicit ? (w?.intimate?.present_actors || []) : (w?.cast || []);
    const castHere = (w?.cast || []).filter(name => castPool.includes(name) && w.relation_options?.[name]?.available !== false);
    const skillChips = collectSkillActionChips(w, castHere);
    const curLoc = w?.location || '';
    const otherPlacesCount = (w?.policy?.locations || []).filter(p => p && p !== curLoc).length;
    populateQuickChipsInto($('bracketChips'), heldIds, catalog, sensual, false, keepsakes, castHere, skillChips, curLoc, otherPlacesCount);
    if (forceSheet || composerSheetOpen || $('sheetQuickChips')) {
      populateQuickChipsInto($('sheetQuickChips'), heldIds, catalog, sensual, true, keepsakes, castHere, skillChips, curLoc, otherPlacesCount);
    }
  }

  function ensurePlateObserver() {
    if (plateObserver || typeof IntersectionObserver === 'undefined') return plateObserver;
    const stream = $('stream');
    if (!stream) return null;
    try {
      plateObserver = new IntersectionObserver(entries => {
        for (const ent of entries) {
          if (ent.isIntersecting) visiblePlates.add(ent.target);
          else visiblePlates.delete(ent.target);
        }
      }, { root: stream, rootMargin: '60px 0px' });
    } catch (_) {
      plateObserver = null;
    }
    return plateObserver;
  }

  function observePlateElement(el) {
    if (!el || typeof el.querySelector !== 'function') return;
    if (el.classList?.contains('is-char')) return;
    const obs = ensurePlateObserver();
    if (!obs) return;
    const img = el.classList?.contains('cinema-plate-img')
      ? el
      : el.querySelector('.cinema-plate-img');
    if (img && img.dataset?.plateObserved !== '1') {
      img.dataset.plateObserved = '1';
      try { obs.observe(img); } catch (_) {}
    }
  }

  function unobservePlateElement(el) {
    if (!el) return;
    const img = el.classList?.contains('cinema-plate-img')
      ? el
      : (typeof el.querySelector === 'function' ? el.querySelector('.cinema-plate-img') : null);
    if (!img) return;
    visiblePlates.delete(img);
    if (img.dataset?.plateObserved === '1') {
      img.dataset.plateObserved = '0';
      if (plateObserver) {
        try { plateObserver.unobserve(img); } catch (_) {}
      }
    }
  }

  function applyReadingFocus() {
    const msgBox = $('messages');
    const stream = $('stream');
    if (!msgBox || !stream) return;
    for (const prev of lastFocusedBeats) prev.classList?.remove('is-focus-beat');
    lastFocusedBeats = [];
    if (!prefs.readingDof || (prefs.stageMode || 'galgame') === 'galgame') {
      msgBox.classList.remove('is-dof-on');
      return;
    }
    const children = msgBox.children || [];
    let lastBeat = null, prevBeat = null, beatCount = 0;
    for (let i = children.length - 1; i >= 0; i--) {
      const el = children[i];
      if (!el?.classList || (!el.classList.contains('msg') && !el.classList.contains('cinema-plate'))) continue;
      beatCount += 1;
      if (!lastBeat) lastBeat = el;
      else if (!prevBeat) { prevBeat = el; break; }
    }
    const nearBottom = (stream.scrollHeight - stream.scrollTop - stream.clientHeight) < 88;
    const shouldDof = nearBottom && beatCount > 1 && !!lastBeat;
    msgBox.classList.toggle('is-dof-on', shouldDof);
    if (shouldDof) {
      lastBeat.classList.add('is-focus-beat');
      lastFocusedBeats.push(lastBeat);
      if (prevBeat && prevBeat.classList.contains('cinema-plate')) {
        prevBeat.classList.add('is-focus-beat');
        lastFocusedBeats.push(prevBeat);
      }
    }
  }

  function updatePlateParallax() {
    parallaxRaf = 0;
    for (const img of Array.from(visiblePlates)) {
      if (!img || !img.parentElement || (img.isConnected === false)) {
        visiblePlates.delete(img);
      }
    }
    if (reducedMotion() || prefs.stageMotion === 'off' || isGalgameMobileActive()) return;
    const stream = $('stream');
    if (!stream) return;
    const rect = stream.getBoundingClientRect();
    if (!rect.height) return;
    const center = rect.top + rect.height / 2;
    const targets = plateObserver
      ? Array.from(visiblePlates)
      : Array.from(stream.querySelectorAll('.cinema-plate.is-scene .cinema-plate-img'));
    // Read-then-write batch to eliminate layout thrashing; skip blurred .cinema-plate-backdrop on scroll
    const writes = [];
    for (const img of targets) {
      if (!img || !img.parentElement || (img.isConnected === false)) {
        visiblePlates.delete(img);
        continue;
      }
      if (img.classList?.contains('cinema-plate-backdrop')) continue;
      const r = img.parentElement.getBoundingClientRect();
      if (r.bottom < rect.top - 40 || r.top > rect.bottom + 40) continue;
      const rel = ((r.top + r.height / 2) - center) / rect.height;
      const shift = Math.max(-10, Math.min(10, rel * 18));
      writes.push([img, 'scale(1.06) translate3d(0,' + shift.toFixed(1) + 'px,0)']);
    }
    for (let i = 0; i < writes.length; i += 1) {
      writes[i][0].style.transform = writes[i][1];
    }
  }

  function schedulePlateParallax() {
    if (parallaxRaf || reducedMotion() || prefs.stageMotion === 'off' || isGalgameMobileActive()) return;
    parallaxRaf = requestAnimationFrame(updatePlateParallax);
  }

  function updateHudVitals() {
    const pg = progression();
    const res = snapshot?.task?.reservation;
    const pill = $('staminaHud');
    const fill = $('hudStaminaFill');
    const hold = $('hudStaminaHold');
    const valEl = $('hudStaminaVal');
    const tagEl = $('hudStaminaTag');
    const clockText = $('clockText');
    const clockOrb = $('clockOrb');

    if (pg) {
      const stMax = Math.max(100, Number(pg.stamina_max || 100));
      const rawSt = Math.max(0, Math.min(stMax, Number(pg.stamina || 0)));
      const provUsed = provisionalStaminaUsed();
      const st = Math.max(0, Math.min(stMax, rawSt - provUsed));
      animateNumberText(valEl, st);
      const heldBefore = res?.status === 'held'
        ? Math.max(st, Math.min(stMax, res.quote.before))
        : (provUsed > 0 ? rawSt : st);
      tagEl.textContent = res?.status === 'held'
        ? ('-' + res.quote.total + ' 暂扣')
        : (provUsed > 0 ? ('-' + provUsed + ' 本场暂记') : (stMax > 100 ? ('/' + stMax) : '体力'));
      fill.setAttribute('stroke-dashoffset', String(HUD_RING_C * (1 - st / stMax)));
      hold.setAttribute('stroke-dashoffset', String(HUD_RING_C * (1 - heldBefore / stMax)));
      pill.classList.toggle('is-low', st < 20);
      pill.classList.toggle('is-mid', st >= 20 && st < 50);

      if (pg.runtime?.clock) {
        const { time } = pg.runtime.clock;
        clockText.textContent = formatGameClock(pg.runtime.clock, snapshot?.world?.weekday || '');
        const tod = timeOfDay(time);
        document.documentElement.dataset.timeOfDay = tod.phase;
        if (clockOrb.dataset.icon !== tod.icon) {
          clockOrb.dataset.icon = tod.icon;
          clockOrb.replaceChildren(icon(tod.icon, 'chip-svg'));
        }
      } else {
        clockText.textContent = '第' + (pg.runtime?.memory_round || 1) + '记忆回合';
      }
    } else {
      valEl.textContent = '--';
      tagEl.textContent = '体力';
      fill.setAttribute('stroke-dashoffset', String(HUD_RING_C * 0.2));
      hold.setAttribute('stroke-dashoffset', String(HUD_RING_C));
      pill.classList.remove('is-low', 'is-mid');
      clockText.textContent = snapshot?.world ? (snapshot.world.interaction.count + ' 段剧情') : '连接本地服务';
    }
  }

  function updatePlaybackPips(p) {
    const wrap = $('playbackPips');
    if (!wrap || !p?.segment_id) return;
    const total = Math.max(1, p.total || 1);
    const revealed = Math.max(0, Math.min(total, p.revealed || 0));
    if (total <= 12) {
      const key = total + ':' + revealed;
      if (wrap.dataset.key === key) return;
      wrap.dataset.key = key;
      wrap.replaceChildren();
      for (let i = 1; i <= total; i++) {
        const cls = 'pip' + (i < revealed ? ' is-read' : i === revealed ? ' is-current' : '');
        wrap.append(node('span', cls));
      }
    } else {
      const pct = Math.round((revealed / total) * 100);
      const key = 'bar:' + pct;
      if (wrap.dataset.key === key) return;
      wrap.dataset.key = key;
      const bar = node('div', 'stamina-meter');
      bar.style.width = '92px';
      const fill = node('span', 'stamina-fill');
      fill.style.setProperty('--balance', pct + '%');
      bar.append(fill);
      wrap.replaceChildren(bar);
    }
  }

  function buildCurtainWhispers(w, optId) {
    const loc = String(w?.location || '').trim();
    const cast = Array.isArray(w?.cast) ? w.cast : [];
    const hero = cast.find(n => PEOPLE.includes(n)) || '';
    const tod = String(document.documentElement.dataset.timeOfDay || 'night');
    const intimate = Boolean(w?.intimate?.scene_active);
    const todWord = tod === 'dawn' ? '微明晨色' : tod === 'day' ? '明净日影' : tod === 'dusk' ? '沉暖暮光' : '静谧夜色';
    const tierLine = optId === 'A'
      ? '天平微倾一寸，光影正随这一步悄然落位……'
      : optId === 'B'
        ? '分寸已在指尖试探，暖光漫过眉梢静候回应……'
        : optId === 'C'
          ? '秤杆骤沉，呼吸与心跳在同一瞬悄然收紧……'
          : '你的念头已刻入这一幕，静待眼前人接话……';
    const lines = [tierLine];
    if (hero === '沈知韫') {
      lines.push('沈知韫的目光静如晚窗薄雾，睫羽微动间藏着波澜……');
    } else if (hero === '苏婉青') {
      lines.push('苏婉青垂眸时的笑意泛着淡香，教人猜不透心绪……');
    } else if (hero === '徐念薇') {
      lines.push('徐念薇侧过脸时发梢轻颤，沉默里藏着更多情绪……');
    }
    if (intimate) {
      lines.push('呼吸声在静谧里渐清晰，指尖温度先于言语落下……');
    }
    if (loc) {
      lines.push(`${todWord}落在${loc}窗沿，灯影把此刻距离拉得很近……`);
    }
    lines.push('光影与声韵正在对齐，这一幕的呼吸即将响起……');
    return lines;
  }

  function showCurtainWhisper(idx, instant = false) {
    const el = $('curtainWhisper');
    if (!el || !curtainWhisperList.length) return;
    const nextIdx = ((idx % curtainWhisperList.length) + curtainWhisperList.length) % curtainWhisperList.length;
    const nextText = curtainWhisperList[nextIdx];
    curtainWhisperIdx = nextIdx;
    if (curtainWhisperSwapTimer !== null) {
      clearTimeout(curtainWhisperSwapTimer);
      curtainWhisperSwapTimer = null;
    }
    el.hidden = false;
    if (instant || reducedMotion() || !el.textContent) {
      el.classList.remove('is-fading');
      if (el.textContent !== nextText) el.textContent = nextText;
      return;
    }
    el.classList.add('is-fading');
    curtainWhisperSwapTimer = setTimeout(() => {
      curtainWhisperSwapTimer = null;
      if (el.textContent !== nextText) el.textContent = nextText;
      el.classList.remove('is-fading');
    }, 180);
  }

  function stopCurtainInterlude() {
    if (curtainWhisperTimer !== null) {
      clearInterval(curtainWhisperTimer);
      curtainWhisperTimer = null;
    }
    if (curtainWhisperSwapTimer !== null) {
      clearTimeout(curtainWhisperSwapTimer);
      curtainWhisperSwapTimer = null;
    }
    if (curtainEnterTimer !== null) {
      clearTimeout(curtainEnterTimer);
      curtainEnterTimer = null;
    }
    if (curtainNudgeTimer !== null) {
      clearTimeout(curtainNudgeTimer);
      curtainNudgeTimer = null;
    }
    curtainActiveKey = '';
    curtainStageReqId = '';
    curtainMaxStage = 0;
    const curtain = $('stageCurtain');
    if (curtain) curtain.classList.remove('is-entering');
    const crest = $('curtainCrest');
    if (crest) crest.classList.remove('is-nudged');
    if ($('curtainWhisper')) {
      $('curtainWhisper').classList.remove('is-fading');
      $('curtainWhisper').hidden = true;
    }
    if ($('curtainNudgeHint')) $('curtainNudgeHint').hidden = true;
  }

  function startCurtainInterlude(curtain, reqKey, optId) {
    const tier = ['A', 'B', 'C'].includes(optId) ? optId : 'CUSTOM';
    if (curtain.dataset.tier !== tier) curtain.dataset.tier = tier;
    const sealEl = $('curtainTierSeal');
    const sealText = ['A', 'B', 'C'].includes(optId) ? optId : '✦';
    if (sealEl && sealEl.textContent !== sealText) sealEl.textContent = sealText;
    if ($('curtainNudgeHint')) $('curtainNudgeHint').hidden = false;

    const sessionKey = (reqKey || 'pending') + '|' + tier;
    if (curtainActiveKey === sessionKey) return;
    const isFreshSession = !curtainActiveKey || curtainActiveKey.split('|')[0] !== (reqKey || 'pending');
    curtainActiveKey = sessionKey;

    if (isFreshSession && !reducedMotion()) {
      if (curtainEnterTimer !== null) clearTimeout(curtainEnterTimer);
      curtain.classList.remove('is-entering');
      requestAnimationFrame(() => {
        if (curtain.hidden) return;
        curtain.classList.add('is-entering');
      });
      curtainEnterTimer = setTimeout(() => {
        curtainEnterTimer = null;
        curtain.classList.remove('is-entering');
      }, 920);
    }

    curtainWhisperList = buildCurtainWhispers(snapshot?.world, tier);
    showCurtainWhisper(0, true);
    if (curtainWhisperTimer !== null) clearInterval(curtainWhisperTimer);
    if (!reducedMotion()) {
      curtainWhisperTimer = setInterval(() => {
        const c = $('stageCurtain');
        if (!c || c.hidden || c.classList.contains('is-error') || c.classList.contains('is-review')) {
          stopCurtainInterlude();
          return;
        }
        if (document.hidden || document.body.classList.contains('is-modal-open')) return;
        showCurtainWhisper(curtainWhisperIdx + 1, false);
      }, 3600);
    }
  }

  function nudgeCurtainCrest() {
    const curtain = $('stageCurtain');
    const crest = $('curtainCrest');
    if (!curtain || curtain.hidden || !crest || curtain.classList.contains('is-error') || curtain.classList.contains('is-review')) return;
    haptic(6);
    uiCue('tap');
    if (curtainNudgeTimer !== null) clearTimeout(curtainNudgeTimer);
    crest.classList.remove('is-nudged');
    requestAnimationFrame(() => {
      if (!curtain.hidden) crest.classList.add('is-nudged');
    });
    curtainNudgeTimer = setTimeout(() => {
      curtainNudgeTimer = null;
      crest.classList.remove('is-nudged');
    }, 760);
    if (curtainWhisperList.length > 1) showCurtainWhisper(curtainWhisperIdx + 1, false);
  }

  if ($('curtainCrest')) {
    $('curtainCrest').addEventListener('click', nudgeCurtainCrest);
    $('curtainCrest').addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        nudgeCurtainCrest();
      }
    });
  }

  function updateStageCurtain() {
    const curtain = $('stageCurtain');
    if (!curtain) return;
    const isAct = active();
    const task = snapshot?.task;
    const fullCurtain = isFullCurtainMode();
    const stagedMode = isStagedMode();
    const readerOnScreen = hasPreviewNodes();
    // Keep submitting state continuous across dispatch() -> restore() -> absorb() handoff (zero flash-back!)
    const isSubmitting = !!cache.pending && (posting || (polling && !isAct));

    const isReviewTask = !isSubmitting && !!task && task.status === 'awaiting_review';
    const showReview = isReviewTask && (fullCurtain || !hasRetainedPreview() || reviewOverlayRequested);
    const showActive = !showReview && (isAct || isSubmitting) && (fullCurtain || (stagedMode && !readerOnScreen));
    const showError = !showReview && !isAct && !isSubmitting && task
      && ['failed', 'interrupted'].includes(task.status)
      && !!curtainTrackedReqId && task.request_id === curtainTrackedReqId
      && (fullCurtain || !hasRetainedPreview());

    if (!showReview && !showActive && !showError) {
      stopCurtainInterlude();
      document.body.classList.remove('is-curtain-open');
      if (!curtain.hidden && curtainHideTimer === null) {
        if (reducedMotion()) {
          curtain.hidden = true;
          curtain.classList.remove('is-hiding', 'is-error', 'is-review');
        } else {
          curtain.classList.add('is-hiding');
          curtainHideTimer = setTimeout(() => {
            curtainHideTimer = null;
            curtain.hidden = true;
            curtain.classList.remove('is-hiding', 'is-error', 'is-review');
          }, 280);
        }
      }
      if (!isAct && !isSubmitting && (!task || task.status === 'committed' || task.status === 'cancelled')) {
        curtainTrackedReqId = '';
      }
      return;
    }

    if (curtainHideTimer !== null) {
      clearTimeout(curtainHideTimer);
      curtainHideTimer = null;
    }
    curtain.classList.remove('is-hiding');
    curtain.hidden = false;
    document.body.classList.add('is-curtain-open');

    const step1 = $('curtainStep1'), step2 = $('curtainStep2'), step3 = $('curtainStep3');
    const setSteps = (activeIdx, allDone = false) => {
      [step1, step2, step3].forEach((el, idx) => {
        if (!el) return;
        const n = idx + 1;
        el.classList.toggle('is-done', allDone || n < activeIdx);
        el.classList.toggle('is-active', !allDone && n === activeIdx);
      });
    };
    const setTxt = (id, val) => {
      const el = $(id);
      if (el && el.textContent !== val) el.textContent = val;
    };

    // During submit handoff, strictly prefer cache.pending over previous round's stale committed task!
    const activeTask = isAct ? task : null;
    const actionText = String(
      isSubmitting
        ? (cache.pending?.action || activeTask?.action || '')
        : (activeTask?.action || task?.action || cache.pending?.action || '')
    ).trim();
    const activeOptId = String(
      isSubmitting
        ? (cache.pending?.selection?.option_id || activeTask?.selection?.option_id || '')
        : (activeTask?.selection?.option_id || task?.selection?.option_id || cache.pending?.selection?.option_id || '')
    ).toUpperCase();
    const quoteEl = $('curtainActionQuote');
    if (quoteEl) {
      if (actionText && activeOptId !== 'BEGIN') {
        const clamped = actionText.length > 76 ? actionText.slice(0, 76) + '…' : actionText;
        if (quoteEl.textContent !== clamped) quoteEl.textContent = clamped;
        quoteEl.hidden = false;
      } else {
        quoteEl.hidden = true;
      }
    }

    const reviewDetails = $('curtainReviewDetails');
    const reviewExcerpt = $('curtainReviewExcerpt');
    const reviewRegenBtn = $('curtainReviewRegenBtn');
    const reviewAcceptBtn = $('curtainReviewAcceptBtn');
    const reviewCancelBtn = $('curtainReviewCancelBtn');
    const cancelBtn = $('curtainCancelBtn');
    const retryBtn = $('curtainRetryBtn');
    const fullRetryBtn = $('curtainFullRetryBtn');
    const dismissBtn = $('curtainDismissBtn');
    const copyDiagBtn = $('curtainCopyDiagBtn');
    const progEl = $('curtainProgress');

    if (showReview) {
      stopCurtainInterlude();
      curtain.classList.remove('is-error');
      curtain.classList.add('is-review');
      if (task.request_id) curtainTrackedReqId = task.request_id;
      setSteps(3, false);
      const rev = (task.review && typeof task.review === 'object') ? task.review : {};
      if ($('curtainEyebrow')) $('curtainEyebrow').textContent = '天平察微 · 脉络待定';
      if ($('curtainTitle')) $('curtainTitle').textContent = rev.title || '人物脉络微偏，待你裁夺';
      const summaryLead = rev.summary ? (rev.summary + ' ') : '';
      if ($('curtainSub')) $('curtainSub').textContent = summaryLead + '本幕尚未定稿，可先展开片段细看，再决定按原意重演或留存继续。';
      if (progEl) {
        const rc = Number(rev.regen_count) || 0;
        progEl.textContent = rc > 0 ? ('已重演 ' + rc + ' 次 · 体力暂存中') : '待你定夺 · 体力暂存中';
        progEl.hidden = false;
      }
      const lines = Array.isArray(rev.excerpt) ? rev.excerpt.filter(x => typeof x === 'string' && x.trim()) : [];
      if (reviewDetails && reviewExcerpt) {
        if (lines.length > 0) {
          const exSig = (task.request_id || '') + '|' + lines.join('\n');
          if (reviewDetails.dataset.sig !== exSig) {
            reviewDetails.dataset.sig = exSig;
            reviewDetails.open = false;
            reviewExcerpt.replaceChildren(...lines.map(txt => node('li', '', txt)));
          }
          reviewDetails.hidden = false;
        } else {
          reviewDetails.hidden = true;
        }
      }
      const busy = posting || polling || !online;
      if (reviewRegenBtn) { reviewRegenBtn.hidden = false; reviewRegenBtn.disabled = busy; }
      if (reviewAcceptBtn) { reviewAcceptBtn.hidden = false; reviewAcceptBtn.disabled = busy; }
      if (reviewCancelBtn) { reviewCancelBtn.hidden = false; reviewCancelBtn.disabled = busy; }
      if (cancelBtn) cancelBtn.hidden = true;
      if (retryBtn) retryBtn.hidden = true;
      if (fullRetryBtn) fullRetryBtn.hidden = true;
      if (dismissBtn) dismissBtn.hidden = true;
      if (copyDiagBtn) copyDiagBtn.hidden = true;
      return;
    }

    curtain.classList.remove('is-review');
    if (reviewDetails) reviewDetails.hidden = true;
    if (reviewRegenBtn) reviewRegenBtn.hidden = true;
    if (reviewAcceptBtn) reviewAcceptBtn.hidden = true;
    if (reviewCancelBtn) reviewCancelBtn.hidden = true;

    if (showError) {
      stopCurtainInterlude();
      curtain.classList.add('is-error');
      setSteps(3, false);
      const hasStage1Cp = Boolean(task && task.has_stage1_checkpoint);
      if (hasStage1Cp) {
        if ($('curtainEyebrow')) $('curtainEyebrow').textContent = '本幕已留存 · 体力已退还';
        if ($('curtainTitle')) $('curtainTitle').textContent = '本幕记录未能完成';
        if ($('curtainSub')) $('curtainSub').textContent = (task.error || '因果记录未能完成') + ' · 本幕剧情已妥善留存，点击下方即可续接记录，无需重新演绎。';
        if (retryBtn) { retryBtn.textContent = '续接记录（保留本幕）'; retryBtn.hidden = false; retryBtn.disabled = baseBlocked(); }
        if (fullRetryBtn) { fullRetryBtn.hidden = false; fullRetryBtn.disabled = baseBlocked(); }
      } else {
        if ($('curtainEyebrow')) $('curtainEyebrow').textContent = '天平归位 · 体力已退还';
        if ($('curtainTitle')) $('curtainTitle').textContent = '这一幕未能顺利展开';
        if ($('curtainSub')) $('curtainSub').textContent = (task.error || '因果记录未能完成') + ' · 体力已全额退还。';
        if (retryBtn) { retryBtn.textContent = '重新尝试本幕'; retryBtn.hidden = false; retryBtn.disabled = baseBlocked(); }
        if (fullRetryBtn) fullRetryBtn.hidden = true;
      }
      if (progEl) progEl.hidden = true;
      if (cancelBtn) cancelBtn.hidden = true;
      if (dismissBtn) dismissBtn.hidden = false;
      if (copyDiagBtn) { copyDiagBtn.hidden = false; copyDiagBtn.disabled = false; }
      return;
    }

    curtain.classList.remove('is-error');
    const reqId = isSubmitting
      ? (cache.pending?.request_id || activeTask?.request_id || '')
      : (activeTask?.request_id || task?.request_id || cache.pending?.request_id || '');
    if (reqId) curtainTrackedReqId = reqId;
    if (reqId && curtainStageReqId !== reqId) {
      curtainStageReqId = reqId;
      curtainMaxStage = 0;
    }
    startCurtainInterlude(curtain, reqId, activeOptId);

    const pvStage = hasPreview() ? streamPreview.stage : '';
    const pvCount = hasPreview() && Array.isArray(streamPreview.messages) ? streamPreview.messages.length : 0;
    const queueIssue = isSubmitting ? '' : queuedBridgeIssue(snapshot);
    const isStage2Resume = Boolean(activeTask && activeTask.resume_stage2);
    const isPrewarmingFirstLine = stagedMode && Boolean(reqId) && stagedPrewarmingReqId === reqId;

    // Monotonic stage progression per request_id (prevents title/step regressions on SSE/poll gaps)
    let nextStage = 1;
    let stepIdx = 1;
    let eyebrow = '深渊天平 · 幕帷静候';
    let title = '正在承接你的抉择……';
    let sub = '正在铺陈这一幕的光影与对白，片刻即启。';
    let progText = '';

    if (isPrewarmingFirstLine) {
      nextStage = 5; stepIdx = 3;
      eyebrow = '声韵初起 · 即刻揭幕';
      title = '这一幕已成 · 正在备好声韵……';
      sub = '本幕对白已备妥，声韵就绪后即刻启幕。';
      progText = pvCount ? ('共 ' + pvCount + ' 句 · 即刻揭幕') : '声韵准备中';
    } else if (stagedMode && (pvStage === 'settling' || pvStage === 'settling_retry') && streamPreview?.stage1_ready === false) {
      nextStage = 3; stepIdx = 2;
      eyebrow = '细修定稿 · 片刻即启';
      title = '正在理顺这一幕细节……';
      sub = '正在核对场景与人物细节，片刻后即刻揭幕。';
      progText = pvCount ? ('已落笔 ' + pvCount + ' 句 · 理顺细节中') : '理顺细节中';
    } else if (pvStage === 'settling_retry') {
      nextStage = 4; stepIdx = 3;
      eyebrow = '天平细校 · 定格因果';
      title = '正在细致核对本幕因果……';
      sub = '正在重新核对本幕记忆与情绪脉络，片刻就好。';
      progText = pvCount ? ('已收束 ' + pvCount + ' 句 · 细校中') : '细致核对中';
    } else if (isStage2Resume) {
      nextStage = 4; stepIdx = 3;
      eyebrow = '续接因果 · 保留本幕';
      title = queueIssue ? '等待连接响应……' : '正在续接本幕记录……';
      sub = queueIssue || '已保留刚才这一幕的完整内容，正在补全因果记录后即刻揭幕。';
      progText = pvCount ? ('已留存 ' + pvCount + ' 句 · 续接记录中') : '续接记录中';
    } else if (pvStage === 'settling' || activeTask?.status === 'validating') {
      nextStage = 4; stepIdx = 3;
      eyebrow = '落墨定格 · 声韵将启';
      title = '正在定格这一幕的因果……';
      sub = '剧情已落笔，正在记入记忆并备好声韵，片刻即启。';
      progText = pvCount ? ('共 ' + pvCount + ' 句 · 备好声韵中') : '记入因果中';
    } else if (pvStage === 'streaming' && pvCount > 0) {
      nextStage = 3; stepIdx = 2;
      eyebrow = '执笔生景 · 静候成幕';
      title = '这一幕正在展开……';
      sub = stagedMode
        ? '正在落笔本幕对白与光影，完稿后即刻揭幕。'
        : '正在延续你的抉择展开这一幕，定格后完整揭幕。';
      progText = '已落笔 ' + pvCount + ' 句';
    } else if (queueIssue) {
      nextStage = Math.max(curtainMaxStage, 1); stepIdx = 1;
      eyebrow = '深渊天平 · 幕帷静候';
      title = '等待连接响应……';
      sub = queueIssue;
    } else if (pvStage === 'thinking') {
      nextStage = 2; stepIdx = 1;
      eyebrow = '深渊天平 · 幕帷静候';
      title = '屏息酝酿 · 构思这一幕';
      sub = '正在铺陈这一幕的光影与对白，片刻即启。';
    }

    if (queueIssue || nextStage >= curtainMaxStage) {
      if (!queueIssue) curtainMaxStage = nextStage;
      setSteps(stepIdx);
      setTxt('curtainEyebrow', eyebrow);
      setTxt('curtainTitle', title);
      setTxt('curtainSub', sub);
      if (progEl) {
        if (progText) {
          if (progEl.textContent !== progText) progEl.textContent = progText;
          progEl.hidden = false;
        } else {
          progEl.hidden = true;
        }
      }
    }

    if (cancelBtn) {
      cancelBtn.hidden = !(isAct && task?.reservation);
      cancelBtn.disabled = posting || progressing;
    }
    if (retryBtn) retryBtn.hidden = true;
    if (fullRetryBtn) fullRetryBtn.hidden = true;
    if (dismissBtn) dismissBtn.hidden = true;
    if (copyDiagBtn) copyDiagBtn.hidden = true;
  }

  function controls() {
    const p = snapshot?.playback, ready = canDecide(), base = baseBlocked(), hasSegment = !!p?.segment_id;
    const rest = resting(), isAct = active(), task = snapshot?.task;
    const isReviewing = task?.status === 'awaiting_review';
    const previewOn = hasPreviewNodes();
    const mode = previewOn ? 'playback' : !hasSegment ? 'empty' : !ready ? 'playback' : 'decision';

    document.body.classList.toggle('mode-empty', mode === 'empty');
    if (ambientEmptyMode !== (mode === 'empty')) {
      ambientEmptyMode = mode === 'empty';
      syncAmbientSoundscape();
    }
    document.body.classList.toggle('mode-playback', mode === 'playback');
    document.body.classList.toggle('mode-decision', mode === 'decision');
    document.body.classList.toggle('is-thinking', isAct && !isReviewing);
    $('statusSpinner').hidden = !(isAct && !isReviewing);

    const showDecisions = ready && !previewOn;
    energyControls(ready, rest, previewOn);
    const isCollapsed = showDecisions && !rest && deckCollapsed;
    document.body.classList.toggle('is-deck-open', Boolean(showDecisions && !isCollapsed));
    const optCount = current()?.decision?.options?.length || 0;
    const hasChoices = showDecisions && !rest && optCount > 0;
    const draftTrim = ($('input')?.value || '').trim();
    const hasDraft = Boolean(draftTrim || pendingItemAttachment || movePickerOpenInline);
    const activeBaseNow = getActiveOptionBase();
    const mobileCompactChoiceForm = isMobileViewport() && hasChoices && !movePickerOpenInline && !document.body.classList.contains('kb-open');
    const formCompact = mobileCompactChoiceForm
      || (hasChoices && !customComposerExpanded && !hasDraft && !document.body.classList.contains('kb-open'));
    $('decisionPanel').hidden = !showDecisions || rest || isCollapsed;
    $('form').hidden = !showDecisions || isCollapsed;
    $('form').classList.toggle('has-choices', hasChoices);
    $('form').classList.toggle('is-compact', formCompact);
    if ($('customFormToggle')) {
      const expanded = !formCompact;
      $('customFormToggle').setAttribute('aria-expanded', String(expanded));
      $('customFormToggle').classList.toggle('has-draft', Boolean(draftTrim || pendingItemAttachment));
      const labelEl = $('customFormToggle').querySelector('.custom-form-toggle-label');
      if (labelEl) {
        if (activeBaseNow) {
          const preview = draftTrim.length > 14 ? (draftTrim.slice(0, 14) + '…') : draftTrim;
          labelEl.textContent = '✎ 改写 ' + activeBaseNow.id + (preview ? (' · ' + preview) : '');
        } else if (draftTrim) {
          const preview = draftTrim.length > 18 ? (draftTrim.slice(0, 18) + '…') : draftTrim;
          labelEl.textContent = '✎ 草稿 · ' + preview;
        } else if (pendingItemAttachment?.label) {
          labelEl.textContent = pendingItemAttachment.label;
        } else {
          labelEl.textContent = '写下你的回应或心念…';
        }
      }
      const hint = $('customFormToggle').querySelector('.custom-form-toggle-hint');
      if (hint) {
        if (isMobileViewport() && (draftTrim || pendingItemAttachment)) hint.textContent = '继续编辑 ▴';
        else hint.textContent = expanded ? '收起 ▴' : '展开 ▾';
      }
    }
    if ($('deckCollapsedBar')) {
      $('deckCollapsedBar').hidden = !isCollapsed;
      if (isCollapsed && $('deckCollapsedLabel')) {
        $('deckCollapsedLabel').textContent = '展开抉择 · ' + (optCount || 3) + ' 项可选 / 自由行动';
      }
    }
    const lockInteractiveDeck = base || Boolean(inkCommit);
    const icReserveCost = customReserveCost();
    $('intimateConsoleDeck')?.querySelectorAll('button').forEach(btn => {
      if (btn.classList.contains('ic-commit-btn')) {
        btn.disabled = lockInteractiveDeck || ordinaryBlocked() || !afford(icReserveCost);
      } else {
        btn.disabled = lockInteractiveDeck;
      }
    });
    $('dailyTacticStrip')?.querySelectorAll('button').forEach(btn => { btn.disabled = lockInteractiveDeck; });
    if (lastUiMode !== mode) {
      const wasInitial = lastUiMode === '';
      const enteredDecision = mode === 'decision' && (lastUiMode === 'playback' || wasInitial);
      lastUiMode = mode;
      if (mode !== 'decision') {
        customComposerExpanded = false;
        if (movePickerOpenInline || movePickerOpenSheet) {
          movePickerOpenInline = false;
          movePickerOpenSheet = false;
          renderMoveQuickPickers(snapshot?.world);
        }
      }
      if (enteredDecision) {
        const snap = () => {
          sizing();
          latest(wasInitial);
        };
        requestAnimationFrame(snap);
        setTimeout(snap, 220);
      }
    }

    $('restCard').hidden = !ready || !rest || previewOn;
    if (rest && ready) {
      const note = $('restCard').querySelector('p');
      const title = $('restCard').querySelector('strong');
      if (title) title.textContent = '休整时刻';
      if (note) note.textContent = '休息或补给后，体力够用即可继续。安稳睡足一晚才重置补给额度。';
    }
    $('rest').hidden = !ready || !rest || previewOn;
    $('rest').disabled = base;
    $('cancelTask').hidden = !isAct || !task?.reservation;
    $('cancelTask').disabled = posting || progressing;

    const pg = progression(), res = task?.reservation, sg = staminaGuard();
    const hpStatus = snapshot?.world?.intimate?.host_phys;
    const climaxNum = Number(hpStatus?.climax || 0);
    const refNum = Number(hpStatus?.refractory || 0);
    const climaxTxt = climaxNum > 0
      ? (' · 临界 ' + climaxNum + (climaxNum >= 100 ? '(待决)' : climaxNum >= 80 ? '(边缘)' : ''))
      : (refNum > 0 ? ' · 不应期' : '');
    const vigorTxt = (isIntimateActive() || (hpStatus && Number(hpStatus.vigor) < 100) || climaxNum > 0 || refNum > 0)
      ? (' · 耐力 ' + (hpStatus?.vigor ?? sg.vigor ?? 100) + (sg.active ? '(护航)' : '') + climaxTxt)
      : '';
    $('resourceStatus').textContent = pg
      ? (res?.status === 'held'
          ? '本幕暂存 ' + res.quote.total + ' 体力（原 ' + res.quote.before + '）'
          : '体力 ' + pg.stamina + ' / ' + Math.max(100, Number(pg.stamina_max || 100)) + vigorTxt + ' · 补给余额 ' + pg.item_budget)
        + (pg.runtime.clock ? ' · 第' + pg.runtime.clock.day + '天 ' + pg.runtime.clock.time : '')
      : '';
    $('resourceStatus').hidden = !pg;
    syncInteractiveUpgradesUI(mode, ready, previewOn, base);

    const hasUsableRecovery = $('recoveryItem').options.length > 1;
    const hideMobileRecovery = isMobileViewport() && !rest && pg && pg.stamina > 30;
    $('recoveryWrap').hidden = !hasUsableRecovery || hideMobileRecovery;
    $('form').classList.toggle('is-low-stamina', !!(pg && pg.stamina <= 45 && !sg.active));
    $('useRecovery').disabled = blocked() || !$('recoveryItem').value || !pg || pg.item_budget <= 0 || pg.stamina >= (pg.stamina_max || 100);

    const custCost = customReserveCost();
    const draftStr = ($('input')?.value || '');
    const mbInfoCtrl = snapshot?.micro_beats;
    const mbAvailCtrl = Boolean(mbInfoCtrl?.fast_lane_available);
    const mbRemainCtrl = Math.max(0, Number(mbInfoCtrl?.limit || 3) - (Array.isArray(mbInfoCtrl?.items) ? mbInfoCtrl.items.length : 0));
    if (composerBranchMode === 'micro' && (!mbAvailCtrl || mbRemainCtrl <= 0)) {
      composerBranchMode = 'action';
    }
    const isMicroBranch = composerBranchMode === 'micro';
    const submitMeta = resolveComposerSubmissionMeta(draftStr, pendingItemAttachment);
    const activeOptBase = submitMeta.base;
    const isPureRec = submitMeta.isPureRec;
    const effectiveSendCost = isMicroBranch ? 0 : submitMeta.cost;
    const sendCostLabel = isMicroBranch
      ? '0 体力'
      : (submitMeta.isPause ? '免费暂停' : isPureRec ? '免费恢复' : (pg ? (effectiveSendCost > 0 ? ('预扣 ' + effectiveSendCost) : '护航 0') : '提交'));
    const inputDisabled = !ready || posting || progressing || microBeatBusy || !online || !storageOK || !!cache.pending || isAct;
    const hasDraftOrAttach = isMicroBranch ? Boolean(draftStr.trim()) : Boolean(draftStr.trim() || pendingItemAttachment);
    const sendDisabled = isMicroBranch
      ? (base || microBeatBusy || !draftStr.trim())
      : (blocked() || (!submitMeta.isPause && !isPureRec && (rest || !afford(effectiveSendCost))));
    $('sendCost').textContent = sendCostLabel;
    const sendLblEl = $('send')?.querySelector('.send-label');
    if (sendLblEl) sendLblEl.textContent = isMicroBranch ? '轻探' : '行动';
    const sheetSendLblEl = $('sheetSendBtn')?.querySelector('.send-label');
    if (sheetSendLblEl) sheetSendLblEl.textContent = isMicroBranch ? '轻探' : '行动';
    if ($('input')) $('input').placeholder = isMicroBranch ? '0体力轻探一句细节或试探口风（1-2秒快回）…' : '说出你的回应或自由行动…';
    if ($('sheetInput')) $('sheetInput').placeholder = isMicroBranch ? '0体力轻探一句细节或试探口风（1-2秒快回）…' : '写下你的回应、动作或（内心想法）…';
    $('send').disabled = sendDisabled;
    $('input').disabled = inputDisabled;
    if ($('expandComposerBtn')) $('expandComposerBtn').disabled = inputDisabled;
    if ($('sheetInput')) $('sheetInput').disabled = inputDisabled;
    if ($('sheetSendCost')) $('sheetSendCost').textContent = sendCostLabel;
    if ($('sheetSendBtn')) $('sheetSendBtn').disabled = sendDisabled || !hasDraftOrAttach;
    if ($('sheetCharCount')) $('sheetCharCount').textContent = draftStr.length + ' / ' + (isMicroBranch ? '240' : '2000');
    if ($('sheetBagBtn')) $('sheetBagBtn').disabled = base;
    if ($('sheetMoveBtn')) $('sheetMoveBtn').disabled = ordinaryBlocked() || !afford(custCost);
    if (composerSheetOpen && (!showDecisions || inputDisabled)) closeComposerSheet();

    $('actions').hidden = !ready || rest || previewOn;
    $('actions').disabled = ordinaryBlocked() || !afford(custCost);
    if ($('quickActionBtn')) $('quickActionBtn').disabled = ordinaryBlocked() || !afford(custCost);
    $('move').disabled = ordinaryBlocked() || !afford(custCost) || !$('destination').value;
    if ($('moveAttach')) $('moveAttach').disabled = ordinaryBlocked() || !afford(custCost) || !$('destination').value;
    $('give').disabled = ordinaryBlocked() || !afford(custCost) || !$('item').value || !$('recipient').value;

    $('choices').querySelectorAll('.story-option').forEach(card => {
      const dis = card.dataset.pause === '1' ? blocked() : ordinaryBlocked() || !afford(optionCost(card.dataset.option));
      card.dataset.disabled = dis ? '1' : '0';
      card.classList.toggle('is-disabled', dis);
      card.setAttribute('aria-disabled', String(dis));
      card.tabIndex = dis ? -1 : 0;
      card.classList.toggle('is-editing', Boolean(activeOptBase && activeOptBase.id === card.dataset.option));
    });
    $('choices').querySelectorAll('.option-edit-btn').forEach(btn => {
      btn.disabled = inputDisabled;
    });
    renderOptionEditBars();

    const advLabel = $('advanceLabel') || $('advance');
    const readerPv = activeReaderPreview();
    if (previewOn && readerPv) {
      const pvTotal = readerPv.messages.length;
      const pvRev = Math.min(pvTotal, readerPv.revealed || 0);
      const isRetainedErr = readerPv === retainedPreview && !isAct && ['failed', 'interrupted'].includes(readerPv.status);
      const isRetainedRev = readerPv === retainedPreview && readerPv.status === 'awaiting_review';
      const isRetainedResuming = readerPv === retainedPreview && isAct;
      $('playbackBar').hidden = false;
      $('advance').hidden = false;
      $('advance').disabled = Boolean(readerPv.liveCut);
      if (readerPv.liveCut) {
        advLabel.textContent = '打断已生效 · 正在切换至新回应…';
      } else if (pvRev < pvTotal) {
        advLabel.textContent = '继续';
      } else if (isRetainedErr) {
        advLabel.textContent = '本幕记录受阻 · 点此续接';
      } else if (isRetainedRev) {
        advLabel.textContent = '脉络待定 · 点此审阅裁夺';
      } else if (isRetainedResuming) {
        advLabel.textContent = waitingAtPreviewEnd
          ? '本幕已读毕 · 稍候自动展开抉择…'
          : '本幕已读毕 · 正在整理因果…';
      } else if (readerPv.stage === 'settling_retry') {
        advLabel.textContent = waitingAtPreviewEnd
          ? '本幕已读毕 · 细校后自动展开抉择…'
          : '本幕已读毕 · 正在细校细节…';
      } else {
        advLabel.textContent = waitingAtPreviewEnd
          ? '本幕已读毕 · 天平定格后自动展开抉择…'
          : '本幕已读毕 · 天平正在定格因果…';
      }
      $('playbackCount').textContent = pvRev + ' / ' + pvTotal;
      updatePlaybackPips({ segment_id: 'preview:' + readerPv.request_id, revealed: pvRev, total: pvTotal });
    } else {
      $('playbackBar').hidden = !hasSegment || ready;
      $('advance').hidden = !hasSegment || p.completed;
      $('advance').disabled = base;
      advLabel.textContent = progressing ? '记录进度中…'
        : !p?.revealed ? '幕启'
        : p.revealed < p.total ? '继续'
        : '落下抉择';
      $('playbackCount').textContent = hasSegment
        ? (p.completed ? '本段已读完' : p.revealed + ' / ' + p.total)
        : '';
      if (hasSegment) updatePlaybackPips(p);
    }
    syncBgSettleUI();

    $('voiceToggle').setAttribute('aria-pressed', String(cache.voice));
    $('voiceToggle').setAttribute('aria-label', cache.voice ? '关闭语音' : '开启语音');
    $('voiceToggle').title = cache.voice ? '语音已开（点击静音）' : '已静音（点击开启）';
    $('hudVoiceBtn').setAttribute('aria-pressed', String(cache.voice));
    $('hudVoiceWave').classList.toggle('is-speaking', isSpeaking && cache.voice);

    const needsAudioUnlock = audioStatus.includes('启用');
    $('replayVoice').hidden = !audioMessage || !needsAudioUnlock;
    $('replayVoice').textContent = needsAudioUnlock ? '启用语音' : '重听';
    $('audioStatus').textContent = audioStatus;

    $('begin').hidden = hasSegment || previewOn || !$('archiveRecovery').hidden;
    $('begin').disabled = base;
    if (!hasSegment) $('begin').textContent = rest ? '开始休息 · 免费' : '踏入此刻 · 继续剧情';

    $('refresh').disabled = posting || polling || progressing;
    const showRetry = ['failed', 'interrupted', 'cancelled'].includes(task?.status);
    $('retry').hidden = !showRetry;
    $('retry').disabled = base;
    $('retry').textContent = task?.has_stage1_checkpoint ? '续接记录（保留本幕）' : '重试';
    $('older').disabled = posting || polling || progressing;
    if ($('confirmNewGame')) $('confirmNewGame').disabled = archiveBlocked() || archiveBusy;
    if ($('rerollPrologueBtn')) $('rerollPrologueBtn').disabled = base || archiveBusy;
    if ($('saveSlotCreateBtn')) $('saveSlotCreateBtn').disabled = base || archiveBusy;
    const undoInfo = snapshot?.undo;
    const undoBtn = $('undoTurnBtn');
    if (undoBtn) {
      const canShowUndo = Boolean(undoInfo && undoInfo.available && hasSegment && ready);
      undoBtn.hidden = !canShowUndo;
      undoBtn.disabled = base || archiveBusy || !canShowUndo;
      if (canShowUndo) {
        const cnt = Number(undoInfo.count || 1);
        undoBtn.title = '撤回上一幕并切换干净窗口（还可连续撤回 ' + cnt + ' 步）';
      }
    }
    if ($('confirmUndoTurnBtn')) $('confirmUndoTurnBtn').disabled = base || archiveBusy;

    const showCheck = !!cache.pending;
    const showResend = !!cache.pending && missing && !mismatch;
    const showEdit = !!cache.pending && missing && !mismatch;
    $('checkPending').hidden = !showCheck;
    $('checkPending').disabled = posting || polling || progressing;
    $('resendPending').hidden = !showResend;
    $('resendPending').disabled = posting || polling || !online || isAct;
    $('editPending').hidden = !showEdit;
    $('editPending').disabled = posting || polling || !online;
    $('recoveryBox').hidden = !(showRetry || showCheck || showResend || showEdit);

    const showTaskPending = !previewOn && task && ['queued', 'generating', 'validating', 'awaiting_review', 'failed', 'interrupted'].includes(task.status);
    $('pending').textContent = cache.pending
      ? '待确认行动：' + cache.pending.action
      : showTaskPending
        ? '当前行动：' + task.action
        : '';
    $('pending').hidden = !$('pending').textContent;
    if (previewOn && !snapshot?.task?.refund && $('settlement')) {
      $('settlement').hidden = true;
    }

    const protoBad = online && ![2, 3].includes(snapshot?.interaction_protocol);
    const bridgeWarn = hasSegment && ready && online && !snapshot?.bridge_connected;
    const showStatusStrip = Boolean(
      (!previewOn && (isAct || task?.error)) || !online || error || cache.pending || protoBad || bridgeWarn || needsAudioUnlock
    );
    if ($('statusWrap')) $('statusWrap').hidden = !showStatusStrip;

    const queueIssue = queuedBridgeIssue(snapshot);
    $('status').classList.toggle('error', !!error || !!task?.error || !!queueIssue);
    const pvStage = hasPreview() ? streamPreview.stage : '';
    const activeStatusText = task?.status === 'awaiting_review'
      ? '天平察微 · 本幕脉络待你裁夺'
      : pvStage === 'thinking'
      ? '屏息酝酿 · 正在构思这一幕……'
      : pvStage === 'streaming'
        ? '执笔生景 · 已落笔 ' + streamPreview.messages.length + ' 句'
      : pvStage === 'settling_retry'
        ? '正在细致核对本幕因果与记忆……'
      : pvStage === 'settling'
        ? '这一幕已成 · 正在定格因果……'
      : task?.status === 'generating'
        ? '深渊天平 · 正在承接你的抉择……'
      : task?.status === 'validating'
        ? '正在定格记忆与本幕因果……'
      : queueIssue || '等待连接响应中……';
    $('status').textContent = error || (
      !online ? '正在重新步入现场，你的行动已安全保留……'
      : protoBad ? '请重启本地服务以更新最新剧场版本。'
      : cache.pending
        ? (mismatch ? '行动记录待核对，可在连接配置中查看详情。'
          : missing ? '上一次行动尚未送达，点下方按钮即可重发。'
          : '正在确认上一次行动……')
      : isAct ? activeStatusText
      : task?.error
      || (needsAudioUnlock ? '轻触右侧「启用语音」即可听读对白。'
      : bridgeWarn ? '抉择已就绪 · 请先在连接配置中开启连接。'
      : !hasSegment ? '幕布已备好，轻触下方按钮进入此刻现场。'
      : !p.completed ? '轻触屏幕继续阅读。'
      : rest ? '可以暂停、使用补给或继续休息。'
      : '此刻由你决定下一步。')
    );

    const bridge = snapshot?.bridge;
    const bridgeOnline = !!snapshot?.bridge_connected;
    const isAgy = isAgyBridgeMode(snapshot);
    const isOlderSemver = (cur, target) => {
      if (!cur || !target || cur === target) return false;
      const a = String(cur).split('.').map(n => parseInt(n, 10) || 0);
      const b = String(target).split('.').map(n => parseInt(n, 10) || 0);
      const len = Math.max(a.length, b.length);
      for (let i = 0; i < len; i++) {
        if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) < (b[i] || 0);
      }
      return false;
    };
    const pluginOutdated = !isAgy && !!(
      bridge?.plugin_version
      && bridge?.expected_plugin_version
      && isOlderSemver(bridge.plugin_version, bridge.expected_plugin_version)
    );
    for (const el of document.querySelectorAll('#connectionDialog .agy-only-block')) el.hidden = !isAgy;
    for (const el of document.querySelectorAll('#connectionDialog .operit-only-block')) el.hidden = isAgy;
    if ($('connectionEyebrow')) $('connectionEyebrow').textContent = isAgy ? 'Antigravity 独立引擎' : '本地服务';
    if ($('connectionTitle')) $('connectionTitle').textContent = isAgy ? '引擎与模型设置' : '连接与桥接';
    if ($('bridgeStart')) $('bridgeStart').textContent = isAgy ? '恢复接单' : '启动桥接';
    if ($('bridgeStop')) $('bridgeStop').textContent = isAgy ? '暂停接单' : '暂停桥接';
    if ($('connectionFooterHint')) {
      $('connectionFooterHint').textContent = isAgy
        ? '当前使用 Termux Antigravity 独立引擎（已脱离 Operit 2）；手机桌面点「深渊天平-一键启动 / 一键停止」单点启停，网页端修改配置会实时热重载。'
        : '保持 Operit 小窗可见；也可直接在 Operit 左侧插件栏打开「故事桥接」原生设置页，双端参数实时同步。';
    }
    $('bridgeDot')?.classList.toggle('is-online', bridgeOnline);
    $('bridgeInfo').textContent = (isAgy
      ? (bridgeOnline ? 'Antigravity 引擎已连接' : 'Antigravity 引擎未连接')
      : (bridgeOnline ? '桥接已连接' : '桥接未连接'))
      + (snapshot?.bridge_model ? ' · ' + snapshot.bridge_model.model_id : (isAgy && agyConfigCache?.primary?.model_id ? ' · ' + agyConfigCache.primary.model_id : ''))
      + (bridge?.plugin_version ? ' (v' + bridge.plugin_version + ')' : '')
      + (pluginOutdated ? ' · 有新版 v' + bridge.expected_plugin_version + ' 待在 Operit 导入' : '')
      + (bridge?.last_error ? ' · ' + bridge.last_error : '');
    const session = bridge?.session;
    const waiting = bridge?.control?.status === 'requested';
    const sessionBusy = posting || isAct || bridge?.busy || waiting || !bridge?.present || !session;
    const agyEditableBusy = posting || isAct || agyConfigBusy || bridge?.busy;
    const sessionPolicy = $('storySessionPolicy');
    if (sessionPolicy) {
      sessionPolicy.disabled = isAgy ? !!agyEditableBusy : !!sessionBusy;
      sessionPolicy.value = (isAgy && !bridge?.present ? agyConfigCache?.session?.policy : session?.policy) || 'continuous';
    }
    if ($('storySessionReset')) $('storySessionReset').disabled = !!sessionBusy;
    if ($('storyCleanupOldChats')) $('storyCleanupOldChats').disabled = !!sessionBusy;
    const autoDelSel = $('storyAutoDeleteOldChats');
    if (autoDelSel) {
      autoDelSel.disabled = !!sessionBusy;
      autoDelSel.value = bridge?.auto_delete_old_chats === false ? 'off' : 'on';
    }
    const maxTurnsSel = $('storyMaxTurns');
    const curMaxTurns = (isAgy && !bridge?.present && typeof agyConfigCache?.session?.max_turns === 'number')
      ? agyConfigCache.session.max_turns
      : (typeof session?.max_turns === 'number' && session.max_turns >= 2 ? session.max_turns : 10);
    if (maxTurnsSel) {
      const turnVal = String(curMaxTurns);
      if (!Array.from(maxTurnsSel.options).some(o => o.value === turnVal)) {
        const opt = document.createElement('option');
        opt.value = turnVal;
        opt.textContent = '每 ' + turnVal + ' 轮自动开干净新会话';
        maxTurnsSel.append(opt);
      }
      maxTurnsSel.disabled = isAgy ? !!agyEditableBusy : !!sessionBusy;
      maxTurnsSel.value = turnVal;
    }
    if ($('storySessionHelp')) {
      $('storySessionHelp').textContent = isAgy
        ? '重试沿用当前常驻 agy 会话；换场、撤回、修改 HTML 自定义规则或增删 .agent/rules/ 文件时会自动切换干净新会话并回收旧进程。'
        : '重试沿用当前会话；换场、撤回或满轮时新会话携带正式记忆，废弃旧窗可自动清理，绝不动个人聊天。';
    }
    const turnNote = typeof session?.turn_count === 'number'
      ? ' · 本会话 ' + session.turn_count + '/' + curMaxTurns + ' 轮'
      : '';
    const lc = bridge?.last_cleanup;
    const cleanupNote = (!isAgy && lc && typeof lc === 'object' && lc.at)
      ? (lc.error ? (' · 上次清理失败：' + lc.error) : (' · 上次清理 ' + (lc.deleted || 0) + ' 个旧窗'))
      : '';
    const upgradeNote = pluginOutdated
      ? ' · 请导入 scene_chat_dev/artifacts/故事桥接-continuous-' + bridge.expected_plugin_version + '.toolpkg'
      : '';
    if ($('storySessionStatus')) $('storySessionStatus').textContent = bridge?.control?.status === 'failed' ? bridge.control.error
      : waiting ? '正在应用设置…'
      : !session ? (isAgy ? '引擎未在线（离线修改会话策略与轮数仍会保存至本地配置，启动后生效）。' : '会话控制需要新版桥接与 Python 服务。')
      : (session.chat_id ? '当前会话 ' + session.chat_id.slice(0, 14) : '下次行动建立新会话')
        + turnNote
        + (session.reset_reason ? ' · ' + session.reset_reason : '')
        + cleanupNote
        + upgradeNote;

    const availModels = Array.isArray(bridge?.available_models) && bridge.available_models.length
      ? bridge.available_models
      : (isAgy ? AGY_FALLBACK_MODELS : []);
    const funcBindings = Array.isArray(bridge?.function_bindings) ? bridge.function_bindings : [];
    const bindingBySlot = new Map(funcBindings.map(b => [b.function_type, b]));
    const slotOptionText = slot => {
      const b = bindingBySlot.get(slot);
      const label = BRIDGE_SLOT_LABELS[slot] || slot;
      return label + ' → ' + (b && b.model_id ? b.model_id + ' (' + (b.provider_name || b.provider_id) + ')' : '未绑定');
    };
    const pairKey = (p, m) => (p && m ? p + '::' + m : '');
    const syncSelectOptions = (el, opts, curSig, selectedVal) => {
      const sig = JSON.stringify(opts);
      if (sig !== curSig) {
        el.textContent = '';
        for (const item of opts) {
          const opt = document.createElement('option');
          opt.value = item.value;
          opt.textContent = item.label;
          el.append(opt);
        }
      }
      if (selectedVal && Array.from(el.options).some(o => o.value === selectedVal)) {
        el.value = selectedVal;
      }
      return sig;
    };

    const hasCatalogApi = isAgy || typeof bridge?.primary_model_mode === 'string';
    const primaryTargetSel = $('storyPrimaryTarget');
    const primaryBindBtn = $('storyBindPrimaryBtn');
    if ($('storyPrimaryBadge')) $('storyPrimaryBadge').textContent = isAgy ? 'Antigravity CLI' : 'CHAT 槽';
    if ($('storyPrimaryTargetLabel')) {
      $('storyPrimaryTargetLabel').textContent = isAgy ? '切换 Antigravity 前景主模型' : '直接修改「CHAT」槽绑定的主模型';
    }
    if (primaryBindBtn) primaryBindBtn.textContent = isAgy ? '应用' : '绑定';
    if ($('storyPrimaryHint')) {
      $('storyPrimaryHint').textContent = isAgy
        ? '前景演播由 Termux 本地 Antigravity CLI 常驻流式会话直驱，剧场 HTML 主模型自定义规则实时生效。'
        : '原生自托管模式已剥离角色卡依赖，前景演播默认跟随 Operit 的 CHAT 功能槽（保存后同步更新全局 CHAT 槽；也可在 Operit 单聊输入框临时切模型）。';
    }
    if (primaryTargetSel) {
      const primaryOpts = availModels.length
        ? availModels.map(m => ({ value: pairKey(m.provider_id, m.model_id), label: isAgy ? m.model_id : (m.model_id + ' · ' + m.provider_name) }))
        : [{ value: '', label: hasCatalogApi ? '未检测到已配置模型' : '升级 v2.2.0 桥接插件后可改绑' }];
      const curChatBind = bindingBySlot.get('CHAT');
      const curChatPair = curChatBind
        ? pairKey(curChatBind.provider_id, curChatBind.model_id)
        : (snapshot?.bridge_model?.model_id
          ? pairKey(snapshot.bridge_model.provider_id, snapshot.bridge_model.model_id)
          : (isAgy && agyConfigCache?.primary?.model_id ? pairKey('antigravity', agyConfigCache.primary.model_id) : ''));
      const shouldResetPrimary = bridgePrimarySyncedKey !== curChatPair;
      bridgePrimaryTargetSig = syncSelectOptions(primaryTargetSel, primaryOpts, bridgePrimaryTargetSig, shouldResetPrimary ? curChatPair : '');
      if (shouldResetPrimary) bridgePrimarySyncedKey = curChatPair;
      primaryTargetSel.disabled = isAgy ? !!agyEditableBusy : (!!sessionBusy || !hasCatalogApi || !availModels.length);
      if (primaryBindBtn) primaryBindBtn.disabled = (isAgy ? !!agyEditableBusy : (!!sessionBusy || !hasCatalogApi || !availModels.length)) || !primaryTargetSel.value;
    }
    if (isAgy && agyConfigCache?.primary) {
      const prToggle = $('agyProjectRulesToggle');
      if (prToggle) {
        prToggle.value = agyConfigCache.primary.include_project_rules === false ? 'off' : 'on';
        prToggle.disabled = !!agyEditableBusy;
      }
      const chipsHost = $('agyProjectRulesChips');
      if (chipsHost) {
        const files = Array.isArray(agyConfigCache.primary.project_rules_files) ? agyConfigCache.primary.project_rules_files : [];
        const sig = (agyConfigCache.primary.include_project_rules === false ? '0:' : '1:') + files.join('|');
        if (chipsHost.dataset.sig !== sig) {
          chipsHost.dataset.sig = sig;
          chipsHost.textContent = '';
          if (agyConfigCache.primary.include_project_rules === false) {
            chipsHost.append(node('span', 'agy-rule-chip is-empty', '已关闭 .agent/rules/ 同步'));
          } else if (!files.length) {
            chipsHost.append(node('span', 'agy-rule-chip is-empty', '.agent/rules/ 当前无 .md 文件'));
          } else {
            chipsHost.append(node('span', 'agy-rule-chip is-empty', '当前自动读取：'));
            for (const fn of files) chipsHost.append(node('span', 'agy-rule-chip', fn));
          }
        }
      }
    }
    if ($('storyPrimaryStatus')) {
      const bm = snapshot?.bridge_model;
      if (isAgy) {
        const curMid = bm?.model_id || agyConfigCache?.primary?.model_id || 'gemini-4-neon-high';
        $('storyPrimaryStatus').textContent = bridge?.present
          ? '当前主模型：' + curMid + ' · Antigravity CLI（常驻流式）'
          : '已配置主模型：' + curMid + '（引擎未在线，启动「深渊天平-一键启动」后生效）';
      } else {
        $('storyPrimaryStatus').textContent = !bridge?.present ? '桥接未连接，请在 Operit 开启故事桥接。'
          : !hasCatalogApi ? '导入 v2.2.0 故事桥接插件后，可在此与 Operit 插件设置页双端切换主/副模型。'
          : bm ? '当前主模型：' + bm.model_id + ' · ' + bm.provider_name + '（CHAT 槽 · 原生自托管）'
          : '主模型未解析，请先在 Operit 绑定 CHAT 功能槽模型。';
      }
    }

    const dualSel = $('storyDualStage');
    const hasDualFlag = typeof bridge?.dual_stage === 'boolean';
    const isDual = isAgy ? true : (bridge?.dual_stage !== false);
    const agySettle = agyConfigCache?.settlement;
    if ($('storyDualBadge')) {
      $('storyDualBadge').textContent = isAgy
        ? (AGY_PROTOCOL_LABELS[agySettle?.protocol] || '独立 API 直连')
        : (isDual ? '双阶段流式' : '单阶段精简');
    }
    if (dualSel) {
      dualSel.disabled = !!sessionBusy || !hasDualFlag;
      dualSel.value = isDual ? 'dual' : 'single';
    }
    if ($('storySettlementControls')) $('storySettlementControls').hidden = !isDual;

    const settleSlot = bridge?.settlement_function_type || 'SUMMARY';
    const settleSlotSel = $('storySettlementSlot');
    if (!isAgy && settleSlotSel) {
      const slotOpts = Array.from(new Set([...BRIDGE_BASE_SLOTS, ...funcBindings.map(b => b.function_type)]))
        .map(slot => ({ value: slot, label: slotOptionText(slot) }));
      bridgeSettleSlotSig = syncSelectOptions(settleSlotSel, slotOpts, bridgeSettleSlotSig, settleSlot);
      settleSlotSel.disabled = !!sessionBusy || !hasDualFlag;
    }
    const bindModelSel = $('storyBindSlotModel');
    const bindBtn = $('storyBindSlotBtn');
    if (!isAgy && $('storyBindSlotLabel')) $('storyBindSlotLabel').textContent = '直接修改「' + settleSlot + '」槽绑定的模型';
    if (!isAgy && bindModelSel) {
      const modelOpts = availModels.length
        ? availModels.map(m => ({ value: pairKey(m.provider_id, m.model_id), label: m.model_id + ' · ' + m.provider_name }))
        : [{ value: '', label: hasCatalogApi ? '未检测到 Operit 已配置模型' : '升级 v2.1.0 桥接插件后可改绑' }];
      const curBinding = bindingBySlot.get(settleSlot);
      const curBindPair = curBinding ? pairKey(curBinding.provider_id, curBinding.model_id) : '';
      const syncMarker = settleSlot + '|' + curBindPair;
      const shouldResetVal = bridgeBindSyncedKey !== syncMarker;
      bridgeBindModelSig = syncSelectOptions(bindModelSel, modelOpts, bridgeBindModelSig, shouldResetVal ? curBindPair : '');
      if (shouldResetVal) bridgeBindSyncedKey = syncMarker;
      bindModelSel.disabled = !!sessionBusy || !hasCatalogApi || !availModels.length;
      if (bindBtn) bindBtn.disabled = !!sessionBusy || !hasCatalogApi || !availModels.length || !bindModelSel.value;
    }

    if (isAgy && agySettle) {
      const agyModelSel = $('agySettleAgyModel');
      if (agyModelSel) {
        const sOpts = availModels.map(m => ({ value: m.model_id, label: m.model_id }));
        const curAgySettleMid = agySettle.agy_model_id || 'gemini-4-carbon-low';
        agySettleModelSig = syncSelectOptions(agyModelSel, sOpts, agySettleModelSig, curAgySettleMid);
        agyModelSel.disabled = !!agyEditableBusy;
      }
      const cfgSig = JSON.stringify([
        agySettle.protocol, agySettle.agy_model_id, agySettle.base_url,
        agySettle.model_id, agySettle.api_key_masked, agySettle.thinking_mode
      ]);
      if (agyFormSyncedSig !== cfgSig) {
        agyFormSyncedSig = cfgSig;
        if ($('agySettleProtocol')) $('agySettleProtocol').value = agySettle.protocol || 'openai';
        if ($('agySettleAgyModel')) $('agySettleAgyModel').value = agySettle.agy_model_id || 'gemini-4-carbon-low';
        if ($('agySettleBaseUrl')) $('agySettleBaseUrl').value = agySettle.base_url || '';
        if ($('agySettleModelId')) $('agySettleModelId').value = agySettle.model_id || '';
        if ($('agySettleApiKey')) {
          $('agySettleApiKey').placeholder = agySettle.api_key_configured
            ? '已保存：' + agySettle.api_key_masked + '（留空保持不变）'
            : '请输入副模型 API Key';
        }
      }
      const selectedProto = $('agySettleProtocol')?.value || agySettle.protocol || 'openai';
      const isSettleAgyProto = selectedProto === 'antigravity';
      if ($('agySettleAgyFields')) $('agySettleAgyFields').hidden = !isSettleAgyProto;
      if ($('agySettleApiFields')) $('agySettleApiFields').hidden = isSettleAgyProto;
      for (const id of ['agySettleProtocol', 'agySettleAgyModel', 'agySettleBaseUrl', 'agySettleModelId', 'agySettleApiKey', 'agySaveSettleBtn', 'agyTestSettleBtn', 'agyFusionTarget', 'agyVdProvider', 'agyVdAgyModel', 'agyVdProtocol', 'agyVdBaseUrl', 'agyVdModelId', 'agyVdApiKey', 'agySaveVdBtn']) {
        if ($(id)) $(id).disabled = !!agyEditableBusy;
      }
      if ($('agyFusionTarget')) {
        $('agyFusionTarget').value = agyConfigCache?.fusion?.target === 'primary' ? 'primary' : 'secondary';
      }
      const agyVd = agyConfigCache?.voice_director;
      if (agyVd) {
        const vdAgySel = $('agyVdAgyModel');
        if (vdAgySel) {
          const sOpts = availModels.map(m => ({ value: m.model_id, label: m.model_id }));
          const curVdAgyMid = agyVd.agy_model_id || 'gemini-4-carbon-low';
          agyVdModelSig = syncSelectOptions(vdAgySel, sOpts, agyVdModelSig, curVdAgyMid);
          vdAgySel.disabled = !!agyEditableBusy;
        }
        const vdSig = JSON.stringify([
          agyVd.provider, agyVd.agy_model_id, agyVd.protocol,
          agyVd.base_url, agyVd.model_id, agyVd.api_key_masked
        ]);
        if (agyVdFormSyncedSig !== vdSig) {
          agyVdFormSyncedSig = vdSig;
          if ($('agyVdProvider')) $('agyVdProvider').value = agyVd.provider || 'follow_settlement';
          if ($('agyVdAgyModel')) $('agyVdAgyModel').value = agyVd.agy_model_id || 'gemini-4-carbon-low';
          if ($('agyVdProtocol')) $('agyVdProtocol').value = agyVd.protocol || 'openai';
          if ($('agyVdBaseUrl')) $('agyVdBaseUrl').value = agyVd.base_url || '';
          if ($('agyVdModelId')) $('agyVdModelId').value = agyVd.model_id || '';
          if ($('agyVdApiKey')) {
            $('agyVdApiKey').placeholder = agyVd.api_key_configured
              ? '已保存：' + agyVd.api_key_masked + '（留空保持不变）'
              : '输入新的 API Key（留空保持不变）';
          }
        }
        const selVdProv = $('agyVdProvider')?.value || agyVd.provider || 'follow_settlement';
        if ($('agyVdAgyFields')) $('agyVdAgyFields').hidden = selVdProv !== 'antigravity';
        if ($('agyVdApiFields')) $('agyVdApiFields').hidden = selVdProv !== 'custom_api';
        if ($('agyVdStatus')) {
          const modeLbl = agyVd.mode === 'always' ? '全开' : (agyVd.mode === 'smart' ? '智能按需' : '已关闭（默认）');
          const chLbl = agyVd.channel_ready
            ? (agyVd.channel_kind === 'antigravity'
              ? '通道就绪 · Antigravity (' + (agyVd.channel_model_id || 'gemini-4-carbon-low') + ' · 消耗额外反重力额度)'
              : '通道就绪 · 外部极速 API (' + (agyVd.channel_model_id || '未命名') + ' · 0 反重力消耗)')
            : ('通道待配置：' + (agyVd.channel_reason || '请先填写外部 API'));
          $('agyVdStatus').textContent = '当前开关：' + modeLbl + ' · ' + chLbl;
        }
      }
    }

    const settleThinkMode = isAgy
      ? (['auto', 'off', 'on'].includes(agySettle?.thinking_mode)
        ? agySettle.thinking_mode
        : (['auto', 'off', 'on'].includes(bridge?.settlement_thinking_mode) ? bridge.settlement_thinking_mode : 'auto'))
      : (['auto', 'off', 'on'].includes(bridge?.settlement_thinking_mode)
        ? bridge.settlement_thinking_mode
        : (bridge?.settlement_thinking ? 'on' : 'auto'));
    const thinkSel = $('storySettlementThinkingMode');
    if (thinkSel) {
      thinkSel.value = settleThinkMode;
      thinkSel.disabled = isAgy ? !!agyEditableBusy : (!!sessionBusy || !hasCatalogApi);
    }
    if ($('storySettlementThinkHint')) {
      const selProto = $('agySettleProtocol')?.value || agySettle?.protocol || 'openai';
      $('storySettlementThinkHint').textContent = isAgy
        ? (selProto === 'antigravity'
          ? '选「智能自适应」时首轮按所选档位极速结算，遇退回重试自动升一档（如 low→medium）纠偏；HTML 副模型自定义规则同步生效。'
          : '首轮默认免思考极速结算，遇校验失败重试自动提权开启思考；剧场 HTML 副模型自定义规则同步生效。')
        : 'Operit 2 接口仅提供思考开关；若需细调思考深度可在 Operit 模型参数页配置。';
    }

    const settleEl = $('storySettlementStatus');
    if (settleEl) {
      if (isAgy) {
        const curProto = agySettle?.protocol || 'openai';
        const isAgyS = curProto === 'antigravity';
        const smId = isAgyS
          ? (agySettle?.agy_model_id || bridge?.settlement_model?.model_id || 'gemini-4-carbon-low')
          : (agySettle?.model_id || bridge?.settlement_model?.model_id || '');
        const protoLbl = AGY_PROTOCOL_LABELS[curProto] || 'OpenAI 兼容';
        const thinkLabel = settleThinkMode === 'auto' ? '·智能思考' : settleThinkMode === 'on' ? '·深度思考' : '·非思考';
        settleEl.textContent = isAgyS
          ? '当前副模型（' + protoLbl + thinkLabel + '）：' + smId + ' · 本机直驱免 API Key'
          : (smId
            ? '当前副模型（' + protoLbl + thinkLabel + '）：' + smId + (agySettle?.api_key_configured ? ' · 密钥已保存' : ' · ⚠️ 未填 API Key')
            : '尚未填写副模型 ID 与 API Key，请在上方配置（或切为 Antigravity CLI）后点「保存副模型配置」。');
      } else if (!bridge?.present) settleEl.textContent = '桥接未连接，请在 Operit 开启故事桥接。';
      else if (!hasDualFlag) settleEl.textContent = '导入 v2.1.4 故事桥接插件后可启用双阶段流式与副模型后台结算。';
      else if (!isDual) settleEl.textContent = '当前使用单阶段精简模式（v2 前缀缓存，单次返回完整 JSON）。';
      else {
        const sm = bridge.settlement_model;
        const thinkLabel = settleThinkMode === 'auto' ? '·智能思考' : settleThinkMode === 'on' ? '·深度思考' : '·非思考';
        settleEl.textContent = '当前副模型(' + settleSlot + thinkLabel + ')：'
          + (sm ? sm.model_id + ' · ' + sm.provider_name : '未绑定')
          + (bridge.settlement_fallback ? '（未单独绑定，已自动回退主功能槽）' : '');
      }
    }

    renderAgyQuotaUi(isAgy);
    updateHudVitals();
    updateStageCurtain();
    if ($('worldDialog')?.open) renderWorld(false);
  }

  function showPortrait(name, file = '') {
    if (!hasCharacterPortrait(name)) {
      openGazeLens(name, { isHold: false });
      return;
    }
    const dlg = $('portraitDialog');
    const wasOpen = Boolean(dlg?.open);
    const prevName = portraitName;
    const meta = CHAR_META[name] || { role: '' };
    const slots = getCharacterSlots(name);
    const requestedSlot = file ? String(file).replace(/\.[a-z0-9]+$/i, '') : '';
    const resolved = resolveCharacterAsset(name, requestedSlot ? { slot: requestedSlot } : {});
    const activeSlot = resolved?.slot || Object.keys(slots)[0] || 'into';
    const targetSrc = resolved?.url || slots[activeSlot] || image(name, 'into.png');

    portraitName = name;
    $('portraitName').textContent = name;
    $('portraitRole').textContent = [meta.role, resolved?.label].filter(Boolean).join(' · ');
    const img = $('portrait');
    const loader = $('portraitLoader');
    img.classList.remove('is-loaded');
    loader.classList.remove('is-done');
    img.onload = () => {
      img.classList.add('is-loaded');
      loader.classList.add('is-done');
    };
    img.onerror = () => {
      loader.classList.add('is-done');
    };
    img.src = targetSrc;
    img.alt = name + '立绘';
    if (img.complete && img.naturalWidth) {
      img.classList.add('is-loaded');
      loader.classList.add('is-done');
    }

    const outfitsEl = $('portraitOutfits');
    if (outfitsEl) {
      const ordered = VISUAL_SLOT_ORDER.filter(k => slots[k]);
      for (const k of Object.keys(slots)) {
        if (!ordered.includes(k)) ordered.push(k);
      }
      outfitsEl.replaceChildren(...ordered.map(slotKey => {
        const b = node('button', '', VISUAL_SLOT_LABELS[slotKey] || slotKey);
        b.type = 'button';
        b.dataset.file = slotKey;
        b.setAttribute('aria-pressed', String(slotKey === activeSlot));
        b.onclick = () => { haptic(8); showPortrait(name, slotKey); };
        return b;
      }));
    }
    syncGreetingButtonsUI();
    if (!wasOpen && dlg) openSheetDialog(dlg);
    if (!wasOpen || prevName !== name) {
      if (prevName && prevName !== name) stopCharGreeting();
      playCharGreeting(name, { manual: false });
    }
  }

  function ensureAmbientPlayers() {
    if (ambientPlayers) return ambientPlayers;
    const mk = () => {
      const a = new Audio();
      a.loop = true;
      a.preload = 'auto';
      a.volume = 0;
      return a;
    };
    ambientPlayers = [mk(), mk()];
    return ambientPlayers;
  }

  async function loadAudioAssets(force = false) {
    if (audioAssetsLoaded && !force) return audioAssets;
    if (typeof VoiceClient.getAudioAssets !== 'function') return audioAssets;
    try {
      const res = await VoiceClient.getAudioAssets();
      if (res && typeof res === 'object') {
        audioAssets = {
          ambient: res.ambient && typeof res.ambient === 'object' ? res.ambient : {},
          greetings: res.greetings && typeof res.greetings === 'object' ? res.greetings : {}
        };
        audioAssetsLoaded = true;
        syncAmbientSoundscape();
        syncGreetingButtonsUI();
        if ($('worldDialog')?.open && (activeHubTab === 'roster' || activeHubTab === 'system')) {
          renderWorld(true);
        }
      }
    } catch (_) {}
    return audioAssets;
  }

  function ambientTargetVolume() {
    const base = Math.max(0.05, Math.min(0.85, Number(prefs.ambientVolume) || 0.32));
    return ambientDucked ? +(base * 0.28).toFixed(3) : +base.toFixed(3);
  }

  function ambientSlotOf(key) {
    return String(key || '').replace(/[_-]?\d+$/, '');
  }

  function ambientVariantKeys(slot) {
    return Object.keys(audioAssets?.ambient || {}).filter(k => ambientSlotOf(k) === slot).sort();
  }

  // 选槽位（不含变体）：标题页 > 警惕 > 亲密 > 地点/时段场景 > 单女主主题 > 默认；缺文件沿回退链降级，绝不落到提示音或主题等非底曲。
  function chooseAmbientSlot(w = snapshot?.world) {
    const avail = audioAssets?.ambient || {};
    if (!Object.keys(avail).length) return '';
    const has = slot => ambientVariantKeys(slot).length > 0;
    const pick = list => list.find(has) || [...AMBIENT_CATALOG.scene.slots, ...AMBIENT_CATALOG.mood.slots].find(has) || '';
    if (document.body?.classList.contains('mode-empty')) {
      return pick(['title_theme', 'calm_home', 'rain_night']);
    }
    const mood = deriveAtmosphereMood(w);
    if (mood === 'vigilance') {
      if (peakVigilance(w) >= 80) return pick(['tension_peak', 'tension_stealth', 'rain_night', 'calm_home']);
      return pick(['tension_stealth', 'rain_night', 'calm_home']);
    }
    if (mood === 'intimate') {
      const cast = w?.cast || [];
      const panels = parsePanels(w?.panels || []);
      // 实质亲密进行中不因 scene_active 并入的 afterglow 提前切余韵，仅耗竭才切；收束后再看余韵痕迹
      const sceneActive = Boolean(w?.intimate?.scene_active);
      const isAftermath = cast.some(name => {
        if (!PEOPLE.includes(name)) return false;
        const cues = deriveHeroineMindCues(w, name);
        const stam = panels[name]?.stats?.['体力']?.num;
        const exhausted = Number.isFinite(stam) && stam <= 15;
        return exhausted || (!sceneActive && Boolean(cues.afterglow));
      });
      if (isAftermath) {
        return pick(['aftermath_quiet', 'intimate_warm', 'rain_night', 'calm_home']);
      }
      return pick(['intimate_warm', 'rain_night', 'calm_home']);
    }
    const tod = timeOfDay(w?.progression?.runtime?.clock?.time || '').phase;
    const loc = getActiveStageContext(w).location || '';
    const isNightish = tod === 'night' || tod === 'dusk';
    if (loc === '公司') return pick(['office_pressure', 'calm_home']);
    if (loc === '工作室') return pick(['studio_turpentine', 'calm_home']);
    if (loc === '大学' && tod !== 'night') return pick(['campus_day', 'calm_home']);
    if (loc === '市中心顶层公寓' && isNightish) return pick(['penthouse_night', 'rain_night', 'calm_home']);
    const isRainScene = /雨/.test(String(w?.prologue?.title || '') + String(w?.intimate?.sub_location || ''));
    if (isNightish || isRainScene) return pick(['rain_night', 'calm_home']);
    if (tod === 'dawn') return pick(['dawn_soft', 'calm_home']);
    const heroines = (w?.cast || []).filter(name => PEOPLE.includes(name));
    if (heroines.length === 1) return pick([AMBIENT_HEROINE_THEME[heroines[0]], 'calm_home']);
    return pick(['calm_home', 'rain_night']);
  }

  // 槽位内变体：同一槽位持续期间固定一首，换槽位时再随机并避开该槽位上次所选。
  function resolveAmbientVariant(slot) {
    if (!slot) return '';
    const keys = ambientVariantKeys(slot);
    if (!keys.length) return '';
    if (ambientSlotPick.slot === slot && keys.includes(ambientSlotPick.key)) return ambientSlotPick.key;
    const last = ambientLastVariant[slot];
    const pool = keys.length > 1 && last ? keys.filter(k => k !== last) : keys;
    const key = pool[Math.floor(Math.random() * pool.length)];
    ambientSlotPick = { slot, key };
    ambientLastVariant[slot] = key;
    return key;
  }

  function chooseAmbientTrackKey(w = snapshot?.world) {
    return resolveAmbientVariant(chooseAmbientSlot(w));
  }

  function stopAmbientStinger() {
    if (ambientStingerStopTimer) { clearTimeout(ambientStingerStopTimer); ambientStingerStopTimer = null; }
    if (ambientStingerEl) {
      try { ambientStingerEl.pause(); } catch (_) {}
    }
  }

  // 一次性提示音：叠在底曲之上，15 秒冷却，最长 12 秒并在末段淡出，避免盖过台词。
  function playAmbientStinger(slot) {
    if (!prefs.ambientAudio || document.hidden || !gesture) return;
    if (document.body?.classList.contains('mode-empty')) return;
    const now = Date.now();
    if (now - ambientStingerAt < 15000) return;
    const keys = ambientVariantKeys(slot);
    if (!keys.length) return;
    const key = keys[Math.floor(Math.random() * keys.length)];
    ambientStingerAt = now;
    stopAmbientStinger();
    if (!ambientStingerEl) {
      ambientStingerEl = new Audio();
      ambientStingerEl.preload = 'auto';
    }
    const el = ambientStingerEl;
    const vol = Math.max(0.1, Math.min(0.7, ambientTargetVolume() * 1.6));
    el.src = audioAssets.ambient[key];
    el.volume = vol;
    const pr = el.play();
    if (pr?.catch) pr.catch(() => {});
    ambientStingerStopTimer = setTimeout(() => {
      ambientStingerStopTimer = null;
      const t0 = performance.now();
      const fade = t => {
        const p = Math.min(1, (t - t0) / 1200);
        el.volume = Math.max(0, vol * (1 - p));
        if (p < 1) requestAnimationFrame(fade);
        else { try { el.pause(); } catch (_) {} }
      };
      requestAnimationFrame(fade);
    }, 10800);
  }

  // 提示音触发：仅在警惕心绪发生跃迁时（进入警惕或峰值首次跨 80 → alert；脱离警惕 → resolve）。stinger_reveal 暂无可靠触发信号，已录入预留。
  function trackAmbientStingers(w) {
    if (!w) return;
    const mood = deriveAtmosphereMood(w);
    const peak = peakVigilance(w);
    const prev = ambientEvtPrev;
    ambientEvtPrev = { mood, peak };
    if (!prev) return;
    if (mood === 'vigilance' && (prev.mood !== 'vigilance' || (peak >= 80 && prev.peak < 80))) {
      playAmbientStinger('stinger_alert');
    } else if (prev.mood === 'vigilance' && mood !== 'vigilance') {
      playAmbientStinger('stinger_resolve');
    }
  }

  function rampAmbientVolumes(activeEl, inactiveEl, targetActive, durationMs = 900) {
    if (ambientFadeRaf) cancelAnimationFrame(ambientFadeRaf);
    const startActive = activeEl ? activeEl.volume : 0;
    const startInactive = inactiveEl ? inactiveEl.volume : 0;
    const t0 = performance.now();
    const step = now => {
      const p = durationMs <= 0 ? 1 : Math.min(1, (now - t0) / durationMs);
      if (activeEl) activeEl.volume = Math.max(0, Math.min(1, startActive + (targetActive - startActive) * p));
      if (inactiveEl) inactiveEl.volume = Math.max(0, Math.min(1, startInactive * (1 - p)));
      if (p < 1) {
        ambientFadeRaf = requestAnimationFrame(step);
      } else {
        ambientFadeRaf = 0;
        if (inactiveEl && inactiveEl.volume <= 0.005) {
          inactiveEl.pause();
          inactiveEl.volume = 0;
        }
      }
    };
    ambientFadeRaf = requestAnimationFrame(step);
  }

  function pauseAmbient() {
    stopAmbientStinger();
    if (ambientFadeRaf) { cancelAnimationFrame(ambientFadeRaf); ambientFadeRaf = 0; }
    if (ambientDuckTimer) { clearTimeout(ambientDuckTimer); ambientDuckTimer = null; }
    ambientDucked = false;
    if (!ambientPlayers) return;
    for (const p of ambientPlayers) {
      try { p.pause(); } catch (_) {}
      p.volume = 0;
    }
  }

  function syncAmbientSoundscape() {
    trackAmbientStingers(snapshot?.world);
    if (!prefs.ambientAudio || document.hidden || !gesture) {
      pauseAmbient();
      return;
    }
    const desiredKey = chooseAmbientTrackKey(snapshot?.world);
    const desiredUrl = desiredKey ? audioAssets.ambient[desiredKey] : '';
    if (!desiredUrl) {
      pauseAmbient();
      return;
    }
    const players = ensureAmbientPlayers();
    const cur = players[ambientActiveIdx];
    const targetVol = ambientTargetVolume();
    if (ambientTrackKey === desiredKey && cur.dataset.trackKey === desiredKey) {
      if (cur.paused) {
        cur.volume = 0;
        const pr = cur.play();
        if (pr?.catch) pr.catch(() => {});
      }
      rampAmbientVolumes(cur, players[1 - ambientActiveIdx], targetVol, 420);
      return;
    }
    const nextIdx = 1 - ambientActiveIdx;
    const next = players[nextIdx];
    const prev = cur;
    ambientActiveIdx = nextIdx;
    ambientTrackKey = desiredKey;
    next.dataset.trackKey = desiredKey;
    next.src = desiredUrl;
    next.volume = 0;
    const pr = next.play();
    if (pr?.catch) pr.catch(() => {});
    rampAmbientVolumes(next, prev, targetVol, 1150);
  }

  function duckAmbient(speakingNow) {
    if (ambientDuckTimer) { clearTimeout(ambientDuckTimer); ambientDuckTimer = null; }
    if (!speakingNow && !isSpeaking && !isGreetingSpeaking) {
      if (!prefs.ambientAudio || !ambientPlayers || document.hidden || !gesture) {
        ambientDucked = false;
        return;
      }
    }
    if (!prefs.ambientAudio || !ambientPlayers || document.hidden || !gesture) return;
    const cur = ambientPlayers[ambientActiveIdx];
    if (!cur || cur.paused) return;
    if (speakingNow) {
      ambientDucked = true;
      rampAmbientVolumes(cur, ambientPlayers[1 - ambientActiveIdx], ambientTargetVolume(), 240);
    } else {
      ambientDuckTimer = setTimeout(() => {
        ambientDuckTimer = null;
        ambientDucked = false;
        if (!isSpeaking && !isGreetingSpeaking && prefs.ambientAudio && !document.hidden && ambientPlayers) {
          const active = ambientPlayers[ambientActiveIdx];
          if (active && !active.paused) {
            rampAmbientVolumes(active, ambientPlayers[1 - ambientActiveIdx], ambientTargetVolume(), 520);
          }
        }
      }, 420);
    }
  }

  function isGreetingNightClock(timeStr) {
    const m = /^(\d{1,2}):(\d{2})$/.exec(String(timeStr || ''));
    if (!m) return false;
    const h = Number(m[1]);
    return h >= 22 || h < 5;
  }

  function getGreetingBuckets(name) {
    const raw = audioAssets?.greetings?.[name];
    return raw && typeof raw === 'object' ? raw : null;
  }

  function countGreetingClips(name) {
    const b = getGreetingBuckets(name);
    if (!b) return 0;
    let total = 0;
    for (const k of ['s1', 's2', 's3', 'night', 'default']) {
      if (Array.isArray(b[k])) total += b[k].length;
    }
    return total;
  }

  function countAllGreetingClips() {
    const map = audioAssets?.greetings || {};
    let total = 0;
    for (const name of Object.keys(map)) total += countGreetingClips(name);
    return total;
  }

  function hasGreetingClips(name) {
    return countGreetingClips(name) > 0;
  }

  function resolveGreetingStage(name, w = snapshot?.world) {
    const panels = parsePanels(w?.panels || []);
    const stats = panels?.[name]?.stats || {};
    const numOr = (v, fallback) => (v !== null && v !== undefined && Number.isFinite(Number(v)) ? Number(v) : fallback);
    const shame = numOr(stats['羞耻']?.num, 100);
    const dep = numOr(stats['堕落']?.num, 0);
    const aff = numOr(stats['好感']?.num, 0);
    const desire = numOr(stats['欲望']?.num, 0);
    const intl = w?.intimate && typeof w.intimate === 'object' ? w.intimate : {};
    const intlActive = Boolean(intl.scene_active || w?.progression?.intimate_mode);
    const wet = numOr(intl?.wetness?.[name], 0);
    const resentment = numOr(w?.npc_mind?.[name]?.resentment, 0);
    const coyFloors = { '沈知韫': 65, '苏婉青': 45, '徐念薇': 42 };
    const coyFloor = coyFloors[name] ?? 65;
    const coyUnlock = (
      resentment < 30
      && aff >= coyFloor
      && (
        (shame < 90 && desire >= 30)
        || desire >= 55
        || (intlActive && desire >= 45)
        || (desire >= 45 && wet >= 40)
      )
    );
    if (dep >= 35 || shame < 45) return 's3';
    if (
      (shame >= 75 && dep < 15 && !coyUnlock)
      || (shame >= 70 && dep < 15 && desire < 30 && aff < coyFloor)
    ) {
      return 's1';
    }
    return 's2';
  }

  function pickGreetingClip(name, { world = snapshot?.world, randomFn = Math.random } = {}) {
    const buckets = getGreetingBuckets(name);
    if (!buckets) return null;
    const stage = resolveGreetingStage(name, world);
    const orderMap = {
      s3: ['s3', 's2', 's1', 'default', 'night'],
      s2: ['s2', 's1', 'default', 's3', 'night'],
      s1: ['s1', 'default', 's2', 's3', 'night']
    };
    const order = [...(orderMap[stage] || orderMap.s1)];
    const nightClips = Array.isArray(buckets.night) ? buckets.night : [];
    const clockTime = world?.progression?.runtime?.clock?.time || '';
    if (nightClips.length > 0 && isGreetingNightClock(clockTime) && randomFn() < 0.35) {
      const idx = order.indexOf('night');
      if (idx >= 0) order.splice(idx, 1);
      order.unshift('night');
    }
    let pool = [];
    for (const key of order) {
      const list = Array.isArray(buckets[key]) ? buckets[key].filter(it => it && it.url) : [];
      if (list.length > 0) {
        pool = list;
        break;
      }
    }
    if (!pool.length) return null;
    const prevUrl = greetingLastUrl[name] || '';
    const candidates = pool.length > 1 && prevUrl
      ? pool.filter(it => it.url !== prevUrl)
      : pool;
    const pickPool = candidates.length ? candidates : pool;
    const picked = pickPool[Math.floor(Math.max(0, Math.min(0.999999, randomFn())) * pickPool.length)];
    return picked || pickPool[0];
  }

  function syncGreetingButtonsUI() {
    document.querySelectorAll('.greeting-voice-btn[data-greeting-char]').forEach(btn => {
      const who = btn.dataset.greetingChar || '';
      const active = isGreetingSpeaking && greetingSpeaker === who;
      btn.classList.toggle('is-playing', active);
      btn.setAttribute('aria-pressed', String(active));
      const lbl = btn.querySelector('.greeting-voice-label');
      if (lbl) lbl.textContent = active ? '播音中' : '听一声';
    });
    const pBtn = $('portraitVoiceBtn');
    if (pBtn) {
      const show = Boolean(portraitName && hasGreetingClips(portraitName));
      pBtn.hidden = !show;
      const active = show && isGreetingSpeaking && greetingSpeaker === portraitName;
      pBtn.classList.toggle('is-playing', active);
      pBtn.setAttribute('aria-pressed', String(active));
      const lbl = pBtn.querySelector('.portrait-voice-label');
      if (lbl) lbl.textContent = active ? '播音中' : '听一声';
    }
  }

  function ensureGreetingPlayer() {
    if (greetingAudio) return greetingAudio;
    const a = new Audio();
    a.preload = 'auto';
    greetingAudio = a;
    return greetingAudio;
  }

  function stopCharGreeting({ resumeAmbient = true } = {}) {
    greetingSerial++;
    const wasPlaying = isGreetingSpeaking;
    isGreetingSpeaking = false;
    greetingSpeaker = '';
    if (greetingAudio) {
      try {
        greetingAudio.onended = null;
        greetingAudio.onerror = null;
        greetingAudio.pause();
        greetingAudio.removeAttribute('src');
        greetingAudio.load();
      } catch (_) {}
    }
    syncGreetingButtonsUI();
    if (resumeAmbient && wasPlaying && !isSpeaking) {
      duckAmbient(false);
    }
  }

  function playCharGreeting(name, { manual = false } = {}) {
    if (!name || document.hidden || !hasGreetingClips(name)) return false;
    if (manual && isGreetingSpeaking && greetingSpeaker === name) {
      stopCharGreeting();
      return false;
    }
    if (!manual) {
      if (!cache.voice || !prefs.charGreetings || isSpeaking) return false;
      const lastAt = greetingLastPlayedAt[name] || 0;
      if (Date.now() - lastAt < GREETING_COOLDOWN_MS) return false;
    } else if (isSpeaking) {
      stopVoice();
    }
    const clip = pickGreetingClip(name);
    if (!clip || !clip.url) return false;
    stopCharGreeting({ resumeAmbient: false });
    const serial = greetingSerial;
    const player = ensureGreetingPlayer();
    player.volume = Math.max(0.2, Math.min(1, Number(prefs.charGreetingVolume) || 0.9));
    greetingLastUrl[name] = clip.url;
    if (!manual) greetingLastPlayedAt[name] = Date.now();
    isGreetingSpeaking = true;
    greetingSpeaker = name;
    duckAmbient(true);
    syncGreetingButtonsUI();
    const finish = () => {
      if (serial !== greetingSerial) return;
      isGreetingSpeaking = false;
      greetingSpeaker = '';
      syncGreetingButtonsUI();
      if (!isSpeaking) duckAmbient(false);
    };
    player.onended = finish;
    player.onerror = finish;
    player.src = clip.url;
    try {
      const pr = player.play();
      if (pr && typeof pr.catch === 'function') {
        pr.catch(() => {
          if (serial === greetingSerial) finish();
        });
      }
    } catch (_) {
      finish();
      return false;
    }
    return true;
  }

  const VOICE_PEAK_TAG_RE = /<whisper>|\[(?:[^\]\r\n]*(?:shaky|trembl|crack|chok|sob|breathless|breathy|pant|moan|groan|whimper|plead|gasp|ragged|muffled|破音|哽咽|哭腔|发颤|喘息|气喘|娇喘|呻吟|低吟|呜咽|哭喘|带喘|抽气)[^\]\r\n]*)\]/i;
  const VOICE_TENSION_TAG_RE = /<whisper>|<soft>|<forceful>|<fast>|[｛{][^｜|}\r\n]+[｜|][^｝}\r\n]+[｝}]|\[(?:[^\]\r\n]*(?:sharp|cutting|sarcas|deadpan|amused|playful|fluster|caught off guard|cover up|defensive|shaky|trembl|crack|husky|whisper|breathless|breathy|pant|moan|groan|whimper|chok|sob|plead|gasp|ragged|muffled|dangerously|voice drops|耳语|气音|气声|喘|呻吟|低吟|呜咽|轻哼|颤|沙哑|发紧|发虚|发涩|破音|冷锋|嘲讽|慌乱|打岔|哽咽)[^\]\r\n]*)\]/i;

  const ACTION_CUE_RE = /(呼吸|气息|喉|耳根|耳朵|发红|泛红|泛粉|脚趾|蜷|僵|抽|颤|攥|抓紧|别过脸|移开|避开|咬唇|压低|轻笑|笑意|冷意|瞪|愣|停在|缩|烫|咽|叹|眉|眼尾|指节|指尖)/g;

  function cleanTtsHintText(raw) {
    return String(raw || '')
      .replace(/[｛{]([^｜|}\r\n]+)[｜|][^｝}\r\n]+[｝}]/g, '$1')
      .replace(/\[[^\]\r\n]{1,180}\]/g, '')
      .replace(/<\/?[a-zA-Z0-9_-]{1,24}>/g, '')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function trimTtsHintClause(text, maxLen) {
    const s = String(text || '').trim();
    if (s.length <= maxLen) return s;
    const sub = s.slice(0, maxLen);
    for (const sep of ['，', ',', '、', '；', ';']) {
      const pos = sub.lastIndexOf(sep);
      if (pos >= 14) return sub.slice(0, pos).trim();
    }
    return sub.trim();
  }

  function findAdjacentActionHint(messages, index, speaker) {
    if (!Array.isArray(messages) || !speaker || index <= 0) return '';
    for (let j = index - 1; j >= Math.max(0, index - 2); j--) {
      const prev = messages[j];
      if (!prev || typeof prev !== 'object') continue;
      const pKind = prev.kind;
      const pWho = String(prev.speaker || '').trim();
      if (pKind === 'action' && pWho === speaker) {
        const cleaned = cleanTtsHintText(prev.text);
        if (cleaned.length <= 32) return cleaned;
        const sents = cleaned.split(/[。！？!?]+/).map(s => s.trim()).filter(Boolean);
        let bestSent = '';
        let bestScore = 0;
        for (const sent of sents) {
          const hits = sent.match(ACTION_CUE_RE);
          const score = hits ? hits.length : 0;
          if (score > 0 && score >= bestScore) {
            bestScore = score;
            bestSent = sent;
          }
        }
        return trimTtsHintClause(bestSent || cleaned, 32);
      }
      if (pKind === 'dialogue' || (pKind === 'action' && pWho && pWho !== speaker)) break;
    }
    return '';
  }

  function withContextHint(m, messages, index) {
    if (!m || m.kind !== 'dialogue' || !VOICED_SPEAKERS.has(m.speaker)) return m;
    const hint = m.context_hint || findAdjacentActionHint(messages, index, m.speaker);
    if (!hint && !m.subtext_hint) return m;
    if (hint === m.context_hint && !m.subtext_hint) return m;
    const next = { ...m };
    delete next.subtext_hint;
    if (hint) next.context_hint = hint;
    return next;
  }

  function computeProsodyMod(m, who) {
    if (!m || m.kind !== 'dialogue' || !VOICED_SPEAKERS.has(who)) return null;
    const w = snapshot?.world;
    const panels = w ? parsePanels(w.panels || []) : {};
    const stats = panels[who]?.stats || {};
    // The line supplies its own performance cues. Scene counters do not describe the speaker's breathing.
    const stam = stats['体力']?.num ?? 100;
    const effVs = resolveEffectiveVoiceScript(m, voiceConfigCache).script;
    const txt = String(effVs || m.text || '');
    const hasPeakTag = VOICE_PEAK_TAG_RE.test(txt);
    const hasTensionTag = hasPeakTag || VOICE_TENSION_TAG_RE.test(txt);
    if (stam <= 15) return { speed_scale: 0.95, expressive_boost: 0.08 };
    if (hasPeakTag) return { expressive_boost: 0.08 };
    if (hasTensionTag) {
      return { expressive_boost: 0.04 };
    }
    return null;
  }

  function resolveFrozenProsodyMod(id, m, who) {
    if (!m || m.kind !== 'dialogue' || !VOICED_SPEAKERS.has(who)) return null;
    if (id && prosodyModCache.has(id)) return prosodyModCache.get(id);
    const mod = computeProsodyMod(m, who);
    if (id) rememberProsodyMod(id, mod);
    return mod;
  }

  function makeSpeakingWave(extraClass = '') {
    const wave = node('span', extraClass ? ('speaking-wave ' + extraClass) : 'speaking-wave');
    wave.setAttribute('aria-hidden', 'true');
    wave.append(node('i'), node('i'), node('i'));
    return wave;
  }

  function updateSpeakingUI() {
    document.body.classList.toggle('is-hero-speaking', Boolean(isSpeaking));
    duckAmbient(Boolean(isSpeaking));
    document.querySelectorAll('#messages .msg.is-speaking').forEach(el => {
      el.classList.remove('is-speaking');
      el.querySelector('.speaking-wave:not(.is-in-btn)')?.remove();
    });
    if (!isSpeaking || !speakingMessageId) return;
    const escaped = window.CSS && CSS.escape ? CSS.escape(speakingMessageId) : speakingMessageId.replace(/"/g, '\\"');
    const activeEl = $('messages')?.querySelector('.msg[data-message-id="' + escaped + '"]');
    if (!activeEl) return;
    activeEl.classList.add('is-speaking');
    if (activeEl.querySelector('.msg-replay-btn > .speaking-wave.is-in-btn')) return;
    const heading = activeEl.querySelector('.message-heading') || activeEl.querySelector('.narration-mark');
    if (heading && !heading.querySelector('.speaking-wave')) {
      const wave = makeSpeakingWave();
      const anchor = heading.querySelector(':scope > .msg-head-actions') || heading.querySelector(':scope > .msg-replay-btn');
      if (anchor) heading.insertBefore(wave, anchor);
      else heading.append(wave);
    }
  }

  function cancelPrefetch() {
    if (prefetchTimer !== null) {
      clearTimeout(prefetchTimer);
      prefetchTimer = null;
    }
    VoiceClient.cancel('prefetch');
  }

  let innerVoiceFx = null;
  let innerVoiceSuspendTimer = null;

  function clearInnerVoiceSuspendTimer() {
    if (innerVoiceSuspendTimer !== null) {
      clearTimeout(innerVoiceSuspendTimer);
      innerVoiceSuspendTimer = null;
    }
  }

  function suspendInnerVoiceAudioFx(delayMs = 0) {
    clearInnerVoiceSuspendTimer();
    if (!innerVoiceFx?.ctx || typeof innerVoiceFx.ctx.suspend !== 'function') return;
    const doSuspend = () => {
      innerVoiceSuspendTimer = null;
      if (isSpeaking || !innerVoiceFx?.ctx) return;
      if (innerVoiceFx.ctx.state === 'running') {
        try { const p = innerVoiceFx.ctx.suspend(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
      }
    };
    if (delayMs > 0) {
      innerVoiceSuspendTimer = setTimeout(doSuspend, delayMs);
    } else {
      doSuspend();
    }
  }

  function ensureInnerVoiceAudioFx() {
    if (innerVoiceFx) return innerVoiceFx;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    const audioEl = $('audio');
    if (!AudioCtx || !audioEl) return null;
    try {
      const ctx = new AudioCtx();
      const source = ctx.createMediaElementSource(audioEl);
      const hp = ctx.createBiquadFilter();
      hp.type = 'highpass';
      hp.frequency.value = 20;
      hp.Q.value = 0.7;

      const lp = ctx.createBiquadFilter();
      lp.type = 'lowpass';
      lp.frequency.value = 20000;
      lp.Q.value = 0.7;

      const dryGain = ctx.createGain();
      dryGain.gain.value = 1.0;

      const convolver = ctx.createConvolver();
      const sr = ctx.sampleRate || 44100;
      const irLen = Math.floor(sr * 0.36);
      const irBuf = ctx.createBuffer(2, irLen, sr);
      for (let ch = 0; ch < 2; ch++) {
        const data = irBuf.getChannelData(ch);
        for (let i = 0; i < irLen; i++) {
          const t = i / irLen;
          const env = Math.pow(1 - t, 3.2);
          data[i] = (Math.random() * 2 - 1) * env * 0.42;
        }
      }
      convolver.buffer = irBuf;

      const wetGain = ctx.createGain();
      wetGain.gain.value = 0.0;

      const panner = typeof ctx.createStereoPanner === 'function' ? ctx.createStereoPanner() : null;
      if (panner) panner.pan.value = 0;

      source.connect(hp);
      hp.connect(lp);
      if (panner) {
        lp.connect(panner);
        panner.connect(dryGain);
      } else {
        lp.connect(dryGain);
      }
      dryGain.connect(ctx.destination);
      convolver.connect(wetGain);
      wetGain.connect(ctx.destination);

      innerVoiceFx = { ctx, hp, lp, panner, dryGain, wetGain, convolver, convolverConnected: false, enabled: false, profile: 'normal' };
      return innerVoiceFx;
    } catch (_) {
      return null;
    }
  }

  function setAudioSpatialProfile(profile = 'normal', opts = {}) {
    const mode = String(profile || 'normal');
    if (mode === 'normal' && !innerVoiceFx) return;
    const fx = ensureInnerVoiceAudioFx();
    if (!fx) return;
    clearInnerVoiceSuspendTimer();
    try {
      if (fx.ctx.state === 'suspended') void fx.ctx.resume().catch(() => {});
      const now = fx.ctx.currentTime;
      const panVal = Math.max(-0.5, Math.min(0.5, Number(opts?.pan) || 0));
      const useConvolver = mode === 'inner' || mode === 'muffled' || mode === 'whisper';
      if (useConvolver && !fx.convolverConnected) {
        fx.lp.connect(fx.convolver);
        fx.convolverConnected = true;
      } else if (!useConvolver && fx.convolverConnected) {
        try { fx.lp.disconnect(fx.convolver); } catch (_) {}
        fx.convolverConnected = false;
      }
      if (mode === 'inner') {
        fx.hp.frequency.setTargetAtTime(185, now, 0.02);
        fx.lp.frequency.setTargetAtTime(4400, now, 0.02);
        fx.dryGain.gain.setTargetAtTime(0.84, now, 0.02);
        fx.wetGain.gain.setTargetAtTime(0.26, now, 0.02);
        if (fx.panner) fx.panner.pan.setTargetAtTime(0, now, 0.02);
      } else if (mode === 'whisper') {
        fx.hp.frequency.setTargetAtTime(80, now, 0.02);
        fx.lp.frequency.setTargetAtTime(11500, now, 0.02);
        fx.dryGain.gain.setTargetAtTime(1.03, now, 0.02);
        fx.wetGain.gain.setTargetAtTime(0.05, now, 0.02);
        if (fx.panner) fx.panner.pan.setTargetAtTime(panVal, now, 0.03);
      } else if (mode === 'muffled') {
        fx.hp.frequency.setTargetAtTime(240, now, 0.02);
        fx.lp.frequency.setTargetAtTime(1850, now, 0.02);
        fx.dryGain.gain.setTargetAtTime(0.82, now, 0.02);
        fx.wetGain.gain.setTargetAtTime(0.14, now, 0.02);
        if (fx.panner) fx.panner.pan.setTargetAtTime(panVal || 0.14, now, 0.03);
      } else {
        fx.hp.frequency.setTargetAtTime(20, now, 0.02);
        fx.lp.frequency.setTargetAtTime(20000, now, 0.02);
        fx.dryGain.gain.setTargetAtTime(1.0, now, 0.02);
        fx.wetGain.gain.setTargetAtTime(0.0, now, 0.02);
        if (fx.panner) fx.panner.pan.setTargetAtTime(0, now, 0.02);
      }
      fx.enabled = mode !== 'normal';
      fx.profile = mode;
    } catch (_) {}
  }

  function setAudioInnerVoiceMode(enabled) {
    setAudioSpatialProfile(enabled ? 'inner' : 'normal');
  }

  function resolveVoiceSpatialProfile(m, cfg, w = snapshot?.world) {
    if (cfg?._innerVoiceFx || m?.kind === 'thought') return { profile: 'inner', pan: 0 };
    if (prefs.spatialAudio === false || !m) return { profile: 'normal', pan: 0 };
    const raw = String(m.voice_script || m.text || '');
    const priv = String(w?.intimate?.privacy || '');
    const hasWhisperTag = /\[(?:[^\]\r\n]{0,48})(?:whisper|soft|murmur|hushed|ear|气声|耳语|低语|贴耳)(?:[^\]\r\n]{0,48})\]/i.test(raw)
      || /<whisper>/i.test(raw);
    if (hasWhisperTag && m.kind === 'dialogue') {
      whisperPanSign = -whisperPanSign;
      return { profile: 'whisper', pan: whisperPanSign * 0.32 };
    }
    if (priv === 'thin_wall' && /(?:门外|隔着门|墙外|走廊|隔壁|外头)/.test(raw)) {
      return { profile: 'muffled', pan: 0.15 };
    }
    return { profile: 'normal', pan: 0 };
  }

  function stopVoice() {
    audioSerial++;
    isSpeaking = false;
    speakingMessageId = '';
    thoughtPopoverPlaying = false;
    if (activeStream) {
      activeStream.dispose();
      activeStream = null;
    }
    VoiceClient.cancel('live');
    VoiceClient.cancel('curtain');
    cancelPrefetch();
    $('audio').pause();
    $('audio').onended = null;
    $('audio').onerror = null;
    audioStatus = '';
    updateSpeakingUI();
    syncThoughtPopoverAudioUI();
    suspendInnerVoiceAudioFx(1500);
  }

  const VOICED_SPEAKERS = new Set(['沈知韫', '苏婉青', '徐念薇']);
  const FREE_DEFAULT_VOICE_ROLES = new Set(['旁白', '动作', '徐志北', '徐志北·心声']);

  function hasUsableVoiceSlot(slotCfg) {
    const v = String(slotCfg?.voice || '').trim();
    if (v.startsWith('edge:')) return v.length > 5;
    if (v.startsWith('fish:')) return v.length > 5;
    return false;
  }

  function resolveVoiceSpeaker(m, cfgOverride, opts = {}) {
    if (!m || m.isPlayerInput || !String(m.text || '').trim()) return '';
    const cfg = cfgOverride || (typeof voiceConfigCache !== 'undefined' ? voiceConfigCache : null);
    const settings = cfg?.__settings__ || {};
    if (m.kind === 'thought') {
      if (m.speaker === '徐志北') {
        const usable = hasUsableVoiceSlot(cfg?.['徐志北·心声']) || hasUsableVoiceSlot(cfg?.['徐志北']);
        return settings.protagonist_voice_enabled === true && usable ? '徐志北·心声' : '';
      }
      if (opts && opts.allowNpcThought && getNpcThoughtAccess(m.speaker).canReveal && VOICED_SPEAKERS.has(m.speaker)) {
        return hasUsableVoiceSlot(cfg?.[m.speaker]) ? m.speaker : '';
      }
      return '';
    }
    if (m.kind === 'narration') return '旁白';
    if (m.kind === 'dialogue') {
      if (VOICED_SPEAKERS.has(m.speaker)) return m.speaker;
      if (m.speaker === '徐志北') {
        return settings.protagonist_voice_enabled === true && hasUsableVoiceSlot(cfg?.['徐志北']) ? '徐志北' : '';
      }
      return '';
    }
    if (m.kind === 'action') {
      const mode = settings.action_voice_mode || 'follow_narrator';
      if (mode === 'muted') return '';
      const scope = settings.action_voice_scope || 'all';
      const actorOk = scope === 'all'
        ? (VOICED_SPEAKERS.has(m.speaker) || m.speaker === '徐志北')
        : VOICED_SPEAKERS.has(m.speaker);
      if (!actorOk) return '';
      return mode === 'separate' ? '动作' : '旁白';
    }
    return '';
  }

  function resolveEffectiveVoiceCfg(who, config, m = null) {
    const raw = config?.[who];
    if (who === '徐志北·心声') {
      const slot = (raw && typeof raw === 'object') ? raw : {};
      const v = String(slot.voice || '').trim();
      const protag = config?.['徐志北'] || {};
      const pv = String(protag.voice || '').trim();
      const inheritsProtag = !v || v === 'fish:';
      if (inheritsProtag) {
        if (!pv || pv === 'fish:') return null;
        if (pv.startsWith('edge:')) {
          return { voice: pv, rate: '-6%', pitch: '-4Hz', volume: '-15%', emotion: '', _innerVoiceFx: true };
        }
        return {
          ...protag,
          ...slot,
          voice: pv,
          tts_model: slot.tts_model || 's3-pro-free',
          speed: typeof slot.speed === 'number' ? slot.speed : 0.94,
          volume: typeof slot.volume === 'number' ? slot.volume : -2.5,
          normalize_loudness: false,
          _innerVoiceFx: true,
          _thoughtEmotion: 'soft'
        };
      }
      const sameAsProtag = Boolean(pv && v === pv);
      return {
        ...slot,
        tts_model: slot.tts_model || 's3-pro-free',
        _innerVoiceFx: sameAsProtag,
        ...(sameAsProtag ? { _thoughtEmotion: 'soft' } : {})
      };
    }
    if (!raw || typeof raw !== 'object') return null;
    const v = String(raw.voice || '').trim();
    if (who === '动作' && (!v || v === 'fish:')) {
      const narrator = config?.['旁白'] || {};
      const nv = String(narrator.voice || '').trim();
      if (!nv || nv === 'fish:') return null;
      if (nv.startsWith('edge:')) {
        return { voice: nv, rate: '+0%', pitch: '-2Hz', volume: '-10%', emotion: '' };
      }
      return { ...raw, voice: nv };
    }
    if (!v || v === 'fish:') return null;
    if (m && m.kind === 'thought' && VOICED_SPEAKERS.has(who)) {
      if (v.startsWith('edge:')) {
        return { ...raw, rate: '-6%', pitch: '-2Hz', volume: '-15%', emotion: '', _innerVoiceFx: true };
      }
      const baseSpeed = typeof raw.speed === 'number' ? raw.speed : 0.99;
      const baseVol = typeof raw.volume === 'number' ? raw.volume : 0;
      return {
        ...raw,
        tts_model: 's3-pro-free',
        speed: +Math.max(0.82, Math.min(1.15, baseSpeed * 0.96)).toFixed(2),
        volume: +Math.max(-12, baseVol - 2.0).toFixed(1),
        normalize_loudness: false,
        _innerVoiceFx: true,
        _thoughtEmotion: 'soft'
      };
    }
    return raw;
  }

  function clearAudioCache() {
    cancelPrefetch();
    audioCache.clear();
    prosodyModCache.clear();
    urls.clear();
  }

  function resolveVoiceModelKey(who, cfg, settings) {
    const voice = String(cfg?.voice || '');
    if (voice.startsWith('edge:')) return 'edge';
    return String(cfg?.tts_model || (FREE_DEFAULT_VOICE_ROLES.has(who) ? 's3-pro-free' : (settings?.fish_tts_model || 's3-pro-free'))).trim() || 's3-pro-free';
  }

  function shortVoiceScriptSig(text) {
    const s = String(text || '');
    if (!s) return '';
    let h = 2166136261;
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return s.length + ':' + (h >>> 0).toString(36);
  }

  function audioCacheKey(id, who, cfg, settings, prosodyMod = null, contextHint = '', subtextHint = '', isThought = false, voiceScript = '', skipAutoCue = false) {
    const voiceTag = String(cfg?.voice || '');
    let key = id + '|' + who + '|' + voiceTag + '|' + resolveVoiceModelKey(who, cfg, settings);
    if (isThought) key += '|thought:1';
    if (prosodyMod && (prosodyMod.speed_scale || prosodyMod.expressive_boost || prosodyMod.intimate_level)) {
      key += '|p:' + (prosodyMod.speed_scale || 1) + ':' + (prosodyMod.expressive_boost || 0) + ':' + (prosodyMod.intimate_level || 0);
    }
    if (contextHint) {
      key += '|ctx:' + String(contextHint).slice(0, 24);
    }
    if (subtextHint) {
      key += '|sub:' + String(subtextHint).slice(0, 24);
    }
    if (voiceScript) {
      key += '|vs:' + shortVoiceScriptSig(voiceScript);
    }
    if (skipAutoCue) {
      key += '|sac:1';
    }
    return key;
  }

  function isDrama3Speaker(speaker) {
    const name = String(speaker || '').trim();
    if (!['沈知韫', '苏婉青', '徐念薇'].includes(name)) return false;
    if (voiceConfigCache && voiceConfigCache[name]) {
      return resolveVoiceModelKey(name, voiceConfigCache[name], voiceConfigCache.__settings__ || {}) === 'drama-3';
    }
    return activeVoiceTier === 'drama';
  }

  function voiceRoutingSig(cfg) {
    const s = cfg?.__settings__ || {};
    return [
      s.voice_tier || 'free',
      s.protagonist_voice_enabled === true ? '1' : '0',
      hasUsableVoiceSlot(cfg?.['徐志北']) ? '1' : '0',
      s.action_voice_mode || 'follow_narrator',
      s.action_voice_scope || 'all',
    ].join('|');
  }

  let lastVoiceCfgSyncTs = '';
  try { lastVoiceCfgSyncTs = localStorage.getItem('abyss_voice_cfg_ts') || ''; } catch (_) {}
  function notifyVoiceConfigUpdated() {
    const ts = String(Date.now());
    lastVoiceCfgSyncTs = ts;
    try {
      localStorage.setItem('abyss_voice_cfg_ts', ts);
    } catch (_) {}
  }

  function invalidateVoiceConfig() {
    stopVoice();
    configPromise = null;
    voiceConfigCache = null;
    fishKeyStatusPromise = null;
    fishKeyConfigured = null;
    clearAudioCache();
  }

  function loadVoiceConfig() {
    configPromise = configPromise || VoiceClient.requestJson('/api/config?t=' + Date.now(), { cache: 'no-store' })
      .then(cfg => {
        const prevSig = voiceConfigCache ? voiceRoutingSig(voiceConfigCache) : '';
        const prevTier = activeVoiceTier;
        voiceConfigCache = cfg || null;
        activeVoiceTier = cfg?.__settings__?.voice_tier || 'free';
        const nextSig = voiceConfigCache ? voiceRoutingSig(voiceConfigCache) : '';
        const voiceChanged = prevTier !== activeVoiceTier || prevSig !== nextSig;
        if (voiceChanged && history.length) {
          segmentDomCache.clear();
          signature = '';
          render();
        }
        if (voiceChanged && $('worldDialog')?.open && activeHubTab === 'system' && activeSystemSubTab === 'voice') {
          renderWorld(true);
        }
        return cfg;
      })
      .catch(e => {
        configPromise = null;
        throw e;
      });
    return configPromise;
  }

  async function ensureFishKeyReady() {
    if (typeof fishKeyConfigured === 'boolean') return fishKeyConfigured;
    fishKeyStatusPromise = fishKeyStatusPromise || VoiceClient.getFishKeyStatus()
      .then(st => {
        fishKeyConfigured = !!(st && st.configured);
        return fishKeyConfigured;
      })
      .catch(() => {
        fishKeyStatusPromise = null;
        return false;
      });
    return fishKeyStatusPromise;
  }

  function schedulePrefetch(m, id) {
    cancelPrefetch();
    if (!m || !id || !cache.voice || !gesture || document.hidden) return;
    const serial = audioSerial;
    prefetchTimer = setTimeout(async () => {
      prefetchTimer = null;
      if (serial !== audioSerial || !cache.voice || !gesture || document.hidden) return;
      try {
        const config = await loadVoiceConfig();
        if (serial !== audioSerial || !cache.voice || document.hidden) return;
        const who = resolveVoiceSpeaker(m, config);
        if (!who) return;
        const cfg = resolveEffectiveVoiceCfg(who, config, m);
        if (!cfg) return;
        const prosodyMod = resolveFrozenProsodyMod(id, m, who);
        const { script: effScript, polished: effPolished } = resolveEffectiveVoiceScript(m, config);
        const contextHint = effPolished ? '' : String(m.context_hint || '');
        const subtextHint = effPolished ? '' : String(m.subtext_hint || '');
        const cacheKey = audioCacheKey(id, who, cfg, config.__settings__ || {}, prosodyMod, contextHint, subtextHint, m.kind === 'thought', effScript, effPolished);
        const existing = audioCache.get(cacheKey);
        if (existing && urls.has(existing)) return;
        const isEdge = String(cfg.voice).startsWith('edge:');
        if (!isEdge && !(await ensureFishKeyReady())) return;
        const extra = {};
        if (contextHint) extra.context_hint = contextHint;
        if (subtextHint) extra.subtext_hint = subtextHint;
        if (effScript) extra.voice_script = effScript;
        if (effPolished) extra.skip_auto_cue = true;
        const thoughtEmo = (!isEdge && cfg._thoughtEmotion) ? cfg._thoughtEmotion : '';
        const payload = VoiceClient.buildPayload(effScript || m.text, cfg, config.__settings__ || {}, thoughtEmo, who, prosodyMod, extra);
        const blob = await VoiceClient.requestAudio(payload, { channel: 'prefetch', maxBytes: 16 * 1024 * 1024 });
        if (!cache.voice || document.hidden) return;
        const blobUrl = urls.add(blob);
        audioCache.set(cacheKey, blobUrl);
        for (const [key, value] of audioCache) if (!urls.has(value)) audioCache.delete(key);
      } catch (_) {}
    }, 250);
  }

  function schedulePrefetchWindow(messages, idPrefix, startIndex = 0) {
    if (!Array.isArray(messages) || !messages.length || !cache.voice || document.hidden) return;
    void loadVoiceConfig().then(async config => {
      if (!config || !cache.voice || document.hidden) return;
      const voiced = [];
      let needsFish = false;
      for (let i = Math.max(0, startIndex); i < messages.length && voiced.length < 3; i++) {
        const m = withContextHint(messages[i], messages, i);
        const who = resolveVoiceSpeaker(m, config);
        if (!who) continue;
        const effCfg = resolveEffectiveVoiceCfg(who, config, m);
        if (!effCfg) continue;
        const isEdge = String(effCfg.voice).startsWith('edge:');
        if (!isEdge) needsFish = true;
        const lineId = idPrefix + ':' + i;
        const emotion = (!isEdge && effCfg._thoughtEmotion) ? effCfg._thoughtEmotion : '';
        voiced.push({ m, who, isEdge, emotion, idx: i, id: lineId, prosodyMod: resolveFrozenProsodyMod(lineId, m, who) });
      }
      if (!voiced.length) return;
      const fishOk = needsFish ? await ensureFishKeyReady() : false;
      if (!cache.voice || document.hidden) return;
      const ready = voiced.filter(v => v.isEdge || fishOk);
      if (!ready.length) return;
      if (typeof VoiceClient.prefetchBatch === 'function') {
        void VoiceClient.prefetchBatch(ready.map(v => {
          const { script: effScript, polished: effPolished } = resolveEffectiveVoiceScript(v.m, config);
          return {
            text: effScript || v.m.text,
            speaker: v.who,
            ...(v.emotion ? { emotion: v.emotion } : {}),
            ...(!effPolished && v.m.context_hint ? { context_hint: v.m.context_hint } : {}),
            ...(!effPolished && v.m.subtext_hint ? { subtext_hint: v.m.subtext_hint } : {}),
            ...(effScript ? { voice_script: effScript } : {}),
            ...(effPolished ? { skip_auto_cue: true } : {}),
            ...(v.prosodyMod || {})
          };
        }));
      }
      if (gesture) {
        schedulePrefetch(ready[0].m, ready[0].id);
      }
    }).catch(() => {});
  }

  function unlock(force = false) {
    uiSound.warmup();
    if (gesture && !force) {
      syncAmbientSoundscape();
      return;
    }
    gesture = true;
    $('audio').src = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQAAAAA=';
    const result = $('audio').play();
    if (result?.catch) result.catch(() => {});
    syncAmbientSoundscape();
  }

  async function speak(m, id, opts = {}) {
    stopVoice();
    stopCharGreeting({ resumeAmbient: false });
    if (!m || m.isPlayerInput || !String(resolveEffectiveVoiceScript(m, voiceConfigCache).script || m.text || '').trim()) {
      audioMessage = null;
      audioStatus = '';
      controls();
      return;
    }
    const fromThoughtPop = Boolean(opts && opts.fromThoughtPopover);
    const quickWho = voiceConfigCache ? resolveVoiceSpeaker(m, voiceConfigCache, opts) : null;
    if (voiceConfigCache && !quickWho) {
      if (!fromThoughtPop) {
        audioMessage = null;
        audioStatus = '';
        controls();
      }
      return;
    }
    const isRetake = opts && opts.retake === true;
    if (!fromThoughtPop) audioMessage = { m, id };
    if (fromThoughtPop) thoughtPopoverPlaying = true;
    if (!cache.voice || !gesture) {
      if (cache.voice && !gesture) audioStatus = '点“启用语音”继续听读';
      controls();
      return;
    }
    const serial = audioSerial;
    audioStatus = isRetake ? '重演语音中…' : (m.kind === 'thought' ? '心声合成中…' : '合成语音中…');
    controls();
    const bindEnded = () => {
      const cleanupAudioState = (statusText, isErr = false) => {
        if (serial !== audioSerial) return;
        isSpeaking = false;
        speakingMessageId = '';
        audioStatus = statusText;
        if (activeStream) {
          activeStream.dispose();
          activeStream = null;
        }
        updateSpeakingUI();
        if (fromThoughtPop) {
          const pop = $('thoughtPopover');
          if (!isErr && pop && !pop.hidden && thoughtPopoverQueueIdx + 1 < thoughtPopoverQueue.length) {
            playThoughtPopoverQueue(thoughtPopoverQueueIdx + 1, { forceUnmute: false });
            return;
          }
          thoughtPopoverPlaying = false;
          syncThoughtPopoverAudioUI();
        }
        suspendInnerVoiceAudioFx(1500);
        controls();
      };
      $('audio').onended = () => cleanupAudioState('已播完', false);
      $('audio').onerror = () => cleanupAudioState('语音播放中断', true);
    };
    try {
      const config = await loadVoiceConfig();
      if (serial !== audioSerial || !cache.voice || document.hidden) return;
      const who = resolveVoiceSpeaker(m, config, opts);
      if (!who) {
        if (!fromThoughtPop) audioMessage = null;
        thoughtPopoverPlaying = false;
        audioStatus = '';
        syncThoughtPopoverAudioUI();
        controls();
        return;
      }
      const cfg = resolveEffectiveVoiceCfg(who, config, m);
      if (!cfg) {
        thoughtPopoverPlaying = false;
        audioStatus = '';
        syncThoughtPopoverAudioUI();
        controls();
        return;
      }
      const spProf = resolveVoiceSpatialProfile(m, cfg, snapshot?.world);
      setAudioSpatialProfile(spProf.profile, { pan: spProf.pan });
      const modelKey = resolveVoiceModelKey(who, cfg, config.__settings__ || {});
      const isD3 = modelKey === 'drama-3';
      const isThoughtLine = m.kind === 'thought';
      if (isRetake && id) {
        prosodyModCache.delete(id);
      }
      const prosodyMod = resolveFrozenProsodyMod(id, m, who);
      const { script: effScript, polished: effPolished } = resolveEffectiveVoiceScript(m, config);
      const contextHint = effPolished ? '' : String(m.context_hint || '');
      const subtextHint = effPolished ? '' : String(m.subtext_hint || '');
      const cacheKey = audioCacheKey(id, who, cfg, config.__settings__ || {}, prosodyMod, contextHint, subtextHint, isThoughtLine, effScript, effPolished);
      if (isRetake) {
        audioCache.delete(cacheKey);
      }
      const playBuffered = async payload => {
        const blob = await VoiceClient.requestAudio(payload, { channel: 'live', maxBytes: 16 * 1024 * 1024 });
        if (serial !== audioSerial || !cache.voice || document.hidden) return;
        const blobUrl = urls.add(blob);
        audioCache.set(cacheKey, blobUrl);
        for (const [key, value] of audioCache) if (!urls.has(value)) audioCache.delete(key);
        urls.pin(blobUrl);
        $('audio').src = blobUrl;
        bindEnded();
        await $('audio').play();
        if (serial !== audioSerial) return;
        isSpeaking = true;
        speakingMessageId = id;
        audioStatus = isThoughtLine ? '心声轻语中' : (isRetake ? (isD3 ? 'D3 重演朗读中' : '重演朗读中') : (isD3 ? 'D3 朗读中' : '朗读中'));
        updateSpeakingUI();
        syncThoughtPopoverAudioUI();
      };
      const cachedUrl = isRetake ? null : audioCache.get(cacheKey);
      if (cachedUrl && urls.has(cachedUrl)) {
        if (serial !== audioSerial || !cache.voice || document.hidden) return;
        urls.pin(cachedUrl);
        $('audio').src = cachedUrl;
        bindEnded();
        await $('audio').play();
        if (serial !== audioSerial) return;
        isSpeaking = true;
        speakingMessageId = id;
        audioStatus = isThoughtLine ? '心声轻语中' : (isD3 ? 'D3 朗读中' : '朗读中');
        updateSpeakingUI();
        syncThoughtPopoverAudioUI();
      } else {
        const isEdge = String(cfg.voice).startsWith('edge:');
        if (!isEdge && !(await ensureFishKeyReady())) {
          thoughtPopoverPlaying = false;
          audioStatus = '未配置语音密钥';
          if (!fishMissingToastShown) {
            fishMissingToastShown = true;
            toast('尚未配置 Fish 语音密钥，当前静默演播');
          }
          syncThoughtPopoverAudioUI();
          controls();
          return;
        }
        const extra = {};
        if (contextHint) extra.context_hint = contextHint;
        if (subtextHint) extra.subtext_hint = subtextHint;
        if (effScript) extra.voice_script = effScript;
        if (effPolished) extra.skip_auto_cue = true;
        if (isRetake) extra.retake = true;
        const thoughtEmo = (!isEdge && cfg._thoughtEmotion) ? cfg._thoughtEmotion : '';
        const payload = VoiceClient.buildPayload(effScript || m.text, cfg, config.__settings__ || {}, thoughtEmo, who, prosodyMod, extra);
        if (isRetake) {
          await playBuffered(payload);
        } else {
          let streamStarted = false;
          const stream = await VoiceClient.requestStream(payload, {
            channel: 'live',
            onReady: () => {
              if (serial !== audioSerial) return;
              streamStarted = true;
              isSpeaking = true;
              speakingMessageId = id;
              audioStatus = isThoughtLine ? '心声轻语中' : (isD3 ? 'D3 流式朗读中' : '流式朗读中');
              updateSpeakingUI();
              syncThoughtPopoverAudioUI();
              controls();
            }
          });
          if (stream) {
            if (serial !== audioSerial || !cache.voice || document.hidden) {
              stream.dispose();
              return;
            }
            activeStream = stream;
            $('audio').src = stream.url;
            bindEnded();
            try {
              await Promise.all([$('audio').play(), stream.done]);
              if (serial === audioSerial && !streamStarted && !$('audio').paused) {
                isSpeaking = true;
                speakingMessageId = id;
                audioStatus = isD3 ? 'D3 朗读中' : '朗读中';
                updateSpeakingUI();
              }
            } catch (streamErr) {
              if (serial !== audioSerial) return;
              if (activeStream === stream) { stream.dispose(); activeStream = null; }
              const noRetryStatus = streamErr?.status >= 400 && streamErr?.status < 600;
              if (!streamStarted && !noRetryStatus && streamErr?.name !== 'AbortError' && streamErr?.name !== 'NotAllowedError' && streamErr?.name !== 'TimeoutError') {
                await playBuffered(payload);
              } else {
                throw streamErr;
              }
            }
          } else {
            await playBuffered(payload);
          }
        }
      }
    } catch (e) {
      if (serial === audioSerial) {
        isSpeaking = false;
        speakingMessageId = '';
        thoughtPopoverPlaying = false;
        if (activeStream) {
          activeStream.dispose();
          activeStream = null;
        }
        updateSpeakingUI();
        syncThoughtPopoverAudioUI();
        suspendInnerVoiceAudioFx(1500);
        if (e?.name === 'NotAllowedError') gesture = false;
        if (e?.name !== 'AbortError') {
          audioStatus = e?.name === 'NotAllowedError' ? '点“启用语音”继续听读' : (e?.status === 503 ? '请在系统设置配置 Fish 密钥' : '语音暂不可用');
        }
      }
    }
    controls();
  }

  function isWhisperLine(rawText) {
    const s = String(rawText || '');
    return /\[(?:[^\]]*(?:\b(?:whisper|softly|breathy|murmur|sigh|hushed|intimate|trembling|pleading|faint)\b|低声|耳语|轻声|气音|压低声音|声音放轻|贴耳)[^\]]*)\]/i.test(s)
      || /<(?:whisper|soft)>/i.test(s);
  }

  function classifyVoiceTag(rawTag) {
    const t = String(rawTag || '').toLowerCase();
    if (/trembl|shaky|quiver|voice\s+breaks|crack|stinging|颤|抖|破音|发涩/.test(t)) {
      return { cls: 'fx-tremble', label: '声线微颤', mood: 'tremble' };
    }
    if (/exhaust|sobbing|weak|faint|dazed|out\s+of\s+breath|loneliness|失力|虚弱|余韵|泣|哽咽|疲惫|倦意/.test(t)) {
      return { cls: 'fx-exhausted', label: '失力余韵', mood: 'exhausted' };
    }
    if (/caught\s+off\s+guard|fluster|rush|defensive|cover\s+up|evasive|forcing\s+a.*smile|polite\s+deflection|心虚|慌乱|打岔|强笑|掩饰|窘迫/.test(t)) {
      return { cls: 'fx-flustered', label: '慌乱掩饰', mood: 'flustered' };
    }
    if (/sharp|cutting|sarcas|deadpan|mocking|scoff|dangerously|voice\s+drops|brusque|clipped|冷锋|嘲讽|犀利|锋利/.test(t)) {
      return { cls: 'fx-sharp', label: '锋芒冷刺', mood: 'sharp' };
    }
    if (/playful|teas|small\s+laugh|chuckle|amused|warm.*smile|bright\s+polite|俏皮|轻笑|打趣|轻快/.test(t)) {
      return { cls: 'fx-playful', label: '轻快俏皮', mood: 'playful' };
    }
    if (/catch|choke|gasp|inhale|pant|hold(?:ing)?\s+back|short\s+breath|breathless|tight|屏息|抽气|急促|喘|发紧|发虚|发干/.test(t)) {
      return { cls: 'fx-catch', label: '呼吸急顿', mood: 'catch' };
    }
    if (/whisper|breathy|softly|soften|murmur|hushed|intimate|sigh|plead|husky|耳语|气音|低语|轻声|轻柔|声音放轻|叹息|轻叹|轻哄/.test(t)) {
      return { cls: 'fx-whisper', label: '微距气音', mood: 'whisper' };
    }
    if (/calm|executive|cold|restrained|firm|low\s+voice|composed|cool|guarded|measured|testing|unbothered|克制|冷冽|沉稳|压低|微冷|冷硬|冷淡|轻哂|放慢|强忍|压着|发沉/.test(t)) {
      return { cls: 'fx-restrained', label: '冷冽克制', mood: 'restrained' };
    }
    return null;
  }

  const SENSORY_TOKEN_RE = /((?:嗯|啊|唔|哈啊|嘶|呜|唔嗯)[…~～。.、！!]+|湿透|濡湿|泥泞|蜜汁|爱液|滑腻|水声|粘腻|黏腻|滚烫|余温|痉挛|抽搐|战栗|轻颤|发软|蜷起|失焦|绷紧|耳根|耳垂|后颈|颈侧|锁骨|腰窝|腕骨|指节|脚踝|脊背|肩头|鼻息|体温|发梢|唇瓣|眼尾|指尖)/g;
  const MOAN_PREFIX_RE = /^(?:嗯|啊|唔|哈啊|嘶|呜|唔嗯)[…~～。.、！!]+$/;
  const FLUID_TOKEN_RE = /^(?:湿透|濡湿|泥泞|蜜汁|爱液|滑腻|水声|粘腻|黏腻|滚烫|余温)$/;
  const SPASM_TOKEN_RE = /^(?:痉挛|抽搐|战栗|轻颤|发软|蜷起|失焦|绷紧)$/;

  let lorePopoverAnchor = null;

  function closeLorePopover() {
    const pop = $('lorePopover');
    if (pop) {
      pop.hidden = true;
      pop.replaceChildren();
    }
    if (lorePopoverAnchor) {
      lorePopoverAnchor.classList.remove('is-active');
      lorePopoverAnchor = null;
    }
  }

  function openLorePopover(rawKey, anchorEl) {
    const pop = $('lorePopover');
    if (!pop) return;
    const entryObj = resolveLoreEntry(rawKey, snapshot?.world);
    if (!entryObj) return;
    if (lorePopoverAnchor === anchorEl && !pop.hidden) {
      closeLorePopover();
      return;
    }
    closeLorePopover();
    if ($('thoughtPopover') && !$('thoughtPopover').hidden && !pop.contains(anchorEl)) {
      closeThoughtPopover({ stopAudio: true });
    }
    lorePopoverAnchor = anchorEl || null;
    if (anchorEl) anchorEl.classList.add('is-active');

    const head = node('div', 'lore-pop-head');
    const titleWrap = node('div', 'lore-pop-titles');
    titleWrap.append(
      node('strong', 'lore-pop-title', entryObj.title),
      node('span', 'lore-pop-badge', entryObj.badge || '背景速览')
    );
    const closeBtn = node('button', 'lore-pop-close', '×');
    closeBtn.type = 'button';
    closeBtn.setAttribute('aria-label', '关闭词条');
    closeBtn.onclick = ev => {
      ev.stopPropagation();
      closeLorePopover();
    };
    head.append(titleWrap, closeBtn);
    pop.append(head);

    pop.append(node('p', 'lore-pop-body', entryObj.summary));

    if (entryObj.unlockedSecret) {
      const sec = node('div', 'lore-pop-secret');
      sec.append(
        node('span', 'lore-pop-secret-tag', '✦ 已揭破暗线'),
        node('p', '', entryObj.unlockedSecret)
      );
      pop.append(sec);
    }

    if (entryObj.charName && entryObj.charName !== '徐志北') {
      const foot = node('div', 'lore-pop-foot');
      const jumpBtn = node('button', 'lore-pop-jump', '查看 ' + entryObj.charName + ' 完整档案 →');
      jumpBtn.type = 'button';
      jumpBtn.onclick = ev => {
        ev.stopPropagation();
        haptic(8);
        closeLorePopover();
        openHub('roster', entryObj.charName);
      };
      foot.append(jumpBtn);
      pop.append(foot);
    }

    pop.hidden = false;
    // Position cleanly inside viewport near anchor
    const vw = window.innerWidth || 390;
    const vh = window.innerHeight || 844;
    const popRect = pop.getBoundingClientRect();
    const popW = Math.min(316, vw - 24);
    pop.style.width = popW + 'px';
    const realH = pop.getBoundingClientRect().height || popRect.height || 140;
    if (anchorEl && typeof anchorEl.getBoundingClientRect === 'function') {
      const r = anchorEl.getBoundingClientRect();
      let left = r.left + r.width / 2 - popW / 2;
      left = Math.max(12, Math.min(vw - popW - 12, left));
      let top = r.bottom + 8;
      if (top + realH > vh - 86) {
        top = Math.max(54, r.top - realH - 8);
      }
      pop.style.left = Math.round(left) + 'px';
      pop.style.top = Math.round(top) + 'px';
    } else {
      pop.style.left = Math.round((vw - popW) / 2) + 'px';
      pop.style.top = Math.round(Math.max(68, vh * 0.24)) + 'px';
    }
  }

  function appendTextWithLoreGlosses(target, plainText, loreSeen, skipSpeaker) {
    if (!plainText) return;
    if (!loreSeen) {
      target.append(document.createTextNode(plainText));
      return;
    }
    LORE_TERM_RE.lastIndex = 0;
    let lastIdx = 0;
    let match;
    while ((match = LORE_TERM_RE.exec(plainText)) !== null) {
      const tok = match[0];
      const canon = LORE_ALIAS_MAP[tok] || tok;
      if (loreSeen.has(canon) || (skipSpeaker && canon === skipSpeaker)) {
        continue;
      }
      if (match.index > lastIdx) {
        target.append(document.createTextNode(plainText.slice(lastIdx, match.index)));
      }
      loreSeen.add(canon);
      const btn = node('button', 'lore-gloss', tok);
      btn.type = 'button';
      btn.dataset.loreKey = canon;
      btn.setAttribute('aria-label', '查看「' + tok + '」简介');
      btn.onclick = ev => {
        ev.stopPropagation();
        haptic(6);
        openLorePopover(canon, btn);
      };
      target.append(btn);
      lastIdx = match.index + tok.length;
    }
    LORE_TERM_RE.lastIndex = 0;
    if (lastIdx < plainText.length) {
      target.append(document.createTextNode(plainText.slice(lastIdx)));
    }
  }

  function appendEnrichedSegment(target, segText, kind, charStats, anchorState, loreSeen, speaker) {
    if (!segText) return;
    const highArousal = (charStats?.desire ?? 0) >= 65 || (charStats?.orgasm ?? 0) >= 50;
    const parts = String(segText).split(SENSORY_TOKEN_RE);
    for (const part of parts) {
      if (!part) continue;
      if (MOAN_PREFIX_RE.test(part) && (highArousal || (kind === 'dialogue' && /[…~～]/.test(part)))) {
        target.append(node('span', 'fx-moan', part));
      } else if (FLUID_TOKEN_RE.test(part) && highArousal) {
        target.append(node('span', 'fx-fluid', part));
      } else if (SPASM_TOKEN_RE.test(part) && highArousal) {
        target.append(node('span', 'fx-spasm', part));
      } else if (SENSORY_TOKEN_RE.test(part) && !MOAN_PREFIX_RE.test(part) && anchorState.count < 3) {
        SENSORY_TOKEN_RE.lastIndex = 0;
        anchorState.count += 1;
        target.append(node('span', 'sensory-anchor', part));
      } else {
        SENSORY_TOKEN_RE.lastIndex = 0;
        appendTextWithLoreGlosses(target, part, loreSeen, kind === 'narration' ? '' : speaker);
      }
      SENSORY_TOKEN_RE.lastIndex = 0;
    }
  }

  const ZH_VOICE_TAG_TOKEN_RE = /^(?:轻声|低声|耳语|气音|停顿|长停顿|短停顿|停顿半拍|微颤|颤抖|轻颤|声颤|克制|疲惫|倦怠|冷冽|冷淡|沉稳|平静|平淡|叹息|轻叹|低叹|叹气|抽气|倒吸一口气|屏息|急促|喘息|喘气|微喘|轻喘|喘|沙哑|微哑|柔声|低语|压低|压低声音|哽咽|泣声|哭腔|含泪|虚弱|失力|余韵|轻笑|冷笑|低笑|笑声|微笑|慌乱|紧张|窘迫|羞耻|羞涩|试探|挑眉|疑惑|缓声|放慢|语速放慢|迟疑|犹豫|沉默|顿了顿|顿了一下|温柔|冷笑一声|微怒|压抑|强忍|隐忍|娇喘|呢喃|喃喃|敷衍|轻哂|微冷|冷硬|发紧|发沉|发干|发虚|发涩|[a-zA-Z][a-zA-Z0-9_\s;:'-]{0,48})$/;
  const NON_VOICE_BRACKET_RE = /^(?:N|[AD]\s*[:：].*|MOVE\s*[:：].*|ITEM-\d+|INTEL-\d+|CLK_[A-Z0-9_]+)$/i;

  function isFishBracketTag(inner, kind = '') {
    const trimmed = String(inner || '').trim();
    if (!trimmed || trimmed.length > 180 || /[\r\n\[\]]/.test(trimmed)) return false;
    if (NON_VOICE_BRACKET_RE.test(trimmed)) return false;
    if (kind === 'dialogue') return true;
    if (/^[a-zA-Z][a-zA-Z0-9_,\s;:'-]{0,179}$/.test(trimmed)) return true;
    if (classifyVoiceTag(trimmed)) return true;
    const parts = trimmed.split(/[,，、;/\s]+/).map(s => s.trim()).filter(Boolean);
    return parts.length > 0 && parts.every(p => ZH_VOICE_TAG_TOKEN_RE.test(p));
  }

  function appendNpcRichText(container, rawText, speaker, kind, charStats, loreSeen, richOpts = {}) {
    const raw = String(rawText || '');
    const tagMatches = [...raw.matchAll(/\[([^\]\r\n]+)\]/g)];
    const moods = [];
    const seenMoods = new Set();
    let primaryCls = '';

    for (const m of tagMatches) {
      const info = classifyVoiceTag(m[1]);
      if (info && !seenMoods.has(info.mood)) {
        seenMoods.add(info.mood);
        moods.push(info);
        if (!primaryCls) primaryCls = info.cls;
      }
    }

    if (moods.length > 0 && (kind === 'dialogue' || kind === 'action')) {
      const pillWrap = node('span', 'voice-mood-strip');
      for (const m of moods.slice(0, 2)) {
        const pill = node('span', 'voice-mood-tag', m.label);
        pill.dataset.mood = m.mood;
        pillWrap.append(pill);
      }
      container.append(pillWrap);
    }

    const cleaned = raw
      .replace(/\[([^\]\r\n]{1,180})\]/g, (full, inner) => (isFishBracketTag(inner, kind) ? '' : full))
      .replace(/<\/?(?:whisper|emphasis|soft|fast|slow|stress|forceful|chinese|english|japanese|korean|cantonese|french|german|spanish)>/gi, '')
      .replace(/<\|phoneme_start\|>[^<\r\n]{1,40}<\|phoneme_end\|>/g, '')
      .replace(/<\|[^|\r\n]+\|>/g, '')
      .trim();

    const bodySpan = node('span', 'npc-prose-body' + (primaryCls ? (' ' + primaryCls) : ''));
    const anchorState = { count: 0 };
    const subtextParts = cleaned.split(/([｛{][^｜|}\r\n]+[｜|][^｝}\r\n]+[｝}])/g);
    const allowVeil = prefs.subtextMode !== 'direct' && !richOpts.inHistory && richOpts.isLastTurn !== false;

    for (const chunk of subtextParts) {
      if (!chunk) continue;
      const subMatch = /^[｛{]([^｜|}\r\n]+)[｜|]([^｝}\r\n]+)[｝}]$/.exec(chunk);
      if (subMatch) {
        const surfaceTxt = subMatch[1].trim();
        const innerTxt = subMatch[2].trim();
        const subKey = `${speaker || ''}|${surfaceTxt}|${innerTxt}`;
        const startVeiled = allowVeil && !revealedSubtextKeys.has(subKey);
        const ruby = node('ruby', 'subtext-ruby ' + (startVeiled ? 'is-veiled' : 'is-decoded'));
        ruby.tabIndex = 0;
        ruby.setAttribute('role', 'button');
        ruby.setAttribute('aria-expanded', String(!startVeiled));
        ruby.setAttribute('aria-label', startVeiled ? '轻划或点按剥开潜台词薄雾' : '点击透视或收起潜台词');
        ruby.title = startVeiled ? '轻划 / 按住 / 点按剥开潜台词' : '点击透视 / 收起潜台词';
        ruby.append(
          node('span', 'subtext-surface', surfaceTxt),
          node('rt', 'subtext-rt', innerTxt)
        );
        const revealVeil = () => {
          if (!ruby.classList.contains('is-veiled')) return false;
          ruby.classList.remove('is-veiled');
          ruby.classList.add('is-decoded', 'is-peel-flash');
          ruby.setAttribute('aria-expanded', 'true');
          revealedSubtextKeys.add(subKey);
          if (revealedSubtextKeys.size > 200) {
            const oldest = revealedSubtextKeys.values().next().value;
            if (oldest !== undefined) revealedSubtextKeys.delete(oldest);
          }
          hapticCue('heartbeat');
          uiCue('veil_peel', { force: true });
          setTimeout(() => ruby.classList.remove('is-peel-flash'), 420);
          return true;
        };
        let dragStartX = null;
        let dragStartY = null;
        let holdTimer = null;
        let consumedGesture = false;
        const clearHold = () => {
          if (holdTimer !== null) {
            clearTimeout(holdTimer);
            holdTimer = null;
          }
        };
        ruby.addEventListener('pointerdown', ev => {
          ev.stopPropagation();
          consumedGesture = false;
          dragStartX = typeof ev.clientX === 'number' ? ev.clientX : null;
          dragStartY = typeof ev.clientY === 'number' ? ev.clientY : null;
          clearHold();
          if (ruby.classList.contains('is-veiled')) {
            holdTimer = setTimeout(() => {
              holdTimer = null;
              if (revealVeil()) consumedGesture = true;
            }, 240);
          }
        });
        ruby.addEventListener('pointermove', ev => {
          if (dragStartX === null || !ruby.classList.contains('is-veiled')) return;
          const dx = Math.abs((ev.clientX || 0) - dragStartX);
          const dy = Math.abs((ev.clientY || 0) - (dragStartY ?? ev.clientY ?? 0));
          if (dy > 10 && dy >= dx) {
            clearHold();
            return;
          }
          if (dx >= 18 && dx > dy * 1.3) {
            clearHold();
            if (revealVeil()) consumedGesture = true;
            dragStartX = null;
            dragStartY = null;
          }
        });
        ruby.addEventListener('pointerup', ev => {
          ev.stopPropagation();
          clearHold();
          dragStartX = null;
          dragStartY = null;
        });
        ruby.addEventListener('pointercancel', () => {
          clearHold();
          dragStartX = null;
          dragStartY = null;
        });
        const toggleSub = ev => {
          ev.stopPropagation();
          if (consumedGesture) {
            consumedGesture = false;
            return;
          }
          if (ruby.classList.contains('is-veiled')) {
            revealVeil();
            return;
          }
          haptic(6);
          uiCue('tap');
          const nextDecoded = !ruby.classList.contains('is-decoded');
          ruby.classList.toggle('is-decoded', nextDecoded);
          ruby.setAttribute('aria-expanded', String(nextDecoded));
        };
        ruby.onclick = toggleSub;
        ruby.onkeydown = ev => {
          if (ev.key === 'Enter' || ev.key === ' ') {
            ev.preventDefault();
            toggleSub(ev);
          }
        };
        bodySpan.append(ruby);
      } else {
        appendEnrichedSegment(bodySpan, chunk, kind, charStats, anchorState, loreSeen, speaker);
      }
    }
    container.append(bodySpan);
  }

  function appendPlayerRichText(container, rawText, loreSeen) {
    const parts = String(rawText || '').split(/([（(][^）)]+[）)])/g);
    for (const part of parts) {
      if (!part) continue;
      if (/^[（(].+[）)]$/.test(part)) {
        container.append(node('span', 'player-bracket', part));
      } else {
        appendTextWithLoreGlosses(container, part, loreSeen, '徐志北');
      }
    }
  }

  function quoteLineToInput(speaker, rawText) {
    const clean = stripVoiceTags(rawText || '').trim().replace(/\s+/g, ' ');
    const snippet = clean.length > 22 ? (clean.slice(0, 22) + '…') : clean;
    if (!$('input')) return;
    haptic(8);
    if (deckCollapsed) {
      deckCollapsed = false;
      controls();
      sizing();
    }
    const text = '（我看向' + speaker + '）「' + snippet + '」——';
    syncDraftInputs(text);
    save();
    if (isMobileViewport()) {
      openComposerSheet({ focus: true });
    } else {
      syncInputHeight($('input'));
      $('input').focus();
      controls();
      sizing();
    }
    toast('已引用' + speaker + '的台词至输入框');
  }

  function buildScenePlate(loc, still, clockStr, turnId) {
    const btn = node('button', 'cinema-plate is-scene');
    btn.type = 'button';
    btn.dataset.plateId = 'scene:' + turnId + ':' + loc;
    const frame = node('div', 'cinema-plate-frame');
    const im = node('img', 'cinema-plate-img');
    im.src = withThumb(still.url, 'plate');
    im.alt = loc + '场景空镜';
    im.loading = 'lazy';
    im.decoding = 'async';
    const tag = node('span', 'cinema-plate-tag', '场景空镜');
    const cap = node('div', 'cinema-plate-caption');
    const titles = node('div', 'cinema-plate-titles');
    titles.append(node('strong', '', loc), node('span', '', clockStr || '当前空间坐标'));
    cap.append(titles, node('span', 'cinema-plate-hint', '空镜 ↗'));
    frame.append(im, node('div', 'cinema-plate-scrim'), tag, cap);
    btn.append(frame);
    btn.onclick = ev => {
      ev.stopPropagation();
      haptic(8);
      openSceneLens(loc);
    };
    return btn;
  }

  function buildCharPlate(speaker, asset, subText, turnId, plateOpts = {}) {
    const btn = node('button', 'cinema-plate is-char');
    btn.type = 'button';
    btn.dataset.plateId = 'char:' + turnId + ':' + speaker + ':' + asset.slot;
    const plateSrc = withThumb(asset.url, 'plate');
    const frame = node('div', 'cinema-plate-frame');
    const bg = node('img', 'cinema-plate-backdrop');
    bg.src = plateSrc;
    bg.alt = '';
    bg.setAttribute('aria-hidden', 'true');
    bg.loading = 'lazy';
    bg.decoding = 'async';
    const im = node('img', 'cinema-plate-img');
    im.src = plateSrc;
    im.alt = speaker + '剧照';
    im.loading = 'lazy';
    im.decoding = 'async';
    frame.append(bg, node('div', 'cinema-plate-scrim'), im);
    if (asset.label) {
      frame.append(node('span', 'cinema-plate-tag is-char-tag', asset.label));
    }

    const cMeta = CHAR_META[speaker] || {};
    const foot = node('div', 'cinema-plate-foot');
    const meta = node('div', 'cinema-plate-meta');
    const heading = node('div', 'cinema-plate-heading');
    heading.append(node('strong', 'cinema-plate-name', speaker));
    if (cMeta.relation) {
      heading.append(node('span', 'cinema-plate-relation', cMeta.relation));
    }
    const cleanSub = cMeta.role || subText || '同席聚焦';
    meta.append(
      heading,
      node('span', 'cinema-plate-sub', cleanSub)
    );
    if (plateOpts.isFirstEver && cMeta.firstGlance) {
      meta.append(node('span', 'cinema-plate-glance', cMeta.firstGlance));
    }
    foot.append(meta, node('span', 'cinema-plate-hint', '细赏 ↗'));

    btn.append(frame, foot);
    bindHoldGaze(btn, speaker, { slot: asset.slot });
    return btn;
  }

  function entry(kind, speaker, text, id, opts = {}) {
    const isPlayer = speaker === '徐志北';
    const isThought = kind === 'thought';
    const isNpcAction = !isPlayer && kind === 'action';
    const isCompactHead = isNpcAction || isThought;
    const thoughtAccess = (!isPlayer && isThought) ? getNpcThoughtAccess(speaker) : null;
    const isInsightLocked = Boolean(thoughtAccess && !thoughtAccess.canReveal);
    const whisper = !isPlayer && kind === 'dialogue' && isWhisperLine(text);
    const charHasImg = Boolean(speaker && (kind === 'dialogue' || kind === 'action' || isThought) && hasCharacterPortrait(speaker));
    const noAvatarCls = (!isPlayer && (kind === 'dialogue' || kind === 'action' || isThought) && !charHasImg) ? ' no-avatar' : '';
    const focusHero = (!isPlayer && kind === 'narration') ? primaryPortraitHero(snapshot?.world) : '';
    const isLiveTurn = !opts.inHistory && !opts.isHistoricTurn;
    const cStats = (isLiveTurn && !isPlayer && speaker && PEOPLE.includes(speaker))
      ? getLiveCharStats(speaker)
      : (isLiveTurn && focusHero ? getLiveCharStats(focusHero) : null);
    const el = node(
      'article',
      'msg ' + kind + (isPlayer ? ' player' : '') + noAvatarCls + (whisper ? ' is-whisper' : '') + (isInsightLocked ? ' is-insight-locked' : '') + (opts.isPreview ? ' is-preview' : '') + (opts.isHistoricTurn ? ' is-historic' : '')
    );
    const canVoiceMsg = !opts.isPlayerInput && (kind === 'narration' || kind === 'dialogue' || kind === 'action' || (isThought && !isInsightLocked))
      && Boolean(resolveVoiceSpeaker(
        { kind, speaker: kind === 'narration' ? '' : speaker, text, isPlayerInput: opts.isPlayerInput },
        null,
        { allowNpcThought: isThought && !isPlayer && !isInsightLocked }
      ));
    const isD3Msg = kind === 'dialogue' && !opts.inHistory && isDrama3Speaker(speaker);
    const vdTag = (opts.voiceDirectorPolished ? 'vd1:' : '') + (opts.voiceScript ? String(opts.voiceScript).length : 0);
    const voiceRenderTag = ':vr:' + (canVoiceMsg ? '1' : '0') + (isD3Msg ? 'd' : '') + (opts.isPreview ? 'p' : '') + ':' + vdTag;
    el.dataset.messageId = id;
    if (isThought && !isPlayer) {
      el._thoughtMeta = { id, speaker: speaker || '', text: String(text || '') };
    }
    el.dataset.renderKey = isThought
      ? ('msg:' + id + ':ins:' + (isPlayer ? 'host' : (thoughtAccess.canReveal ? 'open' : (thoughtAccess.unlocked ? 'off' : 'lock'))))
      : ('msg:' + id + voiceRenderTag);
    el.dataset.msgTextSig = isInsightLocked
      ? ('thought|' + (speaker || '') + '|locked|' + String(text || '').length)
      : (kind + '|' + (speaker || '') + '|' + String(text || '').slice(0, 120) + '|' + String(text || '').length);
    if (speaker) el.dataset.speaker = speaker;
    if (cStats && isLiveTurn) {
      if (cStats.desire >= 85 || cStats.orgasm >= 75) el.dataset.arousal = 'peak';
      else if (cStats.desire >= 70 || cStats.orgasm >= 50) el.dataset.arousal = 'high';
      if (cStats.stamina <= 15) el.dataset.defense = 'blackout';
      else if (cStats.shame < 40) el.dataset.defense = 'melted';
      else if (cStats.shame > 80) el.dataset.defense = 'guarded';
    }
    el.setAttribute('aria-label', kind === 'narration' ? '旁白' : speaker + (kind === 'action' ? '的动作' : (isThought ? '的心声' : '的对白')));

    if (kind === 'narration') {
      const showFullMark = opts.showNarrationMark !== false || Boolean(opts.previewTag);
      const mark = node('div', showFullMark ? 'narration-mark' : 'narration-mark is-compact');
      if (showFullMark) {
        const diamond = svgEl('svg', { viewBox: '0 0 12 12', class: 'narration-diamond', 'aria-hidden': 'true' });
        diamond.append(svgEl('path', { d: 'M6 1 11 6 6 11 1 6Z', fill: 'currentColor' }));
        mark.append(diamond, node('span', '', '旁白'), diamond.cloneNode(true));
        if (opts.previewTag) mark.append(node('span', 'stream-preview-tag', opts.previewTag));
      }
      if (resolveVoiceSpeaker({ kind, speaker: '', text })) {
        const actions = node('span', 'msg-head-actions');
        const replay = node('button', 'msg-replay-btn');
        replay.type = 'button';
        replay.setAttribute('aria-label', '重听本段旁白');
        replay.title = '重听旁白';
        replay.append(icon('volume', 'chip-svg'), makeSpeakingWave('is-in-btn'));
        replay.onclick = e => {
          e.stopPropagation();
          haptic(8);
          unlock();
          const wasMuted = !cache.voice;
          cache.voice = true;
          save();
          if (wasMuted) syncVoicePlaybackPref(true);
          void speak({ kind, speaker: '', text }, id);
        };
        actions.append(replay);
        mark.append(actions);
      }
      el.append(mark);
    } else if (kind === 'handoff') {
      const h = node('div', 'message-heading');
      h.append(icon('scroll', 'chip-svg'), node('span', '', speaker));
      el.append(h);
    } else {
      if (charHasImg && !isCompactHead) {
        const im = node('img', 'avatar');
        const thumb = resolveCharacterAsset(speaker, { slot: 'into' });
        im.src = withThumb(thumb?.url || image(speaker, 'into.png'), 'avatar');
        im.alt = '';
        im.loading = 'lazy';
        im.decoding = 'async';
        im.onerror = () => {
          im.remove();
          if (!isPlayer) el.classList.add('no-avatar');
        };
        if (!isPlayer) {
          im.style.cursor = 'pointer';
          bindHoldGaze(im, speaker, { whisper });
        }
        el.append(im);
      }
      const h = node('div', isCompactHead ? ('message-heading ' + (isThought ? 'thought-heading' : 'action-heading')) : 'message-heading');
      if (isCompactHead) {
        if (charHasImg) {
          const mini = node('img', isThought ? 'action-mini-avatar thought-mini-avatar' : 'action-mini-avatar');
          const thumb = resolveCharacterAsset(speaker, { slot: 'into' });
          mini.src = withThumb(thumb?.url || image(speaker, 'into.png'), 'avatar');
          mini.alt = '';
          mini.loading = 'lazy';
          mini.decoding = 'async';
          mini.style.cursor = 'pointer';
          mini.onerror = () => mini.remove();
          if (!opts.inHistory) bindHoldGaze(mini, speaker, { whisper: false });
          h.append(mini);
        } else {
          h.append(node('span', 'action-dot'));
        }
      }
      const nameSpan = node('span', 'msg-speaker-name', speaker);
      if (!isPlayer && !opts.inHistory) {
        nameSpan.style.cursor = 'pointer';
        bindHoldGaze(nameSpan, speaker, { whisper });
      }
      h.append(nameSpan);
      if (opts.showRelationChip && !isPlayer && !opts.inHistory && CHAR_META[speaker]?.shortBadge) {
        const relChip = node('button', 'speaker-rel-pill', CHAR_META[speaker].shortBadge);
        relChip.type = 'button';
        relChip.title = (CHAR_META[speaker].relation || '') + ' · 轻触速览';
        relChip.onclick = ev => {
          ev.stopPropagation();
          haptic(6);
          openLorePopover(speaker, relChip);
        };
        h.append(relChip);
      }
      if (kind === 'dialogue') h.append(node('span', 'kind-label dialogue-label', '对白'));
      if (kind === 'action') h.append(node('span', 'kind-label', '动作'));
      if (isThought) h.append(node('span', 'kind-label thought-label', '心声'));
      if (whisper) h.append(node('span', 'whisper-pill', '耳语'));
      if (kind === 'dialogue' && !opts.inHistory && isDrama3Speaker(speaker)) {
        const d3 = node('span', 'voice-d3-pill', 'D3');
        d3.title = 'Drama 3 导演声演';
        h.append(d3);
      }
      const stateStrip = node('div', 'msg-state-strip');
      if (cStats && !opts.inHistory) {
        if (cStats.pregnant) {
          stateStrip.append(node('span', 'micro-state-chip is-pregnant', '已确认'));
        } else if (cStats.phys?.pregnancy_stage === 'observed') {
          stateStrip.append(node('span', 'micro-state-chip is-latent', '尚未确认'));
        } else if (cStats.phys?.cycle_phase === '危险期' && (cStats.desire >= 45)) {
          stateStrip.append(node('span', 'micro-state-chip is-danger', '危险期'));
        }
        if (cStats.stamina <= 15) {
          stateStrip.append(node('span', 'micro-state-chip is-alert', '生理断电'));
        } else if (cStats.hasFluidLock) {
          stateStrip.append(node('span', 'micro-state-chip ' + (cStats.phys?.fluid_lock_suspended ? 'is-ease' : 'is-desire'), cStats.phys?.fluid_lock_suspended ? '体液锁定·缓' : '体液锁定'));
        }
        if (cStats.orgasm >= 50) {
          stateStrip.append(node('span', 'micro-state-chip is-climax', `高潮 ${cStats.orgasm}%`));
        }
        if (cStats.phys?.satiated) {
          stateStrip.append(node('span', 'micro-state-chip is-ease', '绝顶饱足'));
        } else if (cStats.phys?.masturbation_trace > 0) {
          stateStrip.append(node('span', 'micro-state-chip is-tension', '自渎余韵'));
        } else if (cStats.phys?.unrelieved_streak >= 1 && cStats.stamina > 15) {
          stateStrip.append(node('span', 'micro-state-chip is-desire', '连续投入'));
        }
        if (!cStats.phys?.satiated && cStats.mindCues.afterglow) {
          stateStrip.append(node('span', 'micro-state-chip is-tension', '余韵未平'));
        } else if (!cStats.phys?.satiated && cStats.mindCues.coyFluster) {
          stateStrip.append(node('span', 'micro-state-chip is-confusion', '心绪失守'));
        } else if (!cStats.phys?.satiated && cStats.mindCues.eased) {
          stateStrip.append(node('span', 'micro-state-chip is-ease', '戒备微松'));
        }
      }
      if (opts.previewTag) h.append(node('span', 'stream-preview-tag', opts.previewTag));
      if (opts.voiceDirectorPolished && kind === 'dialogue' && VOICED_SPEAKERS.has(speaker)) {
        const vdChip = node('span', 'voice-director-chip', '✦ 导演');
        vdChip.title = '已由语音导演按当前 Fish 档位精修声演标签（原文零改写）';
        h.append(vdChip);
      }
      if (!opts.isPlayerInput && (kind === 'dialogue' || kind === 'action' || (isThought && !isInsightLocked))) {
        const actions = node('span', 'msg-head-actions');
        const allowNpcThoughtReplay = isThought && !isPlayer && !isInsightLocked;
        if (resolveVoiceSpeaker({ kind, speaker, text, isPlayerInput: opts.isPlayerInput }, null, { allowNpcThought: allowNpcThoughtReplay })) {
          const voiceMsg = {
            kind,
            speaker,
            text,
            ...(opts.contextHint ? { context_hint: opts.contextHint } : {}),
            ...(opts.subtextHint ? { subtext_hint: opts.subtextHint } : {}),
            ...(opts.voiceScript ? { voice_script: opts.voiceScript } : {}),
            ...(opts.voiceScripts ? { voice_scripts: opts.voiceScripts } : {}),
            ...(opts.voiceDirectorPolished ? { voice_director_polished: true } : {})
          };
          const replay = node('button', 'msg-replay-btn');
          replay.type = 'button';
          replay.setAttribute('aria-label', isThought ? '重听本条心声' : '重听本句语音');
          replay.title = isThought ? '重听心声（免费）' : '重听语音';
          replay.append(icon('volume', 'chip-svg'), makeSpeakingWave('is-in-btn'));
          replay.onclick = e => {
            e.stopPropagation();
            haptic(8);
            unlock();
            const wasMuted = !cache.voice;
            cache.voice = true;
            save();
            if (wasMuted) syncVoicePlaybackPref(true);
            void speak(voiceMsg, id, allowNpcThoughtReplay ? { allowNpcThought: true } : {});
          };
          actions.append(replay);
          if (!opts.isPreview && kind === 'dialogue' && VOICED_SPEAKERS.has(speaker)) {
            const retake = node('button', 'msg-retake-btn');
            retake.type = 'button';
            retake.setAttribute('aria-label', '换一版演法');
            retake.title = '换一版演法（重演并覆盖缓存）';
            retake.append(icon('retake', 'chip-svg'));
            retake.onclick = e => {
              e.stopPropagation();
              haptic(10);
              unlock();
              const wasMuted = !cache.voice;
              cache.voice = true;
              save();
              if (wasMuted) syncVoicePlaybackPref(true);
              toast('正在为' + speaker + '换一版演法…');
              void speak(voiceMsg, id, { retake: true });
            };
            actions.append(retake);
            if (agyConfigCache?.voice_director?.channel_ready && opts.segmentId && Number.isInteger(opts.msgIndex)) {
              const vdBtn = node('button', 'msg-director-retake-btn', '✦');
              vdBtn.type = 'button';
              vdBtn.setAttribute('aria-label', '导演精修重演本句');
              vdBtn.title = '语音导演按当前档位精修本句标签并重演';
              vdBtn.onclick = async e => {
                e.stopPropagation();
                if (vdBtn.classList.contains('is-busy')) return;
                haptic(10);
                unlock();
                const wasMuted = !cache.voice;
                cache.voice = true;
                save();
                if (wasMuted) syncVoicePlaybackPref(true);
                vdBtn.classList.add('is-busy');
                toast('语音导演正在精修本句…');
                try {
                  const res = await api('voice-director/retake', {
                    segment_id: opts.segmentId,
                    message_index: opts.msgIndex,
                    tier: activeVoiceTier || 'free',
                    save_epoch: cache.epoch
                  }, 'POST', 65000);
                  if (res && res.ok && res.voice_script) {
                    const effT = res.tier || activeVoiceTier || 'free';
                    voiceMsg.voice_script = res.voice_script;
                    voiceMsg.voice_scripts = { ...(voiceMsg.voice_scripts || {}), [effT]: res.voice_script };
                    voiceMsg.voice_director_polished = true;
                    // 同步回写顶层 history 与 snapshot.history，确保刷新 DOM 与后续重听保留精修剧本及 ✦ 导演徽章
                    for (const listRef of [history, snapshot?.history]) {
                      if (!Array.isArray(listRef)) continue;
                      const targetSeg = listRef.find(seg => seg && seg.id === opts.segmentId);
                      const targetMsg = targetSeg?.messages?.[opts.msgIndex];
                      if (targetMsg) {
                        targetMsg.voice_script = res.voice_script;
                        targetMsg.voice_scripts = { ...(targetMsg.voice_scripts || {}), [effT]: res.voice_script };
                        targetMsg.voice_director_polished = true;
                      }
                    }
                    segmentDomCache.clear();
                    signature = '';
                    render();
                    toast('精修完成（' + (res.duration_ms || 0) + 'ms），正在重演…');
                    void speak(voiceMsg, id, { retake: true });
                  } else {
                    toast('导演精修未生效，已保留原演法');
                  }
                } catch (err) {
                  toast('导演精修失败：' + (err?.message || err));
                } finally {
                  vdBtn.classList.remove('is-busy');
                }
              };
              actions.append(vdBtn);
            }
          }
        }

        if (!isPlayer && kind === 'dialogue' && !opts.inHistory) {
          const quoteBtn = node('button', 'msg-micro-btn', '引用');
          quoteBtn.type = 'button';
          quoteBtn.title = '引用此句至输入框';
          quoteBtn.onclick = e => {
            e.stopPropagation();
            quoteLineToInput(speaker, text);
          };
          actions.append(quoteBtn);
        }

        if (!isPlayer && kind === 'dialogue' && !opts.inHistory) {
          const gazeBtn = node('button', 'msg-micro-btn' + (charHasImg ? ' is-gaze' : ''), charHasImg ? '凝视 ◉' : '档案 ◈');
          gazeBtn.type = 'button';
          gazeBtn.title = charHasImg ? '按住凝视，轻触全幅细赏' : '按住或轻触查看人物档案';
          bindHoldGaze(gazeBtn, speaker, { whisper });
          actions.append(gazeBtn);
        }
        if (actions.childElementCount > 0) h.append(actions);
      }
      el.append(h);
      if (stateStrip.childElementCount > 0) el.append(stateStrip);
    }

    const textEl = node('div', 'text');
    if (isPlayer) {
      appendPlayerRichText(textEl, text, opts.loreSeen);
    } else if (isInsightLocked) {
      const traceMsg = !thoughtAccess.unlocked
        ? (thoughtAccess.isHeroine ? '心绪暗涌，暂难窥透 · 需 Lv.1 洞察之瞳' : '心绪隐于眉眼之间，暂难窥透')
        : '心绪暗涌 · 洞察心声已关闭';
      const traceSpan = node('span', 'thought-locked-trace');
      traceSpan.append(
        node('span', 'gal-thought-trace-dot'),
        node('span', '', traceMsg)
      );
      textEl.append(traceSpan);
    } else {
      appendNpcRichText(textEl, text, speaker, kind, cStats, opts.loreSeen, {
        inHistory: Boolean(opts.inHistory),
        isLastTurn: opts.isLastTurn !== false
      });
    }
    el.append(textEl);
    return el;
  }

  function buildDiscoCheckBanners(turn, isLastTurn, w) {
    if (!turn || !isLastTurn || !w) return [];
    const cast = (w.cast || []).filter(n => PEOPLE.includes(n));
    if (!cast.length) return [];
    const speakersInTurn = new Set((turn.messages || []).map(m => m.speaker).filter(s => PEOPLE.includes(s)));
    const targets = speakersInTurn.size ? [...speakersInTurn] : cast.slice(0, 1);
    const changes = turn.settlement?.changes || [];
    const banners = [];

    for (const who of targets) {
      const st = getLiveCharStats(who);
      if (!st) continue;
      const charChanges = changes.filter(c => c.target === who);
      const hadShameDrop = charChanges.some(c => c.attribute === '羞耻' && c.delta < 0);
      const hadStaDrop = charChanges.some(c => c.attribute === '体力' && c.delta < 0);

      const physChecks = [];
      if (st.pregnant || st.phys?.pregnancy_stage === 'observed') {
        physChecks.push({tier: 'seep', badge: st.pregnant ? '已确认' : '尚未确认',
          text: `可以问问${who}想自己安排还是需要陪同，也可以另约时间。`});
      }
      if (st.phys?.masturbation_trace > 0) {
        physChecks.push({
          tier: 'seep',
          badge: '暗中自渎 · 把柄余韵',
          text: `${who}独处时借你气息暗中泄欲的余韵尚未散尽，面对你的目光时耳根发烫、底气尽失。`
        });
      }
      if (st.shame < 40 && st.affection > 75) {
        physChecks.push({
          tier: 'seep',
          badge: '相处提示 · 可以先问一问',
          text: `靠近前先听听${who}的想法。她也可以换个话题。`
        });
      }

      const passiveChecks = [];
      if (st.passiveLv >= 4) {
        const ctrlReady = st.mindCues.ready;
        passiveChecks.push({
          tier: 'deception',
          badge: ctrlReady ? '深渊支配 · 可提案' : '深渊支配 · 暂缓',
          text: ctrlReady ? `可以和${who}商量由谁带领。` : `等${who}方便时再商量。`
        });
      }
      if (st.mindCues.clarify) {
        passiveChecks.push({ tier: 'deception', badge: '认知欺诈滤镜 · 可澄清', text: `可向${who}说明原意，等她确认。` });
      }
      if (st.passiveLv >= 3 && (hadStaDrop || st.stamina <= 45)) {
        passiveChecks.push({
          tier: 'fatigue',
          badge: '心防瓦解 · 躯体疲倦',
          text: `${who}需要减轻负担，问问她想怎么休息。`
        });
      }
      if (st.passiveLv >= 1) {
        if (hadShameDrop && st.shame >= 65) {
          passiveChecks.push({
            tier: 'insight',
            badge: '洞察之瞳 · 留意回应',
            text: `${who}仍有顾虑，等她自己说说想法。`
          });
        } else if (st.mindCues?.coyFluster || st.mindCues?.afterglow) {
          passiveChecks.push({
            tier: 'insight',
            badge: '洞察之瞳 · 破绽捕捉',
            text: st.mindCues.coyFluster
              ? `${who}仍有些羞窘，留意她是否愿意继续。`
              : `${who}余韵未平，下一步可以重新商量。`
          });
        }
      }

      // Pair top physiology cue + top passive cue so neither occludes the other (up to 2 total)
      if (physChecks.length) banners.push(physChecks[0]);
      if (passiveChecks.length) banners.push(passiveChecks[0]);
      if (banners.length < 2 && physChecks.length > 1) banners.push(physChecks[1]);
      if (banners.length < 2 && passiveChecks.length > 1) banners.push(passiveChecks[1]);
      if (banners.length >= 2) break;
    }

    return banners.slice(0, 2).map(b => {
      const box = node('aside', 'disco-check-banner is-' + b.tier);
      const head = node('div', 'disco-check-head');
      head.append(node('strong', '', b.badge));
      box.append(head, node('p', 'disco-check-text', b.text));
      return box;
    });
  }

  function timeline(filter = 'all', opts = {}) {
    const out = [];
    const includePlates = Boolean(opts.includePlates && filter === 'all' && prefs.cinemaPlates);
    const inHistory = Boolean(opts.inHistory);
    const w = snapshot?.world;
    const va = w?.visual_assets;
    const curVaSig = va
      ? Object.keys(va.scenes || {}).sort().join(',') + '/' + Object.entries(va.characters || {}).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => k + ':' + Object.keys(v || {}).sort().join(',')).join(';')
      : '';
    if (!inHistory && filter === 'all') {
      if (segmentDomCacheEpoch !== cache.epoch || segmentDomCachePlates !== includePlates || segmentDomCacheVaSig !== curVaSig) {
        segmentDomCache.clear();
        segmentDomCacheEpoch = cache.epoch;
        segmentDomCachePlates = includePlates;
        segmentDomCacheVaSig = curVaSig;
      }
    }
    let prevKind = '';
    let lastPlateLoc = '';
    const seenCharSlot = new Map();
    const everSeenCharPlate = new Set();

    history.forEach((t, tIdx) => {
      const isLastTurn = tIdx === history.length - 1;
      const turnLoc = t.operation?.destination || t.location || (isLastTurn ? w?.location : '') || w?.location || '';
      const turnClock = t.settlement?.clock || (isLastTurn ? w?.progression?.runtime?.clock : null);
      const clockStr = turnClock ? formatGameClock(turnClock, isLastTurn ? (w?.weekday || '') : '') : '';
      const canCacheTurn = filter === 'all' && !inHistory && !isLastTurn
        && t.id !== snapshot?.playback?.segment_id
        && !(handoffPreview && handoffPreview.segmentId === t.id);

      let cacheKey = '';
      if (canCacheTurn) {
        const seenSig = Array.from(seenCharSlot.entries()).map(([k, v]) => k + '=' + v).join(',');
        const everSig = Array.from(everSeenCharPlate).sort().join(',');
        cacheKey = t.id + '|' + t.messages.length + '|' + (t.handoff || '') + '|' + (t.settlement ? '1' : '0') + '|' + insightAccessSig()
          + '|' + turnLoc + '|' + prevKind + '|' + lastPlateLoc + '|' + seenSig + '|' + everSig;
        const cached = segmentDomCache.get(cacheKey);
        if (cached) {
          segmentDomCache.delete(cacheKey);
          segmentDomCache.set(cacheKey, cached);
          for (const nd of cached.nodes) out.push(nd);
          prevKind = cached.endPrevKind;
          lastPlateLoc = cached.endPlateLoc;
          seenCharSlot.clear();
          for (const [k, v] of cached.endSeen) seenCharSlot.set(k, v);
          if (Array.isArray(cached.endEverSeen)) {
            everSeenCharPlate.clear();
            for (const k of cached.endEverSeen) everSeenCharPlate.add(k);
          }
          return;
        }
      }

      const turnNodes = [];
      const pushNode = el => {
        if (canCacheTurn) turnNodes.push(el);
        out.push(el);
      };
      const turnLoreSeen = inHistory ? null : new Set();
      const seenSpeakerInTurn = new Set();

      if (includePlates && turnLoc && turnLoc !== lastPlateLoc) {
        const still = resolveSceneStill(turnLoc, turnClock?.time);
        if (still) {
          const sp = buildScenePlate(turnLoc, still, clockStr, t.id);
          sp.dataset.renderKey = 'splate:' + t.id + ':' + turnLoc;
          pushNode(sp);
          prevKind = 'plate';
        }
        lastPlateLoc = turnLoc;
        seenCharSlot.clear();
      }

      if (filter === 'all' && t.selection?.option_id !== 'BEGIN') {
        pushNode(entry(t.input_kind === 'action' ? 'action' : 'dialogue', '徐志北', t.input, t.id + ':input', { inHistory, isPlayerInput: true, loreSeen: turnLoreSeen }));
        prevKind = 'player';
      }

      const turnMessages = (handoffPreview && handoffPreview.segmentId === t.id
        && handoffPreview.revealed > t.messages.length)
        ? handoffPreview.messages.slice(0, handoffPreview.revealed)
        : t.messages;
      const isHistoricTurn = inHistory || !isLastTurn;

      turnMessages.forEach((m, i) => {
        if (filter === 'settlement') return;
        if (filter === 'dialogue' && m.kind !== 'dialogue') return;

        if (includePlates && (m.kind === 'dialogue' || m.kind === 'action') && m.speaker && m.speaker !== '徐志北' && hasCharacterPortrait(m.speaker)) {
          const asset = resolveCharacterAsset(m.speaker, {
            location: turnLoc,
            time: turnClock?.time,
            whisper: m.kind === 'dialogue' && isWhisperLine(m.text),
            preferMood: isLastTurn
          });
          if (asset) {
            const prevSlot = seenCharSlot.get(m.speaker);
            const shouldInsert = !prevSlot || (isLastTurn && prevSlot !== asset.slot);
            if (shouldInsert) {
              const sub = [turnLoc, clockStr].filter(Boolean).join(' · ');
              const isFirstEver = !everSeenCharPlate.has(m.speaker);
              const cp = buildCharPlate(m.speaker, asset, sub, t.id + ':' + i, { isFirstEver });
              cp.dataset.renderKey = 'cplate:' + t.id + ':' + i + ':' + m.speaker + ':' + asset.slot + (isFirstEver ? ':first' : '');
              pushNode(cp);
              seenCharSlot.set(m.speaker, asset.slot);
              everSeenCharPlate.add(m.speaker);
              prevKind = 'plate';
            }
          }
        }

        const showNarrationMark = m.kind !== 'narration' ? true : prevKind !== 'narration';
        const showRelationChip = Boolean(
          m.speaker && m.speaker !== '徐志北'
          && (m.kind === 'dialogue' || m.kind === 'action')
          && !seenSpeakerInTurn.has(m.speaker)
        );
        if (showRelationChip) seenSpeakerInTurn.add(m.speaker);
        const contextHint = m.kind === 'dialogue' ? findAdjacentActionHint(turnMessages, i, m.speaker) : '';
        pushNode(entry(m.kind, m.speaker, m.text, t.id + ':' + i, {
          showNarrationMark, showRelationChip, inHistory, isHistoricTurn, contextHint,
          voiceScript: m.voice_script || '',
          voiceScripts: m.voice_scripts || null,
          voiceDirectorPolished: !!m.voice_director_polished,
          segmentId: t.id,
          msgIndex: i,
          loreSeen: turnLoreSeen
        }));
        prevKind = m.kind;
      });
      if (filter === 'all' && !inHistory && isLastTurn) {
        buildDiscoCheckBanners(t, isLastTurn, w).forEach((banner, bIdx) => {
          banner.dataset.renderKey = 'disco:' + t.id + ':' + bIdx;
          pushNode(banner);
        });
      }
      if (filter === 'all' && t.handoff) {
        pushNode(entry('handoff', '待处理', t.handoff, t.id + ':handoff', { inHistory }));
        prevKind = 'handoff';
      }
      if (t.settlement && (filter === 'settlement' || t.id !== snapshot?.playback?.segment_id)) {
        const sc = settlementCard(t.settlement, false);
        sc.dataset.renderKey = 'settle:' + t.id;
        pushNode(sc);
        prevKind = 'settlement';
      }
      if (canCacheTurn && cacheKey) {
        const maxCacheSize = 24;
        while (segmentDomCache.size >= maxCacheSize) {
          const firstKey = segmentDomCache.keys().next().value;
          if (firstKey === undefined) break;
          const evicted = segmentDomCache.get(firstKey);
          if (evicted?.nodes) {
            for (const nd of evicted.nodes) {
              if (nd?.classList?.contains('cinema-plate')) unobservePlateElement(nd);
            }
          }
          segmentDomCache.delete(firstKey);
        }
        segmentDomCache.set(cacheKey, {
          nodes: turnNodes,
          endPrevKind: prevKind,
          endPlateLoc: lastPlateLoc,
          endSeen: Array.from(seenCharSlot.entries()),
          endEverSeen: Array.from(everSeenCharPlate)
        });
      }
    });

    const readerPv = filter === 'all' ? activeReaderPreview() : null;
    if (readerPv) {
      const reqId = readerPv.request_id;
      const pvAction = readerPv.action || snapshot?.task?.action || '';
      const pvSelection = readerPv.selection || snapshot?.task?.selection || null;
      if (pvAction && pvSelection?.option_id !== 'BEGIN') {
        out.push(entry('action', '徐志北', pvAction, 'preview:' + reqId + ':input', { isPreview: true, inHistory, isPlayerInput: true }));
        prevKind = 'player';
      }
      const visible = readerPv.messages.slice(0, Math.max(1, readerPv.revealed || 1));
      const isRetainedErr = readerPv === retainedPreview && !active() && ['failed', 'interrupted'].includes(readerPv.status);
      const isRetainedRev = readerPv === retainedPreview && readerPv.status === 'awaiting_review';
      visible.forEach((m, i) => {
        const showNarrationMark = m.kind !== 'narration' ? true : prevKind !== 'narration';
        const isLast = i === visible.length - 1;
        const previewTag = isLast
          ? (isRetainedErr ? '结算受阻'
            : isRetainedRev ? '脉络待定'
            : readerPv.stage === 'settling_retry' ? '校准中' : '结算中')
          : '';
        const contextHint = m.kind === 'dialogue' ? findAdjacentActionHint(readerPv.messages, i, m.speaker) : '';
        out.push(entry(m.kind, m.speaker, m.text, 'preview:' + reqId + ':' + i, {
          showNarrationMark, isPreview: true, previewTag, inHistory, contextHint,
          voiceScript: m.voice_script || '',
          voiceScripts: m.voice_scripts || null,
          voiceDirectorPolished: !!m.voice_director_polished
        }));
        prevKind = m.kind;
      });
    }
    return out;
  }

  function rewardIconFor(attr) {
    if (attr === '好感' || attr === '怀孕') return { icon: 'heart', cls: 'is-heart' };
    if (attr === '积分') return { icon: 'coin', cls: '' };
    if (attr === '经验值') return { icon: 'sparkle', cls: '' };
    if (attr === '魅力') return { icon: 'sparkle', cls: 'is-charm' };
    if (attr === '商业嗅觉') return { icon: 'scales', cls: 'is-jade' };
    if (attr === '体力' || attr === '亲密耐力') return { icon: 'energy', cls: 'is-jade' };
    if (attr === '羞耻') return { icon: 'shield', cls: 'is-shield' };
    if (attr === '欲望' || attr === '宿主欲望' || attr === '堕落') return { icon: 'flame', cls: 'is-heart' };
    if (attr === '高潮' || attr === '内射' || attr === '射精临界') return { icon: 'droplet', cls: 'is-heart' };
    if (attr === '警惕' || attr === '发现等级') return { icon: 'eye', cls: 'is-vigilance' };
    if (typeof attr === 'string' && attr.endsWith('开发')) return { icon: 'flame', cls: 'is-charm' };
    return { icon: 'sparkle', cls: '' };
  }

  function rewardPillTone(c, baseCls) {
    const attr = c?.attribute || '';
    const d = Number(c?.delta || 0);
    if (attr === '警惕' || attr === '发现等级') return d > 0 ? 'is-negative' : 'is-jade';
    if (attr === '羞耻') return d < 0 ? 'is-shield' : '';
    if (attr === '高潮') return (c.after === 0 && Number(c.before) >= 40) ? 'is-heart' : (d < 0 ? '' : 'is-heart');
    if (attr === '怀孕') return 'is-heart';
    return d < 0 ? 'is-negative' : baseCls;
  }

  function changeDisplayPriority(c) {
    const attr = c?.attribute || '';
    const isHost = c?.target === '系统宿主';
    if (!isHost) {
      if (attr === '怀孕') return 1;
      if (attr === '好感') return 2;
      if (attr === '羞耻') return 3;
      if (attr === '欲望') return 4;
      if (attr === '堕落') return 5;
      if (attr === '高潮' || attr === '内射') return 6;
      if (attr.endsWith('开发')) return 7;
      if (attr === '体力') return 8;
      if (attr === '警惕' || attr === '发现等级') return 9;
      return 10;
    }
    if (attr === '警惕' || attr === '发现等级') return 11;
    if (attr === '亲密耐力' || attr === '宿主欲望' || attr === '射精临界') return 12;
    if (attr === '魅力' || attr === '商业嗅觉') return 13;
    if (attr === '积分' || attr === '经验值') return 14;
    return 15;
  }

  function appendChangePillContent(tag, c, mini) {
    const who = c.target === '系统宿主' ? '' : c.target + ' ';
    const attr = c.attribute || '';
    if (attr === '怀孕') {
      tag.append(node('span', '', who + (c.after === true ? '确诊怀孕' : '孕育状态变更')));
      return;
    }
    const sign = Number(c.delta) > 0 ? '+' : '';
    if (attr === '发现等级') {
      if (mini) {
        tag.append(node('span', '', who + '发现Lv.' + c.after));
      } else {
        tag.append(node('span', '', who + '发现 ' + sign + c.delta), node('span', 'pill-after', '→ Lv.' + c.after));
      }
      return;
    }
    const hasAfter = c.after !== undefined && c.after !== null && c.after !== '';
    if (mini) {
      tag.append(node('span', '', who + attr + ' ' + sign + c.delta + (hasAfter ? ('→' + c.after) : '')));
    } else {
      tag.append(node('span', '', who + attr + ' ' + sign + c.delta));
      if (hasAfter) tag.append(node('span', 'pill-after', '→ ' + c.after));
    }
  }

  let svgGradUid = 0;

  function buildSettlementMeterSvg(before, after, refunded, maximum = 100) {
    const cap = Math.max(100, Number(maximum || 100));
    const b = Math.max(0, Math.min(cap, Number(before) || 0));
    const a = Math.max(0, Math.min(cap, Number(after) || 0));
    const ref = Math.max(0, Number(refunded) || 0);
    const gid = 'settleMeterGrad-' + (++svgGradUid);
    const svg = svgEl('svg', {
      viewBox: '0 0 240 14',
      class: 'settlement-svg-meter',
      role: 'meter',
      'aria-label': '结算后体力 ' + a + ' / ' + cap,
      'aria-valuemin': '0',
      'aria-valuemax': String(cap),
      'aria-valuenow': String(a)
    });
    const defs = svgEl('defs');
    const grad = svgEl('linearGradient', { id: gid, x1: '0%', y1: '0%', x2: '100%', y2: '0%' });
    grad.append(
      svgEl('stop', { offset: '0%', 'stop-color': a < 20 ? '#d06161' : '#6db592' }),
      svgEl('stop', { offset: '100%', 'stop-color': a < 20 ? '#a83c3c' : '#f2daa9' })
    );
    defs.append(grad);
    svg.append(defs);

    const w = 236, ox = 2, y = 4, h = 6;
    svg.append(svgEl('rect', { x: ox, y, width: w, height: h, rx: 3, fill: 'var(--surface-3)' }));
    if (b > a) {
      svg.append(svgEl('rect', {
        x: ox, y, width: ((b / cap) * w).toFixed(1), height: h, rx: 3,
        fill: 'var(--gold)', 'fill-opacity': '0.2'
      }));
    }
    svg.append(svgEl('rect', {
      x: ox, y, width: Math.max(0, (a / cap) * w).toFixed(1), height: h, rx: 3,
      fill: 'url(#' + gid + ')'
    }));
    if (ref > 0 && a > 0) {
      const rw = Math.min(a, ref) / cap * w;
      const rx = Math.max(ox, ox + (a / cap) * w - rw);
      svg.append(svgEl('rect', {
        x: rx.toFixed(1), y, width: rw.toFixed(1), height: h, rx: 3,
        fill: '#8be0b6', 'fill-opacity': '0.55'
      }));
    }
    for (const tick of [25, 50, 75]) {
      const tx = (ox + (tick / 100) * w).toFixed(1);
      svg.append(svgEl('line', { x1: tx, y1: y, x2: tx, y2: y + h, stroke: 'var(--bg)', 'stroke-width': '1', 'stroke-opacity': '0.55' }));
    }
    const markerX = (ox + (a / cap) * w).toFixed(1);
    svg.append(svgEl('circle', { cx: markerX, cy: y + h / 2, r: 3.4, fill: '#f6e2b8', stroke: 'var(--bg)', 'stroke-width': '1.2' }));
    return svg;
  }

  function settlementCard(s, foldable = false, dismissKey = '') {
    const isFolded = foldable && settlementFolded;
    const box = node('section', 'settlement-card game-settlement' + (s.phase === 'resting' ? ' resting' : s.sleep_completed ? ' rested' : '') + (isFolded ? '' : ' is-expanded'));
    const changes = s.changes || [];
    const rewards = changes
      .filter(c => c.target !== '系统宿主' || c.attribute !== '体力')
      .slice()
      .sort((a, b) => changeDisplayPriority(a) - changeDisplayPriority(b));
    const stateNotes = Array.isArray(s.state_notes) ? s.state_notes : [];
    const im = (s.intimate_meta && typeof s.intimate_meta === 'object') ? s.intimate_meta : {};

    const buildRewardPills = (cls, mini = false) => {
      const wrap = node('div', cls);
      const list = mini ? rewards.slice(0, 3) : rewards;
      list.forEach((c, idx) => {
        const meta = rewardIconFor(c.attribute);
        const tone = rewardPillTone(c, meta.cls);
        const tag = node('span', 'reward-pill ' + (mini ? 'is-mini ' : '') + tone);
        if (!mini) tag.style.animationDelay = (Math.min(idx, 10) * 45) + 'ms';
        tag.append(icon(meta.icon));
        appendChangePillContent(tag, c, mini);
        wrap.append(tag);
      });
      if (mini && rewards.length > 3) {
        wrap.append(node('span', 'reward-pill is-mini is-more', '+' + (rewards.length - 3) + '项'));
      }
      return wrap;
    };

    const makeMilestonePills = () => {
      const list = [];
      if (im.synced_climax) {
        const p = node('span', 'reward-pill is-heart');
        const cGain = Number(im.charm_milestone_gain || 0);
        p.append(icon('sparkle'), node('span', '', cGain > 0 ? '同频绝顶 · 魅力+1' : '同频绝顶'));
        list.push(p);
      }
      const ksAdded = Array.isArray(im.keepsakes_added) ? im.keepsakes_added : [];
      if (ksAdded.length) {
        const btn = node('button', 'settlement-action-pill is-jade');
        btn.type = 'button';
        btn.append(icon('gift'), node('span', '', '新增珍藏 +' + ksAdded.length));
        btn.onclick = () => openHub('bag');
        list.push(btn);
      }
      for (const m of (Array.isArray(im.dev_milestones) ? im.dev_milestones : [])) {
        if (!m || !m.heroine) continue;
        const p = node('span', 'reward-pill is-charm');
        p.append(icon('flame'), node('span', '', m.heroine + ' ' + (m.label || m.zone || '部位') + ' Lv.' + m.level));
        list.push(p);
      }
      for (const n of stateNotes) {
        if (n && n.kind === 'vigilance_pos') {
          const p = node('span', 'reward-pill is-negative');
          p.append(icon('eye'), node('span', '', n.text.replace(/^徐承邺行踪变化：/, '徐承邺 ')));
          list.push(p);
        }
      }
      if (im.stealth_alert) {
        const p = node('span', 'reward-pill is-negative');
        p.append(icon('eye'), node('span', '', '隔墙声响预警'));
        list.push(p);
      }
      return list;
    };

    const ribbon = node('div', 'settlement-ribbon');
    const left = node('div', 'settlement-ribbon-left');
    const mark = node('span', 'reward-mark');
    mark.append(icon(s.sleep_completed ? 'moon' : s.phase === 'resting' ? 'clock' : 'scales'));

    const highlight = stateNotes.find(n => n?.level === 'milestone' && n.text && n.text.length <= 40);
    const shortTitle = s.sleep_completed ? '安稳醒来' : s.phase === 'resting' ? '需要休整' : highlight?.text || (s.task_completed ? '委托完成' : '本幕结算');
    const badgeText = s.kind === 'pause' ? '免费暂停' : s.kind === 'item' ? '道具恢复' : s.kind === 'rest' ? '免费休息' : '实付 ' + s.net_cost + ' 体力';
    left.append(mark, node('span', 'settlement-summary-title', shortTitle), node('span', 'settlement-badge', badgeText));

    const pendingItems = Array.isArray(s.task_after?.pending_items)
      ? s.task_after.pending_items.filter(Boolean)
      : (s.task_after?.pending_item ? [s.task_after.pending_item] : []);
    const hasPendingReward = pendingItems.length > 0;
    const shopAdded = Array.isArray(s.shop_added) ? s.shop_added : [];
    const makeTaskPills = (mini = false) => {
      const list = [];
      if (shopAdded.length) {
        const btn = node('button', 'settlement-action-pill is-jade' + (mini ? ' is-mini' : ''));
        btn.type = 'button';
        btn.append(icon('shop'), node('span', '', '商城上架 +' + shopAdded.length + '件'));
        btn.onclick = () => {
          shopCatalog = null;
          openHub('shop');
        };
        list.push(btn);
      }
      if (s.task_completed || hasPendingReward) {
        const btn = node('button', 'settlement-action-pill is-jade' + (mini ? ' is-mini' : ''));
        btn.type = 'button';
        const pendLabel = s.task_completed
          ? '委托达成 · 领奖'
          : ('待领委托奖励' + (pendingItems.length > 1 ? (' ×' + pendingItems.length) : ''));
        btn.append(icon('gift'), node('span', '', pendLabel));
        btn.onclick = () => openHub('bag');
        list.push(btn);
      }
      if (s.task_issued && s.task_after?.current) {
        const btn = node('button', 'settlement-action-pill' + (mini ? ' is-mini' : ''));
        btn.type = 'button';
        btn.append(icon('scroll'), node('span', '', '新委托：' + s.task_after.current.title));
        btn.onclick = () => openHub('bag');
        list.push(btn);
      }
      return list;
    };

    if (foldable && !highlight && (rewards.length || shopAdded.length || s.task_completed || s.task_issued || hasPendingReward)) {
      const wrap = buildRewardPills('settlement-inline-pills', true);
      for (const pill of makeTaskPills(true)) wrap.append(pill);
      left.append(wrap);
    } else if (foldable && !highlight) {
      const wrap = node('div', 'settlement-inline-pills');
      const stChip = node('span', 'reward-pill is-mini');
      stChip.append(icon('energy'), node('span', '', s.stamina_before + '→' + s.stamina_after));
      wrap.append(stChip);
      left.append(wrap);
    }

    const actions = node('div', 'settlement-actions');
    const body = node('div', 'settlement-body' + (isFolded ? ' is-folded' : ''));
    if (foldable) {
      const foldBtn = node('button', 'settlement-fold-btn', isFolded ? '明细 ▾' : '收起 ▴');
      foldBtn.type = 'button';
      foldBtn.setAttribute('aria-expanded', String(!isFolded));
      foldBtn.onclick = () => {
        haptic(8);
        if (typeof uiCue === 'function') uiCue(settlementFolded ? 'sheet_open' : 'sheet_close');
        settlementFolded = !settlementFolded;
        foldBtn.setAttribute('aria-expanded', String(!settlementFolded));
        body.classList.toggle('is-folded', settlementFolded);
        box.classList.toggle('is-expanded', !settlementFolded);
        foldBtn.textContent = settlementFolded ? '明细 ▾' : '收起 ▴';
        sizing();
      };
      const dismissBtn = node('button', 'settlement-dismiss-btn');
      dismissBtn.type = 'button';
      dismissBtn.setAttribute('aria-label', '关闭结算提示');
      dismissBtn.append(icon('close', 'chip-svg'));
      dismissBtn.onclick = () => {
        haptic(6);
        if (typeof uiCue === 'function') uiCue('sheet_close');
        settlementDismissedId = dismissKey;
        $('settlement').hidden = true;
        sizing();
      };
      actions.append(foldBtn, dismissBtn);
    }
    ribbon.append(left, actions);
    box.append(ribbon);

    const balance = node('div', 'balance-line');
    const label = node('span', '');
    label.append(icon('energy', 'chip-svg'), node('span', '', '宿主体力'));
    balance.append(label, node('strong', '', s.stamina_before + ' → ' + s.stamina_after), node('span', 'balance-cap', '/ ' + (s.stamina_max || 100)));
    body.append(balance);

    body.append(buildSettlementMeterSvg(s.stamina_before, s.stamina_after, s.refunded, s.stamina_max));

    const fees = node('div', 'fee-line');
    for (const [key, value] of [['暂扣', s.reserved], ['返还', s.refunded], ['实耗', s.net_cost]]) {
      const part = node('span', '');
      part.append(node('small', '', key), node('b', '', String(value)));
      fees.append(part);
    }
    body.append(fees);
    const effort = [];
    if (s.cost_detail) effort.push(`原价 ${s.cost_detail.original} · 共省 ${s.cost_detail.original - s.net_cost} 体力`);
    if (s.kind === 'action' && s.intimate_discount) effort.push('续拍');
    if (s.kind === 'action' && s.endure_level) effort.push('续航 L' + s.endure_level);
    if (s.vigor_before !== s.vigor_after) effort.push(`耐力 ${s.vigor_before} → ${s.vigor_after}`);
    if (effort.length) body.append(node('p','round-receipt',effort.join(' · ')));

    const bodyTaskPills = makeTaskPills(false);
    const bodyMilestonePills = makeMilestonePills();
    if (rewards.length || bodyMilestonePills.length || bodyTaskPills.length) {
      const listEl = buildRewardPills('reward-list', false);
      for (const pill of bodyMilestonePills) listEl.append(pill);
      for (const pill of bodyTaskPills) listEl.append(pill);
      body.append(listEl);
    }

    if (s.item) {
      const note = node('p', 'item-receipt');
      note.append(icon('bag', 'chip-svg'), node('span', '', s.item.name + ' × ' + (s.item.quantity || 1) + ' · 恢复 ' + s.item.recovery + (s.item.overflow ? ' · 溢出 ' + s.item.overflow : '') + ' · 剩余额度 ' + s.item_budget));
      body.append(note);
    }
    if (shopAdded.length) {
      const quickShop = shopAdded.map(it => {
        const tag = it.unlocked === false ? '未解锁' : (it.unlocked === true ? '可购' : '');
        return (it.grade ? ('[' + it.grade + '] ') : '') + '「' + it.name + '」' + it.price + '分' + (tag ? ('·' + tag) : '');
      }).join(' ／ ');
      body.append(node('p', 'round-receipt', '商城定制已同步：' + quickShop));
    }
    if (s.closed_round) body.append(node('p', 'round-receipt', '记忆回合 ' + s.closed_round + ' 已收束入档'));
    if (s.phase === 'resting') body.append(node('p', 'round-receipt', '体力已低于阈值，请完成休整后再行动'));
    if (s.sleep_completed) body.append(node('p', 'round-receipt', '体力已恢复至满值 · 恢复道具额度已重置'));

    const detail = node('details', 'settlement-details');
    detail.append(node('summary', '', '展开本次明细 ▾'));
    const bill = s.cost_detail;
    if (bill) detail.append(node('p','',costPath(bill.tier,bill.original,bill.before_law,bill.quoted,s.net_cost,bill.floor,bill.entry) + ` · 实付 ${s.net_cost}`));
    if (s.item_budget != null) detail.append(node('p','',`补给剩余额度 ${s.item_budget} / 20`));
    if (changes.length) detail.append(node('p','settlement-subhead','实际变化 · 已含本次入账的奖励与抵扣'));
    for (const c of changes) {
      if (c.attribute === '怀孕') {
        detail.append(node('p', 'is-milestone', '✦ ' + c.target + ' · 怀孕 ' + (c.before ? '已孕' : '未孕') + ' → ' + (c.after ? '确诊怀孕' : '未孕')));
      } else {
        detail.append(node('p', '', c.target + ' · ' + c.attribute + ' ' + c.before + ' → ' + c.after + '（' + (c.delta > 0 ? '+' : '') + c.delta + '）'));
      }
    }
    const detailNotes = stateNotes.slice();
    if (!Array.isArray(s.state_notes)) {
      if (im.synced_climax) {
        const cGain = Number(im.charm_milestone_gain || 0);
        detailNotes.push({ level: 'milestone', text: cGain > 0 ? '达成同频绝顶（主角额外魅力 +1）' : '达成同频绝顶' });
      }
      for (const m of (Array.isArray(im.dev_milestones) ? im.dev_milestones : [])) {
        if (m && m.heroine) detailNotes.push({ level: 'milestone', text: m.heroine + ' ' + (m.label || m.zone || '部位') + '开发突破 Lv.' + m.level });
      }
      for (const ks of (Array.isArray(im.keepsakes_added) ? im.keepsakes_added : [])) {
        if (ks && ks.name) detailNotes.push({ level: 'milestone', text: '新增私密珍藏：' + (ks.owner ? (ks.owner + ' · ') : '') + '「' + ks.name + '」' });
      }
      if (Array.isArray(im.charm_penalty_reasons) && im.charm_penalty_reasons.length) {
        detailNotes.push({ level: 'warn', text: '魅力折损原因：' + im.charm_penalty_reasons.join('、') });
      }
      if (im.stealth_alert) detailNotes.push({ level: 'warn', text: '隔墙/同席声响过高，附近人物产生警觉' });
      for (const dev of (Array.isArray(im.high_risk_devices) ? im.high_risk_devices : [])) {
        if (dev && dev.name) detailNotes.push({ level: 'warn', text: '装置暴露风险偏高：' + dev.name + '（风险 ' + (dev.detected_risk ?? 0) + '%）' });
      }
    }
    for (const n of detailNotes) {
      if (!n || !n.text) continue;
      const lvl = n.level === 'warn' ? 'is-warn' : n.level === 'milestone' ? 'is-milestone' : '';
      const prefix = n.level === 'warn' ? '⚠ ' : n.level === 'milestone' ? '✦ ' : '· ';
      detail.append(node('p', lvl, prefix + (n.kind === 'buff' ? '本次效果 · ' : '') + n.text));
    }
    if (shopAdded.length) {
      const shopSum = shopAdded.map(it => {
        const stLabel = it.unlocked === false
          ? ('未解锁' + (it.unlock_text ? ('·' + it.unlock_text) : ''))
          : (it.unlocked === true ? '可立即兑换' : '');
        return (it.grade ? ('[' + it.grade + '] ') : '') + '「' + it.name + '」' + it.price + '分' + (stLabel ? ('（' + stLabel + '）') : '');
      }).join('、');
      detail.append(node('p', 'is-milestone', '✦ 商城定制上架：' + shopSum));
      for (const it of shopAdded) {
        if (it && it.desc) {
          detail.append(node('p', '', '· 「' + it.name + '」：' + it.desc));
        }
      }
    }
    if (Array.isArray(s.shop_rejected) && s.shop_rejected.length) {
      const rejText = s.shop_rejected.map(r => (typeof r === 'string' ? r : (r.name ? (r.name + '：' + (r.reason || '')) : (r.reason || JSON.stringify(r))))).filter(Boolean).join('；');
      if (rejText) detail.append(node('p', 'is-warn', '⚠ 商城定制拦截：' + rejText));
    }
    if (s.items_changed && !s.item) detail.append(node('p', '', '行囊库存已按实际增量更新'));
    if (s.task_after?.current) detail.append(node('p', '', '委托：' + s.task_after.current.title + ' · ' + s.task_after.current.status));
    if (pendingItems.length) {
      detail.append(node('p', '', '待领奖励' + (pendingItems.length > 1 ? ('（共 ' + pendingItems.length + ' 件）') : '') + '：' + pendingItems.join('、')));
    }
    if (Array.isArray(s.schedule_moves) && s.schedule_moves.length) {
      for (const mv of s.schedule_moves) {
        const who = mv.target || mv.name || '';
        const loc = mv.to || mv.location || '';
        const rsn = mv.reason ? ('（' + mv.reason + '）') : '';
        if (who && loc) detail.append(node('p', '', '日程流转：' + who + ' → ' + loc + rsn));
      }
    }
    if (s.leverage_triggered) {
      const levObj = typeof s.leverage_triggered === 'object' ? s.leverage_triggered : null;
      const levName = levObj ? (levObj.intel_name || levObj.intel_id || '护盾生效') : String(s.leverage_triggered);
      const remRaw = levObj ? levObj.remaining_charges : null;
      const rem = (remRaw !== null && remRaw !== undefined && Number.isFinite(Number(remRaw)) && !/（余\d+次）/.test(levName))
        ? ('，余 ' + Number(remRaw) + ' 次')
        : '';
      detail.append(node('p', '', '商业杠杆护盾：' + levName + '（越界掉好感减半 · 压制非目击警惕' + rem + '）'));
    }
    if (s.intel_consumed) {
      const icList = Array.isArray(s.intel_consumed) ? s.intel_consumed : [s.intel_consumed];
      const icParts = icList.map(it => {
        if (!it) return '';
        if (typeof it === 'string') return it;
        const nm = it.name || it.id || '';
        const tg = it.target ? ('（对象：' + it.target + '）') : '';
        const ef = it.effect_summary ? (' · ' + it.effect_summary) : '';
        return nm ? ('「' + nm + '」' + tg + ef) : '';
      }).filter(Boolean);
      if (icParts.length) detail.append(node('p', 'is-milestone', '✦ 消耗情报：' + icParts.join('；')));
    }
    if (s.clock) detail.append(node('p', '', '游戏时间：第' + s.clock.day + '天 ' + s.clock.time));
    const eventGroupLabels = {
      host_events: '宿主轨道',
      affection_events: '好感',
      shame_events: '羞耻',
      depravity_events: '堕落',
      ds_events: '生理欲望',
      vigilance_events: '监视',
    };
    const eventLines = [];
    if (s.events && typeof s.events === 'object') {
      for (const [grpKey, value] of Object.entries(s.events)) {
        const tags = Array.isArray(value)
          ? value.filter(Boolean)
          : (value && typeof value === 'object'
            ? Object.entries(value).flatMap(([who, values]) => (Array.isArray(values) ? values : []).map(tag => who + '·' + tag))
            : []);
        if (tags.length) {
          const grpLabel = eventGroupLabels[grpKey] || grpKey;
          eventLines.push(grpLabel + '：' + tags.join(' / '));
        }
      }
    }
    if (eventLines.length) {
      const evBlock = node('div', 'settlement-events-block');
      evBlock.append(node('p', 'settlement-subhead', '✦ 本幕触发'));
      for (const line of eventLines) {
        evBlock.append(node('p', 'muted', line));
      }
      detail.append(evBlock);
    }
    const calcNotes = Array.isArray(s.calc_notes) ? s.calc_notes.filter(cn => cn && cn.text) : [];
    if (calcNotes.length) {
      const calcBlock = node('div', 'settlement-calc-block');
      calcBlock.append(node('p', 'settlement-subhead', '来源与计算（' + calcNotes.length + '项）'));
      for (const cn of calcNotes) {
        const cls = cn.level === 'warn' ? 'is-warn' : cn.level === 'positive' ? 'is-positive' : 'muted';
        const mark = cn.level === 'warn' ? '⚠ ' : /封顶|上限/.test(cn.text) ? '上限 · ' : '· ';
        calcBlock.append(node('p', cls, mark + (cn.target && !cn.text.includes(cn.target) ? cn.target + ' · ' : '') + cn.text));
      }
      detail.append(calcBlock);
    }
    body.append(detail);
    box.append(body);
    return box;
  }

  function renderSettlement() {
    const box = $('settlement');
    const refund = snapshot?.task?.refund;
    if (hasPreview() && !refund) {
      box.hidden = true;
      return;
    }
    const s = refund ? null : snapshot?.settlement;
    const key = s?.request_id || (refund ? snapshot.task.request_id + ':refund' : '');
    const receiptSig = JSON.stringify([cache.epoch, key, refund?.amount, s?.cost_detail, s?.net_cost, s?.state_notes, s?.calc_notes]);
    if (!key) {
      box.hidden = true;
      box.dataset.id = '';
      box.replaceChildren();
      return;
    }
    if (box.dataset.id === key && box._receiptSig === receiptSig) {
      box.hidden = settlementDismissedId === key;
      return;
    }
    const hadPrev = Boolean(box.dataset.id && box.dataset.id !== key);
    box._receiptSig = receiptSig;
    box.dataset.id = key;
    settlementDismissedId = '';
    settlementFolded = true;
    box.hidden = false;
    box.replaceChildren();
    if (s) {
      box.append(settlementCard(s, true, key));
      if (initialSyncDone && gesture && hadPrev) {
        const im = s.intimate_meta || {};
        const notes = Array.isArray(s.state_notes) ? s.state_notes : [];
        const hasMilestone = Boolean(
          s.task_completed || im.synced_climax
          || (Array.isArray(im.dev_milestones) && im.dev_milestones.length)
          || (Array.isArray(im.keepsakes_added) && im.keepsakes_added.length)
          || (Array.isArray(s.shop_added) && s.shop_added.length)
          || notes.some(n => n && n.level === 'milestone')
        );
        const hasWarn = Boolean(
          im.stealth_alert || s.phase === 'resting'
          || notes.some(n => n && n.level === 'warn')
        );
        uiCue(hasMilestone ? 'reward' : (hasWarn ? 'warn' : 'settle'));
        spawnSensoryStamps(s);
      }
    } else if (refund) {
      const card = node('section', 'settlement-card game-settlement returned');
      const ribbon = node('div', 'settlement-ribbon');
      const left = node('div', 'settlement-ribbon-left');
      const mark = node('span', 'reward-mark');
      mark.append(icon('refund'));
      left.append(mark, node('span', 'settlement-summary-title', '预扣已返还'), node('span', 'settlement-badge', '+' + refund.amount + ' 体力'));
      if (refund.reason) left.append(node('span', 'muted', refund.reason));
      const dismissBtn = node('button', 'settlement-dismiss-btn');
      dismissBtn.type = 'button';
      dismissBtn.setAttribute('aria-label', '关闭返还提示');
      dismissBtn.append(icon('close', 'chip-svg'));
      dismissBtn.onclick = () => {
        haptic(6);
        uiCue('sheet_close');
        settlementDismissedId = key;
        box.hidden = true;
        sizing();
      };
      ribbon.append(left, dismissBtn);
      card.append(ribbon);
      box.append(card);
      if (initialSyncDone && gesture && hadPrev) uiCue('undo');
    }
  }

  /* ========================================================================
     Unified Game Hub Renderers (主角 / 人物 / 地图 / 行囊 / 系统)
     ======================================================================== */

  function buildStaminaDualRing(stamina, itemBudget, staminaMax = 100) {
    const stMax = Math.max(100, Number(staminaMax || 100));
    const st = Math.max(0, Math.min(stMax, stamina));
    const bud = Math.max(0, Math.min(20, itemBudget));
    const wrap = node('div', 'gauge-ring-wrap');
    wrap.setAttribute('role','img');
    wrap.setAttribute('aria-label',`体力 ${st} / ${stMax}，道具恢复额度 ${bud} / 20`);
    const svg = svgEl('svg', { viewBox: '0 0 124 124', class: 'gauge-ring-svg', 'aria-hidden': 'true' });

    const defs = svgEl('defs');
    const grad = svgEl('linearGradient', { id: 'hostStaminaGrad', x1: '0%', y1: '0%', x2: '100%', y2: '100%' });
    const c1 = st < 20 ? '#df7373' : st < 50 ? '#e6ba74' : '#7ecba4';
    const c2 = st < 20 ? '#a83c3c' : st < 50 ? '#b6833c' : '#d6b278';
    grad.append(
      svgEl('stop', { offset: '0%', 'stop-color': c1 }),
      svgEl('stop', { offset: '100%', 'stop-color': c2 })
    );
    defs.append(grad);
    svg.append(defs);

    // Outer Stamina Track & Value
    svg.append(
      svgEl('circle', { cx: 62, cy: 62, r: 52, fill: 'none', stroke: 'var(--surface-3)', 'stroke-width': 7 }),
      svgEl('circle', {
        cx: 62, cy: 62, r: 52, fill: 'none', stroke: 'url(#hostStaminaGrad)', 'stroke-width': 7,
        'stroke-linecap': 'round', 'stroke-dasharray': BIG_RING_C.toFixed(2),
        'stroke-dashoffset': (BIG_RING_C * (1 - st / stMax)).toFixed(2)
      }),
      // Inner Recovery Budget Track & Value
      svgEl('circle', { cx: 62, cy: 62, r: 41, fill: 'none', stroke: 'var(--line)', 'stroke-width': 3.5 }),
      svgEl('circle', {
        cx: 62, cy: 62, r: 41, fill: 'none', stroke: 'var(--gold)', 'stroke-width': 3.5,
        'stroke-linecap': 'round', 'stroke-dasharray': INNER_RING_C.toFixed(2),
        'stroke-dashoffset': (INNER_RING_C * (1 - bud / 20)).toFixed(2),
        'stroke-opacity': '0.85'
      })
    );

    const center = node('div', 'gauge-center-label');
    center.append(node('strong', '', String(st)), node('span', '', '体力 / ' + stMax));
    wrap.append(svg, center);
    return wrap;
  }

  function buildRadarSvg(stats, accent) {
    const axes = [
      { key: '好感', label: '好感' },
      { key: '羞耻', label: '羞耻' },
      { key: '体力', label: '体力' },
      { key: '欲望', label: '欲望' },
      { key: '堕落', label: '堕落' }
    ];
    const cx = 140, cy = 122, R = 74;
    const svg = svgEl('svg', { viewBox: '0 0 280 244', class: 'radar-svg', role: 'img', 'aria-label': '角色五维属性图' });

    const defs = svgEl('defs');
    const fillGrad = svgEl('radialGradient', { id: 'radarFillGrad', cx: '50%', cy: '50%', r: '55%' });
    fillGrad.append(
      svgEl('stop', { offset: '0%', 'stop-color': accent, 'stop-opacity': '0.46' }),
      svgEl('stop', { offset: '100%', 'stop-color': accent, 'stop-opacity': '0.14' })
    );
    defs.append(fillGrad);
    svg.append(defs);

    const pt = (i, ratio) => {
      const a = -Math.PI / 2 + (i * 2 * Math.PI) / 5;
      return [cx + Math.cos(a) * R * ratio, cy + Math.sin(a) * R * ratio];
    };

    for (const level of [0.25, 0.5, 0.75, 1]) {
      const pts = axes.map((_, i) => pt(i, level).map(n => n.toFixed(1)).join(',')).join(' ');
      svg.append(svgEl('polygon', { points: pts, class: 'radar-grid' }));
    }

    const polyPoints = [];
    const dots = [];
    axes.forEach((ax, i) => {
      const [ox, oy] = pt(i, 1);
      svg.append(svgEl('line', { x1: cx, y1: cy, x2: ox.toFixed(1), y2: oy.toFixed(1), class: 'radar-axis' }));
      const rawVal = stats[ax.key]?.num ?? 0;
      const ratio = Math.max(0.08, Math.min(1, rawVal / 100));
      const [vx, vy] = pt(i, ratio);
      polyPoints.push(vx.toFixed(1) + ',' + vy.toFixed(1));
      dots.push([vx, vy, rawVal]);

      const [lx, ly] = pt(i, 1.32);
      const anchor = Math.abs(lx - cx) < 12 ? 'middle' : lx > cx ? 'start' : 'end';
      const lbl = svgEl('text', { x: lx.toFixed(1), y: (ly - 3).toFixed(1), 'text-anchor': anchor, class: 'radar-label' });
      lbl.textContent = ax.label;
      const val = svgEl('text', { x: lx.toFixed(1), y: (ly + 12).toFixed(1), 'text-anchor': anchor, class: 'radar-val' });
      val.textContent = String(rawVal);
      svg.append(lbl, val);
    });

    svg.append(svgEl('polygon', {
      points: polyPoints.join(' '),
      fill: 'url(#radarFillGrad)',
      stroke: accent,
      'stroke-width': '2',
      'stroke-linejoin': 'round',
      class: 'radar-polygon'
    }));

    dots.forEach(([vx, vy]) => {
      svg.append(svgEl('circle', {
        cx: vx.toFixed(1), cy: vy.toFixed(1), r: 3.6,
        fill: '#171310', stroke: accent, 'stroke-width': 2
      }));
    });
    return svg;
  }

  function buildCityMapSvg(locations, presence, currentLoc, selectedLoc, onSelect) {
    const svg = svgEl('svg', { viewBox: '0 0 360 220', class: 'city-map-svg', role: 'img', 'aria-label': '城市地点分布图' });
    const coords = {};
    const extras = [];
    for (const loc of locations) {
      if (MAP_COORDS[loc]) coords[loc] = MAP_COORDS[loc];
      else extras.push(loc);
    }
    extras.forEach((loc, idx) => {
      const angle = (idx / Math.max(1, extras.length)) * Math.PI * 2;
      coords[loc] = { x: 180 + Math.cos(angle) * 120, y: 110 + Math.sin(angle) * 76, short: loc };
    });

    // Subtle decorative compass rings
    svg.append(
      svgEl('circle', { cx: 180, cy: 112, r: 84, fill: 'none', stroke: 'var(--line)', 'stroke-width': 0.8, 'stroke-dasharray': '2 6' }),
      svgEl('circle', { cx: 180, cy: 112, r: 42, fill: 'none', stroke: 'var(--line)', 'stroke-width': 0.7 })
    );

    // Connect architectural routes
    const pairs = [
      ['徐家主宅', '市中心顶层公寓'],
      ['徐家主宅', '公司'],
      ['市中心顶层公寓', '大学'],
      ['公司', '工作室'],
      ['大学', '工作室'],
      ['市中心顶层公寓', '公司']
    ];
    for (const [a, b] of pairs) {
      if (!coords[a] || !coords[b]) continue;
      const p1 = coords[a], p2 = coords[b];
      const mx = (p1.x + p2.x) / 2, my = (p1.y + p2.y) / 2 - 8;
      svg.append(svgEl('path', {
        d: `M${p1.x} ${p1.y} Q${mx} ${my} ${p2.x} ${p2.y}`,
        class: 'map-route'
      }));
    }

    // Active travel trajectory line from currentLoc -> selectedLoc
    if (selectedLoc && selectedLoc !== currentLoc && coords[currentLoc] && coords[selectedLoc]) {
      const p1 = coords[currentLoc], p2 = coords[selectedLoc];
      const mx = (p1.x + p2.x) / 2, my = (p1.y + p2.y) / 2 - 14;
      svg.append(svgEl('path', {
        d: `M${p1.x} ${p1.y} Q${mx} ${my} ${p2.x} ${p2.y}`,
        class: 'map-route is-active'
      }));
    }

    // Group people per location
    const occupants = {};
    for (const [who, info] of Object.entries(presence || {})) {
      if (!occupants[info.location]) occupants[info.location] = [];
      occupants[info.location].push(who);
    }

    const nodeGlyphPath = loc => {
      if (loc.includes('主宅')) return 'M-4.5 0 L0 -4.2 L4.5 0 M-3 0v3.8h6V0';
      if (loc.includes('公寓')) return 'M-3 4V-2.4L0 -5L3 -2.4V4M-1 1h2';
      if (loc.includes('公司')) return 'M-4.2 4V-3.6h3.2V4M1 4V-1.4h3.2V4';
      if (loc.includes('大学')) return 'M-4.5 -1.4L0 -4.5L4.5 -1.4M-3 -1.4v5M0 -1.4v5M3 -1.4v5M-4.5 3.6h9';
      if (loc.includes('工作室')) return 'M-3.4 -3.4h6.8v4.8h-6.8ZM-2 1.4L-3.4 4.4M2 1.4L3.4 4.4';
      return 'M0 -3.2L3.2 0L0 3.2L-3.2 0Z';
    };

    for (const loc of locations) {
      const pos = coords[loc];
      if (!pos) continue;
      const isHere = loc === currentLoc;
      const isSel = loc === selectedLoc;
      const g = svgEl('g', {
        class: 'map-node-group' + (isHere ? ' is-here' : '') + (isSel ? ' is-selected' : ''),
        tabindex: '0',
        role: 'button',
        'aria-label': loc + (isHere ? '（当前所在）' : '')
      });
      if (isHere) {
        const ring = svgEl('circle', { cx: pos.x, cy: pos.y, r: 12, class: 'map-beacon-ring', opacity: '0.65' });
        if (!reducedMotion()) {
          ring.append(
            svgEl('animate', { attributeName: 'r', values: '12;25', dur: '2.4s', repeatCount: 'indefinite' }),
            svgEl('animate', { attributeName: 'opacity', values: '0.85;0', dur: '2.4s', repeatCount: 'indefinite' })
          );
        }
        g.append(ring);
      }
      g.append(
        svgEl('circle', { cx: pos.x, cy: pos.y, r: 25, class: 'map-node-hit' }),
        svgEl('circle', { cx: pos.x, cy: pos.y, r: isHere || isSel ? 12 : 10.5, class: 'map-node-dot' }),
        svgEl('path', { d: nodeGlyphPath(loc), transform: `translate(${pos.x}, ${pos.y})`, class: 'map-node-glyph' })
      );
      const label = svgEl('text', { x: pos.x, y: pos.y + 25, class: 'map-node-label' });
      label.textContent = pos.short || loc;
      g.append(label);

      const whoList = (occupants[loc] || []).filter(n => n !== '徐志北');
      if (whoList.length) {
        const sub = svgEl('text', { x: pos.x, y: pos.y - 16, class: 'map-node-count' });
        sub.textContent = whoList.join(' · ');
        g.append(sub);
      }

      const activate = () => { haptic(8); onSelect(loc); };
      g.addEventListener('click', activate);
      g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); activate(); } });
      svg.append(g);
    }
    return svg;
  }

  const HOST_VITAL_GUIDE_KEYS = new Set(['体力', '亲密耐力', '宿主欲望', '射精临界', '道具恢复额度']);
  const CHAR_BAR_GUIDE_KEYS = new Set(['好感', '羞耻', '体力', '欲望', '堕落']);

  const STAT_GUIDE = {
    host: {
      '体力': {
        title: '当前体力',
        subtitle: '日常周旋与亲密拉扯的体能底盘',
        effect: '固定选项按标示档位预扣。自定义按最高档预扣，结算退差。续拍、续航与护底分别计算。',
        gain: '非亲密态下游戏时钟每跨完整 1 小时自然微缓气 +4（解锁「精力调息统筹」专长升至 +6/h 且单次封顶 30，短休至少 30 分钟额外 +15）；默认单次跨时封顶 +24；睡足整夜恢复至当前上限；使用恢复类道具回补（两整夜间上限 20）；触发首次深层突破等强肾上腺素节点时可即时回涌 +30。',
        loss: '每次有效行动均按烈度扣减；余额低于当前最低行动费用时休整。暂停和补给免费，累倒时魅力可能下降。',
        live: ctx => {
          const stMax = Math.max(100, Number(ctx.staminaMax || 100));
          const bonus = Math.max(0, stMax - 100);
          const parts = ['当前 ' + ctx.stamina + ' / ' + stMax + (bonus > 0 ? ('（基础100 + 法则+' + bonus + '）') : '')];
          if (ctx.endureLevel > 0) parts.push('宿主续航 L' + ctx.endureLevel + ' 生效中');
          if (ctx.sg?.active) parts.push('亲密护航生效中（锁底 ' + ctx.sg.floor + ' 不断电）');
          else if (ctx.stamina < 20) parts.push('体能偏低，建议补给或安稳休息');
          return parts.join(' · ');
        }
      },
      '亲密耐力': {
        title: '亲密耐力（精力）',
        subtitle: '深水纠缠中的持久续航与护航盾',
        effect: '决定亲密阶段的持久承压：耐力 ≥ 15 时可替当前体力托底（锁底 10 不断电）；魅力越高，每次释放消耗的耐力越少（<68 需 14，68–74 需 12，75 降为 11，85 降为 9，95 降为 8）。若耐力跌破 15，不仅失去锁底护航，且动作发沉令对方高潮推进倍率 -15%。',
        gain: '安稳整夜入睡后满额回满 100；非亲密跨小时自然回补（+8/小时，解锁「精力调息统筹」专长升至 +12/小时、释放耗耐 -2 且连战免 +3 惩罚）；使用体力 / 精力补给道具可同步回补 +15～+25；强肾上腺素突破可提振 +25。',
        loss: '亲密持续推进与临界释放会持续消耗耐力；临界达到 80 后连续维持 3 拍起每拍额外耗耐 2，满槽时额外耗耐 4。',
        live: ctx => {
          return `当前 ${ctx.vigor} / 100 · ` + (ctx.sg?.active ? `护底 ${ctx.sg.floor}` : '护底未生效') + ' · 释放与维持另计';
        }
      },
      '宿主欲望': {
        title: '宿主欲望（欲火）',
        subtitle: '蓄积的躁动张力与控欲临界火候',
        effect: '蓄满至 ≥ 85 会进入「控欲边缘」态，使对方高潮推进倍率额外 +10%；若连续 3 轮以上稳住不放则升入「极限控场」（对方高潮 +15%，但每轮额外消耗 2 点亲密耐力；引擎绝不代你失控）。',
        gain: '感官挑逗（+3）、近身亲密升温（+5～+22）、实质性侍奉（+3～+6），以及独处时把玩私密珍藏（+18）都会推高欲火；日常礼仪照料与意外擦碰不会虚涨欲火。',
        loss: '主动释放后大幅回落；更换地点（-15）、平静日常（-6）与长时间非亲密跨时（每小时 -5）会自然降温；整夜入睡后高欲留底 25，否则归零。',
        live: ctx => {
          const edge = Number(ctx.edgingStreak || 0);
          const tag = (ctx.desire >= 85 && edge >= 3) ? ('极限控场中（连蓄 ' + edge + ' 轮，高潮 +15% / 耐力 -2）')
            : ctx.desire >= 85 ? '已入控欲边缘（对方高潮 +10%）'
            : ctx.desire >= 60 ? '欲火灼烫，距控欲边缘还差 ' + (85 - ctx.desire) : '气息平稳';
          return '当前 ' + ctx.desire + ' / 100 · ' + tag;
        }
      },
      '射精临界': {
        title: '射精临界（快感累积）',
        subtitle: '单场针对主角下身的实质刺激进度（严守宿主主权）',
        effect: '仅在对方口/手/胸/足直接侍奉主角下身或核心性交时稳步攀升（单方面亲吻或爱抚女主胸/足/锁骨仅涨对方开发度与欲火，高欲下临界最多缓升至 25～40 封顶，绝不早泄）；受欲火倍率（0.90–1.15×）、核心性交高湿润顺滑（+1/+3）与不应期调制。80–99 进临射边缘，蓄满 100 进入满槽待决，引擎绝不代主角强射。',
        gain: '维持或放慢时，本拍可控增量减半并向下取整，实际体耗照计。已发生的结果照常记录。',
        loss: '释放后归零，恢复期为一至两拍。单独暂停免费，后续普通行动会自然降温。',
        live: ctx => {
          const c = Number(ctx.climax || 0);
          const r = Number(ctx.refractory || 0);
          if (r > 0 && c < 40) return '当前 ' + c + ' / 100 · 处于射后不应期（剩 ' + r + ' 轮，增速减半）';
          const st = c >= 100 ? '满槽待决（须由你自主定夺释放或强忍）' : c >= 80 ? '临射边缘（可卡控场或顺势同频）' : c >= 40 ? '快感攀升中' : '气息平稳';
          return '当前 ' + c + ' / 100 · ' + st;
        }
      },
      '道具恢复额度': {
        title: '道具恢复额度',
        subtitle: '两次安稳整夜之间的补给上限',
        effect: '两次整夜之间最多补充 20 点体力，扩容不增加额度。',
        gain: '睡足整夜后恢复至 20 / 20，跨零点不重置。',
        loss: '使用体力恢复类道具时按实际回复量扣减；额度耗尽后不再消耗补给品。',
        live: ctx => '剩余额度 ' + ctx.budget + ' / 20'
      },
      '积分': {
        title: '系统积分',
        subtitle: '深渊天平结算出的硬通货',
        effect: '用于在「系统商城」零体力兑换感官助兴器物、隐蔽布防装置、恢复补给及剧情定制稀缺品；魅力 ≥ 75 享 9 折，≥ 85 享 85 折。',
        gain: '每段有效互动按「情欲侵蚀 / 日常守护 / 商业权力」三轨协同结算（主轨 100% + 次轨 50%；商业嗅觉 ≥ 80 时商业轨收益额外 +15%），完成委托任务亦可领赏 +20～+80（解锁「局势斡旋」专长再 +15%）。',
        loss: '在系统商城兑换道具时按折后标价扣除。',
        live: ctx => {
          const disc = ctx.charm >= 85 ? '当前享 85 折' : ctx.charm >= 75 ? '当前享 9 折' : '魅力达 75 起解锁商城折扣';
          return '当前余额 ' + ctx.points + ' · ' + disc;
        },
        action: () => ({ label: '前往系统商城 →', run: () => openHub('shop') })
      },
      '经验值': {
        title: '掌控经验值',
        subtitle: '沉淀于心智博弈中的支配阅历',
        effect: '用于在「人物名册」为每位女主零体力解锁定向被动（Lv.1 需 20、Lv.2 需 50、Lv.3 需 90、Lv.4 需 150），亦可在主角档案解锁 4 项「宿主全局专长」（商战/社交/隐秘/续航，45–60 EXP）。',
        gain: '与积分同源，随每轮互动三轨协同（主 100% + 次 50%，商业嗅觉 ≥ 80 时商业轨额外 +15%）同步积累，完成委托任务也可获赠 +12～+50（解锁「局势斡旋」专长再 +15%）。',
        loss: '在人物名册解锁女主定向被动阶梯，或在主角档案解锁「宿主全局专长」时按门槛消耗。',
        live: ctx => {
          const ready = ctx.readyPassives || [];
          if (ready.length) return '当前 ' + ctx.exp + ' · 可立即为 ' + ready.join('、') + ' 升阶被动';
          return '当前 ' + ctx.exp + ' · 攒足门槛即可零体力解锁被动或专长';
        },
        action: () => ({ label: '前往名册解锁被动 →', run: () => openHub('roster') })
      },
      '魅力': {
        title: '主角魅力',
        subtitle: '无声改写气场、容错与吸引力的个人磁力（底线 60）',
        effect: '低于 68 可直接问，68 恢复常态。75 可重提中断话题一次，商城九折。85 可私下澄清具体误会一次，商城八五折。95 可让她挑选邀约，100 可在魅力阶梯保存常用表达。',
        gain: '情欲温水攻心（同场限 1 次）、女主身体任意部位首次突破 Lv.2 或 Lv.3（+1）、与女主达成同频绝顶（单场限 1 次）；单轮常规净增上限 +1。',
        loss: '单轮最多折损 -2 且不低于 60：遭徐承邺目击撞破（-2）、引发强烈羞耻反噬（-1）、自身彻底力竭（-1），或对高羞耻低堕落女主冒进亮出私密珍藏对峙（-1）。',
        live: ctx => {
          const ct = ctx.cTier;
          if (ct) {
            return '当前 ' + ct.charm + '（' + (ct.name || '清俊克制') + '）' + (ct.next_at ? (' · 距下一阶还差 ' + Math.max(0, ct.next_at - ct.charm) + ' 点') : ' · 已登顶阶');
          }
          return '当前 ' + ctx.charm + ' / 100';
        }
      },
      '商业嗅觉': {
        title: '商业嗅觉',
        subtitle: '看穿资本暗流、掌局清场与压制风声的上位者权势（上限 100）',
        effect: '凭实际单据和经手人核对。60 可指出尺寸冲突，80 可拆谈费用，100 可对照两套有负责人的方案。买手在 30、60、80、100 分别享九二、八五、七五、六五折。杠杆需已核实并持有情报，门槛 60，商战统御降至 45。',
        gain: '在涉及商业情报、资本布局、股权筹码与职场博弈的行动中按深度独立结算 +4 / +8 / +20（解锁「商战统御」专长额外 +2 且商业轨积分/经验 +15%）；满 100 后所有溢出嗅觉自动按 1:2 折算积分与 1:1 折算经验，永不浪费。',
        loss: '一旦沉淀不会随时间自然衰减；每日动用「资本公关」或「再生暗牌」均 0 体力且不扣嗅觉数值。',
        live: ctx => {
          const levMin = ctx.hasLevPlus ? 45 : 60;
          const lv = ctx.biz >= 100 ? '继承者令箭（越界-25% · 每日公关最多-28 · 买手6.5折）'
            : ctx.biz >= 80 ? '上位者气场（越界-15% · 每日公关-18 · 买手7.5折 · 商业轨+15%）'
            : ctx.biz >= levMin ? '杠杆/公关已解锁（每日公关-10 · 距 80 阶上位者气场还差 ' + (80 - ctx.biz) + '）'
            : ctx.biz >= 30 ? '已跻身牌桌（买手9.2折 · 距杠杆与公关 ' + levMin + ' 阶还差 ' + (levMin - ctx.biz) + '）'
            : ctx.biz >= 10 ? '初探暗流（距 30 阶还差 ' + (30 - ctx.biz) + '）'
            : '尚未入门（距 10 阶还差 ' + (10 - ctx.biz) + '）';
          return '当前 ' + ctx.biz + ' / 100 · ' + lv;
        }
      }
    },
    char: {
      '好感': {
        title: '好感度',
        subtitle: '信任与相处机会',
        effect: '好感高时可以请求多留一会儿。有双方实际完成的事，才有继续商量或回访的依据。仍可拒绝重谈尚未解决的事。',
        gain: '基础安抚、深度交心、危机并肩、实际收礼和接受照料均有机会增进感情。',
        loss: '高防线时强推或冒犯会明显掉分；感官铺垫与商业杠杆均可有效减缓冲击。',
        live: ctx => {
          const notes = ['当前 ' + ctx.aff + ' / ' + (ctx.relation.aff_cap ?? 100)];
          if (ctx.name === '苏婉青') notes.push(ctx.relation.aff_cap === 95 ? '交底或交托私事后上限已开放' : '需本人交底或明确交托私事，才可升至 95');
          if (ctx.shame >= 90 && ctx.dep < 10) notes.push('长期顾虑仍在，四级被动保留这一限制');
          if (ctx.relation.hint) notes.push(ctx.relation.hint);
          return notes.join(' · ');
        }
      },
      '羞耻': {
        title: '羞耻防线',
        subtitle: '长期顾虑与表达分寸',
        effect: '羞耻较低时私下更方便直说需要，公开仍会顾及身份，低于 55 且高好感时身体会不自觉渗出欲意；天花板受堕落永久压制，确诊怀孕后锁顶 ≤ 35。',
        gain: '骤然清醒回神会触发耻感反弹；低堕落阶段安稳跨夜也会微幅回稳。',
        loss: '暧昧试探破冰、亲密推进、偷情潜行压迫、撞破私密自渎与命中招牌敏感带都会瓦解防线；即便后期长期羞耻很低，公开/遮蔽反差仍会激发短效瞬时羞耻灼热。',
        live: ctx => {
          const cap = ctx.shameCap;
          return '当前 ' + ctx.shame + ' · 当前天花板 ' + cap + (ctx.isPreg ? '（孕期永久锁顶 ≤35）' : ('（受堕落 ' + ctx.dep + ' 压制）'));
        }
      },
      '欲望': {
        title: '情欲燥热',
        subtitle: '感官沉溺与理智融化的即时火候',
        effect: '直接放大高潮推进并软化羞耻防线；常规刺激在 80 附近进入平台期，高湿润/招牌敏感/强反差可平滑推升，魅力压迫或心理羞辱可直接破百。',
        gain: '实际接触或明确的感官刺激可推动变化。官能效果需有本拍依据，短暂打断后可以先问是否继续。',
        loss: '非亲密平缓互动、生理断电与跨小时会自然降温；切换场景、绝顶清算（开启催产素饱足暂缓窗）、暗中自渎与洗漱清洗均会明显回落。',
        live: ctx => {
          const tags = ['当前 ' + ctx.des + ' / 100'];
          if (ctx.phys?.satiated) tags.push('余温中，静息可恢复体力');
          else if (ctx.hasFluidLock) tags.push('重启拍可获临时加成');
          else if (ctx.des >= 80) tags.push('已抵 80 临界，可凭高湿润/反差推进或魅力压迫破百');
          if (ctx.stamina > 15 && ctx.des < 65 && !ctx.phys?.satiated) {
            if (ctx.shame < 40 && ctx.aff > 75) tags.push('有实际互动时可额外增加 3，至多到 65');
            else if (ctx.shame < 55 && ctx.aff > 70) tags.push('有实际互动时可额外增加 2，至多到 65');
          }
          return tags.join(' · ');
        }
      },
      '堕落': {
        title: '堕落刻痕',
        subtitle: '越界沉沦的不可逆印记与阶梯破锁',
        effect: '每 10 点堕落永久压低 6 点羞耻上限（Lv.4 为 6.5 点）并即时夹紧；超过 60 后一切降羞效果额外放大 1.5 倍，并同步加快高潮推进、逐阶开放重谈、变化和共同安排。满值可拟常用方案，行动前仍可修改。',
        gain: '背德共谋（+2）、防线失守（+3）、绝顶蚀刻（+4）、私密自渎（+3）、深层屈从与首次突破（+5～+15）持续累积。设有 30 / 60 / 90 三道阶梯锁，触顶后须以关键主动破锁事件解开下一阶。',
        loss: '刻入认知与身体的习惯化印记，通常只增不退，不会因日常安抚或睡眠回退。',
        live: ctx => {
          const coef = 0.6;
          const stage = ctx.dep >= 90 ? '深渊沉溺（90+）' : ctx.dep >= 60 ? '沉沦加速（降羞 ×1.5）' : ctx.dep >= 30 ? '防线松动（30–59）' : '初生裂隙（0–29）';
          return '当前 ' + ctx.dep + ' / ' + (ctx.relation.dep_cap ?? 30) + ' · ' + stage + ' · 压低羞耻上限 ' + Math.floor(ctx.dep * coef);
        }
      },
      '体力': {
        title: '对方体力',
        subtitle: '精力余量与休息时机',
        effect: '低于 35 时可提议减负、休息或另约。疲惫不会增加好感收益、天平推进或接受意愿。15 及以下不能承担高负荷，0 时只保留无负荷相处与恢复。',
        gain: '白日小憩、虚脱期温柔照料与安稳整夜入睡均可回补（恢复幅度随人物、疲劳和周期变化）。',
        loss: '劳作紧绷、剧烈抗拒、持续亲密与连潮绝顶会阶梯消耗体能。',
        live: ctx => {
          const tags = ['当前 ' + ctx.stamina + ' / 100'];
          if (ctx.stamina <= 15) tags.push('已触发低体力软倒红线（≤15），温和日常照料可缓气回体');
          else if (ctx.stamina < 35) tags.push('精力有限，可以先歇一会儿');
          return tags.join(' · ');
        }
      },
      '高潮': {
        title: '高潮累积',
        subtitle: '濒临失控的感官峰谷与连潮余韵',
        effect: '达到阈值或确认达峰后有两拍余温。同室静息每拍回体 2，明确接受照料可额外回 4 并延一拍，限一次。双方实际同步才有同场奖励。',
        gain: '亲密刺激结合欲望、堕落、部位开发、主角控欲与瞬时羞耻反差共同加速推进。',
        loss: '无相关动作时自然回落，整夜入睡清零。',
        live: ctx => {
          const it = snapshot?.world?.intimate;
          return `本场 ${it?.session_orgasms?.[ctx.name] || 0} 次 · 累计 ${it?.total_orgasms?.[ctx.name] || 0} 次 · 余温 ${ctx.phys?.afterglow_turns || 0} 拍`;
        }
      },
      '内射': {
        title: '深层内释次数',
        subtitle: '确认发生后按实际次数记录',
        effect: '体液锁刷新至 24 刻。剩 17–24、9–16、1–8 刻时，有效重启拍的倍率输入下限为 78、66、54。累计三次后末段为 58。余温暂缓，普通日常照常冷却。',
        gain: '先核对措施，再按游戏规则判定。可在玩家机制页查看。',
        loss: '清洗减少 8 刻，余量不超过 4 时不再扣。过夜额外减少 6 刻。'
      },
      '生理湿润': {
        title: '生理湿润度',
        subtitle: '身体随情动与刺激自然流露的真实反应',
        effect: '个人的身体反应会影响进度。衣物是否沾湿、旁人能否看见都要看现场，不能由数值推断。',
        gain: '实际发生的相关互动会带来变化。官能等级和周期可能影响幅度。',
        loss: '无相关动作通常每拍回落 15，同室官能 L2 及以上回落 10。清洗和睡眠另计。'
      },
      '孕育状态': {
        title: '孕育状态',
        subtitle: '徐志北当前知道的情况',
        effect: '观察只代表发现变化。检测、本人查看报告、告诉具体的人分开记录。',
        gain: '可以提出陪同、调整会面，或让本人安排。',
        loss: '经过时间或同场都不会自动知情。'
      },
      '被动': {
        title: '定向支配被动',
        subtitle: '以主角经验值刻下的专属心理支配阶梯',
        effect: '一级开关玩家心声、回看反馈。二级澄清具体误会一次。三级微调已确认偏好，有效动作湿润+20%、开发+15%。四级私下约定谁带，短暂来电后可询问接回一次，临界前可提议同步。',
        gain: '消耗主角「经验值」在下方被动卡片零体力逐阶解锁（20 / 50 / 90 / 150），每次升阶同时永久奖主角 +1 魅力。',
        loss: '永久生效，不会降级。'
      },
      '权力天平': {
        title: '双向权力天平',
        subtitle: '关系主导权的实时拉锯（-100 她主导 ↔ +100 你主导）',
        effect: '分五阶：≤-45 她稳占上位、-44～-16 她略占主导、-15～+15 势均力敌·危险拉锯（有效天平落入 -20～+20 时公开与私密交锋张力额外 +10）、+16～+44 你渐占上风、≥+45 你主导节奏。公开/半公开场合她的体面身份使有效天平降低 25 点。锁门独处且状态合适，Lv.4 在天平 ≥+16 或堕落 ≥30 时可提议主导，也可交还节奏。',
        gain: '商战交锋胜出 +4/+8/+12。私下由她实际交出主导权 +3，三级起 +4。仅有提议或生理反应不加分。',
        loss: '强行越界遭拒（-8/-12）、反噬或耻感反弹（-10）、监视撞破/魅力受挫（-8）或体力透支晕厥（-6）会将主导权重新拉回她手里（单轮双向封顶 ±15）。',
        live: ctx => {
          const v = Number(ctx.control) || 0;
          const signed = v > 0 ? '+' + v : String(v);
          const tier = controlTierLabel(v);
          const effective = ctx.relation.effective_control ?? v;
          const extra = ' · 场合值 ' + effective + (Math.abs(effective) <= 20 ? ' · 张力 +10' : '') + (ctx.relation.ready ? ' · 可提议主导' : '');
          return '当前 ' + signed + ' · ' + tier + extra;
        }
      },
      '生理周期': {
        title: '生理周期',
        subtitle: '十日轮转的游戏节律',
        effect: '温养、清醒、高敏、敏倦四相错开。近期疲劳和个人差异影响恢复，同一阶段也可以没有明显表现。',
        gain: '随游戏日历按每位女主各自固定相位自然轮转（每 10 天一轮）。',
        loss: '自然周期循环，不受单次互动直接改写。'
      },
      '连续投入': {
        title: '连续投入',
        subtitle: '最近连续参与的拍数',
        effect: '可放慢、换个方式或停下。这个计数不会扣体力，也不会替你们决定是否继续。',
        gain: '欲望超过 70 且体力高于 15，实际连续参与时最多记录两拍。',
        loss: '暂停、中断、离场、休息或没有继续参与时清零。'
      },
      '警惕': {
        title: '徐承邺监视态势',
        subtitle: '分渠道感知 · 分人物敏感度 · 五阶递进压迫',
        effect: '五阶推进：0–19 无察；20–39 起疑（远程消息/电话试探）；40–64 查岗（妻子苏婉青 40 起就有 15% 概率折返公寓，母亲/二姐 50 起 10% 回主宅）；65–84 紧盯（高频返城 30%–40%）；85+ 摊牌搜证（65% 在场）。母亲沈知韫在警惕 <45 时存在伦理盲区，徐承邺只会疑心争家业而不疑母子私情；发现 ≥3 目击锁定后警戒底线锁死 ≥50。',
        gain: '遵循「无现实渠道不涨警惕」铁律：徐承邺在外地且密室独处无来电/旁人时绝不凭空涨警惕；仅在当场察觉、来电/消息露馅或第三方外传时触发。按关系加权：妻子苏婉青 ×1.4（极敏，揭穿眼线且本人明确选择掩护后降为 ×1.0）、母亲沈知韫 ×1.0、二姐徐念薇（承邺养妹）×0.65（易掩护，但目击按满额）；身上留有可见痕迹额外 +3，同场女主涨警惕时徐志北连带分担 30%。',
        loss: '未目击锁定前每完整游戏小时自然回落：苏婉青 -1.5/h（最慢）、沈知韫/徐志北 -2/h、徐念薇 -3/h（最快；解锁「隐匿掩护」专长额外 -1/h）；合理解释、转移注意、查岗化解（-5～-15）可主动压低，归零后清除疑点记录。一旦目击锁定，一切衰减与解释均失效。'
      }
    }
  };

  function buildStatGuidePanel(scope, statKey, ctx, onClose) {
    const entry = STAT_GUIDE[scope]?.[statKey];
    if (!entry) return null;
    const panel = node('section', 'stat-guide-panel');
    panel.setAttribute('role', 'region');
    panel.setAttribute('aria-label', entry.title + '说明');

    const head = node('div', 'stat-guide-head');
    const titleWrap = node('div', 'stat-guide-title');
    titleWrap.append(
      node('strong', '', entry.title),
      node('span', 'stat-guide-sub', entry.subtitle)
    );
    const closeBtn = node('button', 'stat-guide-close', '收起 ×');
    closeBtn.type = 'button';
    closeBtn.onclick = () => { haptic(6); onClose(); };
    head.append(titleWrap, closeBtn);
    panel.append(head);

    if (scope === 'host' && ['体力','亲密耐力'].includes(statKey) && ctx?.fees) panel.append(node('p','stat-guide-text',ctx.fees));
    if (typeof entry.live === 'function') {
      const liveText = entry.live(ctx || {});
      if (liveText) {
        const liveBar = node('div', 'stat-guide-live');
        liveBar.append(node('span', 'stat-guide-live-dot', '✦'), node('span', '', liveText));
        panel.append(liveBar);
      }
    }

    const rows = node('div', 'stat-guide-rows');
    const mkRow = (tag, cls, text) => {
      const row = node('div', 'stat-guide-row');
      row.append(node('span', 'stat-guide-tag ' + cls, tag), node('p', 'stat-guide-text', text));
      return row;
    };
    rows.append(
      mkRow('作用', 'is-effect', entry.effect),
      mkRow('增长', 'is-gain', entry.gain),
      mkRow('减少', 'is-loss', entry.loss)
    );
    panel.append(rows);

    if (typeof entry.action === 'function') {
      const act = entry.action(ctx || {});
      if (act && act.label && typeof act.run === 'function') {
        const foot = node('div', 'stat-guide-foot');
        const btn = node('button', 'btn-outline stat-guide-action', act.label);
        btn.type = 'button';
        btn.onclick = () => { haptic(8); act.run(); };
        foot.append(btn);
        panel.append(foot);
      }
    }
    return panel;
  }

  function costPath(tier, original, step, price, paid, floor, entry = false) {
    const parts = [`${tier} 档原价 ${original}`];
    if (step != null && step !== original) parts.push(`续拍减 ${original - step}`);
    if (step != null && step !== price) parts.push(`续航减 ${step - price}`);
    if (floor != null) parts.push(`${entry ? '首拍' : ''}护底 ${floor}，减 ${price - paid}`);
    return parts.join(' · ');
  }

  function hostLedger(w, panels, exp) {
    const pg = w.progression, guard = staminaGuard(w), costs = activeCosts(w);
    const ledger = node('details', 'play-ledger host-ledger');
    const tiers = ['A','B','C'];
    const fees = tiers.map(k => `${k} ${optionCost(k,w)}`).join(' / ');
    const head = node('summary', '', `体力 ${fees} · 自定义预扣 ${customReserveCost(w)}`);
    ledger.append(head);
    for (const k of tiers) {
      const paid = optionCost(k,w);
      const line = costPath(k, COSTS[k], pg.before_law?.[k], costs[k], paid, guard.active ? guard.floor : null);
      ledger.append(node('p','',`${line} · 预扣 ${paid}`));
    }
    ledger.append(node('p','', '自定义按实际档位退差。首拍若触发护底，差额随结算返还。'));
    if (isIntimateActive(w) && pg.vigor_costs) ledger.append(node('p','', '下一拍基础耗耐 ' + tiers.map(k => k + ' ' + pg.vigor_costs[k]).join(' / ') + '，临界与释放另计。'));
    const held = snapshot?.task?.reservation;
    const last = hasPreview() || snapshot?.task?.refund ? null : snapshot?.settlement;
    if (held?.status === 'held' && held.quote) ledger.append(node('p','',`本幕已预扣 ${held.quote.total}，等待结算`));
    else if (snapshot?.task?.refund) ledger.append(node('p','','预扣已退回 ' + snapshot.task.refund.amount + ' 体力'));
    else if (last?.net_cost != null && !hasPreview()) ledger.append(node('p','',`上次预扣 ${last.reserved} · 返还 ${last.refunded} · 实付 ${last.net_cost}`));
    const buys = [...(w.host_skills || []).filter(x => !x.unlocked), ...(w.growth?.choices || []).filter(x => !x.owned)];
    for (const name of PEOPLE) {
      const raw = panels[name]?.stats?.['被动']?.raw;
      if (!raw) continue;
      const next = w.passive_tiers?.[Number(/Lv\.(\d+)/.exec(raw)?.[1] || 0) + 1];
      if (next) buys.push({name:name+' · '+next.name, cost:next.cost});
    }
    const first = buys.sort((a,b) => a.cost - b.cost)[0];
    const hint = first ? `${first.name} ${first.cost} 经验 · ` + (exp >= first.cost ? '经验足够' : `还差 ${first.cost-exp}`) : '暂无待解锁能力';
    head.append(node('span','ledger-next',`${exp} 经验 · ${hint}`));
    ledger.append(node('p','', '人物被动在羁绊页升级。全局专长和横向专精在本页解锁。'));
    for (const c of last?.changes || []) if (c.target === '系统宿主' && c.attribute === '经验值') ledger.append(node('p','',`上次经验 ${c.before} → ${c.after}，来源见本幕明细`));
    return ledger;
  }

  function zoneDistance(score) {
    const next = [20,50,80,100].find(n => score < n);
    return next ? `距${next}差${next-score}` : '满级';
  }

  function relationLedger(ctx, tiers) {
    const {name, relation:r, stamina, phys, aff, dep, control, passiveLv} = ctx;
    const card = node('details','play-ledger relation-ledger');
    const load = stamina <= 0 ? '仅休息或无负荷相处' : stamina <= 15 ? '不能承担高负荷' : stamina < 35 ? '可减负或另约' : '按当下回应商量';
    const head = node('summary','',`${name} · ${r.available ? '同场' : '不在场'} · 体力 ${stamina} · ${load}`);
    const memory = r.recalled;
    if (r.available && memory?.text) head.append(node('span','ledger-next',`她曾说「${memory.text}」 · 第 ${memory.round} 次行动`));
    else if (r.hint) head.append(node('span','ledger-next',r.hint));
    card.append(head, node('p','',`好感 ${aff} / ${r.aff_cap ?? '—'} · 堕落 ${dep} / ${r.dep_cap ?? '—'} · 天平 ${control > 0 ? '+' : ''}${control}`));
    if (r.aff_cap === 85) card.append(node('p','','本人具体交底或交托私事后，后续好感上限可到 95。'));
    if (r.dep_cap < 100) card.append(node('p','',`到 ${r.dep_cap} 后需本人清醒、主动的对应事件，每次最多解一道锁。`));
    if (memory && r.hint) card.append(node('p','',r.hint));
    if (phys?.afterglow_turns) card.append(node('p','',`余温剩 ${phys.afterglow_turns} 拍`));
    for (const t of tiers || []) if (t.level > 0) card.append(node('p','',`${t.tag} ${t.level <= passiveLv ? '已解锁' : '未解锁'} · ${t.effect}`));
    return card;
  }

  function renderHostTab(w, panels) {
    const pane = node('div', 'hub-pane');
    const host = panels['系统宿主'] || { stats: {}, ordered: [] };
    const pg = w.progression;
    const staminaVal = pg ? pg.stamina : (host.stats['体力']?.num ?? 100);
    const budgetVal = pg ? pg.item_budget : 20;

    // 1. Hero Identity Card
    const hero = node('section', 'host-hero-card');
    const av = node('img', 'host-avatar');
    av.src = withThumb(image('徐志北', 'into.png'), 'avatar');
    av.alt = '徐志北';
    av.loading = 'lazy';
    av.decoding = 'async';

    const idBox = node('div', 'host-identity');
    idBox.append(node('h3', '', '徐志北'), node('div', 'host-role-line', '系统宿主 · 执秤者'));
    const pills = node('div', 'host-meta-pills');
    const locChip = node('span', 'meta-chip');
    locChip.append(icon('map', 'chip-svg'), node('span', '', w.location || '未知地点'));
    pills.append(locChip);
    if (pg?.runtime?.clock) {
      const clk = node('span', 'meta-chip');
      clk.append(icon('clock', 'chip-svg'), node('span', '', formatGameClock(pg.runtime.clock, w.weekday || '')));
      pills.append(clk);
    }
    if (pg?.runtime?.memory_round) {
      pills.append(node('span', 'meta-chip', '第 ' + pg.runtime.memory_round + ' 记忆回合'));
    }
    const relCountHero = Number(w?.intimate?.host_phys?.release_count || 0);
    if (relCountHero > 0) {
      pills.append(node('span', 'meta-chip', '累计释放 ' + relCountHero + ' 次'));
    }
    const secUnlockedList = Array.isArray(w?.secrets_unlocked) ? w.secrets_unlocked : [];
    if (secUnlockedList.length > 0) {
      pills.append(node('span', 'meta-chip', '已破暗线 ' + secUnlockedList.length + ' 项'));
    }
    idBox.append(pills);
    hero.append(av, idBox);
    pane.append(hero);

    // 2. Dual SVG Vitals Gauge Card
    const sg = staminaGuard(w);
    const hp = w?.intimate?.host_phys || {};
    const vigorVal = Number.isFinite(Number(hp.vigor)) ? Number(hp.vigor) : sg.vigor;
    const desireVal = Number.isFinite(Number(hp.desire)) ? Number(hp.desire) : 0;
    const climaxVal = Number.isFinite(Number(hp.climax)) ? Number(hp.climax) : 0;
    const refVal = Number.isFinite(Number(hp.refractory)) ? Number(hp.refractory) : 0;
    const edgeVal = Number(hp.edging_streak || 0);
    const desireTag = (desireVal >= 85 && edgeVal > 0) ? (' · 控场连蓄' + edgeVal + '轮') : (desireVal >= 85 ? ' · 欲火高炽' : (desireVal >= 60 ? ' · 欲火灼烫' : ''));
    const vigorTag = sg.active ? (' · 护航锁底' + sg.floor) : (vigorVal < 15 ? ' · 耐力见底' : '');
    const climaxTag = climaxVal >= 100 ? ' · 满槽待决' : (climaxVal >= 80 ? ' · 临射边缘' : (refVal > 0 ? ' · 不应期' : ''));
    const charmVal = host.stats['魅力']?.num ?? w.host_charm_tier?.charm ?? 70;
    const bizVal = host.stats['商业嗅觉']?.num ?? 0;
    const ptsVal = host.stats['积分']?.num ?? 0;
    const expVal = host.stats['经验值']?.num ?? 0;
    const readyPassives = [];
    if (Array.isArray(w.passive_tiers) && w.passive_tiers.length) {
      for (const hName of PEOPLE) {
        const rawP = panels[hName]?.stats?.['被动']?.raw || 'Lv.0';
        const lvM = /Lv\.(\d+)/.exec(rawP);
        const curLv = lvM ? Number(lvM[1]) : 0;
        const nextT = w.passive_tiers[curLv + 1];
        if (nextT && expVal >= nextT.cost) readyPassives.push(hName);
      }
    }
    const hasLevPlusHost = Array.isArray(w.host_skills) && w.host_skills.some(s => (s.id === 'biz_mastery' || s.id === 'biz_leverage_plus') && s.unlocked);
    const staminaMax = Math.max(100, Number(pg?.stamina_max || 100));
    const staminaBonus = Math.max(0, staminaMax - 100);
    const hostEndureLv = Number(pg?.host_endure_level || 0);
    const hostGuideCtx = {
      stamina: staminaVal,
      staminaMax,
      endureLevel: hostEndureLv,
      vigor: vigorVal,
      desire: desireVal,
      climax: climaxVal,
      refractory: refVal,
      edgingStreak: Number(hp.edging_streak ?? 0),
      budget: budgetVal,
      charm: charmVal,
      biz: bizVal,
      points: ptsVal,
      exp: expVal,
      sg,
      cTier: w.host_charm_tier,
      readyPassives,
      hasLevPlus: hasLevPlusHost
    };
    hostGuideCtx.fees = pg ? energyHint(w) : '';
    const toggleHostInspect = key => {
      haptic(8);
      inspectedHostStat = inspectedHostStat === key ? '' : key;
      renderWorld(true);
    };

    const vitals = node('section', 'vitals-card');
    vitals.append(buildStaminaDualRing(staminaVal, budgetVal, staminaMax));
    const vDetails = node('div', 'vitals-details');

    const mkVitalRow = (statKey, label, valueText, pct, color) => {
      const isInsp = inspectedHostStat === statKey;
      const row = node('button', 'vital-row is-inspectable' + (isInsp ? ' is-inspected' : ''));
      row.type = 'button';
      row.setAttribute('aria-expanded', String(isInsp));
      row.onclick = () => toggleHostInspect(statKey);
      const top = node('div', 'vital-row-top');
      const lblWrap = node('span', 'vital-row-label');
      lblWrap.append(node('span', '', label), node('span', 'stat-info-dot', 'ⓘ'));
      top.append(lblWrap, node('b', '', valueText));
      const track = node('div', 'stat-track');
      const bar = node('span', 'stat-bar');
      bar.style.width = Math.max(0, Math.min(100, pct)) + '%';
      bar.style.background = color;
      track.append(bar);
      row.append(top, track);
      return row;
    };

    const staminaLabelText = staminaVal + ' / ' + staminaMax
      + (staminaBonus > 0 ? ('（+' + staminaBonus + '）') : '')
      + (hostEndureLv > 0 ? (' · 续航L' + hostEndureLv) : '');
    vDetails.append(
      mkVitalRow('体力', '当前体力', staminaLabelText, (staminaVal / staminaMax) * 100, staminaVal < 20 ? 'var(--crimson)' : 'linear-gradient(90deg, var(--jade), var(--gold-bright))'),
      mkVitalRow('亲密耐力', '亲密耐力（精力）', vigorVal + ' / 100' + vigorTag, vigorVal, vigorVal < 15 ? 'var(--crimson)' : 'linear-gradient(90deg, #6e59a8, #b694f6)'),
      mkVitalRow('宿主欲望', '宿主欲望', desireVal + ' / 100' + desireTag, desireVal, desireVal >= 85 ? 'linear-gradient(90deg, #b83b5e, #ff7096)' : 'linear-gradient(90deg, #8e4658, #d87a8f)'),
      ...((climaxVal > 0 || refVal > 0 || isIntimateActive()) ? [
        mkVitalRow('射精临界', '射精临界（快感）', climaxVal + ' / 100' + climaxTag, climaxVal, climaxVal >= 80 ? 'linear-gradient(90deg, #b83b5e, #ff7096)' : 'linear-gradient(90deg, #6e59a8, #b694f6)')
      ] : []),
      mkVitalRow('道具恢复额度', '道具恢复额度', budgetVal + ' / 20', (budgetVal / 20) * 100, 'linear-gradient(90deg, var(--gold-deep), var(--gold-bright))')
    );
    const note = node('p', 'muted', pg ? energyHint(w) : '轻点体能条查看说明。');
    note.style.margin = '2px 0 0';
    vDetails.append(note);
    vitals.append(vDetails);
    pane.append(vitals);
    if (pg) pane.append(hostLedger(w, panels, expVal));

    if (HOST_VITAL_GUIDE_KEYS.has(inspectedHostStat)) {
      const gPanel = buildStatGuidePanel('host', inspectedHostStat, hostGuideCtx, () => {
        inspectedHostStat = '';
        renderWorld(true);
      });
      if (gPanel) pane.append(gPanel);
    }

    // 3. Structured Attribute Tiles
    const grid = node('section', 'attr-grid');
    const hostAttrs = host.ordered.filter(item => item.key !== '体力');
    const tileConfigs = {
      '积分': { icon: 'coin', color: 'var(--gold-bright)', max: null },
      '经验值': { icon: 'sparkle', color: 'var(--mist)', max: null },
      '魅力': { icon: 'heart', color: 'var(--rose)', max: 100 },
      '商业嗅觉': { icon: 'shield', color: 'var(--jade)', max: 100 }
    };
    for (const item of hostAttrs) {
      const cfg = tileConfigs[item.key] || { icon: 'sparkle', color: 'var(--gold)', max: null };
      const isPoints = item.key === '积分';
      const isExp = item.key === '经验值';
      const hasGuide = Boolean(STAT_GUIDE.host[item.key]);
      const isInsp = inspectedHostStat === item.key;
      const isClickable = isPoints || isExp || hasGuide;
      const tile = node(isClickable ? 'button' : 'div', 'attr-tile' + (isClickable ? ' is-clickable is-inspectable' : '') + (isInsp ? ' is-inspected' : ''));
      if (isClickable) {
        tile.type = 'button';
        tile.setAttribute('aria-expanded', String(isInsp));
        tile.onclick = () => {
          if (hasGuide) toggleHostInspect(item.key);
          else if (isPoints) openHub('shop');
          else if (isExp) openHub('roster');
        };
      }
      const head = node('div', 'attr-tile-head');
      const headTitle = node('span', 'attr-tile-name');
      headTitle.append(node('span', '', item.key));
      if (hasGuide) headTitle.append(node('span', 'stat-info-dot', 'ⓘ'));
      head.append(headTitle, icon(cfg.icon, 'chip-svg'));
      const val = node('div', 'attr-tile-val', item.raw);
      tile.append(head, val);
      if (isPoints) {
        tile.append(node('div', 'attr-tile-link', isInsp ? '下方可直达系统商城' : '释义 · 兑换商城'));
      } else if (isExp) {
        tile.append(node('div', 'attr-tile-link', isInsp ? '下方可直达人物名册' : '释义 · 解锁被动'));
      } else if (cfg.max && item.num !== null) {
        const track = node('div', 'stat-track');
        const bar = node('span', 'stat-bar');
        bar.style.width = Math.max(0, Math.min(100, (item.num / cfg.max) * 100)) + '%';
        bar.style.background = cfg.color;
        track.append(bar);
        tile.append(track);
      }
      grid.append(tile);
    }
    if (hostAttrs.length) {
      pane.append(grid);
      if (inspectedHostStat && !HOST_VITAL_GUIDE_KEYS.has(inspectedHostStat) && STAT_GUIDE.host[inspectedHostStat]) {
        const gPanel = buildStatGuidePanel('host', inspectedHostStat, hostGuideCtx, () => {
          inspectedHostStat = '';
          renderWorld(true);
        });
        if (gPanel) pane.append(gPanel);
      }
    }

    // 3a. Charm 5-Tier Perks Card (Collapsible)
    const cTier = w.host_charm_tier;
    if (cTier) {
      const cCard = node('details', 'hub-fold charm-tier-card');
      const cHead = node('summary', 'hub-fold-summary');
      const cTitleWrap = node('div', 'hub-fold-title');
      const cSubText = cTier.summary || '随魅力升阶解锁专属被动增益';
      cTitleWrap.append(
        node('strong', '', '魅力阶梯 · ' + (cTier.name || '清俊克制')),
        node('span', 'muted', cSubText)
      );
      const cRight = node('span', 'fold-right');
      cRight.append(node('span', 'quest-badge', cTier.next_at ? ('魅力 ' + cTier.charm + ' → ' + cTier.next_at) : ('魅力 ' + cTier.charm + ' · 最高阶')));
      cRight.append(node('span', 'fold-caret', '▾'));
      cHead.append(cTitleWrap, cRight);
      cCard.append(cHead);

      const cBody = node('div', 'hub-fold-body');
      const strip = node('div', 'intel-tier-strip');
      for (const [th, lbl] of [[68, '68 清俊'], [75, '75 锋芒'], [85, '85 磁吸'], [95, '95 魅影']]) {
        strip.append(node('span', 'intel-tier-pill' + ((cTier.charm ?? 70) >= th ? ' is-reached' : ''), lbl));
      }
      cBody.append(strip);
      if (cTier.summary) cBody.append(node('p', 'intel-desc', cTier.summary));
      if (cTier.can_save) {
        const field = node('input', '');
        field.placeholder = '常用表达 · 仅本机本档，留空保存可清除';
        field.maxLength = 160;
        field.value = cache.expression || '';
        const keep = node('button', 'btn-outline', '保存表达');
        const use = node('button', 'btn-jade', '填入草稿');
        keep.type = use.type = 'button';
        keep.onclick = () => {
          cache.expression = field.value.trim();
          save();
          toast(storageOK ? '常用表达已更新' : '仅本次可用');
        };
        use.onclick = () => {
          if (!field.value.trim()) return;
          $('worldDialog').close();
          insertChipSnippet(field.value.trim(), false);
        };
        cBody.append(field, keep, use);
      }
      cCard.append(cBody);
      pane.append(cCard);
    }

    if (w.growth) {
      const g = w.growth;
      const fold = node('details', 'hub-fold intel-section');
      fold.append(node('summary','hub-fold-summary',`成就 ${g.records.length} · 横向专精 · ${expVal} 经验`));
      fold.append(node('p','intel-desc',g.locked ? '本场已准备，转场或过夜可换。' : '每场准备一项，首次可免费试用一次。转场或过夜试用结束。'));
      for (const sk of g.choices) {
        const line = node('div','intel-desc');
        line.append(node('strong','',sk.name + (sk.active ? (sk.snippet ? ' · 待触发' : ' · 本场已用') : '')));
        const button = (label, mode, disabled) => {
          const b = node('button', mode === 'buy' ? 'btn-jade compact-btn' : 'btn-outline compact-btn', label);
          b.disabled = disabled || !canTransactDeterministic();
          b.onclick = async () => {
            if (!canTransactDeterministic()) return;
            shopBusy = true;
            try {
              await runWithClusterSealRetry(() => api('skill/specialize',{request_id:makeReqId('spec'),base_revision:snapshot.revision,save_epoch:cache.epoch,spec_id:sk.id,mode}));
              toast(sk.name + (mode==='buy' ? '已掌握' : '已准备'));
            } catch (e) { if (!e?.__sealHandled) toast(e.message); }
            finally { shopBusy=false; await restore(); renderWorld(true); }
          };
          line.append(b);
        };
        if (sk.snippet) line.append(node('p','',sk.snippet));
        if (!sk.owned && expVal < sk.cost) line.append(node('span','muted',' · 还差 '+(sk.cost-expVal)+' 经验'));
        if (!sk.owned && g.free) button('免费试用','try',g.locked);
        if (!sk.owned) button('掌握 · '+sk.cost+' 经验','buy',expVal<sk.cost);
        else button('准备','equip',g.locked || sk.active);
        fold.append(line);
      }
      for (const r of g.records) fold.append(node('p','intel-desc',`${r.name} · ${r.actor} · 第${r.round}次行动`));
      pane.append(fold);
    }

    // 3a-2. Host Global EXP Skills Card (Plan B: Commerce / Stealth / Pacing / Insight)
    if (Array.isArray(w.host_skills) && w.host_skills.length) {
      const unlockedCnt = w.host_skills.filter(s => s.unlocked).length;
      const skSec = node('details', 'hub-fold intel-section');
      const skHead = node('summary', 'hub-fold-summary');
      const skTitle = node('div', 'hub-fold-title');
      skTitle.append(
        node('strong', '', '宿主全局专长（经验解锁）'),
        node('span', 'muted', '已掌握 ' + unlockedCnt + ' / ' + w.host_skills.length + ' 项 · 当前可用 ' + expVal + ' EXP')
      );
      const skRight = node('span', 'fold-right');
      skRight.append(node('span', 'quest-badge', '全局生效'), node('span', 'fold-caret', '▾'));
      skHead.append(skTitle, skRight);
      skSec.append(skHead);

      const skBody = node('div', 'hub-fold-body');
      for (const sk of w.host_skills) {
        const row = node('div', 'intel-card' + (sk.unlocked ? ' is-held' : ''));
        const top = node('div', 'intel-top');
        top.append(
          node('strong', 'intel-name', sk.name),
          node('span', 'intel-req', sk.track + ' · ' + sk.cost + ' EXP')
        );
        row.append(top, node('p', 'intel-desc', sk.effect));
        if (sk.unlocked) {
          row.append(node('span', 'intel-status is-held', '✓ 已激活（全存档生效）'));
        } else {
          const canBuySk = expVal >= Number(sk.cost) && canTransactDeterministic();
          const btn = node('button', 'btn-jade', shopBusy ? '解锁中…' : ('解锁专长 · ' + sk.cost + ' EXP'));
          btn.type = 'button';
          btn.disabled = !canBuySk;
          btn.onclick = () => void unlockHostSkill(sk);
          row.append(btn);
        }
        skBody.append(row);
      }
      skSec.append(skBody);
      pane.append(skSec);
    }

    // 3b. Commercial Sense, One-Time Intel & Business Leverage Card (Collapsible)
    const intel = w.intel;
    if (intel && Array.isArray(intel.catalog) && intel.catalog.length) {
      const bizVal = host.stats['商业嗅觉']?.num ?? 0;
      const levMin = intel.leverage_min_biz ?? 60;
      const heldSet = new Set(intel.held || []);
      const consumedSet = new Set(intel.consumed || []);
      const armedId = intel.leverage_armed || '';
      const levCharges = Math.max(0, Number(intel.leverage_charges || 0));
      const suAb = intel.su_ab_contacts ?? 0;
      const availCount = intel.catalog.filter(it => !heldSet.has(it.id) && !consumedSet.has(it.id) && it.verified && bizVal >= (it.min_biz || 0) && suAb >= (it.min_su_ab_contacts || 0)).length;

      const iSec = node('details', 'hub-fold intel-section');
      if (armedId || levCharges > 0 || availCount > 0) iSec.open = true;
      const iHead = node('summary', 'hub-fold-summary');
      const iTitleWrap = node('div', 'hub-fold-title');
      iTitleWrap.append(
        node('strong', '', '商业嗅觉与一次性情报'),
        node('span', 'muted', '持有 ' + heldSet.size + (availCount ? (' · ' + availCount + ' 项可入库') : '') + (levCharges > 0 ? (' · 护盾余 ' + levCharges + ' 次') : '') + (armedId ? ' · 杠杆已预备' : ''))
      );
      const iRight = node('span', 'fold-right');
      iRight.append(node('span', 'quest-badge', '嗅觉 ' + bizVal + ' / 100'), node('span', 'fold-caret', '▾'));
      iHead.append(iTitleWrap, iRight);
      iSec.append(iHead);

      const iBody = node('div', 'hub-fold-body');
      const hasLevPlusBanner = Array.isArray(w.host_skills) && w.host_skills.some(s => (s.id === 'biz_mastery' || s.id === 'biz_leverage_plus') && s.unlocked);
      const levBarTh = hasLevPlusBanner ? 45 : 60;
      const tierStrip = node('div', 'intel-tier-strip is-five');
      for (const [th, lbl] of [[10, '10 入门'], [30, '30 买手'], [levBarTh, levBarTh + ' 杠杆/公关'], [80, '80 拆条件'], [100, '100 比方案']]) {
        tierStrip.append(node('span', 'intel-tier-pill' + (bizVal >= th ? ' is-reached' : ''), lbl));
      }
      iBody.append(tierStrip);

      const bizConcDisc = Number(intel.concierge_biz_discount ?? 1);
      if (bizConcDisc < 1) {
        const dPct = Math.round(bizConcDisc * 100);
        const dStr = dPct % 10 === 0 ? String(dPct / 10) : (dPct / 10).toFixed(1);
        const discLine = node('div', 'muted', '◈ 商界人脉红利：私人买手黑卡渠道已自动享 ' + dStr + ' 折' + (bizVal >= 80 ? ' · 越界掉好感减罚 ' + (bizVal >= 100 ? '25%' : '15%') : '') + (bizVal >= 100 ? ' · 溢出自动 1:2 转积分' : ''));
        iBody.append(discLine);
      }

      const levCapTxt = hasLevPlusBanner ? '14' : '10';
      const levCountTxt = hasLevPlusBanner ? '4' : '3';
      if (levCharges > 0) {
        const shieldBanner = node('div', 'leverage-banner');
        shieldBanner.append(node('span', '', '商业杠杆护盾生效中：剩余 ' + levCharges + ' 次（后续 C 烈度自动减半越界掉好感并压制至多 ' + levCapTxt + ' 点非目击警惕，非 C 烈度不消耗）'));
        iBody.append(shieldBanner);
      }

      if (armedId) {
        const armedItem = intel.catalog.find(x => x.id === armedId);
        const banner = node('div', 'leverage-banner');
        banner.append(node('span', '', '商业杠杆已预备：「' + (armedItem ? armedItem.name : armedId) + '」（下次 C 烈度展开 ' + levCountTxt + ' 次越界护盾并压制至多 ' + levCapTxt + ' 点非目击警惕，非 C 烈度不浪费）'));
        const disarmBtn = node('button', 'btn-outline', '取消预备');
        disarmBtn.type = 'button';
        disarmBtn.disabled = !canTransactDeterministic();
        disarmBtn.onclick = () => void toggleBusinessLeverage('disarm', '');
        banner.append(disarmBtn);
        iBody.append(banner);
      }

      // Daily Zero-Stamina Capital PR Vigilance Suppression (unlocked at >= levMin)
      const vigTargets = Array.isArray(w.vigilance?.targets) ? w.vigilance.targets : [];
      const maxVigNow = Math.max(0, ...vigTargets.map(t => Number(t.vigilance) || 0));
      const canLowerVigilance = vigTargets.some(t => Number(t.vigilance) > (Number(t.discovery) >= 3 ? 50 : 0));
      const prAmt = Number(intel.pr_suppress_amount || (bizVal >= 100 ? 28 : (bizVal >= 80 ? 18 : 10)));
      const prUsed = Boolean(intel.pr_suppress_used_today);
      if (bizVal >= levMin) {
        const prBanner = node('div', 'leverage-banner');
        const prDesc = '🛡️ 资本公关 · 压制风声（每日 1 次 · 0 体力）：警惕最多降低 ' + prAmt
          + '，保留目击与警惕底线'
          + '（当前最高警惕 ' + maxVigNow + (prUsed ? ' · 今日已动用，明日刷新' : '') + '）';
        prBanner.append(node('span', '', prDesc));
        const prBtn = node('button', prUsed ? 'btn-outline' : 'btn-jade', prUsed ? '今日已公关' : ('压制风声 -' + prAmt));
        prBtn.type = 'button';
        prBtn.disabled = prUsed || shopBusy || !canTransactDeterministic() || !canLowerVigilance;
        prBtn.onclick = () => void prSuppressVigilance();
        prBanner.append(prBtn);
        iBody.append(prBanner);
      }

      // Daily Zero-Stamina Renewable Commercial Chip (keeps Leverage Shield alive after all 3 one-time intel items are consumed)
      const allConsumed = Boolean(intel.all_catalog_consumed) || (intel.catalog.length > 0 && intel.catalog.every(it => consumedSet.has(it.id)));
      const refillUsed = Boolean(intel.leverage_refill_used_today);
      if (bizVal >= levMin && allConsumed && !heldSet.size && levCharges === 0 && !armedId) {
        const rfBanner = node('div', 'leverage-banner');
        rfBanner.append(node('span', '', '⚖️ 再生商战暗牌（每日 1 次 · 0 体力）：主线一次性情报已用尽，可借商界人脉每日再生暗牌直接展开 ' + levCountTxt + ' 次商业杠杆护盾' + (refillUsed ? '（今日已充能，明日刷新）' : '')));
        const rfBtn = node('button', refillUsed ? 'btn-outline' : 'btn-gold', refillUsed ? '今日已充能' : ('整理暗牌 · 展开' + levCountTxt + '次护盾'));
        rfBtn.type = 'button';
        rfBtn.disabled = refillUsed || shopBusy || !canTransactDeterministic();
        rfBtn.onclick = () => void refillBusinessLeverage();
        rfBanner.append(rfBtn);
        iBody.append(rfBanner);
      }

      for (const it of intel.catalog) {
        const isHeld = heldSet.has(it.id);
        const isConsumed = consumedSet.has(it.id);
        const bizOk = bizVal >= (it.min_biz || 0);
        const abOk = suAb >= (it.min_su_ab_contacts || 0);
        const canAcquire = !isHeld && !isConsumed && it.verified && bizOk && abOk;

        const ic = node('article', 'intel-card' + (isHeld ? ' is-held' : '') + (isConsumed ? ' is-consumed' : ''));
        const cTop = node('div', 'intel-head');
        const badgeText = isHeld ? (armedId === it.id ? '持有中 · 杠杆已预备' : '持有中')
          : isConsumed ? '已消耗作废'
          : canAcquire ? '可整理入库'
          : '未解锁';
        cTop.append(node('strong', '', it.name), node('span', 'item-tag' + (isHeld ? ' is-effect' : ''), badgeText));
        ic.append(cTop);

        const reqParts = ['嗅觉 ≥ ' + it.min_biz, it.source_round ? `第${it.source_round}次行动核实` : (it.verified ? '已核实' : '待核实原件')];
        if (it.min_su_ab_contacts > 0) reqParts.push('苏婉青A/B接触 ' + suAb + '/' + it.min_su_ab_contacts);
        ic.append(
          node('p', 'intel-desc', it.effect_summary),
          node('span', 'muted', '门槛：' + reqParts.join(' · '))
        );

        const acts = node('div', 'intel-actions');
        if (!isHeld && !isConsumed) {
          const acqBtn = node('button', 'btn-jade', canAcquire ? '整理入库 · 0体力' : '尚未达成门槛');
          acqBtn.type = 'button';
          acqBtn.disabled = !canAcquire || !canTransactDeterministic();
          acqBtn.onclick = () => void acquireIntel(it.id);
          acts.append(acqBtn);
        } else if (isHeld) {
          if (bizVal >= levMin) {
            const isThisArmed = armedId === it.id;
            const levBtn = node('button', isThisArmed ? 'btn-outline' : 'btn-jade', isThisArmed ? '取消商业杠杆' : '预备商业杠杆 · 0体力');
            levBtn.type = 'button';
            levBtn.disabled = !canTransactDeterministic();
            levBtn.onclick = () => void toggleBusinessLeverage(isThisArmed ? 'disarm' : 'arm', it.id);
            acts.append(levBtn);
          }
          const cueBtn = node('button', 'btn-outline', '带入对话亮牌');
          cueBtn.type = 'button';
          cueBtn.onclick = () => {
            haptic(10);
            $('worldDialog').close();
            if (deckCollapsed) {
              deckCollapsed = false;
              controls();
              sizing();
            }
            const cur = ($('input')?.value || cache.draft || '').trim();
            const cue = '（亮出私下掌握的情报「' + it.name + '」作为筹码）';
            const nextVal = cur ? (cur + ' ' + cue) : cue;
            syncDraftInputs(nextVal);
            save();
            if (isMobileViewport()) {
              openComposerSheet({ focus: true });
            } else {
              syncInputHeight($('input'));
              controls();
              sizing();
              $('input')?.focus();
            }
            toast('已填入情报亮牌提示，确认补充行动后发送');
          };
          acts.append(cueBtn);
        }
        if (acts.children.length) ic.append(acts);
        iBody.append(ic);
      }
      iSec.append(iBody);
      pane.append(iSec);
    }

    // 4. Compact Chronicle Stats Bar
    const summary = node('section', 'host-chronicle-strip');
    summary.append(
      node('strong', '', w.interaction.count + ' 段已存剧情 · ' + w.interaction.actions + ' 次行动'),
      node('span', 'muted', pg ? '跨零点或不够最低行动费用时收束回合' : '正式演播存档')
    );
    pane.append(summary);

    return pane;
  }

  let familyGraphOpen = true;

  function buildFamilyGraphCard(w) {
    const unlocked = getUnlockedSecretSet(w);
    const castNow = new Set(w?.cast || []);
    const wrap = node('details', 'family-graph-card');
    wrap.open = familyGraphOpen;
    wrap.ontoggle = () => {
      familyGraphOpen = wrap.open;
    };

    const sum = node('summary', 'family-graph-summary');
    const sumLeft = node('div', 'family-graph-title-wrap');
    sumLeft.append(
      node('strong', '', '徐家五人关系图谱'),
      node('span', 'muted', '点选人物直达档案 · 遗嘱审核余 1 年')
    );
    sum.append(sumLeft, node('span', 'family-graph-caret', '展开/收起'));
    wrap.append(sum);

    const svg = svgEl('svg', {
      viewBox: '0 0 360 184',
      class: 'family-graph-svg',
      role: 'img',
      'aria-label': '徐家五人关系图谱：沈知韫、徐念薇、徐承邺、苏婉青与主角徐志北'
    });

    const edges = [
      // Blood mother-son (gold solid)
      { x1: 180, y1: 38, x2: 128, y2: 138, cls: 'fg-edge is-blood', lx: 142, ly: 86, label: '亲生母子' },
      // Adopted siblings (subtle dashed)
      { x1: 180, y1: 38, x2: 64, y2: 88, cls: 'fg-edge is-adopt', lx: 120, ly: 49, label: '收养' },
      { x1: 180, y1: 38, x2: 294, y2: 86, cls: 'fg-edge is-adopt', lx: 240, ly: 49, label: '收养' },
      // Married couple (rose solid; highlights when INTEL-002 unlocked)
      {
        x1: 294, y1: 86, x2: 268, y2: 146,
        cls: 'fg-edge is-spouse' + (unlocked.has('INTEL-002') ? ' is-secret-lit' : ''),
        lx: 302, ly: 122,
        label: unlocked.has('INTEL-002') ? '夫妻·眼线' : '夫妻'
      },
      // Protagonist to elder sister & sister-in-law (soft hairlines)
      { x1: 128, y1: 138, x2: 64, y2: 88, cls: 'fg-edge is-kin', lx: 82, ly: 124, label: '姐弟' },
      { x1: 128, y1: 138, x2: 268, y2: 146, cls: 'fg-edge is-kin', lx: 198, ly: 158, label: '嫂叔' }
    ];

    for (const e of edges) {
      svg.append(svgEl('line', { x1: e.x1, y1: e.y1, x2: e.x2, y2: e.y2, class: e.cls }));
      const lbl = svgEl('text', { x: e.lx, y: e.ly, class: 'fg-edge-label', 'text-anchor': 'middle' });
      lbl.textContent = e.label;
      svg.append(lbl);
    }

    const nodes = [
      { name: '沈知韫', x: 180, y: 38, sub: '生母·40·代掌', secret: 'INTEL-001', tone: 'gold', lblTop: true },
      { name: '徐念薇', x: 64, y: 88, sub: '二姐·23·养姐', secret: 'SECRET-XNW-PAINTING', tone: 'mist', lblTop: true },
      { name: '徐承邺', x: 294, y: 86, sub: '大哥·25·养兄', secret: 'INTEL-003', tone: 'stone', lblTop: true },
      { name: '苏婉青', x: 268, y: 146, sub: '大嫂·24·少奶奶', secret: 'INTEL-002', tone: 'rose', lblTop: false },
      { name: '徐志北', x: 128, y: 138, sub: '你·20·独子', secret: '', tone: 'host', lblTop: false }
    ];

    for (const nd of nodes) {
      const isSelected = nd.name === selectedChar;
      const isHost = nd.name === '徐志北';
      const isHere = castNow.has(nd.name);
      const secLit = Boolean(nd.secret && unlocked.has(nd.secret));

      const g = svgEl('g', {
        class: 'fg-node is-' + nd.tone + (isSelected ? ' is-selected' : '') + (isHere ? ' is-here' : ''),
        tabindex: '0',
        role: 'button',
        'aria-label': nd.name + '（' + nd.sub + '）'
      });

      if (isSelected || isHost) {
        g.append(svgEl('circle', { cx: nd.x, cy: nd.y, r: isHost ? 22 : 21, class: 'fg-node-halo' }));
      }
      g.append(svgEl('circle', { cx: nd.x, cy: nd.y, r: isHost ? 17 : 16, class: 'fg-node-core' }));

      const txt = svgEl('text', { x: nd.x, y: nd.y + 4, class: 'fg-node-name', 'text-anchor': 'middle' });
      txt.textContent = isHost ? '你' : nd.name.slice(1);
      g.append(txt);

      const fullLbl = svgEl('text', {
        x: nd.x,
        y: nd.y + (nd.lblTop ? -22 : 29),
        class: 'fg-node-sub',
        'text-anchor': 'middle'
      });
      fullLbl.textContent = (isHost ? '徐志北 · ' : nd.name + ' · ') + nd.sub.split('·')[0];
      g.append(fullLbl);

      if (isHere && !isHost) {
        g.append(svgEl('circle', { cx: nd.x + 12, cy: nd.y - 12, r: 3.4, class: 'fg-here-dot' }));
      }
      if (secLit) {
        g.append(svgEl('circle', { cx: nd.x - 12, cy: nd.y - 12, r: 3.4, class: 'fg-secret-dot' }));
      }

      const activate = () => {
        haptic(8);
        if (isHost) {
          openHub('host');
          return;
        }
        const changed = selectedChar !== nd.name;
        selectedChar = nd.name;
        renderWorld(true);
        if (changed) {
          stopCharGreeting();
          playCharGreeting(nd.name, { manual: false });
        }
      };
      g.addEventListener('click', activate);
      g.addEventListener('keydown', ev => {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          activate();
        }
      });
      svg.append(g);
    }

    wrap.append(svg);

    const legend = node('div', 'family-graph-legend');
    legend.append(
      node('span', 'fg-leg-item', '● 绿点：此刻同场'),
      node('span', 'fg-leg-item', '● 绯点：暗线已揭'),
      node('span', 'fg-leg-item', '— 金线：唯一遗嘱继承')
    );
    wrap.append(legend);
    return wrap;
  }

  function renderRosterTab(w, panels) {
    const pane = node('div', 'hub-pane');
    const rosterNames = [
      ...PEOPLE,
      ...Object.keys(panels).filter(k => k !== '系统宿主' && !PEOPLE.includes(k))
    ];
    if (w.vigilance && !rosterNames.includes('徐承邺')) {
      rosterNames.push('徐承邺');
    }
    if (!rosterNames.includes(selectedChar)) {
      selectedChar = (w.cast && w.cast[0]) || rosterNames[0] || '沈知韫';
    }

    pane.append(buildFamilyGraphCard(w));

    // Horizontal Character Selector Rail
    const rail = node('div', 'roster-rail');
    rail.setAttribute('role', 'tablist');
    for (const name of rosterNames) {
      const meta = CHAR_META[name] || { role: '角色', hasPortrait: false };
      const pInfo = panels[name]?.stats || {};
      const isHere = (w.cast || []).includes(name);
      const btn = node('button', 'roster-pill');
      btn.type = 'button';
      btn.setAttribute('role', 'tab');
      btn.setAttribute('aria-selected', String(name === selectedChar));

      const thumbWrap = node('span', 'roster-thumb-wrap');
      if (hasCharacterPortrait(name)) {
        const im = node('img', 'roster-thumb');
        im.src = withThumb(image(name, 'into.png'), 'avatar');
        im.alt = '';
        im.loading = 'lazy';
        im.decoding = 'async';
        thumbWrap.append(im);
      } else {
        thumbWrap.append(node('span', 'roster-thumb-fallback', name.slice(0, 1)));
      }
      thumbWrap.append(node('i', 'presence-dot' + (isHere ? ' is-here' : '')));

      const info = node('span', 'roster-pill-info');
      let pillSub = pInfo['好感'] ? ('好感 ' + pInfo['好感'].raw) : (w.presence?.[name]?.location || meta.role);
      if (name === '徐承邺' && w.vigilance) {
        const maxV = Math.max(0, ...(w.vigilance.targets || []).map(x => Number(x.vigilance) || 0));
        pillSub = (w.vigilance.position || '外地') + (maxV >= 20 ? (' · 警惕 ' + maxV) : '');
      }
      info.append(
        node('strong', '', name),
        node('span', '', pillSub)
      );
      btn.append(thumbWrap, info);
      btn.onclick = () => {
        haptic(8);
        const changed = selectedChar !== name;
        selectedChar = name;
        renderWorld(true);
        if (changed) {
          stopCharGreeting();
          playCharGreeting(name, { manual: false });
        }
      };
      rail.append(btn);
    }
    pane.append(rail);

    // Selected Character Feature Card
    const name = selectedChar;
    const meta = CHAR_META[name] || { role: '登场人物', accent: '#d6b278', hasPortrait: false, fullbody: false };
    const charPanel = panels[name] || { stats: {}, ordered: [] };
    const locObj = w.presence?.[name];
    const isHere = (w.cast || []).includes(name);

    const card = node('section', 'char-stage-card');

    if (hasCharacterPortrait(name)) {
      const slots = getCharacterSlots(name);
      const banner = node('div', 'char-banner');
      const img = node('img', 'char-banner-img');
      img.src = withThumb(slots.into || Object.values(slots)[0] || image(name, 'into.png'), 'plate');
      img.alt = name;
      img.loading = 'lazy';
      img.decoding = 'async';
      const scrim = node('div', 'char-banner-scrim');
      const overlay = node('div', 'char-banner-overlay');

      const titleBox = node('div', 'char-banner-title');
      titleBox.append(node('h3', '', name));
      const sub = node('div', 'char-banner-sub');
      sub.append(node('span', '', meta.role));
      if (locObj) {
        sub.append(node('span', 'presence-badge' + (isHere ? ' is-here' : ''), isHere ? '此刻在场' : locObj.location));
      }
      titleBox.append(sub);
      overlay.append(titleBox);

      const bannerActions = node('div', 'char-banner-actions');
      if (hasGreetingClips(name)) {
        const playingNow = isGreetingSpeaking && greetingSpeaker === name;
        const voiceBtn = node('button', 'greeting-voice-btn' + (playingNow ? ' is-playing' : ''));
        voiceBtn.type = 'button';
        voiceBtn.dataset.greetingChar = name;
        voiceBtn.dataset.sfxHandled = '1';
        voiceBtn.setAttribute('aria-pressed', String(playingNow));
        voiceBtn.setAttribute('aria-label', '播放' + name + '角色语音');
        voiceBtn.append(
          icon('volume', 'voice-btn-svg'),
          node('span', 'greeting-voice-label', playingNow ? '播音中' : '听一声')
        );
        voiceBtn.onclick = () => {
          haptic(8);
          playCharGreeting(name, { manual: true });
        };
        bannerActions.append(voiceBtn);
      }
      if (Object.keys(slots).length > 0) {
        const openBtn = node('button', 'portrait-open-btn', '展开立绘');
        openBtn.type = 'button';
        openBtn.onclick = () => { haptic(10); showPortrait(name, slots.fullbody ? 'fullbody' : ''); };
        bannerActions.append(openBtn);
      }
      if (bannerActions.childElementCount > 0) {
        overlay.append(bannerActions);
      }
      banner.append(img, scrim, overlay);
      card.append(banner);
    } else {
      const head = node('div', 'char-body');
      const row = node('div', 'pref-row');
      const lbl = node('div', 'pref-row-label');
      const vigPos = name === '徐承邺' && w.vigilance?.position ? w.vigilance.position : '';
      const isManorPos = p => p === '徐家主宅' || p === '徐家住宅';
      const subText = locObj
        ? (locObj.location + (locObj.reason ? ' · ' + locObj.reason : ''))
        : (vigPos ? (isManorPos(vigPos) ? '徐家主宅 · 此刻在主宅' : vigPos) : '当前行踪未记');
      lbl.append(node('strong', '', name + ' · ' + meta.role), node('span', '', subText));
      row.append(lbl);
      head.append(row);
      card.append(head);
    }

    const body = node('div', 'char-body');
    if (locObj && meta.hasPortrait) {
      const locNote = node('div', 'meta-chip');
      locNote.style.width = 'fit-content';
      locNote.append(icon('map', 'chip-svg'), node('span', '', locObj.location + (locObj.reason ? ' · ' + locObj.reason : '')));
      body.append(locNote);
    }

    // Check if character supports 5-axis SVG Radar Chart
    const radarKeys = ['好感', '羞耻', '体力', '欲望', '堕落'];
    const hasRadar = radarKeys.filter(k => charPanel.stats[k]?.num !== null && charPanel.stats[k]?.num !== undefined).length >= 3;
    if (hasRadar) {
      const radarWrap = node('div', 'radar-wrap');
      radarWrap.append(buildRadarSvg(charPanel.stats, meta.accent));
      body.append(radarWrap);
    }

    // Animated Stat Bars for Bounded Numeric Metrics
    const barMeta = {
      '好感': 'linear-gradient(90deg, #b86a5e, #e49c8d)',
      '羞耻': 'linear-gradient(90deg, #b99968, #f0d7a8)',
      '体力': 'linear-gradient(90deg, #4b8f6f, #7ecba4)',
      '欲望': 'linear-gradient(90deg, #9f4448, #df7278)',
      '堕落': 'linear-gradient(90deg, #7d4a69, #c484a7)'
    };
    const charBuffs = w.buffs?.[name] || [];
    const rawPassiveForGuide = charPanel.stats['被动']?.raw || 'Lv.0';
    const passiveLvM = /Lv\.(\d+)/.exec(rawPassiveForGuide);
    const passiveLvNum = passiveLvM ? Number(passiveLvM[1]) : 0;
    const depNum = charPanel.stats['堕落']?.num ?? 0;
    const isPregBool = charPanel.stats['怀孕']?.bool === true;
    const depCoef = 0.6;
    const baseShameCap = Math.max(0, 100 - Math.floor(depNum * depCoef));
    const charControlVal = PEOPLE.includes(name) ? heroineControlValue(w, name) : 0;
    const charGuideCtx = {
      name,
      aff: charPanel.stats['好感']?.num ?? 0,
      shame: charPanel.stats['羞耻']?.num ?? 0,
      stamina: charPanel.stats['体力']?.num ?? 0,
      des: charPanel.stats['欲望']?.num ?? 0,
      dep: depNum,
      passiveLv: passiveLvNum,
      isPreg: isPregBool,
      shameCap: isPregBool ? Math.min(35, baseShameCap) : baseShameCap,
      hasFluidLock: charBuffs.some(b => isFluidLock(b)),
      control: charControlVal,
      relation: w.relation_options?.[name] || {},
      phys: w.physiology?.[name] || null
    };
    if (PEOPLE.includes(name)) body.prepend(relationLedger(charGuideCtx, w.passive_tiers));
    const toggleCharInspect = key => {
      haptic(8);
      inspectedCharStat = inspectedCharStat === key ? '' : key;
      renderWorld(true);
    };

    const barItems = name === '徐承邺' ? [] : charPanel.ordered.filter(it => barMeta[it.key] && it.num !== null);
    if (barItems.length) {
      body.append(node('div', 'stat-inspect-hint', '轻点任意属性或状态标签，查看沉浸作用与增减途径'));
      const grid = node('div', 'char-bars-grid');
      for (const it of barItems) {
        const hasGuide = Boolean(STAT_GUIDE.char[it.key]);
        const isInsp = inspectedCharStat === it.key;
        const bCard = node(hasGuide ? 'button' : 'div', 'char-bar-card' + (hasGuide ? ' is-inspectable' : '') + (isInsp ? ' is-inspected' : ''));
        if (hasGuide) {
          bCard.type = 'button';
          bCard.setAttribute('aria-expanded', String(isInsp));
          bCard.onclick = () => toggleCharInspect(it.key);
        }
        const top = node('div', 'char-bar-top');
        const lblWrap = node('span', 'char-bar-label');
        lblWrap.append(node('span', '', it.key));
        if (hasGuide) lblWrap.append(node('span', 'stat-info-dot', 'ⓘ'));
        top.append(lblWrap, node('b', '', it.raw));
        const track = node('div', 'stat-track');
        const fill = node('span', 'stat-bar');
        fill.style.width = Math.max(0, Math.min(100, it.num)) + '%';
        fill.style.background = barMeta[it.key];
        track.append(fill);
        bCard.append(top, track);
        grid.append(bCard);
      }
      body.append(grid);
      if (CHAR_BAR_GUIDE_KEYS.has(inspectedCharStat) && barItems.some(it => it.key === inspectedCharStat)) {
        const gPanel = buildStatGuidePanel('char', inspectedCharStat, charGuideCtx, () => {
          inspectedCharStat = '';
          renderWorld(true);
        });
        if (gPanel) body.append(gPanel);
      }
    }

    // Remaining Secondary Status Chips (高潮 / 内射 / 怀孕 / 被动 / etc.)
    const chipItems = charPanel.ordered.filter(it => !barMeta[it.key] && it.key !== '怀孕');
    const phys = w.physiology?.[name];
    const renderedChipKeys = new Set();
    const mkStatusChip = (chipKey, label, valueText) => {
      const hasGuide = Boolean(STAT_GUIDE.char[chipKey]);
      const isInsp = inspectedCharStat === chipKey;
      renderedChipKeys.add(chipKey);
      const chip = node(hasGuide ? 'button' : 'span', 'status-chip' + (hasGuide ? ' is-inspectable' : '') + (isInsp ? ' is-inspected' : ''));
      if (hasGuide) {
        chip.type = 'button';
        chip.setAttribute('aria-expanded', String(isInsp));
        chip.onclick = () => toggleCharInspect(chipKey);
      }
      chip.append(node('span', '', label), node('b', '', valueText));
      if (hasGuide) chip.append(node('span', 'stat-info-dot', 'ⓘ'));
      return chip;
    };
    if (chipItems.length || phys) {
      const chips = node('div', 'status-chip-row');
      for (const it of chipItems) {
        const display = it.bool === true ? '是' : it.bool === false ? '否' : it.raw;
        chips.append(mkStatusChip(it.key, it.key, display));
      }
      if (phys) {
        if (phys.cycle_phase) {
          const cycVal = (phys.cycle_phase === '孕期停经' || !phys.hormone_short_tag || phys.hormone_short_tag === '平稳')
            ? phys.cycle_phase
            : (phys.cycle_phase + '·' + phys.hormone_short_tag);
          chips.append(mkStatusChip('生理周期', '生理周期', cycVal));
        }
        const known = {none: '无已知迹象', observed: '尚未确认', confirmed: '已确认'};
        chips.append(mkStatusChip('孕育状态', '孕育状态', known[phys.pregnancy_stage] || known.none));
        if (Number(phys.unrelieved_streak) > 0 && !phys.satiated) {
          chips.append(mkStatusChip('连续投入', '连续投入', phys.unrelieved_streak + ' 拍'));
        } else if (phys.satiated) {
          chips.append(mkStatusChip('高潮', '绝顶饱足', '余温缓流'));
        }
      }
      const wetVal = Number(w?.intimate?.wetness?.[name] || 0);
      if (PEOPLE.includes(name) && (wetVal >= 20 || w?.intimate?.scene_active)) {
        const wetLbl = wetVal >= 80 ? '泛滥湿透' : (wetVal >= 50 ? '明显泛水' : (wetVal >= 20 ? '微微濡湿' : '干爽平静'));
        chips.append(mkStatusChip('生理湿润', '生理湿润', wetLbl + ' (' + wetVal + ')'));
      }
      body.append(chips);
      if (phys) body.append(physiologyDetails(name));
      if (renderedChipKeys.has(inspectedCharStat) && STAT_GUIDE.char[inspectedCharStat]) {
        const gPanel = buildStatGuidePanel('char', inspectedCharStat, charGuideCtx, () => {
          inspectedCharStat = '';
          renderWorld(true);
        });
        if (gPanel) body.append(gPanel);
      }
    }

    // Persistent BUFF Badges (e.g., 持续_体液锁定)
    if (charBuffs.length) {
      const bRow = node('div', 'buff-row');
      for (const b of charBuffs) {
        const badge = node('span', 'buff-badge');
        badge.append(node('b', '', stripAuraSymbols(b.name)), node('span', '', '尚余 ' + b.turns + ' 刻' + (b.effect ? ' · ' + b.effect : '')));
        bRow.append(badge);
      }
      body.append(bRow);
    }

    // Unlocked Secrets, Cross-Heroine Undercurrents & Delivered Intimate Gifts (Zero-noise when empty)
    if (PEOPLE.includes(name)) {
      const secretOwnerMap = {
        'INTEL-001': { owner: '沈知韫', label: '深圳分部账目' },
        'INTEL-002': { owner: '苏婉青', label: '眼线身份已破' },
        'INTEL-003': { owner: '徐承邺', label: '收购盲区' },
        'SECRET-XNW-PAINTING': { owner: '徐念薇', label: '画室蒙布旧画' }
      };
      const charSecrets = (Array.isArray(w?.secrets_unlocked) ? w.secrets_unlocked : [])
        .map(k => secretOwnerMap[k])
        .filter(x => x && x.owner === name);
      const ihMap = w?.intimate?.inter_heroine || {};
      const ihLabels = { 1: '暗生疑心', 2: '撞破掌握', 3: '默契共谋' };
      const ihItems = Object.entries(ihMap)
        .filter(([pair, lv]) => Number(lv) >= 1 && pair.split('->')[0] === name)
        .map(([pair, lv]) => ({ other: pair.split('->')[1], label: ihLabels[Number(lv)] || ('阶 ' + lv) }));

      const insightHint = w?.social_insight_hints?.[name];
      if (insightHint && insightHint.label) {
        const toneCls = ['coy', 'caution', 'warn', 'warm', 'open'].includes(insightHint.tone) ? (' is-' + insightHint.tone) : '';
        const iBadge = node('div', 'social-insight-badge' + toneCls);
        iBadge.append(node('span', '', '局势研判 · ' + insightHint.label));
        body.append(iBadge);
      }

      if (charSecrets.length || ihItems.length) {
        const metaRow = node('div', 'buff-row');
        for (const s of charSecrets) {
          const b = node('span', 'buff-badge');
          b.append(node('b', '', '已破暗线'), node('span', '', s.label));
          metaRow.append(b);
        }
        for (const ih of ihItems) {
          const b = node('span', 'buff-badge');
          b.append(node('b', '', '对' + ih.other), node('span', '', ih.label));
          metaRow.append(b);
        }
        body.append(metaRow);
      }

      const giftList = Array.isArray(w?.delivered_intimate_gifts?.[name]) ? w.delivered_intimate_gifts[name] : [];
      if (giftList.length) {
        const gRow = node('div', 'fetish-chip-row');
        gRow.append(node('span', 'muted', '已收私密礼：'));
        for (const g of giftList.slice(-6)) {
          gRow.append(node('span', 'fetish-chip', String(g)));
        }
        body.append(gRow);
      }
    }

    // Bidirectional Power Balance Bar (Heroines only · -100 Her Dominance <-> +100 Host Dominance)
    if (PEOPLE.includes(name)) {
      const ctrlVal = charControlVal;
      const ctrlTier = controlTierLabel(ctrlVal);
      const ctrlSigned = ctrlVal > 0 ? ('+' + ctrlVal) : String(ctrlVal);
      const ctrlTone = ctrlVal <= -16 ? 'is-her' : (ctrlVal >= 16 ? 'is-host' : 'is-tug');
      const pctPos = Math.max(0, Math.min(100, (ctrlVal + 100) / 2));
      const fillLeft = Math.min(50, pctPos);
      const fillWidth = Math.abs(pctPos - 50);

      const pbCard = node('div', 'power-balance-card ' + ctrlTone);
      const pbHead = node('div', 'power-balance-head');
      const pbTitleBtn = node('button', 'power-balance-guide-btn' + (inspectedCharStat === '权力天平' ? ' is-inspected' : ''));
      pbTitleBtn.type = 'button';
      pbTitleBtn.setAttribute('aria-expanded', String(inspectedCharStat === '权力天平'));
      pbTitleBtn.append(node('strong', '', '权力天平'), node('span', 'stat-info-dot', 'ⓘ'));
      pbTitleBtn.onclick = () => toggleCharInspect('权力天平');

      const pbState = node('span', 'power-balance-pill ' + ctrlTone);
      pbState.append(node('span', '', ctrlTier), node('b', 'power-balance-num', ctrlSigned));
      pbHead.append(pbTitleBtn, pbState);
      pbCard.append(pbHead);

      if (inspectedCharStat === '权力天平') {
        const gPanel = buildStatGuidePanel('char', '权力天平', charGuideCtx, () => {
          inspectedCharStat = '';
          renderWorld(true);
        });
        if (gPanel) pbCard.append(gPanel);
      }

      const pbTrack = node('div', 'power-balance-track');
      pbTrack.setAttribute('role', 'meter');
      pbTrack.setAttribute('aria-label', `${name}权力天平 ${ctrlTier} ${ctrlSigned}`);
      pbTrack.setAttribute('aria-valuemin', '-100');
      pbTrack.setAttribute('aria-valuemax', '100');
      pbTrack.setAttribute('aria-valuenow', String(ctrlVal));
      pbTrack.append(node('span', 'power-balance-tug-zone'));
      pbTrack.append(node('span', 'power-balance-zero'));
      const pbFill = node('span', 'power-balance-fill ' + ctrlTone);
      pbFill.style.left = fillLeft + '%';
      pbFill.style.width = fillWidth + '%';
      const pbThumb = node('span', 'power-balance-thumb ' + ctrlTone);
      pbThumb.style.left = pctPos + '%';
      pbTrack.append(pbFill, pbThumb);
      pbCard.append(pbTrack);

      const pbAxis = node('div', 'power-balance-axis');
      pbAxis.append(
        node('span', '', '她主导'),
        node('span', 'power-balance-axis-mid', '危险拉锯 0'),
        node('span', '', '你主导')
      );
      pbCard.append(pbAxis);
      body.append(pbCard);
    }

    // 5-Zone Body Development & Signature Sensitive Zone Card (Heroines only · Collapsible)
    if (PEOPLE.includes(name)) {
      const bzMeta = w.body_zone_meta || {};
      const zones = Array.isArray(bzMeta.zones) && bzMeta.zones.length ? bzMeta.zones : ['oral', 'hand', 'chest', 'foot', 'core'];
      const zLabels = bzMeta.labels || { oral: '口舌', hand: '纤手', chest: '胸乳', foot: '玉足', core: '深处' };
      const sigMap = bzMeta.signatures || { '沈知韫': 'foot', '苏婉青': 'chest', '徐念薇': 'hand' };
      const lvLabels = Array.isArray(bzMeta.level_labels) && bzMeta.level_labels.length >= 4
        ? bzMeta.level_labels : ['生涩防备', '敏感初开', '熟稔沉溺', '彻底开发'];
      const sigZone = sigMap[name] || '';
      const hDev = w.intimate?.body_dev?.[name] || {};
      const sigScore = sigZone ? Math.max(0, Math.min(100, Number(hDev[sigZone]) || 0)) : 0;
      const sigLv = sigScore >= 80 ? 3 : sigScore >= 50 ? 2 : sigScore >= 20 ? 1 : 0;
      const devCount = zones.filter(z => (Number(hDev[z]) || 0) >= 20).length;

      const bdCard = node('details', 'hub-fold body-dev-card');
      const bdFoldKey = name + ':bodydev';
      if (bdFoldKey in rosterFoldOpenState) bdCard.open = Boolean(rosterFoldOpenState[bdFoldKey]);
      bdCard.addEventListener('toggle', () => { rosterFoldOpenState[bdFoldKey] = bdCard.open; });
      const bdHead = node('summary', 'hub-fold-summary');
      const unlockedCues = heroineUnlockedBodyCues(w, name);
      const bdTitle = node('div', 'hub-fold-title');
      bdTitle.append(
        node('strong', '', '身体开发 · 部位敏感度'),
        node('span', 'muted', (sigZone ? ('招牌 ' + (zLabels[sigZone] || sigZone) + ' Lv.' + sigLv + ' · ') : '') + '已开敏 ' + devCount + ' / ' + zones.length + ' 部位' + (unlockedCues.length ? (' · 记忆锚点 ' + unlockedCues.length) : ''))
      );
      const bdRight = node('span', 'fold-right');
      bdRight.append(
        sigZone ? node('span', 'sig-zone-pill', '★ 招牌：' + (zLabels[sigZone] || sigZone)) : node('span', 'item-tag', '5 部位'),
        node('span', 'fold-caret', '▾')
      );
      const overview = node('span','zone-overview');
      for (const z of zones) {
        const score = Number(hDev[z]) || 0;
        const learn = w.relation_options?.[name]?.learning?.[z];
        const method = score === 100 ? ' · ' + (learn?.label || '暂不可提议') : '';
        overview.append(node('span','',`${z === sigZone ? '★ ' : ''}${zLabels[z] || z} ${score} · ${zoneDistance(score)}${method}`));
      }
      bdTitle.append(overview);
      bdHead.append(bdTitle, bdRight);
      bdCard.append(bdHead);

      const bdBody = node('div', 'hub-fold-body');
      const bdGrid = node('div', 'body-dev-grid');
      for (const z of zones) {
        const sc = Math.max(0, Math.min(100, Number(hDev[z]) || 0));
        const lv = sc >= 80 ? 3 : sc >= 50 ? 2 : sc >= 20 ? 1 : 0;
        const isSig = z === sigZone;
        const item = node('div', 'body-dev-item' + (isSig ? ' is-signature' : ''));
        const top = node('div', 'body-dev-top');
        top.append(
          node('span', 'body-dev-name', (zLabels[z] || z) + (isSig ? ' ★' : '')),
          node('b', '', 'Lv.' + lv + ' · ' + sc)
        );
        const track = node('div', 'stat-track');
        const fill = node('span', 'stat-bar');
        fill.style.width = sc + '%';
        fill.style.background = isSig
          ? 'linear-gradient(90deg, #b83b5e, #f2b483)'
          : 'linear-gradient(90deg, #7d4a69, #d48ba8)';
        track.append(fill);
        item.append(top, track, node('div', 'body-dev-lv', lvLabels[lv] || ''));
        const learning = w.relation_options?.[name]?.learning?.[z];
        item.append(node('p','stat-inline-note', `熟练 ${sc} / 100 · ${zoneDistance(sc)}`));
        const history = learning?.history || [];
        if (history.length) {
          const recall = node('details','zone-recall');
          recall.append(node('summary','',`回看 ${history.length} 条原话 · 不计行动`));
          for (const row of history) recall.append(node('p','stat-inline-note',`第 ${row.round} 次行动 · ${row.text}`));
          item.append(recall);
        } else item.append(node('p','stat-inline-note','暂无可回看的原话'));
        if (learning?.withdrawn) item.append(node('p','stat-inline-note','本人已撤回，旧提议停用'));
        else if (learning?.snippet) {
          const tryBtn = node('button','body-cue-chip',learning.label + ' · 加入草稿');
          tryBtn.type = 'button';
          tryBtn.onclick = () => {
            const live = snapshot?.world?.relation_options?.[name];
            if (selectedChar !== name || !live?.available || live.learning?.[z]?.snippet !== learning.snippet) return toast('现场已变，请重新查看');
            insertChipSnippet(learning.snippet, composerSheetOpen, true);
          };
          item.append(tryBtn);
        } else item.append(node('p','stat-inline-note','当前暂无可用提议'));
        bdGrid.append(item);
      }
      bdBody.append(bdGrid);
      if (unlockedCues.length) {
        const cueStrip = node('div', 'body-cue-strip');
        cueStrip.append(node('span', 'body-cue-label', '✦ 身体记忆锚点（实际互动时可触发）'));
        const cueList = node('div', 'body-cue-list');
        const castHere = Array.isArray(w.cast) ? w.cast : [];
        const isHereNow = castHere.includes(name);
        for (const cue of unlockedCues) {
          const btn = node('button', 'body-cue-chip' + (cue.cooldown > 0 ? ' is-cooldown' : ''));
          btn.type = 'button';
          btn.title = cue.cue_hint || '';
          btn.append(node('span', '', '✦ ' + cue.name));
          if (cue.cooldown > 0) btn.append(node('em', '', '冷却中'));
          btn.onclick = () => {
            if (cue.cooldown > 0) {
              toast(`${cue.name} 刚触发过，隔 1 轮可再拨动`);
              return;
            }
            const live = snapshot?.world;
            if (isHereNow && selectedChar === name && live?.relation_options?.[name]?.can_suggest && cue.snippet &&
                heroineUnlockedBodyCues(live,name).some(c => c.id === cue.id && !c.cooldown && c.snippet === cue.snippet)) {
              insertChipSnippet(cue.snippet, composerSheetOpen, true);
              return;
            }
            toast(`${cue.name}：${cue.cue_hint || '实际互动时可触发回响'}`);
          };
          cueList.append(btn);
        }
        cueStrip.append(cueList);
        bdBody.append(cueStrip);
      }
      bdBody.append(
        node('p', 'stat-inline-note', '提议可在草稿中修改或删除。只有本人明确回应才会更改或撤回约定，历史原话仅供回看。'),
        node('p', 'stat-inline-note', '五区开发只增不退（Lv.0–3：0 / 20 / 50 / 80），单回至多聚焦 2 区（轻中 +4 / 深度 +8），随阶梯叠加 +5% / +12% / +22% 高潮推进；20 回看、50 对照、80 微调、100 可商量共同做法。具体记忆须有对应经历和 50 点熟练，改意后停用，实际互动且对象明确时可触发回响（每人每拍最多一次，冷却一拍，实际增量见结算）。')
      );
      bdCard.append(bdBody);
      body.append(bdCard);
    }

    // 8-Slot Velvet Private Wardrobe Equipment Box (Heroines only · Collapsible)
    if (PEOPLE.includes(name)) {
      const wBox = w.intimate?.wardrobe?.[name] || { owned: [], equipped: {}, slot_state: {} };
      const ownedList = Array.isArray(wBox.owned) ? wBox.owned : [];
      const ownedById = new Map();
      for (const wi of ownedList) {
        if (wi && wi.id) ownedById.set(wi.id, wi);
      }
      const equippedUnique = collectHeroineEquippedWardrobe(w, name);
      const wdCard = node('details', 'hub-fold wardrobe-card');
      const wdFoldKey = name + ':wardrobe';
      const wdDefaultOpen = equippedUnique.length > 0 || ownedList.length > 0 || Boolean(wardrobeSelectedSlot[name]);
      wdCard.open = (wdFoldKey in rosterFoldOpenState) ? Boolean(rosterFoldOpenState[wdFoldKey]) : wdDefaultOpen;
      wdCard.addEventListener('toggle', () => { rosterFoldOpenState[wdFoldKey] = wdCard.open; });
      const wdHead = node('summary', 'hub-fold-summary');
      const wdTitle = node('div', 'hub-fold-title');
      wdTitle.append(
        node('strong', '', '👗 私人衣橱 · 八处穿戴匣'),
        node('span', 'muted', equippedUnique.length ? ('此刻穿着 ' + equippedUnique.length + ' 件定制衣饰') : '轻点任一穿戴位查看或换穿藏衣')
      );
      const wdRight = node('span', 'fold-right');
      wdRight.append(
        node('span', 'item-tag' + (equippedUnique.length ? ' is-effect' : ''), '藏衣 ' + ownedList.length),
        node('span', 'fold-caret', '▾')
      );
      wdHead.append(wdTitle, wdRight);
      wdCard.append(wdHead);

      const wdBody = node('div', 'hub-fold-body wardrobe-body');
      const dailySum = w.intimate?.daily_outfit_summary?.[name] || null;
      if (dailySum) {
        const obsLine = dailySum.observable_summary ?? dailySum.summary_line ?? '';
        const actionCue = dailySum.action_cue || null;
        if (obsLine || actionCue || dailySum.pending_wear || ownedList.length >= 48) {
          const heroSumCard = node('div', 'wardrobe-first-screen');
          if (obsLine) {
            heroSumCard.append(node('div', 'wardrobe-visible-line', '此刻可见：' + obsLine));
          }
          if (ownedList.length >= 48) {
            heroSumCard.append(node('div', 'status-warn', '衣橱已满 ' + ownedList.length + '/48 件，请先整理再赠新衣。'));
          }
          if (dailySum.pending_wear && dailySum.pending_wear.item_name) {
            const pwBar = node('div', 'wardrobe-pending-bar');
            pwBar.append(node('span', 'item-tag is-effect', '已留到下次更衣：' + dailySum.pending_wear.item_name));
            const pwClr = node('button', 'btn-outline is-tiny', '取消');
            pwClr.type = 'button';
            pwClr.disabled = wardrobeBusy || shopBusy || !canTransactDeterministic();
            pwClr.onclick = () => void setWardrobePendingWear(name, '');
            pwBar.append(pwClr);
            heroSumCard.append(pwBar);
          }
          if (actionCue) {
            if (actionCue.quote) {
              heroSumCard.append(node('div', 'wardrobe-cue-quote', '她曾说过：「' + actionCue.quote + '」'));
            }
            const cueActs = node('div', 'wardrobe-item-actions');
            if (actionCue.primary_action && actionCue.primary_action.label) {
              const pBtn = node('button', 'btn-gold', actionCue.primary_action.label);
              pBtn.type = 'button';
              pBtn.onclick = () => {
                haptic(8);
                const curV = ($('input')?.value || '').trim();
                const sn = actionCue.primary_action.snippet || '';
                if (sn) {
                  syncDraftInputs(curV ? (curV + ' ' + sn) : sn);
                  save();
                }
                if ($('worldDialog')?.open) $('worldDialog').close();
                openComposerSheet({ focus: true });
              };
              cueActs.append(pBtn);
            }
            if (actionCue.secondary_action && actionCue.secondary_action.kind === 'alter_in_shop') {
              const sAct = actionCue.secondary_action;
              const srcIt = ownedById.get(sAct.source_item_id) || null;
              const sBtn = node('button', 'btn-outline', sAct.label || '照这件改');
              sBtn.type = 'button';
              sBtn.onclick = () => openShopFromWardrobe({
                heroine: name,
                slot: sAct.slot || srcIt?.wardrobe?.slot || '',
                sourceItem: srcIt,
                reasonQuote: sAct.reason_quote || '',
                openForge: true
              });
              cueActs.append(sBtn);
            }
            if (cueActs.childNodes.length) heroSumCard.append(cueActs);
          }
          wdBody.append(heroSumCard);
        }
      }
      if (dailySum && dailySum.base_name) {
        const dailyBar = node('div', 'wardrobe-daily-bar');
        const dLeft = node('div', 'wardrobe-daily-info');
        dLeft.append(
          node('span', 'muted', dailySum.context_kind === 'home' ? '今日居家常服：' : '今日外出常服：'),
          node('strong', '', dailySum.base_name)
        );
        if (dailySum.auto_gifted_name) {
          dLeft.append(node('span', 'item-tag is-effect', '主动穿戴·' + dailySum.auto_gifted_name));
        }
        dailyBar.append(dLeft);
        if (dailySum.rotation_enabled !== false) {
          const cycBtn = node('button', 'btn-outline is-tiny', wardrobeBusy ? '切换中…' : '换一套');
          cycBtn.type = 'button';
          cycBtn.disabled = wardrobeBusy || shopBusy || !canTransactDeterministic();
          cycBtn.onclick = () => void cycleHeroineDailyOutfit(name);
          dailyBar.append(cycBtn);
        }
        wdBody.append(dailyBar);
      }
      const curSlot = wardrobeSelectedSlot[name] || '';
      const grid8 = node('div', 'wardrobe-grid-8');
      for (const sl of WARDROBE_SLOT_ORDER) {
        const eqId = String(wBox.equipped?.[sl] || '').trim();
        const eqItem = eqId ? ownedById.get(eqId) : null;
        const slState = String(wBox.slot_state?.[sl] || 'intact');
        const isPrimary = eqItem ? ((eqItem.wardrobe?.slot || sl) === sl) : true;
        const slotCount = ownedList.filter(it => {
          const occ = Array.isArray(it?.wardrobe?.occupies) ? it.wardrobe.occupies : [it?.wardrobe?.slot];
          return it?.wardrobe?.slot === sl || occ.includes(sl);
        }).length;
        const cell = node(
          'button',
          'wardrobe-slot-cell'
            + (eqItem ? ' is-equipped' : '')
            + (curSlot === sl ? ' is-selected' : '')
            + (slState !== 'intact' && eqItem ? (' is-state-' + slState) : '')
        );
        cell.type = 'button';
        cell.onclick = () => {
          haptic(8);
          const nextSlot = (wardrobeSelectedSlot[name] === sl) ? '' : sl;
          wardrobeSelectedSlot[name] = nextSlot;
          rosterFoldOpenState[wdFoldKey] = true;
          renderWorld(true);
          if (nextSlot) {
            requestAnimationFrame(() => {
              $('worldContent')?.querySelector('.wardrobe-drawer')?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' });
            });
          }
        };
        const cTop = node('div', 'wardrobe-slot-top');
        cTop.append(
          node('span', 'wardrobe-slot-name', (WARDROBE_SLOT_ICONS[sl] || '') + ' ' + (WARDROBE_SLOT_LABELS[sl] || sl))
        );
        if (eqItem && slState !== 'intact') {
          cTop.append(node('span', 'wardrobe-state-pill is-' + slState, WARDROBE_STATE_LABELS[slState] || slState));
        } else if (slotCount > 0 && !eqItem) {
          cTop.append(node('span', 'wardrobe-count-pill', String(slotCount)));
        }
        cell.append(cTop);
        if (eqItem) {
          const bLv = Number(eqItem.wardrobe?.boldness || 2);
          cell.append(node('div', 'wardrobe-slot-item', isPrimary ? eqItem.name : ('↳ ' + eqItem.name)));
          cell.append(node('div', 'wardrobe-slot-meta', (WARDROBE_BOLDNESS_LABELS[bLv] || '贴身') + (isPrimary ? '' : ' · 连体覆盖')));
        } else {
          cell.append(node('div', 'wardrobe-slot-empty', '默认常服'));
          cell.append(node('div', 'wardrobe-slot-meta', slotCount ? (slotCount + ' 件可换') : '尚无藏衣'));
        }
        grid8.append(cell);
      }
      wdBody.append(grid8);

      if (curSlot && WARDROBE_SLOT_ORDER.includes(curSlot)) {
        const drawer = node('div', 'wardrobe-drawer');
        const eqIdCur = String(wBox.equipped?.[curSlot] || '').trim();
        const eqItemCur = eqIdCur ? ownedById.get(eqIdCur) : null;
        const slStateCur = String(wBox.slot_state?.[curSlot] || 'intact');
        const dHead = node('div', 'wardrobe-drawer-head');
        dHead.append(
          node('strong', '', (WARDROBE_SLOT_ICONS[curSlot] || '') + ' ' + (WARDROBE_SLOT_LABELS[curSlot] || curSlot) + ' · 衣橱详情'),
          node('span', 'muted', eqItemCur ? ('当前：' + eqItemCur.name + '（' + (WARDROBE_STATE_LABELS[slStateCur] || '整洁') + '）') : '当前穿着默认常服')
        );
        drawer.append(dHead);

        if (eqItemCur) {
          const curBox = node('div', 'wardrobe-equipped-panel');
          const tagRow = node('div', 'item-tags');
          const bLvC = Number(eqItemCur.wardrobe?.boldness || 2);
          tagRow.append(node('span', 'item-tag is-effect', WARDROBE_BOLDNESS_LABELS[bLvC] || '贴身'));
          for (const stg of (eqItemCur.wardrobe?.sensory_tags || []).slice(0, 3)) {
            tagRow.append(node('span', 'item-tag', stg));
          }
          for (const trk of (eqItemCur.wardrobe?.traits || []).slice(0, 3)) {
            if (WARDROBE_TRAIT_LABELS[trk]) tagRow.append(node('span', 'item-tag', '✦ ' + WARDROBE_TRAIT_LABELS[trk]));
          }
          curBox.append(tagRow);
          if (eqItemCur.desc) curBox.append(node('p', 'item-desc', eqItemCur.desc));
          const curActs = node('div', 'wardrobe-item-actions');
          const pinBtn = node('button', 'btn-outline', eqItemCur.pinned ? '已固定 · 取消' : '固定穿戴');
          pinBtn.type = 'button';
          pinBtn.title = '日常轮换会保留这件';
          pinBtn.disabled = wardrobeBusy || shopBusy || !canTransactDeterministic();
          pinBtn.onclick = () => void toggleWardrobePin(name, eqItemCur.id);
          curActs.append(pinBtn);
          const alterCurBtn = node('button', 'btn-outline', '✦ 照这件改');
          alterCurBtn.type = 'button';
          alterCurBtn.onclick = () => openShopFromWardrobe({
            heroine: name,
            slot: curSlot,
            sourceItem: eqItemCur,
            reasonQuote: eqItemCur.followup?.preference?.quote || '',
            openForge: true
          });
          curActs.append(alterCurBtn);
          const unBtn = node('button', 'btn-outline', wardrobeBusy ? '处理中…' : '脱下（留衣橱）');
          unBtn.type = 'button';
          unBtn.disabled = wardrobeBusy || shopBusy || !canTransactDeterministic();
          unBtn.onclick = () => void directUnequipWardrobe(name, curSlot);
          curActs.append(unBtn);
          if (Number(eqItemCur.worn_count || 0) >= 1 || slStateCur === 'removed') {
            const ksBtn = node('button', 'btn-outline', '🎀 取走收入珍藏盒');
            ksBtn.type = 'button';
            ksBtn.disabled = wardrobeBusy || shopBusy || !canTransactDeterministic();
            ksBtn.onclick = () => void moveWardrobeToKeepsake(name, eqItemCur.id);
            curActs.append(ksBtn);
          }
          curBox.append(curActs);
          drawer.append(curBox);
        }

        const slotItems = ownedList.filter(it => {
          const occ = Array.isArray(it?.wardrobe?.occupies) ? it.wardrobe.occupies : [it?.wardrobe?.slot];
          return it?.wardrobe?.slot === curSlot || occ.includes(curSlot);
        });
        if (slotItems.length) {
          const listWrap = node('div', 'wardrobe-owned-list');
          for (const wi of slotItems) {
            const isWearing = eqIdCur === wi.id;
            const rowCard = node('div', 'wardrobe-owned-row' + (isWearing ? ' is-wearing' : ''));
            const rTop = node('div', 'wardrobe-owned-top');
            rTop.append(
              node('strong', '', wi.name + (isWearing ? '（穿着中）' : '')),
              node('span', 'item-tag', (wi.boldness_label || WARDROBE_BOLDNESS_LABELS[wi.wardrobe?.boldness || 2] || '贴身') + (wi.worn_count ? (' · 已穿' + wi.worn_count + '次') : ' · 初次试穿'))
            );
            rowCard.append(rTop);
            const sTags = Array.isArray(wi.wardrobe?.sensory_tags) ? wi.wardrobe.sensory_tags.join(' · ') : '';
            if (sTags) rowCard.append(node('div', 'wardrobe-owned-sensory', sTags));
            if (wi.gate_hint) rowCard.append(node('div', 'wardrobe-owned-hint muted', wi.gate_hint));
            const rActs = node('div', 'wardrobe-item-actions');
            if (!isWearing) {
              const storyBtn = node('button', 'btn-gold', isHere ? '带入下幕请她换上' : '须同处一室方可递衣');
              storyBtn.type = 'button';
              storyBtn.disabled = !isHere;
              storyBtn.onclick = () => {
                haptic(10);
                attachOperationToComposer({
                  operation: { code: 'equip_wardrobe', recipient: name, item_id: wi.id },
                  label: '👗 请' + name + '换上「' + wi.name + '」',
                  defaultAction: buildWardrobeCarryPrompt(name, wi.name, wi.wardrobe?.slot, wi.wardrobe?.boldness, false)
                });
              };
              rActs.append(storyBtn);
              if (wi.can_direct_equip) {
                const dirBtn = node('button', 'btn-jade', wardrobeBusy ? '换穿中…' : '立即换穿 · 0 体力');
                dirBtn.type = 'button';
                dirBtn.disabled = wardrobeBusy || shopBusy || !canTransactDeterministic();
                dirBtn.onclick = () => void directEquipWardrobe(name, wi.id, wi);
                rActs.append(dirBtn);
              } else if (wi.can_schedule_pending) {
                const pwBtn = node('button', 'btn-outline', '留到下次更衣');
                pwBtn.type = 'button';
                pwBtn.disabled = wardrobeBusy || shopBusy || !canTransactDeterministic();
                pwBtn.onclick = () => void setWardrobePendingWear(name, wi.id, 'next_change');
                rActs.append(pwBtn);
              }
              const altOwnedBtn = node('button', 'btn-outline', '照这件改');
              altOwnedBtn.type = 'button';
              altOwnedBtn.onclick = () => openShopFromWardrobe({
                heroine: name,
                slot: curSlot,
                sourceItem: wi,
                reasonQuote: wi.followup?.preference?.quote || '',
                openForge: true
              });
              rActs.append(altOwnedBtn);
            }
            if (Number(wi.worn_count || 0) >= 1 && !isWearing) {
              const ks2 = node('button', 'btn-outline', '🎀 取走收入珍藏盒');
              ks2.type = 'button';
              ks2.disabled = wardrobeBusy || shopBusy || !canTransactDeterministic();
              ks2.onclick = () => void moveWardrobeToKeepsake(name, wi.id);
              rActs.append(ks2);
            }
            rowCard.append(rActs);
            listWrap.append(rowCard);
          }
          drawer.append(listWrap);
        } else {
          const emptyBox = node('div', 'wardrobe-empty-slot');
          emptyBox.append(node('span', 'muted', name + ' 的这个穿戴位还没有定制衣饰。买下衣饰并赠予她后会自动收入此匣。'));
          const emptyActs = node('div', 'wardrobe-item-actions');
          const findBtn = node('button', 'btn-gold', '找一件');
          findBtn.type = 'button';
          findBtn.onclick = () => openShopFromWardrobe({ heroine: name, slot: curSlot, openForge: false });
          const goForge = node('button', 'btn-outline', '✦ 去定制');
          goForge.type = 'button';
          goForge.onclick = () => openShopFromWardrobe({ heroine: name, slot: curSlot, openForge: true });
          emptyActs.append(findBtn, goForge);
          emptyBox.append(emptyActs);
          drawer.append(emptyBox);
        }
        wdBody.append(drawer);
      }
      wdCard.append(wdBody);
      body.append(wdCard);
    }

    // Deterministic EXP Passive Skill Upgrade Card (Heroines only · Collapsible)
    if (PEOPLE.includes(name) && Array.isArray(w.passive_tiers) && w.passive_tiers.length) {
      const rawPassive = charPanel.stats['被动']?.raw || 'Lv.0';
      const lvM = /Lv\.(\d+)/.exec(rawPassive);
      const curLv = lvM ? Number(lvM[1]) : 0;
      const curTier = w.passive_tiers[curLv] || w.passive_tiers[0];
      const nextTier = w.passive_tiers[curLv + 1] || null;
      const hostExp = panels['系统宿主']?.stats?.['经验值']?.num ?? 0;
      const canUnlockNow = Boolean(nextTier && hostExp >= nextTier.cost);

      const pCard = node('details', 'hub-fold passive-card');
      const pFoldKey = name + ':passive';
      pCard.open = (pFoldKey in rosterFoldOpenState) ? Boolean(rosterFoldOpenState[pFoldKey]) : canUnlockNow;
      pCard.addEventListener('toggle', () => { rosterFoldOpenState[pFoldKey] = pCard.open; });
      const pHead = node('summary', 'hub-fold-summary');
      const pTitle = node('div', 'hub-fold-title');
      pTitle.append(
        node('strong', '', '定向被动 · ' + curTier.tag + ' ' + curTier.name),
        node('span', 'muted', nextTier ? (canUnlockNow ? ('可解锁下一阶 ' + nextTier.tag) : ('下阶需 ' + nextTier.cost + ' 经验')) : '已达最高阶深渊支配')
      );
      const pRight = node('span', 'fold-right');
      pRight.append(node('span', 'item-tag' + (canUnlockNow ? ' is-effect' : ''), '经验 ' + hostExp), node('span', 'fold-caret', '▾'));
      pHead.append(pTitle, pRight);
      pCard.append(pHead);

      const pBody = node('div', 'hub-fold-body');
      pBody.append(node('p', 'passive-effect', curTier.effect));
      if (curLv >= 2 && w.relation_options?.[name]?.hint) pBody.append(node('p', 'muted', w.relation_options[name].hint));

      if (nextTier) {
        const nextBox = node('div', 'passive-next-box');
        const nMeta = node('div', 'passive-next-meta');
        nMeta.append(
          node('span', '', '下一阶：' + nextTier.tag + ' ' + nextTier.name),
          node('b', '', '消耗 ' + nextTier.cost + ' 经验')
        );
        nextBox.append(nMeta, node('p', 'passive-effect', nextTier.effect));
        const pActs = node('div', 'passive-actions');
        const enoughExp = hostExp >= nextTier.cost;
        const upBtn = node('button', 'btn-jade', shopBusy ? '解锁中…' : ('解锁 ' + nextTier.tag + ' · ' + nextTier.cost + ' EXP · 0体力'));
        upBtn.type = 'button';
        upBtn.disabled = !enoughExp || !canTransactDeterministic();
        upBtn.onclick = () => void upgradePassiveSkill(name);
        pActs.append(upBtn);
        const blockReason = !enoughExp ? ('经验值尚差 ' + (nextTier.cost - hostExp)) : transactBlockReason();
        if (blockReason && upBtn.disabled) {
          pActs.append(node('span', 'shop-reason-hint', blockReason));
        }
        nextBox.append(pActs);
        pBody.append(nextBox);
      } else {
        pBody.append(node('span', 'item-tag is-effect', '已达最高阶深渊支配'));
      }
      pCard.append(pBody);
      body.append(pCard);
    }

    // Dedicated Vigilance Monitor Panel for 徐承邺 (strictly hides 发现几率)
    if (name === '徐承邺' && w.vigilance) {
      const vCard = node('section', 'vigilance-card');
      const vHead = node('div', 'vigilance-head');
      const isHome = w.vigilance.position === '徐家主宅' || w.vigilance.position === '徐家住宅';
      const vTitleBtn = node('button', 'vigilance-guide-btn' + (inspectedCharStat === '警惕' ? ' is-inspected' : ''));
      vTitleBtn.type = 'button';
      vTitleBtn.setAttribute('aria-expanded', String(inspectedCharStat === '警惕'));
      vTitleBtn.append(node('strong', '', '徐承邺监视态势'), node('span', 'stat-info-dot', 'ⓘ'));
      vTitleBtn.onclick = () => toggleCharInspect('警惕');
      vHead.append(
        vTitleBtn,
        node('span', 'vigilance-pos-pill' + (isHome ? ' is-home' : ''), isHome ? '徐家主宅 · 正在主宅' : (w.vigilance.position || '外地'))
      );
      vCard.append(vHead);
      if (inspectedCharStat === '警惕') {
        const gPanel = buildStatGuidePanel('char', '警惕', charGuideCtx, () => {
          inspectedCharStat = '';
          renderWorld(true);
        });
        if (gPanel) vCard.append(gPanel);
      }
      const discLabels = { 0: '无察', 1: '怀疑', 2: '线索', 3: '目击锁定', 4: '实锤' };
      const fallbackRole = {
        '苏婉青': '妻子 · 极敏',
        '沈知韫': '母亲 · 伦理盲区',
        '徐念薇': '承邺养妹 · 易掩护',
        '徐志北': '养弟 · 连带汇聚'
      };
      const vList = node('div', 'vigilance-list');
      for (const t of (w.vigilance.targets || [])) {
        const vRow = node('div', 'vigilance-row');
        const vTop = node('div', 'vigilance-row-top');
        const stageNum = Number.isFinite(Number(t.stage))
          ? Number(t.stage)
          : (t.discovery >= 3 || t.vigilance >= 85 ? 4 : t.vigilance >= 65 ? 3 : t.vigilance >= 40 ? 2 : t.vigilance >= 20 ? 1 : 0);
        const stageLbl = t.stage_label || (t.discovery >= 3 ? (discLabels[t.discovery] || '目击锁定') : ['无察', '起疑', '查岗', '紧盯', '摊牌'][stageNum] || '无察');
        const roleLbl = t.role_label || fallbackRole[t.name] || '';
        const leftWrap = node('span', 'vigilance-row-left');
        leftWrap.append(node('span', '', t.name));
        if (roleLbl) leftWrap.append(node('span', 'vigilance-role-pill', roleLbl));
        leftWrap.append(node('span', 'vigilance-stage-pill is-tier-' + stageNum, stageLbl));
        vTop.append(
          leftWrap,
          node('b', '', '警惕 ' + t.vigilance + ' / 100')
        );
        const track = node('div', 'stat-track');
        const fill = node('span', 'stat-bar');
        fill.style.width = Math.max(0, Math.min(100, t.vigilance)) + '%';
        fill.style.background = stageNum >= 3
          ? 'linear-gradient(90deg, #9f4448, #e07272)'
          : stageNum === 2
            ? 'linear-gradient(90deg, #b87333, #f2b47c)'
            : stageNum === 1
              ? 'linear-gradient(90deg, #b99968, #f0d7a8)'
              : 'linear-gradient(90deg, #4b8f6f, #7ecba4)';
        track.append(fill);
        vRow.append(vTop, track);
        if (t.reason) {
          vRow.append(node('div', 'vigilance-reason', '疑点：' + t.reason));
        }
        vList.append(vRow);
      }
      vCard.append(vList, node('span', 'muted', '轻点标题查看分渠道、分人物敏感度与五阶回返机制；外地密室无外传渠道绝不凭空涨警惕。'));
      body.append(vCard);
    }

    if (!charPanel.ordered.length && !(name === '徐承邺' && w.vigilance)) {
      body.append(node('p', 'muted', '当前存档尚未记录该人物的数值面板。'));
    }

    card.append(body);
    pane.append(card);
    return pane;
  }

  function renderMapTab(w) {
    const pane = node('div', 'hub-pane');
    const locations = w.policy?.locations || Object.keys(MAP_COORDS);
    const currentLoc = w.location || locations[0];
    if (!selectedMapPlace || !locations.includes(selectedMapPlace)) {
      selectedMapPlace = locations.find(l => l !== currentLoc) || currentLoc;
    }

    const devCountByLoc = {};
    for (const dev of (w.deployed_items || [])) {
      const dl = dev?.location || '';
      if (dl) devCountByLoc[dl] = (devCountByLoc[dl] || 0) + 1;
    }

    const canvasCard = node('section', 'map-canvas-card');
    canvasCard.append(buildCityMapSvg(locations, w.presence, currentLoc, selectedMapPlace, loc => {
      selectedMapPlace = loc;
      renderWorld(true);
    }));
    pane.append(canvasCard);

    // Travel Action Bar for Selected Destination
    const travelBar = node('section', 'map-travel-bar');
    const info = node('div', 'map-travel-info');
    const isHere = selectedMapPlace === currentLoc;
    const travelCost = customReserveCost(w);
    const travelAllowed = !isHere && !ordinaryBlocked() && afford(travelCost);
    const reasonText = isHere ? '你此刻正身处此地'
      : !canDecide() ? '请先读完本段剧情后再启程'
      : resting() ? '当前需先完成休整'
      : !afford(travelCost) ? ('当前体力不足 ' + travelCost)
      : (travelCost > 0 ? ('将作为自定义行动提交 · 暂扣 ' + travelCost + ' 体力') : '亲密护航中 · 将作为自定义行动提交');
    info.append(node('strong', '', selectedMapPlace), node('span', '', reasonText));
    const goBtn = node('button', 'cta-gold', isHere ? '当前位置' : '前往此地');
    goBtn.type = 'button';
    goBtn.disabled = !travelAllowed;
    goBtn.style.minHeight = '42px';
    goBtn.style.padding = '8px 16px';
    goBtn.onclick = async () => {
      if (goBtn.disabled) return;
      haptic(14);
      const dest = selectedMapPlace;
      $('worldDialog').close();
      await enqueue('前往' + dest, { code: 'move_player', destination: dest });
    };
    travelBar.append(info, goBtn);
    pane.append(travelBar);

    // P1-3: Visual Schedule Radar (SSOT from backend interaction_runtime.build_schedule_radar)
    const radar = w.schedule_radar;
    if (radar && Array.isArray(radar.heroines) && radar.heroines.length) {
      const radarCard = node('section', 'schedule-radar-card');
      const rHead = node('div', 'radar-head');
      const rTitleWrap = node('div', 'radar-title-wrap');
      rTitleWrap.append(
        node('strong', '', '今日行踪沙盘'),
        node('span', 'radar-clock', `${radar.weekday || ''} ${radar.current_time || ''}`)
      );
      const anyClear = radar.heroines.some(h => h.clarity === 'clear');
      rHead.append(
        rTitleWrap,
        node('span', 'radar-clarity-pill' + (anyClear ? ' is-clear' : ''), anyClear ? '洞察消雾中' : '公开常驻规律')
      );
      radarCard.append(rHead);

      if (Array.isArray(radar.opportunity_windows) && radar.opportunity_windows.length) {
        const winRow = node('div', 'radar-window-row');
        for (const win of radar.opportunity_windows) {
          const wBtn = node(
            'button',
            'radar-win-pill' + (win.location === selectedMapPlace ? ' is-selected' : ''),
            `✦ 独处窗 · ${win.time_label} · ${placeShortLabel(win.location)}（${win.heroine}）`
          );
          wBtn.type = 'button';
          wBtn.onclick = () => {
            haptic(8);
            uiCue('tap');
            selectedMapPlace = win.location;
            renderWorld(true);
          };
          winRow.append(wBtn);
        }
        radarCard.append(winRow);
      }

      const grid = node('div', 'radar-grid');
      const hdr = node('div', 'radar-row is-header');
      hdr.append(node('span', 'radar-name-col', '人物'));
      for (const lbl of (radar.slot_labels || [])) {
        hdr.append(node('span', 'radar-slot-hdr', lbl));
      }
      grid.append(hdr);

      for (const h of radar.heroines) {
        const row = node('div', 'radar-row');
        const nameCell = node('div', 'radar-name-col');
        nameCell.append(node('strong', '', h.name));
        let subNote = '';
        if (h.story_arrival && typeof h.arriving_here_min === 'number') {
          subNote = `约定 ${h.arriving_here_min}m 后抵达`;
        } else if (typeof h.arriving_here_min === 'number') {
          subNote = `约 ${h.arriving_here_min}m 后到此处`;
        } else if (h.arriving_soon) {
          subNote = '稍后可能抵达';
        } else if (h.next_shift?.destination) {
          const shiftTxt = h.next_shift.time
            ? `${h.next_shift.time} → ${placeShortLabel(h.next_shift.destination)}`
            : `常规赴${placeShortLabel(h.next_shift.destination)}`;
          subNote = h.co_present ? (`同场中 · 常规 ${shiftTxt}`) : shiftTxt;
        }
        if (subNote) nameCell.append(node('small', 'radar-sub-note', subNote));
        row.append(nameCell);

        for (let idx = 0; idx < (h.slots || []).length; idx++) {
          const sl = h.slots[idx];
          const loc = sl.location || '';
          const isCurLoc = loc === currentLoc;
          const isPicked = loc === selectedMapPlace;
          const cell = node(
            'button',
            'radar-slot'
              + (idx === 0 ? ' is-now' : '')
              + (isCurLoc ? ' is-here' : '')
              + (isPicked ? ' is-selected' : '')
              + (h.clarity === 'fog' && idx > 0 ? ' is-fog' : ''),
            loc ? placeShortLabel(loc) : '—'
          );
          cell.type = 'button';
          cell.disabled = !loc;
          cell.title = loc ? `${h.name} · ${radar.slot_labels?.[idx] || ''} · ${loc}` : '行程未明';
          cell.onclick = () => {
            if (!loc) return;
            haptic(8);
            uiCue('tap');
            selectedMapPlace = loc;
            renderWorld(true);
          };
          row.append(cell);
        }
        grid.append(row);
      }
      radarCard.append(grid);
      pane.append(radarCard);
    }

    // Detailed Location Cards
    const list = node('section', 'location-list');
    for (const loc of locations) {
      const card = node('button', 'location-card' + (loc === currentLoc ? ' is-here' : '') + (loc === selectedMapPlace ? ' is-selected' : ''));
      card.type = 'button';
      const main = node('div', 'location-card-main');
      const title = node('strong', '', loc);
      if (loc === currentLoc) title.append(node('span', 'quest-badge', '当前所在'));
      if (devCountByLoc[loc]) {
        title.append(node('span', 'map-device-badge', '📷 ' + devCountByLoc[loc] + ' 台装置'));
      }
      main.append(title);

      const whoHere = Object.entries(w.presence || {}).filter(([, p]) => p.location === loc);
      const pplRow = node('div', 'location-card-people');
      if (whoHere.length) {
        for (const [who, p] of whoHere) {
          pplRow.append(node('span', 'mini-who-tag', who + (p.reason ? ' · ' + p.reason : '')));
        }
      } else {
        pplRow.append(node('span', 'mini-who-tag', '此刻无人停留'));
      }
      main.append(pplRow);
      card.append(main);
      card.onclick = () => {
        haptic(8);
        selectedMapPlace = loc;
        renderWorld(true);
      };
      list.append(card);
    }
    pane.append(list);

    return pane;
  }

  function renderBagTab(w, panels) {
    const pane = node('div', 'hub-pane');
    const hostPoints = panels['系统宿主']?.stats?.['积分']?.num ?? 0;

    const curTask = w.tasks?.current;
    const pendingQueue = Array.isArray(w.tasks?.pending_items) && w.tasks.pending_items.length
      ? w.tasks.pending_items
      : (w.tasks?.pending_item ? [w.tasks.pending_item] : []);

    const allItems = w.items || [];
    const heldItems = allItems.filter(it => (it.fields?.['当前状态'] || '仓库中') !== '已交付');
    const deployedItems = Array.isArray(w.deployed_items) ? w.deployed_items : [];
    const deliveredList = Array.isArray(w.delivered_items)
      ? w.delivered_items.map(it => ({
          id: it.id,
          name: it.name,
          quantity: it.quantity,
          remaining_turns: null,
          giftable: false,
          fields: {
            '当前状态': it.status || '已交付',
            '类型': it.type || '永久性',
            '使用对象': it.target || '',
            '描述': it.desc || '',
          }
        }))
      : [];
    const legacyGifted = allItems.filter(it => (it.fields?.['当前状态'] || '') === '已交付');
    const giftedItems = [...deliveredList, ...legacyGifted];
    const castHere = Array.isArray(w.cast) ? w.cast : [];
    const custCost = customReserveCost(w);
    const custBadge = custCost > 0 ? (' (-' + custCost + ' 体力)') : ' (护航 0)';
    const keepsakes = Array.isArray(w?.intimate?.keepsakes) ? w.intimate.keepsakes.filter(k => k && k.id && k.name) : [];

    // Smart default sub-tab: prioritize claimable quest rewards, else held items
    const subKey = activeBagSubTab || (pendingQueue.length ? 'quest' : 'held');
    const subBar = node('div', 'sub-pill-bar');
    subBar.setAttribute('role', 'tablist');
    const bagTabs = [
      ['held', '随身', heldItems.length, false],
      ['keepsakes', '珍藏', keepsakes.length, false],
      ['quest', '委托', (curTask ? 1 : 0) + pendingQueue.length, pendingQueue.length > 0],
      ['deployed', '已部署', deployedItems.length, false],
      ['gifted', '已赠予', giftedItems.length, false]
    ];
    for (const [k, label, cnt, alertDot] of bagTabs) {
      const btn = node('button', 'sub-pill-btn' + (subKey === k ? ' is-active' : ''));
      btn.type = 'button';
      btn.setAttribute('role', 'tab');
      btn.setAttribute('aria-selected', String(subKey === k));
      btn.append(node('span', '', label));
      if (cnt > 0) btn.append(node('em', 'sub-pill-cnt', String(cnt)));
      if (alertDot) btn.append(node('i', 'sub-pill-dot'));
      btn.onclick = () => {
        haptic(8);
        activeBagSubTab = k;
        renderWorld(true);
      };
      subBar.append(btn);
    }
    pane.append(subBar);

    if (subKey === 'quest') {
      if (pendingQueue.length) {
        const rawPending = String(pendingQueue[0]).trim();
        const pm = /^(TASK-\d+)\s*\|\s*([^|]+?)\s*\|完成回合(\d+)$/.exec(rawPending);
        const claimCard = node('section', 'quest-claim-card');
        const cHead = node('div', 'quest-claim-head');
        const cTitle = node('strong', '');
        const qSuffix = pendingQueue.length > 1 ? ('（队列共 ' + pendingQueue.length + ' 项）') : '';
        cTitle.append(icon('gift', 'chip-svg'), node('span', '', (pm ? ('待领委托奖励 · ' + pm[1]) : '待领委托奖励') + qSuffix));
        cHead.append(cTitle, node('span', 'item-tag is-effect', '0 体力 · 即时入囊'));
        claimCard.append(cHead, node('p', 'quest-claim-desc', pm ? ('可领取奖励小物：「' + pm[2].trim() + '」（第 ' + pm[3] + ' 回合达成）') : rawPending));
        if (pendingQueue.length > 1) {
          claimCard.append(node('p', 'muted', '后续待领：' + pendingQueue.slice(1).join('；')));
        }
        const cActs = node('div', 'quest-claim-actions');
        const claimBtn = node('button', 'btn-jade', shopBusy ? '领取中…' : '领取委托奖励 · 免费');
        claimBtn.type = 'button';
        claimBtn.disabled = !canTransactDeterministic();
        claimBtn.onclick = () => void claimTaskReward();
        cActs.append(claimBtn);
        const reason = transactBlockReason();
        if (reason && !canTransactDeterministic()) {
          cActs.append(node('span', 'shop-reason-hint', reason));
        }
        claimCard.append(cActs);
        pane.append(claimCard);
      }

      if (curTask) {
        const qCard = node('section', 'quest-card');
        const head = node('div', 'quest-head');
        head.append(
          node('div', 'quest-title', curTask.title || '进行中委托'),
          node('span', 'quest-badge', (QUEST_TIERS[curTask.tier] || curTask.tier || '委托') + ' · ' + (curTask.status || '进行中'))
        );
        const metaText = '目标：' + (curTask.target || '系统宿主') + ' · ' + (curTask.attr || '') + ' ≥ ' + (curTask.value ?? '')
          + (curTask.item_desc ? '\n附赠小物：' + curTask.item_desc : '')
          + (curTask.issue_round ? '\n发布回合：第 ' + curTask.issue_round + ' 回合' : '');
        qCard.append(head, node('div', 'quest-meta', metaText));

        const rewardSummary = QUEST_REWARDS[curTask.tier];
        if (rewardSummary) {
          const rewardLine = node('div', 'quest-reward-line');
          rewardLine.append(icon('sparkle', 'chip-svg'), node('span', '', '达成奖励：' + rewardSummary));
          qCard.append(rewardLine);
        }

        const targetPanel = panels[curTask.target]?.stats?.[curTask.attr];
        if (targetPanel && targetPanel.num !== null && Number.isFinite(Number(curTask.value)) && Number(curTask.value) > 0) {
          const curV = targetPanel.num, reqV = Number(curTask.value);
          const pct = Math.max(0, Math.min(100, Math.round((curV / reqV) * 100)));
          const row = node('div', 'vital-row');
          const top = node('div', 'vital-row-top');
          top.append(node('span', '', '当前达成进度'), node('b', '', curV + ' / ' + reqV));
          const track = node('div', 'stat-track');
          const bar = node('span', 'stat-bar');
          bar.style.width = pct + '%';
          bar.style.background = 'linear-gradient(90deg, var(--gold-deep), var(--gold-bright))';
          track.append(bar);
          row.append(top, track);
          qCard.append(row);
        }
        pane.append(qCard);
      } else if (!pendingQueue.length) {
        const emptyQ = node('section', 'empty-card');
        emptyQ.append(icon('scroll'), node('p', '', '此刻暂无进行中委托，随剧情推进自动承接下一项'));
        pane.append(emptyQ);
      }

      if (w.tasks?.history?.length) {
        const histBox = node('details', 'settlement-details');
        histBox.style.padding = '0 6px';
        histBox.append(node('summary', '', '查看已完成委托（' + w.tasks.history.length + '） ▾'));
        for (const h of w.tasks.history) histBox.append(node('p', 'muted', h));
        pane.append(histBox);
      }
      return pane;
    }

    const renderInlinePicker = (item, usageMode) => {
      if (!bagPickerState || bagPickerState.itemId !== item.id) return null;
      const box = node('div', 'bag-inline-picker');

      if (bagPickerState.mode === 'use') {
        const effStr = String(item.fields?.['系统效果'] || item.system_effect || '').trim();
        const isHostLaw = /^(?:host_cap:|host_endure:|host_vital:)/.test(effStr);
        const targets = isHostLaw ? ['徐志北'] : [...castHere, '室内氛围'];
        if (!targets.includes(bagPickerState.target)) bagPickerState.target = targets[0] || (isHostLaw ? '徐志北' : '室内氛围');
        const isConsumable = !isHostLaw && usageMode === 'consumable_target';
        const maxQty = isConsumable ? Math.max(1, Math.min(5, Number(item.quantity) || 1)) : 1;
        const curQty = Math.max(1, Math.min(maxQty, Number(bagPickerState.qty) || 1));
        bagPickerState.qty = curQty;
        box.append(node('div', 'bag-picker-title', isHostLaw ? '作用于宿主自身（常驻生效，主动启运可稳气回耐）' : '选择作用目标'));
        const chips = node('div', 'bag-picker-chips');
        for (const t of targets) {
          const b = node('button', 'bag-picker-chip' + (bagPickerState.target === t ? ' is-active' : ''), t);
          b.type = 'button';
          b.onclick = () => {
            bagPickerState = { ...bagPickerState, target: t };
            renderWorld(true);
          };
          chips.append(b);
        }
        box.append(chips);
        if (isConsumable && maxQty > 1) {
          const qtyRow = node('div', 'bag-picker-qty');
          qtyRow.append(node('span', '', '使用数量：'));
          const minusBtn = node('button', 'bag-picker-chip', '−');
          minusBtn.type = 'button';
          minusBtn.disabled = curQty <= 1;
          minusBtn.onclick = () => { bagPickerState = { ...bagPickerState, qty: Math.max(1, curQty - 1) }; renderWorld(true); };
          const plusBtn = node('button', 'bag-picker-chip', '+');
          plusBtn.type = 'button';
          plusBtn.disabled = curQty >= maxQty;
          plusBtn.onclick = () => { bagPickerState = { ...bagPickerState, qty: Math.min(maxQty, curQty + 1) }; renderWorld(true); };
          qtyRow.append(minusBtn, node('strong', '', curQty + ' / ' + maxQty), plusBtn);
          box.append(qtyRow);
        }
        const buildUsePayload = () => {
          const tgt = isHostLaw ? '徐志北' : (bagPickerState.target || '室内氛围');
          const qty = isConsumable ? (bagPickerState.qty || 1) : 1;
          const op = { code: 'use_item', item_id: item.id, target: tgt };
          if (qty > 1) op.quantity = qty;
          const qtyTag = qty > 1 ? ('×' + qty) : '';
          const qtyText = qty > 1 ? (qty + '份') : '';
          if (isHostLaw) {
            return {
              operation: op,
              label: '启运「' + item.name + '」→ 自身',
              defaultAction: '（暗中启运随身器物' + item.name + '，稳住气息并调动充沛体能）'
            };
          }
          return {
            operation: op,
            label: '🧴 使用「' + item.name + qtyTag + '」→ ' + tgt,
            defaultAction: tgt === '室内氛围'
              ? ('（拿出' + qtyText + item.name + '，在屋内启用营造氛围）')
              : ('（拿出' + qtyText + item.name + '，自然地对' + tgt + '使用）')
          };
        };
        const foot = node('div', 'bag-picker-foot');
        const confirmBtn = node('button', 'btn-gold', '挂载并写行动' + custBadge);
        confirmBtn.type = 'button';
        confirmBtn.disabled = ordinaryBlocked() || !afford(custCost);
        confirmBtn.onclick = () => attachOperationToComposer({ ...buildUsePayload(), append: false });
        const addBtn = node('button', 'btn-outline', '+ 加入本轮组合');
        addBtn.type = 'button';
        addBtn.disabled = ordinaryBlocked() || !afford(custCost);
        addBtn.onclick = () => attachOperationToComposer({ ...buildUsePayload(), append: true });
        const cancelBtn = node('button', 'btn-outline', '取消');
        cancelBtn.type = 'button';
        cancelBtn.onclick = () => { bagPickerState = null; renderWorld(true); };
        foot.append(confirmBtn, addBtn, cancelBtn);
        box.append(foot);
      } else if (bagPickerState.mode === 'deploy') {
        box.append(node('div', 'bag-picker-title', '安装位置（当前：' + (w.location || '当前地点') + '）'));
        const chips = node('div', 'bag-picker-chips');
        for (const sp of DEPLOY_SPOT_PRESETS) {
          const b = node('button', 'bag-picker-chip' + (bagPickerState.spot === sp ? ' is-active' : ''), sp);
          b.type = 'button';
          b.onclick = () => {
            bagPickerState = { ...bagPickerState, spot: sp };
            renderWorld(true);
          };
          chips.append(b);
        }
        box.append(chips);
        const spotInput = node('input', 'bag-picker-input');
        spotInput.type = 'text';
        spotInput.maxLength = 40;
        spotInput.placeholder = '自定义安装点位（如：床头灯座后侧）';
        spotInput.value = bagPickerState.spot || '';
        spotInput.oninput = () => { bagPickerState.spot = spotInput.value; };
        box.append(spotInput);

        const hideLabel = node('label', 'bag-picker-check');
        const hideChk = node('input');
        hideChk.type = 'checkbox';
        hideChk.checked = bagPickerState.hidden !== false;
        hideChk.onchange = () => { bagPickerState.hidden = hideChk.checked; };
        hideLabel.append(hideChk, node('span', '', '隐蔽部署（尽量避免被在场人察觉）'));
        box.append(hideLabel);

        const foot = node('div', 'bag-picker-foot');
        const confirmBtn = node('button', 'btn-gold', '挂载部署行动' + custBadge);
        confirmBtn.type = 'button';
        confirmBtn.disabled = ordinaryBlocked() || !afford(custCost);
        confirmBtn.onclick = () => {
          const spot = String(spotInput.value || bagPickerState.spot || '隐蔽角落').trim() || '隐蔽角落';
          const hidden = hideChk.checked;
          attachOperationToComposer({
            operation: { code: 'deploy_item', item_id: item.id, spot, hidden },
            label: '📷 部署「' + item.name + '」@ ' + spot + (hidden ? '（隐蔽）' : ''),
            defaultAction: '（' + (hidden ? '趁人不备，悄悄把' : '把') + item.name + '安装在' + (w.location || '此处') + '的「' + spot + '」）'
          });
        };
        const cancelBtn = node('button', 'btn-outline', '取消');
        cancelBtn.type = 'button';
        cancelBtn.onclick = () => { bagPickerState = null; renderWorld(true); };
        foot.append(confirmBtn, cancelBtn);
        box.append(foot);
      } else if (bagPickerState.mode === 'gift') {
        if (!castHere.length) return null;
        if (!castHere.includes(bagPickerState.recipient)) bagPickerState.recipient = castHere[0];
        const maxQty = Math.max(1, Number(item.quantity) || 1);
        const curQty = Math.max(1, Math.min(maxQty, Number(bagPickerState.qty) || 1));
        bagPickerState.qty = curQty;
        box.append(node('div', 'bag-picker-title', '选择在场接收人'));
        const chips = node('div', 'bag-picker-chips');
        for (const who of castHere) {
          const b = node('button', 'bag-picker-chip' + (bagPickerState.recipient === who ? ' is-active' : ''), who);
          b.type = 'button';
          b.onclick = () => {
            bagPickerState = { ...bagPickerState, recipient: who };
            renderWorld(true);
          };
          chips.append(b);
        }
        box.append(chips);
        const giftTarget = bagPickerState.recipient || castHere[0];
        const giftInsight = w?.social_insight_hints?.[giftTarget];
        if (giftInsight && giftInsight.label) {
          const toneCls = ['coy', 'caution', 'warn', 'warm', 'open'].includes(giftInsight.tone) ? (' is-' + giftInsight.tone) : '';
          const gBadge = node('div', 'social-insight-badge' + toneCls);
          gBadge.append(node('span', '', giftTarget + ' · 局势研判：' + giftInsight.label));
          box.append(gBadge);
        }
        if (Array.isArray(item.preferred_by) && item.preferred_by.includes(giftTarget)) {
          const prefBadge = node('div', 'social-insight-badge is-warm');
          prefBadge.append(node('span', '', '✦ 投其所好 · ' + giftTarget + '偏好此礼'));
          box.append(prefBadge);
        }
        if (maxQty > 1) {
          const qtyRow = node('div', 'bag-picker-qty');
          qtyRow.append(node('span', '', '赠予数量：'));
          const minusBtn = node('button', 'bag-picker-chip', '−');
          minusBtn.type = 'button';
          minusBtn.disabled = curQty <= 1;
          minusBtn.onclick = () => { bagPickerState = { ...bagPickerState, qty: Math.max(1, curQty - 1) }; renderWorld(true); };
          const plusBtn = node('button', 'bag-picker-chip', '+');
          plusBtn.type = 'button';
          plusBtn.disabled = curQty >= maxQty;
          plusBtn.onclick = () => { bagPickerState = { ...bagPickerState, qty: Math.min(maxQty, curQty + 1) }; renderWorld(true); };
          qtyRow.append(minusBtn, node('strong', '', curQty + ' / ' + maxQty), plusBtn);
          box.append(qtyRow);
        }
        const wearableGift = PEOPLE.includes(giftTarget) && isWearableBagItem(item);
        const defaultWear = wearableGift && Number(item.wardrobe?.boldness || 1) <= 1;
        const wearAfterNow = wearableGift
          ? (typeof bagPickerState.wearAfter === 'boolean' ? bagPickerState.wearAfter : defaultWear)
          : false;
        if (wearableGift) {
          const wearRow = node('label', 'bag-wear-toggle');
          const wearChk = document.createElement('input');
          wearChk.type = 'checkbox';
          wearChk.checked = wearAfterNow;
          wearChk.onchange = () => {
            bagPickerState = { ...bagPickerState, wearAfter: wearChk.checked };
            renderWorld(true);
          };
          wearRow.append(wearChk, node('span', '', '顺手请' + giftTarget + '当场试穿 / 替她戴上（若场所或防线不宜则自动妥善收进衣橱）'));
          box.append(wearRow);
        }
        const buildGiftPayload = () => {
          const who = bagPickerState.recipient || castHere[0];
          const qty = bagPickerState.qty || 1;
          const opObj = { code: 'transfer_item', item_id: item.id, recipient: who, quantity: qty };
          if (wearAfterNow && PEOPLE.includes(who)) opObj.wear_after = true;
          return {
            operation: opObj,
            label: (opObj.wear_after ? '👗 赠予并试穿「' : '🎁 赠予「') + item.name + (qty > 1 ? ('×' + qty) : '') + '」→ ' + who,
            defaultAction: opObj.wear_after
              ? buildWardrobeCarryPrompt(who, item.name, item.wardrobe?.slot, item.wardrobe?.boldness, true)
              : ('（把' + (qty > 1 ? (qty + '份') : '') + item.name + '递给' + who + '）')
          };
        };
        const foot = node('div', 'bag-picker-foot');
        const confirmBtn = node('button', 'btn-gold', '挂载赠予行动' + custBadge);
        confirmBtn.type = 'button';
        confirmBtn.disabled = ordinaryBlocked() || !afford(custCost);
        confirmBtn.onclick = () => attachOperationToComposer({ ...buildGiftPayload(), append: false });
        const addBtn = node('button', 'btn-outline', '+ 加入本轮组合');
        addBtn.type = 'button';
        addBtn.disabled = ordinaryBlocked() || !afford(custCost);
        addBtn.onclick = () => attachOperationToComposer({ ...buildGiftPayload(), append: true });
        const cancelBtn = node('button', 'btn-outline', '取消');
        cancelBtn.type = 'button';
        cancelBtn.onclick = () => { bagPickerState = null; renderWorld(true); };
        foot.append(confirmBtn, addBtn, cancelBtn);
        box.append(foot);
      } else if (bagPickerState.mode === 'combine') {
        if (!agyConfigCache && !agyConfigLoading) void loadAgyConfig();
        const baseIsDev = usageMode === 'deployable_device' || /^(?:deploy_device|device):/.test(String(item.fields?.['系统效果'] || ''));
        const partners = (heldItems || []).filter(other => {
          if (!other || other.id === item.id) return false;
          const oEff = String(other.fields?.['系统效果'] || '');
          if (/^host_(?:stamina|cap|endure|vital):/.test(oEff)) return false;
          const oDev = other.usage_mode === 'deployable_device' || /^(?:deploy_device|device):/.test(oEff);
          if (oDev) return false;
          return true;
        });
        // Sort complementary partners (e.g. buff/consumable liner paired with gift sachet) first
        const isComp = o => {
          const oEff = String(o.fields?.['系统效果'] || '');
          const selfHasEff = String(item.fields?.['系统效果'] || '').startsWith('buff:');
          return selfHasEff ? (o.giftable !== false && !oEff.startsWith('buff:')) : (oEff.startsWith('buff:') || o.usage_mode === 'consumable_target');
        };
        partners.sort((a, b) => Number(isComp(b)) - Number(isComp(a)));
        if (!partners.length) {
          box.append(node('div', 'bag-picker-title', '当前行囊中没有可与之融合的辅道具'));
        } else {
          if (!partners.some(p => p.id === bagPickerState.materialId)) {
            bagPickerState.materialId = partners[0].id;
            bagPickerState.customName = '';
            bagPickerState.fusionHint = '';
            bagPickerState.fusionError = '';
          }
          const picked = partners.find(p => p.id === bagPickerState.materialId) || partners[0];
          const curTarget = bagPickerState.fusionTarget === 'primary'
            ? 'primary'
            : (bagPickerState.fusionTarget === 'secondary'
              ? 'secondary'
              : (agyConfigCache?.fusion?.target === 'primary' ? 'primary' : 'secondary'));
          const targetLabel = curTarget === 'primary' ? '深度精炼' : '轻灵炼制';

          box.append(node('div', 'bag-picker-title', '选择要融入「' + item.name + '」的辅件（' + targetLabel + ' · 零体力）'));
          const chips = node('div', 'bag-picker-chips');
          for (const p of partners) {
            const label = (isComp(p) ? '✦ ' : '') + p.name + (p.quantity > 1 ? (' ×' + p.quantity) : '');
            const b = node('button', 'bag-picker-chip' + (p.id === picked.id ? ' is-active' : ''), label);
            b.type = 'button';
            b.disabled = fusionBusy || shopBusy;
            b.onclick = () => {
              bagPickerState = { ...bagPickerState, materialId: p.id, customName: '', fusionError: '' };
              renderWorld(true);
            };
            chips.append(b);
          }
          box.append(chips);

          const gradeRank = g => ({ T1: 1, T2: 2, T3: 3, T4: 4 }[String(g || '').toUpperCase()] || 1);
          const maxRank = Math.min(4, Math.max(gradeRank(item.grade), gradeRank(picked.grade)) + 1);
          const maxGradeLabel = 'T' + maxRank;
          const pEff = String(picked.fields?.['系统效果'] || '');
          const bEff = String(item.fields?.['系统效果'] || '');
          const effPreview = describeSystemEffect(pEff.startsWith('buff:') ? pEff : bEff);
          const preview = node('div', 'bag-fusion-preview');
          preview.append(node('div', '', '主件：「' + item.name + '」 + 辅件：「' + picked.name + '」（各消耗 1 份）'));

          const modelRow = node('div', 'bag-fusion-model-row');
          modelRow.append(node('span', '', '炼制工艺'));
          const modelPills = node('div', 'bag-fusion-model-pills');
          for (const opt of [
            { id: 'secondary', label: '轻灵炼制（快）' },
            { id: 'primary', label: '深度精炼' }
          ]) {
            const mb = node('button', 'bag-picker-chip' + (curTarget === opt.id ? ' is-active' : ''), opt.label);
            mb.type = 'button';
            mb.disabled = fusionBusy || shopBusy;
            mb.onclick = () => {
              bagPickerState = { ...bagPickerState, fusionTarget: opt.id, fusionError: '' };
              renderWorld(true);
            };
            modelPills.append(mb);
          }
          modelRow.append(modelPills);
          preview.append(modelRow);

          const pTags = node('div', 'item-tags');
          pTags.append(node('span', 'item-tag is-fused', baseIsDev ? '✦ 炼成隐蔽伪装' : '✦ 炼成全新效用'));
          pTags.append(node('span', 'item-tag', '品级上限 ' + maxGradeLabel));
          if (effPreview) pTags.append(node('span', 'item-tag is-effect', '原有效果：' + effPreview));
          pTags.append(node('span', 'item-tag', '失败不耗原料'));
          preview.append(pTags);
          box.append(preview);

          const hintInput = node('input', 'bag-picker-input');
          hintInput.type = 'text';
          hintInput.maxLength = 80;
          hintInput.disabled = fusionBusy || shopBusy;
          hintInput.placeholder = '构想方向（选填，留空则自然融合新效用）';
          hintInput.value = bagPickerState.fusionHint || '';
          hintInput.oninput = () => { bagPickerState.fusionHint = hintInput.value; };
          box.append(hintInput);

          const nameInput = node('input', 'bag-picker-input');
          nameInput.type = 'text';
          nameInput.maxLength = 20;
          nameInput.disabled = fusionBusy || shopBusy;
          nameInput.placeholder = '自定义成品名（选填，留空则自动起名）';
          nameInput.value = bagPickerState.customName || '';
          nameInput.oninput = () => { bagPickerState.customName = nameInput.value; };
          box.append(nameInput);

          if (fusionBusy) {
            const waitBox = node('div', 'bag-fusion-waiting');
            const waitLabel = fusionActiveTarget === 'primary' ? '深度精炼' : '轻灵炼制';
            waitBox.append(
              node('span', 'bag-fusion-spinner', ''),
              node('span', '', '正在' + waitLabel + '中…（零体力消耗，失败不损原料）')
            );
            box.append(waitBox);
          } else if (bagPickerState.fusionError) {
            box.append(node('div', 'bag-fusion-error', '⚠️ ' + bagPickerState.fusionError));
          }

          const foot = node('div', 'bag-picker-foot');
          const confirmBtn = node('button', 'btn-gold', fusionBusy ? '正在炼制中…' : ('开始炼制 · ' + targetLabel));
          confirmBtn.type = 'button';
          confirmBtn.disabled = shopBusy || fusionBusy || !canTransactDeterministic();
          confirmBtn.onclick = () => combineItems({
            base_item_id: item.id,
            material_item_id: picked.id,
            custom_name: String(nameInput.value || bagPickerState.customName || '').trim(),
            fusion_hint: String(hintInput.value || bagPickerState.fusionHint || '').trim(),
            fusion_model_target: curTarget
          });
          const cancelBtn = node('button', 'btn-outline', '取消');
          cancelBtn.type = 'button';
          cancelBtn.disabled = fusionBusy;
          cancelBtn.onclick = () => { bagPickerState = null; renderWorld(true); };
          foot.append(confirmBtn, cancelBtn);
          box.append(foot);
        }
      } else if (bagPickerState.mode === 'rename') {
        box.append(node('div', 'bag-picker-title', '重命名道具（整理旧档长名称 · 零体力）'));
        const nameInput = node('input', 'bag-picker-input');
        nameInput.type = 'text';
        nameInput.maxLength = 20;
        nameInput.placeholder = '输入 1～20 字简洁实物名';
        nameInput.value = bagPickerState.newName !== undefined ? bagPickerState.newName : String(item.name || '').slice(0, 20);
        nameInput.oninput = () => { bagPickerState.newName = nameInput.value; };
        box.append(nameInput);
        const foot = node('div', 'bag-picker-foot');
        const saveBtn = node('button', 'btn-gold', shopBusy ? '保存中…' : '保存新名 · 零体力');
        saveBtn.type = 'button';
        saveBtn.disabled = shopBusy || !canTransactDeterministic();
        saveBtn.onclick = () => {
          const val = String(nameInput.value || '').trim();
          if (!val) { toast('请输入新道具名称'); return; }
          renameItem({ item_id: item.id, new_name: val });
        };
        const cancelBtn = node('button', 'btn-outline', '取消');
        cancelBtn.type = 'button';
        cancelBtn.onclick = () => { bagPickerState = null; renderWorld(true); };
        foot.append(saveBtn, cancelBtn);
        box.append(foot);
      } else if (bagPickerState.mode === 'discard') {
        const effStr = String(item.fields?.['系统效果'] || item.system_effect || '').trim();
        const isHostLaw = /^(?:host_cap:|host_endure:|host_vital:)/.test(effStr);
        const totalQty = Math.max(1, Number(item.quantity) || 1);
        const curQty = Math.max(1, Math.min(totalQty, Number(bagPickerState.qty) || 1));
        bagPickerState.qty = curQty;
        box.append(node(
          'div',
          'bag-picker-title',
          isHostLaw
            ? '确认清理此宿主法则器物？（移出后将失去该法则加成并重算体力上限 · 零体力）'
            : '确认清理/丢弃此随身道具？（归档移出仓库 · 零体力 · 不可撤销）'
        ));
        if (totalQty > 1) {
          const qtyRow = node('div', 'bag-picker-qty');
          qtyRow.append(node('span', '', '清理数量：'));
          const minusBtn = node('button', 'bag-picker-chip', '−');
          minusBtn.type = 'button';
          minusBtn.disabled = curQty <= 1;
          minusBtn.onclick = () => { bagPickerState = { ...bagPickerState, qty: Math.max(1, curQty - 1) }; renderWorld(true); };
          const plusBtn = node('button', 'bag-picker-chip', '+');
          plusBtn.type = 'button';
          plusBtn.disabled = curQty >= totalQty;
          plusBtn.onclick = () => { bagPickerState = { ...bagPickerState, qty: Math.min(totalQty, curQty + 1) }; renderWorld(true); };
          const allBtn = node('button', 'bag-picker-chip' + (curQty === totalQty ? ' is-active' : ''), '全部(' + totalQty + ')');
          allBtn.type = 'button';
          allBtn.onclick = () => { bagPickerState = { ...bagPickerState, qty: totalQty }; renderWorld(true); };
          qtyRow.append(minusBtn, node('strong', '', curQty + ' / ' + totalQty), plusBtn, allBtn);
          box.append(qtyRow);
        }
        const foot = node('div', 'bag-picker-foot');
        const okBtn = node('button', 'btn-danger-soft', shopBusy ? '清理中…' : ('确认清理' + (totalQty > 1 ? (' ×' + curQty) : '') + ' · 零体力'));
        okBtn.type = 'button';
        okBtn.disabled = shopBusy || !canTransactDeterministic();
        okBtn.onclick = () => discardItem({ item_id: item.id, quantity: curQty });
        const cancelBtn = node('button', 'btn-outline', '取消');
        cancelBtn.type = 'button';
        cancelBtn.onclick = () => { bagPickerState = null; renderWorld(true); };
        foot.append(okBtn, cancelBtn);
        box.append(foot);
      }
      return box;
    };

    const renderItemCard = item => {
      const pg = w.progression;
      const justAcquired = !!(justAcquiredItemId && item.id === justAcquiredItemId);
      const isExpanded = (item.id && bagExpandedIds.has(item.id)) || bagPickerState?.itemId === item.id || justAcquired;
      const card = node('article', 'item-card' + (isExpanded ? '' : ' is-collapsed') + (justAcquired ? ' is-just-acquired' : ''));
      if (item.id) card.dataset.itemId = item.id;
      const top = node('div', 'item-card-top');
      const toggleBtn = node('button', 'item-card-toggle', isExpanded ? '收起 ▴' : '详情 ▾');
      toggleBtn.type = 'button';
      toggleBtn.setAttribute('aria-expanded', String(isExpanded));
      toggleBtn.onclick = () => {
        haptic(6);
        const nowCollapsed = card.classList.toggle('is-collapsed');
        toggleBtn.textContent = nowCollapsed ? '详情 ▾' : '收起 ▴';
        toggleBtn.setAttribute('aria-expanded', String(!nowCollapsed));
        if (item.id) {
          if (nowCollapsed) bagExpandedIds.delete(item.id);
          else bagExpandedIds.add(item.id);
        }
      };
      top.append(node('span', 'item-card-name', item.name), node('span', 'item-qty-pill', '× ' + item.quantity), toggleBtn);
      card.append(top);

      const tags = node('div', 'item-tags');
      const status = item.fields?.['当前状态'] || '持有';
      const eff = item.fields?.['系统效果'] || '';
      const staminaMatch = /^host_stamina:([1-9]\d*)$/.exec(eff);
      const canGift = item.giftable !== false && item.fields?.['可赠予'] !== '否';
      const usageMode = item.usage_mode || item.fields?.['使用模式']
        || (staminaMatch ? 'consumable_host' : (/^(?:deploy_device|device):(camera_pro|camera|audio|aroma)$/.test(eff) ? 'deployable_device' : (canGift ? 'gift' : 'reusable_tool')));

      const addTag = (cls, text, minor) => tags.append(node('span', 'item-tag' + (cls ? ' ' + cls : '') + (minor ? ' is-minor' : ''), text));
      // 「仓库中 / 持有」是随身页的默认状态，不再占一格标签；其他状态（如已交付）才显示
      if (!['仓库中', '持有'].includes(status)) addTag('', status, true);
      if (USAGE_MODE_LABELS[usageMode]) {
        addTag(usageMode === 'deployable_device' ? 'is-device' : '', USAGE_MODE_LABELS[usageMode], false);
      } else if (item.fields?.['类型']) {
        addTag('', item.fields['类型'], true);
      }
      if (Array.isArray(item.fused_from) && item.fused_from.length) {
        addTag('is-fused', '✦ 融合改装', false);
      } else if (String(item.fields?.['备注'] || '').startsWith('委托奖励')) {
        addTag('', '委托奖励', true);
      }
      const prefText = Array.isArray(item.preferred_by) && item.preferred_by.length
        ? item.preferred_by.join(' / ')
        : String(item.fields?.['偏好对象'] || '').trim();
      if (prefText) {
        addTag('is-effect', '💝 偏好：' + prefText, true);
      }
      if (item.remaining_turns !== null && item.remaining_turns !== undefined) {
        addTag('is-timer', '剩余 ' + item.remaining_turns + ' 行动', false);
      } else if (item.fields?.['剩余时效'] && !['无', ''].includes(item.fields['剩余时效'])) {
        addTag('is-timer', '剩余 ' + item.fields['剩余时效'], false);
      }
      if (item.fields?.['使用对象'] && !['', '无', '未使用'].includes(item.fields['使用对象'])) {
        addTag('', '对象：' + item.fields['使用对象'], true);
      }
      const effLabel = describeSystemEffect(eff, usageMode);
      if (effLabel) {
        addTag('is-effect', effLabel, false);
      }
      if (item.wardrobe && item.wardrobe.slot) {
        const wSlBag = WARDROBE_SLOT_LABELS[item.wardrobe.slot] || item.wardrobe.slot;
        const wBdBag = WARDROBE_BOLDNESS_LABELS[item.wardrobe.boldness || 2] || '贴身';
        addTag('is-effect', '👗 ' + wSlBag + ' · ' + wBdBag, false);
      }
      if (tags.children.length) card.append(tags);

      if (item.fields?.['描述']) {
        const cleanDesc = String(item.fields['描述']).replace(/。{2,}/g, '。');
        card.append(node('p', 'item-desc', cleanDesc));
      }
      card.dataset.searchText = [
        item.name, item.id, item.fields?.['描述'], eff, effLabel, prefText, USAGE_MODE_LABELS[usageMode]
      ].filter(Boolean).join(' ').toLowerCase();

      const owned = status === '仓库中' && ['', '无', '未使用', '徐志北'].includes(item.fields?.['使用对象'] || '');
      if (owned) {
        const acts = node('div', 'item-card-actions');
        if (staminaMatch) {
          const singleRec = Number(staminaMatch[1]) || 10;
          const staMaxNow = Math.max(100, Number(pg?.stamina_max || 100));
          const room = pg ? Math.min(pg.item_budget || 0, Math.max(0, staMaxNow - (pg.stamina || 0))) : 0;
          const maxUseRec = Math.min(Number(item.quantity) || 1, 5, Math.max(1, Math.ceil(room / singleRec)));
          const useBtn = node('button', 'btn-jade', recoveryPreview(singleRec,pg));
          useBtn.type = 'button';
          useBtn.disabled = blocked() || !pg || pg.item_budget <= 0 || pg.stamina >= staMaxNow;
          useBtn.onclick = async () => {
            if (useBtn.disabled) return;
            haptic(14);
            $('worldDialog').close();
            await enqueue('使用恢复道具 ' + item.id, { code: 'use_recovery_item', item_id: item.id });
          };
          acts.append(useBtn);
          if (Number(item.quantity) > 1 && maxUseRec >= 2 && room > singleRec) {
            const multiBtn = node('button', 'btn-outline', '连用 ×' + maxUseRec + ' · ' + recoveryPreview(singleRec,pg,maxUseRec));
            multiBtn.type = 'button';
            multiBtn.disabled = useBtn.disabled;
            multiBtn.onclick = async () => {
              if (multiBtn.disabled) return;
              haptic(14);
              $('worldDialog').close();
              await enqueue('使用恢复道具 ' + item.id + ' ×' + maxUseRec, { code: 'use_recovery_item', item_id: item.id, quantity: maxUseRec });
            };
            multiBtn.classList.add('is-secondary');
            acts.append(multiBtn);
          }
        }
        const isHostLawBag = /^host_(?:cap|endure|vital):/.test(eff);
        if ((usageMode === 'consumable_target' || usageMode === 'reusable_tool') && !isHostLawBag) {
          const isOpen = bagPickerState?.itemId === item.id && bagPickerState?.mode === 'use';
          const btn = node('button', isOpen ? 'btn-gold' : 'btn-outline', usageMode === 'consumable_target' ? '使用 / 作用目标' : '在行动中使用');
          btn.type = 'button';
          btn.disabled = ordinaryBlocked() || !afford(custCost);
          btn.onclick = () => {
            haptic(8);
            bagPickerState = isOpen ? null : { mode: 'use', itemId: item.id, target: castHere[0] || '室内氛围', qty: 1 };
            renderWorld(true);
          };
          acts.append(btn);
        }
        if (usageMode === 'deployable_device') {
          const isOpen = bagPickerState?.itemId === item.id && bagPickerState?.mode === 'deploy';
          const btn = node('button', isOpen ? 'btn-gold' : 'btn-outline', '安装到当前地点');
          btn.type = 'button';
          btn.disabled = ordinaryBlocked() || !afford(custCost);
          btn.onclick = () => {
            haptic(8);
            bagPickerState = isOpen ? null : { mode: 'deploy', itemId: item.id, spot: DEPLOY_SPOT_PRESETS[0], hidden: true };
            renderWorld(true);
          };
          acts.append(btn);
        }
        if (castHere.length && canGift && usageMode !== 'deployable_device') {
          const isOpen = bagPickerState?.itemId === item.id && bagPickerState?.mode === 'gift';
          const giftBtn = node('button', isOpen ? 'btn-gold' : 'btn-outline', '赠予在场人物');
          giftBtn.type = 'button';
          giftBtn.disabled = ordinaryBlocked() || !afford(custCost);
          giftBtn.onclick = () => {
            haptic(8);
            bagPickerState = isOpen ? null : { mode: 'gift', itemId: item.id, recipient: castHere[0], qty: 1 };
            renderWorld(true);
          };
          if (acts.children.length) giftBtn.classList.add('is-secondary');
          acts.append(giftBtn);
        }
        if (!staminaMatch && !isHostLawBag && (heldItems || []).some(o => o && o.id !== item.id && !/^host_(?:stamina|cap|endure|vital):/.test(String(o.fields?.['系统效果'] || '')) && o.usage_mode !== 'deployable_device')) {
          const isOpen = bagPickerState?.itemId === item.id && bagPickerState?.mode === 'combine';
          const fuseBtn = node('button', isOpen ? 'btn-gold' : 'btn-outline', '⚗️ 融合');
          fuseBtn.type = 'button';
          fuseBtn.disabled = shopBusy || !canTransactDeterministic();
          fuseBtn.onclick = () => {
            haptic(8);
            bagPickerState = isOpen ? null : { mode: 'combine', itemId: item.id, materialId: '', customName: '' };
            renderWorld(true);
          };
          fuseBtn.classList.add('is-secondary');
          acts.append(fuseBtn);
        }
        const isRenOpen = bagPickerState?.itemId === item.id && bagPickerState?.mode === 'rename';
        const renBtn = node('button', isRenOpen ? 'btn-gold' : 'btn-outline', '✏️ 改名');
        renBtn.type = 'button';
        renBtn.disabled = shopBusy || !canTransactDeterministic();
        renBtn.onclick = () => {
          haptic(6);
          bagPickerState = isRenOpen ? null : { mode: 'rename', itemId: item.id, newName: String(item.name || '').slice(0, 20) };
          renderWorld(true);
        };
        renBtn.classList.add('is-secondary');
        acts.append(renBtn);

        const isDiscOpen = bagPickerState?.itemId === item.id && bagPickerState?.mode === 'discard';
        const discBtn = node('button', isDiscOpen ? 'btn-danger-soft' : 'btn-outline', '🗑️ 清理');
        discBtn.type = 'button';
        discBtn.disabled = shopBusy || !canTransactDeterministic();
        discBtn.onclick = () => {
          haptic(6);
          bagPickerState = isDiscOpen ? null : { mode: 'discard', itemId: item.id, qty: 1 };
          renderWorld(true);
        };
        discBtn.classList.add('is-secondary');
        acts.append(discBtn);

        if (acts.children.length) card.append(acts);
        const pickerEl = renderInlinePicker(item, usageMode);
        if (pickerEl) card.append(pickerEl);
      }
      return card;
    };

    const renderDeployedCard = dev => {
      const card = node('article', 'item-card deployed-device-card');
      const top = node('div', 'item-card-top');
      top.append(
        node('span', 'item-card-name', dev.name),
        node('span', 'item-tag is-device', (dev.location || '未知地点') + ' · ' + (dev.spot || '隐蔽点位'))
      );
      card.append(top);

      const devEff = String(dev.system_effect || '').trim();
      const isAroma = devEff === 'deploy_device:aroma';
      const isAudio = devEff === 'deploy_device:audio';
      const isCamPro = devEff === 'deploy_device:camera_pro';
      const tags = node('div', 'item-tags');
      tags.append(node('span', 'item-tag', dev.hidden !== false ? '隐蔽部署' : '明面摆放'));
      if (dev.installed_clock) tags.append(node('span', 'item-tag', '部署于 ' + dev.installed_clock));
      const effLabel = describeSystemEffect(devEff);
      if (effLabel) tags.append(node('span', 'item-tag is-effect', effLabel));
      if (isAroma) tags.append(node('span', 'item-tag', '同室自动生效'));
      card.append(tags);

      if (dev.desc) card.append(node('p', 'item-desc', dev.desc));

      const acts = node('div', 'item-card-actions');
      const btnText = isAroma ? '🕯️ 查验扩香状态'
        : (isAudio ? '🎧 远程回听拾音'
          : (isCamPro ? '🛡️ 加密终端回看' : '📱 远程查看画面'));
      const attachLabel = (isAroma ? '🕯️ 查验「' : (isAudio ? '🎧 远程回听「' : '📱 远程查看「'))
        + dev.name + '」（' + (dev.location || '') + '）';
      const defaultAct = isAroma
        ? ('（掏出手机确认留在「' + (dev.location || '') + ' · ' + (dev.spot || '隐蔽点位') + '」的' + dev.name + '雾化运行状态与香氛余量）')
        : (isAudio
          ? ('（戴上耳机打开加密音频端，远程回听留在「' + (dev.location || '') + ' · ' + (dev.spot || '隐蔽点位') + '」的' + dev.name + '实时拾音）')
          : ('（拿出手机打开加密监控端，远程查看留在「' + (dev.location || '') + ' · ' + (dev.spot || '隐蔽点位') + '」的' + dev.name + '实时画面）'));
      const inspectBtn = node('button', 'btn-gold', btnText);
      inspectBtn.type = 'button';
      inspectBtn.disabled = ordinaryBlocked() || !afford(custCost);
      inspectBtn.onclick = () => {
        haptic(10);
        attachOperationToComposer({
          operation: { code: 'inspect_deployed', item_id: dev.id },
          label: attachLabel,
          defaultAction: defaultAct
        });
      };
      acts.append(inspectBtn);

      const sameLoc = dev.location === w.location;
      const retBtn = node('button', 'btn-outline', '拆除回收');
      retBtn.type = 'button';
      retBtn.disabled = !sameLoc || ordinaryBlocked() || !afford(custCost);
      if (!sameLoc) retBtn.title = '需先前往 ' + dev.location + ' 才可回收';
      retBtn.onclick = () => {
        haptic(10);
        attachOperationToComposer({
          operation: { code: 'retrieve_item', item_id: dev.id },
          label: '🔧 回收「' + dev.name + '」',
          defaultAction: '（趁无人注意，从「' + (dev.spot || '隐蔽点位') + '」取回' + dev.name + '收进随身口袋）'
        });
      };
      acts.append(retBtn);
      if (!sameLoc) {
        acts.append(node('span', 'shop-reason-hint', '回收需先前往 ' + dev.location));
      }
      card.append(acts);
      return card;
    };

    const ksMeta = w.keepsake_meta || {};
    const ksKinds = ksMeta.kinds || { panties: '贴身内裤', stockings: '丝袜长袜', bra: '贴身内衣', nightwear: '睡裙家居', accessory: '私密贴物' };
    const ksMethods = ksMeta.methods || { stolen: '暗中偷藏', taken_intimate: '亲密留存', gifted: '亲手交出' };
    const ksConds = ksMeta.conditions || { fresh_warm: '尚带体温余香', stained_damp: '沾有微潮水痕', faded: '余香渐淡' };

    const classifyHeldItem = item => {
      const eff = String(item?.fields?.['系统效果'] || item?.system_effect || '').trim();
      const mode = item?.usage_mode || item?.fields?.['使用模式'] || '';
      if (/^host_stamina:/.test(eff) || mode === 'consumable_host') return 'supply';
      if (/^(?:deploy_device|device):/.test(eff) || mode === 'deployable_device') return 'device';
      if (/^(?:host_cap:|host_endure:|host_vital:)/.test(eff) || mode === 'reusable_tool') return 'relic';
      if (mode === 'consumable_target') return 'consumable';
      return 'gift';
    };

    const renderKeepsakeCard = ks => {
      const isSealed = Boolean(ks.sealed);
      const card = node('article', 'item-card keepsake-card' + (isSealed ? ' is-sealed' : ''));
      const top = node('div', 'item-card-top');
      const dispName = String(ks.name || '').startsWith(String(ks.owner || ''))
        ? ks.name
        : (ks.owner + ' · ' + ks.name);
      top.append(
        node('span', 'item-card-name', dispName),
        node('span', 'keepsake-owner-pill', ksKinds[ks.kind] || '贴身珍藏')
      );
      card.append(top);

      const tags = node('div', 'item-tags');
      if (isSealed) tags.append(node('span', 'item-tag', '📦 密盒封存'));
      tags.append(
        node('span', 'item-tag', ksMethods[ks.method] || '私密留存'),
        node('span', 'item-tag is-effect', ksConds[ks.condition] || '尚带余香'),
        node('span', 'item-tag' + (ks.owner_aware ? ' is-timer' : ''), ks.owner_aware ? '失主已知晓' : '失主未察觉')
      );
      if (ks.clock) tags.append(node('span', 'item-tag', ks.clock));
      card.append(tags);

      if (ks.desc) card.append(node('p', 'item-desc', ks.desc));

      const ownerHere = castHere.includes(ks.owner);
      const ownerLoc = w.presence?.[ks.owner]?.location || '';
      const homeOk = (['沈知韫', '徐念薇'].includes(ks.owner) && w.location === '徐家主宅')
        || (ks.owner === '苏婉青' && w.location === '市中心顶层公寓');
      const canReturn = ownerHere || w.location === ks.location || w.location === ownerLoc || homeOk;
      const canPay = !ordinaryBlocked() && afford(custCost);

      if (!isSealed) {
        const acts = node('div', 'item-card-actions keepsake-actions');

        const sniffBtn = node('button', 'btn-outline', '🫧 私下嗅闻/把玩');
        sniffBtn.type = 'button';
        sniffBtn.disabled = !canPay;
        sniffBtn.onclick = () => {
          haptic(10);
          attachOperationToComposer({
            operation: { code: 'keepsake_action', keepsake_id: ks.id, action_type: 'sniff_play' },
            label: '🫧 嗅闻把玩「' + dispName + '」',
            defaultAction: '（取出暗中收存的「' + dispName + '」，指腹摩挲着轻薄布料凑近轻嗅）'
          });
        };
        acts.append(sniffBtn);

        const confBtn = node('button', ownerHere ? 'btn-gold' : 'btn-outline', '👀 当面出示试探');
        confBtn.type = 'button';
        confBtn.disabled = !canPay || !ownerHere;
        if (!ownerHere) confBtn.title = '需与 ' + ks.owner + ' 身处同一场景';
        confBtn.onclick = () => {
          haptic(10);
          attachOperationToComposer({
            operation: { code: 'keepsake_action', keepsake_id: ks.id, action_type: 'confront' },
            label: '👀 当面出示「' + dispName + '」',
            defaultAction: '（指尖勾出暗中藏着的那件「' + ks.name + '」，在' + ks.owner + '眼前慢慢摊开）'
          });
        };
        acts.append(confBtn);

        const useIntBtn = node('button', 'btn-outline', '🎭 亲密穿戴复用');
        useIntBtn.type = 'button';
        useIntBtn.disabled = !canPay || !ownerHere;
        if (!ownerHere) useIntBtn.title = '需与 ' + ks.owner + ' 身处同一场景';
        useIntBtn.onclick = () => {
          haptic(10);
          attachOperationToComposer({
            operation: { code: 'keepsake_action', keepsake_id: ks.id, action_type: 'use_intimate' },
            label: '🎭 亲密复用「' + dispName + '」',
            defaultAction: '（拿出收存的「' + ks.name + '」，贴着' + ks.owner + '低声让她重新换上或在亲密间复用）'
          });
        };
        acts.append(useIntBtn);

        const retKsBtn = node('button', 'btn-outline', '🤫 悄悄放回原处');
        retKsBtn.type = 'button';
        retKsBtn.disabled = !canPay || !canReturn;
        if (!canReturn) retKsBtn.title = '需回到 ' + ks.owner + ' 居所或原藏匿地点';
        retKsBtn.onclick = () => {
          haptic(10);
          attachOperationToComposer({
            operation: { code: 'keepsake_action', keepsake_id: ks.id, action_type: 'return_secret' },
            label: '🤫 悄悄放回「' + dispName + '」',
            defaultAction: '（趁无人留意，把这件「' + ks.name + '」悄悄放回' + ks.owner + '的衣橱或原处）'
          });
        };
        acts.append(retKsBtn);

        card.append(acts);
      }

      // 零体力整理栏：密盒封存/取出 + 毁迹丢弃（带二次确认）
      const mgmt = node('div', 'keepsake-mgmt-row');
      mgmt.append(node('span', 'keepsake-mgmt-hint', '0 体力整理'));

      const sealBtn = node('button', 'btn-outline', isSealed ? '📤 取出到珍藏' : '📦 密盒封存');
      sealBtn.type = 'button';
      sealBtn.disabled = shopBusy || !canTransactDeterministic();
      sealBtn.onclick = () => manageKeepsake({ keepsake_id: ks.id, action: isSealed ? 'unseal' : 'seal' });
      mgmt.append(sealBtn);

      if (keepsakeConfirmDiscardId === ks.id) {
        const confirmDel = node('button', 'btn-danger-soft', shopBusy ? '处理中…' : '确认销毁 · 0体力');
        confirmDel.type = 'button';
        confirmDel.disabled = shopBusy || !canTransactDeterministic();
        confirmDel.onclick = () => manageKeepsake({ keepsake_id: ks.id, action: 'discard' });
        const cancelDel = node('button', 'btn-outline', '取消');
        cancelDel.type = 'button';
        cancelDel.onclick = () => { keepsakeConfirmDiscardId = ''; renderWorld(true); };
        mgmt.append(confirmDel, cancelDel);
      } else {
        const delBtn = node('button', 'btn-outline', '🗑️ 毁迹丢弃');
        delBtn.type = 'button';
        delBtn.disabled = shopBusy || !canTransactDeterministic();
        delBtn.onclick = () => {
          haptic(8);
          keepsakeConfirmDiscardId = ks.id;
          renderWorld(true);
        };
        mgmt.append(delBtn);
      }
      card.append(mgmt);
      return card;
    };

    if (subKey === 'held') {
      const batchItems = Array.isArray(pendingItemAttachment?.items) ? pendingItemAttachment.items : [];
      if (batchItems.length) {
        const tray = node('section', 'bag-batch-tray');
        const head = node('div', 'bag-batch-tray-head');
        head.append(node('strong', '', '本轮已挂载组合（' + batchItems.length + '/4）'));
        const clearBtn = node('button', 'btn-text', '清空');
        clearBtn.type = 'button';
        clearBtn.onclick = () => {
          pendingItemAttachment = null;
          renderSheetAttachBar();
          renderWorld(true);
          controls();
        };
        head.append(clearBtn);
        tray.append(head);

        const pills = node('div', 'bag-batch-tray-pills');
        batchItems.forEach((ent, idx) => {
          const chip = node('span', 'sheet-attach-pill');
          chip.append(node('span', '', ent.label || '已挂载道具'));
          const rm = node('button', 'sheet-attach-clear', '×');
          rm.type = 'button';
          rm.setAttribute('aria-label', '移除此项');
          rm.onclick = () => removeAttachedItemAt(idx);
          chip.append(rm);
          pills.append(chip);
        });
        tray.append(pills);

        const goBtn = node('button', 'btn-gold', '去写行动并发送（' + batchItems.length + ' 项）');
        goBtn.type = 'button';
        goBtn.onclick = () => {
          haptic(10);
          const defAct = pendingItemAttachment?.defaultAction || '';
          const curDraft = ($('input')?.value || '').trim();
          if (defAct) {
            if (!curDraft) {
              syncDraftInputs(defAct);
              save();
            } else if (curDraft !== defAct.trim()) {
              if (typeof window === 'undefined' || typeof window.confirm !== 'function' || window.confirm('输入框已有未发送草稿，是否替换为已挂载道具的推荐行动文案？\n点「取消」保留原草稿并仅保留道具挂载。')) {
                syncDraftInputs(defAct);
                save();
              }
            }
          }
          renderSheetAttachBar();
          if ($('worldDialog')?.open) $('worldDialog').close();
          openComposerSheet({ focus: true });
        };
        tray.append(goBtn);
        pane.append(tray);
      }
      if (heldItems.length) {
        const catCounts = { all: heldItems.length, relic: 0, consumable: 0, gift: 0, device: 0, supply: 0 };
        for (const it of heldItems) {
          const ck = classifyHeldItem(it);
          catCounts[ck] = (catCounts[ck] || 0) + 1;
        }
        if (activeBagHeldCat !== 'all' && !catCounts[activeBagHeldCat]) {
          activeBagHeldCat = 'all';
        }
        const catDefs = [
          ['all', '全部'],
          ['relic', '法则·器物'],
          ['consumable', '消耗·暗料'],
          ['gift', '礼赠'],
          ['device', '装置'],
          ['supply', '补给']
        ];
        const filterBar = node('div', 'bag-filter-bar');
        for (const [ck, clabel] of catDefs) {
          const cnt = catCounts[ck] || 0;
          if (ck !== 'all' && cnt <= 0) continue;
          const fb = node('button', 'bag-filter-pill' + (activeBagHeldCat === ck ? ' is-active' : ''));
          fb.type = 'button';
          fb.append(node('span', '', clabel), node('em', '', String(cnt)));
          fb.onclick = () => {
            haptic(6);
            activeBagHeldCat = ck;
            renderWorld(true);
          };
          filterBar.append(fb);
        }
        pane.append(filterBar);

        const visibleByCat = activeBagHeldCat === 'all'
          ? heldItems
          : heldItems.filter(it => classifyHeldItem(it) === activeBagHeldCat);

        const grid = node('section', 'item-grid');
        const emptySearchEl = node('div', 'bag-search-empty', '未找到匹配的随身道具，换个关键词或切换分类试试');
        emptySearchEl.hidden = true;

        const applyHeldSearchDom = qRaw => {
          const q = String(qRaw || '').trim().toLowerCase();
          let shown = 0;
          for (const el of grid.children) {
            const hay = String(el.dataset.searchText || '');
            const hit = !q || hay.includes(q);
            el.hidden = !hit;
            if (hit) shown += 1;
          }
          emptySearchEl.hidden = shown > 0;
        };

        if (heldItems.length >= 4 || bagHeldSearch) {
          const sWrap = node('div', 'bag-search-wrap');
          const sInput = node('input', 'bag-search-input');
          sInput.type = 'search';
          sInput.placeholder = '按名称、效果或偏好角色筛选…';
          sInput.value = bagHeldSearch;
          const sClear = node('button', 'bag-search-clear', '×');
          sClear.type = 'button';
          sClear.setAttribute('aria-label', '清空筛选');
          sClear.hidden = !bagHeldSearch;
          sInput.oninput = () => {
            bagHeldSearch = sInput.value;
            sClear.hidden = !bagHeldSearch;
            applyHeldSearchDom(bagHeldSearch);
          };
          sClear.onclick = () => {
            bagHeldSearch = '';
            sInput.value = '';
            sClear.hidden = true;
            applyHeldSearchDom('');
            sInput.focus();
          };
          sWrap.append(sInput, sClear);
          pane.append(sWrap);
        }

        for (const item of visibleByCat) grid.append(renderItemCard(item));
        applyHeldSearchDom(bagHeldSearch);
        pane.append(grid, emptySearchEl);
      } else {
        const emptyHeld = node('section', 'empty-card');
        emptyHeld.append(icon('bag'), node('p', '', '当前没有随身道具，可在系统商城兑换或完成委托获取'));
        pane.append(emptyHeld);
      }
      const shopCta = node('button', 'bag-shop-cta');
      shopCta.type = 'button';
      const ctaLeft = node('span', 'bag-shop-cta-left');
      ctaLeft.append(icon('shop', 'chip-svg'), node('span', '', '前往系统商城兑换 / 定制进货 →'));
      shopCta.append(ctaLeft, node('small', '', '现有 ' + hostPoints + ' 积分 · 0 体力'));
      shopCta.onclick = () => openHub('shop');
      pane.append(shopCta);
    } else if (subKey === 'keepsakes') {
      if (keepsakes.length) {
        const ownerCounts = { all: keepsakes.length };
        for (const ks of keepsakes) {
          const own = String(ks.owner || '');
          if (own) ownerCounts[own] = (ownerCounts[own] || 0) + 1;
        }
        const ownersPresent = PEOPLE.filter(n => ownerCounts[n] > 0);
        if (activeKeepsakeOwner !== 'all' && !ownerCounts[activeKeepsakeOwner]) {
          activeKeepsakeOwner = 'all';
        }
        if (ownersPresent.length >= 2) {
          const oBar = node('div', 'bag-filter-bar');
          for (const [ok, olabel] of [['all', '全部'], ...ownersPresent.map(n => [n, n])]) {
            const ob = node('button', 'bag-filter-pill' + (activeKeepsakeOwner === ok ? ' is-active' : ''));
            ob.type = 'button';
            ob.append(node('span', '', olabel), node('em', '', String(ownerCounts[ok] || 0)));
            ob.onclick = () => {
              haptic(6);
              activeKeepsakeOwner = ok;
              keepsakeConfirmDiscardId = '';
              renderWorld(true);
            };
            oBar.append(ob);
          }
          pane.append(oBar);
        }

        const filteredKs = activeKeepsakeOwner === 'all'
          ? keepsakes
          : keepsakes.filter(k => k.owner === activeKeepsakeOwner);
        const activeKs = filteredKs.filter(k => !k.sealed);
        const sealedKs = filteredKs.filter(k => Boolean(k.sealed));

        if (activeKs.length) {
          const kGrid = node('section', 'item-grid');
          for (const ks of activeKs) kGrid.append(renderKeepsakeCard(ks));
          pane.append(kGrid);
        } else {
          const emptyActKs = node('section', 'empty-card');
          emptyActKs.append(icon('bag'), node('p', '', '当前展示区暂无珍藏，已封存物件收在下方密盒中'));
          pane.append(emptyActKs);
        }

        if (sealedKs.length) {
          const vault = node('details', 'settlement-details keepsake-sealed-vault');
          vault.append(node('summary', '', '📦 密盒封存区（' + sealedKs.length + ' 件 · 不占舞台快捷栏与上下文） ▾'));
          const sGrid = node('section', 'item-grid');
          for (const ks of sealedKs) sGrid.append(renderKeepsakeCard(ks));
          vault.append(sGrid);
          pane.append(vault);
        }
      } else {
        const emptyKs = node('section', 'empty-card');
        emptyKs.append(icon('bag'), node('p', '', '尚未收录私密珍藏，在剧情中暗中留存或由对方交出的贴身物件会收录于此'));
        pane.append(emptyKs);
      }
    } else if (subKey === 'deployed') {
      if (deployedItems.length) {
        const dGrid = node('section', 'item-grid');
        for (const dev of deployedItems) dGrid.append(renderDeployedCard(dev));
        pane.append(dGrid);
      } else {
        const emptyDep = node('section', 'empty-card');
        emptyDep.append(icon('bag'), node('p', '', '尚未在任何场所部署隐秘装置'));
        pane.append(emptyDep);
      }
    } else if (subKey === 'gifted') {
      if (giftedItems.length) {
        const gGrid = node('section', 'item-grid');
        for (const item of giftedItems) gGrid.append(renderItemCard(item));
        pane.append(gGrid);
      } else {
        const emptyGift = node('section', 'empty-card');
        emptyGift.append(icon('gift'), node('p', '', '尚未赠予过纪念物品'));
        pane.append(emptyGift);
      }
    }

    return pane;
  }

  function renderShopTab(w, panels) {
    const pane = node('div', 'hub-pane');
    if (!shopCatalog && !shopLoading && !shopError) {
      void loadShop(false, { silentStart: true });
    }
    const hostPoints = panels['系统宿主']?.stats?.['积分']?.num ?? 0;
    const hostBiz = shopCatalog?.host_biz ?? (panels['系统宿主']?.stats?.['商业嗅觉']?.num ?? 0);
    const maxDep = shopCatalog?.max_depravity ?? Math.max(0, ...PEOPLE.map(n => panels[n]?.stats?.['堕落']?.num ?? 0));
    const hostCharm = shopCatalog?.host_charm ?? (panels['系统宿主']?.stats?.['魅力']?.num ?? 70);
    const points = shopCatalog && shopCatalog.revision === snapshot?.revision ? shopCatalog.points : hostPoints;
    const charmDisc = Number(shopCatalog?.charm_discount ?? w?.host_charm_tier?.shop_discount ?? 1);
    const discPct = Math.round(charmDisc * 100);
    const discLabel = charmDisc < 1 ? (' · 魅力优待 ' + (discPct % 10 === 0 ? (discPct / 10) : (discPct / 10).toFixed(1)) + '折') : '';
    const bizConcDisc = Number(shopCatalog?.concierge_biz_discount ?? w?.intel?.concierge_biz_discount ?? 1);
    const bizPct = Math.round(bizConcDisc * 100);
    const bizDiscLabel = bizConcDisc < 1 ? (' · 买手渠道 ' + (bizPct % 10 === 0 ? (bizPct / 10) : (bizPct / 10).toFixed(1)) + '折') : '';

    // 1. Balance Hero Card
    const balCard = node('section', 'shop-balance-card');
    const balMain = node('div', 'shop-balance-main');
    const balLabel = node('div', 'shop-balance-label');
    balLabel.append(icon('coin', 'chip-svg'), node('span', '', '当前可用系统积分'));
    balMain.append(
      balLabel,
      node('div', 'shop-balance-num', String(points)),
      node('div', 'shop-balance-sub', '商业嗅觉 ' + hostBiz + ' · 最高堕落 ' + maxDep + ' · 魅力 ' + hostCharm + discLabel + bizDiscLabel + ' · 0 体力即时入囊')
    );
    const balActs = node('div', 'shop-context-btns');
    const shopUndoInfo = shopCatalog?.shop_undo;
    if (shopUndoInfo?.available) {
      const undoBuyBtn = node('button', 'btn-outline', '撤销购买·' + (shopUndoInfo.item_name || '').slice(0, 8));
      undoBuyBtn.type = 'button';
      undoBuyBtn.disabled = shopBusy || !canTransactDeterministic();
      undoBuyBtn.onclick = () => void undoLastShopPurchase();
      balActs.append(undoBuyBtn);
    }
    const bagBtn = node('button', 'btn-outline', '查看行囊');
    bagBtn.type = 'button';
    bagBtn.onclick = () => openHub('bag');
    balActs.append(bagBtn);
    balCard.append(balMain, balActs);
    if (!shopUndoInfo?.available && shopUndoInfo?.reason) balCard.append(node('p','muted',shopUndoInfo.reason));
    pane.append(balCard);
    if (shopCatalog?.pending_proposals?.length) {
      const proposals = node('details', 'shop-context-card');
      proposals.append(node('summary', '', `待上架提案（${shopCatalog.pending_proposals.length}）`));
      shopCatalog.pending_proposals.forEach((it, i) => {
        const row = node('div', 'shop-context-owned');
        row.append(node('strong', '', `${it.name} · 基础价 ${it.price} 积分`), node('p', 'muted', it.desc));
        for (const [decision, label] of [['list', '确认上架'], ['dismiss', '放弃提案']]) {
          const btn = node('button', 'btn-outline', label);
          btn.type = 'button'; btn.disabled = !canTransactDeterministic();
          btn.onclick = () => void decideProposal(i, decision);
          row.append(btn);
        }
        proposals.append(row);
      });
      pane.append(proposals);
    }

    // 1.5 Contextual Wardrobe-to-Shop Bar (已有 -> 现货 -> 定制)
    if (shopEntryContext && shopEntryContext.epoch === cache.epoch) {
      const ctxS = shopEntryContext;
      const slotLblCtx = WARDROBE_SLOT_LABELS[ctxS.slot] || ctxS.slot || '全部位';
      const ctxCard = node('section', 'shop-context-card');
      const ctxTop = node('div', 'shop-context-head');
      ctxTop.append(
        node('strong', '', '为 ' + (ctxS.heroine || '女主') + ' 挑选 · ' + slotLblCtx + (ctxS.sourceItemName ? (' · 基于「' + ctxS.sourceItemName + '」') : '')),
        (() => {
          const btns = node('div', 'shop-context-btns');
          const backBtn = node('button', 'btn-outline is-tiny', '← 回' + (ctxS.heroine || '') + '衣柜');
          backBtn.type = 'button';
          backBtn.onclick = () => returnFromShopContext();
          const clrBtn = node('button', 'btn-outline is-tiny', '清除');
          clrBtn.type = 'button';
          clrBtn.onclick = () => {
            leaveWardrobeShop();
            renderWorld(true);
          };
          btns.append(backBtn, clrBtn);
          return btns;
        })()
      );
      ctxCard.append(ctxTop);
      if (ctxS.reasonQuote) {
        ctxCard.append(node('div', 'muted', '她此前提到：「' + ctxS.reasonQuote + '」（另做新件，原件保留）'));
      }
      // Step 1: Already owned (her closet + bag)
      const hOwnedMatch = (w.intimate?.wardrobe?.[ctxS.heroine]?.owned || []).filter(it => {
        if (!ctxS.slot) return true;
        const occ = Array.isArray(it?.wardrobe?.occupies) ? it.wardrobe.occupies : [it?.wardrobe?.slot];
        return it?.wardrobe?.slot === ctxS.slot || occ.includes(ctxS.slot);
      });
      const bagMatch = (w.items || []).filter(it => {
        if (!it || !it.giftable) return false;
        if (!ctxS.slot) return Boolean(it.wardrobe);
        const occ = Array.isArray(it?.wardrobe?.occupies) ? it.wardrobe.occupies : [it?.wardrobe?.slot];
        return it?.wardrobe?.slot === ctxS.slot || occ.includes(ctxS.slot);
      });
      if (hOwnedMatch.length || bagMatch.length) {
        const ownRow = node('div', 'shop-context-owned');
        ownRow.append(node('span', 'item-tag is-effect', '手边已有'));
        for (const ow of hOwnedMatch.slice(0, 3)) {
          const ob = node('button', 'btn-outline is-tiny', '衣橱·' + ow.name + '（0积分处理）');
          ob.type = 'button';
          ob.onclick = () => returnFromShopContext();
          ownRow.append(ob);
        }
        for (const bg of bagMatch.slice(0, 2)) {
          const bb = node('button', 'btn-outline is-tiny', '行囊·' + bg.name + '（去赠予）');
          bb.type = 'button';
          bb.onclick = () => openHub('bag');
          ownRow.append(bb);
        }
        ctxCard.append(ownRow);
      }
      // Step 2: Strict shelf filter toggle ("另选礼物" opt-in)
      if (ctxS.strictWearable) {
        const filterRow = node('div', 'shop-context-owned');
        filterRow.append(node('span', 'muted', ctxS.relaxToGift ? '已放宽筛选（含另选礼物）' : ('仅显示可穿戴于「' + slotLblCtx + '」的现货')));
        const relBtn = node('button', 'btn-outline is-tiny', ctxS.relaxToGift ? '切回仅看该部位' : '另选礼物');
        relBtn.type = 'button';
        relBtn.onclick = () => {
          shopEntryContext = { ...shopEntryContext, relaxToGift: !shopEntryContext.relaxToGift };
          renderWorld(true);
        };
        filterRow.append(relBtn);
        ctxCard.append(filterRow);
      }
      pane.append(ctxCard);
    }

    // 2. Zero-Turn Scene-Aware Custom Shop Forge (Scheme B: Preview Draft -> Direct Buy / List / Retry)
    const iqCard = node('details', 'hub-fold shop-inquiry-card');
    if (shopForgeState.open || shopForgeState.busy || shopForgeState.draft || shopForgeState.error) {
      iqCard.open = true;
    }
    iqCard.ontoggle = () => { if (iqCard.isConnected) shopForgeState.open = iqCard.open; };
    const iqHead = node('summary', 'hub-fold-summary');
    const dynCount = shopCatalog?.dynamic_count ?? (shopCatalog?.items || []).filter(it => it.source === 'ai_restock').length;
    const dynLimit = shopCatalog?.dynamic_limit ?? 30;
    const unlockedGradeLabel = shopCatalog?.unlocked_grade_label || 'T1 · 初阶微奇';
    const iqTitleWrap = node('div', 'hub-fold-title');
    iqTitleWrap.append(
      node('strong', '', '✦ 深渊定制工坊 · 零回合炼制'),
      node('span', 'muted', '已解锁 ' + unlockedGradeLabel + ' · 试拟不扣游戏积分、回合或体力，模型服务可能计费')
    );
    const iqRight = node('span', 'fold-right');
    iqRight.append(node('span', 'item-tag is-effect', '定制 ' + dynCount + '/' + dynLimit), node('span', 'fold-caret', '▾'));
    iqHead.append(iqTitleWrap, iqRight);
    iqCard.append(iqHead);

    const iqBody = node('div', 'hub-fold-body shop-forge-body');
    const isWardrobeForge = shopForgeState.itemKind === 'wardrobe';
    const modeRow = node('div', 'shop-forge-mode-row');
    for (const [mk, ml] of [['auto', '综合奇物'], ['wardrobe', '✦ 定制衣饰']]) {
      const mb = node('button', 'shop-forge-mode-btn' + ((shopForgeState.itemKind || 'auto') === mk ? ' is-active' : ''), ml);
      mb.type = 'button';
      mb.disabled = shopForgeState.busy;
      mb.onclick = () => {
        haptic(8);
        if (mk !== shopForgeState.itemKind) shopForgeState = { ...freshForge(), open: true, itemKind: mk, includeScene: shopForgeState.includeScene };
        renderWorld(true);
      };
      modeRow.append(mb);
    }
    if (isWardrobeForge) {
      const heroSel = document.createElement('select');
      heroSel.className = 'shop-forge-select';
      heroSel.disabled = shopForgeState.busy;
      [['', '对象：不限'], ['沈知韫', '为沈知韫定制'], ['苏婉青', '为苏婉青定制'], ['徐念薇', '为徐念薇定制']].forEach(([v, t]) => {
        const o = document.createElement('option');
        o.value = v; o.textContent = t;
        if ((shopForgeState.targetHeroine || '') === v) o.selected = true;
        heroSel.append(o);
      });
      heroSel.onchange = () => { shopForgeState = { ...shopForgeState, targetHeroine: heroSel.value, sourceItemId: '', sourceItemName: '', draft: null, query: shopForgeState.sourceItemId ? '' : shopForgeState.query }; renderWorld(true); };
      modeRow.append(heroSel);

      const slotSel = document.createElement('select');
      slotSel.className = 'shop-forge-select';
      slotSel.disabled = shopForgeState.busy;
      [['', '部位：不限'], ...WARDROBE_SLOT_ORDER.map(s => [s, '部位：' + (WARDROBE_SLOT_LABELS[s] || s)])].forEach(([v, t]) => {
        const o = document.createElement('option');
        o.value = v; o.textContent = t;
        if ((shopForgeState.targetSlot || '') === v) o.selected = true;
        slotSel.append(o);
      });
      slotSel.onchange = () => { shopForgeState = { ...shopForgeState, targetSlot: slotSel.value, sourceItemId: '', sourceItemName: '', draft: null, query: shopForgeState.sourceItemId ? '' : shopForgeState.query }; renderWorld(true); };
      modeRow.append(slotSel);
    }
    iqBody.append(modeRow);
    if (shopForgeState.sourceItemName) {
      const srcTagBar = node('div', 'shop-context-owned');
      srcTagBar.append(node('span', 'item-tag is-effect', '改款原件：' + shopForgeState.sourceItemName + '（另做新件 · 原件保留）'));
      const clrSrc = node('button', 'btn-outline is-tiny', '解除原件');
      clrSrc.type = 'button';
      clrSrc.onclick = () => {
        shopForgeState = { ...shopForgeState, sourceItemId: '', sourceItemName: '', draft: null, query: '' };
        renderWorld(true);
      };
      srcTagBar.append(clrSrc);
      iqBody.append(srcTagBar);
    }

    const ideaRow = node('div', 'shop-custom-ideas');
    const ideas = isWardrobeForge ? [
      ['✦ 暗纹吊带黑丝', '定制一双10D暗纹蕾丝吊带黑丝，穿在正装裙下不显山露水却步步生羞'],
      ['✦ 隐秘开档底裤', '定制一条酒红系带开档蕾丝贴身底裤，日常穿着隐秘暗涌、亲密时无需褪下'],
      ['✦ 兔女郎情趣套装', '定制一套午夜天鹅绒高叉兔女郎连体情趣套装，制造极强端庄反差'],
      ['✦ 盲感眼罩与项圈', '定制一件黑丝绒遮目眼罩或暗丝绒细扣颈环，放大听触感官与支配压迫']
    ] : [
      ['💡 帮我解决眼前这事', '有没有能帮我解决眼前这件事、顺势破局的道具？'],
      ['✦ 静默隔音结界', '炼制一件在隔墙或半私密时能吞噬喘息与水声的深渊静默奇物'],
      ['✦ 长期常置暗香礼', '炼制一件适合送给在场女主、放手边长期生效不限回合的暗香奇物'],
      ['✦ 隔空共感秘器', '炼制一件无电子元件、可反复启用隔空唤起敏感处酥麻的深渊共感秘物']
    ];
    const queryTa = document.createElement('textarea');
    queryTa.className = 'shop-forge-input';
    queryTa.rows = 2;
    queryTa.maxLength = 260;
    queryTa.placeholder = isWardrobeForge
      ? '自由描述想定制的丝袜、高跟、情趣套装、蕾丝内衣、眼罩、项圈或头套……'
      : '输入想炼制的奇物/礼赠，或直接问：「有没有帮我解决眼前这件事的道具？」';
    queryTa.value = shopForgeState.query || '';
    queryTa.disabled = shopForgeState.busy;
    queryTa.oninput = () => { shopForgeState.query = queryTa.value; };

    for (const [label, preset] of ideas) {
      const ib = node('button', 'bracket-chip is-skill', label);
      ib.type = 'button';
      ib.disabled = shopForgeState.busy;
      ib.onclick = () => {
        haptic(8);
        shopForgeState.query = preset;
        queryTa.value = preset;
        queryTa.focus();
      };
      ideaRow.append(ib);
    }

    const ctrlRow = node('div', 'shop-forge-controls');
    const sceneLabel = node('label', 'shop-forge-check');
    const sceneChk = document.createElement('input');
    sceneChk.type = 'checkbox';
    sceneChk.checked = shopForgeState.includeScene !== false;
    sceneChk.disabled = shopForgeState.busy;
    sceneChk.onchange = () => { shopForgeState.includeScene = sceneChk.checked; shopForgeState.draft = null; renderWorld(true); };
    sceneLabel.append(sceneChk, node('span', '', '结合当前剧情局势'));

    const shelfSel = document.createElement('select');
    shelfSel.className = 'shop-forge-select';
    shelfSel.disabled = shopForgeState.busy;
    [['auto', '货架：自动'], ['abyss', '深渊秘库'], ['concierge', '私人买手']].forEach(([v, t]) => {
      const o = document.createElement('option');
      o.value = v; o.textContent = t;
      if ((shopForgeState.shelf || 'auto') === v) o.selected = true;
      shelfSel.append(o);
    });
    shelfSel.onchange = () => { shopForgeState.shelf = shelfSel.value; };

    const curForgeTarget = shopForgeState.target || (agyConfigCache?.fusion?.target === 'primary' ? 'primary' : 'secondary');
    const modelSel = document.createElement('select');
    modelSel.className = 'shop-forge-select';
    modelSel.disabled = shopForgeState.busy;
    [['secondary', '轻灵炼制（快）'], ['primary', '深度精炼']].forEach(([v, t]) => {
      const o = document.createElement('option');
      o.value = v; o.textContent = t;
      if (curForgeTarget === v) o.selected = true;
      modelSel.append(o);
    });
    modelSel.onchange = () => { shopForgeState.target = modelSel.value; };
    const budgetInput = document.createElement('input');
    budgetInput.type = 'number';
    budgetInput.min = '1';
    budgetInput.max = '9999';
    budgetInput.className = 'shop-forge-select shop-forge-budget';
    budgetInput.placeholder = '实付上限';
    budgetInput.value = shopForgeState.maxBudget || '';
    budgetInput.disabled = shopForgeState.busy;
    budgetInput.oninput = () => {
      shopForgeState.maxBudget = budgetInput.value;
      shopForgeState.draft = null;
      iqBody.querySelector('.shop-forge-drafts')?.remove();
    };

    const noMagicLabel = node('label', 'shop-forge-check');
    const noMagicChk = document.createElement('input');
    noMagicChk.type = 'checkbox';
    noMagicChk.checked = Boolean(shopForgeState.noMagic);
    noMagicChk.disabled = shopForgeState.busy;
    noMagicChk.onchange = () => { shopForgeState.noMagic = noMagicChk.checked; shopForgeState.draft = null; renderWorld(true); };
    noMagicLabel.append(noMagicChk, node('span', '', '不加魔法'));

    ctrlRow.append(sceneLabel, noMagicLabel, budgetInput, shelfSel, modelSel);

    const actRow = node('div', 'shop-inquiry-form');
    const forgeBtn = node('button', 'btn-gold', shopForgeState.busy ? '⏳ 正在结合局势拟定方案…' : '✦ 拟定方案（0 积分）');
    forgeBtn.type = 'button';
    forgeBtn.disabled = shopForgeState.busy || shopBusy;
    forgeBtn.onclick = () => void previewCustomShopDraft();
    actRow.append(forgeBtn);

    iqBody.append(
      node('p', 'shop-inquiry-sub', '不消耗回合与体力。直接描述想要的奇物或礼赠，或问「有没有帮我解开眼下局面的物件」，天平秘库会结合近况为你拟出草案，满意再收入行囊或摆上货架。'),
      ideaRow,
      queryTa,
      ctrlRow,
      actRow
    );

    if (shopForgeState.busy) {
      const waitBox = node('div', 'bag-fusion-waiting');
      waitBox.append(node('span', 'bag-fusion-spinner', ''), node('span', '', '秘库正在结合眼下局势为你拟定定制方案，请稍候……'));
      iqBody.append(waitBox);
    }
    if (shopForgeState.error) {
      iqBody.append(node('p', 'status-warn', shopForgeState.error));
    }

    const draft = shopForgeState.draft;
    if (draft && Array.isArray(draft.items) && draft.items.length) {
      const draftWrap = node('div', 'shop-forge-drafts');
      if (draft.scene_diagnosis) {
        draftWrap.append(node('div', 'shop-forge-diagnosis', '🧭 局势研判：' + draft.scene_diagnosis));
      }
      const metaLine = (draft.model_target === 'primary' ? '深度精炼' : '轻灵炼制')
        + (draft.duration_ms ? (' · ' + (draft.duration_ms / 1000).toFixed(1) + 's') : '');
      draftWrap.append(node('div', 'shop-forge-meta muted', '方案已拟就（' + metaLine + '）· 以下草案尚未入架，满意再确认：'));

      if (Array.isArray(draft.owned_alternatives) && draft.owned_alternatives.length) {
        const ownSec = node('div', 'shop-forge-rec-sec');
        ownSec.append(node('div', 'shop-forge-sec-title', '👜 手边已有 · 零消费方案'));
        for (const oa of draft.owned_alternatives) {
          const oaCard = node('div', 'shop-forge-rec-card');
          oaCard.append(node('strong', '', oa.name + '（0 积分）'), node('p', 'muted', oa.zero_cost_tip || ''));
          ownSec.append(oaCard);
        }
        draftWrap.append(ownSec);
      }
      if (draft.revision_diff) {
        const rd = draft.revision_diff;
        const deltaStr = rd.price_delta === 0 ? '价差 0' : (rd.price_delta > 0 ? ('+' + rd.price_delta) : String(rd.price_delta)) + ' 积分';
        draftWrap.append(node('div', 'shop-forge-diagnosis', '✂️ 单处改稿已生效：「' + rd.old_name + '」→「' + rd.new_name + '」（' + deltaStr + '，其余方案不变）'));
      }
      if (shopCatalog?.next_eviction?.length && draft.items.some(it => !shopCatalog.items.some(x => x.name === it.name))) {
        draftWrap.append(node('p', 'status-warn', '动态货架已满 30 件，上架或直购时将按顺序移出最早条目：' + shopCatalog.next_eviction.map(x => x.name).join('、') + '（已购物品不受影响）'));
      }
      if (Array.isArray(draft.existing_recommendations) && draft.existing_recommendations.length) {
        const recSec = node('div', 'shop-forge-rec-sec');
        recSec.append(node('div', 'shop-forge-sec-title', '🎯 商城现成对症推荐'));
        for (const rec of draft.existing_recommendations) {
          const recCard = node('div', 'shop-forge-rec-card');
          const rTop = node('div', 'shop-forge-rec-top');
          rTop.append(
            node('strong', '', rec.name + ' (' + (rec.grade || 'T1') + ')'),
            node('span', 'item-tag is-effect', rec.effective_price + ' 积分')
          );
          recCard.append(rTop, node('p', 'muted', rec.reason));
          const fullCatIt = (shopCatalog?.items || []).find(x => x && x.id === rec.item_id);
          const liveRecSoldOut = fullCatIt ? Boolean(fullCatIt.sold_out) : Boolean(rec.sold_out);
          const liveRecUnlocked = fullCatIt ? (fullCatIt.unlocked !== false) : Boolean(rec.unlocked);
          const liveRecPrice = fullCatIt ? Number(fullCatIt.effective_price ?? fullCatIt.price ?? rec.effective_price) : Number(rec.effective_price);
          if (fullCatIt && !liveRecSoldOut && liveRecUnlocked) {
            const rb = node('button', 'btn-outline', '直接购入此现成商品（' + liveRecPrice + ' 积分）');
            rb.type = 'button';
            rb.disabled = shopBusy || !canTransactDeterministic() || points < liveRecPrice;
            rb.onclick = () => void redeemShopItem(fullCatIt);
            recCard.append(rb);
          }
          recSec.append(recCard);
        }
        draftWrap.append(recSec);
      }

      const custSec = node('div', 'shop-forge-cust-sec');
      custSec.append(node('div', 'shop-forge-sec-title', '✦ 为你量身炼制的定制草案'));
      draft.items.forEach((dit, idx) => {
        const dCard = node('article', 'shop-forge-draft-card');
        const dHead = node('div', 'shop-forge-draft-head');
        dHead.append(
          node('strong', '', dit.name),
          node('span', 'shop-price-pill', dit.effective_price + ' 积分')
        );
        dCard.append(dHead);
        const dTags = node('div', 'item-tags');
        dTags.append(
          node('span', 'item-tag is-grade-' + String(dit.grade || 'T1').toLowerCase(), dit.grade || 'T1'),
          node('span', 'item-tag', dit.shelf === 'concierge' ? '◈ 私人买手' : '✦ 深渊秘库')
        );
        if (USAGE_MODE_LABELS[dit.usage_mode]) {
          dTags.append(node('span', 'item-tag', USAGE_MODE_LABELS[dit.usage_mode]));
        }
        if (Array.isArray(dit.preferred_by) && dit.preferred_by.length) {
          dTags.append(node('span', 'item-tag is-effect', '💝 偏好：' + dit.preferred_by.join(' / ')));
        }
        if (dit.wardrobe && dit.wardrobe.slot) {
          const wSl = WARDROBE_SLOT_LABELS[dit.wardrobe.slot] || dit.wardrobe.slot;
          const wBd = WARDROBE_BOLDNESS_LABELS[dit.wardrobe.boldness || 2] || '贴身';
          dTags.append(node('span', 'item-tag is-effect', '👗 ' + wSl + ' · ' + wBd));
          for (const stg of (dit.wardrobe.sensory_tags || []).slice(0, 2)) {
            dTags.append(node('span', 'item-tag', stg));
          }
        }
        const dEff = describeSystemEffect(dit.system_effect, dit.usage_mode);
        if (dEff) dTags.append(node('span', 'item-tag is-effect', dEff));
        dCard.append(dTags);
        dCard.append(node('p', 'item-desc', dit.desc));
        if (dit.tactical_tip) {
          dCard.append(node('p', 'shop-forge-tip', '💡 破局用法：' + dit.tactical_tip));
        }
        if (!dit.unlocked && dit.unlock_reason) {
          dCard.append(node('p', 'status-warn', '未解锁：' + dit.unlock_reason));
        }
        const dActs = node('div', 'shop-forge-draft-actions');
        const isCommitting = shopForgeState.committingIdx === idx;
        const listedMatch = (shopCatalog?.items || []).find(
          x => x && String(x.name || '').trim().toLowerCase() === String(dit.name || '').trim().toLowerCase()
        );
        const liveDitPrice = listedMatch ? Number(listedMatch.effective_price ?? listedMatch.price ?? dit.effective_price) : Number(dit.effective_price);
        const liveDitUnlocked = listedMatch ? (listedMatch.unlocked !== false) : Boolean(dit.unlocked);
        const liveDitSoldOut = listedMatch ? Boolean(listedMatch.sold_out) : false;
        const buyBtn = node('button', 'btn-gold', isCommitting ? '处理中…' : (liveDitSoldOut ? '已达限购' : ('直接买下入囊（' + liveDitPrice + ' 积分）')));
        buyBtn.type = 'button';
        buyBtn.disabled = shopBusy || shopForgeState.busy || !canTransactDeterministic() || !liveDitUnlocked || liveDitSoldOut || points < liveDitPrice;
        buyBtn.onclick = () => void commitCustomShopDraft(idx, 'buy');
        const listBtn = node('button', 'btn-outline', listedMatch ? '已在货架' : '仅上架货架');
        listBtn.type = 'button';
        listBtn.disabled = Boolean(listedMatch) || shopBusy || shopForgeState.busy || !canTransactDeterministic();
        listBtn.onclick = () => void commitCustomShopDraft(idx, 'list');
        const revBtn = node('button', 'btn-outline', shopForgeState.reviseIdx === idx ? '收起改稿' : '只改这款');
        revBtn.type = 'button';
        revBtn.disabled = shopBusy || shopForgeState.busy;
        revBtn.onclick = () => {
          shopForgeState = {
            ...shopForgeState,
            reviseIdx: shopForgeState.reviseIdx === idx ? -1 : idx,
            reviseQuery: ''
          };
          renderWorld(true);
        };
        dActs.append(buyBtn, listBtn, revBtn);
        dCard.append(dActs);
        if (shopForgeState.reviseIdx === idx) {
          const revRow = node('div', 'shop-revise-row');
          const revIn = document.createElement('input');
          revIn.type = 'text';
          revIn.className = 'shop-forge-select';
          revIn.placeholder = '例如：只把扣子移到手背，其余不动…';
          revIn.value = shopForgeState.reviseQuery || '';
          revIn.oninput = () => { shopForgeState.reviseQuery = revIn.value; };
          const revGo = node('button', 'btn-gold is-tiny', '仅改这款');
          revGo.type = 'button';
          revGo.disabled = shopForgeState.busy;
          revGo.onclick = () => void previewCustomShopDraft({ reviseIndex: idx, reviseQuery: shopForgeState.reviseQuery });
          revRow.append(revIn, revGo);
          dCard.append(revRow);
        }
        custSec.append(dCard);
      });
      draftWrap.append(custSec);

      const footActs = node('div', 'shop-forge-foot');
      const retryBtn = node('button', 'btn-outline', '🔄 换一版重炼');
      retryBtn.type = 'button';
      retryBtn.disabled = shopForgeState.busy || shopBusy;
      retryBtn.onclick = () => void previewCustomShopDraft();
      const clearBtn = node('button', 'btn-outline', '清空草案');
      clearBtn.type = 'button';
      clearBtn.disabled = shopForgeState.busy || shopBusy;
      clearBtn.onclick = () => {
        shopForgeState = { ...shopForgeState, draft: null, error: '' };
        renderWorld(true);
      };
      footActs.append(retryBtn, clearBtn);
      draftWrap.append(footActs);
      iqBody.append(draftWrap);
    }

    iqCard.append(iqBody);
    pane.append(iqCard);

    // 3. Loading / Error / Scheme B Dual-Track Shelves (Abyss Relic Vault vs Private Concierge)
    if (shopLoading && !shopCatalog) {
      const loadingCard = node('section', 'empty-card');
      loadingCard.append(icon('shop'), node('p', '', '正在读取深渊秘库与私人买手货架……'));
      pane.append(loadingCard);
    } else if (shopError && !shopCatalog) {
      const errCard = node('section', 'empty-card');
      errCard.append(icon('shop'), node('p', '', shopError));
      const retryBtn = node('button', 'btn-outline', '重新加载商城');
      retryBtn.type = 'button';
      retryBtn.onclick = () => void loadShop(true);
      errCard.append(retryBtn);
      pane.append(errCard);
    } else if (shopCatalog?.items?.length) {
      const redeemedMap = w.shop_state?.redeemed || {};
      const blockReason = transactBlockReason();
      const shelfOf = it => (it && (it.shelf === 'abyss' || it.shelf === 'concierge'))
        ? it.shelf
        : (it?.category === 'daily' ? 'concierge' : 'abyss');
      const abyssItems = shopCatalog.items.filter(it => shelfOf(it) === 'abyss');
      const conciergeItems = shopCatalog.items.filter(it => shelfOf(it) === 'concierge');

      const shelfSwitch = node('div', 'shop-shelf-switch');
      shelfSwitch.setAttribute('role', 'tablist');
      const shelfDefs = [
        ['abyss', '✦ 深渊秘库', '系统超凡奇物 · 规则造物', abyssItems.length],
        ['concierge', '◈ 私人买手', '黑卡直采 · 礼盒与补给', conciergeItems.length]
      ];
      for (const [sKey, sTitle, sSub, sCnt] of shelfDefs) {
        const sb = node('button', 'shop-shelf-tab' + (activeShopShelf === sKey ? ' is-active' : '') + ' is-' + sKey);
        sb.type = 'button';
        sb.setAttribute('role', 'tab');
        sb.setAttribute('aria-selected', String(activeShopShelf === sKey));
        const stHead = node('span', 'shop-shelf-tab-head');
        stHead.append(node('strong', '', sTitle), node('em', 'sub-pill-cnt', String(sCnt)));
        sb.append(stHead, node('span', 'shop-shelf-tab-sub', sSub));
        sb.onclick = () => {
          haptic(8);
          if (activeShopShelf !== sKey) {
            activeShopShelf = sKey;
            activeShopCat = 'all';
            renderWorld(true);
          }
        };
        shelfSwitch.append(sb);
      }
      pane.append(shelfSwitch);

      const shelfItems = activeShopShelf === 'concierge' ? conciergeItems : abyssItems;
      const bucketOf = it => it.source === 'ai_restock'
        ? 'ai_restock'
        : (['sensual', 'covert', 'daily'].includes(it.category) ? it.category : 'daily');

      const matchesShopFilter = it => {
        if (shopEntryContext && shopEntryContext.epoch === cache.epoch && shopEntryContext.strictWearable && !shopEntryContext.relaxToGift) {
          const wm = it?.wardrobe;
          if (!wm || !wm.slot || it.giftable === false || it.usage_mode === 'reusable_tool') return false;
          const occ = Array.isArray(wm.occupies) ? wm.occupies : [wm.slot];
          if (shopEntryContext.slot && wm.slot !== shopEntryContext.slot && !occ.includes(shopEntryContext.slot)) return false;
        }
        if (shopEntryContext?.relaxToGift && it.giftable === false) return false;
        if (activeShopFilter === 'all') return true;
        if (activeShopFilter === 'buyable') {
          const bought = redeemedMap[it.id] ?? it.redeemed_count ?? 0;
          const cap = it.max_per_save;
          const soldOut = cap !== null && cap !== undefined && bought >= cap;
          const effPrice = Number(it.effective_price ?? it.price);
          return !soldOut && it.unlocked !== false && points >= effPrice;
        }
        return String(it.grade || 'T1').toUpperCase() === activeShopFilter;
      };

      const presentCats = SHOP_CATEGORY_ORDER
        .map(k => ({
          key: k,
          label: (shopCatalog.categories && shopCatalog.categories[k]?.label) || SHOP_CATEGORY_LABELS[k] || k,
          items: shelfItems.filter(it => bucketOf(it) === k)
        }))
        .filter(g => g.items.length > 0);

      if (activeShopCat !== 'all' && !presentCats.some(g => g.key === activeShopCat)) {
        activeShopCat = 'all';
      }

      if (presentCats.length > 1) {
        const catBar = node('div', 'sub-pill-bar');
        catBar.setAttribute('role', 'tablist');
        const allBtn = node('button', 'sub-pill-btn' + (activeShopCat === 'all' ? ' is-active' : ''));
        allBtn.type = 'button';
        allBtn.setAttribute('aria-selected', String(activeShopCat === 'all'));
        allBtn.append(node('span', '', '全部'), node('em', 'sub-pill-cnt', String(shelfItems.length)));
        allBtn.onclick = () => { haptic(8); activeShopCat = 'all'; renderWorld(true); };
        catBar.append(allBtn);
        for (const g of presentCats) {
          const shortLabel = g.label.replace(/（.*?）/g, '').replace(/\s*·.*$/, '');
          const b = node('button', 'sub-pill-btn' + (activeShopCat === g.key ? ' is-active' : ''));
          b.type = 'button';
          b.setAttribute('aria-selected', String(activeShopCat === g.key));
          b.append(node('span', '', shortLabel), node('em', 'sub-pill-cnt', String(g.items.length)));
          b.onclick = () => { haptic(8); activeShopCat = g.key; renderWorld(true); };
          catBar.append(b);
        }
        pane.append(catBar);
      }

      const filterDefs = [
        ['all', '全部品级'],
        ['buyable', '可立即兑'],
        ['T1', 'T1'],
        ['T2', 'T2'],
        ['T3', 'T3'],
        ['T4', 'T4'],
      ];
      const filterBar = node('div', 'sub-pill-bar');
      filterBar.setAttribute('role', 'tablist');
      for (const [fk, flabel] of filterDefs) {
        const fb = node('button', 'sub-pill-btn' + (activeShopFilter === fk ? ' is-active' : ''));
        fb.type = 'button';
        fb.setAttribute('aria-selected', String(activeShopFilter === fk));
        fb.append(node('span', '', flabel));
        fb.onclick = () => { haptic(6); activeShopFilter = fk; renderWorld(true); };
        filterBar.append(fb);
      }
      pane.append(filterBar);

      const baseCats = activeShopCat === 'all' ? presentCats : presentCats.filter(g => g.key === activeShopCat);
      const visibleCats = baseCats
        .map(g => ({ ...g, items: g.items.filter(matchesShopFilter) }))
        .filter(g => g.items.length > 0);
      if (!visibleCats.length) {
        const emptyFilter = node('section', 'empty-card');
        emptyFilter.append(icon('shop'), node('p', '', '当前筛选条件下暂无符合商品'));
        const resetF = node('button', 'btn-outline', '查看全部商品');
        resetF.type = 'button';
        resetF.onclick = () => { activeShopFilter = 'all'; activeShopCat = 'all'; renderWorld(true); };
        emptyFilter.append(resetF);
        pane.append(emptyFilter);
      }
      for (const { key: catKey, label: catTitle, items: catItems } of visibleCats) {
        const group = node('section', 'shop-tier-group');
        const tHead = node('div', 'shop-tier-head');
        tHead.append(
          node('h3', '', catTitle),
          node('span', '', catItems.length + ' 件')
        );
        group.append(tHead);

        for (const item of catItems) {
          const bought = redeemedMap[item.id] ?? item.redeemed_count ?? 0;
          const cap = item.max_per_save;
          const soldOut = cap !== null && cap !== undefined && bought >= cap;
          const unlocked = item.unlocked !== false;
          const basePrice = Number(item.base_price ?? item.price);
          const effPrice = Number(item.effective_price ?? item.price);
          const hasDisc = effPrice < basePrice;
          const enough = points >= effPrice;
          const canBuy = !soldOut && unlocked && enough && canTransactDeterministic();
          const packQty = Number(item.pack_qty || 1);

          const isAbyssItem = shelfOf(item) === 'abyss';
          const card = node('article', 'shop-item-card' + (isAbyssItem ? ' is-abyss-relic' : ' is-concierge-item') + (soldOut ? ' is-soldout' : '') + (!unlocked ? ' is-locked' : ''));
          const top = node('div', 'shop-item-top');
          const nameWrap = node('span', 'shop-item-name', item.name + (packQty > 1 ? (' ×' + packQty) : ''));
          const pricePill = node('span', 'shop-price-pill' + (hasDisc ? ' is-discounted' : ''));
          pricePill.append(icon('coin', 'chip-svg'));
          if (hasDisc) pricePill.append(node('s', 'shop-price-base', String(basePrice)));
          pricePill.append(node('span', '', effPrice + ' 积分'));
          top.append(nameWrap, pricePill);
          card.append(top);

          const tags = node('div', 'item-tags');
          if (item.grade || item.source === 'ai_restock') {
            const gCode = String(item.grade || 'T1').toLowerCase();
            const baseLabel = item.grade_label || (item.grade ? (item.grade + ' 品级') : '剧情定制');
            const gLabel = item.source === 'ai_restock' && !baseLabel.includes('定制') ? (baseLabel + ' · 定制') : baseLabel;
            tags.append(node('span', 'item-tag is-grade-' + gCode, gLabel));
          }
          if (USAGE_MODE_LABELS[item.usage_mode]) {
            tags.append(node('span', 'item-tag' + (item.usage_mode === 'deployable_device' ? ' is-device' : ''), USAGE_MODE_LABELS[item.usage_mode]));
          } else {
            tags.append(node('span', 'item-tag', item.type || '道具'));
          }
          const effLabel = describeSystemEffect(item.system_effect, item.usage_mode);
          if (effLabel) tags.append(node('span', 'item-tag is-effect', effLabel));
          if (Array.isArray(item.preferred_by) && item.preferred_by.length) {
            tags.append(node('span', 'item-tag is-effect', '💝 偏好：' + item.preferred_by.join(' / ')));
          }
          if (item.wardrobe && item.wardrobe.slot) {
            const wSlCat = (item.wardrobe.occupies?.length ? item.wardrobe.occupies : [item.wardrobe.slot]).map(s => WARDROBE_SLOT_LABELS[s] || s).join('、');
            const wBdCat = WARDROBE_BOLDNESS_LABELS[item.wardrobe.boldness || 2] || '贴身';
            tags.append(node('span', 'item-tag is-effect', '👗 可赠入衣橱 · ' + wSlCat + ' · ' + wBdCat));
          } else if (item.usage_mode === 'reusable_tool' || item.giftable === false) {
            tags.append(node('span', 'item-tag', '随身使用'));
          } else if (shopEntryContext && shopEntryContext.relaxToGift && shopEntryContext.strictWearable) {
            tags.append(node('span', 'item-tag', '另选礼物'));
          }
          const inBagNow = (w.items || []).some(bi => bi && (bi.catalog_id ? bi.catalog_id === item.id : bi.name === item.name));
          const inClosetOwner = PEOPLE.find(hn => (w.intimate?.wardrobe?.[hn]?.owned || []).some(wi => wi && (wi.catalog_id ? wi.catalog_id === item.id : wi.name === item.name)));
          if (inBagNow) tags.append(node('span', 'item-tag is-effect', '已在行囊'));
          if (inClosetOwner) tags.append(node('span', 'item-tag is-effect', inClosetOwner + '已收下'));
          if (item.giftable && item.usage_mode !== 'gift') tags.append(node('span', 'item-tag', '可赠予'));
          if (cap !== null && cap !== undefined) {
            tags.append(node('span', 'item-tag' + (soldOut ? ' is-soldout' : ''), soldOut ? ('已售罄 ' + bought + '/' + cap) : ('限兑 ' + bought + '/' + cap)));
          }
          if (!unlocked && item.unlock_hint) {
            tags.append(node('span', 'item-tag is-locked', '🔒 ' + item.unlock_hint));
          }
          card.append(tags);

          if (item.desc) card.append(node('p', 'item-desc', item.desc));
          if (item.wardrobe && String(item.system_effect || '').startsWith('aura:')) {
            card.append(node('p', 'muted', '穿戴时生效，脱下后暂停。购买只放入行囊。'));
          } else if (item.giftable && !item.wardrobe && !item.tactical_tip && item.usage_mode === 'gift') {
            card.append(node('p', 'muted', /画册|图册/.test(item.name) ? '可以翻开画册，请她挑一页一起看。' : '可以先拿给她看看，听听她想怎么用。'));
          }
          if (item.tactical_tip) card.append(node('p', 'shop-forge-tip', '💡 破局用法：' + item.tactical_tip));

          const footer = node('div', 'shop-item-footer');
          const buyLabel = soldOut ? '已售罄'
            : !unlocked ? '未解锁'
            : shopBusy ? '兑换中…'
            : ('兑换 · ' + effPrice + ' 积分');
          const buyBtn = node('button', 'btn-gold', buyLabel);
          buyBtn.type = 'button';
          buyBtn.disabled = !canBuy;
          buyBtn.onclick = () => void redeemShopItem(item);
          footer.append(buyBtn);
          if (inBagNow) {
            const toBagBtn = node('button', 'btn-outline is-tiny', '去行囊');
            toBagBtn.type = 'button';
            toBagBtn.onclick = () => openHub('bag');
            footer.append(toBagBtn);
          } else if (inClosetOwner) {
            const toWdBtn = node('button', 'btn-outline is-tiny', '回' + inClosetOwner + '衣柜');
            toWdBtn.type = 'button';
            toWdBtn.onclick = () => openHub('roster', inClosetOwner);
            footer.append(toWdBtn);
          }

          if (item.source === 'ai_restock') {
            const delBtn = node('button', 'btn-outline is-tiny', '下架');
            delBtn.type = 'button';
            delBtn.disabled = !canTransactDeterministic();
            delBtn.onclick = () => void deleteDynamicShopItem(item);
            footer.append(delBtn);
          }

          let reason = '';
          if (soldOut) reason = '已达本档限购上限';
          else if (!unlocked) reason = item.unlock_reason || item.unlock_hint || '尚未满足解锁门槛';
          else if (!enough) reason = '还差 ' + (effPrice - points) + ' 积分';
          else if (blockReason) reason = blockReason;
          if (reason) footer.append(node('span', 'shop-reason-hint', reason));

          card.append(footer);
          group.append(card);
        }
        pane.append(group);
      }
    } else {
      const emptyShop = node('section', 'empty-card');
      emptyShop.append(icon('shop'), node('p', '', '商城货架暂未上架商品'));
      pane.append(emptyShop);
    }

    // 4. Recent Redemptions Ledger (persisted in 【商城与回响状态】)
    const recent = (w.shop_state?.recent?.length ? w.shop_state.recent : shopCatalog?.recent) || [];
    if (recent.length) {
      const recBox = node('details', 'settlement-details shop-recent-box');
      recBox.append(node('summary', '', '最近兑换记录（' + recent.length + '） ▾'));
      for (const line of recent) recBox.append(node('p', 'muted', line));
      pane.append(recBox);
    }

    return pane;
  }

  function renderSystemTab() {
    const pane = node('div', 'hub-pane');
    const subKey = ['display', 'voice', 'ambient', 'bridge'].includes(activeSystemSubTab) ? activeSystemSubTab : 'display';

    const subBar = node('div', 'sub-pill-bar');
    subBar.setAttribute('role', 'tablist');
    const sysTabs = [
      ['display', '画面与体验'],
      ['voice', '语音配置'],
      ['ambient', '声景与音效'],
      ['bridge', '连接与高级']
    ];
    for (const [k, label] of sysTabs) {
      const btn = node('button', 'sub-pill-btn' + (subKey === k ? ' is-active' : ''));
      btn.type = 'button';
      btn.setAttribute('role', 'tab');
      btn.setAttribute('aria-selected', String(subKey === k));
      btn.append(node('span', '', label));
      if (k === 'bridge') {
        const d = node('i', 'sub-pill-dot' + (snapshot?.bridge_connected ? ' is-online' : ''));
        btn.append(d);
      }
      btn.onclick = () => {
        haptic(8);
        activeSystemSubTab = k;
        renderWorld(true);
      };
      subBar.append(btn);
    }
    pane.append(subBar);

    const mkSwitchRow = (title, desc, optionsList, currentVal, onChange) => {
      const row = node('div', 'pref-row');
      const lbl = node('div', 'pref-row-label');
      lbl.append(node('strong', '', title), node('span', '', desc));
      const sw = node('div', 'seg-switch');
      for (const [val, text] of optionsList) {
        const b = node('button', '', text);
        b.type = 'button';
        b.setAttribute('aria-pressed', String(currentVal === val));
        b.onclick = () => { haptic(8); onChange(val); renderWorld(true); };
        sw.append(b);
      }
      row.append(lbl, sw);
      return row;
    };

    const rawProtagStyle = snapshot?.preferences?.protagonist_style;
    const curProtagStyle = ['natural', 'faithful', 'silent'].includes(rawProtagStyle) ? rawProtagStyle : 'natural';
    const curDirectorPacing = ['slow', 'standard', 'frequent'].includes(snapshot?.preferences?.director_pacing)
      ? snapshot.preferences.director_pacing
      : 'standard';
    const curAnchorHistoryMode = snapshot?.preferences?.anchor_history_mode === 'full' ? 'full' : 'balanced';
    const curDriftReviewMode = ['ask', 'auto_regen', 'soft_only'].includes(snapshot?.preferences?.drift_review_mode)
      ? snapshot.preferences.drift_review_mode
      : 'ask';
    const curDailyOutfitRot = snapshot?.preferences?.daily_outfit_rotation_enabled !== false;
    const curAutoWearGifted = snapshot?.preferences?.heroine_auto_wear_gifted_enabled !== false;
    const curBeatDensity = snapshot?.preferences?.beat_density === 'novel' ? 'novel' : 'theater';
    const curSettleCadence = snapshot?.preferences?.settlement_cadence === 'per_turn' ? 'per_turn' : 'cluster';
    const curIdleSeal = snapshot?.preferences?.cluster_idle_seal !== false;
    const curScaleWager = snapshot?.preferences?.scale_wager_enabled !== false;

    // Sub-tab 1: Display, Narrative & Haptics
    if (subKey === 'display') {
      const uiGroup = node('section', 'pref-group');
      uiGroup.append(node('h3', '', '画面与阅读体验'));
      uiGroup.append(
        mkSwitchRow('视觉主题', '墨印刊（默认）/ 暗绯刊 / 象牙纸本', [['noir', '墨印'], ['neon', '暗绯'], ['ivory', '纸本']], prefs.theme, v => { prefs.theme = v; savePrefs(); }),
        mkSwitchRow('画面模式', '沉浸剧场为全屏立绘逐句演播；书卷长文支持连续上下滚动阅读', [['galgame', '沉浸剧场'], ['stream', '书卷长文']], prefs.stageMode || 'galgame', v => {
          prefs.stageMode = v;
          galgameExpanded = false;
          savePrefs();
          if (v === 'galgame') syncGalgameBeatOnSwitch();
          render();
          controls();
          latest(true);
          toast(v === 'galgame' ? '已切换至沉浸剧场模式' : '已切换至书卷长文模式');
        }),
        mkSwitchRow('正文字号', '适应你的阅读舒适度', [['normal', '标准'], ['large', '大字']], prefs.font, v => { prefs.font = v; savePrefs(); }),
        mkSwitchRow('文字浮现', '逐字柔显如剧场字幕流（轻触第一下立刻补全，第二下继续）；即刻显示整句呈现', [['soft', '逐字柔显'], ['instant', '即刻显示']], prefs.textReveal || 'soft', v => {
          prefs.textReveal = v;
          savePrefs();
          toast(v === 'soft' ? '已开启文字逐字柔显' : '已切换为即刻显示');
        }),
        mkSwitchRow('状态微标', '静谧隐现在日常阅读时收起具体百分比，升温时自动浮现；全程常显随时可见', [['compact', '静谧隐现'], ['full', '全程常显']], prefs.galTelemetry || 'compact', v => {
          prefs.galTelemetry = v;
          savePrefs();
          toast(v === 'compact' ? '已设为静谧隐现（轻点心率可查局势）' : '已设为全程常显');
        }),
        mkSwitchRow('立绘呼吸', '开启立绘柔和微动、说话聚焦镜头与残影切句过渡', [['on', '柔和微动'], ['off', '静止画面']], prefs.stageMotion || 'on', v => {
          prefs.stageMotion = v;
          savePrefs();
          toast(v === 'on' ? '已开启立绘柔和微动' : '已切换为静止画面');
        }),
        mkSwitchRow('揭幕方式', '先行揭幕在写就后即刻开演，因果轻快同步；完整揭幕待一切定格后再启幕', [['staged', '先行揭幕'], ['curtain', '完整揭幕']], prefs.displayMode, v => {
          prefs.displayMode = v;
          savePrefs();
          if (v === 'curtain') {
            stagedPrewarmingReqId = '';
            stagedPrewarmToken += 1;
          } else if (hasPreview() && ['settling', 'settling_retry'].includes(streamPreview.stage) && streamPreview.stage1_ready !== false) {
            armStagedReveal(streamPreview);
          }
          signature = '';
          render();
          controls();
          toast(v === 'staged' ? '已设为先行揭幕（写就即开演）' : '已设为完整揭幕（全部定格后开演）');
        }),
        mkSwitchRow('洞察之瞳 · 心声显影', '仅玩家可见，志北不能据此提问；关闭时仅留淡淡微痕（主角心声不受影响）', [['on', '开启显影'], ['off', '暂时隐藏']], prefs.insightThoughts !== false ? 'on' : 'off', v => {
          prefs.insightThoughts = v === 'on';
          savePrefs();
          segmentDomCache.clear();
          signature = '';
          render();
          if (hasAnyUnlockedInsight()) {
            toast(prefs.insightThoughts ? '洞察之瞳 · 心声显影已开启' : '洞察之瞳 · 心声显影已关闭');
          } else {
            toast(prefs.insightThoughts ? '已设为开启（角色解锁洞察之瞳后生效）' : '已设为隐藏（角色解锁洞察之瞳后生效）');
          }
        }),
        mkSwitchRow('演播节拍', '剧场快拍将日常交锋收紧为 4-8 句高张力短拍，频繁把话筒交还给你；文学深读保留自由长幕', [['theater', '剧场快拍'], ['novel', '文学深读']], curBeatDensity, async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { beat_density: v });
            if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
            toast(v === 'theater' ? '演播节拍已设为「剧场快拍」（下拍生效）' : '演播节拍已设为「文学深读」（下拍生效）');
            renderWorld(true);
          } catch (err) {
            toast('保存偏好失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }),
        mkSwitchRow('结算节奏', '场次收束允许同场 1-6 拍丝滑连打、免每拍等待副模型，在切场/购物/落印时批量精算；每拍即结维持逐轮即时结算', [['cluster', '场次收束'], ['per_turn', '每拍即结']], curSettleCadence, async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { settlement_cadence: v });
            if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
            toast(v === 'cluster' ? '已启用「场次自然收束结算」' : '已切回「每拍即时结算」');
            renderWorld(true);
          } catch (err) {
            toast('保存偏好失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }),
        mkSwitchRow('挂机静默落印', '场次收束模式下，停留无操作 45 秒且待结满 2 拍时在后台自动静默归档', [[true, '开启'], [false, '仅手动/切场']], curIdleSeal, async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { cluster_idle_seal: v });
            if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
            toast(v ? '已开启挂机静默落印兜底' : '已关闭挂机静默落印');
            renderWorld(true);
          } catch (err) {
            toast('保存偏好失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }),
        mkSwitchRow('天平前置押注', '在 C 档越界、破防、高警惕周旋或亮牌临界 4 类高张力冲突前，唤起天平筹码称重落锤', [[true, '开启'], [false, '关闭']], curScaleWager, async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { scale_wager_enabled: v });
            if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
            toast(v ? '已开启天平前置押注检定' : '已关闭天平前置押注检定');
            renderWorld(true);
          } catch (err) {
            toast('保存偏好失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }),
        mkSwitchRow('主角表现', '鲜活互动保留连贯交锋与真实生理/内心反应；克制简练收紧对白；静默视角仅写动作与感官', [['natural', '鲜活互动'], ['faithful', '克制简练'], ['silent', '静默视角']], curProtagStyle, async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { protagonist_style: v });
            if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
            const protagLabels = {
              natural: '已设为鲜活互动（下幕生效）',
              faithful: '已设为克制简练（下幕生效）',
              silent: '已设为静默视角（下幕生效）',
            };
            toast(protagLabels[v] || '主角表现已更新（下幕生效）');
            renderWorld(true);
          } catch (err) {
            toast('保存偏好失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }),
        mkSwitchRow('邂逅频次', '调节突发事件与推进契机的出现节奏（细水长流 / 自然节奏 / 暗涌频发）', [['slow', '细水长流'], ['standard', '自然节奏'], ['frequent', '暗涌频发']], curDirectorPacing, async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { director_pacing: v });
            if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
            const labels = { slow: '细水长流', standard: '自然节奏', frequent: '暗涌频发' };
            toast(`邂逅频次已设为「${labels[v] || v}」（下幕生效）`);
            renderWorld(true);
          } catch (err) {
            toast('保存偏好失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }),
        mkSwitchRow('记忆深浅', '轻盈连贯保留近期关键脉络（流畅推荐）；深层回溯保留更长过往细节', [['balanced', '轻盈连贯'], ['full', '深层回溯']], curAnchorHistoryMode, async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { anchor_history_mode: v });
            if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
            toast(v === 'balanced' ? '记忆深浅已设为「轻盈连贯」' : '记忆深浅已设为「深层回溯」');
            renderWorld(true);
          } catch (err) {
            toast('保存偏好失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }),
        mkSwitchRow('剧情偏离处理', '若偶发人物言行或暗线偏离：待我定夺 / 自动重演一次 / 顺势回拉', [['ask', '待我定夺'], ['auto_regen', '自动重演'], ['soft_only', '顺势回拉']], curDriftReviewMode, async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { drift_review_mode: v });
            if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
            const labels = { ask: '待我定夺', auto_regen: '自动重演一次', soft_only: '顺势回拉' };
            toast(`偏离处理已设为「${labels[v] || v}」`);
            renderWorld(true);
          } catch (err) {
            toast('保存偏好失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }),
        mkSwitchRow('女主日常常服轮换', '按日与外出/居家场合切换贴合人设的优雅常服（纯后台确定性托管，绝不报菜名打卡）', [[true, '开启'], [false, '经典单套']], curDailyOutfitRot, async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { daily_outfit_rotation_enabled: v });
            if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
            toast(v ? '已开启女主日常常服轮换' : '已切回经典单套常服');
            await restore();
          } catch (err) {
            toast('保存偏好失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }),
        mkSwitchRow('女主主动挑穿赠衣', '好感与场合达标时偶有惊喜主动穿戴你送过的藏衣（可随时在衣橱固定或换下）', [[true, '开启'], [false, '关闭']], curAutoWearGifted, async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { heroine_auto_wear_gifted_enabled: v });
            if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
            toast(v ? '已开启女主主动挑穿赠衣' : '已关闭女主主动挑穿赠衣');
            renderWorld(true);
          } catch (err) {
            toast('保存偏好失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }),
        mkSwitchRow('潜台词展现', '「指尖剥雾」需轻划、按住或点按揭开弦外之音；历史记录恒为明文', [['veil', '指尖剥雾'], ['direct', '直接明文']], prefs.subtextMode || 'veil', v => { prefs.subtextMode = v; savePrefs(); segmentDomCache.clear(); signature = ''; render(); }),
        mkSwitchRow('落子防误触', '原位二次轻确认与短时收墨撤回，不弹遮挡窗口', [['inline', '原位确认'], ['critical', '仅关键抉择'], ['off', '直接落子']], prefs.confirmMode, v => { prefs.confirmMode = v; savePrefs(); disarmChoice(); })
      );
      pane.append(uiGroup);

      // Custom System-Level Rules (Primary Zone 0 + Secondary Stage 2, unlimited length)
      const bp = snapshot?.preferences || {};
      const normRulePos = v => (v === 'prepend' || v === 'user_tail') ? v : 'append';
      const rulePosLabel = v => (v === 'prepend' ? '系统置顶' : (v === 'user_tail' ? '消息末尾' : '系统置底'));
      const ruleConfigs = {
        primary: {
          tabLabel: '主模型 · 前景演播',
          enKey: 'custom_rules_enabled',
          posKey: 'custom_rules_position',
          txtKey: 'custom_rules_text',
          enabled: !!bp.custom_rules_enabled,
          position: normRulePos(bp.custom_rules_position),
          savedText: typeof bp.custom_rules_text === 'string' ? bp.custom_rules_text : '',
          posTitle: '注入位置',
          posSub: '系统置顶/置底写入 Zone 0（命中前缀缓存）；消息末尾挂在每轮 User 最底部（贴合最新上下文且不破坏系统缓存）',
          placeholder: '填写主模型（前景演播）的自定义规则，不限字数。\n例如：\n- 对话节奏偏电影质感，减少解释性内心独白\n- 描写更侧重环境声响、光影与肢体微反应',
          hint: '仅作用于主模型前景演播，不污染后台数值结算；系统置顶/置底内容不变时 100% 命中 KV 前缀缓存，消息末尾直接拼在每轮 User 尾部，重置存档与同步 GitHub 均自动保留。',
        },
        settlement: {
          tabLabel: '副模型 · 后台结算',
          enKey: 'settlement_custom_rules_enabled',
          posKey: 'settlement_custom_rules_position',
          txtKey: 'settlement_custom_rules_text',
          enabled: !!bp.settlement_custom_rules_enabled,
          position: normRulePos(bp.settlement_custom_rules_position),
          savedText: typeof bp.settlement_custom_rules_text === 'string' ? bp.settlement_custom_rules_text : '',
          posTitle: '注入位置',
          posSub: '系统置顶/置底写入 Stage 2 系统提示词；消息末尾挂在每轮 User 尾部（同步作用于旁路任务）',
          placeholder: '填写副模型（后台结构化结算 Stage 2）的自定义规则，不限字数。\n例如：\n- 当正文出现明显口是心非时，在 quality_flags 额外留意记录\n- 严禁改变裸 JSON 结构与合法标签白名单',
          hint: '默认作用于副模型后台结算，与主模型互不干扰；开启上方同步开关后亦会按所选位置一并作用于道具融合、商城/服装工坊与 Stage 1.5 语音精修，重置存档与同步 GitHub 均自动保留。',
        },
      };
      const pLen = ruleConfigs.primary.savedText.trim().length;
      const sLen = ruleConfigs.settlement.savedText.trim().length;
      const sAuxOn = !!bp.settlement_custom_rules_aux_enabled;
      const summaryParts = [];
      if (ruleConfigs.primary.enabled) summaryParts.push('主模型已开' + (pLen ? `(${pLen}字)` : '(空)'));
      if (ruleConfigs.settlement.enabled) summaryParts.push('副模型已开' + (sAuxOn ? '+旁路' : '') + (sLen ? `(${sLen}字)` : '(空)'));
      const ruleFold = node('details', 'hub-fold pref-fold custom-rule-fold');
      ruleFold.open = !!customRuleFoldOpen;
      ruleFold.ontoggle = () => { customRuleFoldOpen = !!ruleFold.open; };
      const rSum = node('summary', 'hub-fold-summary');
      const rTitle = node('div', 'hub-fold-title');
      rTitle.append(
        node('strong', '', '自定义系统级 Rule（主 / 副模型）'),
        node('span', 'muted', summaryParts.length ? summaryParts.join(' · ') : '未启用（不限字数，本地持久保存）')
      );
      rSum.append(rTitle, node('span', 'fold-caret', '▾'));
      ruleFold.append(rSum);

      const rBody = node('div', 'hub-fold-body');
      const tabBar = node('div', 'custom-rule-tabs');
      tabBar.setAttribute('role', 'tablist');
      for (const tabKey of ['primary', 'settlement']) {
        const cfg = ruleConfigs[tabKey];
        const tb = node('button', 'custom-rule-tab', cfg.tabLabel + (cfg.enabled ? ' · 开' : ''));
        tb.type = 'button';
        tb.setAttribute('role', 'tab');
        tb.setAttribute('aria-selected', String(customRuleTab === tabKey));
        tb.onclick = () => {
          if (customRuleTab === tabKey) return;
          haptic(6);
          customRuleTab = tabKey;
          customRuleFoldOpen = true;
          renderWorld(true);
        };
        tabBar.append(tb);
      }
      rBody.append(tabBar);

      const activeKey = customRuleTab === 'settlement' ? 'settlement' : 'primary';
      const activeCfg = ruleConfigs[activeKey];
      const existingDraft = customRuleDrafts[activeKey];
      const curDraftText = (existingDraft && existingDraft.dirty) ? existingDraft.text : activeCfg.savedText;

      const saveRulePatch = async (patch, successMsg, resetDraft = false) => {
        if (backendPrefBusy) return;
        backendPrefBusy = true;
        try {
          const res = await api('preferences', patch);
          if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
          if (resetDraft) customRuleDrafts[activeKey] = null;
          toast(successMsg);
          customRuleFoldOpen = true;
          renderWorld(true);
        } catch (err) {
          toast('保存规则失败：' + (err?.message || err));
        } finally {
          backendPrefBusy = false;
        }
      };

      rBody.append(
        mkSwitchRow(
          activeKey === 'primary' ? '启用主模型自定义 Rule' : '启用副模型自定义 Rule',
          activeKey === 'primary' ? '开启后注入前景演播 Zone 0（下幕生效）' : '开启后注入后台结算 Stage 2 system_prompt（下幕生效）',
          [[true, '开启'], [false, '关闭']],
          activeCfg.enabled,
          v => {
            const curDraft = customRuleDrafts[activeKey];
            const isCurDirty = Boolean(curDraft && curDraft.dirty);
            const payload = { [activeCfg.enKey]: !!v };
            if (isCurDirty) payload[activeCfg.txtKey] = curDraft.text;
            void saveRulePatch(
              payload,
              (activeKey === 'primary' ? '主模型' : '副模型') + '自定义 Rule 已' + (v ? '开启（下幕生效）' : '关闭（下幕生效）'),
              isCurDirty
            );
          }
        ),
        mkSwitchRow(
          activeCfg.posTitle,
          activeCfg.posSub,
          [['prepend', '系统置顶'], ['append', '系统置底'], ['user_tail', '消息末尾']],
          activeCfg.position,
          v => {
            void saveRulePatch(
              { [activeCfg.posKey]: v },
              (activeKey === 'primary' ? '主模型' : '副模型') + '注入位置已设为' + rulePosLabel(v) + '（下幕生效）'
            );
          }
        )
      );
      if (activeKey === 'settlement') {
        rBody.append(
          mkSwitchRow(
            '同步作用于道具推演与语音导演',
            '开启后将下方副模型自定义 Rule 一并注入道具融合、商城/服装工坊与 Stage 1.5 语音精修（保持各自 JSON 铁律）',
            [[true, '开启'], [false, '关闭']],
            !!bp.settlement_custom_rules_aux_enabled,
            v => {
              const curDraft = customRuleDrafts[activeKey];
              const isCurDirty = Boolean(curDraft && curDraft.dirty);
              const payload = { settlement_custom_rules_aux_enabled: !!v };
              if (isCurDirty) payload[activeCfg.txtKey] = curDraft.text;
              void saveRulePatch(
                payload,
                v ? '已开启：副模型自定义 Rule 同步作用于道具推演与语音导演' : '已关闭：道具推演与语音导演恢复仅用内置专用提示词',
                isCurDirty
              );
            }
          )
        );
      }

      const editorWrap = node('div', 'custom-rule-editor');
      const ta = node('textarea', 'custom-rule-textarea');
      ta.rows = 7;
      ta.value = curDraftText;
      ta.placeholder = activeCfg.placeholder;
      ta.setAttribute('aria-label', activeCfg.tabLabel + ' 自定义系统级规则');

      const metaRow = node('div', 'custom-rule-meta');
      const countSpan = node('span', '', `当前 ${curDraftText.length} 字 · 不限字数`);
      const dirtySpan = node('span', 'custom-rule-dirty', curDraftText !== activeCfg.savedText ? '有未保存修改' : '');
      metaRow.append(countSpan, dirtySpan);

      ta.oninput = () => {
        const val = ta.value;
        const isDirty = val !== activeCfg.savedText;
        customRuleDrafts[activeKey] = isDirty ? { text: val, dirty: true } : null;
        countSpan.textContent = `当前 ${val.length} 字 · 不限字数`;
        dirtySpan.textContent = isDirty ? '有未保存修改' : '';
      };

      const actRow = node('div', 'custom-rule-actions');
      const clearBtn = node('button', 'btn-outline compact-btn', '清空');
      clearBtn.type = 'button';
      clearBtn.onclick = () => {
        if (backendPrefBusy) return;
        haptic(8);
        void saveRulePatch(
          { [activeCfg.txtKey]: '' },
          (activeKey === 'primary' ? '主模型' : '副模型') + '自定义 Rule 已清空',
          true
        );
      };
      const saveBtn = node('button', 'btn-gold compact-btn', '保存规则');
      saveBtn.type = 'button';
      saveBtn.onclick = () => {
        haptic(10);
        const val = ta.value;
        const label = activeKey === 'primary' ? '主模型' : '副模型';
        const suffix = activeCfg.enabled || !val.trim()
          ? '（下幕生效，前缀缓存自动刷新）'
          : '（请开启上方开关使其生效）';
        void saveRulePatch({ [activeCfg.txtKey]: val }, `${label}自定义 Rule 已保存${suffix}`, true);
      };
      actRow.append(clearBtn, saveBtn);

      editorWrap.append(ta, metaRow, actRow, node('p', 'custom-rule-hint', activeCfg.hint));
      rBody.append(editorWrap);
      ruleFold.append(rBody);
      pane.append(ruleFold);

      const visualFold = node('details', 'hub-fold pref-fold');
      const vSum = node('summary', 'hub-fold-summary');
      const vTitle = node('div', 'hub-fold-title');
      const onFlags = [
        prefs.cinemaPlates ? '插页' : '',
        prefs.backdrop ? '光影' : '',
        prefs.readingDof ? '景深' : '',
        prefs.haptics ? '微振' : ''
      ].filter(Boolean);
      vTitle.append(
        node('strong', '', '细节视觉与触感'),
        node('span', 'muted', onFlags.length ? ('已开启：' + onFlags.join(' · ')) : '已全部静默')
      );
      vSum.append(vTitle, node('span', 'fold-caret', '▾'));
      visualFold.append(vSum);
      const vBody = node('div', 'hub-fold-body');
      vBody.append(
        mkSwitchRow('电影插页', '切场空镜与角色入场横幅，零额外消耗', [[true, '开启'], [false, '纯文字']], prefs.cinemaPlates, v => { prefs.cinemaPlates = v; savePrefs(); signature = ''; render(); }),
        mkSwitchRow('场景氛围光影', '随当前地点空镜与情绪变化柔和染光', [[true, '开启'], [false, '静默']], prefs.backdrop, v => { prefs.backdrop = v; savePrefs(); }),
        mkSwitchRow('焦点景深阅读', '最新一段全清晰，上文轻柔退远', [[true, '开启'], [false, '关闭']], prefs.readingDof, v => { prefs.readingDof = v; savePrefs(); applyReadingFocus(); }),
        mkSwitchRow('触感微振', '点按剧情与抉择时轻振反馈', [[true, '开启'], [false, '关闭']], prefs.haptics, v => { prefs.haptics = v; savePrefs(); })
      );
      visualFold.append(vBody);
      pane.append(visualFold);
      return pane;
    }

    // Sub-tab 2: Voice Quality, Multi-channel Routing & Fish API Key
    if (subKey === 'voice') {
      const voiceGroup = node('section', 'pref-group');
      const vHeader = node('div', 'pref-group-head');
      const voiceStudioBtn = node('a', 'btn-outline is-tiny', '打开声学工坊 ↗');
      voiceStudioBtn.href = '/admin';
      voiceStudioBtn.target = '_blank';
      voiceStudioBtn.rel = 'noopener';
      vHeader.append(node('h3', '', '语音品质与声道路由'), voiceStudioBtn);
      voiceGroup.append(vHeader);

      const tierRow = node('div', 'pref-row');
      const tierLbl = node('div', 'pref-row-label');
      const defaultTierDesc = '三女主随分档切换模型；旁白、动作与主角恒走免费档（$0）。';
      const tierDesc = node('span', '', defaultTierDesc);
      tierLbl.append(node('strong', '', '语音品质分档'), tierDesc);
      const tierSwitch = node('div', 'seg-switch');
      const tierDefs = [
        ['free', '免费 ($0)'],
        ['pro', '稳定付费'],
        ['drama', 'Drama3']
      ];
      const tierButtons = new Map();
      const markTierActive = activeTier => {
        for (const [tid, btn] of tierButtons) {
          btn.setAttribute('aria-pressed', String(tid === activeTier));
        }
        tierDesc.textContent = activeTier === 'custom'
          ? '当前为自定义逐角色模型配置（点右侧任一档位可一键统一；旁白/动作/主角恒免费）。'
          : defaultTierDesc;
      };

      const protagRow = node('div', 'pref-row');
      const protagLbl = node('div', 'pref-row-label');
      const protagDesc = node('span', '', '开启后朗读 AI 正文中的 [D:徐志北]（恒走免费档，需绑定男声音色）。');
      protagLbl.append(node('strong', '', '主角配音（徐志北）'), protagDesc);
      const protagSwitch = node('div', 'seg-switch');
      const protagButtons = new Map();

      const actModeRow = node('div', 'pref-row');
      const actModeLbl = node('div', 'pref-row-label');
      const actModeDesc = node('span', '', '区分旁白 [N] 与舞台动作 [A]：「独立动作」默认继承旁白并微调韵律。');
      actModeLbl.append(node('strong', '', '动作声线模式'), actModeDesc);
      const actModeSwitch = node('div', 'seg-switch');
      const actModeButtons = new Map();

      const actScopeRow = node('div', 'pref-row');
      const actScopeLbl = node('div', 'pref-row-label');
      const actScopeDesc = node('span', '', '控制动作配音覆盖范围：默认朗读全部 [A:*]，也可仅朗读三女主。');
      actScopeLbl.append(node('strong', '', '动作配音范围'), actScopeDesc);
      const actScopeSwitch = node('div', 'seg-switch');
      const actScopeButtons = new Map();

      const markRoutingUI = cfg => {
        const s = cfg?.__settings__ || {};
        const pOn = s.protagonist_voice_enabled === true;
        const aMode = s.action_voice_mode || 'follow_narrator';
        const aScope = s.action_voice_scope || 'all';
        for (const [val, btn] of protagButtons) btn.setAttribute('aria-pressed', String(val === pOn));
        for (const [val, btn] of actModeButtons) btn.setAttribute('aria-pressed', String(val === aMode));
        for (const [val, btn] of actScopeButtons) btn.setAttribute('aria-pressed', String(val === aScope));
        const hasProtagVoice = hasUsableVoiceSlot(cfg?.['徐志北']);
        const hints = [];
        if (curProtagStyle === 'silent') hints.push('当前为「仅动作感官」模式，切回「自然流畅」或「克制忠实」后方有主角台词');
        if (pOn && !hasProtagVoice) hints.push('尚未在声学工坊为徐志北绑定音色');
        if (!hints.length) {
          hints.push(hasProtagVoice ? '已绑定徐志北音色；开启后朗读 [D:徐志北] 对白与 [T:徐志北] 心声（独立槽位/脑内混响区分 · 恒免费）' : '开启后朗读 [D:徐志北] 对白与 [T:徐志北] 心声；可在声学工坊选定男声音色');
        }
        protagDesc.textContent = hints.join('；');
        actScopeRow.style.opacity = aMode === 'muted' ? '0.55' : '';
      };

      const applyRoutingPatch = async (patch, okMsg) => {
        try {
          const res = await VoiceClient.setVoiceRouting(patch);
          invalidateVoiceConfig();
          if (res && res.config) voiceConfigCache = res.config;
          notifyVoiceConfigUpdated();
          segmentDomCache.clear();
          signature = '';
          render();
          markRoutingUI(voiceConfigCache);
          void loadVoiceConfig().catch(() => null);
          toast(okMsg || res?.msg || '语音路由已更新');
        } catch (err) {
          toast('语音路由保存失败：' + (err?.message || err));
        }
      };

      for (const [val, label] of [[true, '开启'], [false, '关闭']]) {
        const b = node('button', '', label);
        b.type = 'button';
        b.setAttribute('aria-pressed', 'false');
        b.onclick = () => { haptic(8); void applyRoutingPatch({ protagonist_voice_enabled: val }, val ? '已开启主角配音（徐志北）' : '已关闭主角配音'); };
        protagButtons.set(val, b);
        protagSwitch.append(b);
      }
      protagRow.append(protagLbl, protagSwitch);

      for (const [val, label] of [['follow_narrator', '跟随旁白'], ['separate', '独立动作'], ['muted', '动作静音']]) {
        const b = node('button', '', label);
        b.type = 'button';
        b.setAttribute('aria-pressed', 'false');
        b.onclick = () => {
          haptic(8);
          const msg = val === 'separate' ? '已切至独立动作声线（可与旁白区分听感）' : (val === 'muted' ? '已将动作描写设为静音' : '已将动作声线设为跟随旁白');
          void applyRoutingPatch({ action_voice_mode: val }, msg);
        };
        actModeButtons.set(val, b);
        actModeSwitch.append(b);
      }
      actModeRow.append(actModeLbl, actModeSwitch);

      for (const [val, label] of [['all', '全部含主角'], ['heroines', '仅三女主']]) {
        const b = node('button', '', label);
        b.type = 'button';
        b.setAttribute('aria-pressed', 'false');
        b.onclick = () => { haptic(8); void applyRoutingPatch({ action_voice_scope: val }, val === 'all' ? '动作配音覆盖全部角色（含主角）' : '动作配音仅覆盖三女主'); };
        actScopeButtons.set(val, b);
        actScopeSwitch.append(b);
      }
      actScopeRow.append(actScopeLbl, actScopeSwitch);

      for (const [tid, label] of tierDefs) {
        const b = node('button', '', label);
        b.type = 'button';
        b.setAttribute('aria-pressed', 'false');
        b.onclick = async () => {
          haptic(8);
          if (tid === 'drama' && !window.confirm('旗舰导演档（Drama 3）将对三大女主全部台词启用导演声演，旁白、动作与主角仍免费。按字节计费较高（促销后约 $50/百万字节），确认切换？')) {
            return;
          }
          try {
            const res = await VoiceClient.setVoiceTier(tid);
            invalidateVoiceConfig();
            if (res.config) voiceConfigCache = res.config;
            activeVoiceTier = res.config?.__settings__?.voice_tier || res.tier || tid;
            notifyVoiceConfigUpdated();
            segmentDomCache.clear();
            signature = '';
            render();
            markTierActive(activeVoiceTier);
            markRoutingUI(voiceConfigCache);
            void loadVoiceConfig().catch(() => null);
            toast((res.msg || '语音品质档位已切换') + '（已刷新本幕音频缓存）');
          } catch (err) {
            toast(err.message || '档位切换失败');
          }
        };
        tierButtons.set(tid, b);
        tierSwitch.append(b);
      }
      tierRow.append(tierLbl, tierSwitch);

      const vdRow = node('div', 'pref-row');
      const vdLbl = node('div', 'pref-row-label');
      const vdDesc = node('span', '', '默认关闭；开启后并行精修三女主 Fish 导演词（默认复用外部副模型 API，0 反重力消耗，不阻塞拉幕）。');
      vdLbl.append(node('strong', '', '语音导演精修'), vdDesc);
      const vdSwitch = node('div', 'seg-switch');
      const vdButtons = new Map();
      const markVdUI = agyCfg => {
        const vdCfg = agyCfg?.voice_director || {};
        const curMode = ['off', 'smart', 'always'].includes(vdCfg.mode) ? vdCfg.mode : 'off';
        for (const [val, btn] of vdButtons) btn.setAttribute('aria-pressed', String(val === curMode));
        if (curMode === 'off') {
          vdDesc.textContent = '已关闭（默认 · 0 额外费用）：走 S3 Pro 底座 + 动态档位感知与防复读。';
        } else if (vdCfg.channel_ready) {
          const chTxt = vdCfg.channel_kind === 'antigravity'
            ? ('Antigravity ' + (vdCfg.channel_model_id || 'carbon-low') + ' · 消耗额外反重力额度')
            : ('外部极速 API ' + (vdCfg.channel_model_id || '') + ' · 约 ¥0.005/幕 · 0 反重力消耗');
          const scopeTxt = curMode === 'smart' ? '仅 Drama 3 / 亲密高张力场自动并行精修' : '三档每幕全自动并行精修';
          vdDesc.textContent = scopeTxt + '（' + chTxt + '）。';
        } else {
          vdDesc.textContent = '已选「' + (curMode === 'smart' ? '智能按需' : '全开') + '」，但' + (vdCfg.channel_reason || '尚未配置外部副模型 API') + '（将自动安全降级走免费底座；可在「AI 连接」配置通道）。';
        }
      };
      for (const [val, label] of [['off', '关闭'], ['smart', '智能按需'], ['always', '全开']]) {
        const b = node('button', '', label);
        b.type = 'button';
        b.setAttribute('aria-pressed', String(val === 'off'));
        b.onclick = async () => {
          haptic(8);
          const msgMap = {
            off: '已关闭语音导演精修（0 额外费用）',
            smart: '语音导演已切至「智能按需」（Drama 3 / 亲密高张力场自动并行精修）',
            always: '语音导演已切至「全开」（三档每幕自动并行精修）'
          };
          const saved = await saveAgyConfigPatch({ voice_director: { mode: val } }, msgMap[val]);
          if (saved) markVdUI(agyConfigCache);
        };
        vdButtons.set(val, b);
        vdSwitch.append(b);
      }
      vdRow.append(vdLbl, vdSwitch);

      voiceGroup.append(tierRow, vdRow, protagRow, actModeRow, actScopeRow);
      pane.append(voiceGroup);

      // Collapsible Fish API Key Card (auto-opens only when unconfigured)
      const keyFold = node('details', 'hub-fold pref-fold');
      const keySum = node('summary', 'hub-fold-summary');
      const keyTitleWrap = node('div', 'hub-fold-title');
      const keyDesc = node('span', 'muted', '正在检测本地受保护缓存 (.cache/fish_api_key.json)…');
      keyTitleWrap.append(node('strong', '', 'Fish Audio API 密钥'), keyDesc);
      const keyRight = node('span', 'fold-right');
      const keyBadge = node('span', 'cost-chip', '检测中');
      keyRight.append(keyBadge, node('span', 'fold-caret', '▾'));
      keySum.append(keyTitleWrap, keyRight);
      keyFold.append(keySum);

      const keyBody = node('div', 'hub-fold-body');
      const keyFormRow = node('div', 'action-row');
      const keyInput = node('input', '');
      keyInput.type = 'password';
      keyInput.autocomplete = 'off';
      keyInput.spellcheck = false;
      keyInput.placeholder = '粘贴 Fish Audio API Key（仅存本机受保护缓存）';
      keyInput.style.cssText = 'flex:1;min-width:140px;padding:8px 10px;border-radius:10px;border:1px solid var(--line);background:var(--surface-2);color:var(--ink);font-size:13px;';
      const keySaveBtn = node('button', 'btn-outline', '保存');
      keySaveBtn.type = 'button';
      const keyTestBtn = node('button', 'btn-outline', '保存并测试');
      keyTestBtn.type = 'button';
      const keyClearBtn = node('button', 'btn-outline', '清除');
      keyClearBtn.type = 'button';
      keyFormRow.append(keyInput, keySaveBtn, keyTestBtn, keyClearBtn);
      keyBody.append(keyFormRow);
      keyFold.append(keyBody);
      pane.append(keyFold);

      const refreshVoiceKeyAndTier = async () => {
        try {
          const [st, cfg, agyC] = await Promise.all([
            VoiceClient.getFishKeyStatus().catch(() => null),
            loadVoiceConfig().catch(() => null),
            (agyConfigCache ? Promise.resolve(agyConfigCache) : api('agy-config').then(d => { agyConfigCache = d; return d; }).catch(() => null))
          ]);
          if (st && st.configured) {
            keyBadge.textContent = '已配置';
            const srcName = st.source === 'local_cache' ? '本地缓存' : '环境变量';
            keyDesc.textContent = `${st.masked || '已隐藏'} · ${srcName}（点此更改/清除）`;
          } else {
            keyBadge.textContent = '未配置';
            keyDesc.textContent = '尚未保存 Fish API Key，展开填入后主页与工坊共用';
            keyFold.open = true;
          }
          const curTier = cfg?.__settings__?.voice_tier || 'free';
          markTierActive(curTier);
          markRoutingUI(cfg);
          markVdUI(agyC || agyConfigCache);
        } catch (_) {
          keyBadge.textContent = '待检测';
        }
      };
      const doSaveKey = async verify => {
        const val = keyInput.value.trim();
        if (!val) { toast('请先粘贴 Fish Audio API Key'); return; }
        keySaveBtn.disabled = keyTestBtn.disabled = true;
        try {
          const res = await VoiceClient.saveFishKey(val, verify);
          keyInput.value = '';
          invalidateVoiceConfig();
          toast(res.msg || '密钥已保存至本机受保护缓存');
          await refreshVoiceKeyAndTier();
        } catch (err) {
          toast(err.message || '保存密钥失败');
        } finally {
          keySaveBtn.disabled = keyTestBtn.disabled = false;
        }
      };
      keySaveBtn.onclick = () => { haptic(8); void doSaveKey(false); };
      keyTestBtn.onclick = () => { haptic(8); void doSaveKey(true); };
      keyClearBtn.onclick = async () => {
        haptic(8);
        try {
          const res = await VoiceClient.clearFishKey();
          invalidateVoiceConfig();
          toast(res.msg || '已清除本机缓存密钥');
          await refreshVoiceKeyAndTier();
        } catch (err) {
          toast(err.message || '清除失败');
        }
      };
      void refreshVoiceKeyAndTier();
      return pane;
    }

    // Sub-tab 3: Tactile UI SFX & Local Offline Ambient Soundscape
    if (subKey === 'ambient') {
      const sfxGroup = node('section', 'pref-group');
      sfxGroup.append(node('h3', '', '界面触感音效（离线程序合成）'));
      sfxGroup.append(
        mkSwitchRow(
          '界面点按音效',
          '翻页演播、天平蓄力、蜡印落定、开匣与领奖的拟真声学反馈；播报人声时自动柔化',
          [[true, '开启'], [false, '静音']],
          prefs.uiSfx,
          v => {
            prefs.uiSfx = v;
            savePrefs();
            if (v) uiCue('choice_arm', { force: true });
          }
        )
      );
      sfxGroup.append(
        mkSwitchRow(
          '声学质感',
          '鎏金典籍偏温润铜铃与厚实落印，轻盈纸韵偏清脆翻页与极简木叩',
          [['gilded', '鎏金典籍'], ['paper', '轻盈纸韵']],
          prefs.uiSfxStyle,
          v => {
            prefs.uiSfxStyle = v;
            savePrefs();
            if (prefs.uiSfx) uiCue('choice_commit', { force: true });
          }
        )
      );
      sfxGroup.append(
        mkSwitchRow(
          '立体贴耳声场',
          '戴耳机时为低语对白施加轻柔左右贴耳声场，为隔墙动静施加空间距离滤波',
          [[true, '开启'], [false, '关闭']],
          prefs.spatialAudio !== false,
          v => {
            prefs.spatialAudio = v;
            savePrefs();
            if (!v) setAudioSpatialProfile('normal');
          }
        )
      );
      const sfxVolRow = node('div', 'pref-row');
      const sfxVolLbl = node('div', 'pref-row-label');
      const sfxPct = Math.round((Number(prefs.uiSfxVolume) || 0.55) * 100);
      const sfxValSpan = node('span', '', `当前音效音量：${sfxPct}%（零外部文件，即时零延迟）`);
      sfxVolLbl.append(node('strong', '', '触感音效音量'), sfxValSpan);
      const sfxVolCtrl = node('div', 'audio-vol-wrap');
      const sfxVolSlider = node('input', 'audio-vol-slider');
      sfxVolSlider.type = 'range';
      sfxVolSlider.min = '10';
      sfxVolSlider.max = '100';
      sfxVolSlider.step = '5';
      sfxVolSlider.value = String(sfxPct);
      sfxVolSlider.oninput = () => {
        const pct = Math.max(10, Math.min(100, Number(sfxVolSlider.value) || 55));
        prefs.uiSfxVolume = +(pct / 100).toFixed(2);
        sfxValSpan.textContent = `当前音效音量：${pct}%（零外部文件，即时零延迟）`;
        savePrefs();
      };
      sfxVolSlider.onchange = () => {
        if (prefs.uiSfx) uiCue('choice_arm', { force: true });
      };
      sfxVolCtrl.append(sfxVolSlider);
      sfxVolRow.append(sfxVolLbl, sfxVolCtrl);
      sfxGroup.append(sfxVolRow);

      const demoRow = node('div', 'pref-row sfx-demo-row');
      const demoLbl = node('div', 'pref-row-label');
      demoLbl.append(node('strong', '', '即时试听'), node('span', '', '轻点体验当前风格下的核心拟真声效'));
      const demoBtns = node('div', 'sfx-demo-actions');
      for (const [cueKey, cueTitle] of [['advance', '翻页'], ['choice_commit', '落印'], ['reward', '奖励']]) {
        const btn = node('button', 'btn-outline is-tiny sfx-demo-btn', cueTitle);
        btn.type = 'button';
        btn.dataset.sfxHandled = '1';
        btn.onclick = () => {
          haptic(10);
          if (!prefs.uiSfx) {
            toast('当前已静音，请先开启界面点按音效');
            return;
          }
          uiCue(cueKey, { force: true });
        };
        demoBtns.append(btn);
      }
      demoRow.append(demoLbl, demoBtns);
      sfxGroup.append(demoRow);
      pane.append(sfxGroup);

      const ambGroup = node('section', 'pref-group');
      ambGroup.append(node('h3', '', '本地背景音景'));
      ambGroup.append(
        mkSwitchRow(
          '环境背景音',
          '随昼夜/情绪自动淡入淡出循环，人声播报时自动压低背景音（Audio Ducking）',
          [[true, '开启'], [false, '静音']],
          prefs.ambientAudio,
          v => { prefs.ambientAudio = v; savePrefs(); }
        )
      );
      const volRow = node('div', 'pref-row');
      const volLbl = node('div', 'pref-row-label');
      const volPct = Math.round((Number(prefs.ambientVolume) || 0.32) * 100);
      const volValSpan = node('span', '', `当前背景音量：${volPct}%（播报人声时自动压低至约 28%）`);
      volLbl.append(node('strong', '', '氛围背景音量'), volValSpan);
      const volCtrl = node('div', 'audio-vol-wrap');
      const volSlider = node('input', 'audio-vol-slider');
      volSlider.type = 'range';
      volSlider.min = '5';
      volSlider.max = '85';
      volSlider.step = '5';
      volSlider.value = String(volPct);
      volSlider.oninput = () => {
        const pct = Math.max(5, Math.min(85, Number(volSlider.value) || 32));
        prefs.ambientVolume = +(pct / 100).toFixed(2);
        volValSpan.textContent = `当前背景音量：${pct}%（播报人声时自动压低至约 28%）`;
        savePrefs();
      };
      volCtrl.append(volSlider);
      volRow.append(volLbl, volCtrl);
      ambGroup.append(volRow);

      const ambKeys = Object.keys(audioAssets?.ambient || {});
      const ambCount = ambKeys.length;
      const ambCatSummary = Object.values(AMBIENT_CATALOG)
        .map(c => `${c.label} ${ambKeys.filter(k => c.slots.includes(ambientSlotOf(k))).length}`)
        .join(' / ');
      const ambUnknown = ambKeys.filter(k => !AMBIENT_ALL_SLOTS.includes(ambientSlotOf(k)));
      const assetRow = node('div', 'pref-row');
      const assetLbl = node('div', 'pref-row-label');
      assetLbl.append(
        node('strong', '', ambCount > 0 ? `已挂载本地背景音（${ambCount} 首）` : '等待放入本地背景音'),
        node(
          'span',
          '',
          ambCount > 0
            ? `按分类已加载：${ambCatSummary}${ambUnknown.length ? `；未识别 ${ambUnknown.length} 首（${ambUnknown.join('、')}，不会播放）` : ''}（目录：txt文件/audio/ambient/，槽位清单见该目录 README.md）`
            : '将背景音按「场景 / 心绪 / 主题 / 提示音」分子目录放入 txt文件/audio/ambient/（槽位清单见该目录 README.md，支持 .mp3/.ogg/.wav）后点刷新即刻生效。'
        )
      );
      const assetRefreshBtn = node('button', 'btn-outline', '刷新检测');
      assetRefreshBtn.type = 'button';
      assetRefreshBtn.onclick = async () => {
        haptic(8);
        assetRefreshBtn.disabled = true;
        try {
          await loadAudioAssets(true);
          const c = Object.keys(audioAssets.ambient || {}).length;
          toast(c > 0 ? `检测到 ${c} 首本地背景音景` : '暂未在 txt文件/audio/ambient/ 检测到背景音文件');
          renderWorld(true);
        } finally {
          assetRefreshBtn.disabled = false;
        }
      };
      assetRow.append(assetLbl, assetRefreshBtn);
      ambGroup.append(assetRow);
      pane.append(ambGroup);

      const greetGroup = node('section', 'pref-group');
      greetGroup.append(node('h3', '', '角色入场语音'));
      greetGroup.append(
        mkSwitchRow(
          '点开角色播放语音',
          '切入「人物羁绊」或展开立绘时按防线/堕落三阶段播报本地预录语音（剧情播报中自动礼让，20 秒内不重复）',
          [[true, '开启'], [false, '静音']],
          prefs.charGreetings,
          v => { prefs.charGreetings = v; savePrefs(); }
        )
      );
      const gVolRow = node('div', 'pref-row');
      const gVolLbl = node('div', 'pref-row-label');
      const gVolPct = Math.round((Number(prefs.charGreetingVolume) || 0.9) * 100);
      const gVolSpan = node('span', '', `当前角色语音音量：${gVolPct}%（起播时自动压低背景音）`);
      gVolLbl.append(node('strong', '', '角色语音音量'), gVolSpan);
      const gVolCtrl = node('div', 'audio-vol-wrap');
      const gVolSlider = node('input', 'audio-vol-slider');
      gVolSlider.type = 'range';
      gVolSlider.min = '20';
      gVolSlider.max = '100';
      gVolSlider.step = '5';
      gVolSlider.value = String(gVolPct);
      gVolSlider.oninput = () => {
        const pct = Math.max(20, Math.min(100, Number(gVolSlider.value) || 90));
        prefs.charGreetingVolume = +(pct / 100).toFixed(2);
        gVolSpan.textContent = `当前角色语音音量：${pct}%（起播时自动压低背景音）`;
        savePrefs();
      };
      gVolCtrl.append(gVolSlider);
      gVolRow.append(gVolLbl, gVolCtrl);
      greetGroup.append(gVolRow);

      const gMap = audioAssets?.greetings || {};
      const gNames = Object.keys(gMap).filter(k => countGreetingClips(k) > 0);
      const gTotal = countAllGreetingClips();
      const gSummary = gNames.map(k => `${k} ${countGreetingClips(k)} 条`).join(' · ');
      const gAssetRow = node('div', 'pref-row');
      const gAssetLbl = node('div', 'pref-row-label');
      gAssetLbl.append(
        node('strong', '', gTotal > 0 ? `已挂载角色入场语音（共 ${gTotal} 条）` : '等待放入角色入场语音'),
        node(
          'span',
          '',
          gTotal > 0
            ? `已加载：${gSummary}（目录：txt文件/audio/greetings/<角色名>/）`
            : '将预录音频（支持 s1_/s2_/s3_/night_ 前缀或任意 .mp3/.ogg/.wav）放入 txt文件/audio/greetings/<角色名>/ 后点刷新即刻生效。'
        )
      );
      const gRefreshBtn = node('button', 'btn-outline', '刷新检测');
      gRefreshBtn.type = 'button';
      gRefreshBtn.onclick = async () => {
        haptic(8);
        gRefreshBtn.disabled = true;
        try {
          await loadAudioAssets(true);
          const n = countAllGreetingClips();
          toast(n > 0 ? `检测到 ${n} 条角色入场语音` : '暂未在 txt文件/audio/greetings/ 检测到音频文件');
          renderWorld(true);
        } finally {
          gRefreshBtn.disabled = false;
        }
      };
      gAssetRow.append(gAssetLbl, gRefreshBtn);
      greetGroup.append(gAssetRow);
      pane.append(greetGroup);
      return pane;
    }

    // Sub-tab 4: Engine & Maintenance
    const isAgy = isAgyBridgeMode(snapshot);
    if (!agyConfigCache && !agyConfigLoading) void loadAgyConfig();
    const srvGroup = node('section', 'pref-group');
    srvGroup.append(node('h3', '', isAgy ? 'Antigravity 独立引擎与维护' : 'Operit 2 桥接与维护'));

    const curRunnerPref = ['agy', 'operit', 'auto'].includes(snapshot?.preferences?.worker_runner)
      ? snapshot.preferences.worker_runner
      : (snapshot?.bridge?.worker_runner || 'auto');
    const runnersInfo = snapshot?.bridge?.runners || {};
    const fmtRunnerState = (r, label) => {
      if (!r || !r.present) return `${label}：离线`;
      const tag = r.online ? '在线' : (r.last_error ? '异常' : (r.phase === 'paused' ? '已暂停' : '待命'));
      return `${label}：${tag}` + (r.model_id ? `(${r.model_id})` : '');
    };
    const runnerDesc = `${fmtRunnerState(runnersInfo.agy, '反重力')} · ${fmtRunnerState(runnersInfo.operit, 'Operit 2')}。锁定单端接单绝不抢单打架；自动模式优先反重力，离线/报错时自动切 Operit 2 顶上。`;
    srvGroup.append(
      mkSwitchRow(
        '接单执行通道',
        runnerDesc,
        [['agy', '仅反重力'], ['operit', 'Operit 2'], ['auto', '自动回退']],
        curRunnerPref,
        async v => {
          if (backendPrefBusy) return;
          backendPrefBusy = true;
          try {
            const res = await api('preferences', { worker_runner: v });
            if (snapshot && res) {
              if (res.preferences) snapshot.preferences = res.preferences;
              if (res.bridge) snapshot.bridge = res.bridge;
              if (typeof res.bridge_connected === 'boolean') snapshot.bridge_connected = res.bridge_connected;
              if ('bridge_model' in res) snapshot.bridge_model = res.bridge_model;
            }
            const labelMap = { agy: '仅反重力（屏蔽 Operit 2 抢单）', operit: '仅 Operit 2（反重力静默待命）', auto: '自动回退（反重力优先，离线自动切 Operit 2）' };
            toast('接单通道已切至：' + (labelMap[v] || v));
            controls();
            renderWorld(true);
          } catch (err) {
            toast('切换接单通道失败：' + (err?.message || err));
          } finally {
            backendPrefBusy = false;
          }
        }
      )
    );

    const bRow = node('div', 'pref-row');
    const bLbl = node('div', 'pref-row-label');
    const curPrimary = snapshot?.bridge_model?.model_id || agyConfigCache?.primary?.model_id || '';
    const curSettle = (agyConfigCache?.settlement?.protocol === 'antigravity'
      ? ('Antigravity/' + (agyConfigCache?.settlement?.agy_model_id || 'gemini-4-carbon-low'))
      : (agyConfigCache?.settlement?.model_id || snapshot?.bridge?.settlement_model?.model_id || ''));
    const subDesc = isAgy
      ? (curPrimary
        ? ('主模型：' + curPrimary + (curSettle ? ' · 副模型：' + curSettle : ' · 副模型待配置'))
        : '请在手机桌面点「深渊天平-一键启动」拉起 Termux 引擎')
      : (snapshot?.bridge_model ? ('当前模型：' + snapshot.bridge_model.model_id) : '请在 Operit 保持故事桥接开启');
    bLbl.append(
      node('strong', '', isAgy
        ? (snapshot?.bridge_connected ? 'Antigravity 引擎已就绪' : 'Antigravity 引擎未连接')
        : (snapshot?.bridge_connected ? 'Operit 桥接已就绪' : 'Operit 桥接未连接')),
      node('span', '', subDesc)
    );
    const dot = node('span', 'status-beacon' + (snapshot?.bridge_connected ? ' is-online' : ''));
    bRow.append(bLbl, dot);
    srvGroup.append(bRow);

    if (isAgy) {
      const qSummary = buildQuotaSummaryLine(snapshot);
      const qRow = node('div', 'pref-row agy-quota-summary-row');
      const qLbl = node('div', 'pref-row-label');
      qLbl.append(
        node('strong', '', 'Antigravity 官方额度'),
        node('span', 'agy-quota-summary-val' + (qSummary.tone ? (' is-' + qSummary.tone) : ''), qSummary.text)
      );
      const qBtn = node('button', 'btn-outline compact-btn agy-quota-summary-btn', '查看详情');
      qBtn.type = 'button';
      qBtn.onclick = () => {
        haptic(8);
        $('worldDialog').close();
        openConnectionDialog({ focusQuota: true });
      };
      qRow.append(qLbl, qBtn);
      srvGroup.append(qRow);
    }

    const btnGrid = node('div', 'world-actions');
    btnGrid.style.padding = '0';

    const syncBtn = node('button', 'btn-outline', '同步最新存档');
    syncBtn.type = 'button';
    syncBtn.onclick = async () => { haptic(8); await restore(); toast('已同步最新进度'); };

    const diagBtn = node('button', 'btn-outline', isAgy ? '引擎与模型设置' : '桥接控制与诊断');
    diagBtn.type = 'button';
    diagBtn.onclick = () => {
      haptic(8);
      $('worldDialog').close();
      openConnectionDialog();
    };

    const voiceLink = node('a', 'btn-outline', '打开声学工坊');
    voiceLink.href = '/admin';
    voiceLink.target = '_blank';
    voiceLink.rel = 'noopener';

    btnGrid.append(syncBtn, diagBtn, voiceLink);
    srvGroup.append(btnGrid);
    pane.append(srvGroup);

    return pane;
  }

  function worldSigFor(w) {
    return JSON.stringify({
      tab: activeHubTab,
      bagSub: activeBagSubTab,
      bagHeldCat: activeBagHeldCat,
      ksOwner: activeKeepsakeOwner,
      ksConfirm: keepsakeConfirmDiscardId,
      shopShelf: activeShopShelf,
      shopCat: activeShopCat,
      shopFilter: activeShopFilter,
      sysSub: activeSystemSubTab,
      char: selectedChar,
      place: selectedMapPlace,
      prefs,
      canDecide: canDecide(),
      canTransact: canTransactDeterministic(),
      resting: resting(),
      shopBusy,
      shopLoading,
      shopError,
      wardrobeBusy,
      wardrobeSlot: wardrobeSelectedSlot,
      shopForgeOpen: Boolean(shopForgeState.open),
      shopForgeBusy: Boolean(shopForgeState.busy),
      shopForgeDraftId: shopForgeState.draft?.draft_id || '',
      shopForgeErr: shopForgeState.error || '',
      shopForgeCommit: shopForgeState.committingIdx,
      shopForgeKind: shopForgeState.itemKind || 'auto',
      shopForgeHero: shopForgeState.targetHeroine || '',
      bagPickerState,
      shopRev: shopCatalog?.revision || '',
      shopCount: shopCatalog?.items?.length || 0,
      voiceSig: voiceConfigCache ? voiceRoutingSig(voiceConfigCache) : activeVoiceTier,
      bridge: (activeHubTab === 'system' && activeSystemSubTab === 'bridge') ? snapshot?.bridge_connected : null,
      model: (activeHubTab === 'system' && activeSystemSubTab === 'bridge') ? snapshot?.bridge_model?.model_id : null,
      workerRunner: (activeHubTab === 'system' && activeSystemSubTab === 'bridge') ? (snapshot?.preferences?.worker_runner || snapshot?.bridge?.worker_runner || 'auto') : null,
      activeRunner: (activeHubTab === 'system' && activeSystemSubTab === 'bridge') ? (snapshot?.bridge?.active_runner || '') : null,
      runners: (activeHubTab === 'system' && activeSystemSubTab === 'bridge') ? (snapshot?.bridge?.runners || null) : null,
      quota: (activeHubTab === 'system' && activeSystemSubTab === 'bridge') ? (snapshot?.bridge?.quota || null) : null,
      w: w ? {
        loc: w.location,
        weekday: w.weekday,
        cast: w.cast,
        presence: w.presence,
        panels: w.panels,
        items: w.items,
        deployed_items: w.deployed_items,
        delivered_items: w.delivered_items,
        buffs: w.buffs, growth: w.growth, relation: w.relation_options, skills: w.host_skills,
        auras: [w.effective_auras, w.suspended_auras, w.host_buffs, w.zone_buffs, w.just_expired_buffs],
        receipt: snapshot?.settlement?.request_id, refund: snapshot?.task?.refund,
        vigilance: w.vigilance,
        intel: w.intel,
        tasks: w.tasks,
        shop_state: w.shop_state,
        interaction: w.interaction,
        prog: w.progression,
        micro_states: w.micro_states,
        physiology: w.physiology,
        intimate: w.intimate,
        host_charm_tier: w.host_charm_tier,
        visual_assets: w.visual_assets
      } : null
    });
  }

  function renderWorld(force = false) {
    const dlg = $('worldDialog');
    if (!force && !dlg.open) return;
    const box = $('worldContent');
    if (!force && box) {
      const ae = document.activeElement;
      if (ae && box.contains(ae) && (ae.tagName === 'INPUT' || ae.tagName === 'TEXTAREA' || ae.tagName === 'SELECT')) {
        return;
      }
    }
    const w = snapshot?.world;
    const sig = worldSigFor(w);
    if (!force && sig === worldSignature) return;
    worldSignature = sig;
    const prevTab = box.dataset.renderedTab || '';
    const prevScroll = prevTab === activeHubTab ? box.scrollTop : 0;
    box.dataset.renderedTab = activeHubTab;

    document.querySelectorAll('#worldTabs .hub-tab').forEach(b => {
      b.setAttribute('aria-selected', String(b.dataset.tab === activeHubTab));
    });
    syncTabRailIndicator($('worldTabs'));
    syncDockHubActive();
    const tabTitles = { host: '主角档案', roster: '人物羁绊', map: '城市坐标', bag: '委托与行囊', shop: '系统商城', system: '系统设定' };
    $('worldHeading').textContent = tabTitles[activeHubTab] || '档案中心';
    $('worldDangerFooter').hidden = activeHubTab !== 'system';

    box.replaceChildren();
    if (!w) {
      box.append(node('p', 'muted', '正在读取当前存档数据……'));
      return;
    }

    const panels = parsePanels(w.panels);
    if (activeHubTab === 'host') box.append(renderHostTab(w, panels));
    else if (activeHubTab === 'roster') box.append(renderRosterTab(w, panels));
    else if (activeHubTab === 'map') box.append(renderMapTab(w));
    else if (activeHubTab === 'bag') box.append(renderBagTab(w, panels));
    else if (activeHubTab === 'shop') box.append(renderShopTab(w, panels));
    else box.append(renderSystemTab());

    box.scrollTop = prevTab === activeHubTab ? prevScroll : 0;
  }

  function openHub(tab = 'host', charName = '', opts = {}) {
    const dlg = $('worldDialog');
    cancelSheetClosing(dlg);
    const wasOpen = Boolean(dlg?.open);
    const prevTab = activeHubTab;
    const prevChar = selectedChar;
    haptic(8);
    uiCue(wasOpen ? 'tab' : 'sheet_open');
    if (!opts?.preserveShopContext) leaveWardrobeShop();
    activeHubTab = tab;
    if (charName) selectedChar = charName;
    worldSignature = '';
    if (tab === 'shop') void loadShop(false, { silentStart: true });
    renderWorld(true);
    if (!wasOpen && dlg) openSheetDialog(dlg);
    syncDockHubActive();
    requestAnimationFrame(() => syncTabRailIndicator($('worldTabs'), { instant: !wasOpen }));
    if (tab === 'roster') {
      if (!wasOpen || prevTab !== 'roster' || prevChar !== selectedChar) {
        if (prevChar && prevChar !== selectedChar) stopCharGreeting();
        playCharGreeting(selectedChar, { manual: false });
      }
    } else {
      stopCharGreeting();
    }
  }

  function openConnectionDialog(opts = {}) {
    $('connectionText').textContent = JSON.stringify({
      origin: location.origin,
      revision: snapshot?.revision,
      save_epoch: snapshot?.save_epoch,
      playback: snapshot?.playback,
      task: snapshot?.task,
      bridge: snapshot?.bridge,
      model: snapshot?.bridge_model
    }, null, 2);
    if ($('agySettleTestResult')) {
      $('agySettleTestResult').textContent = '';
      $('agySettleTestResult').classList.remove('is-ok', 'is-err');
    }
    if ($('agySettleApiKey')) {
      $('agySettleApiKey').value = '';
      $('agySettleApiKey').classList.add('is-masked');
      if ($('agyToggleKeyVis')) $('agyToggleKeyVis').textContent = '显示';
    }
    agyQuotaBodySig = '';
    controls();
    openSheetDialog($('connectionDialog'));
    void loadAgyConfig(true);
    if (opts && opts.focusQuota) {
      requestAnimationFrame(() => {
        const card = $('agyQuotaCard');
        if (card && !card.hidden) {
          card.scrollIntoView({ behavior: reducedMotion() ? 'instant' : 'smooth', block: 'start' });
          card.classList.remove('is-spotlight');
          void card.offsetWidth;
          card.classList.add('is-spotlight');
          setTimeout(() => card.classList.remove('is-spotlight'), 1300);
        }
      });
    }
  }

  function latest(instant = false) {
    const el = $('stream');
    el.scrollTo({ top: el.scrollHeight, behavior: (instant || reducedMotion()) ? 'instant' : 'smooth' });
    $('jump').hidden = true;
    requestAnimationFrame(() => {
      applyReadingFocus();
      schedulePlateParallax();
    });
  }

  function options(id, items) {
    const el = $(id);
    if (!el) return;
    const sig = items.map(([v, l]) => String(v) + '\x1f' + String(l)).join('\x1e');
    if (el.dataset.optSig === sig) return;
    el.dataset.optSig = sig;
    const old = el.value;
    el.replaceChildren(...items.map(([v, l]) => {
      const o = node('option', '', l);
      o.value = v;
      return o;
    }));
    if (items.some(([v]) => v === old)) el.value = old;
  }

  function renderMoveChips(places) {
    const box = $('moveCards');
    if (!box) return;
    const w = snapshot?.world;
    const cur = $('destination').value;
    const castHere = (w?.cast || []).filter(c => c && c !== '徐志北');
    const comps = normalizeMoveCompanions(selectedMoveCompanions, w);
    const sig = cur + '|' + places.join('\x1e') + '|cast:' + castHere.join(',') + '|comp:' + comps.join(',');
    if (box.dataset.chipSig === sig) return;
    box.dataset.chipSig = sig;
    box.replaceChildren();
    for (const place of places) {
      const btn = node('button', 'place-chip', place);
      btn.type = 'button';
      btn.setAttribute('aria-pressed', String(place === cur));
      btn.onclick = () => {
        haptic(8);
        $('destination').value = place;
        box.dataset.chipSig = place + '|' + places.join('\x1e') + '|cast:' + castHere.join(',') + '|comp:' + comps.join(',');
        box.querySelectorAll('.place-chip').forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
        controls();
      };
      box.append(btn);
    }
    const compRow = buildMoveCompanionRow(w);
    if (compRow) box.append(compRow);
  }

  function renderHistoryDialog() {
    document.querySelectorAll('#historyFilters .filter-pill').forEach(b => {
      b.setAttribute('aria-pressed', String(b.dataset.filter === historyFilter));
    });
    const list = timeline(historyFilter, { includePlates: false, inHistory: true });
    if (list.length) {
      $('historyList').replaceChildren(...list);
    } else {
      const emp = node('div', 'empty-card');
      emp.append(icon('scroll'), node('p', '', '当前筛选条件下暂无剧情记录'));
      $('historyList').replaceChildren(emp);
    }
  }

  function syncPreviewChrome(existingEl, freshEl) {
    if (!existingEl || !freshEl || existingEl === freshEl) return;
    const prevMsgId = existingEl.dataset?.messageId || '';
    const wasPreview = Boolean(existingEl.classList && existingEl.classList.contains('is-preview'));
    if (freshEl.dataset?.renderKey) existingEl.dataset.renderKey = freshEl.dataset.renderKey;
    if (freshEl.dataset?.messageId) existingEl.dataset.messageId = freshEl.dataset.messageId;
    if (freshEl.dataset?.msgTextSig) existingEl.dataset.msgTextSig = freshEl.dataset.msgTextSig;
    const wantPreview = !!(freshEl.classList && freshEl.classList.contains('is-preview'));
    if (existingEl.classList) existingEl.classList.toggle('is-preview', wantPreview);
    const oldTag = existingEl.querySelector ? existingEl.querySelector('.stream-preview-tag') : null;
    const newTag = freshEl.querySelector ? freshEl.querySelector('.stream-preview-tag') : null;
    if (oldTag && !newTag) {
      if (typeof oldTag.remove === 'function') oldTag.remove();
    } else if (oldTag && newTag) {
      if (oldTag.textContent !== newTag.textContent) oldTag.textContent = newTag.textContent;
    } else if (!oldTag && newTag) {
      const host = existingEl.querySelector
        ? (existingEl.querySelector('.message-heading') || existingEl.querySelector('.narration-mark'))
        : null;
      if (host && typeof host.append === 'function') host.append(newTag);
    }
    const nextMsgId = existingEl.dataset?.messageId || '';
    if (wasPreview && !wantPreview) {
      const oldActions = existingEl.querySelector ? existingEl.querySelector('.msg-head-actions') : null;
      const newActions = freshEl.querySelector ? freshEl.querySelector('.msg-head-actions') : null;
      if (oldActions && newActions && typeof oldActions.replaceWith === 'function') {
        oldActions.replaceWith(newActions);
      } else if (!oldActions && newActions) {
        const host = existingEl.querySelector
          ? (existingEl.querySelector('.message-heading') || existingEl.querySelector('.narration-mark'))
          : null;
        if (host && typeof host.append === 'function') host.append(newActions);
      } else if (oldActions && !newActions && typeof oldActions.remove === 'function') {
        oldActions.remove();
      }
      if (prevMsgId && nextMsgId && prevMsgId !== nextMsgId) {
        if (speakingMessageId === prevMsgId) {
          speakingMessageId = nextMsgId;
          updateSpeakingUI();
        }
        if (audioMessage && audioMessage.id === prevMsgId) {
          audioMessage.id = nextMsgId;
        }
      }
    }
  }

  function patchMessageTimeline(container, nextNodes) {
    if (!container) return;
    const oldChildren = Array.from(container.children || []);
    const oldLen = oldChildren.length;

    // Fast path: pure append onto unchanged prefix (zero detachment, zero reflow of existing nodes)
    if (oldLen > 0 && nextNodes.length >= oldLen) {
      let prefixMatches = true;
      for (let i = 0; i < oldLen; i++) {
        const ok = oldChildren[i]?.dataset?.renderKey;
        const nk = nextNodes[i]?.dataset?.renderKey;
        if (!ok || ok !== nk) { prefixMatches = false; break; }
      }
      if (prefixMatches) {
        syncPreviewChrome(oldChildren[oldLen - 1], nextNodes[oldLen - 1]);
        for (let i = oldLen; i < nextNodes.length; i++) {
          const item = nextNodes[i];
          if (item?.classList?.contains('msg')) item.classList.add('is-fresh-enter');
          container.append(item);
          if (item?.classList?.contains('cinema-plate')) observePlateElement(item);
        }
        return;
      }
    }

    const wasEmpty = oldLen === 0;
    const byKey = new Map();
    const previewByText = new Map();
    for (const child of oldChildren) {
      const k = child?.dataset?.renderKey;
      if (k) byKey.set(k, child);
      if (child?.classList?.contains('is-preview') && child?.dataset?.msgTextSig && !previewByText.has(child.dataset.msgTextSig)) {
        previewByText.set(child.dataset.msgTextSig, child);
      }
    }

    const resolved = [];
    const kept = new Set();
    for (const cand of nextNodes) {
      const k = cand?.dataset?.renderKey || '';
      const sig = cand?.dataset?.msgTextSig || '';
      if (k && byKey.has(k)) {
        const existing = byKey.get(k);
        byKey.delete(k);
        syncPreviewChrome(existing, cand);
        kept.add(existing);
        resolved.push(existing);
      } else if (sig && !cand?.classList?.contains('is-preview') && previewByText.has(sig)) {
        const morphed = previewByText.get(sig);
        previewByText.delete(sig);
        if (morphed.dataset?.renderKey) byKey.delete(morphed.dataset.renderKey);
        syncPreviewChrome(morphed, cand);
        kept.add(morphed);
        resolved.push(morphed);
      } else {
        if (!wasEmpty && cand?.classList?.contains('msg')) cand.classList.add('is-fresh-enter');
        resolved.push(cand);
      }
    }

    if (typeof container.removeChild === 'function') {
      for (const old of oldChildren) {
        if (!kept.has(old)) {
          if (old?.classList?.contains('cinema-plate')) unobservePlateElement(old);
          container.removeChild(old);
        }
      }
      for (let i = 0; i < resolved.length; i++) {
        const want = resolved[i];
        const cur = container.children[i] || null;
        if (cur !== want) container.insertBefore(want, cur);
        if (want?.classList?.contains('cinema-plate')) observePlateElement(want);
      }
    } else {
      container.replaceChildren(...resolved);
      for (const want of resolved) {
        if (want?.classList?.contains('cinema-plate')) observePlateElement(want);
      }
    }
  }

  const PROLOGUE_WORLD_SEEN_KEY = 'abyss.prologue.world_seen.v1';
  const PROLOGUE_REQ_SEEN_PREFIX = 'abyss.prologue.req_seen.';
  let prologueFolioSlide = 0;
  let prologueFolioReqId = '';
  let prologueFolioManual = false;

  function hasSeenWorldPrologue() {
    try { return localStorage.getItem(PROLOGUE_WORLD_SEEN_KEY) === '1'; } catch (_) { return false; }
  }
  function markWorldPrologueSeen() {
    try { localStorage.setItem(PROLOGUE_WORLD_SEEN_KEY, '1'); } catch (_) {}
  }
  function hasSeenPrologueReq(reqId) {
    if (!reqId) return false;
    try { return localStorage.getItem(PROLOGUE_REQ_SEEN_PREFIX + reqId) === '1'; } catch (_) { return false; }
  }
  function markPrologueReqSeen(reqId) {
    if (!reqId) return;
    try { localStorage.setItem(PROLOGUE_REQ_SEEN_PREFIX + reqId, '1'); } catch (_) {}
  }

  function buildPrologueFolioSlides(w) {
    const pro = w?.prologue || {};
    const loc = w?.location || '徐家主宅';
    const subLoc = pro.sub_location || w?.intimate?.sub_location || '';
    const clk = w?.progression?.runtime?.clock;
    const weekday = pro.weekday || w?.weekday || '';
    const timeStr = clk?.time || '';
    const whenWhere = [weekday && timeStr ? `${weekday} ${timeStr}` : (weekday || timeStr), loc, subLoc && subLoc !== loc ? subLoc : '']
      .filter(Boolean).join(' · ');

    const castHere = (Array.isArray(w?.intimate?.present_actors) && w.intimate.present_actors.length)
      ? w.intimate.present_actors
      : (Array.isArray(w?.cast) ? w.cast : []);
    const presentNames = castHere.filter(n => n && n !== '徐志北');
    const castDesc = presentNames.length === 1
      ? (() => {
        const who = presentNames[0];
        const m = CHAR_META[who] || {};
        return `门后之人：${who}（${m.relation || '登场人物'}${m.role ? ' · ' + m.role : ''}）`;
      })()
      : presentNames.length > 1
        ? ('同席之人：' + presentNames.map(who => `${CHAR_META[who]?.shortBadge || ''}${who}`).join(' · '))
        : '推开这扇门，今夜的故事正候你落笔。';

    return [
      {
        seal: '遗',
        kicker: '卷首 · 其一 · 遗嘱与最后一年',
        title: '你叫徐志北，今年二十岁',
        text: '你是徐氏豪门唯一的亲生独子。亡父留在瑞士的不可撤销遗嘱写明：满二十一岁通过审核，千亿商业帝国终将归你——如今，只剩最后一年。'
      },
      {
        seal: '壳',
        kicker: '卷首 · 其二 · 十二年冷壳',
        title: '宅中无人看透你的藏锋',
        text: '自八岁起，亲生母亲沈知韫冷落了你整整十二年。她以代掌董事长之姿独撑徐家，收养的大哥徐承邺、二姐徐念薇被推在台前；人人都当你是混日子的庸常少爷——没人知道，你从不在乎那顶皇冠，只想亲手撕碎她「为你好」的冰冷外壳。'
      },
      {
        seal: '幕',
        kicker: '卷首 · 其三 · 今夜帷幕',
        title: pro.title || '幕启 · 推门入戏',
        text: '台面波澜暗涌，门内香气已近。今夜你想扮弱试探、借势周旋，还是步步逼近——每一句落笔，皆由你定夺。',
        sceneMeta: {
          whenWhere: whenWhere || loc,
          castDesc,
          firstGlance: presentNames.length === 1
            ? (CHAR_META[presentNames[0]]?.firstGlance || '')
            : (presentNames.length === 2
              ? '双姝同场暗流交锋，一言一动皆是局势分水岭。'
              : '三美同席的豪门家宴，暗流藏于温热茶雾之间。')
        }
      }
    ];
  }

  function renderPrologueFolio() {
    const folio = $('prologueFolio');
    if (!folio || folio.hidden) return;
    const slides = buildPrologueFolioSlides(snapshot?.world);
    const idx = Math.max(0, Math.min(slides.length - 1, prologueFolioSlide));
    prologueFolioSlide = idx;
    const s = slides[idx];

    if ($('prologueFolioSeal')) $('prologueFolioSeal').textContent = s.seal || '徐';
    if ($('prologueFolioKicker')) $('prologueFolioKicker').textContent = s.kicker;
    if ($('prologueFolioTitle')) $('prologueFolioTitle').textContent = s.title;
    if ($('prologueFolioText')) $('prologueFolioText').textContent = s.text;

    const sceneCard = $('prologueFolioSceneCard');
    if (sceneCard) {
      sceneCard.replaceChildren();
      if (s.sceneMeta) {
        sceneCard.hidden = false;
        sceneCard.append(
          node('div', 'folio-scene-where', s.sceneMeta.whenWhere),
          node('div', 'folio-scene-cast', s.sceneMeta.castDesc)
        );
        if (s.sceneMeta.firstGlance) {
          sceneCard.append(node('div', 'folio-scene-glance', s.sceneMeta.firstGlance));
        }
      } else {
        sceneCard.hidden = true;
      }
    }

    const dots = $('prologueFolioDots');
    if (dots) {
      dots.querySelectorAll('.folio-dot').forEach((d, i) => {
        d.classList.toggle('is-active', i === idx);
        d.classList.toggle('is-done', i < idx);
      });
    }

    const prevBtn = $('prologueFolioPrev');
    if (prevBtn) prevBtn.hidden = idx === 0;
    const nextBtn = $('prologueFolioNext');
    if (nextBtn) {
      nextBtn.textContent = idx < slides.length - 1
        ? `轻触继续 · ${idx + 1} / ${slides.length}`
        : '推门入戏';
    }
    const links = $('prologueFolioLinks');
    if (links) links.hidden = idx < slides.length - 1;

    const bodyEl = $('prologueFolioBody');
    if (bodyEl) {
      bodyEl.classList.remove('is-stepping');
      void bodyEl.offsetWidth;
      bodyEl.classList.add('is-stepping');
    }
  }

  function openPrologueFolio(startSlide = 0, { manual = false } = {}) {
    const folio = $('prologueFolio');
    if (!folio) return;
    closeLorePopover();
    prologueFolioManual = Boolean(manual);
    prologueFolioReqId = String(snapshot?.world?.prologue?.request_id || '');
    prologueFolioSlide = Math.max(0, Math.min(2, Number(startSlide) || 0));
    folio.hidden = false;
    document.body.classList.add('has-prologue-folio');
    renderPrologueFolio();
  }

  function closePrologueFolio({ revealFirst = false } = {}) {
    const folio = $('prologueFolio');
    if (!folio || folio.hidden) return;
    folio.hidden = true;
    document.body.classList.remove('has-prologue-folio');
    markWorldPrologueSeen();
    const reqId = prologueFolioReqId || String(snapshot?.world?.prologue?.request_id || '');
    if (reqId) markPrologueReqSeen(reqId);
    prologueFolioManual = false;
    if (revealFirst) {
      const p = snapshot?.playback;
      if (p?.segment_id && !p.completed && Number(p.revealed || 0) === 0 && !progressing && !baseBlocked()) {
        setTimeout(() => { void advance(); }, 90);
      }
    }
  }

  function maybeAutoOpenPrologueFolio() {
    const folio = $('prologueFolio');
    if (!folio || !folio.hidden) return;
    const w = snapshot?.world;
    const p = snapshot?.playback;
    if (!w || !p?.segment_id) return;
    const actions = Number(w?.interaction?.actions ?? 0);
    const revealed = Number(p?.revealed ?? 0);
    const reqId = String(w?.prologue?.request_id || '');
    if (actions > 0 || revealed > 0 || !reqId) return;
    if (hasSeenPrologueReq(reqId)) return;
    if (hasPreviewNodes() || active()) return;
    // Returning player who rerolled blindbox jumps straight to Screen 3 ("今夜帷幕"); fresh player reads 1 -> 2 -> 3
    const startIdx = hasSeenWorldPrologue() ? 2 : 0;
    openPrologueFolio(startIdx, { manual: false });
  }

  function collectCurrentSceneRelevantChars(w) {
    const seen = new Set();
    const list = [];
    const pushChar = (name, sourceTag) => {
      if (!name || name === '徐志北' || seen.has(name) || !CHAR_META[name]) return;
      seen.add(name);
      list.push({ name, sourceTag });
    };
    const stageCtx = getActiveStageContext(w);
    const imCast = stageCtx.isTransitional
      ? stageCtx.cast
      : (Array.isArray(w?.intimate?.present_actors) && w.intimate.present_actors.length
        ? w.intimate.present_actors : stageCtx.cast);
    for (const c of imCast) pushChar(c, '此刻同场');

    // Scan latest committed turn for mentioned offstage family members (Active Time Lore style)
    const latestTurn = history.length ? history[history.length - 1] : null;
    if (latestTurn) {
      const blob = [
        String(latestTurn.input || ''),
        ...(latestTurn.messages || []).map(m => String(m?.text || '')),
        ...((latestTurn.decision?.options || []).map(o => String(o?.text || '')))
      ].join('\n');
      const mentionPatterns = [
        ['沈知韫', /沈知韫|沈董|母亲|婆婆|(?<![姐大])妈/],
        ['苏婉青', /苏婉青|婉青|嫂子|大嫂|少奶奶/],
        ['徐念薇', /徐念薇|念薇|二姐|姐姐/],
        ['徐承邺', /徐承邺|承邺|大哥|养兄/]
      ];
      for (const [who, rx] of mentionPatterns) {
        if (rx.test(blob)) pushChar(who, '本幕提及');
      }
    }
    return list;
  }

  function renderSceneBriefDialog(w) {
    const body = $('sceneBriefBody');
    if (!body || !w) return;
    body.replaceChildren();
    const unlocked = getUnlockedSecretSet(w);
    const stageCtx = getActiveStageContext(w);
    const clk = w?.progression?.runtime?.clock;
    const whenStr = [clk ? formatGameClock(clk, w?.weekday || '') : (w?.weekday || ''), stageCtx.location || '', stageCtx.moved ? '' : (w?.intimate?.sub_location || '')]
      .filter((v, i, arr) => v && arr.indexOf(v) === i).join(' · ');

    // 1. Protagonist Premise Card
    const hostCard = node('section', 'atl-card is-host');
    const hostHead = node('div', 'atl-card-head');
    hostHead.append(
      node('strong', '', '你 · 徐志北（20岁 · 徐家亲生独子）'),
      node('span', 'atl-tag is-gold', '审核余 1 年')
    );
    hostCard.append(
      hostHead,
      node('p', 'atl-where', whenStr || '徐家主宅'),
      node('p', 'atl-desc', '亡父瑞士不可撤销遗嘱写明你满 21 岁通过审核即可继承家业；母亲沈知韫冷落你十二年并收养兄姐挡在台前，而你藏锋示弱，只想撕碎她的冰冷外壳。')
    );
    const hostActs = node('div', 'atl-card-actions');
    const replayBtn = node('button', 'text-link-btn', '重温 3 屏卷首序言');
    replayBtn.type = 'button';
    replayBtn.onclick = () => {
      haptic(8);
      $('sceneBriefDialog')?.close();
      openPrologueFolio(0, { manual: true });
    };
    const graphBtn = node('button', 'text-link-btn', '查看徐家五人关系图谱 →');
    graphBtn.type = 'button';
    graphBtn.onclick = () => {
      haptic(8);
      familyGraphOpen = true;
      $('sceneBriefDialog')?.close();
      openHub('roster');
    };
    hostActs.append(replayBtn, graphBtn);
    hostCard.append(hostActs);
    body.append(hostCard);

    // 1.5 Active Immersive Aura Traces & Scene Status (Unified Theatrical Note Cards)
    const activeBuffs = sortStageBuffs(collectActiveStageBuffs(w, stageCtx, primaryPortraitHero(w)));
    const expiredBuffs = visibleExpired(w,stageCtx);
    const buffSecTitle = node('div', 'atl-section-title');
    buffSecTitle.append(
      node('strong', '', '此刻态息 · 场间余韵'),
      node('span', 'muted', activeBuffs.length ? `暗蕴 ${activeBuffs.length} 缕余韵` : '此刻风平浪静')
    );
    body.append(buffSecTitle);
    if (activeBuffs.length || expiredBuffs.length) {
      const buffList = node('div', 'atl-buff-list');
      for (const b of activeBuffs) {
        const grp = classifyGalBuffGroup(b);
        const domCls = auraDomainClass(b);
        const isExp = Number.isFinite(b.turns) && b.turns <= 1;
        const bRow = node('div', 'atl-buff-row ' + (b.tone || '') + ' ' + domCls + (isExp ? ' is-expiring' : ''));
        const headRow = node('div', 'atl-buff-head');
        const cleanTitle = stripAuraSymbols(b.shortTitle || b.label);
        const titleEl = node('strong', '', cleanTitle);
        if (b.speaker && !cleanTitle.includes(b.speaker.slice(-2))) {
          titleEl.append(node('em', 'atl-buff-who', b.speaker));
        }
        headRow.append(titleEl);
        const durLbl = formatAuraDuration(b, grp);
        if (durLbl) headRow.append(node('span', 'atl-buff-dur', durLbl));
        bRow.append(headRow);
        if (b.detail) bRow.append(node('p', 'atl-buff-desc', b.detail));
        buffList.append(bRow);
      }
      for (const eb of expiredBuffs.slice(0, 4)) {
        const whoLbl = eb.target || (eb.scope === 'host' ? '你' : '本室');
        const eRow = node('div', 'atl-buff-row is-expired');
        const headRow = node('div', 'atl-buff-head');
        const titleEl = node('strong', '', stripAuraSymbols(eb.name));
        if (whoLbl) titleEl.append(node('em', 'atl-buff-who', whoLbl));
        headRow.append(titleEl, node('span', 'atl-buff-dur', '方才散去'));
        eRow.append(headRow);
        if (eb.effect) eRow.append(node('p', 'atl-buff-desc', eb.effect));
        buffList.append(eRow);
      }
      body.append(buffList);
    } else {
      body.append(node('div', 'atl-buff-empty', '此刻风平浪静，场间暂无格外暗涌或余韵。'));
    }

    // 2. Relevant Characters for THIS Scene (In-Scene + Mentioned)
    const relChars = collectCurrentSceneRelevantChars(w);
    const secTitle = node('div', 'atl-section-title');
    secTitle.append(
      node('strong', '', '本幕相关人物'),
      node('span', 'muted', relChars.length ? `共 ${relChars.length} 位 · 仅展示已公开与已揭破信息` : '此刻独处，可在下方查看全员图谱')
    );
    body.append(secTitle);

    for (const { name, sourceTag } of relChars) {
      const m = CHAR_META[name] || {};
      const card = node('article', 'atl-card');
      const row = node('div', 'atl-char-row');
      if (hasCharacterPortrait(name)) {
        const av = node('img', 'atl-avatar');
        av.src = withThumb(image(name, 'into.png'), 'avatar');
        av.alt = '';
        av.loading = 'lazy';
        av.decoding = 'async';
        row.append(av);
      } else {
        row.append(node('span', 'atl-seal', name.slice(0, 1)));
      }
      const info = node('div', 'atl-char-info');
      const head = node('div', 'atl-card-head');
      head.append(
        node('strong', '', `${name} · ${m.relation || ''}`),
        node('span', 'atl-tag ' + (sourceTag === '此刻同场' ? 'is-here' : 'is-ref'), sourceTag)
      );
      const locInfo = w?.presence?.[name]?.location || (name === '徐承邺' ? (w?.vigilance?.position || '外地') : '');
      info.append(
        head,
        node('div', 'atl-sub', [m.role, locInfo ? ('所在：' + locInfo) : ''].filter(Boolean).join(' · '))
      );
      if (PEOPLE.includes(name)) {
        const eqBrief = collectHeroineEquippedWardrobe(w, name);
        if (eqBrief.length) {
          const wLine = eqBrief.map(e => {
            const sl = WARDROBE_SLOT_LABELS[e.slot] || e.slot;
            const st = e.state && e.state !== 'intact' ? `(${WARDROBE_STATE_LABELS[e.state] || e.state})` : '';
            return `${sl}·${e.item.name}${st}`;
          }).join(' / ');
          info.append(node('div', 'atl-wardrobe-line', '此刻穿着：' + wLine));
        }
      }
      row.append(info);
      card.append(row);
      if (m.dossierLine) card.append(node('p', 'atl-desc', m.dossierLine));
      if (m.secretKey && m.secretReveal && unlocked.has(m.secretKey)) {
        const sec = node('div', 'atl-secret');
        sec.append(node('span', 'atl-secret-tag', '✦ 已揭破暗线'), node('p', '', m.secretReveal));
        card.append(sec);
      }
      const jump = node('button', 'atl-jump-btn', `打开 ${name} 详细档案与立绘 →`);
      jump.type = 'button';
      jump.onclick = () => {
        haptic(8);
        $('sceneBriefDialog')?.close();
        openHub('roster', name);
      };
      card.append(jump);
      body.append(card);
    }
  }

  function openSceneBriefDialog() {
    const dlg = $('sceneBriefDialog');
    if (!dlg || !snapshot?.world) return;
    closeLorePopover();
    haptic(8);
    uiCue('sheet_open');
    renderSceneBriefDialog(snapshot.world);
    openSheetDialog(dlg);
  }

  function renderSceneAtmospherePills(w) {
    const host = $('sceneAtmospherePills');
    if (!host) return;
    if (!w || typeof w !== 'object') {
      host.hidden = true;
      host.replaceChildren();
      renderStreamAuraRibbon(null);
      return;
    }
    const stageCtx = getActiveStageContext(w);
    const im = (!stageCtx.moved && w.intimate && typeof w.intimate === 'object') ? w.intimate : {};
    const privLabel = PRIVACY_LABELS[im.privacy] || '';
    const subLoc = im.sub_location || '';
    const envBits = [];
    if (privLabel) envBits.push(privLabel);
    if (subLoc && subLoc !== stageCtx.location) envBits.push(subLoc);
    else if (!privLabel && stageCtx.location) envBits.push(stageCtx.location);
    if (!envBits.length) envBits.push('此刻现场');

    let envTone = 'is-calm';
    let envWhisper = '';
    if (im.scene_active) {
      envTone = 'is-intimate';
      const beat = Math.max(1, Number(im.session_beats) || 1);
      envWhisper = `慢燃第${beat}拍`;
    } else if (im.privacy === 'thin_wall' || im.privacy === 'under_cover') {
      const noise = Number(im.noise_risk) || 0;
      envTone = noise >= 40 ? 'is-alert' : 'is-hush';
      if (noise >= 40) envWhisper = `声息渐近`;
    } else if (im.privacy === 'locked_private' || im.privacy === 'private') {
      envTone = 'is-private';
    }

    const modeSig = prefs.stageMode || 'galgame';
    const envText = envBits.join(' · ');
    const sig = ['RB2', envTone, envText, envWhisper, modeSig].join('|');
    if (host.dataset.sig !== sig) {
      host.dataset.sig = sig;
      const envBtn = node('button', 'scene-ribbon-env ' + envTone);
      envBtn.type = 'button';
      envBtn.setAttribute('aria-label', '查看本幕局势与人物速览');
      envBtn.append(
        node('span', 'scene-env-dot', ''),
        node('span', 'scene-env-text', envText)
      );
      if (envWhisper) {
        envBtn.append(node('span', 'scene-env-whisper', envWhisper));
      }
      envBtn.onclick = ev => {
        ev.stopPropagation();
        openSceneBriefDialog();
      };

      const actWrap = node('div', 'scene-ribbon-actions');
      const briefBtn = node('button', 'scene-ribbon-link', '局势');
      briefBtn.type = 'button';
      briefBtn.setAttribute('aria-label', '查看本幕局势与相关人物');
      briefBtn.onclick = ev => {
        ev.stopPropagation();
        openSceneBriefDialog();
      };
      actWrap.append(briefBtn);

      if (modeSig === 'stream') {
        actWrap.append(node('span', 'scene-ribbon-sep', ''));
        const galBtn = node('button', 'scene-ribbon-link is-stage-switch', '焦点舞台');
        galBtn.type = 'button';
        galBtn.setAttribute('aria-label', '切回单句焦点剧场舞台');
        galBtn.onclick = ev => {
          ev.stopPropagation();
          haptic(8);
          prefs.stageMode = 'galgame';
          galgameExpanded = false;
          savePrefs();
          syncGalgameBeatOnSwitch();
          render();
          controls();
          toast('已切换至单句焦点剧场舞台');
        };
        actWrap.append(galBtn);
      }

      host.replaceChildren(envBtn, actWrap);
    }
    host.hidden = false;
    renderStreamAuraRibbon(w, stageCtx);
  }

  function render() {
    const w = snapshot?.world, p = snapshot?.playback;
    const c = activeCosts(w);
    const intimateOn = isIntimateActive(w);
    $('policyNote').textContent = w?.progression ? energyHint(w) : '按设定与存档推进 · 本段读完后抉择';
    const stageCtx = getActiveStageContext(w);
    const stageLoc = stageCtx.location;
    const stageCast = stageCtx.cast;
    $('sceneTitle').textContent = stageLoc || '正在回到现场';
    $('sceneMeta').textContent = w ? (stageCast.length ? stageCast.join(' · ') + ' 在场' : '此刻独处') : '读取存档中…';
    $('revision').textContent = w ? w.interaction.count + ' 段已存剧情' : '';
    renderSceneVector(stageLoc || '');
    renderSceneAtmospherePills(w);
    maybeAutoOpenPrologueFolio();
    if ($('sceneBriefDialog')?.open && w) renderSceneBriefDialog(w);
    const maxVigNow = Math.max(0, ...(w?.vigilance?.targets || []).map(t => Number(t.vigilance) || 0));
    const stealthNow = Boolean(w?.intimate && (w.intimate.privacy === 'thin_wall' || w.intimate.privacy === 'under_cover') && Number(w.intimate.noise_risk || 0) >= 40);
    document.body.classList.toggle('is-intimate-stage', Boolean(intimateOn));
    document.body.classList.toggle('is-vigilant-stage', !intimateOn && (maxVigNow >= 45 || stealthNow));

    // Dock & Topbar notification dots
    const hasBagNotice = !!(w?.tasks?.current || w?.tasks?.pending_item || w?.items?.length > 0 || w?.intimate?.keepsakes?.length > 0);
    if ($('dockRosterDot')) $('dockRosterDot').hidden = !(stageCast.length > 0);
    if ($('dockBagDot')) $('dockBagDot').hidden = !hasBagNotice;
    if ($('hudMenuDot')) $('hudMenuDot').hidden = !hasBagNotice;

    let pvSig = '';
    const readerPvForSig = activeReaderPreview();
    if (readerPvForSig) {
      const pvVisCount = Math.min(readerPvForSig.messages.length, Math.max(1, readerPvForSig.revealed || 1));
      const pvLast = readerPvForSig.messages[pvVisCount - 1];
      const pvTagKey = readerPvForSig === retainedPreview
        ? ('ret:' + (readerPvForSig.status || 'err') + ':' + (active() ? 'act' : 'idle'))
        : (readerPvForSig.stage === 'settling_retry' ? 'retry' : 'settle');
      pvSig = '|pv:' + readerPvForSig.request_id + ':' + pvTagKey + ':' + pvVisCount + (readerPvForSig.liveCut ? ':cut:' + readerPvForSig.messages.length : '')
        + ':' + (pvLast ? (pvLast.kind + ':' + (pvLast.speaker || '') + ':' + String(pvLast.text || '').length) : '');
    }
    const hpSig = handoffPreview
      ? '|hp:' + handoffPreview.segmentId + ':' + handoffPreview.revealed
      : '';
    const va = w?.visual_assets;
    const vaSig = va
      ? '|va:' + Object.keys(va.scenes || {}).sort().join(',') + '/' + Object.entries(va.characters || {}).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => k + ':' + Object.keys(v || {}).sort().join(',')).join(';')
      : '';
    const galMobNow = isGalgameMobileActive();
    const wantStreamPlates = Boolean(prefs.cinemaPlates && !galMobNow);
    const sig = cache.epoch + ':' + (wantStreamPlates ? 'P1' : 'P0') + ':' + activeVoiceTier + ':ins:' + insightAccessSig() + ':' + history.map(t => t.id + ':' + t.messages.length + ':' + (t.handoff || '') + ':' + !!t.settlement).join('|') + pvSig + hpSig + vaSig;
    if (sig !== signature) {
      const stream = $('stream');
      const near = stream.scrollHeight - stream.scrollTop - stream.clientHeight < 140;
      const top = stream.scrollTop;
      signature = sig;
      const nodes = timeline('all', { includePlates: wantStreamPlates, inHistory: false });
      patchMessageTimeline($('messages'), nodes);
      const msgTotal = nodes.filter(el => el.classList && el.classList.contains('msg')).length;
      $('messageCount').textContent = String(msgTotal);
      let resolvedLastSpeaker = '';
      if (readerPvForSig) {
        const pvCount = Math.min(readerPvForSig.messages.length, Math.max(1, readerPvForSig.revealed || 1));
        for (let i = pvCount - 1; i >= 0; i -= 1) {
          if (readerPvForSig.messages[i]?.speaker) {
            resolvedLastSpeaker = readerPvForSig.messages[i].speaker;
            break;
          }
        }
      }
      if (!resolvedLastSpeaker) {
        for (let ti = history.length - 1; ti >= 0 && !resolvedLastSpeaker; ti -= 1) {
          const tMsgs = history[ti]?.messages || [];
          for (let mi = tMsgs.length - 1; mi >= 0; mi -= 1) {
            if (tMsgs[mi]?.speaker) {
              resolvedLastSpeaker = tMsgs[mi].speaker;
              break;
            }
          }
        }
      }
      lastSpeaker = resolvedLastSpeaker;
      updateSpeakingUI();
      if (near) latest();
      else {
        stream.scrollTop = top;
        $('jump').hidden = false;
        applyReadingFocus();
        schedulePlateParallax();
      }
      if ($('historyDialog').open) renderHistoryDialog();
    }

    $('older').hidden = !hasOlder;
    $('empty').hidden = !!p?.segment_id || hasPreviewNodes();

    // Desktop Side Cast List (Zero-404: Portrait thumb or Editorial Seal Badge) + Flip Focus Card
    const names = stageCast;
    const castEl = $('cast');
    const namesKey = names.map(n => n + ':' + (hasCharacterPortrait(n) ? '1' : '0')).join('|');
    if (castEl && castEl.dataset.names !== namesKey) {
      castEl.dataset.names = namesKey;
      castEl.replaceChildren(...names.map(name => {
        const hasPort = hasCharacterPortrait(name);
        const b = node('button', 'person-button');
        b.type = 'button';
        b.dataset.name = name;
        b.setAttribute('aria-label', hasPort ? ('聚焦' + name + '立绘与档案') : ('查看' + name + '档案卡'));

        if (hasPort) {
          const wrap = node('span', 'person-avatar-wrap');
          const im = node('img');
          im.src = withThumb(image(name, 'into.png'), 'avatar');
          im.alt = '';
          im.loading = 'lazy';
          im.decoding = 'async';

          const orbit = svgEl('svg', { viewBox: '0 0 44 44', class: 'speaker-orbit', 'aria-hidden': 'true' });
          orbit.append(svgEl('circle', {
            cx: 22, cy: 22, r: 20, fill: 'none', stroke: 'currentColor',
            'stroke-width': '1.2', 'stroke-dasharray': '5 5'
          }));

          wrap.append(im, orbit);
          b.append(wrap, node('span', '', name));
        } else {
          b.append(
            node('span', 'person-seal-badge', name.slice(0, 1)),
            node('span', '', name),
            node('span', 'person-tag', '档案卡')
          );
        }

        b.onclick = () => {
          haptic(10);
          desktopFocusName = name;
          renderDesktopSideFocus();
          castEl.querySelectorAll('button').forEach(x => {
            x.setAttribute('aria-current', String(x.dataset.name === name));
          });
        };
        return b;
      }));
    }
    const activeDesktopFocus = desktopFocusName && names.includes(desktopFocusName)
      ? desktopFocusName
      : (primaryPortraitHero(w) || names[0] || lastSpeaker);
    if (castEl) {
      castEl.querySelectorAll('button').forEach(b => {
        b.setAttribute('aria-current', String(b.dataset.name === activeDesktopFocus));
      });
    }
    renderDesktopSideFocus();

    // Mobile Topbar Gaze Pill, Top Peek Drawer & Neon Galgame Focal Stage
    renderTopPeekDrawer();
    applyGalgameFocalState();
    renderGalgameStage(w);

    updateBackdrop();

    // Decision Choice Cards with Abyssal Scale Weight Preview & Diegetic Inline Confirm (Scheme A)
    const turn = current(), decision = turn?.decision;
    const oppCue = p?.completed ? (turn?.opportunity_cue || '') : '';
    const ornEl = $('decisionOrnament');
    if (ornEl) {
      ornEl.classList.toggle('is-cue-subtle', oppCue === 'subtle');
      ornEl.classList.toggle('is-cue-accident', oppCue === 'accident');
    }
    const cueEl = $('decisionCue');
    if (cueEl) {
      cueEl.hidden = !oppCue;
      cueEl.classList.toggle('is-accident', oppCue === 'accident');
      cueEl.textContent = oppCue === 'accident' ? '· 契机' : (oppCue === 'subtle' ? '· 暗涌' : '');
    }
    const costSig = JSON.stringify([intimateOn,c,w?.progression?.vigor_costs,w?.progression?.stamina,staminaGuard(w),decision?.options]);
    const decisionKey = p?.completed && turn?.id ? (turn.id + '|' + costSig + '|' + oppCue) : '';
    if ($('choices')) $('choices').classList.toggle('is-intimate-mode', intimateOn);
    if ($('choices').dataset.key !== decisionKey) {
      disarmChoice();
      if (customOptionBase && customOptionBase.segmentId !== (turn?.id || '')) {
        clearCustomOptionBase();
      }
      $('choices').dataset.key = decisionKey || '';
      deckCollapsed = false;
      $('choices').replaceChildren();
      if (decision) {
        $('decisionPrompt').textContent = decision.prompt;
        let optIdx = 0;
        for (const opt of decision.options) {
          const b = node('div', 'story-option' + (intimateOn ? ' is-intimate-opt' : ''));
          b.setAttribute('role', 'button');
          b.tabIndex = 0;
          b.dataset.option = opt.id;
          b.dataset.sfxHandled = '1';
          b.style.setProperty('--opt-idx', String(optIdx));
          optIdx += 1;

          const seal = node('span', 'option-seal', opt.id);
          const body = node('span', 'option-body');
          const moveDest = opt.operation && opt.operation.code === 'move_player' && opt.operation.destination
            ? opt.operation.destination : '';
          const resonance = deriveOptionResonance(opt.id, w);
          const head = node('span', 'option-head');
          head.append(node('span', 'option-label', optionLabel(opt.id, w)));
          if (moveDest) {
            head.append(node('span', 'option-move-badge', formatMoveBadgeText(opt.operation)));
          }
          if (resonance) {
            head.append(node('span', 'option-resonance-badge is-' + resonance.tone, resonance.text));
          }
          const displayOptText = cleanOptionDisplayText(opt.text);
          body.append(head, node('span', 'option-text', displayOptText));
          b.append(seal, body);

          const aside = node('span', 'option-aside');
          if (progression()) {
            const isPause = !opt.operation && PURE_PAUSE_RE.test(opt.text);
            if (isPause) b.dataset.pause = '1';
            const costVal = isPause ? 0 : optionCost(opt.id, w);
            const cost = node('span', 'option-cost' + (costVal < (COSTS[opt.id] || 0) ? ' is-discounted' : ''));
            cost.append(icon('energy', 'chip-svg'), node('span', '', isPause ? '免费暂停' : `预扣 ${costVal}`));
            aside.append(cost);
            if (intimateOn && !isPause && w.progression?.vigor_costs) aside.append(node('small', '', '基础耗耐 ' + w.progression.vigor_costs[opt.id]));
          }
          const editBtn = node('button', 'option-edit-btn');
          editBtn.type = 'button';
          editBtn.dataset.editOption = opt.id;
          editBtn.dataset.sfxHandled = '1';
          editBtn.title = '以此选项为底稿，自由增删内容';
          editBtn.setAttribute('aria-label', '改写选项 ' + opt.id);
          editBtn.innerHTML = '<svg viewBox="0 0 24 24" class="chip-svg" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg><span>改写</span>';
          editBtn.addEventListener('pointerdown', e => { e.stopPropagation(); });
          editBtn.addEventListener('pointerup', e => { e.stopPropagation(); });
          editBtn.addEventListener('click', e => {
            e.stopPropagation();
            if (editBtn.disabled || ordinaryBlocked()) return;
            loadOptionForCustomEdit(opt);
          });
          aside.append(editBtn);
          b.append(aside);

          bindChoiceGesture(b, opt);
          $('choices').append(b);
        }
      }
      renderOptionEditBars(true);
    }

    renderIntimateConsole(w, Boolean(p?.completed && !resting() && decision));
    renderDailyTacticStrip(w, Boolean(p?.completed && !resting() && decision), turn?.id || '');

    if (w) {
      if (pendingItemAttachment?.operation?.code === 'move_player'
        && pendingItemAttachment.operation.destination === w.location) {
        pendingItemAttachment = null;
        selectedMoveCompanions = [];
        renderSheetAttachBar();
      } else if (selectedMoveCompanions.length) {
        selectedMoveCompanions = normalizeMoveCompanions(selectedMoveCompanions, w);
      }
      const otherPlaces = w.policy.locations.filter(place => place !== w.location);
      options('destination', otherPlaces.map(place => [place, place]));
      renderMoveChips(otherPlaces);
      options('recipient', w.cast.map(name => [name, name]));
      options('item', w.items
        .filter(i => i.fields['当前状态'] === '仓库中'
          && i.giftable !== false && i.fields['可赠予'] !== '否'
          && ['', '无', '未使用', '徐志北'].includes(i.fields['使用对象']))
        .map(i => [i.id, i.name + ' × ' + i.quantity]));
      options('recoveryItem', [
        ['', '请选择恢复道具'],
        ...w.items
          .filter(i => i.fields['当前状态'] === '仓库中'
            && /^host_stamina:[1-9]\d*$/.test(i.fields['系统效果'] || '')
            && ['', '无', '未使用', '徐志北'].includes(i.fields['使用对象']))
          .map(i => [i.id, i.name + ' × ' + i.quantity + ' · ' + recoveryPreview(Number(i.fields['系统效果'].split(':')[1]),w.progression)])
      ]);
      renderBracketChips(w);
      renderMoveQuickPickers(w);
      renderMoveSuggestionBars();
    }

    renderSettlement();
    renderWorld(false);
    controls();
    scheduleSizing();
  }

  function deriveOptionResonance(optId, w) {
    if (!w) return null;
    const present = (w.cast || []).filter(n => PEOPLE.includes(n) && w.relation_options?.[n]?.available).map(n => getLiveCharStats(n)).filter(Boolean);
    if (!present.length) return null;
    const primary = present[0];
    const maxVig = Math.max(0, ...(w.vigilance?.targets || []).map(t => Number(t.vigilance) || 0));
    const intimateOn = isIntimateActive(w);

    const privNow = String(w.intimate?.privacy || '');
    const bizNow = Number(parsePanels(w.panels)['系统宿主']?.stats?.['商业嗅觉']?.num ?? 0);
    if (optId === 'A') {
      if (present.some(s => s.stamina <= 15)) return { text: '断电照护 · 温和收束', tone: 'jade' };
      if (present.some(s => s.phys?.satiated)) return { text: '余温中 · 可安静休息或递毯子', tone: 'jade' };
      if (intimateOn) return { text: '缓拍挑逗 · 喘息过渡', tone: 'gold' };
      if (present.some(s => s.mindCues.eased)) return { text: '近期相处缓和', tone: 'jade' };
      if (hasHostSkill(w, 'social_insight') && (w.cast || []).length >= 2) return { text: '局势斡旋 · 接手招呼或另约', tone: 'gold' };
      if (bizNow >= 60 && ['open_public', 'semi_open', 'thin_wall'].includes(privNow)) return { text: '商业查证 · 核对单据冲突', tone: 'jade' };
      if (maxVig >= 50) return { text: '稳妥周旋 · 避开耳目', tone: 'gold' };
      return null;
    }
    if (optId === 'B') {
      if (intimateOn) return { text: '亲密加深 · 轻中度放行', tone: 'rose' };
      if (hasHostSkill(w, 'stealth_cover') && ['thin_wall', 'under_cover', 'semi_open'].includes(privNow)) return { text: '风声掩护 · 收好私密批注', tone: 'jade' };
      if (present.some(s => s.phys?.masturbation_trace > 0)) return { text: '自渎心虚 · 羞耻易溃', tone: 'rose' };
      if (present.some(s => s.phys?.pregnancy_stage === 'observed')) return { text: '尚未确认 · 可商量是否陪同', tone: 'rose' };
      if (present.some(s => s.passiveLv >= 3)) return { text: '心防瓦解 Lv.3 · 可商量轻重', tone: 'rose' };
      if (bizNow >= 80) return { text: bizNow >= 100 ? '继承者威压 · 权势压近' : '上位者气场 · 反差松动', tone: 'gold' };
      if (present.some(s => s.shame > 70)) return { text: '暧昧破冰 · 羞耻松动', tone: 'rose' };
      if (present.some(s => s.mindCues.coyFluster)) return { text: '心绪未平 · 可缓一缓', tone: 'rose' };
      if (primary.affection >= 60) return { text: '亲近默契 · 自然贴近', tone: 'gold' };
      return null;
    }
    if (optId === 'C') {
      if (present.some(s => s.stamina <= 15)) return { text: '体力透支 · 断电锁限制', tone: 'alert' };
      if (present.some(s => s.phys?.satiated)) return { text: '极敏连潮窗 · 追击易入二段绝顶', tone: 'climax' };
      if (present.some(s => s.orgasm >= 70 || s.desire >= 80)) return { text: '临近峰值 · 易触发绝顶', tone: 'climax' };
      if (present.some(s => s.pregnant)) return { text: '已确认 · 可商量后续安排', tone: 'climax' };
      if (present.some(s => s.hasFluidLock && !s.phys?.fluid_lock_suspended)) return { text: '体液锁定 · 重启窗口', tone: 'climax' };
      if (present.some(s => s.phys?.unrelieved_streak >= 1 && !s.phys?.satiated)) return { text: '连续投入 · 可缓一缓或换个方式', tone: 'rose' };
      if (present.some(s => s.phys?.cycle_phase === '危险期' && s.desire >= 50)) return { text: '周期提示 · 以本人感受为准', tone: 'climax' };
      if (present.some(s => s.mindCues.ready)) return { text: '深渊支配 Lv.4 · 可商量主导', tone: 'gold' };
      if (present.some(s => s.passiveLv >= 4)) return { text: '深渊支配 Lv.4 · 提案暂缓', tone: 'gold' };
      if (present.some(s => s.passiveLv >= 3)) return { text: '心防瓦解 Lv.3 · 可商量轻重', tone: 'rose' };
      if (present.some(s => s.passiveLv >= 2)) return { text: '认知滤镜 · 仅限澄清具体误会', tone: 'gold' };
      if (bizNow >= 80) return { text: bizNow >= 100 ? '继承者威压 · 越界减罚 25%' : '上位者气场 · 越界减罚 15%', tone: 'gold' };
      if (present.some(s => s.shame >= 90 && s.depravity < 10)) return { text: '防线完好 · 强推易掉好感', tone: 'alert' };
      return null;
    }
    return null;
  }

  let lastEffectSegmentId = '';

  function triggerStageEffect(kind, label) {
    if (reducedMotion() || prefs.stageMotion === 'off') return;
    const stage = isGalgameMobileActive() ? ($('galgameStage') || $('ambientStage')) : $('ambientStage');
    if (stage) {
      stage.classList.remove('fx-stage-climax', 'fx-stage-unlock', 'fx-stage-meltdown');
      requestAnimationFrame(() => {
        stage.classList.add('fx-stage-' + kind);
      });
      setTimeout(() => stage.classList.remove('fx-stage-' + kind), 1750);
    }
    haptic(kind === 'climax' ? 28 : 16);
    if (label) toast(label);
  }

  function checkTurnStageEffects(turn) {
    if (!turn || !turn.id || turn.id === lastEffectSegmentId) return;
    lastEffectSegmentId = turn.id;
    const changes = turn.settlement?.changes || [];
    const heldTargets = turn.settlement?.intimate_meta?.climax_held_targets;
    if (Array.isArray(heldTargets) && heldTargets.length > 0) {
      hapticCue('edge');
    }
    if (!changes.length) return;

    for (const who of PEOPLE) {
      const charChanges = changes.filter(c => c.target === who);
      if (!charChanges.length) continue;
      const orgDelta = charChanges.find(c => c.attribute === '高潮');
      const depDelta = charChanges.find(c => c.attribute === '堕落');
      const shameDelta = charChanges.find(c => c.attribute === '羞耻');
      const staDelta = charChanges.find(c => c.attribute === '体力');
      const creampieDelta = charChanges.find(c => c.attribute === '内射');
      const pregDelta = charChanges.find(c => c.attribute === '怀孕');

      if (pregDelta && pregDelta.after === true) {
        hapticCue('climax');
        triggerStageEffect('climax', `🌺 ${who} · 已得知确认结果`);
        return;
      }
      if (creampieDelta && creampieDelta.delta > 0) {
        hapticCue('climax');
        triggerStageEffect('climax', `💦 ${who} · 滚烫内射注入 · 体液锁定激活`);
        return;
      }
      if (orgDelta && (orgDelta.after === 0 && orgDelta.before >= 40)) {
        hapticCue('climax');
        triggerStageEffect('climax', `💥 ${who} · 绝顶清算 · 余韵震颤`);
        return;
      }
      if (depDelta && depDelta.delta > 0) {
        hapticCue('heartbeat');
        triggerStageEffect('unlock', `🔓 ${who} · 堕落蚀刻 +${depDelta.delta}（当前 ${depDelta.after}）`);
        return;
      }
      if ((shameDelta && shameDelta.delta <= -5) || (staDelta && staDelta.after <= 15)) {
        hapticCue('meltdown');
        triggerStageEffect('meltdown', `${who} · ${staDelta && staDelta.after <= 15 ? '生理性断电' : '羞耻防线失守'}`);
        return;
      }
    }
    if (changes.some(c => c.attribute === '警惕' && c.delta >= 8)) {
      hapticCue('alert');
    }
  }

  function canonical(value) {
    if (value === null || value === undefined) return null;
    if (Array.isArray(value)) return value.map(canonical);
    if (typeof value !== 'object') return value;
    return Object.fromEntries(
      Object.keys(value)
        .filter(key => value[key] !== undefined)
        .sort()
        .map(key => [key, canonical(value[key])])
    );
  }

  function same(task, p) {
    return task.request_id === p.request_id
      && task.action === p.action
      && task.base_revision === p.base_revision
      && JSON.stringify(canonical(task.operation)) === JSON.stringify(canonical(p.operation))
      && JSON.stringify(canonical(task.selection)) === JSON.stringify(canonical(p.selection))
      && task.entry_mode === p.entry_mode
      && task.save_epoch === p.save_epoch;
  }

  function applyStreamPreview(pv, fromSnapshot = false) {
    if (!pv || typeof pv !== 'object' || !pv.request_id) return;
    if (!fromSnapshot) {
      if (!active()) {
        earlyStreamPreview = pv;
        scheduleRestore(20);
        return;
      }
      if (snapshot?.task?.request_id && pv.request_id !== snapshot.task.request_id) return;
    }
    let msgs = Array.isArray(pv.messages) ? pv.messages : [];
    const isCutPv = Boolean(activeLiveCut && pv.request_id === activeLiveCut.requestId);
    if (isCutPv) {
      msgs = msgs.slice(0, Math.max(1, activeLiveCut.keptCount));
    }
    const rev = Number(pv.revision) || 0;
    const prev = streamPreview && streamPreview.request_id === pv.request_id ? streamPreview : null;
    if (prev && rev < prev.revision) return;
    const prevRevealed = prev ? prev.revealed : 0;
    const firstIdx = firstVisibleMessageIndex(msgs);
    let revealed = prev
      ? Math.max(prevRevealed, msgs.length > 0 && prevRevealed === 0 ? (firstIdx + 1) : 0)
      : (msgs.length > 0 ? (firstIdx + 1) : 0);
    if (isGalgameMobileActive() && revealed > 0 && msgs.length > 0) {
      revealed = packGalgameRevealed(msgs, revealed);
    }
    if (isCutPv) {
      revealed = Math.min(msgs.length, activeLiveCut.keptCount);
    }
    const prevVdPolishedCount = prev
      ? prev.messages.filter(m => m && m.voice_director_polished).length
      : 0;
    const nextVdPolishedCount = msgs.filter(m => m && m.voice_director_polished).length;
    const voiceScriptHotPatched = Boolean(prev && nextVdPolishedCount > prevVdPolishedCount);
    streamPreview = {
      request_id: pv.request_id,
      stage: pv.stage || 'streaming',
      messages: msgs,
      revision: rev,
      revealed: Math.min(msgs.length, revealed),
      liveCut: isCutPv || Boolean(prev?.liveCut),
      stage1_ready: pv.stage1_ready !== false,
      stage1_guard_error: typeof pv.stage1_guard_error === 'string' ? pv.stage1_guard_error : '',
      early_ready: pv.early_ready === true,
      early_guard_error: typeof pv.early_guard_error === 'string' ? pv.early_guard_error : '',
      voice_director_pending: Boolean(pv.voice_director_pending),
      action: snapshot?.task?.action || prev?.action || '',
      selection: snapshot?.task?.selection || prev?.selection || null,
      operation: snapshot?.task?.operation || prev?.operation || null
    };
    if (!fromSnapshot) {
      const previewRevealedChanged = stagedRevealReqId === pv.request_id && streamPreview.revealed !== prevRevealed;
      const canLiftNow = (
        (streamPreview.stage === 'streaming' && streamPreview.early_ready && msgs.length >= 2)
        || (['settling', 'settling_retry'].includes(streamPreview.stage) && msgs.length > 0 && streamPreview.stage1_ready !== false)
      );
      if (isFullCurtainMode()) {
        controls();
      } else if (canLiftNow) {
        if (previewRevealedChanged) render();
        armStagedReveal(streamPreview);
        if (voiceScriptHotPatched && stagedRevealReqId === pv.request_id && streamPreview.messages.length > streamPreview.revealed) {
          schedulePrefetchWindow(streamPreview.messages, 'preview:' + pv.request_id, streamPreview.revealed);
        }
      } else {
        if (previewRevealedChanged) render();
        controls();
      }
    }
  }

  async function catchUpPlayback(epoch, segmentId, fromRevealed, toRevealed, { autoComplete = false } = {}) {
    if (catchingUp || (toRevealed <= fromRevealed && !autoComplete)) return;
    catchingUp = true;
    try {
      let lastFresh = null;
      if (toRevealed > fromRevealed && cache.epoch === epoch && snapshot?.playback?.segment_id === segmentId) {
        lastFresh = await api('live/progress', {
          save_epoch: epoch, segment_id: segmentId, revealed: toRevealed, completed: false, catchup: true, compact: true
        });
        if (!autoComplete && isGalgameMobileActive() && lastFresh?.playback && !lastFresh.playback.completed) {
          const seg = (lastFresh.history || []).find(t => t.id === segmentId) || lastFresh.history?.[0];
          const trailing = Math.max(0, Number(seg?.trailing_npc_thought_count) || 0);
          const curRev = lastFresh.playback.revealed || toRevealed;
          const total = lastFresh.playback.total || curRev;
          if (trailing > 0 && curRev < total) {
            const packedRev = Math.min(total, curRev + trailing);
            lastFresh = await api('live/progress', {
              save_epoch: epoch,
              segment_id: segmentId,
              revealed: packedRev,
              completed: false,
              catchup: packedRev > curRev + 1,
              compact: true
            });
          }
        }
      }
      if (autoComplete && cache.epoch === epoch && (lastFresh?.playback?.segment_id || snapshot?.playback?.segment_id) === segmentId) {
        const finalTotal = lastFresh?.playback?.total || snapshot?.playback?.total || toRevealed;
        lastFresh = await api('live/progress', {
          save_epoch: epoch, segment_id: segmentId, revealed: finalTotal, completed: true, compact: true
        });
        uiCue('settle');
      }
      handoffPreview = null;
      catchingUp = false;
      if (lastFresh) {
        absorb(lastFresh);
        if (!autoComplete) {
          const turn = current();
          if (turn?.messages) {
            schedulePrefetchWindow(turn.messages, turn.id, toRevealed);
          }
        }
      } else {
        render();
      }
    } catch (_) {
      handoffPreview = null;
      render();
    } finally {
      catchingUp = false;
      controls();
      if (restoreQueued) {
        restoreQueued = false;
        scheduleRestore(30);
      }
    }
  }

  function absorb(fresh) {
    if (
      fresh && snapshot && snapshot.save_epoch && fresh.save_epoch === snapshot.save_epoch
      && Number.isFinite(Number(fresh.state_version)) && Number.isFinite(Number(snapshot.state_version))
      && Number(fresh.state_version) < Number(snapshot.state_version)
    ) {
      return;
    }
    initialSyncDone = true;
    if (!voicePrefBootSynced && typeof fresh?.preferences?.voice_playback_enabled === 'boolean') {
      voicePrefBootSynced = true;
      if (fresh.preferences.voice_playback_enabled !== Boolean(cache.voice)) {
        syncVoicePlaybackPref(Boolean(cache.voice));
      }
    }
    if (fresh && fresh.compact && snapshot && snapshot.save_epoch === fresh.save_epoch) {
      fresh = {
        ...snapshot,
        playback: fresh.playback || snapshot.playback,
        history: Array.isArray(fresh.history) ? fresh.history : [],
        world: (fresh.world !== undefined && fresh.world !== null) ? fresh.world : snapshot.world,
        settlement: fresh.settlement !== undefined ? fresh.settlement : snapshot.settlement,
        cluster: fresh.cluster !== undefined ? fresh.cluster : snapshot.cluster,
        revision: fresh.revision ?? snapshot.revision,
        state_version: fresh.state_version ?? snapshot.state_version,
        save_epoch: fresh.save_epoch,
        has_older: snapshot.has_older
      };
    }
    const prevSegmentId = snapshot?.playback?.segment_id;
    const prevWasActive = active();
    const prevPreview = streamPreview;
    const prevStagedRevealed = Boolean(
      isStagedMode() && prevPreview && stagedRevealReqId === prevPreview.request_id
      && Array.isArray(prevPreview.messages) && prevPreview.messages.length > 0
    );
    const prevRetained = retainedPreview;
    const prevResumeCarry = resumeRetainedContext;
    const prevReader = prevStagedRevealed
      ? prevPreview
      : (prevRetained && Array.isArray(prevRetained.messages) && prevRetained.messages.length > 0 ? prevRetained : null);
    const prevWaitingEnd = waitingAtPreviewEnd;
    const prevEpoch = cache.epoch;
    const epochChanged = Boolean(prevEpoch && prevEpoch !== fresh.save_epoch);
    if (epochChanged) {
      cache = { epoch: fresh.save_epoch, draft: '', pending: null, voice: cache.voice };
      clearInkCommit();
      disarmChoice();
      clearCustomOptionBase({ clearStash: true });
      pendingItemAttachment = null;
      selectedMoveCompanions = [];
      bagPickerState = null;
      keepsakeConfirmDiscardId = '';
      movePickerOpenInline = false;
      movePickerOpenSheet = false;
      dismissedMoveSuggestDest = '';
      ambientEvtPrev = null;
      syncDraftInputs('');
      renderSheetAttachBar();
      renderOptionEditBars(true);
      history = [];
      signature = '';
      worldSignature = '';
      olderCursor = null;
      missing = false;
      mismatch = false;
      streamPreview = null;
      earlyStreamPreview = null;
      handoffPreview = null;
      activeLiveCut = null;
      cancelWagerFlow({ closeDialog: true });
      clearStagedState({ keepToast: false });
      curtainTrackedReqId = '';
      lastEffectSegmentId = '';
      shopCatalog = null;
      shopError = '';
      shopEntryContext = null;
      shopForgeState = freshForge();
      ++shopSequence;
      ++forgeSequence;
      shopLoading = false;
      activeShopShelf = 'abyss';
      activeShopCat = activeShopFilter = 'all';
      galgameAttachedThoughts = [];
      seenGalBuffIds.clear();
      revealedSubtextKeys.clear();
      resetIntimateConsoleState(false);
      resetDailyTacticState('');
      galBuffRailExpanded = false;
      closeGalBuffPopover();
      stopVoice();
      clearAudioCache();
      audioMessage = null;
      if (intentionalEpochSwitch) {
        intentionalEpochSwitch = false;
        error = '';
      } else {
        error = '已切换至新档，旧进度与行动已隔离。';
      }
    }
    const freshStatus = fresh.task?.status || '';
    const freshActive = ['preparing', 'queued', 'generating', 'validating', 'refund_pending'].includes(freshStatus);
    const freshReview = freshStatus === 'awaiting_review';
    const freshFailed = ['failed', 'interrupted'].includes(freshStatus);
    let seamlessVoiceHandoff = false;
    let catchUpTarget = 0;
    let catchUpAutoComplete = false;
    let shouldArmStagedReveal = false;
    let shouldShowSettleDoneToast = false;
    let midReadAlertKind = '';

    if (freshActive) {
      const candidatePv = fresh.stream_preview
        || (earlyStreamPreview && earlyStreamPreview.request_id === fresh.task?.request_id ? earlyStreamPreview : null);
      if (earlyStreamPreview && earlyStreamPreview.request_id === fresh.task?.request_id) {
        earlyStreamPreview = null;
      }
      if (candidatePv) {
        applyStreamPreview(candidatePv, true);
        if (isStagedMode() && streamPreview && ['settling', 'settling_retry'].includes(streamPreview.stage)
            && streamPreview.messages.length > 0 && streamPreview.stage1_ready !== false) {
          shouldArmStagedReveal = true;
        }
      }
    } else {
      earlyStreamPreview = null;
      const committedNewSeg = Boolean(fresh.playback?.segment_id && fresh.playback.segment_id !== prevSegmentId);
      if (committedNewSeg) {
        if (activeLiveCut && fresh.task?.request_id !== activeLiveCut.requestId) {
          activeLiveCut = null;
        }
        const freshSegIsBuffered = Boolean(
          fresh.playback?.cluster_buffered
          || (fresh.history || []).some(t => t?.id === fresh.playback?.segment_id && t?.cluster_buffered)
        );
        if (isStagedMode() && prevReader) {
          const segId = fresh.playback.segment_id;
          if (migratePreviewAudioKeys(prevReader.request_id, segId + ':')) seamlessVoiceHandoff = true;
          if (prevPreview && prevPreview.request_id && prevPreview.request_id !== prevReader.request_id) {
            if (migratePreviewAudioKeys(prevPreview.request_id, segId + ':')) seamlessVoiceHandoff = true;
          }
          const segTotal = fresh.playback.total || 1;
          const readerRev = Math.min(Math.max(1, prevReader.revealed || 1), segTotal);
          if (!fresh.playback.completed) {
            if (prevWaitingEnd) {
              catchUpTarget = segTotal;
              catchUpAutoComplete = true;
              handoffPreview = {
                segmentId: segId,
                request_id: prevReader.request_id,
                messages: prevReader.messages.slice(),
                revealed: segTotal
              };
            } else if (readerRev > (fresh.playback.revealed || 0)) {
              catchUpTarget = readerRev;
              handoffPreview = {
                segmentId: segId,
                request_id: prevReader.request_id,
                messages: prevReader.messages.slice(),
                revealed: readerRev
              };
            }
          }
          shouldShowSettleDoneToast = !prevWaitingEnd && !freshSegIsBuffered;
        }
        streamPreview = null;
        clearStagedState({ keepToast: true });
      } else if (isStagedMode() && (freshFailed || freshReview)) {
        const reqId = fresh.task?.request_id || '';
        const revealedThisReq = Boolean(prevStagedRevealed && prevPreview && prevPreview.request_id === reqId);
        const retainedSource = revealedThisReq
          ? prevPreview
          : (prevRetained && prevRetained.messages?.length ? prevRetained
            : (prevResumeCarry && prevResumeCarry.messages?.length ? prevResumeCarry : null));
        if (retainedSource && Array.isArray(retainedSource.messages) && retainedSource.messages.length > 0) {
          if (retainedSource.request_id && reqId && retainedSource.request_id !== reqId) {
            migratePreviewAudioKeys(retainedSource.request_id, 'preview:' + reqId + ':');
          }
          const wasSameRetained = Boolean(prevRetained && prevRetained.request_id === reqId && prevRetained.status === freshStatus);
          const cutCap = (activeLiveCut && activeLiveCut.requestId === (reqId || retainedSource.request_id))
            ? Math.max(1, activeLiveCut.keptCount)
            : retainedSource.messages.length;
          const keptMsgs = retainedSource.messages.slice(0, cutCap);
          retainedPreview = {
            request_id: reqId || retainedSource.request_id,
            status: freshStatus,
            stage: prevPreview?.stage || retainedSource.stage || 'settling',
            messages: keptMsgs,
            revealed: Math.min(keptMsgs.length, Math.max(1, retainedSource.revealed || 1)),
            liveCut: Boolean(retainedSource.liveCut || (activeLiveCut && activeLiveCut.requestId === (reqId || retainedSource.request_id))),
            action: fresh.task?.action || retainedSource.action || '',
            selection: fresh.task?.selection || retainedSource.selection || null,
            operation: fresh.task?.operation || retainedSource.operation || null,
            error: fresh.task?.error || '',
            has_stage1_checkpoint: Boolean(fresh.task?.has_stage1_checkpoint)
          };
          curtainTrackedReqId = '';
          stagedRevealReqId = '';
          stagedPrewarmingReqId = '';
          stagedPrewarmToken += 1;
          resumeRetainedContext = null;
          waitingAtPreviewEnd = false;
          if (!wasSameRetained) {
            inlineSettleDiagLoadedReqId = '';
            midReadAlertKind = freshReview ? 'review' : 'error';
          }
        } else {
          clearStagedState({ keepToast: false });
        }
        streamPreview = null;
      } else {
        streamPreview = null;
        if (!fresh.task || freshStatus === 'cancelled') {
          clearStagedState({ keepToast: false });
        }
      }
    }

    if (prevSegmentId !== fresh.playback?.segment_id && !seamlessVoiceHandoff && !prevReader) {
      stopVoice();
      audioMessage = null;
    }
    if (cache.epoch && fresh.save_epoch && cache.epoch !== fresh.save_epoch) {
      shopCatalog = null;
      shopEntryContext = null;
      shopForgeState = freshForge();
    }
    cache.epoch = fresh.save_epoch;
    snapshot = fresh;
    let trimmedOlder = false;
    if (!fresh.playback?.segment_id && Array.isArray(fresh.history) && fresh.history.length === 0) {
      history = [];
      signature = '';
      $('stream').scrollTop = 0;
    } else {
      const rawClusterBeats = Array.isArray(fresh.cluster?.beat_ids)
        ? fresh.cluster.beat_ids
        : (Array.isArray(fresh.cluster?.beats) ? fresh.cluster.beats : []);
      const liveClusterBeatIds = new Set(
        rawClusterBeats
          .map(b => (typeof b === 'string' ? b : String(b?.id || '')))
          .filter(Boolean)
      );
      const map = new Map(
        history
          .filter(t => {
            if (!t) return false;
            const isClusterBeat = Boolean(t.cluster_buffered || String(t.id || '').startsWith('cbeat-'));
            if (!isClusterBeat) return true;
            return liveClusterBeatIds.has(String(t.id || ''));
          })
          .map(t => [t.id, t])
      );
      (fresh.history || []).forEach(t => map.set(t.id, t));
      history = [...map.values()].sort((a, b) => a.sequence - b.sequence);
      // Sliding-window cap prevents unbounded DOM/RAM growth during long play sessions
      const windowCap = olderCursor === null ? LIVE_HISTORY_WINDOW : MAX_HISTORY_TURNS;
      if (history.length > windowCap) {
        history = history.slice(-windowCap);
        trimmedOlder = true;
      }
    }
    if (!audioMessage && fresh.playback?.revealed) {
      const turn = history.find(t => t.id === fresh.playback.segment_id);
      if (turn?.messages?.length) {
        const i = resolveFocalAudioIndex(turn.messages, Math.min(turn.messages.length, fresh.playback.revealed));
        if (i >= 0 && turn.messages[i]) {
          audioMessage = { m: withContextHint(turn.messages[i], turn.messages, i), id: turn.id + ':' + i };
        }
      }
    }
    if (prevSegmentId && fresh.playback?.segment_id && fresh.playback.segment_id !== prevSegmentId) {
      const settledTurn = history.find(t => t.id === fresh.playback.segment_id);
      if (settledTurn) checkTurnStageEffects(settledTurn);
    } else if (!prevSegmentId && fresh.playback?.segment_id) {
      lastEffectSegmentId = fresh.playback.segment_id;
    }
    if (olderCursor === null && typeof fresh.has_older === 'boolean') hasOlder = Boolean(fresh.has_older || trimmedOlder);
    else if (trimmedOlder) hasOlder = true;
    save();
    render();
    if (shouldArmStagedReveal && streamPreview) {
      armStagedReveal(streamPreview);
    } else if (!freshActive && prevWasActive && fresh.playback?.segment_id && fresh.playback.segment_id !== prevSegmentId && !seamlessVoiceHandoff && !prevReader) {
      const committedTurn = history.find(t => t.id === fresh.playback.segment_id);
      const revCount = Math.min(committedTurn?.messages?.length || 0, fresh.playback.revealed || 1);
      const revIdx = committedTurn?.messages?.length ? resolveFocalAudioIndex(committedTurn.messages, revCount) : -1;
      if (revIdx >= 0 && committedTurn?.messages?.[revIdx]) {
        void speak(withContextHint(committedTurn.messages[revIdx], committedTurn.messages, revIdx), committedTurn.id + ':' + revIdx);
        schedulePrefetchWindow(committedTurn.messages, committedTurn.id, Math.max(revIdx + 1, revCount));
      }
    }
    if (shouldShowSettleDoneToast) {
      showBgSettleDoneToast('天平已落印 ✓');
    }
    if (midReadAlertKind === 'error') {
      uiCue('warn', { force: true });
      toast('后台结算受阻，可继续读完或点底部「! 结算受阻」查看日志');
    } else if (midReadAlertKind === 'review') {
      uiCue('warn', { force: true });
      toast('脉络待裁夺，可继续读完或点底部「! 脉络待定」审阅');
    }
    if ($('worldDialog')?.open && activeHubTab === 'shop' && (!shopCatalog || shopCatalog.revision !== fresh.revision)) {
      void loadShop();
    }
    if (fresh.playback?.segment_id && (catchUpTarget > (fresh.playback.revealed || 0) || catchUpAutoComplete)) {
      void catchUpPlayback(
        fresh.save_epoch,
        fresh.playback.segment_id,
        fresh.playback.revealed || 0,
        Math.max(catchUpTarget, fresh.playback.revealed || 0),
        { autoComplete: catchUpAutoComplete }
      );
    }
    if (sealTaskNotify) sealTaskNotify();
  }

  function scheduleRestore(delayMs = 40) {
    if (posting || polling || progressing || catchingUp) {
      restoreQueued = true;
      return;
    }
    if (restoreTimer !== null) return;
    restoreTimer = setTimeout(() => {
      restoreTimer = null;
      void restore();
    }, delayMs);
  }

  async function restore({ preserveError = false } = {}) {
    if (posting || polling || progressing || catchingUp) {
      restoreQueued = true;
      return;
    }
    polling = true;
    restoreQueued = false;
    controls();
    try {
      const fresh = await api('live');
      if (!$('archiveRecovery').hidden) error = '';
      $('archiveRecovery').hidden = true;
      online = true;
      if (!preserveError) error = '';
      if (cache.pending) {
        let task;
        try { task = (await api('tasks/' + encodeURIComponent(cache.pending.request_id))).task; }
        catch (e) { if (e.status !== 404) throw e; }
        missing = !task;
        mismatch = !!task && !same(task, cache.pending);
        if (task && !mismatch) {
          cache.pending = null;
          missing = false;
        }
      }
      polling = false;
      absorb(fresh);
    } catch (e) {
      online = false;
      error = e.message;
      if (e.status === 409) {
        try {
          const info = await api('prologues');
          $('archiveRecovery').hidden = !info.incompatible;
        } catch (_) { /* Keep the original error visible while disconnected. */ }
      }
    } finally {
      polling = false;
      controls();
      if (restoreQueued) {
        restoreQueued = false;
        scheduleRestore(30);
      }
    }
  }

  function syncGalgameBeatOnSwitch() {
    if (!isGalgameMobileActive()) return;
    const readerPv = activeReaderPreview();
    if (readerPv && Array.isArray(readerPv.messages) && readerPv.messages.length > 0) {
      const packed = packGalgameRevealed(readerPv.messages, Math.max(1, readerPv.revealed || 1));
      if (packed !== readerPv.revealed) {
        readerPv.revealed = packed;
      }
      return;
    }
    const p = snapshot?.playback;
    if (!p || !p.segment_id || p.completed || !p.revealed || p.revealed >= p.total) return;
    const seg = current();
    if (!seg || !Array.isArray(seg.messages) || !seg.messages.length) return;
    const trailingNpc = Math.max(0, Number(seg.trailing_npc_thought_count) || 0);
    const hasMainBeat = seg.messages.some(m => !isNpcThoughtMsg(m));
    let target = p.revealed;
    if (!hasMainBeat) {
      target = Math.min(p.total, p.revealed + trailingNpc + 1);
    } else if (trailingNpc > 0) {
      target = Math.min(p.total, p.revealed + trailingNpc);
    }
    if (target > p.revealed) {
      void catchUpPlayback(cache.epoch, p.segment_id, p.revealed, target);
    }
  }

  async function advance(tapCoords = null) {
    if (isGalTypewriting()) {
      haptic(6);
      uiCue('tap');
      if (tapCoords) spawnTapRipple(tapCoords.x, tapCoords.y);
      finishGalTypewriter();
      lastTap = Date.now();
      return;
    }
    const isHiddenNpcThought = isHiddenNpcThoughtMsg;
    const readerPv = activeReaderPreview();
    if (readerPv) {
      if (readerPv.liveCut) {
        toast('打断已生效，正在切换至新回应…');
        return;
      }
      if (Date.now() - lastTap < 250) return;
      if (readerPv.revealed < readerPv.messages.length) {
        lastTap = Date.now();
        haptic(10);
        uiCue('advance');
        if (tapCoords) spawnTapRipple(tapCoords.x, tapCoords.y);
        unlock();
        stopVoice();
        readerPv.revealed += 1;
        if (isGalgameMobileActive()) {
          readerPv.revealed = packGalgameRevealed(readerPv.messages, readerPv.revealed);
        }
        render();
        latest();
        const focusIdx = resolveFocalAudioIndex(readerPv.messages, readerPv.revealed);
        const m = focusIdx >= 0 ? readerPv.messages[focusIdx] : null;
        if (m && !isHiddenNpcThought(m)) {
          void speak(withContextHint(m, readerPv.messages, focusIdx), 'preview:' + readerPv.request_id + ':' + focusIdx);
        }
        schedulePrefetchWindow(readerPv.messages, 'preview:' + readerPv.request_id, readerPv.revealed);
      } else {
        lastTap = Date.now();
        haptic(10);
        if (readerPv === retainedPreview && !active() && ['failed', 'interrupted'].includes(readerPv.status)) {
          inlineSettleOpen = true;
          uiCue('sheet_open');
          syncBgSettleUI();
        } else if (readerPv === retainedPreview && readerPv.status === 'awaiting_review') {
          reviewOverlayRequested = true;
          uiCue('sheet_open');
          updateStageCurtain();
        } else {
          waitingAtPreviewEnd = true;
          uiCue('tap');
          controls();
          toast('天平正在落印结算，完成后将自动展开选项');
        }
      }
      return;
    }
    if (baseBlocked() || !snapshot?.playback?.segment_id || snapshot.playback.completed || Date.now() - lastTap < 300) return;
    lastTap = Date.now();
    haptic(10);
    uiCue('advance');
    if (tapCoords) spawnTapRipple(tapCoords.x, tapCoords.y);
    unlock();
    stopVoice();
    progressing = true;
    error = '';
    controls();
    const p = snapshot.playback;
    const galMobile = isGalgameMobileActive();
    const curSegBefore = current();
    let completed = p.revealed === p.total;
    let revealed = Math.min(p.total, p.revealed + 1);
    let initialCatchup = false;
    if (!completed && galMobile) {
      const leadingNpc = Math.max(0, Number(curSegBefore?.trailing_npc_thought_count) || 0);
      if (leadingNpc > 0) {
        revealed = Math.min(p.total, p.revealed + leadingNpc + 1);
        initialCatchup = revealed > p.revealed + 1;
      }
    }
    try {
      let fresh = await api('live/progress', {
        save_epoch: cache.epoch,
        segment_id: p.segment_id,
        revealed,
        completed,
        ...(initialCatchup ? { catchup: true } : {}),
        compact: true
      });
      let stepGuard = 0;
      if (!completed && galMobile) {
        while (stepGuard < 12) {
          stepGuard += 1;
          const seg = (fresh?.history || []).find(t => t.id === p.segment_id) || fresh?.history?.[0];
          const newlyRevealed = seg?.messages?.[revealed - 1];
          const trailingNpc = Math.max(0, Number(seg?.trailing_npc_thought_count) || 0);
          if (isNpcThoughtMsg(newlyRevealed)) {
            if (revealed >= p.total) break;
            const nextRev = Math.min(p.total, revealed + trailingNpc + 1);
            const useCatchup = nextRev > revealed + 1;
            revealed = nextRev;
            fresh = await api('live/progress', {
              save_epoch: cache.epoch,
              segment_id: p.segment_id,
              revealed,
              completed: false,
              ...(useCatchup ? { catchup: true } : {}),
              compact: true
            });
            continue;
          }
          if (trailingNpc > 0 && revealed < p.total) {
            const nextRev = Math.min(p.total, revealed + trailingNpc);
            const useCatchup = nextRev > revealed + 1;
            revealed = nextRev;
            fresh = await api('live/progress', {
              save_epoch: cache.epoch,
              segment_id: p.segment_id,
              revealed,
              completed: false,
              ...(useCatchup ? { catchup: true } : {}),
              compact: true
            });
          }
          break;
        }
      }
      absorb(fresh);
      latest();
      if (!completed) {
        const turn = current();
        const focusIdx = turn?.messages?.length
          ? resolveFocalAudioIndex(turn.messages, Math.min(turn.messages.length, revealed))
          : -1;
        const m = focusIdx >= 0 ? turn.messages[focusIdx] : null;
        if (m && !isHiddenNpcThought(m)) {
          void speak(withContextHint(m, turn.messages, focusIdx), turn.id + ':' + focusIdx);
        }
        if (turn?.messages) schedulePrefetchWindow(turn.messages, turn.id, revealed);
      }
    } catch (e) {
      error = '演播进度待确认：' + e.message;
    } finally {
      progressing = false;
      controls();
      if (restoreQueued) {
        restoreQueued = false;
        void restore();
      }
    }
  }

  async function dispatch() {
    if (posting || polling || progressing || !cache.pending) return;
    posting = true;
    stopVoice();
    error = '';
    controls();
    try {
      await api('tasks', cache.pending);
    } catch (e) {
      error = '提交状态待确认：' + e.message;
    } finally {
      posting = false;
      await restore({ preserveError: true });
      controls();
    }
  }

  // ── 沉浸式落笔确认：方案 A（选项原位称重/长按落印）+ 方案 B（自由输入 1.8s 收墨撤回） ──
  const CHOICE_HOLD_MS = 550;
  const CHOICE_ARM_MS = 3800;
  const CHOICE_MOVE_CANCEL_PX = 12;
  const INK_DRY_MS = 1800;

  function needsChoiceConfirm(opt) {
    if (prefs.confirmMode === 'off') return false;
    if (prefs.confirmMode === 'critical') {
      const isMove = !!(opt?.operation && opt.operation.code === 'move_player');
      return opt?.id === 'C' || isMove;
    }
    return true;
  }

  function disarmChoice() {
    if (!armedChoice) return;
    if (armedChoice.timer) clearTimeout(armedChoice.timer);
    if (armedChoice.btn) {
      armedChoice.btn.classList.remove('is-armed', 'is-holding');
      armedChoice.btn.querySelector('.option-arm-hint')?.remove();
    }
    $('choices')?.classList.remove('has-armed');
    armedChoice = null;
    previewChoiceWeight(null);
  }

  function armChoice(opt, btn) {
    disarmChoice();
    if (!btn || !opt) return;
    uiCue('choice_arm', { force: true });
    btn.classList.add('is-armed');
    $('choices')?.classList.add('has-armed');
    const head = btn.querySelector('.option-head');
    if (head && !head.querySelector('.option-arm-hint')) {
      head.append(node('span', 'option-arm-hint', '再点落印'));
    }
    previewChoiceWeight(opt.id);
    const timer = setTimeout(() => {
      if (armedChoice && armedChoice.btn === btn) disarmChoice();
    }, CHOICE_ARM_MS);
    armedChoice = { optId: opt.id, opt, btn, timer };
  }

  function bindChoiceGesture(b, opt) {
    let holdTimer = null;
    let holdFired = false;
    let startX = 0, startY = 0;

    const clearHold = () => {
      if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
      b.classList.remove('is-holding');
    };

    const tiltOn = () => { if (!armedChoice) previewChoiceWeight(opt.id); };
    const tiltOff = () => { if (!armedChoice) previewChoiceWeight(null); };

    b.addEventListener('mouseenter', tiltOn);
    b.addEventListener('focus', tiltOn);
    b.addEventListener('mouseleave', () => { clearHold(); tiltOff(); });
    b.addEventListener('blur', () => { clearHold(); tiltOff(); });

    const fireCommitImpact = (ev) => {
      const optKey = String(opt?.id || 'B').toLowerCase();
      if (opt.id === 'C') haptic([10, 34, 16]);
      else if (opt.id === 'B') haptic(12);
      else haptic(8);
      if (!reducedMotion()) {
        const sealEl = b.querySelector('.option-seal');
        const rect = (sealEl || b).getBoundingClientRect?.();
        const rx = rect && rect.width ? (rect.left + rect.width / 2) : (ev?.clientX || window.innerWidth / 2);
        const ry = rect && rect.height ? (rect.top + rect.height / 2) : (ev?.clientY || window.innerHeight * 0.72);
        spawnTapRipple(rx, ry, 'commit-' + optKey);
      }
      if (opt.id === 'C' && !reducedMotion()) {
        const lay = document.querySelector('.layout');
        if (lay) {
          lay.classList.remove('anim-stage-shake');
          void lay.offsetWidth;
          lay.classList.add('anim-stage-shake');
          setTimeout(() => lay.classList.remove('anim-stage-shake'), 380);
        }
      }
    };

    b.addEventListener('pointerdown', e => {
      if (e.button > 0 || baseBlocked() || b.dataset.disabled === '1' || e.target.closest?.('.option-edit-btn')) return;
      holdFired = false;
      startX = e.clientX;
      startY = e.clientY;
      previewChoiceWeight(opt.id);
      if (!needsChoiceConfirm(opt)) return;
      clearHold();
      b.classList.add('is-holding');
      holdTimer = setTimeout(() => {
        holdTimer = null;
        holdFired = true;
        b.classList.remove('is-holding');
        if (baseBlocked() || b.dataset.disabled === '1') return;
        disarmChoice();
        uiCue('choice_commit', { force: true });
        fireCommitImpact();
        submitDecisionOption(opt);
      }, CHOICE_HOLD_MS);
    });

    b.addEventListener('pointermove', e => {
      if (!holdTimer) return;
      if (Math.hypot(e.clientX - startX, e.clientY - startY) > CHOICE_MOVE_CANCEL_PX) {
        clearHold();
      }
    });

    b.addEventListener('pointerup', () => clearHold());
    b.addEventListener('pointercancel', () => { clearHold(); tiltOff(); });

    b.addEventListener('keydown', e => {
      if (e.target.closest?.('.option-edit-btn')) return;
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        b.click();
      }
    });

    b.onclick = e => {
      if (e?.target?.closest?.('.option-edit-btn')) return;
      clearHold();
      if (holdFired) { holdFired = false; return; }
      if (baseBlocked() || b.dataset.disabled === '1') return;
      if (!needsChoiceConfirm(opt)) {
        disarmChoice();
        uiCue('choice_commit', { force: true });
        fireCommitImpact(e);
        submitDecisionOption(opt);
        return;
      }
      if (armedChoice && armedChoice.optId === opt.id && armedChoice.btn === b) {
        disarmChoice();
        uiCue('choice_commit', { force: true });
        fireCommitImpact(e);
        submitDecisionOption(opt);
        return;
      }
      haptic(10);
      armChoice(opt, b);
    };
  }

  function clearInkCommit() {
    if (inkCommit?.timer) clearTimeout(inkCommit.timer);
    inkCommit = null;
    const dock = $('inkCommitDock');
    if (dock) {
      dock.replaceChildren();
      dock.hidden = true;
    }
  }

  function recallInkCommit() {
    if (!inkCommit) return;
    const saved = inkCommit;
    clearInkCommit();
    if (saved.source === 'daily_tactic' || saved.source === 'intimate_console') {
      if (saved.savedTactic) {
        dailyTacticState = { ...saved.savedTactic };
      }
      renderDailyTacticStrip(snapshot?.world, canDecide() && !resting(), current()?.id || '');
      syncDecisionCardsForDailyTactic(snapshot?.world);
      controls();
      sizing();
      haptic(10);
      uiCue('undo', { force: true });
      toast('已收回，可继续调整姿态或重选');
      return;
    }
    pendingItemAttachment = saved.attached || null;
    customOptionBase = saved.optionBase ? cloneSimpleObj(saved.optionBase) : null;
    renderSheetAttachBar();
    const restoreText = saved.rawDraft != null ? saved.rawDraft : saved.text;
    cache.draft = restoreText;
    syncDraftInputs(restoreText);
    renderOptionEditBars(true);
    save();
    controls();
    sizing();
    if (saved.source === 'sheet') {
      openComposerSheet();
      $('sheetInput')?.focus();
    } else {
      $('input')?.focus();
    }
    haptic(10);
    uiCue('undo', { force: true });
    toast('已收回，可继续修改');
  }

  function flushInkCommitNow() {
    if (!inkCommit) return;
    const ready = inkCommit;
    clearInkCommit();
    controls();
    haptic(16);
    uiCue('choice_commit', { force: true });
    void enqueue(ready.text, ready.op || null, ready.optionId || 'CUSTOM', {
      dailyTactic: ready.savedTactic?.stance || ''
    });
  }

  function stageInkCommit({ text, rawDraft, op = null, optionId = 'CUSTOM', source = 'inline', attached = null, optionBase = null, cost = customReserveCost(), savedTactic = null }) {
    clearInkCommit();
    disarmChoice();
    uiCue('tap');
    const dock = $('inkCommitDock');
    if (!dock) {
      void enqueue(text, op, optionId);
      return;
    }
    const card = node('article', 'msg player is-ink-drying');
    card.title = '轻点立即落定，或点右侧收回';

    const head = node('div', 'ink-dry-head');
    const costLabel = cost ? ('-' + cost + ' 体力 · ') : '';
    const moveComps = Array.isArray(op?.companions) ? op.companions.filter(Boolean) : [];
    const moveLabel = (op?.code === 'move_player' && op.destination)
      ? ('📍 前往' + placeShortLabel(op.destination) + (moveComps.length ? ('·携' + moveComps.join('、')) : '') + ' · ')
      : '';
    head.append(node('span', 'ink-dry-status', moveLabel + costLabel + '墨迹未干 · 轻点立即落定'));
    const recallBtn = node('button', 'ink-recall-btn', '收回');
    recallBtn.type = 'button';
    recallBtn.onclick = e => {
      e.stopPropagation();
      recallInkCommit();
    };
    head.append(recallBtn);

    const body = node('div', 'text');
    const parts = String(text || '').split(/([（(][^）)\r\n]+[）)])/g);
    for (const part of parts) {
      if (!part) continue;
      if (/^[（(][^）)\r\n]+[）)]$/.test(part)) body.append(node('span', 'player-bracket', part));
      else body.append(document.createTextNode(part));
    }
    body.append(node('span', 'ink-dry-bar'));

    card.append(head, body);
    card.onclick = () => flushInkCommitNow();

    dock.replaceChildren(card);
    dock.hidden = false;

    const timer = setTimeout(() => flushInkCommitNow(), INK_DRY_MS);
    inkCommit = { text, rawDraft, op, optionId, source, attached, optionBase, cost, savedTactic, timer };
    controls();
    latest();
    try { dock.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch (_) {}
  }

  document.addEventListener('pointerdown', e => {
    if (armedChoice && !e.target.closest?.('#choices')) disarmChoice();
  }, { passive: true });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      if (inkCommit) { e.preventDefault(); recallInkCommit(); }
      else if (armedChoice) disarmChoice();
    }
  });

  async function enqueue(text, op = null, optionId = 'CUSTOM', extraOpts = null) {
    if (enqueueBusy || baseBlocked() || !text.trim() || (optionId !== 'BEGIN' && !canDecide())) return;
    enqueueBusy = true;
    controls();
    try {
      const capturedDailyTactic = String(extraOpts?.dailyTactic ?? dailyTacticState?.stance ?? '');
      const local = (!op && PURE_PAUSE_RE.test(text)) || (optionId === 'CUSTOM' && (!op || op.code === 'use_recovery_item') && PURE_RECOVERY_RE.test(text));
      const cl = snapshot?.cluster;
      const nonClusterCadence = Boolean(
        snapshot?.preferences?.settlement_cadence
        && snapshot.preferences.settlement_cadence !== 'cluster'
      );
      if (cl?.active && (Number(cl.count || 0) >= 6 || cl.glow_state === 'full' || (op && op.code) || local || optionId === 'REST' || (nonClusterCadence && Number(cl.count || 0) > 0))) {
        toast('本场尚有 ' + cl.count + ' 拍未落印，正在自动汇总落印…');
        const sealed = await ensureClusterSealedBeforeOp('auto_before_op', { quiet: true });
        if (!sealed) return;
      }
      if (!local && optionId !== 'REST' && optionId !== 'BEGIN' && !extraOpts?.bypassWager && snapshot?.preferences?.scale_wager_enabled !== false) {
        const openedWager = await maybeOpenScaleWager({ text, op, optionId, dailyTactic: capturedDailyTactic });
        if (openedWager) return;
      }
      if (!local && optionId !== 'REST' && optionId !== 'BEGIN') {
        const neededCost = optionId === 'CUSTOM'
          ? (PURE_RECOVERY_RE.test(text) ? 0 : customReserveCost())
          : optionCost(optionId);
        const provUsed = provisionalStaminaUsed();
        if (resting() || !afford(neededCost)) {
          if (optionId === 'CUSTOM' && !op && !cache.draft) {
            cache.draft = text;
            syncDraftInputs(text);
            save();
          }
          controls();
          toast(resting() ? '当前可免费暂停、休息或使用恢复道具' : ('当前可用体力不足以暂扣 ' + neededCost + ' 体力（本场已暂记 ' + provUsed + '）'));
          return;
        }
      }
      const selected = { segment_id: optionId === 'BEGIN' ? '' : (snapshot?.playback?.segment_id || ''), option_id: optionId };
      unlock();
      cache.pending = {
        request_id: 'live-' + (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + '-' + Math.random().toString(36).slice(2)),
        base_revision: snapshot.revision,
        save_epoch: cache.epoch,
        entry_mode: 'live_interaction',
        action: text,
        selection: selected,
        ...(op ? { operation: op } : {}),
        ...(extraOpts?.wagerId ? { wager_id: extraOpts.wagerId } : {})
      };
      const keepDraft = local && Boolean(cache.draft) && cache.draft.trim() !== text.trim();
      if (optionId === 'CUSTOM' && !op && !keepDraft) cache.draft = '';
      missing = false;
      mismatch = false;
      if (!save()) {
        cache.pending = null;
        if (!keepDraft) cache.draft = text;
        controls();
        return;
      }
      if (optionId === 'CUSTOM') {
        clearCustomOptionBase();
        syncDraftInputs(keepDraft ? cache.draft : '');
        if ($('input')) $('input').style.height = 'auto';
        if ($('sheetInput')) $('sheetInput').style.height = 'auto';
        if (composerSheetOpen) closeComposerSheet();
      } else if (customOptionBase) {
        clearCustomOptionBase();
      }
      await dispatch();
    } finally {
      enqueueBusy = false;
      controls();
    }
  }

  function syncVoicePlaybackPref(enabled) {
    void api('preferences', { voice_playback_enabled: !!enabled }).then(res => {
      if (snapshot && res?.preferences) snapshot.preferences = res.preferences;
    }).catch(() => {});
  }

  function toggleVoice() {
    haptic(8);
    unlock();
    cache.voice = !cache.voice;
    save();
    syncVoicePlaybackPref(cache.voice);
    if (!cache.voice) {
      stopVoice();
      stopCharGreeting();
      toast('语音已静音');
    } else {
      toast('语音已开启');
      if (audioMessage) void speak(audioMessage.m, audioMessage.id);
    }
    controls();
  }

  // Wire HUD, Navigation Dock & Tabs
  $('sceneLocationBtn').onclick = () => openHub('map');
  $('staminaHud').onclick = () => openHub('host');
  if ($('hudQuotaBtn')) {
    $('hudQuotaBtn').onclick = () => {
      haptic(8);
      uiCue('sheet_open');
      openConnectionDialog({ focusQuota: true });
    };
  }
  $('hudVoiceBtn').onclick = toggleVoice;
  $('settingsBtn').onclick = () => openHub('system');
  $('world').onclick = () => openHub(activeHubTab || 'host');

  document.querySelectorAll('[data-hub-tab]').forEach(btn => {
    btn.onclick = () => openHub(btn.dataset.hubTab);
  });
  document.querySelectorAll('#worldTabs .hub-tab').forEach(btn => {
    btn.onclick = () => {
      haptic(8);
      uiCue('tab');
      const prevTab = activeHubTab;
      if (btn.dataset.tab !== activeHubTab) leaveWardrobeShop();
      activeHubTab = btn.dataset.tab;
      if (activeHubTab === 'shop') void loadShop(false, { silentStart: true });
      renderWorld(true);
      if (activeHubTab === 'roster') {
        if (prevTab !== 'roster') playCharGreeting(selectedChar, { manual: false });
      } else {
        stopCharGreeting();
      }
    };
  });

  const openHistorySheet = () => { haptic(8); uiCue('sheet_open'); renderHistoryDialog(); openSheetDialog($('historyDialog')); };
  $('dockHistoryBtn').onclick = openHistorySheet;
  $('history').onclick = openHistorySheet;
  if ($('playbackHistoryBtn')) $('playbackHistoryBtn').onclick = openHistorySheet;
  function openUndoConfirmDialog() {
    const info = snapshot?.undo;
    if (!info || !info.available) {
      uiCue('warn');
      toast('当前没有可撤回的上一幕');
      return;
    }
    const dlg = $('undoConfirmDialog');
    if (!dlg) return;
    uiCue('sheet_open');
    const latest = info.latest || {};
    const cnt = Number(info.count || 1);
    const targetEl = $('undoConfirmTarget');
    if (targetEl) {
      const loc = latest.location ? (' · ' + latest.location) : '';
      const rnd = latest.round ? ('第 ' + latest.round + ' 回合') : '上一幕前';
      const zOps = Array.isArray(info.affected_zero_turn_ops) ? info.affected_zero_turn_ops : [];
      const zNote = zOps.length ? (' 注意：同时会回退上一幕之后的零回合操作（' + zOps.join('、') + '）。') : '';
      targetEl.textContent = '将回溯至「' + rnd + loc + '」（当前共留存 ' + cnt + ' 步连续撤回节点）。' + zNote;
    }
    const quoteEl = $('undoConfirmInputQuote');
    if (quoteEl) {
      const inp = String(latest.player_input || '').trim();
      quoteEl.textContent = inp ? ('上一幕行动输入：「' + inp + '」') : '';
      quoteEl.hidden = !inp;
    }
    if ($('undoConfirmError')) $('undoConfirmError').textContent = '';
    openSheetDialog(dlg);
  }

  if ($('undoTurnBtn')) {
    $('undoTurnBtn').onclick = () => {
      if (baseBlocked() || archiveBusy) return;
      haptic(10);
      openUndoConfirmDialog();
    };
  }
  if ($('confirmUndoTurnBtn')) {
    $('confirmUndoTurnBtn').onclick = async () => {
      if (baseBlocked() || archiveBusy) return;
      haptic(16);
      uiCue('undo', { force: true });
      archiveBusy = true;
      posting = true;
      if ($('undoConfirmError')) $('undoConfirmError').textContent = '';
      controls();
      const isClusterPop = snapshot?.undo?.mode === 'cluster_pop';
      intentionalEpochSwitch = !isClusterPop;
      let restoredInput = '';
      let undoneOk = false;
      try {
        const reqId = 'undo-' + (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36));
        const res = await api('undo', {
          save_epoch: cache.epoch,
          confirm: 'undo_last_turn',
          request_id: reqId
        });
        if (res?.mode === 'cluster_pop') intentionalEpochSwitch = false;
        restoredInput = String(res?.restored_input || '').trim();
        undoneOk = true;
        if ($('undoConfirmDialog')?.open) closeSheetDialog($('undoConfirmDialog'));
        if ($('newGameDialog')?.open) closeSheetDialog($('newGameDialog'));
      } catch (e) {
        intentionalEpochSwitch = false;
        uiCue('warn', { force: true });
        if ($('undoConfirmError')) $('undoConfirmError').textContent = e.message;
        else error = e.message;
      } finally {
        archiveBusy = false;
        posting = false;
        await restore({ preserveError: true });
      }
      if (undoneOk) {
        if (restoredInput && $('input')) {
          syncDraftInputs(restoredInput);
          save();
          syncInputHeight($('input'));
          deckCollapsed = false;
          customComposerExpanded = true;
          controls();
          requestAnimationFrame(() => { sizing(); });
          toast('已撤回上一幕，体力与记忆已复原，原输入已放回输入框');
        } else {
          toast('已撤回上一幕，体力与记忆已复原，下次行动将切换干净窗口');
        }
      }
    };
  }
  if ($('deckToggleBtn')) {
    $('deckToggleBtn').onclick = () => {
      haptic(8);
      uiCue('sheet_close');
      deckCollapsed = true;
      controls();
      sizing();
    };
  }
  if ($('deckCollapsedBar')) {
    $('deckCollapsedBar').onclick = () => {
      haptic(8);
      uiCue('sheet_open');
      deckCollapsed = false;
      controls();
      requestAnimationFrame(() => {
        sizing();
        latest();
      });
    };
  }
  if ($('customFormToggle')) {
    $('customFormToggle').onclick = () => {
      haptic(6);
      if (isMobileViewport()) {
        openComposerSheet({ focus: true });
        return;
      }
      customComposerExpanded = !customComposerExpanded;
      uiCue(customComposerExpanded ? 'sheet_open' : 'sheet_close');
      controls();
      requestAnimationFrame(() => {
        sizing();
        if (customComposerExpanded) $('input')?.focus();
      });
    };
  }
  document.querySelectorAll('#historyFilters .filter-pill').forEach(btn => {
    btn.onclick = () => {
      haptic(6);
      uiCue('tab');
      historyFilter = btn.dataset.filter;
      renderHistoryDialog();
    };
  });

  if ($('portraitVoiceBtn')) {
    $('portraitVoiceBtn').dataset.sfxHandled = '1';
    $('portraitVoiceBtn').onclick = () => {
      if (!portraitName) return;
      haptic(8);
      playCharGreeting(portraitName, { manual: true });
    };
  }

  $('portraitStatsBtn').onclick = () => {
    const target = portraitName;
    $('portraitDialog').close();
    openHub('roster', target);
  };

  // Wire Gameplay & Action Controls
  $('rest').onclick = () => { haptic(14); uiCue('choice_commit', { force: true }); void enqueue('继续休息', null, 'REST'); };
  $('useRecovery').onclick = () => {
    if ($('useRecovery').disabled) return;
    haptic(14);
    uiCue('reward', { force: true });
    void enqueue('使用恢复道具 ' + $('recoveryItem').value, { code: 'use_recovery_item', item_id: $('recoveryItem').value });
  };
  $('recoveryItem').onchange = controls;
  $('cancelTask').onclick = async () => {
    if (posting || !snapshot?.task) return;
    haptic(12);
    uiCue('warn', { force: true });
    posting = true;
    controls();
    try { await api('tasks/' + encodeURIComponent(snapshot.task.request_id) + '/cancel', {}); toast('已取消并退还预扣'); }
    catch (e) { error = e.message; }
    finally { posting = false; await restore({ preserveError: true }); }
  };
  $('advance').onclick = () => void advance();
  $('begin').onclick = () => { haptic(14); uiCue('choice_commit', { force: true }); void enqueue('继续当前剧情', null, 'BEGIN'); };
  $('voiceToggle').onclick = toggleVoice;
  $('replayVoice').onclick = () => {
    if (!audioMessage) return;
    haptic(8);
    unlock(true);
    const wasMuted = !cache.voice;
    cache.voice = true;
    save();
    if (wasMuted) syncVoicePlaybackPref(true);
    void speak(audioMessage.m, audioMessage.id);
  };

  if ($('messages')) {
    let galMsgScrollRaf = 0;
    $('messages').addEventListener('scroll', () => {
      if (!isGalgameMobileActive()) return;
      lastGalScrollAt = Date.now();
      if (!galMsgScrollRaf) {
        galMsgScrollRaf = requestAnimationFrame(() => {
          galMsgScrollRaf = 0;
          syncGalMessagesScrollState();
        });
      }
    }, { passive: true });
  }
  $('stream').addEventListener('click', e => {
    if (isGalgameMobileActive() && (Date.now() - lastGalScrollAt < 260 || Date.now() - lastGalGestureAt < 320)) return;
    const prevBeat = e.target.closest('.msg.is-gal-prev');
    if (prevBeat && (prefs.stageMode || 'galgame') === 'galgame' && !e.target.closest('button,a,.subtext-ruby')) {
      haptic(8);
      renderHistoryDialog();
      openSheetDialog($('historyDialog'));
      return;
    }
    if (e.target.closest('button,a,input,textarea,select,summary,details,.is-ink-drying,.subtext-ruby') || getSelection()?.toString()) return;
    if ($('lorePopover') && !$('lorePopover').hidden) {
      closeLorePopover();
      return;
    }
    if ($('galgameBuffPopover') && !$('galgameBuffPopover').hidden) {
      closeGalBuffPopover();
      return;
    }
    void advance({ x: e.clientX, y: e.clientY });
  });
  $('stream').addEventListener('keydown', e => {
    if (e.target === $('stream') && ['Enter', ' '].includes(e.key)) {
      e.preventDefault();
      void advance();
    }
  });

  // Neon Boudoir Galgame Stage Interactive Bindings
  if ($('galgameStage')) {
    $('galgameStage').addEventListener('click', e => {
      if (Date.now() - lastGalGestureAt < 320) return;
      if (e.target.closest('button,a')) return;
      if (galgameExpanded) {
        haptic(6);
        galgameExpanded = false;
        renderGalgameStage(snapshot?.world);
        return;
      }
      if ($('galgameBuffPopover') && !$('galgameBuffPopover').hidden) {
        closeGalBuffPopover();
        return;
      }
      void advance({ x: e.clientX, y: e.clientY });
    });
  }
  if ($('galgameBpmPill')) {
    const openBriefFromBpm = (e) => {
      e.stopPropagation();
      haptic(8);
      openSceneBriefDialog();
    };
    $('galgameBpmPill').addEventListener('click', openBriefFromBpm);
    $('galgameBpmPill').addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openBriefFromBpm(e);
      }
    });
  }
  // Mobile Galgame Natural Swipe & Portrait Long-Press Gestures (Edge-Safe > 28px From Android Back-Swipe Zone)
  (() => {
    const bindStageSwipe = (targetEl) => {
      if (!targetEl || typeof targetEl.addEventListener !== 'function') return;
      let sx = 0, sy = 0, st = 0, tracking = false, inScrollable = false, longPressTimer = null;
      const clearLongPress = () => {
        if (longPressTimer) {
          clearTimeout(longPressTimer);
          longPressTimer = null;
        }
      };
      targetEl.addEventListener('touchstart', e => {
        clearLongPress();
        if (!isGalgameMobileActive() || e.touches.length !== 1) return;
        if (document.body.classList.contains('mode-empty') || document.body.classList.contains('kb-open')) return;
        if (document.body.classList.contains('mode-decision') && document.body.classList.contains('is-deck-open')) return;
        const t = e.touches[0];
        const vw = window.innerWidth || 0;
        if (t.clientX < 28 || (vw > 0 && t.clientX > vw - 28)) return;
        sx = t.clientX;
        sy = t.clientY;
        st = Date.now();
        tracking = true;
        inScrollable = Boolean(e.target?.closest?.('#messages, #galgameThoughtRail, #galgameBuffPopover, button, a, input, textarea'));
        const vh = window.innerHeight || 720;
        if (!inScrollable && !galgameExpanded && sy > 56 && sy < vh * 0.62) {
          longPressTimer = setTimeout(() => {
            longPressTimer = null;
            if (!tracking || galgameExpanded) return;
            tracking = false;
            lastGalGestureAt = Date.now();
            haptic(10);
            uiCue('tap');
            galgameExpanded = true;
            renderGalgameStage(snapshot?.world);
          }, 460);
        }
      }, { passive: true });
      targetEl.addEventListener('touchmove', e => {
        if (!longPressTimer || !e.touches.length) return;
        const t = e.touches[0];
        if (Math.hypot(t.clientX - sx, t.clientY - sy) > 12) clearLongPress();
      }, { passive: true });
      targetEl.addEventListener('touchend', e => {
        clearLongPress();
        if (!tracking) return;
        tracking = false;
        const t = e.changedTouches && e.changedTouches[0];
        if (!t) return;
        const dx = t.clientX - sx;
        const dy = t.clientY - sy;
        const dt = Date.now() - st;
        if (dt > 650) return;
        const vh = window.innerHeight || 720;
        if (galgameExpanded) {
          if (dy > 56 && Math.abs(dx) < 56) {
            lastGalGestureAt = Date.now();
            haptic(6);
            uiCue('sheet_close');
            galgameExpanded = false;
            renderGalgameStage(snapshot?.world);
          }
          return;
        }
        if (!inScrollable && sy < vh * 0.62 && dy < -64 && Math.abs(dx) < 48) {
          lastGalGestureAt = Date.now();
          haptic(8);
          uiCue('tap');
          galgameExpanded = true;
          renderGalgameStage(snapshot?.world);
          return;
        }
        if (!inScrollable && sy < vh * 0.62 && dy > 62 && Math.abs(dx) < 48 && Date.now() - lastGalScrollAt > 260) {
          lastGalGestureAt = Date.now();
          openHistorySheet();
          return;
        }
        if (dx > 68 && Math.abs(dy) < 42 && Date.now() - lastGalScrollAt > 260) {
          lastGalGestureAt = Date.now();
          openHistorySheet();
        }
      }, { passive: true });
      targetEl.addEventListener('touchcancel', () => { clearLongPress(); tracking = false; }, { passive: true });
    };
    bindStageSwipe($('galgameStage'));
    bindStageSwipe($('stream'));
  })();
  if ($('galgameExpandBtn')) {
    $('galgameExpandBtn').onclick = e => {
      e.stopPropagation();
      haptic(8);
      galgameExpanded = !galgameExpanded;
      renderGalgameStage(snapshot?.world);
    };
  }
  if ($('galgameGazeCloseBtn')) {
    $('galgameGazeCloseBtn').onclick = e => {
      e.stopPropagation();
      haptic(6);
      galgameExpanded = false;
      renderGalgameStage(snapshot?.world);
    };
  }
  if ($('galgameBriefBtn')) {
    $('galgameBriefBtn').onclick = e => {
      e.stopPropagation();
      haptic(8);
      openSceneBriefDialog();
    };
  }
  if ($('galgameModeToggle')) {
    $('galgameModeToggle').onclick = e => {
      e.stopPropagation();
      haptic(8);
      prefs.stageMode = (prefs.stageMode || 'galgame') === 'galgame' ? 'stream' : 'galgame';
      galgameExpanded = false;
      savePrefs();
      if (prefs.stageMode === 'galgame') syncGalgameBeatOnSwitch();
      render();
      controls();
      latest(true);
      toast(prefs.stageMode === 'galgame' ? '已切换至单句焦点 Galgame 舞台' : '已切换至连续长文流');
    };
  }
  if ($('galgameHistoryBtn')) {
    $('galgameHistoryBtn').onclick = e => {
      e.stopPropagation();
      haptic(8);
      renderHistoryDialog();
      openSheetDialog($('historyDialog'));
    };
  }
  if ($('galgameFullPortraitBtn')) {
    $('galgameFullPortraitBtn').onclick = e => {
      e.stopPropagation();
      haptic(8);
      const hero = galgameHeroTarget || primaryPortraitHero(snapshot?.world);
      if (hero && hasCharacterPortrait(hero)) {
        showPortrait(hero, galgameOutfitFile || '');
      } else if (snapshot?.world?.location) {
        openSceneLens(snapshot.world.location);
      }
    };
  }
  if ($('galgameOutfits')) {
    $('galgameOutfits').addEventListener('click', e => {
      const btn = e.target.closest('button[data-gal-outfit]');
      if (!btn) return;
      e.stopPropagation();
      haptic(8);
      galgameOutfitFile = btn.dataset.galOutfit || '';
      renderGalgameStage(snapshot?.world);
    });
  }

  async function submitDraftFromComposer(source = 'inline') {
    const rawDraft = source === 'sheet' ? ($('sheetInput')?.value || '') : ($('input')?.value || '');
    if (composerBranchMode === 'micro') {
      if (!rawDraft.trim()) return;
      await sendMicroBeat(rawDraft, source);
      return;
    }
    const attached = pendingItemAttachment;
    if (baseBlocked() || (!rawDraft.trim() && !attached)) return;
    const meta = resolveComposerSubmissionMeta(rawDraft, attached);
    if (!meta.isPause && !meta.isPureRec && (resting() || !afford(meta.cost))) {
      toast(resting() ? '当前可免费暂停、休息或使用恢复道具' : ('当前体力不足以暂扣 ' + meta.cost + ' 体力'));
      return;
    }
    haptic(14);
    const finalText = meta.submitText;
    const cost = meta.cost;
    const op = meta.submitOp;
    const optionId = meta.optionId;
    const savedOptionBase = meta.base ? cloneSimpleObj(meta.base) : null;

    if (composerSheetOpen) closeComposerSheet();
    pendingItemAttachment = null;
    customOptionBase = null;
    stashedDraftBeforeOptionLoad = null;
    movePickerOpenInline = false;
    movePickerOpenSheet = false;
    dismissedMoveSuggestDest = '';
    renderSheetAttachBar();
    renderMoveQuickPickers(snapshot?.world);
    renderBracketChips(snapshot?.world, true);
    renderOptionEditBars(true);

    if (meta.isPause || prefs.confirmMode === 'off') {
      cache.draft = '';
      syncDraftInputs('');
      if ($('input')) $('input').style.height = 'auto';
      if ($('sheetInput')) $('sheetInput').style.height = 'auto';
      save();
      void enqueue(finalText, op, optionId);
      return;
    }
    cache.draft = '';
    syncDraftInputs('');
    if ($('input')) $('input').style.height = 'auto';
    if ($('sheetInput')) $('sheetInput').style.height = 'auto';
    save();
    stageInkCommit({ text: finalText, rawDraft, op, optionId, source, attached, optionBase: savedOptionBase, cost });
  }

  let draftSyncTimer = null;
  function scheduleDraftControlsSave() {
    if (draftSyncTimer !== null) clearTimeout(draftSyncTimer);
    draftSyncTimer = setTimeout(() => {
      draftSyncTimer = null;
      save();
      controls();
      sizing();
    }, 150);
  }

  $('form').onsubmit = async e => {
    e.preventDefault();
    await submitDraftFromComposer('inline');
  };
  $('input').addEventListener('focus', () => {
    if (isMobileViewport() && !composerSheetOpen && !$('input').disabled) {
      $('input').blur?.();
      openComposerSheet({ focus: true });
    }
  });
  $('input').addEventListener('input', () => {
    syncDraftInputs($('input').value, $('input'));
    syncInputHeight($('input'));
    scheduleDraftControlsSave();
  });
  $('input').addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      $('form').requestSubmit();
    }
  });

  if ($('expandComposerBtn')) {
    $('expandComposerBtn').onclick = () => {
      haptic(6);
      openComposerSheet({ focus: true });
    };
  }
  if ($('sheetCloseBtn')) {
    $('sheetCloseBtn').onclick = () => {
      haptic(6);
      closeComposerSheet();
    };
  }
  if ($('composerSheetBackdrop')) {
    $('composerSheetBackdrop').onclick = () => {
      haptic(6);
      closeComposerSheet();
    };
  }
  if ($('sheetContextPeek')) {
    $('sheetContextPeek').onclick = () => {
      haptic(4);
      $('sheetContextPeek').classList.toggle('is-expanded');
      if (composerSheetOpen && $('sheetInput')) syncInputHeight($('sheetInput'));
    };
  }
  if ($('sheetInput')) {
    $('sheetInput').addEventListener('input', () => {
      syncDraftInputs($('sheetInput').value, $('sheetInput'));
      syncInputHeight($('sheetInput'));
      const hasContent = composerBranchMode === 'micro'
        ? Boolean($('sheetInput').value.trim())
        : Boolean($('sheetInput').value.trim() || pendingItemAttachment);
      const pg = progression();
      const meta = resolveComposerSubmissionMeta($('sheetInput').value, pendingItemAttachment);
      if ($('sheetSendCost')) {
        $('sheetSendCost').textContent = composerBranchMode === 'micro'
          ? '0 体力'
          : (meta.isPause ? '免费暂停' : meta.isPureRec ? '免费恢复' : (pg ? (meta.cost > 0 ? ('-' + meta.cost + ' 体力') : '护航 0') : '提交'));
      }
      if ($('sheetSendBtn')) {
        $('sheetSendBtn').disabled = composerBranchMode === 'micro'
          ? (!hasContent || baseBlocked() || microBeatBusy)
          : (!hasContent || blocked() || (!meta.isPause && !meta.isPureRec && (resting() || !afford(meta.cost))));
      }
      scheduleDraftControlsSave();
    });
    $('sheetInput').addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && !e.isComposing) {
        e.preventDefault();
        void submitDraftFromComposer('sheet');
      }
    });
  }
  if ($('sheetSendBtn')) {
    $('sheetSendBtn').onclick = () => void submitDraftFromComposer('sheet');
  }

  $('refresh').onclick = async () => { haptic(8); await restore(); toast('已同步现场进度'); };
  $('checkPending').onclick = () => void restore();
  $('resendPending').onclick = dispatch;
  $('editPending').onclick = () => {
    if (!cache.pending || !missing || mismatch || posting || polling) return;
    const merged = [cache.pending.action, cache.draft].filter(Boolean).join('\n');
    cache.pending = null;
    syncDraftInputs(merged);
    syncInputHeight($('input'));
    save();
    controls();
    if (isMobileViewport()) openComposerSheet({ focus: true });
  };
  async function runRetry(resumeStage2) {
    if (baseBlocked() || !snapshot?.task?.request_id) return;
    haptic(12);
    if (resumeStage2 && retainedPreview && Array.isArray(retainedPreview.messages) && retainedPreview.messages.length > 0) {
      resumeRetainedContext = {
        request_id: retainedPreview.request_id,
        messages: retainedPreview.messages.slice(),
        revealed: retainedPreview.revealed || 1,
        action: retainedPreview.action || '',
        selection: retainedPreview.selection || null
      };
      inlineSettleOpen = false;
      inlineSettleDiagLoadedReqId = '';
    } else if (!resumeStage2) {
      clearStagedState({ keepToast: false });
      curtainTrackedReqId = '';
    }
    posting = true;
    controls();
    const payload = resumeStage2 ? { resume_stage2: true } : { resume_stage2: false };
    try { await api('tasks/' + encodeURIComponent(snapshot.task.request_id) + '/retry', payload); }
    catch (e) {
      resumeRetainedContext = null;
      error = e.message;
    }
    finally { posting = false; await restore({ preserveError: true }); }
  }
  async function runReviewDecision(decision) {
    const task = snapshot?.task;
    if (posting || polling || !online || !task || task.status !== 'awaiting_review' || !task.request_id) return;
    haptic(12);
    reviewOverlayRequested = false;
    if (decision === 'regenerate' || decision === 'cancel') {
      clearStagedState({ keepToast: false });
    }
    posting = true;
    error = '';
    controls();
    try {
      await api('tasks/' + encodeURIComponent(task.request_id) + '/review-decision', { decision });
      if (decision === 'regenerate') toast('已附定向纠偏提示，正在重新演播本幕……');
      else if (decision === 'accept_with_correction') toast('本幕已留存入档，下轮将自动温和回拉');
      else if (decision === 'cancel') toast('已撤回本幕，预扣体力全额退还');
    } catch (e) {
      error = e.message;
      toast('裁决操作失败：' + e.message);
    } finally {
      posting = false;
      await restore({ preserveError: true });
    }
  }
  $('retry').onclick = () => void runRetry(Boolean(snapshot?.task?.has_stage1_checkpoint));

  const switchActionTab = tab => {
    activeActionTab = tab === 'give' ? 'give' : 'move';
    document.querySelectorAll('#actionTabs [data-action-tab]').forEach(b => {
      b.setAttribute('aria-selected', String(b.dataset.actionTab === activeActionTab));
    });
    if ($('moveForm')) $('moveForm').hidden = activeActionTab !== 'move';
    if ($('giveForm')) $('giveForm').hidden = activeActionTab !== 'give';
    syncTabRailIndicator($('actionTabs'));
  };
  document.querySelectorAll('#actionTabs [data-action-tab]').forEach(b => {
    b.onclick = () => { haptic(8); switchActionTab(b.dataset.actionTab); };
  });

  const openActionSheet = (tab = '') => {
    if (blocked()) return;
    haptic(8);
    if (tab) switchActionTab(tab);
    else switchActionTab(activeActionTab);
    $('actionStatus').textContent = '可直接启程前往，或点「附带到自由输入」边写剧情边换地点。';
    render();
    openSheetDialog($('actionDialog'));
    requestAnimationFrame(() => syncTabRailIndicator($('actionTabs'), { instant: true }));
  };
  $('actions').onclick = () => openActionSheet();
  if ($('quickActionBtn')) $('quickActionBtn').onclick = () => openActionSheet();
  if ($('sheetBagBtn')) {
    $('sheetBagBtn').onclick = () => {
      haptic(8);
      closeComposerSheet();
      openHub('bag');
    };
  }
  if ($('sheetMoveBtn')) {
    $('sheetMoveBtn').onclick = () => {
      haptic(8);
      uiCue('tap');
      movePickerOpenSheet = !movePickerOpenSheet;
      renderMoveQuickPickers(snapshot?.world);
      renderBracketChips(snapshot?.world, true);
    };
  }
  if ($('moveAttach')) {
    $('moveAttach').onclick = () => {
      if ($('moveAttach').disabled) return;
      haptic(10);
      uiCue('tap');
      const dest = $('destination').value;
      const comps = normalizeMoveCompanions(selectedMoveCompanions, snapshot?.world);
      $('actionDialog').close();
      attachMoveToComposer(dest, { openSheet: isMobileViewport(), focusInput: true, companions: comps });
    };
  }

  $('moveForm').onsubmit = async e => {
    e.preventDefault();
    if ($('move').disabled) return;
    haptic(14);
    const dest = $('destination').value;
    const comps = normalizeMoveCompanions(selectedMoveCompanions, snapshot?.world);
    const moveOp = buildMoveOperation(dest, comps, snapshot?.world);
    const moveText = formatMoveDefaultAction(dest, comps);
    selectedMoveCompanions = [];
    $('actionDialog').close();
    await enqueue(moveText, moveOp);
  };
  $('giveForm').onsubmit = async e => {
    e.preventDefault();
    if ($('give').disabled) return;
    haptic(14);
    const id = $('item').value, who = $('recipient').value;
    const item = (snapshot?.world?.items || []).find(i => i && i.id === id);
    if (!item) {
      toast('该物品状态已变更，请重新选择');
      controls();
      return;
    }
    $('actionDialog').close();
    await enqueue('把' + item.name + '整组交给' + who, { code: 'transfer_item', item_id: id, recipient: who });
  };
  $('destination').onchange = () => {
    const val = $('destination').value;
    $('moveCards')?.querySelectorAll('.place-chip').forEach(b => b.setAttribute('aria-pressed', String(b.textContent === val)));
    controls();
  };
  $('item').onchange = controls;
  $('recipient').onchange = controls;

  function clearArchiveArm() {
    archiveArmKey = '';
    if (archiveArmTimer) {
      clearTimeout(archiveArmTimer);
      archiveArmTimer = null;
    }
  }

  function armArchiveAction(key) {
    clearArchiveArm();
    archiveArmKey = key;
    archiveArmTimer = setTimeout(() => {
      archiveArmKey = '';
      archiveArmTimer = null;
      renderArchiveDialog();
    }, 5000);
  }

  function formatArchiveBytes(n) {
    const num = Number(n) || 0;
    if (num < 1024) return num + ' B';
    if (num < 1024 * 1024) return (num / 1024).toFixed(1) + ' KB';
    return (num / (1024 * 1024)).toFixed(2) + ' MB';
  }

  function formatHeroinesCompact(panelSummary) {
    const hs = panelSummary?.heroines || {};
    return PEOPLE.map(name => {
      const row = hs[name] || {};
      const short = name.slice(-1);
      return `${short} 好${row['好感'] ?? 0}/羞${row['羞耻'] ?? 100}/堕${row['堕落'] ?? 0}`;
    }).join(' · ');
  }

  function switchArchiveTab(tab) {
    archiveTab = tab === 'saves' ? 'saves' : 'newgame';
    clearArchiveArm();
    $('archiveTabs')?.querySelectorAll('[data-archive-tab]').forEach(btn => {
      btn.setAttribute('aria-selected', String(btn.dataset.archiveTab === archiveTab));
    });
    if ($('archiveTabNewGame')) $('archiveTabNewGame').hidden = archiveTab !== 'newgame';
    if ($('archiveTabSaves')) $('archiveTabSaves').hidden = archiveTab !== 'saves';
    renderArchiveDialog();
    syncTabRailIndicator($('archiveTabs'));
  }

  // An incompatible live save has no playable snapshot. Only the archive may recover it.
  function archiveBlocked() {
    if (!archivePrologues || archivePrologues.save_epoch !== archiveSaves?.save_epoch) return true;
    if (!archivePrologues.incompatible) return baseBlocked();
    return posting || polling || progressing || catchingUp || !storageOK || !!inkCommit || !!cache.pending || active();
  }

  function renderArchiveNewGame() {
    const data = archivePrologues;
    const scenarios = Array.isArray(data?.scenarios) ? data.scenarios : [];
    const canReroll = data?.can_reroll === true;
    const curTitle = data?.current?.title || snapshot?.world?.prologue?.title || '未命名序幕';
    const curSid = data?.current?.scenario_id || '';

    const rerollRow = $('archiveRerollRow');
    if (rerollRow) {
      rerollRow.hidden = !canReroll;
      if ($('archiveCurrentBrief')) {
        $('archiveCurrentBrief').textContent = `当前序幕：${curTitle}（尚未行动）`;
      }
    }

    const randomCard = $('archiveRandomCard');
    if (randomCard) {
      const isRand = !archiveSelectedScenario || archiveSelectedScenario === 'random';
      randomCard.classList.toggle('is-selected', isRand);
      randomCard.setAttribute('aria-pressed', String(isRand));
    }

    $('archiveHeroFilter')?.querySelectorAll('[data-hero]').forEach(pill => {
      pill.classList.toggle('is-active', pill.dataset.hero === archiveFilterHero);
    });

    const grid = $('archiveScenarioGrid');
    if (grid) {
      grid.replaceChildren();
      const filtered = scenarios.filter(sc => {
        if (archiveFilterHero === 'all') return true;
        if (archiveFilterHero === '多人同场' || archiveFilterHero === '全员家宴') {
          return sc.heroine === '多人同场' || sc.heroine === '全员家宴' || (Array.isArray(sc.present_actors) && sc.present_actors.length >= 2);
        }
        return sc.heroine === archiveFilterHero;
      });
      if (!filtered.length) {
        grid.append(node('p', 'muted archive-empty', scenarios.length ? '该筛选下暂无开局。' : '正在读取 12 幕开局池…'));
      } else {
        for (const sc of filtered) {
          const btn = node('button', 'archive-scenario-card');
          btn.type = 'button';
          const selected = archiveSelectedScenario === sc.id;
          btn.classList.toggle('is-selected', selected);
          btn.setAttribute('aria-pressed', String(selected));
          const head = node('div', 'archive-sc-head');
          const heroShort = CHAR_META[sc.heroine]?.shortBadge;
          const heroLabel = heroShort ? `${sc.heroine} · ${heroShort}` : (sc.heroine || '主线');
          head.append(
            node('span', 'archive-sc-hero', heroLabel),
            node('span', 'archive-sc-meta', `${sc.weekday || ''} ${sc.time || ''} · ${sc.location || ''}`.trim())
          );
          const titleRow = node('div', 'archive-sc-title-row');
          titleRow.append(node('strong', 'archive-sc-title', sc.title || sc.id));
          if (sc.id === curSid) titleRow.append(node('span', 'archive-sc-now', '当前'));
          btn.append(head, titleRow);
          if (sc.summary) btn.append(node('p', 'archive-sc-summary', sc.summary));
          btn.onclick = () => {
            haptic(8);
            archiveSelectedScenario = sc.id;
            resetRequest = null;
            clearArchiveArm();
            renderArchiveNewGame();
          };
          grid.append(btn);
        }
      }
    }

    const confirmBtn = $('confirmNewGame');
    const noteEl = $('archiveNewGameNote');
    if (confirmBtn) {
      const picked = scenarios.find(s => s.id === archiveSelectedScenario);
      const isRand = !picked;
      const armed = archiveArmKey === 'newgame';
      confirmBtn.classList.toggle('is-armed', armed);
      confirmBtn.disabled = archiveBlocked() || archiveBusy;
      if (canReroll) {
        confirmBtn.textContent = isRand ? '🎲 免费重摇随机序幕' : `免费切换至「${picked.title}」`;
        if (noteEl) noteEl.textContent = '当前尚未产生正式行动，切换或重摇序幕不会生成多余空档备份。';
      } else if (armed) {
        confirmBtn.textContent = isRand ? '再次轻触确认 · 开启随机新档' : `再次轻触确认 · 开启「${picked.title}」`;
        if (noteEl) noteEl.textContent = '确认后自动留档并切换新局。版本不匹配的旧档无法在当前版本恢复。';
      } else {
        confirmBtn.textContent = isRand ? '开启随机盲盒新档' : `开启「${picked.title}」新档`;
        if (noteEl) noteEl.textContent = data?.incompatible ? `当前没有匹配的存档。需要${data.schema_label}。旧档保留，无法直接恢复。` : '重开前自动备份当前进度，只有版本匹配的存档可以回档。';
      }
    }
  }

  function renderArchiveSaves() {
    const liveCard = $('archiveLiveCard');
    const cur = archiveSaves?.current;
    if (liveCard) {
      liveCard.replaceChildren();
      if (cur) {
        const title = node('div', 'archive-live-head');
        title.append(
          node('span', 'archive-slot-badge is-live', '当前进度'),
          node('strong', '', `第${cur.day || 1}天 ${cur.weekday || ''} ${cur.time || ''} · ${cur.location || '徐家主宅'}`.trim()),
          node('span', 'archive-slot-sub', `${cur.actions || 0} 次行动`)
        );
        liveCard.append(title, node('p', 'archive-slot-vitals', formatHeroinesCompact(cur.panel_summary)));
        if (snapshot?.undo?.available) {
          const undoRow = node('div', 'archive-slot-actions');
          const quickUndoBtn = node('button', 'btn-outline archive-slot-btn',
            '撤回上一幕（还可撤回 ' + Number(snapshot.undo.count || 1) + ' 步）');
          quickUndoBtn.type = 'button';
          quickUndoBtn.disabled = archiveBusy || baseBlocked();
          quickUndoBtn.onclick = () => {
            if (archiveBusy || baseBlocked()) return;
            haptic(10);
            openUndoConfirmDialog();
          };
          undoRow.append(quickUndoBtn);
          liveCard.append(undoRow);
        }
      } else {
        liveCard.append(node('p', 'muted', '正在读取当前存档摘要…'));
      }
    }

    const listEl = $('archiveSlotList');
    if (!listEl) return;
    listEl.replaceChildren();
    const slots = Array.isArray(archiveSaves?.slots) ? archiveSaves.slots : [];
    if (!slots.length) {
      listEl.append(node('p', 'muted archive-empty', '尚无存档槽。你可以在上方备注并点击「＋ 存为新档槽」，或在重开新档时自动留存一份快照。'));
      return;
    }

    const kindMeta = {
      manual: { label: '手动档槽', cls: 'is-manual' },
      auto_before_reset: { label: '重开前备份', cls: 'is-auto' },
      auto_before_restore: { label: '回档前备份', cls: 'is-auto' },
      legacy: { label: '旧版备份', cls: 'is-legacy' }
    };

    for (const slot of slots) {
      const card = node('article', 'archive-slot-card');
      const head = node('div', 'archive-slot-head');
      const km = slot.incompatible
        ? { label: '旧版不兼容', cls: 'is-legacy' }
        : (kindMeta[slot.kind] || kindMeta.auto_before_reset);
      head.append(
        node('span', 'archive-slot-badge ' + km.cls, km.label),
        node('strong', 'archive-slot-label', slot.label || slot.id),
        node('span', 'archive-slot-time', slot.created_at || '')
      );
      const metaLine = node('p', 'archive-slot-meta',
        `第${slot.day || 1}天 ${slot.weekday || ''} ${slot.time || ''} · ${slot.location || ''} · ${slot.actions || 0}次行动 · ${formatArchiveBytes(slot.size_bytes)}`.replace(/\s+·\s+·/g, ' · ')
      );
      const vitalsLine = node('p', 'archive-slot-vitals',
        slot.incompatible
          ? (slot.incompatible_reason || '存档版本不匹配，已保留原档，无法回档')
          : formatHeroinesCompact(slot.panel_summary)
      );

      const actionsRow = node('div', 'archive-slot-actions');
      const restoreKey = 'restore:' + slot.id;
      const deleteKey = 'delete:' + slot.id;
      const restoreBtn = node('button', 'btn-outline archive-slot-btn' + (archiveArmKey === restoreKey ? ' is-armed' : ''),
        slot.incompatible ? '不兼容(需新档)' : (archiveArmKey === restoreKey ? '确认回档（自动留存现档）' : '一键回档'));
      restoreBtn.type = 'button';
      restoreBtn.disabled = Boolean(slot.incompatible) || archiveBusy || archiveBlocked();
      restoreBtn.onclick = async () => {
        if (archiveBusy || archiveBlocked()) return;
        haptic(12);
        if (archiveArmKey !== restoreKey) {
          armArchiveAction(restoreKey);
          renderArchiveSaves();
          return;
        }
        clearArchiveArm();
        archiveBusy = true;
        posting = true;
        $('newGameStatus').textContent = '';
        controls();
        renderArchiveSaves();
        intentionalEpochSwitch = true;
        try {
          const reqId = 'restore-' + (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36));
          await api('saves/restore', {
            save_epoch: archiveSaves.save_epoch,
            slot_id: slot.id,
            confirm: 'restore_save',
            request_id: reqId
          });
          $('newGameDialog').close();
          toast('已回档至「' + (slot.label || slot.id) + '」');
        } catch (e) {
          intentionalEpochSwitch = false;
          $('newGameStatus').textContent = e.message;
        } finally {
          archiveBusy = false;
          posting = false;
          await restore({ preserveError: true });
          if ($('newGameDialog').open) await refreshArchiveData();
        }
      };

      const delBtn = node('button', 'btn-danger-outline archive-slot-btn is-del' + (archiveArmKey === deleteKey ? ' is-armed' : ''),
        archiveArmKey === deleteKey ? '确认删除？' : '删除');
      delBtn.type = 'button';
      delBtn.disabled = archiveBusy || baseBlocked();
      delBtn.onclick = async () => {
        if (archiveBusy || baseBlocked()) return;
        haptic(10);
        if (archiveArmKey !== deleteKey) {
          armArchiveAction(deleteKey);
          renderArchiveSaves();
          return;
        }
        clearArchiveArm();
        archiveBusy = true;
        $('newGameStatus').textContent = '';
        controls();
        renderArchiveSaves();
        try {
          const res = await api('saves/' + encodeURIComponent(slot.id), { save_epoch: cache.epoch }, 'DELETE');
          if (archiveSaves && Array.isArray(res?.slots)) archiveSaves.slots = res.slots;
          toast('已删除存档槽');
        } catch (e) {
          $('newGameStatus').textContent = e.message;
        } finally {
          archiveBusy = false;
          controls();
          renderArchiveSaves();
        }
      };

      actionsRow.append(restoreBtn, delBtn);
      card.append(head, metaLine, vitalsLine, actionsRow);
      listEl.append(card);
    }
  }

  function renderArchiveDialog() {
    renderArchiveNewGame();
    renderArchiveSaves();
  }

  async function refreshArchiveData() {
    try {
      const [pro, sav] = await Promise.all([api('prologues'), api('saves')]);
      if (pro.save_epoch !== sav.save_epoch) throw new Error('存档已切换，请重新打开档案室。');
      archivePrologues = pro;
      archiveSaves = sav;
      renderArchiveDialog();
    } catch (e) {
      $('newGameStatus').textContent = '读取档案室失败：' + e.message;
    }
  }

  function openArchiveDialog(initialTab = 'newgame') {
    haptic(10);
    if ($('worldDialog')?.open) $('worldDialog').close();
    $('newGameStatus').textContent = '';
    resetRequest = null;
    archivePrologues = archiveSaves = null;
    archiveSelectedScenario = 'random';
    archiveFilterHero = 'all';
    clearArchiveArm();
    switchArchiveTab(initialTab);
    openSheetDialog($('newGameDialog'));
    requestAnimationFrame(() => syncTabRailIndicator($('archiveTabs'), { instant: true }));
    controls();
    void refreshArchiveData();
  }

  $('newGame').onclick = () => openArchiveDialog('newgame');
  $('archiveRecovery').onclick = () => openArchiveDialog('newgame');
  if ($('archiveQuickBtn')) $('archiveQuickBtn').onclick = () => openArchiveDialog('newgame');

  $('archiveTabs')?.querySelectorAll('[data-archive-tab]').forEach(btn => {
    btn.onclick = () => {
      haptic(6);
      switchArchiveTab(btn.dataset.archiveTab);
    };
  });

  if ($('archiveRandomCard')) {
    $('archiveRandomCard').onclick = () => {
      haptic(8);
      archiveSelectedScenario = 'random';
      resetRequest = null;
      clearArchiveArm();
      renderArchiveNewGame();
    };
  }

  $('archiveHeroFilter')?.querySelectorAll('[data-hero]').forEach(pill => {
    pill.onclick = () => {
      haptic(6);
      archiveFilterHero = pill.dataset.hero || 'all';
      renderArchiveNewGame();
    };
  });

  if ($('rerollPrologueBtn')) {
    $('rerollPrologueBtn').onclick = async () => {
      if (baseBlocked() || archiveBusy) return;
      haptic(12);
      archiveBusy = true;
      posting = true;
      $('newGameStatus').textContent = '';
      controls();
      intentionalEpochSwitch = true;
      try {
        const res = await api('new-game', {
          request_id: 'reroll-' + (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36)),
          save_epoch: cache.epoch,
          confirm: 'new_game',
          reroll_only: true
        });
        $('newGameDialog').close();
        toast('已免费重摇序幕：' + (res?.prologue?.title || '新开局'));
      } catch (e) {
        intentionalEpochSwitch = false;
        $('newGameStatus').textContent = e.message;
      } finally {
        archiveBusy = false;
        posting = false;
        await restore({ preserveError: true });
      }
    };
  }

  if ($('saveSlotCreateBtn')) {
    $('saveSlotCreateBtn').onclick = async () => {
      if (baseBlocked() || archiveBusy) return;
      haptic(12);
      const inp = $('saveSlotLabelInput');
      const label = (inp?.value || '').trim();
      archiveBusy = true;
      $('newGameStatus').textContent = '';
      controls();
      try {
        const res = await runWithClusterSealRetry(() => api('saves/snapshot', { save_epoch: cache.epoch, label }));
        if (inp) inp.value = '';
        if (archiveSaves && Array.isArray(res?.slots)) archiveSaves.slots = res.slots;
        else await refreshArchiveData();
        toast('已存为档槽：' + (res?.slot?.label || '手动存档'));
      } catch (e) {
        $('newGameStatus').textContent = e.message;
      } finally {
        archiveBusy = false;
        controls();
        renderArchiveSaves();
      }
    };
  }

  $('confirmNewGame').onclick = async () => {
    if (archiveBlocked() || archiveBusy) return;
    const canReroll = archivePrologues.can_reroll === true;
    if (!canReroll && archiveArmKey !== 'newgame') {
      haptic(10);
      armArchiveAction('newgame');
      renderArchiveNewGame();
      return;
    }
    clearArchiveArm();
    haptic(16);
    archiveBusy = true;
    posting = true;
    $('newGameStatus').textContent = '';
    controls();
    const chosen = archiveSelectedScenario && archiveSelectedScenario !== 'random' ? archiveSelectedScenario : 'random';
    resetRequest = resetRequest || {
      request_id: (canReroll ? 'reroll-' : 'reset-') + (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36)),
      save_epoch: archivePrologues.save_epoch,
      confirm: 'new_game',
      scenario_id: chosen,
      ...(canReroll ? { reroll_only: true } : {})
    };
    intentionalEpochSwitch = true;
    try {
      const res = await api('new-game', resetRequest);
      resetRequest = null;
      $('newGameDialog').close();
      toast((canReroll ? '已切换序幕：' : '已开启新档：') + (res?.prologue?.title || '随机盲盒'));
    } catch (e) {
      intentionalEpochSwitch = false;
      $('newGameStatus').textContent = e.message + '；可按原编号再次确认。';
    } finally {
      archiveBusy = false;
      posting = false;
      if ($('newGameDialog').open) renderArchiveNewGame();
      await restore({ preserveError: true });
    }
  };

  $('older').onclick = async () => {
    if (posting || polling || progressing || !history.length) return;
    if (history.length >= MAX_HISTORY_TURNS) {
      toast('当前页面已保留最近 ' + MAX_HISTORY_TURNS + ' 段剧情，可在「剧场手记」回溯');
      return;
    }
    haptic(8);
    polling = true;
    controls();
    try {
      const fresh = await api('live?before=' + history[0].sequence);
      if (fresh.save_epoch !== cache.epoch) {
        polling = false;
        await restore();
        return;
      }
      const map = new Map(history.map(t => [t.id, t]));
      fresh.history.forEach(t => map.set(t.id, t));
      history = [...map.values()].sort((a, b) => a.sequence - b.sequence);
      hasOlder = fresh.has_older;
      olderCursor = history[0]?.sequence || 0;
      render();
    } catch (e) {
      error = e.message;
    } finally {
      polling = false;
      controls();
    }
  };

  $('connection').onclick = () => { haptic(8); openConnectionDialog(); };
  for (const [id, action] of [['bridgeStart', 'start'], ['bridgeStop', 'stop']]) {
    $(id).onclick = async () => {
      if (posting) return;
      haptic(10);
      posting = true;
      controls();
      try { await api('bridge/control', { action }); toast(action === 'start' ? '已请求启动桥接' : '已暂停桥接'); }
      catch (e) { error = e.message; }
      finally { posting = false; await restore({ preserveError: true }); }
    };
  }

  async function sendBridgeControl(payload, okMessage) {
    if (posting) return;
    posting = true; haptic(10); controls();
    try {
      await api('bridge/control', payload);
      if (okMessage) toast(okMessage);
    } catch (e) { error = e.message; }
    finally { posting = false; await restore({ preserveError: true }); }
  }
  function parseModelPair(val) {
    const idx = String(val || '').indexOf('::');
    if (idx <= 0) return null;
    return { provider_id: val.slice(0, idx), model_id: val.slice(idx + 2) };
  }

  async function saveAgyConfigPatch(patch, okMessage) {
    if (agyConfigBusy || posting) return null;
    agyConfigBusy = true; haptic(10); controls();
    try {
      const updated = await api('agy-config', patch);
      if (updated && typeof updated === 'object') {
        agyConfigCache = updated;
        agyFormSyncedSig = '';
      }
      if (okMessage) toast(okMessage);
      return updated;
    } catch (e) {
      error = e.message;
      toast('保存失败：' + e.message);
      return null;
    } finally {
      agyConfigBusy = false;
      await restore({ preserveError: true });
    }
  }

  $('storySessionPolicy').onchange = event => {
    const val = event.target.value;
    if (isAgyBridgeMode()) {
      void saveAgyConfigPatch({ session: { policy: val } }, '已更新会话策略（热重载生效）');
      if (snapshot?.bridge?.present) void sendBridgeControl({ action: 'session_policy', session_policy: val });
      return;
    }
    void sendBridgeControl({ action: 'session_policy', session_policy: val }, '已请求更新会话方式');
  };
  $('storySessionReset').onclick = () => sendBridgeControl(
    { action: 'reset_session' }, '已请求下次行动新建干净会话'
  );
  if ($('agyQuotaRefreshBtn')) {
    $('agyQuotaRefreshBtn').onclick = () => {
      if (!snapshot?.bridge?.present) return;
      if (Date.now() < agyQuotaCooldownUntil || snapshot?.bridge?.quota?.refreshing) return;
      startAgyQuotaCooldown(30);
      void sendBridgeControl({ action: 'refresh_quota' }, '已请求刷新 Antigravity 官方额度');
    };
  }
  if ($('storyAutoDeleteOldChats')) {
    $('storyAutoDeleteOldChats').onchange = event => {
      const enabled = event.target.value !== 'off';
      void sendBridgeControl(
        { action: 'auto_delete_old_chats', auto_delete_old_chats: enabled },
        enabled ? '已开启切窗/撤回自动删除废弃旧窗' : '已关闭切窗自动删除旧窗'
      );
    };
  }
  if ($('storyCleanupOldChats')) {
    $('storyCleanupOldChats').onclick = () => sendBridgeControl(
      { action: 'cleanup_old_chats' }, '已请求清理 Operit 历史废弃剧情窗口（不动当前会话与个人聊天）'
    );
  }
  if ($('storyMaxTurns')) {
    $('storyMaxTurns').onchange = event => {
      const n = Number(event.target.value);
      if (!Number.isInteger(n) || n < 2 || n > 30) return;
      if (isAgyBridgeMode()) {
        void saveAgyConfigPatch({ session: { max_turns: n } }, '防漂移自动切窗已设为每 ' + n + ' 轮');
        if (snapshot?.bridge?.present) void sendBridgeControl({ action: 'max_turns', max_turns: n });
        return;
      }
      void sendBridgeControl({ action: 'max_turns', max_turns: n }, '已请求将防漂移切窗设为每 ' + n + ' 轮');
    };
  }
  if ($('storyBindPrimaryBtn')) {
    $('storyBindPrimaryBtn').onclick = () => {
      const parsed = parseModelPair($('storyPrimaryTarget')?.value);
      if (!parsed) { error = '请先选择要切换的主模型。'; controls(); return; }
      bridgePrimarySyncedKey = '';
      if (isAgyBridgeMode()) {
        void saveAgyConfigPatch({ primary: { model_id: parsed.model_id } }, '已切换 Antigravity 主模型为 ' + parsed.model_id);
        return;
      }
      void sendBridgeControl({
        action: 'bind_function_slot',
        slot: 'CHAT',
        provider_id: parsed.provider_id,
        model_id: parsed.model_id,
      }, '已将 CHAT 槽主模型绑定为 ' + parsed.model_id);
    };
  }
  if ($('agyProjectRulesToggle')) {
    $('agyProjectRulesToggle').onchange = event => {
      const enabled = event.target.value !== 'off';
      void saveAgyConfigPatch(
        { primary: { include_project_rules: enabled } },
        enabled ? '已开启 .agent/rules/ 自动同步（下回合切新会话生效）' : '已关闭 .agent/rules/ 同步'
      );
    };
  }
  if ($('agyToggleKeyVis')) {
    $('agyToggleKeyVis').onclick = () => {
      const inp = $('agySettleApiKey');
      if (!inp) return;
      const show = inp.classList.contains('is-masked');
      inp.classList.toggle('is-masked', !show);
      $('agyToggleKeyVis').textContent = show ? '隐藏' : '显示';
    };
  }
  if ($('agySettleProtocol')) {
    $('agySettleProtocol').onchange = () => {
      const isAgyS = $('agySettleProtocol').value === 'antigravity';
      if ($('agySettleAgyFields')) $('agySettleAgyFields').hidden = !isAgyS;
      if ($('agySettleApiFields')) $('agySettleApiFields').hidden = isAgyS;
      if ($('agySettleTestResult')) {
        $('agySettleTestResult').textContent = '';
        $('agySettleTestResult').classList.remove('is-ok', 'is-err');
      }
      controls();
    };
  }
  if ($('agyFusionTarget')) {
    $('agyFusionTarget').onchange = event => {
      const target = event.target.value === 'primary' ? 'primary' : 'secondary';
      void saveAgyConfigPatch(
        { fusion: { target } },
        target === 'primary' ? '道具融合已切换为主模型推演' : '道具融合已切换为副模型推演'
      );
    };
  }
  if ($('agySaveSettleBtn')) {
    $('agySaveSettleBtn').onclick = async () => {
      const protocol = $('agySettleProtocol')?.value || 'openai';
      const thinking_mode = $('storySettlementThinkingMode')?.value || 'auto';
      let payload;
      if (protocol === 'antigravity') {
        const agy_model_id = ($('agySettleAgyModel')?.value || 'gemini-4-carbon-low').trim();
        payload = { protocol, agy_model_id, thinking_mode };
      } else {
        const base_url = ($('agySettleBaseUrl')?.value || '').trim();
        const model_id = ($('agySettleModelId')?.value || '').trim();
        const api_key = ($('agySettleApiKey')?.value || '').trim();
        payload = { protocol, base_url, model_id, thinking_mode };
        if (api_key) payload.api_key = api_key;
      }
      const okMsg = protocol === 'antigravity'
        ? '副模型已切换为 Antigravity (' + payload.agy_model_id + ') 并热重载'
        : '副模型 API 配置已保存并触发热重载';
      const saved = await saveAgyConfigPatch({ settlement: payload }, okMsg);
      if (saved && $('agySettleApiKey')) $('agySettleApiKey').value = '';
    };
  }
  if ($('agyVdProvider')) {
    $('agyVdProvider').onchange = () => {
      const prov = $('agyVdProvider').value || 'follow_settlement';
      if ($('agyVdAgyFields')) $('agyVdAgyFields').hidden = prov !== 'antigravity';
      if ($('agyVdApiFields')) $('agyVdApiFields').hidden = prov !== 'custom_api';
      controls();
    };
  }
  if ($('agySaveVdBtn')) {
    $('agySaveVdBtn').onclick = async () => {
      const provider = $('agyVdProvider')?.value || 'follow_settlement';
      const payload = { provider };
      if (provider === 'antigravity') {
        payload.agy_model_id = ($('agyVdAgyModel')?.value || 'gemini-4-carbon-low').trim();
      } else if (provider === 'custom_api') {
        payload.protocol = $('agyVdProtocol')?.value || 'openai';
        payload.base_url = ($('agyVdBaseUrl')?.value || '').trim();
        payload.model_id = ($('agyVdModelId')?.value || '').trim();
        const apiKey = ($('agyVdApiKey')?.value || '').trim();
        if (apiKey) payload.api_key = apiKey;
      }
      const okMsg = provider === 'antigravity'
        ? '语音导演通道已保存为 Antigravity (' + payload.agy_model_id + ')'
        : (provider === 'custom_api' ? '语音导演独立 API 通道已保存并热重载' : '语音导演通道已设为复用外部副模型 API（0 反重力消耗）');
      const saved = await saveAgyConfigPatch({ voice_director: payload }, okMsg);
      if (saved && $('agyVdApiKey')) $('agyVdApiKey').value = '';
    };
  }
  if ($('agyTestSettleBtn')) {
    $('agyTestSettleBtn').onclick = async () => {
      if (agyConfigBusy) return;
      const resEl = $('agySettleTestResult');
      const protocol = $('agySettleProtocol')?.value || 'openai';
      agyConfigBusy = true; haptic(8); controls();
      if (resEl) {
        resEl.classList.remove('is-ok', 'is-err');
        resEl.textContent = protocol === 'antigravity'
          ? '正在实测 Antigravity 副模型（首次冷启约 8～15 秒）…'
          : '正在测试副模型 API 连通性…';
      }
      try {
        const body = protocol === 'antigravity'
          ? { protocol, agy_model_id: ($('agySettleAgyModel')?.value || 'gemini-4-carbon-low').trim() }
          : {
              protocol,
              base_url: ($('agySettleBaseUrl')?.value || '').trim(),
              model_id: ($('agySettleModelId')?.value || '').trim(),
              api_key: ($('agySettleApiKey')?.value || '').trim(),
            };
        const out = await VoiceClient.requestJson('/api/story/agy-config/test-settlement', {
          method: 'POST',
          cache: 'no-store',
          headers: { 'X-Story-Client': '1', 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        }, protocol === 'antigravity' ? 55000 : 35000);
        if (resEl) {
          if (out?.ok) {
            resEl.classList.add('is-ok');
            resEl.textContent = '✅ 连通正常 · ' + (out.latency_ms || 0) + 'ms · ' + (out.model_id || body.agy_model_id || body.model_id);
          } else {
            resEl.classList.add('is-err');
            resEl.textContent = '❌ 连通失败：' + (out?.error || '未知错误');
          }
        }
      } catch (e) {
        if (resEl) {
          resEl.classList.add('is-err');
          resEl.textContent = '❌ 测试请求异常：' + e.message;
        }
      } finally {
        agyConfigBusy = false;
        controls();
      }
    };
  }
  if ($('storyPrimaryTarget')) {
    $('storyPrimaryTarget').onchange = () => {
      if ($('storyBindPrimaryBtn')) $('storyBindPrimaryBtn').disabled = !$('storyPrimaryTarget').value;
    };
  }
  if ($('storyDualStage')) {
    $('storyDualStage').onchange = event => {
      const dual = event.target.value === 'dual';
      void sendBridgeControl({ action: 'dual_stage', dual_stage: dual }, dual ? '已切换为双阶段流式演播' : '已切换为单阶段精简模式');
    };
  }
  if ($('storySettlementSlot')) {
    $('storySettlementSlot').onchange = event => {
      const slot = event.target.value;
      if (!slot) return;
      bridgeBindSyncedKey = '';
      void sendBridgeControl({ action: 'settlement_slot', settlement_function_type: slot }, '后台结算槽位已切换为 ' + slot);
    };
  }
  if ($('storyBindSlotBtn')) {
    $('storyBindSlotBtn').onclick = () => {
      const slot = $('storySettlementSlot')?.value || snapshot?.bridge?.settlement_function_type || 'SUMMARY';
      const parsed = parseModelPair($('storyBindSlotModel')?.value);
      if (!parsed) { error = '请先选择要绑定的目标模型。'; controls(); return; }
      bridgeBindSyncedKey = '';
      void sendBridgeControl({
        action: 'bind_function_slot',
        slot,
        provider_id: parsed.provider_id,
        model_id: parsed.model_id,
        use_as_settlement: true,
      }, '已请求将 ' + slot + ' 槽绑定为 ' + parsed.model_id);
    };
  }
  if ($('storySettlementThinkingMode')) {
    $('storySettlementThinkingMode').onchange = event => {
      const mode = ['auto', 'off', 'on'].includes(event.target.value) ? event.target.value : 'auto';
      const msg = mode === 'auto'
        ? '已设为智能自适应思考（重试自动升档）'
        : mode === 'on' ? '已设为副模型常开深度思考' : '已设为副模型常关非思考（最快）';
      if (isAgyBridgeMode()) {
        void saveAgyConfigPatch({ settlement: { thinking_mode: mode } }, msg);
        return;
      }
      void sendBridgeControl({
        action: 'settlement_thinking',
        settlement_thinking_mode: mode,
        settlement_thinking: mode === 'on'
      }, msg);
    };
  }
  if ($('curtainReviewRegenBtn')) {
    $('curtainReviewRegenBtn').onclick = () => {
      void runReviewDecision('regenerate');
    };
  }
  if ($('curtainReviewAcceptBtn')) {
    $('curtainReviewAcceptBtn').onclick = () => {
      void runReviewDecision('accept_with_correction');
    };
  }
  if ($('curtainReviewCancelBtn')) {
    $('curtainReviewCancelBtn').onclick = () => {
      void runReviewDecision('cancel');
    };
  }
  if ($('curtainCancelBtn')) {
    $('curtainCancelBtn').onclick = () => {
      if ($('cancelTask') && typeof $('cancelTask').onclick === 'function') {
        $('cancelTask').onclick();
      }
    };
  }
  if ($('curtainRetryBtn')) {
    $('curtainRetryBtn').onclick = () => {
      void runRetry(Boolean(snapshot?.task?.has_stage1_checkpoint));
    };
  }
  if ($('curtainFullRetryBtn')) {
    $('curtainFullRetryBtn').onclick = () => {
      void runRetry(false);
    };
  }
  if ($('curtainDismissBtn')) {
    $('curtainDismissBtn').onclick = () => {
      haptic(8);
      curtainTrackedReqId = '';
      updateStageCurtain();
    };
  }
  async function copyDiagnosticsText(btn, reqId) {
    const cleanReqId = String(reqId || '').trim();
    if (btn) btn.disabled = true;
    try {
      const qs = cleanReqId ? ('?request_id=' + encodeURIComponent(cleanReqId)) : '';
      const res = await fetch('/api/story/diagnostics' + qs, { cache: 'no-store' });
      const data = await res.json();
      const text = (data && typeof data.copy_text === 'string' && data.copy_text.trim())
        ? data.copy_text
        : ('【异常摘要】\n错误：' + (retainedPreview?.error || snapshot?.task?.error || '未知异常') + '\n请求：' + (cleanReqId || '无'));
      let copied = false;
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        try { await navigator.clipboard.writeText(text); copied = true; } catch (_) {}
      }
      if (!copied) {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', 'readonly');
        ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0;';
        document.body.appendChild(ta);
        ta.select();
        try { copied = document.execCommand('copy'); } catch (_) { copied = false; }
        ta.remove();
      }
      toast(copied
        ? '已复制异常诊断日志（同时保存在 日志/story_diagnostics.log）'
        : '剪贴板受限，完整日志已写入 日志/story_diagnostics.log');
    } catch (err) {
      toast('读取诊断日志失败：' + (err?.message || err));
    } finally {
      if (btn) btn.disabled = false;
    }
  }
  if ($('curtainCopyDiagBtn')) {
    $('curtainCopyDiagBtn').onclick = () => {
      haptic(8);
      void copyDiagnosticsText($('curtainCopyDiagBtn'), snapshot?.task?.request_id || curtainTrackedReqId || '');
    };
  }
  if ($('bgSettlePill')) {
    $('bgSettlePill').onclick = () => {
      haptic(8);
      if (hasRetainedPreview() && !active() && ['failed', 'interrupted'].includes(retainedPreview.status)) {
        inlineSettleOpen = !inlineSettleOpen;
        uiCue(inlineSettleOpen ? 'sheet_open' : 'sheet_close');
        syncBgSettleUI();
      } else if (hasRetainedPreview() && retainedPreview.status === 'awaiting_review') {
        reviewOverlayRequested = true;
        uiCue('sheet_open');
        updateStageCurtain();
      } else if (hasStagedActivePreview() || (hasRetainedPreview() && active())) {
        toast('副模型正在后台结算入档，读完本幕后无缝展示结算与选项');
      } else if (bgSettleToastText) {
        toast('后台结算已完成入档，读至段末即可展开抉择');
      }
    };
  }
  if ($('inlineSettleCloseBtn')) {
    $('inlineSettleCloseBtn').onclick = () => {
      haptic(6);
      inlineSettleOpen = false;
      uiCue('sheet_close');
      syncBgSettleUI();
    };
  }
  if ($('inlineSettleLogDetails')) {
    $('inlineSettleLogDetails').addEventListener('toggle', () => {
      if ($('inlineSettleLogDetails').open) {
        const reqId = retainedPreview?.request_id || snapshot?.task?.request_id || '';
        void loadInlineSettleDiagnostics(reqId);
      }
    });
  }
  if ($('inlineSettleRetryBtn')) {
    $('inlineSettleRetryBtn').onclick = () => {
      const hasCp = Boolean(retainedPreview?.has_stage1_checkpoint || snapshot?.task?.has_stage1_checkpoint);
      void runRetry(hasCp);
    };
  }
  if ($('inlineSettleFullRetryBtn')) {
    $('inlineSettleFullRetryBtn').onclick = () => {
      void runRetry(false);
    };
  }
  if ($('inlineSettleCopyDiagBtn')) {
    $('inlineSettleCopyDiagBtn').onclick = () => {
      haptic(8);
      void copyDiagnosticsText($('inlineSettleCopyDiagBtn'), retainedPreview?.request_id || snapshot?.task?.request_id || '');
    };
  }

  function closeSSE() {
    if (sseRetryTimer !== null) {
      clearTimeout(sseRetryTimer);
      sseRetryTimer = null;
    }
    if (sse) {
      try { sse.close(); } catch (_) {}
      sse = null;
    }
    sseOpen = false;
  }

  function trackSseEventSeq(event) {
    const idNum = Number(event?.lastEventId);
    if (Number.isInteger(idNum) && idNum > lastSseSeq) lastSseSeq = idNum;
  }

  let lastSseEpoch = '';
  let readingFocusRaf = 0;

  function scheduleReadingFocus() {
    if (readingFocusRaf) return;
    readingFocusRaf = requestAnimationFrame(() => {
      readingFocusRaf = 0;
      applyReadingFocus();
    });
  }

  function connectSSE() {
    if (typeof EventSource === 'undefined' || document.hidden) return;
    if (sse && sse.readyState !== 2) return;
    closeSSE();
    try {
      const params = [];
      if (lastSseSeq > 0) params.push('since=' + encodeURIComponent(String(lastSseSeq)));
      const knownEpoch = lastSseEpoch || snapshot?.service_epoch || '';
      if (knownEpoch) params.push('epoch=' + encodeURIComponent(String(knownEpoch)));
      const qs = params.length ? '?' + params.join('&') : '';
      const es = new EventSource('/api/story/stream' + qs);
      sse = es;
      es.onopen = () => {
        if (sse !== es) return;
        sseOpen = true;
        sseRetryAttempt = 0;
        if (initialSyncDone) scheduleRestore(30);
      };
      es.addEventListener('ready', event => {
        try {
          const info = JSON.parse(event.data);
          if (info?.service_epoch) {
            if (lastSseEpoch && lastSseEpoch !== info.service_epoch) {
              lastSseSeq = Number.isInteger(info?.seq) ? info.seq : 0;
              scheduleRestore(20);
            }
            lastSseEpoch = info.service_epoch;
          }
          if (Number.isInteger(info?.seq) && info.seq > lastSseSeq) lastSseSeq = info.seq;
        } catch (_) {}
      });
      es.addEventListener('resync', event => {
        try {
          const info = JSON.parse(event.data);
          if (Number.isInteger(info?.seq)) lastSseSeq = info.seq;
          if (info?.service_epoch) lastSseEpoch = info.service_epoch;
        } catch (_) {}
        scheduleRestore(20);
      });
      es.addEventListener('story_stream', event => {
        trackSseEventSeq(event);
        try {
          const pv = JSON.parse(event.data);
          applyStreamPreview(pv, false);
        } catch (_) {}
      });
      es.addEventListener('committed', event => { trackSseEventSeq(event); if (sealTaskNotify) sealTaskNotify(); scheduleRestore(20); });
      es.addEventListener('cluster_updated', event => { trackSseEventSeq(event); scheduleRestore(20); });
      es.addEventListener('task_state', event => { trackSseEventSeq(event); if (sealTaskNotify) sealTaskNotify(); scheduleRestore(40); });
      es.addEventListener('bridge_state', event => { trackSseEventSeq(event); scheduleRestore(80); });
      es.addEventListener('preferences_updated', event => { trackSseEventSeq(event); scheduleRestore(60); });
      es.addEventListener('save_reset', event => { trackSseEventSeq(event); if (sealTaskNotify) sealTaskNotify(); scheduleRestore(20); });
      es.addEventListener('shop_updated', event => { trackSseEventSeq(event); void handleShopUpdatedEvent(event); });
      es.onerror = () => {
        if (sse !== es) return;
        sseOpen = false;
        try { es.close(); } catch (_) {}
        sse = null;
        if (!document.hidden && sseRetryTimer === null) {
          const delays = [1500, 3000, 6000, 12000, 20000];
          const delay = delays[Math.min(sseRetryAttempt, delays.length - 1)];
          sseRetryAttempt += 1;
          sseRetryTimer = setTimeout(() => {
            sseRetryTimer = null;
            connectSSE();
          }, delay);
        }
      };
    } catch (_) {
      sseOpen = false;
    }
  }

  // Interruptible Sheet Lifecycle, Shared Compositor Tab Indicator & Rubber-Band Drag-to-Dismiss
  function syncTabRailIndicator(railEl, opts = {}) {
    if (!railEl) return;
    const indicator = railEl.querySelector('.tab-rail-indicator');
    const active = railEl.querySelector('[aria-selected="true"]');
    if (!indicator || !active) return;
    const w = active.offsetWidth;
    if (!w) return;
    const inset = Math.min(8, Math.floor(w * 0.14));
    const barW = Math.max(12, w - inset * 2);
    const x = active.offsetLeft + inset;
    if (opts.instant || reducedMotion()) {
      indicator.classList.add('is-instant');
      indicator.style.transform = `translate3d(${x}px, 0, 0) scaleX(${barW})`;
      indicator.classList.add('is-ready');
      void indicator.offsetWidth;
      indicator.classList.remove('is-instant');
    } else {
      indicator.style.transform = `translate3d(${x}px, 0, 0) scaleX(${barW})`;
      indicator.classList.add('is-ready');
    }
    try {
      active.scrollIntoView({ inline: 'nearest', block: 'nearest', behavior: opts.instant ? 'instant' : 'smooth' });
    } catch (_) {}
  }

  function syncDockHubActive() {
    const dlg = $('worldDialog');
    const open = Boolean(dlg?.open && dlg.dataset.closing !== '1');
    document.querySelectorAll('#gameDock [data-hub-tab]').forEach(btn => {
      btn.classList.toggle('is-hub-active', open && btn.dataset.hubTab === activeHubTab);
    });
  }

  function cancelSheetClosing(dlg) {
    if (!dlg) return;
    const ctrl = sheetCloseControllers.get(dlg);
    if (ctrl) {
      if (ctrl.timer) clearTimeout(ctrl.timer);
      if (ctrl.onAnimEnd) dlg.removeEventListener('animationend', ctrl.onAnimEnd);
      sheetCloseControllers.delete(dlg);
    }
    delete dlg.dataset.closing;
    dlg.style.transform = '';
    dlg.classList?.remove('is-closing', 'is-dragging', 'is-drag-settle');
  }

  function syncModalOpenState() {
    const anyOpen = Boolean(document.querySelector('dialog[open]:not(.is-closing)'));
    document.body.classList.toggle('is-modal-open', anyOpen);
  }

  function openSheetDialog(dlg) {
    if (!dlg) return;
    cancelSheetClosing(dlg);
    if (!dlg.open) dlg.showModal();
    syncModalOpenState();
  }

  function closeSheetDialog(dlg) {
    if (!dlg || !dlg.open) return;
    if (dlg.id === 'wagerDialog' && (wagerCtx || wagerBusy || wagerRollTimer !== null)) {
      cancelWagerFlow({ closeDialog: false });
    }
    cancelSheetClosing(dlg);
    if (!dlg.classList?.contains('sheet-dialog') || reducedMotion() || typeof requestAnimationFrame !== 'function') {
      dlg.close();
      syncDockHubActive();
      return;
    }
    dlg.dataset.closing = '1';
    dlg.classList.add('is-closing');
    if (dlg.id === 'worldDialog') syncDockHubActive();
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      const ctrl = sheetCloseControllers.get(dlg);
      if (ctrl) {
        if (ctrl.timer) clearTimeout(ctrl.timer);
        if (ctrl.onAnimEnd) dlg.removeEventListener('animationend', ctrl.onAnimEnd);
        sheetCloseControllers.delete(dlg);
      }
      dlg.classList.remove('is-closing');
      delete dlg.dataset.closing;
      if (dlg.open) dlg.close();
      if (dlg.id === 'worldDialog') syncDockHubActive();
    };
    const onAnimEnd = (ev) => {
      if (ev.target === dlg) finish();
    };
    dlg.addEventListener('animationend', onAnimEnd);
    const timer = setTimeout(finish, 240);
    sheetCloseControllers.set(dlg, { timer, onAnimEnd });
  }

  function bindSheetSwipeDismiss(dlg) {
    if (!dlg || typeof dlg.addEventListener !== 'function') return;
    const gripEls = [dlg.querySelector('.sheet-handle'), dlg.querySelector('.dialog-head')].filter(Boolean);
    if (!gripEls.length) return;
    let startY = 0, startX = 0, startAt = 0, curDy = 0, dragging = false;

    const onTouchStart = (e) => {
      if (!dlg.open || e.touches.length !== 1) return;
      if (e.target?.closest?.('button, a, input, select, textarea')) return;
      if (dlg.dataset.closing === '1') cancelSheetClosing(dlg);
      const t = e.touches[0];
      startY = t.clientY;
      startX = t.clientX;
      startAt = Date.now();
      curDy = 0;
      dragging = false;
    };
    const onTouchMove = (e) => {
      if (!startAt || e.touches.length !== 1) return;
      const t = e.touches[0];
      const dy = t.clientY - startY;
      const dx = t.clientX - startX;
      if (!dragging) {
        if (Math.abs(dy) > 8 && Math.abs(dy) > Math.abs(dx) * 1.15) {
          dragging = true;
          dlg.classList.remove('is-drag-settle');
          dlg.classList.add('is-dragging');
        } else if (Math.abs(dx) > 16) {
          startAt = 0;
          return;
        } else {
          return;
        }
      }
      curDy = dy >= 0 ? dy : -Math.min(18, Math.sqrt(-dy) * 2.4);
      dlg.style.transform = 'translate3d(0, ' + curDy.toFixed(1) + 'px, 0)';
      if (e.cancelable) e.preventDefault();
    };
    const onTouchEnd = () => {
      if (!dragging) {
        startAt = 0;
        return;
      }
      const elapsed = Math.max(16, Date.now() - startAt);
      const velocity = curDy > 0 ? (curDy / elapsed) : 0;
      const shouldDismiss = curDy > 80 || (curDy > 30 && velocity > 0.28);
      startAt = 0;
      dragging = false;
      dlg.classList.remove('is-dragging');
      if (shouldDismiss) {
        haptic(6);
        uiCue('sheet_close');
        if (dlg.id === 'wagerDialog' && (wagerCtx || wagerBusy || wagerRollTimer !== null)) {
          cancelWagerFlow({ closeDialog: false });
        }
        cancelSheetClosing(dlg);
        dlg.dataset.closing = '1';
        if (dlg.id === 'worldDialog') syncDockHubActive();
        dlg.classList.add('is-drag-settle');
        dlg.style.transform = 'translate3d(0, 100%, 0)';
        const timer = setTimeout(() => {
          sheetCloseControllers.delete(dlg);
          dlg.classList.remove('is-drag-settle');
          dlg.style.transform = '';
          delete dlg.dataset.closing;
          if (dlg.open) dlg.close();
          if (dlg.id === 'worldDialog') syncDockHubActive();
        }, 210);
        sheetCloseControllers.set(dlg, { timer, onAnimEnd: null });
      } else {
        dlg.classList.add('is-drag-settle');
        dlg.style.transform = '';
        setTimeout(() => { dlg.classList.remove('is-drag-settle'); }, 290);
      }
    };

    for (const grip of gripEls) {
      grip.addEventListener('touchstart', onTouchStart, { passive: true });
      grip.addEventListener('touchmove', onTouchMove, { passive: false });
      grip.addEventListener('touchend', onTouchEnd, { passive: true });
      grip.addEventListener('touchcancel', onTouchEnd, { passive: true });
    }
  }

  window.addEventListener('resize', () => {
    if ($('worldDialog')?.open) syncTabRailIndicator($('worldTabs'), { instant: true });
    if ($('actionDialog')?.open) syncTabRailIndicator($('actionTabs'), { instant: true });
    if ($('newGameDialog')?.open) syncTabRailIndicator($('archiveTabs'), { instant: true });
  }, { passive: true });

  // Close Buttons & Backdrop Tap-to-Dismiss on Sheets
  document.querySelectorAll('[data-close]').forEach(b => {
    b.onclick = () => { haptic(6); uiCue('sheet_close'); closeSheetDialog(b.closest('dialog')); };
  });
  document.querySelectorAll('dialog').forEach(dlg => {
    dlg.addEventListener('close', syncModalOpenState);
  });
  document.querySelectorAll('dialog.sheet-dialog').forEach(dlg => {
    dlg.addEventListener('click', e => {
      if (e.target === dlg) { haptic(6); uiCue('sheet_close'); closeSheetDialog(dlg); }
    });
    bindSheetSwipeDismiss(dlg);
  });
  if ($('worldDialog')) {
    $('worldDialog').addEventListener('close', () => {
      stopCharGreeting();
      syncDockHubActive();
    });
  }
  if ($('portraitDialog')) {
    $('portraitDialog').addEventListener('close', () => stopCharGreeting());
  }

  // Global Delegated Tactile SFX Fallback (Guarantees Zero Dead/Silent Buttons; 42ms Anti-Double-Fire Built Into Engine)
  document.addEventListener('click', e => {
    const el = e.target?.closest?.('button, summary, [role="tab"]');
    if (!el || el.disabled || el.dataset?.sfxHandled === '1') return;
    if (el.id === 'advance' || el.classList.contains('story-option')) return;
    if (
      el.getAttribute('role') === 'tab'
      || el.classList.contains('hub-tab')
      || el.classList.contains('sub-pill')
      || el.classList.contains('filter-pill')
      || el.classList.contains('archive-filter-pill')
      || el.classList.contains('roster-pill')
      || el.classList.contains('custom-rule-tab')
    ) {
      uiCue('tab');
      return;
    }
    uiCue('tap');
  }, { passive: true });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) uiSound.suspend();
  });

  // Top Peek Drawer, Gaze Lens & Hold-to-Gaze Global Controls
  if ($('topPeekClose')) {
    $('topPeekClose').onclick = () => {
      haptic(6);
      uiCue('sheet_close');
      topPeekOpen = false;
      renderTopPeekDrawer();
    };
  }
  if ($('gazeLensClose')) {
    $('gazeLensClose').onclick = () => {
      haptic(6);
      uiCue('sheet_close');
      closeGazeLens();
    };
  }
  if ($('gazeLens')) {
    $('gazeLens').addEventListener('click', e => {
      if (e.target === $('gazeLens') && gazeLensLocked) {
        haptic(6);
        uiCue('sheet_close');
        closeGazeLens();
      }
    });
  }
  const releaseHoldGaze = () => {
    if (gazeHoldCleanup) {
      const fn = gazeHoldCleanup;
      gazeHoldCleanup = null;
      fn();
    } else if (gazeHoldActive) {
      closeGazeLens();
    }
  };
  window.addEventListener('pointerup', releaseHoldGaze);
  window.addEventListener('pointercancel', releaseHoldGaze);
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if (composerSheetOpen) {
      closeComposerSheet();
    } else if ($('gazeLens')?.classList.contains('is-open')) {
      closeGazeLens();
    } else if (topPeekOpen) {
      topPeekOpen = false;
      renderTopPeekDrawer();
    }
  });

  const rootCssVarCache = Object.create(null);
  function setRootCssVar(name, value) {
    const str = String(value);
    if (rootCssVarCache[name] === str) return false;
    rootCssVarCache[name] = str;
    document.documentElement.style.setProperty(name, str);
    return true;
  }

  $('jump').onclick = () => { haptic(8); latest(); };
  let streamScrollRaf = 0;
  $('stream').addEventListener('scroll', () => {
    if ($('lorePopover') && !$('lorePopover').hidden) closeLorePopover();
    if ($('thoughtPopover') && !$('thoughtPopover').hidden) closeThoughtPopover({ stopAudio: true });
    if ($('galgameBuffPopover') && !$('galgameBuffPopover').hidden) closeGalBuffPopover();
    if (!streamScrollRaf) {
      streamScrollRaf = requestAnimationFrame(() => {
        streamScrollRaf = 0;
        const st = $('stream');
        if (st && st.scrollHeight - st.scrollTop - st.clientHeight < 70) {
          $('jump').hidden = true;
        }
      });
    }
    scheduleReadingFocus();
    schedulePlateParallax();
  }, { passive: true });

  let lastComposerHeight = 0;
  let sizingRaf = 0;
  function sizing() {
    sizingRaf = 0;
    const stream = $('stream');
    const wasNearBottom = stream
      ? (stream.scrollHeight - stream.scrollTop - stream.clientHeight < 96)
      : false;
    const compH = $('composer') ? Math.ceil($('composer').getBoundingClientRect().height) : 0;
    const setEl = $('settlement');
    const setH = setEl && !setEl.hidden ? Math.ceil(setEl.getBoundingClientRect().height) : 0;
    setRootCssVar('--bottom', (compH + setH) + 'px');
    if (compH > lastComposerHeight + 12 && wasNearBottom && stream) {
      requestAnimationFrame(() => {
        stream.scrollTop = stream.scrollHeight;
      });
    }
    lastComposerHeight = compH;
  }
  function scheduleSizing() {
    if (sizingRaf) return;
    sizingRaf = requestAnimationFrame(sizing);
  }
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(scheduleSizing);
    ro.observe($('composer'));
    if ($('settlement')) ro.observe($('settlement'));
  }

  let baseViewportHeight = window.innerHeight || 0;
  let lastOrientationWidth = window.innerWidth || 0;
  let viewportRaf = 0;
  function isEditableFocused() {
    const activeEl = document.activeElement;
    if (!activeEl) return false;
    const tag = activeEl.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || activeEl.isContentEditable;
  }
  function viewport() {
    viewportRaf = 0;
    const v = window.visualViewport;
    const curW = window.innerWidth || 0;
    const curH = window.innerHeight || 0;
    if (Math.abs(curW - lastOrientationWidth) > 80) {
      lastOrientationWidth = curW;
      baseViewportHeight = curH;
    } else if (!isEditableFocused() && curH > baseViewportHeight) {
      baseViewportHeight = curH;
    }
    const visualH = v ? v.height : curH;
    const visualOffset = v ? v.offsetTop : 0;
    // Accurate delta for resizes-visual viewports (avoid cancelling offsetTop)
    const visualDelta = v ? Math.max(0, Math.round(curH - visualH)) : 0;
    const layoutShrink = Math.max(0, Math.round(baseViewportHeight - visualH));
    const kbOpen = isEditableFocused() && (layoutShrink > 120 || visualDelta > 120);
    if (visualH > 0) {
      setRootCssVar('--vvh', Math.round(visualH) + 'px');
    }
    setRootCssVar('--vv-top', Math.max(0, Math.round(visualOffset)) + 'px');
    setRootCssVar('--keyboard', (visualDelta > 20 ? visualDelta : 0) + 'px');
    document.body.classList.toggle('kb-open', kbOpen);
    if (kbOpen && topPeekOpen) {
      topPeekOpen = false;
      renderTopPeekDrawer();
    }
    if (composerSheetOpen && $('sheetInput')) {
      syncInputHeight($('sheetInput'));
    }
    const curMobile = isMobileViewport();
    if (lastViewportMobile !== null && curMobile !== lastViewportMobile) {
      lastViewportMobile = curMobile;
      if (curMobile && (prefs.stageMode || 'galgame') === 'galgame') {
        syncGalgameBeatOnSwitch();
      } else if (!curMobile) {
        renderDesktopSideFocus();
      }
      applyGalgameFocalState();
      renderGalgameStage(snapshot?.world);
    } else if (lastViewportMobile === null) {
      lastViewportMobile = curMobile;
    }
    scheduleSizing();
  }
  function scheduleViewport() {
    if (viewportRaf) return;
    viewportRaf = requestAnimationFrame(viewport);
  }
  if (window.visualViewport) {
    visualViewport.addEventListener('resize', scheduleViewport);
    visualViewport.addEventListener('scroll', scheduleViewport);
  }
  window.addEventListener('resize', scheduleViewport);
  document.addEventListener('focusin', () => {
    setTimeout(scheduleViewport, 60);
    setTimeout(scheduleViewport, 180);
    setTimeout(scheduleViewport, 360);
  });
  document.addEventListener('focusout', () => setTimeout(scheduleViewport, 120));
  const syncCrossTabVoiceConfig = () => {
    let ts = '';
    try { ts = localStorage.getItem('abyss_voice_cfg_ts') || ''; } catch (_) {}
    if (!ts || ts === lastVoiceCfgSyncTs) return;
    lastVoiceCfgSyncTs = ts;
    invalidateVoiceConfig();
    void loadVoiceConfig().catch(() => null);
  };
  window.addEventListener('storage', ev => {
    if (ev && ev.key === 'abyss_voice_cfg_ts') syncCrossTabVoiceConfig();
  });
  window.addEventListener('focus', syncCrossTabVoiceConfig);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      finishGalTypewriter();
      stopVoice();
      stopCharGreeting();
      pauseAmbient();
      uiSound.suspend();
      suspendInnerVoiceAudioFx(0);
      closeSSE();
    } else {
      try { lastVoiceCfgSyncTs = localStorage.getItem('abyss_voice_cfg_ts') || lastVoiceCfgSyncTs; } catch (_) {}
      invalidateVoiceConfig();
      void loadVoiceConfig().catch(() => null);
      void loadAudioAssets(true).catch(() => null);
      sseRetryAttempt = 0;
      connectSSE();
      void restore();
    }
  });
  window.addEventListener('pagehide', () => {
    if (inkCommit) {
      cache.draft = inkCommit.rawDraft != null ? inkCommit.rawDraft : inkCommit.text;
      save();
      clearInkCommit();
    }
    stopVoice();
    stopCharGreeting();
    pauseAmbient();
    uiSound.suspend();
    suspendInnerVoiceAudioFx(0);
    closeSSE();
    urls.clear();
  });

  if ($('prologueFolioNext')) {
    $('prologueFolioNext').onclick = ev => {
      ev.stopPropagation();
      haptic(10);
      if (prologueFolioSlide < 2) {
        uiCue('tap');
        prologueFolioSlide += 1;
        renderPrologueFolio();
      } else {
        uiCue('choice_commit', { force: true });
        closePrologueFolio({ revealFirst: !prologueFolioManual });
      }
    };
  }
  if ($('prologueFolioPrev')) {
    $('prologueFolioPrev').onclick = ev => {
      ev.stopPropagation();
      haptic(6);
      if (prologueFolioSlide > 0) {
        uiCue('tap');
        prologueFolioSlide -= 1;
        renderPrologueFolio();
      }
    };
  }
  if ($('prologueFolioSkip')) {
    $('prologueFolioSkip').onclick = ev => {
      ev.stopPropagation();
      haptic(8);
      uiCue('tap');
      closePrologueFolio({ revealFirst: !prologueFolioManual });
    };
  }
  if ($('prologueFolioBody')) {
    $('prologueFolioBody').onclick = ev => {
      if (ev.target.closest('button')) return;
      if (prologueFolioSlide < 2) {
        haptic(6);
        uiCue('tap');
        prologueFolioSlide += 1;
        renderPrologueFolio();
      }
    };
  }
  if ($('prologueFolioFamilyBtn')) {
    $('prologueFolioFamilyBtn').onclick = ev => {
      ev.stopPropagation();
      haptic(8);
      familyGraphOpen = true;
      closePrologueFolio({ revealFirst: false });
      openHub('roster');
    };
  }
  if ($('prologueFolioRerollBtn')) {
    $('prologueFolioRerollBtn').onclick = ev => {
      ev.stopPropagation();
      haptic(8);
      closePrologueFolio({ revealFirst: false });
      openArchiveDialog('newgame');
    };
  }
  if ($('replayPrologueFolioBtn')) {
    $('replayPrologueFolioBtn').onclick = ev => {
      ev.stopPropagation();
      haptic(8);
      $('newGameDialog')?.close();
      openPrologueFolio(0, { manual: true });
    };
  }
  document.addEventListener('click', ev => {
    const pop = $('lorePopover');
    if (pop && !pop.hidden && !pop.contains(ev.target) && !ev.target.closest('.lore-gloss,.speaker-rel-pill')) {
      closeLorePopover();
    }
    const tpop = $('thoughtPopover');
    if (tpop && !tpop.hidden && !tpop.contains(ev.target) && !ev.target.closest('.gal-thought-pill')) {
      closeThoughtPopover({ stopAudio: true });
    }
    const bpop = $('galgameBuffPopover');
    if (bpop && !bpop.hidden && !bpop.contains(ev.target) && !ev.target.closest('.gal-sigil-btn,.gal-tag-strip,.gal-tag-summary,.stream-aura-chip,.stream-aura-more')) {
      closeGalBuffPopover();
    }
  });
  document.addEventListener('keydown', ev => {
    if (ev.key === 'Escape') {
      if ($('thoughtPopover') && !$('thoughtPopover').hidden) closeThoughtPopover({ stopAudio: true });
      else if ($('lorePopover') && !$('lorePopover').hidden) closeLorePopover();
      else if ($('galgameBuffPopover') && !$('galgameBuffPopover').hidden) closeGalBuffPopover();
      else if ($('prologueFolio') && !$('prologueFolio').hidden) closePrologueFolio({ revealFirst: false });
    }
  });

  // ==================== M1–M4 Interactive Upgrades Controller ====================
  const TERMINAL_SEAL_STATUSES = new Set(['committed', 'failed', 'interrupted', 'conflict', 'cancelled', 'awaiting_review']);

  function isClusterIdleBlocked() {
    return Boolean(
      document.hidden
      || active()
      || clusterSealBusy
      || enqueueBusy
      || wagerBusy
      || $('wagerDialog')?.open
      || $('phoneDialog')?.open
    );
  }

  function scheduleClusterIdleSeal() {
    if (clusterIdleTimer) { clearTimeout(clusterIdleTimer); clusterIdleTimer = null; }
    const cl = snapshot?.cluster;
    if (!cl?.active || Number(cl.count || 0) < 2) return;
    if (snapshot?.preferences?.cluster_idle_seal === false) return;
    if (isClusterIdleBlocked()) return;
    clusterIdleTimer = setTimeout(() => {
      clusterIdleTimer = null;
      if (isClusterIdleBlocked()) {
        scheduleClusterIdleSeal();
        return;
      }
      if ((snapshot?.cluster?.count || 0) >= 2) {
        void sealCluster('idle', { quiet: true });
      }
    }, 45000);
  }

  async function refreshSnapshotAfterSeal(startEpoch) {
    for (let i = 0; i < 15; i += 1) {
      if (cache.epoch !== startEpoch) return false;
      if (!polling && !posting && !progressing && !catchingUp) {
        await restore({ preserveError: true });
        if (cache.epoch !== startEpoch) return false;
        if (!snapshot?.cluster?.active) return true;
      }
      await new Promise(r => setTimeout(r, 80));
    }
    try {
      const fresh = await api('live');
      if (fresh?.save_epoch !== startEpoch) return false;
      absorb(fresh);
      return !fresh?.cluster?.active;
    } catch (_) {
      return false;
    }
  }

  async function waitForSealTaskTerminal(sealReqId, startEpoch, timeoutMs = 120000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      if (cache.epoch !== startEpoch) {
        return { ok: false, reason: '存档已切换，落印已中止' };
      }
      let task = null;
      let missing404 = false;
      try {
        task = (await api('tasks/' + encodeURIComponent(sealReqId)))?.task || null;
      } catch (err) {
        if (err?.status === 404) missing404 = true;
      }
      if (task && TERMINAL_SEAL_STATUSES.has(task.status)) {
        if (task.status === 'committed') {
          const refreshed = await refreshSnapshotAfterSeal(startEpoch);
          return refreshed ? { ok: true } : { ok: false, reason: '落印已提交，但现场状态同步未完成' };
        }
        await restore({ preserveError: true });
        return { ok: false, reason: task.error || ('落印未完成（' + task.status + '）') };
      }
      if (missing404) {
        const refreshed = await refreshSnapshotAfterSeal(startEpoch);
        if (refreshed) return { ok: true };
        return { ok: false, reason: '未找到落印任务状态' };
      }
      await new Promise(resolve => {
        let settled = false;
        const finish = () => {
          if (settled) return;
          settled = true;
          if (sealTaskNotify === finish) sealTaskNotify = null;
          clearTimeout(t);
          resolve();
        };
        const t = setTimeout(finish, 500);
        sealTaskNotify = finish;
      });
    }
    return { ok: false, reason: '落印结算等待超时，请稍后刷新核对' };
  }

  async function ensureClusterSealedBeforeOp(reason = 'auto_before_op', { quiet = true, force = false } = {}) {
    if (clusterSealPromise) return clusterSealPromise;
    const cl = snapshot?.cluster;
    if (!force && (!cl?.active || Number(cl.count || 0) <= 0)) return true;
    clusterSealPromise = (async () => {
      clusterSealBusy = true;
      if ($('clusterSealBtn')) $('clusterSealBtn').disabled = true;
      if ($('clusterFullSealBtn')) $('clusterFullSealBtn').disabled = true;
      const startEpoch = cache.epoch;
      let toastedFailure = false;
      try {
        const res = await api('cluster/seal', { save_epoch: startEpoch, reason });
        if (res?.status === 'empty') {
          await refreshSnapshotAfterSeal(startEpoch);
          return true;
        }
        const sealReqId = String(res?.request_id || res?.task?.request_id || '').trim();
        if (res?.status === 'sealing' && !quiet) {
          toast('天平落印中：正在批量精算本场 ' + (res.beat_count || '') + ' 拍交锋…');
        }
        if (!sealReqId) {
          await refreshSnapshotAfterSeal(startEpoch);
          return !snapshot?.cluster?.active;
        }
        const initialStatus = String(res?.task?.status || '');
        if (TERMINAL_SEAL_STATUSES.has(initialStatus)) {
          if (initialStatus === 'committed') {
            return await refreshSnapshotAfterSeal(startEpoch);
          }
          await restore({ preserveError: true });
          toast('落印结算未完成：' + (res?.task?.error || initialStatus));
          toastedFailure = true;
          return false;
        }
        const outcome = await waitForSealTaskTerminal(sealReqId, startEpoch);
        if (!outcome.ok) {
          toast('落印结算失败：' + (outcome.reason || '请稍后重试'));
          toastedFailure = true;
          return false;
        }
        return true;
      } catch (err) {
        if (!toastedFailure) toast('落印结算失败：' + (err?.message || err));
        return false;
      } finally {
        clusterSealBusy = false;
        clusterSealPromise = null;
        if ($('clusterSealBtn')) $('clusterSealBtn').disabled = false;
        if ($('clusterFullSealBtn')) $('clusterFullSealBtn').disabled = false;
        controls();
      }
    })();
    return clusterSealPromise;
  }

  async function sealCluster(reason = 'manual', { quiet = false } = {}) {
    if (!snapshot?.cluster?.active) return false;
    if (!clusterSealBusy && !clusterSealPromise && !quiet) {
      haptic(10);
      uiCue('choice_commit');
    }
    return ensureClusterSealedBeforeOp(reason, { quiet });
  }

  function syncInteractiveUpgradesUI(mode, ready, previewOn, base) {
    // 1. M1 Cluster Seal Pill & Full Banner
    const cl = snapshot?.cluster;
    const sealBtn = $('clusterSealBtn');
    if (sealBtn) {
      const showSeal = Boolean(cl?.active && Number(cl.count || 0) > 0);
      sealBtn.hidden = !showSeal;
      if (showSeal) {
        sealBtn.classList.toggle('is-warm', cl.glow_state === 'warm');
        sealBtn.classList.toggle('is-full', cl.glow_state === 'full');
        if ($('clusterSealText')) {
          $('clusterSealText').textContent = '落印 · ' + cl.count + '拍';
        }
        sealBtn.disabled = clusterSealBusy || active();
      }
    }
    const fullBanner = $('clusterFullBanner');
    if (fullBanner) {
      const showFull = Boolean(ready && !previewOn && cl?.active && cl.glow_state === 'full');
      fullBanner.hidden = !showFull;
      if (showFull && $('clusterFullText')) {
        $('clusterFullText').textContent = '本场已连演 ' + cl.count + ' 拍（暂记 ' + (cl.provisional_stamina_used || 0) + ' 体力），落印归档即可结算属性与委托收获';
      }
    }
    if (mode === 'decision') scheduleClusterIdleSeal();
    else if (clusterIdleTimer) { clearTimeout(clusterIdleTimer); clusterIdleTimer = null; }

    // 2. M1 Early-reveal streaming tail hint
    if (previewOn && streamPreview && streamPreview.stage === 'streaming' && streamPreview.revealed >= streamPreview.messages.length) {
      if ($('advanceLabel')) $('advanceLabel').textContent = '候拍中…';
    }

    // 3. M2 Mid-Scene Interrupt Button & Quick Sheet
    const intBtn = $('playbackInterruptBtn');
    const intSheet = $('interruptQuickSheet');
    let canInterrupt = false;
    if (mode === 'playback' && !base) {
      if (previewOn && streamPreview && !streamPreview.liveCut && streamPreview.revealed >= 1 && streamPreview.messages.length >= 1) {
        const pvOpt = String(streamPreview.selection?.option_id || snapshot?.task?.selection?.option_id || '');
        if (pvOpt !== 'BEGIN') canInterrupt = true;
      } else if (!previewOn && snapshot?.playback?.segment_id && !snapshot.playback.completed) {
        const rev = Number(snapshot.playback.revealed || 0);
        const tot = Number(snapshot.playback.total || 0);
        const curTurn = current();
        const isPrologueSeg = Boolean(curTurn?.selection?.option_id === 'BEGIN');
        const hasClusterOrUndo = Boolean(
          snapshot?.playback?.cluster_buffered
          || (snapshot?.cluster?.active && Number(snapshot?.cluster?.count || 0) > 0)
          || snapshot?.undo?.available
        );
        if (rev >= 1 && rev < tot && !(isPrologueSeg && !hasClusterOrUndo)) canInterrupt = true;
      }
    }
    if (intBtn) {
      intBtn.hidden = !canInterrupt;
      intBtn.disabled = interruptBusy;
    }
    if (!canInterrupt && interruptSheetOpen) {
      interruptSheetOpen = false;
    }
    if (intSheet) intSheet.hidden = !interruptSheetOpen;

    // 4. M3 Phone Badge Dot
    const pb = snapshot?.phone_badge;
    if ($('hudPhoneDot')) {
      $('hudPhoneDot').hidden = !(pb && Number(pb.unread || 0) > 0);
    }

    // 5. M3 System 1 Micro-Beat Readout & Unified Composer Branch Sync
    const mb = snapshot?.micro_beats;
    const mbToggle = $('microBeatToggleBtn');
    const mbPanel = $('microBeatPanel');
    const mbItems = Array.isArray(mb?.items) ? mb.items : [];
    const mbLimit = Number(mb?.limit || 3);
    const mbRemain = Math.max(0, mbLimit - mbItems.length);
    const fastAvail = Boolean(mb?.fast_lane_available);
    if (composerBranchMode === 'micro' && (!fastAvail || mbRemain <= 0)) {
      composerBranchMode = 'action';
    }
    if (mbToggle) {
      mbToggle.hidden = !(ready && !previewOn && fastAvail && mbRemain > 0);
      mbToggle.classList.toggle('is-active', composerBranchMode === 'micro');
      if ($('microBeatToggleLabel')) {
        $('microBeatToggleLabel').textContent = '轻探 ' + mbRemain + '/' + mbLimit;
      }
    }
    for (const barId of ['composerModeBar', 'sheetModeBar']) {
      const bar = $(barId);
      if (!bar) continue;
      bar.hidden = !(ready && !previewOn && fastAvail);
      bar.querySelectorAll('[data-composer-mode]').forEach(btn => {
        const isMicroBtn = btn.dataset.composerMode === 'micro';
        const activeBtn = btn.dataset.composerMode === composerBranchMode;
        btn.classList.toggle('is-active', activeBtn);
        btn.setAttribute('aria-selected', String(activeBtn));
        if (isMicroBtn) {
          btn.textContent = '轻探 ' + mbRemain + '/' + mbLimit;
          btn.disabled = mbRemain <= 0;
        }
      });
    }
    if (mbPanel) {
      const showMb = Boolean(ready && !previewOn && mbItems.length > 0);
      mbPanel.hidden = !showMb;
      if ($('microBeatLog')) {
        const sig = mbItems.map(x => x.id).join(',');
        if ($('microBeatLog').dataset.sig !== sig) {
          $('microBeatLog').dataset.sig = sig;
          $('microBeatLog').textContent = '';
          for (const item of mbItems) {
            const box = node('div', 'micro-beat-item');
            box.append(node('div', 'micro-beat-probe', '轻探：' + (item.input || '')));
            for (const m of (item.messages || [])) {
              const row = node('div', '');
              if (m.speaker) row.append(node('strong', '', m.speaker));
              row.append(document.createTextNode(m.text || ''));
              box.append(row);
            }
            $('microBeatLog').append(box);
          }
        }
      }
    }
  }

  async function submitMidSceneInterrupt(rawText) {
    const text = String(rawText || '').trim();
    if (!text || interruptBusy) return;
    const previewOn = hasPreviewNodes();
    let targetKind = 'committed';
    let targetId = '';
    let cutIdx = 0;
    if (previewOn && streamPreview) {
      targetKind = 'preview';
      targetId = streamPreview.request_id;
      cutIdx = Math.max(0, (streamPreview.revealed || 1) - 1);
    } else if (snapshot?.playback?.segment_id) {
      targetKind = snapshot.playback.cluster_buffered ? 'cluster_beat' : 'committed';
      targetId = snapshot.playback.segment_id;
      cutIdx = Math.max(0, (snapshot.playback.revealed || 1) - 1);
    } else {
      return;
    }
    const isCommittedRollback = (targetKind === 'committed');
    interruptBusy = true;
    if ($('interruptSendBtn')) $('interruptSendBtn').disabled = true;
    if (isCommittedRollback) intentionalEpochSwitch = true;
    try {
      haptic(12);
      uiCue('choice_commit');
      stopVoice();
      const reqId = 'int-' + (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36));
      await api('interrupt', {
        request_id: reqId,
        save_epoch: cache.epoch,
        base_revision: snapshot.revision,
        target_kind: targetKind,
        target_id: targetId,
        cut_after_index: cutIdx,
        action: text,
      });
      if (targetKind === 'preview') {
        const keptCount = cutIdx + 1;
        activeLiveCut = { requestId: targetId, keptCount };
        if (streamPreview && streamPreview.request_id === targetId) {
          streamPreview.messages = streamPreview.messages.slice(0, keptCount);
          streamPreview.revealed = Math.min(streamPreview.messages.length, keptCount);
          streamPreview.liveCut = true;
        }
        if (retainedPreview && retainedPreview.request_id === targetId) {
          retainedPreview.messages = retainedPreview.messages.slice(0, keptCount);
          retainedPreview.revealed = Math.min(retainedPreview.messages.length, keptCount);
          retainedPreview.liveCut = true;
        }
        if (earlyStreamPreview && earlyStreamPreview.request_id === targetId) {
          earlyStreamPreview = null;
        }
        handoffPreview = null;
        render();
        controls();
      }
      interruptSheetOpen = false;
      if ($('interruptInput')) $('interruptInput').value = '';
      if ($('interruptQuickSheet')) $('interruptQuickSheet').hidden = true;
      toast('已当场打断，未读后文已彻底作废');
      await restore();
    } catch (err) {
      if (isCommittedRollback) intentionalEpochSwitch = false;
      toast('打断失败：' + (err?.message || err));
    } finally {
      interruptBusy = false;
      if ($('interruptSendBtn')) $('interruptSendBtn').disabled = false;
    }
  }

  async function sendMicroBeat(rawText = '', source = 'inline') {
    const text = String(rawText || '').trim();
    if (!text || microBeatBusy) return;
    if (text.length > 240) {
      toast('轻探内容请控制在 240 字内，长文请切至「正式行动」分支');
      return;
    }
    microBeatBusy = true;
    controls();
    try {
      haptic(8);
      const res = await api('micro-beat', { save_epoch: cache.epoch, text });
      if (res?.escalate) {
        toast(res.reason || '此操作需由主模型正式演绎，已为你切回「正式行动」分支');
        composerBranchMode = 'action';
        cache.draft = text;
        syncDraftInputs(text);
        syncInputHeight($('input'));
        save();
        if (res.ok || res.entry) {
          await restore();
        } else {
          controls();
        }
        if (isMobileViewport() && !composerSheetOpen) {
          openComposerSheet({ focus: true });
        }
        return;
      }
      if (composerSheetOpen) closeComposerSheet();
      cache.draft = '';
      syncDraftInputs('');
      if ($('input')) $('input').style.height = 'auto';
      if ($('sheetInput')) $('sheetInput').style.height = 'auto';
      save();
      uiCue('advance');
      await restore();
    } catch (err) {
      toast('快探失败：' + (err?.message || err));
    } finally {
      microBeatBusy = false;
      controls();
    }
  }

  async function openPhoneDialog() {
    const dlg = $('phoneDialog');
    if (!dlg) return;
    haptic(8);
    uiCue('sheet_open');
    openSheetDialog(dlg);
    if (clusterIdleTimer) { clearTimeout(clusterIdleTimer); clusterIdleTimer = null; }
    if ($('phoneBody')) $('phoneBody').textContent = '正在连接加密信号…';
    try {
      phoneCacheData = await api('phone');
      renderPhoneDialog();
    } catch (err) {
      if ($('phoneBody')) $('phoneBody').textContent = '无法读取随身手机：' + (err?.message || err);
    }
  }

  function renderPhoneDialog() {
    const d = phoneCacheData;
    const body = $('phoneBody');
    if (!d || !body) return;
    if ($('phoneClockText')) {
      const ck = d.clock || {};
      $('phoneClockText').textContent = '第' + (ck.day || 1) + '天 ' + (ck.time || '12:00') + (d.weekday ? (' · ' + d.weekday) : '');
    }
    $('phoneTabBar')?.querySelectorAll('[data-phone-tab]').forEach(btn => {
      const activeTab = btn.dataset.phoneTab === phoneActiveTab;
      btn.classList.toggle('is-active', activeTab);
      btn.setAttribute('aria-selected', String(activeTab));
    });
    body.textContent = '';

    if (phoneActiveTab === 'messages') {
      for (const th of (d.threads || [])) {
        const card = node('div', 'phone-thread-card' + (th.unread > 0 ? ' has-unread' : ''));
        const top = node('div', 'phone-thread-top');
        top.append(
          node('span', 'phone-contact-name', th.contact + (th.unread > 0 ? (' · 未读 ' + th.unread) : '')),
          node('span', 'phone-contact-meta', th.co_present ? '同在现场' : (th.location || '行程中'))
        );
        card.append(top);
        const list = node('div', 'phone-msg-list');
        if (!th.messages?.length) {
          list.append(node('div', 'phone-msg-row', '暂无加密消息记录'));
        } else {
          for (const m of th.messages) {
            const cls = 'phone-msg-row' + (m.sender === '徐志北' ? ' is-me' : '') + (m.kind === 'call' ? ' is-call' : '');
            const row = node('div', cls, (m.kind === 'call' ? '【来电】' : '') + (m.sender === '徐志北' ? '我：' : (m.sender + '：')) + (m.text || ''));
            if (m.clock) row.append(node('span', 'phone-msg-clock', m.clock));
            list.append(row);
          }
        }
        card.append(list);

        if (th.unread > 0) {
          const dispRow = node('div', 'phone-actions-row');
          for (const [dispKey, lbl] of [['ignore_read', '已读不回'], ['mute_flip', '静音反扣'], ['mark_read', '标为已读']]) {
            const b = node('button', 'btn-outline compact-btn', lbl);
            b.type = 'button';
            b.onclick = async () => {
              if (phoneBusy) return;
              phoneBusy = true;
              try {
                const res = await api('phone/disposition', { save_epoch: cache.epoch, contact: th.contact, disposition: dispKey });
                phoneCacheData = res.phone || phoneCacheData;
                renderPhoneDialog();
                void restore();
                toast('已记录手机处置：' + lbl);
              } catch (e) { toast(e?.message || String(e)); } finally { phoneBusy = false; }
            };
            dispRow.append(b);
          }
          card.append(dispRow);
        }

        if (th.can_message) {
          const sendRow = node('div', 'interrupt-input-row');
          const inp = node('input', 'interrupt-input');
          inp.type = 'text';
          inp.maxLength = 160;
          inp.placeholder = d.fast_lane_available
            ? ('给场外的' + th.contact + '发微信（剩 ' + Math.max(0, (d.max_send_per_gap || 2) - (d.sent_in_gap || 0)) + ' 条）…')
            : '需配置独立高速副模型 HTTP API 以实时收信';
          inp.disabled = !d.fast_lane_available;
          const btn = node('button', 'btn-outline compact-btn', '发送');
          btn.type = 'button';
          btn.disabled = !d.fast_lane_available;
          btn.onclick = async () => {
            const txt = inp.value.trim();
            if (!txt || phoneBusy) return;
            phoneBusy = true;
            btn.disabled = true;
            try {
              const res = await api('phone/message', { save_epoch: cache.epoch, contact: th.contact, text: txt });
              phoneCacheData = res.phone || phoneCacheData;
              renderPhoneDialog();
              void restore();
              toast(th.contact + '已回复');
            } catch (e) { toast(e?.message || String(e)); } finally { phoneBusy = false; btn.disabled = false; }
          };
          sendRow.append(inp, btn);
          card.append(sendRow);
        }
        body.append(card);
      }
    } else if (phoneActiveTab === 'cameras') {
      const cams = (d.cameras || []).filter(cam => !cam.channel || cam.channel === 'video' || cam.channel === 'audio');
      if (!cams.length) {
        body.append(node('div', 'phone-cam-card', '尚未部署隐蔽监测装置。可在行囊中部署针孔摄像头或录音器后在此实时查看。'));
      } else {
        for (const cam of cams) {
          const isVideo = cam.channel === 'video';
          const card = node('div', 'phone-cam-card');
          const top = node('div', 'phone-thread-top');
          top.append(node('span', 'phone-contact-name', cam.name + ' · ' + cam.location), node('span', 'phone-contact-meta', cam.spot));
          const vp = node('div', 'phone-cam-viewport');
          vp.append(
            node('span', 'phone-cam-live', isVideo ? '● LIVE' : '● 监听中'),
            document.createTextNode(
              (isVideo ? '当前探测：' : '当前拾音：')
              + (cam.remote_cast?.length ? cam.remote_cast.join('、') : (isVideo ? '室内静默无人' : '室内静默无声'))
            )
          );
          const actRow = node('div', 'phone-actions-row');
          const btn = node('button', 'cta-gold compact-btn', isVideo ? '远程窥探此刻画面' : '远程窃听此刻动静');
          btn.type = 'button';
          btn.onclick = () => {
            closeSheetDialog($('phoneDialog'));
            const actionText = isVideo
              ? ('打开手机暗镜，远程查看部署在' + cam.location + '的' + cam.name + '实时画面。')
              : ('打开手机终端，远程监听部署在' + cam.location + '的' + cam.name + '实时动静。');
            void enqueue(actionText, { code: 'inspect_deployed', item_id: cam.item_id }, 'CUSTOM');
          };
          actRow.append(btn);
          card.append(top, vp, actRow);
          body.append(card);
        }
      }
    } else {
      const radar = d.schedule_radar;
      const rows = radar?.heroines || [];
      if (!rows.length) {
        body.append(node('div', 'phone-thread-card', '暂无行程情报。'));
      } else {
        for (const h of rows) {
          const card = node('div', 'phone-thread-card');
          const top = node('div', 'phone-thread-top');
          top.append(
            node('span', 'phone-contact-name', h.name),
            node('span', 'phone-contact-meta', h.co_present ? '此刻同场' : ('现处：' + (h.current_location || '未知')))
          );
          const slots = (h.slots || []).map(s => (s.period || '') + ':' + (s.location || '—')).join('  |  ');
          card.append(top, node('div', 'phone-msg-row', slots || '行程迷雾中'));
          body.append(card);
        }
      }
    }
  }

  function cancelWagerFlow({ closeDialog = true } = {}) {
    wagerRollToken += 1;
    if (wagerRollTimer !== null) {
      clearTimeout(wagerRollTimer);
      wagerRollTimer = null;
    }
    wagerCtx = null;
    wagerBusy = false;
    if ($('wagerRollBtn')) $('wagerRollBtn').disabled = false;
    if ($('wagerSkipBtn')) $('wagerSkipBtn').disabled = false;
    const dlg = $('wagerDialog');
    if (closeDialog && dlg?.open) closeSheetDialog(dlg);
    scheduleClusterIdleSeal();
  }

  async function maybeOpenScaleWager({ text, op, optionId, dailyTactic = '' }) {
    if (wagerBusy) return false;
    try {
      const selected = { segment_id: snapshot.playback.segment_id, option_id: optionId };
      const stance = String(dailyTactic || dailyTacticState?.stance || '');
      const prev = await api('wager/preview', {
        save_epoch: cache.epoch,
        action: text,
        selection: selected,
        operation: op || null,
        daily_tactic: stance,
      });
      if (!prev || !prev.triggered) return false;
      wagerRollToken += 1;
      if (wagerRollTimer !== null) {
        clearTimeout(wagerRollTimer);
        wagerRollTimer = null;
      }
      wagerCtx = { text, op, optionId, dailyTactic: stance, preview: prev, selectedStakes: [...(prev.selected_stakes || [])] };
      renderWagerDialog();
      const dlg = $('wagerDialog');
      if (dlg) {
        uiCue('sheet_open');
        openSheetDialog(dlg);
        if (clusterIdleTimer) { clearTimeout(clusterIdleTimer); clusterIdleTimer = null; }
      }
      return true;
    } catch (_) {
      return false;
    }
  }

  function renderWagerDialog() {
    if (!wagerCtx?.preview) return;
    const pv = wagerCtx.preview;
    if ($('wagerTag')) $('wagerTag').textContent = pv.primary_label || '高张力博弈 · 天平称重';
    if ($('wagerHeading')) $('wagerHeading').textContent = pv.target ? ('对峙「' + pv.target + '」 · 押注落锤') : '高张力博弈 · 押注落锤';
    if ($('wagerBeam')) $('wagerBeam').style.transform = 'rotate(' + (pv.tilt_deg || 0) + 'deg)';
    const od = pv.odds || {};
    if ($('wagerScoreReadout')) $('wagerScoreReadout').textContent = '综合胜算 ' + (od.win_total || 50) + '%';
    if ($('wagerOddsBar')) {
      $('wagerOddsBar').textContent = '';
      for (const [cls, val] of [['wager-seg-crit', od.crit_success], ['wager-seg-win', od.success], ['wager-seg-part', od.partial_cost], ['wager-seg-reb', od.rebound]]) {
        const seg = node('div', cls);
        seg.style.width = (val || 0) + '%';
        $('wagerOddsBar').append(seg);
      }
    }
    if ($('wagerOddsLegend')) {
      $('wagerOddsLegend').textContent = '大胜 ' + (od.crit_success || 0) + '% · 达成 ' + (od.success || 0) + '% · 险胜 ' + (od.partial_cost || 0) + '% · 反噬 ' + (od.rebound || 0) + '%';
    }
    if ($('wagerVerdictBanner')) $('wagerVerdictBanner').hidden = true;
    if ($('wagerRollBtn')) $('wagerRollBtn').disabled = false;
    if ($('wagerSkipBtn')) $('wagerSkipBtn').disabled = false;
    const list = $('wagerStakes');
    if (list) {
      list.textContent = '';
      for (const st of (pv.available_stakes || [])) {
        const isSel = wagerCtx.selectedStakes.includes(st.id);
        const row = node('button', 'wager-stake-row' + (isSel ? ' is-selected' : ''));
        row.type = 'button';
        const main = node('div', 'wager-stake-main');
        main.append(node('strong', '', st.label), node('span', '', st.cost_note || ''));
        row.append(main, node('span', 'wager-stake-bonus', '+' + st.bonus + '%'));
        if (!st.auto_free) {
          row.onclick = async () => {
            if (wagerBusy || !wagerCtx) return;
            haptic(6);
            if (wagerCtx.selectedStakes.includes(st.id)) {
              wagerCtx.selectedStakes = wagerCtx.selectedStakes.filter(x => x !== st.id);
            } else {
              wagerCtx.selectedStakes = [...wagerCtx.selectedStakes, st.id];
            }
            try {
              const selected = { segment_id: snapshot.playback.segment_id, option_id: wagerCtx.optionId };
              const nextPrev = await api('wager/preview', {
                save_epoch: cache.epoch,
                action: wagerCtx.text,
                selection: selected,
                operation: wagerCtx.op || null,
                daily_tactic: (wagerCtx.dailyTactic || dailyTacticState?.stance || ''),
                selected_stakes: wagerCtx.selectedStakes,
              });
              if (nextPrev?.triggered && wagerCtx) {
                wagerCtx.preview = nextPrev;
                renderWagerDialog();
              }
            } catch (_) {}
          };
        }
        list.append(row);
      }
    }
  }

  if ($('clusterSealBtn')) $('clusterSealBtn').onclick = () => void sealCluster('manual');
  if ($('clusterFullSealBtn')) $('clusterFullSealBtn').onclick = () => void sealCluster('full');
  if ($('playbackInterruptBtn')) {
    $('playbackInterruptBtn').onclick = ev => {
      ev.stopPropagation();
      haptic(8);
      interruptSheetOpen = !interruptSheetOpen;
      if ($('interruptQuickSheet')) $('interruptQuickSheet').hidden = !interruptSheetOpen;
      if (interruptSheetOpen) $('interruptInput')?.focus();
    };
  }
  if ($('interruptCloseBtn')) {
    $('interruptCloseBtn').onclick = () => {
      interruptSheetOpen = false;
      if ($('interruptQuickSheet')) $('interruptQuickSheet').hidden = true;
    };
  }
  document.querySelectorAll('[data-interrupt-chip]').forEach(btn => {
    btn.onclick = () => {
      const v = btn.dataset.interruptChip || '';
      if ($('interruptInput')) $('interruptInput').value = v;
      void submitMidSceneInterrupt(v);
    };
  });
  if ($('interruptSendBtn')) {
    $('interruptSendBtn').onclick = () => void submitMidSceneInterrupt($('interruptInput')?.value || '');
  }
  function setComposerBranchMode(nextMode, { openInput = false } = {}) {
    const modeVal = nextMode === 'micro' ? 'micro' : 'action';
    const mb = snapshot?.micro_beats;
    const mbRemain = Math.max(0, Number(mb?.limit || 3) - (Array.isArray(mb?.items) ? mb.items.length : 0));
    if (modeVal === 'micro' && (!mb?.fast_lane_available || mbRemain <= 0)) {
      composerBranchMode = 'action';
      toast('当前不可用轻探（次数已满或未配置高速副模型），已切回正式行动');
    } else {
      composerBranchMode = modeVal;
    }
    if (openInput) {
      if (isMobileViewport()) {
        openComposerSheet({ focus: true });
      } else {
        customComposerExpanded = true;
      }
    }
    controls();
    if (openInput && !isMobileViewport()) {
      requestAnimationFrame(() => { sizing(); $('input')?.focus(); });
    }
  }
  if ($('microBeatToggleBtn')) {
    $('microBeatToggleBtn').onclick = () => {
      haptic(8);
      setComposerBranchMode(composerBranchMode === 'micro' ? 'action' : 'micro', { openInput: composerBranchMode !== 'micro' });
    };
  }
  document.querySelectorAll('[data-composer-mode]').forEach(btn => {
    btn.onclick = () => {
      haptic(6);
      setComposerBranchMode(btn.dataset.composerMode || 'action');
    };
  });
  if ($('hudPhoneBtn')) $('hudPhoneBtn').onclick = () => void openPhoneDialog();
  if ($('phoneDialog')) {
    $('phoneDialog').addEventListener('close', () => scheduleClusterIdleSeal());
  }
  $('phoneTabBar')?.querySelectorAll('[data-phone-tab]').forEach(btn => {
    btn.onclick = () => {
      haptic(6);
      phoneActiveTab = btn.dataset.phoneTab || 'messages';
      renderPhoneDialog();
    };
  });
  if ($('wagerDialog')) {
    $('wagerDialog').addEventListener('cancel', () => cancelWagerFlow({ closeDialog: false }));
    $('wagerDialog').addEventListener('close', () => cancelWagerFlow({ closeDialog: false }));
  }
  if ($('wagerSkipBtn')) {
    $('wagerSkipBtn').onclick = () => {
      const ctx = wagerCtx;
      cancelWagerFlow({ closeDialog: true });
      if (ctx) {
        void enqueue(ctx.text, ctx.op, ctx.optionId, {
          bypassWager: true,
          dailyTactic: ctx.dailyTactic || '',
        });
      }
    };
  }
  if ($('wagerRollBtn')) {
    $('wagerRollBtn').onclick = async () => {
      if (!wagerCtx || wagerBusy) return;
      const myToken = ++wagerRollToken;
      const rollEpoch = cache.epoch;
      wagerBusy = true;
      $('wagerRollBtn').disabled = true;
      if ($('wagerSkipBtn')) $('wagerSkipBtn').disabled = true;
      try {
        haptic(14);
        uiCue('choice_commit');
        const selected = { segment_id: snapshot.playback.segment_id, option_id: wagerCtx.optionId };
        const res = await api('wager/roll', {
          save_epoch: rollEpoch,
          base_revision: snapshot.revision,
          action: wagerCtx.text,
          selection: selected,
          operation: wagerCtx.op || null,
          daily_tactic: (wagerCtx.dailyTactic || dailyTacticState?.stance || ''),
          selected_stakes: wagerCtx.selectedStakes,
        });
        if (myToken !== wagerRollToken || rollEpoch !== cache.epoch || !wagerCtx || $('wagerDialog')?.dataset.closing === '1' || !$('wagerDialog')?.open) {
          wagerBusy = false;
          return;
        }
        const tk = res?.ticket;
        const banner = $('wagerVerdictBanner');
        if (banner && tk) {
          banner.hidden = false;
          banner.className = 'wager-verdict-banner' + (tk.tone === 'crimson' ? ' is-crimson' : tk.tone === 'jade' ? ' is-jade' : '');
          banner.textContent = tk.outcome_label + '（落点 ' + tk.roll_val + '）';
        }
        wagerRollTimer = setTimeout(() => {
          wagerRollTimer = null;
          if (myToken !== wagerRollToken || rollEpoch !== cache.epoch || !wagerCtx || $('wagerDialog')?.dataset.closing === '1') {
            wagerBusy = false;
            return;
          }
          const ctx = wagerCtx;
          wagerCtx = null;
          wagerBusy = false;
          closeSheetDialog($('wagerDialog'));
          if (ctx && tk?.wager_id) {
            void enqueue(ctx.text, ctx.op, ctx.optionId, {
              bypassWager: true,
              wagerId: tk.wager_id,
              dailyTactic: ctx.dailyTactic || '',
            });
          }
        }, 720);
      } catch (err) {
        if (myToken !== wagerRollToken) return;
        wagerBusy = false;
        $('wagerRollBtn').disabled = false;
        if ($('wagerSkipBtn')) $('wagerSkipBtn').disabled = false;
        toast('称重落锤失败：' + (err?.message || err));
      }
    };
  }

  applyPrefs();
  viewport();
  syncDraftInputs(cache.draft);
  syncInputHeight($('input'));
  save();
  render();
  void loadVoiceConfig().catch(() => null);
  void loadAudioAssets().catch(() => null);
  void loadAgyConfig().catch(() => null);
  connectSSE();
  void restore();
  setInterval(() => { if (!document.hidden && !sseOpen) void restore(); }, 15000);
})();

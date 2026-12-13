#!/usr/bin/env node
/**
 * 深渊天平 · 安卓优先前端视觉自动连拍与布局体检工具 (Zero-Dependency Node CDP)
 *
 * 依赖：Termux 原生 `chromium` (`pkg install -y tur-repo x11-repo && pkg install -y chromium`) + Node 22+/26+
 * 用法：
 *   node 开发者功能/开发者工具/ui_visual_snap.mjs [--url http://127.0.0.1:5000] [--out /tmp/abyss-snaps] [--width 390] [--height 844]
 *
 * 安全保证：100% 只读截屏（绝不触发行动提交、体力消耗或存档写入）；若目标 URL 未运行，自动拉起只读临时 Flask 预览服并在结束后自动销毁。
 */

import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..', '..');

function parseArgs(argv) {
  const opts = {
    url: '',
    out: '/data/data/com.termux/files/home/.gemini/antigravity-cli/brain/67f168b3-71a8-41ae-bff4-454694b10184/scratch/ui-snaps',
    width: 390,
    height: 844,
    dpr: 2,
    shots: 'all',
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--url' && argv[i + 1]) opts.url = argv[++i];
    else if (a === '--out' && argv[i + 1]) opts.out = argv[++i];
    else if (a === '--width' && argv[i + 1]) opts.width = Number(argv[++i]) || 390;
    else if (a === '--height' && argv[i + 1]) opts.height = Number(argv[++i]) || 844;
    else if (a === '--dpr' && argv[i + 1]) opts.dpr = Number(argv[++i]) || 2;
    else if (a === '--shots' && argv[i + 1]) opts.shots = argv[++i];
  }
  return opts;
}

function findChromium() {
  const candidates = [
    process.env.CHROMIUM_BIN,
    '/data/data/com.termux/files/usr/bin/chromium-browser',
    '/data/data/com.termux/files/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/chromium',
    '/usr/bin/google-chrome',
  ].filter(Boolean);
  for (const bin of candidates) {
    if (fs.existsSync(bin)) return bin;
  }
  throw new Error('未找到 Chromium，请先运行: pkg install -y tur-repo x11-repo && pkg install -y chromium');
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

async function isHttpAlive(url) {
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(1200) });
    return res.ok;
  } catch {
    return false;
  }
}

async function startTempPreviewServer(port) {
  const pyCode = `
import os, sys
from flask import Flask, send_from_directory
root = sys.argv[1]
port = int(sys.argv[2])
sys.path.insert(0, root)
app = Flask(__name__)
from story_service import register_story_routes
register_story_routes(app, root, tts_prewarmer=None)

@app.route('/')
def index():
    return send_from_directory(root, 'main_template.html')

@app.route('/api/audio_assets')
def audio_assets_stub():
    return {'characters': {}, 'ambient': {}}

@app.route('/<path:filename>')
def static_files(filename):
    return send_from_directory(root, filename)

import logging
logging.getLogger('werkzeug').setLevel(logging.ERROR)
app.run(host='127.0.0.1', port=port, threaded=True, use_reloader=False)
`;
  const proc = spawn('python3', ['-c', pyCode, PROJECT_ROOT, String(port)], {
    cwd: PROJECT_ROOT,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let stderr = '';
  proc.stderr.on('data', d => { stderr += d.toString(); });

  const baseUrl = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 40; i++) {
    if (proc.exitCode !== null) {
      throw new Error(`临时预览服务启动失败: ${stderr}`);
    }
    if (await isHttpAlive(`${baseUrl}/api/story/snapshot`)) {
      return { proc, baseUrl };
    }
    await new Promise(r => setTimeout(r, 250));
  }
  proc.kill('SIGTERM');
  throw new Error(`临时预览服务超时未就绪: ${stderr}`);
}

class CDPClient {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.ws = null;
    this.seq = 0;
    this.pending = new Map();
  }
  connect() {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(this.wsUrl);
      this.ws = ws;
      ws.addEventListener('open', () => resolve());
      ws.addEventListener('error', err => reject(err));
      ws.addEventListener('message', ev => {
        const msg = JSON.parse(typeof ev.data === 'string' ? ev.data : Buffer.from(ev.data).toString('utf8'));
        if (msg.id && this.pending.has(msg.id)) {
          const { resolve: res, reject: rej } = this.pending.get(msg.id);
          this.pending.delete(msg.id);
          if (msg.error) rej(new Error(`CDP ${msg.error.code}: ${msg.error.message}`));
          else res(msg.result);
        }
      });
    });
  }
  send(method, params = {}) {
    const id = ++this.seq;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async eval(expression) {
    const r = await this.send('Runtime.evaluate', {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (r.exceptionDetails) {
      throw new Error(`Eval error: ${r.exceptionDetails.text || JSON.stringify(r.exceptionDetails)}`);
    }
    return r.result?.value;
  }
  close() {
    try { this.ws?.close(); } catch {}
  }
}

async function launchChromium(bin, debugPort, width, height) {
  const userDataDir = `/data/data/com.termux/files/usr/tmp/abyss-cdp-${debugPort}`;
  fs.rmSync(userDataDir, { recursive: true, force: true });
  fs.mkdirSync(userDataDir, { recursive: true });

  const args = [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    '--disable-software-rasterizer',
    '--hide-scrollbars',
    '--mute-audio',
    '--no-first-run',
    '--no-default-browser-check',
    `--remote-debugging-port=${debugPort}`,
    `--user-data-dir=${userDataDir}`,
    `--window-size=${width},${height}`,
    'about:blank',
  ];
  const proc = spawn(bin, args, { stdio: ['ignore', 'pipe', 'pipe'] });
  let stderr = '';
  proc.stderr.on('data', d => { stderr += d.toString(); });

  const versionUrl = `http://127.0.0.1:${debugPort}/json/list`;
  for (let i = 0; i < 60; i++) {
    if (proc.exitCode !== null) {
      throw new Error(`Chromium 启动退出 (${proc.exitCode}): ${stderr.slice(-800)}`);
    }
    try {
      const res = await fetch(versionUrl, { signal: AbortSignal.timeout(800) });
      if (res.ok) {
        const targets = await res.json();
        const page = targets.find(t => t.type === 'page' && t.webSocketDebuggerUrl);
        if (page) return { proc, wsUrl: page.webSocketDebuggerUrl, userDataDir };
      }
    } catch {}
    await new Promise(r => setTimeout(r, 250));
  }
  proc.kill('SIGKILL');
  throw new Error(`Chromium CDP 端口超时未响应: ${stderr.slice(-800)}`);
}

async function sleep(ms) {
  return new Promise(r => setTimeout(r, ms));
}

async function snap(cdp, outDir, name, width, height, dpr) {
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: dpr,
    mobile: true,
    screenWidth: width,
    screenHeight: height,
  });
  await sleep(320);

  const metrics = await cdp.eval(`(() => {
    const q = s => document.querySelector(s);
    const rect = el => {
      if (!el || el.hidden) return null;
      const r = el.getBoundingClientRect();
      if (!r.width && !r.height) return null;
      return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
    };
    const opts = [...document.querySelectorAll('#choices .story-option')].map(el => ({
      id: el.dataset.option,
      card: rect(el),
      seal: rect(el.querySelector('.option-seal')),
      head: rect(el.querySelector('.option-head')),
      aside: rect(el.querySelector('.option-aside')),
      text: rect(el.querySelector('.option-text')),
    }));
    return {
      theme: document.documentElement.dataset.theme,
      stageMode: document.documentElement.dataset.stageMode,
      bodyClass: document.body.className,
      viewport: { w: window.innerWidth, h: window.innerHeight },
      topbar: rect(q('#topbar')),
      subhead: rect(q('#stageSubheadStack')),
      settlement: rect(q('#settlement')),
      composer: rect(q('#composer')),
      gameDock: rect(q('#gameDock')),
      decisionPanel: rect(q('#decisionPanel')),
      options: opts,
      openDialog: q('dialog[open]')?.id || null,
      horizontalOverflow: document.documentElement.scrollWidth > window.innerWidth,
    };
  })()`);

  const { data } = await cdp.send('Page.captureScreenshot', {
    format: 'png',
    fromSurface: true,
  });
  const filePath = path.join(outDir, `${name}.png`);
  fs.writeFileSync(filePath, Buffer.from(data, 'base64'));
  return { name, filePath, metrics };
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  fs.mkdirSync(opts.out, { recursive: true });

  const chromiumBin = findChromium();
  let serverProc = null;
  let targetUrl = opts.url;

  if (!targetUrl) {
    if (await isHttpAlive('http://127.0.0.1:5000/api/story/snapshot')) {
      targetUrl = 'http://127.0.0.1:5000';
    } else {
      const srvPort = await getFreePort();
      const srv = await startTempPreviewServer(srvPort);
      serverProc = srv.proc;
      targetUrl = srv.baseUrl;
    }
  }

  const debugPort = await getFreePort();
  const browser = await launchChromium(chromiumBin, debugPort, opts.width, opts.height);
  const cdp = new CDPClient(browser.wsUrl);
  const report = [];

  try {
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 });
    await cdp.send('Emulation.setDeviceMetricsOverride', {
      width: opts.width,
      height: opts.height,
      deviceScaleFactor: opts.dpr,
      mobile: true,
    });

    await cdp.send('Page.navigate', { url: targetUrl });
    await sleep(1600);

    // Wait for initial snapshot hydration
    await cdp.eval(`new Promise(resolve => {
      const t0 = Date.now();
      const check = () => {
        const title = document.querySelector('#sceneTitle')?.textContent || '';
        const hasMsg = document.querySelectorAll('#messages > .msg').length > 0;
        if ((hasMsg || !document.body.classList.contains('mode-empty')) || Date.now() - t0 > 5000) resolve(true);
        else setTimeout(check, 120);
      };
      check();
    })`);

    // Helper: switch theme & stageMode cleanly via localStorage prefs + dataset
    const setMode = async (theme, stageMode) => {
      await cdp.eval(`(() => {
        document.querySelectorAll('dialog[open]').forEach(d => d.close());
        const key = 'abyss_ui_prefs_v1';
        let p = {};
        try { p = JSON.parse(localStorage.getItem(key) || '{}'); } catch {}
        p.uiRev = 'neon_gal_v1';
        p.theme = ${JSON.stringify(theme)};
        p.stageMode = ${JSON.stringify(stageMode)};
        p.stageMotion = 'on';
        p.uiSfx = false;
        p.ambientAudio = false;
        p.charGreetings = false;
        localStorage.setItem(key, JSON.stringify(p));
        document.documentElement.dataset.theme = p.theme;
        document.documentElement.dataset.stageMode = p.stageMode;
      })()`);
      await cdp.send('Page.reload', { ignoreCache: true });
      await sleep(1300);
      // Dismiss prologue folio if auto-opened on fresh save
      await cdp.eval(`(() => {
        const skip = document.querySelector('#prologueFolioSkip');
        if (skip && !document.querySelector('#prologueFolio')?.hidden) skip.click();
      })()`);
      await sleep(250);
    };

    // Helper: advance playback to decision state cleanly (UI playback advance is local-only, never consumes stamina)
    const ensureDecisionVisible = async () => {
      await cdp.eval(`(async () => {
        for (let i = 0; i < 24; i++) {
          if (document.body.classList.contains('mode-decision')) break;
          const adv = document.querySelector('#advance');
          if (adv && !adv.hidden && !adv.disabled) {
            adv.click();
            await new Promise(r => setTimeout(r, 80));
          } else break;
        }
      })()`);
      await sleep(450);
    };

    const shotList = opts.shots === 'all'
      ? ['stream_neon', 'galgame_neon', 'stream_noir', 'stream_ivory', 'galgame_ivory', 'narrow360_neon', 'hub_host', 'hub_roster', 'hub_map', 'hub_bag']
      : opts.shots.split(',').map(s => s.trim()).filter(Boolean);

    if (shotList.includes('stream_neon')) {
      await setMode('neon', 'stream');
      await ensureDecisionVisible();
      report.push(await snap(cdp, opts.out, '01_stream_decision_neon', opts.width, opts.height, opts.dpr));
    }

    if (shotList.includes('narrow360_neon')) {
      await setMode('neon', 'stream');
      await ensureDecisionVisible();
      report.push(await snap(cdp, opts.out, '02_narrow360_decision_neon', 360, 780, opts.dpr));
    }

    if (shotList.includes('galgame_neon')) {
      await setMode('neon', 'galgame');
      await ensureDecisionVisible();
      report.push(await snap(cdp, opts.out, '04_galgame_decision_neon', opts.width, opts.height, opts.dpr));
      await cdp.eval(`(() => { document.querySelector('#deckToggleBtn')?.click(); })()`);
      await sleep(380);
      report.push(await snap(cdp, opts.out, '03_galgame_stage_neon', opts.width, opts.height, opts.dpr));
    }

    if (shotList.includes('galgame_ivory')) {
      await setMode('ivory', 'galgame');
      await ensureDecisionVisible();
      report.push(await snap(cdp, opts.out, '06b_galgame_decision_ivory', opts.width, opts.height, opts.dpr));
    }

    if (shotList.includes('stream_noir')) {
      await setMode('noir', 'stream');
      await ensureDecisionVisible();
      report.push(await snap(cdp, opts.out, '05_stream_decision_noir', opts.width, opts.height, opts.dpr));
    }

    if (shotList.includes('stream_ivory')) {
      await setMode('ivory', 'stream');
      await ensureDecisionVisible();
      report.push(await snap(cdp, opts.out, '06_stream_decision_ivory', opts.width, opts.height, opts.dpr));
    }

    if (shotList.includes('curtain_preview')) {
      for (const [theme, tier, quote, fname] of [
        ['neon', 'B', '温声应下她的叮嘱却不急着放手，见她刚解开发夹的那缕鬓发还散在颊边微微挡着视线，便守着分寸倾身问一句要不要帮她顺手重新别回鬓间……', '11_curtain_neon_tierB'],
        ['neon', 'C', '借着她刚要拿毛巾的空当起身走到矮凳边半蹲下来，直接拿起干毛巾，伸手轻轻托住她微凉湿润的雪白脚踝替她擦干贴药。', '12_curtain_neon_tierC'],
        ['ivory', 'B', '温声应下她的叮嘱却不急着放手，见她刚解开发夹的那缕鬓发还散在颊边微微挡着视线，便守着分寸倾身问一句要不要帮她顺手重新别回鬓间……', '13_curtain_ivory_tierB'],
      ]) {
        await setMode(theme, 'galgame');
        await cdp.eval(`(() => {
          const c = document.querySelector('#stageCurtain');
          if (!c) return;
          c.hidden = false;
          c.classList.remove('is-hiding', 'is-error', 'is-review');
          c.dataset.tier = ${JSON.stringify(tier)};
          const seal = document.querySelector('#curtainTierSeal');
          if (seal) seal.textContent = ${JSON.stringify(tier)};
          const bg = document.querySelector('#curtainBackdropImg');
          const galSrc = document.querySelector('#galgameHeroImg')?.getAttribute('src') || document.querySelector('#stageBackdrop')?.getAttribute('src') || '';
          if (bg && galSrc) { bg.src = galSrc; bg.classList.add('is-ready'); }
          const title = document.querySelector('#curtainTitle');
          if (title) title.textContent = '屏息酝酿 · 构思这一幕';
          const sub = document.querySelector('#curtainSub');
          if (sub) sub.textContent = '正在铺陈这一幕的光影与对白，片刻即启。';
          const wh = document.querySelector('#curtainWhisper');
          if (wh) {
            wh.textContent = ${JSON.stringify(tier === 'C' ? '秤杆骤沉，呼吸与心跳在同一瞬收紧，这一步已无回转……' : '沈知韫的目光静如晚窗薄雾，却总在睫羽轻动间藏着波澜……')};
            wh.hidden = false;
            wh.classList.add('is-fresh');
          }
          const q = document.querySelector('#curtainActionQuote');
          if (q) {
            const raw = ${JSON.stringify(quote)};
            q.textContent = raw.length > 76 ? raw.slice(0, 76) + '…' : raw;
            q.hidden = false;
          }
          const cancel = document.querySelector('#curtainCancelBtn');
          if (cancel) cancel.hidden = false;
          const hint = document.querySelector('#curtainNudgeHint');
          if (hint) hint.hidden = false;
        })()`);
        await sleep(360);
        report.push(await snap(cdp, opts.out, fname, opts.width, opts.height, opts.dpr));
      }
    }

    if (shotList.some(s => s.startsWith('hub_'))) {
      await setMode('neon', 'stream');
      await ensureDecisionVisible();
      for (const [key, tab, fname] of [
        ['hub_host', 'host', '07_hub_host_neon'],
        ['hub_roster', 'roster', '08_hub_roster_neon'],
        ['hub_map', 'map', '09_hub_map_neon'],
        ['hub_bag', 'bag', '10_hub_bag_neon'],
      ]) {
        if (!shotList.includes(key)) continue;
        await cdp.eval(`(() => {
          const btn = document.querySelector('#gameDock [data-hub-tab="${tab}"]') || document.querySelector('#worldTabs [data-tab="${tab}"]');
          if (btn) btn.click();
        })()`);
        await sleep(420);
        report.push(await snap(cdp, opts.out, fname, opts.width, opts.height, opts.dpr));
      }
    }

    const summaryPath = path.join(opts.out, 'report.json');
    fs.writeFileSync(summaryPath, JSON.stringify(report, null, 2), 'utf8');
    console.log(JSON.stringify({ ok: true, out: opts.out, count: report.length, files: report.map(r => r.filePath) }, null, 2));
  } finally {
    cdp.close();
    try { browser.proc.kill('SIGTERM'); } catch {}
    try { fs.rmSync(browser.userDataDir, { recursive: true, force: true }); } catch {}
    if (serverProc) {
      try { serverProc.kill('SIGTERM'); } catch {}
    }
  }
}

main().catch(err => {
  console.error('[ui_visual_snap ERROR]', err?.stack || err);
  process.exit(1);
});

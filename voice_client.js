(function (global) {
    'use strict';
    const TTS_TIMEOUT_MS = 130000;
    const TTS_TTFB_TIMEOUT_MS = 78000;
    const TTS_PAID_TTFB_TIMEOUT_MS = 55000;
    const TTS_DRAMA_TTFB_TIMEOUT_MS = 55000;
    const TTS_CHUNK_IDLE_TIMEOUT_MS = 30000;
    const MSE_OPEN_TIMEOUT_MS = 4000;
    const MAX_DIAG_ENTRIES = 48;
    const FREE_DEFAULT_ROLES = new Set(['旁白', '动作', '徐志北', '徐志北·心声']);
    const fishDefaults = Object.freeze({
        speed: 1, volume: 0, normalize_loudness: true,
        temperature: 0.68, top_p: 0.75,
        latency: 'balanced', chunk_length: 180, min_chunk_length: 40,
        repetition_penalty: 1.18, condition_on_previous_chunks: true,
        normalize: true, language: 'zh-CN', format: 'mp3',
        mp3_bitrate: 128, opus_bitrate: -1000, sample_rate: 44100,
        max_new_tokens: 1024, early_stop_threshold: 1.0,
        quality_guard: true,
        pronunciation_dictionary_id: '', pronunciation_dictionary_version: ''
    });
    const VOICE_CLIENT_HEADER = Object.freeze({ 'X-Voice-Client': '1' });
    const FORMAT_RATES = Object.freeze({
        mp3: [32000, 44100],
        opus: [48000],
        wav: [8000, 16000, 24000, 32000, 44100]
    });
    const PREFETCH_PASSTHROUGH_KEYS = Object.freeze([
        'tts_model', 'speed', 'volume', 'normalize_loudness',
        'temperature', 'top_p', 'latency', 'chunk_length', 'min_chunk_length',
        'repetition_penalty', 'condition_on_previous_chunks', 'normalize',
        'language', 'format', 'mp3_bitrate', 'opus_bitrate', 'sample_rate',
        'max_new_tokens', 'early_stop_threshold', 'quality_guard',
        'pronunciation_dictionary_id', 'pronunciation_dictionary_version',
        'rate', 'pitch'
    ]);
    const KNOWN_CACHE_HITS = new Set(['mem', 'disk', 'inflight_stream', 'inflight_wait', 'miss', 'client_blob', 'skip']);
    const channels = new Map();
    const diagRing = [];

    function sanitizeDetail(raw, maxLen = 160) {
        const s = String(raw == null ? '' : raw).replace(/[\r\n]+/g, ' ').trim();
        if (!s) return '';
        return s.replace(/(?:Bearer\s+[A-Za-z0-9._~+/-]{6,}|(?:api[_-]?key|token)\s*[:=]\s*["']?[A-Za-z0-9._~+/-]{6,}["']?)/gi, '[REDACTED]')
            .replace(/\s+/g, ' ')
            .slice(0, maxLen);
    }
    function recordDiag(entry = {}) {
        const row = {
            ts: Date.now(),
            channel: String(entry.channel || ''),
            speaker: String(entry.speaker || ''),
            kind: String(entry.kind || ''),
            mode: String(entry.mode || ''),
            cache_hit: String(entry.cache_hit || ''),
            server_key_prefix: String(entry.server_key_prefix || ''),
            model: String(entry.model || ''),
            fallback: Boolean(entry.fallback),
            ttfb_ms: Number.isFinite(Number(entry.ttfb_ms)) ? Math.round(Number(entry.ttfb_ms)) : null,
            total_ms: Number.isFinite(Number(entry.total_ms)) ? Math.round(Number(entry.total_ms)) : null,
            bytes: Number.isFinite(Number(entry.bytes)) ? Math.round(Number(entry.bytes)) : 0,
            http_status: Number.isFinite(Number(entry.http_status)) ? Math.round(Number(entry.http_status)) : null,
            error_code: String(entry.error_code || 'ok'),
            stage: String(entry.stage || ''),
            detail: sanitizeDetail(entry.detail)
        };
        diagRing.push(row);
        if (diagRing.length > MAX_DIAG_ENTRIES) diagRing.shift();
        return row;
    }
    function getDiagnostics(limit = 32) {
        const n = Math.max(1, Math.min(MAX_DIAG_ENTRIES, Math.round(Number(limit) || 32)));
        return diagRing.slice(-n).reverse();
    }
    function clearDiagnostics() {
        diagRing.length = 0;
    }
    function readSafeHeader(response, name, validator) {
        try {
            const raw = response && response.headers && typeof response.headers.get === 'function'
                ? response.headers.get(name)
                : '';
            const val = String(raw || '').trim();
            if (!val) return '';
            if (validator && !validator(val)) return '';
            return val;
        } catch (_) {
            return '';
        }
    }
    function extractResponseMeta(response) {
        const cacheHit = readSafeHeader(response, 'X-TTS-Cache', v => KNOWN_CACHE_HITS.has(v));
        const keyPrefix = readSafeHeader(response, 'X-TTS-Key', v => /^[0-9a-f]{6,16}$/i.test(v));
        const model = readSafeHeader(response, 'X-Fish-Model', v => /^[a-z0-9._-]{2,32}$/i.test(v) && !v.includes('/'));
        const fallback = readSafeHeader(response, 'X-TTS-Fallback', v => v === '1' || v === '0') === '1';
        const errorCode = readSafeHeader(response, 'X-TTS-Error-Code', v => /^[a-z0-9_]{2,32}$/i.test(v));
        const retryAfterRaw = readSafeHeader(response, 'Retry-After', v => /^\d+(?:\.\d+)?$/.test(v));
        const retryAfter = retryAfterRaw ? Math.max(0, Number(retryAfterRaw)) : 0;
        return { cacheHit, keyPrefix, model, fallback, errorCode, retryAfter };
    }
    function defaultTtfbFor(payload) {
        const model = String((payload && payload.tts_model) || '').trim().toLowerCase();
        const isPaid = Boolean(model && model !== 'edge' && !model.endsWith('-free'));
        if (isPaid) return TTS_PAID_TTFB_TIMEOUT_MS;
        return TTS_TTFB_TIMEOUT_MS;
    }
    function isId3OnlyBytes(bytes) {
        if (!bytes || bytes.length < 10) return false;
        let offset = 0;
        let sawId3 = false;
        while (offset + 10 <= bytes.length
            && bytes[offset] === 0x49 && bytes[offset + 1] === 0x44 && bytes[offset + 2] === 0x33
            && bytes[offset + 3] >= 2 && bytes[offset + 3] <= 4 && bytes[offset + 4] === 0) {
            const b6 = bytes[offset + 6], b7 = bytes[offset + 7], b8 = bytes[offset + 8], b9 = bytes[offset + 9];
            if ((b6 | b7 | b8 | b9) & 0x80) return true;
            const tagSize = (b6 << 21) | (b7 << 14) | (b8 << 7) | b9;
            const footer = (bytes[offset + 5] & 0x10) ? 10 : 0;
            offset += 10 + tagSize + footer;
            sawId3 = true;
            if (offset >= bytes.length) return true;
        }
        return sawId3 && (bytes.length - offset) < 24;
    }
    function concatChunksCapped(chunks, maxBytes = 8192) {
        let total = 0;
        for (const c of chunks) total += c ? c.byteLength : 0;
        const outLen = Math.min(total, maxBytes);
        const out = new Uint8Array(outLen);
        let pos = 0;
        for (const c of chunks) {
            if (!c || !c.byteLength || pos >= outLen) break;
            const slice = c.byteLength > outLen - pos ? c.subarray(0, outLen - pos) : c;
            out.set(slice, pos);
            pos += slice.byteLength;
        }
        return out;
    }
    async function validateAudioBlobHeader(blob, contentType) {
        if (!blob || !blob.size) {
            const e = new Error('生成的音频为空，请重试。');
            e.code = 'empty_audio';
            throw e;
        }
        if (String(contentType || '').toLowerCase().includes('mpeg') && typeof blob.arrayBuffer === 'function' && blob.size <= 65536) {
            try {
                const head = new Uint8Array(await blob.arrayBuffer());
                if (isId3OnlyBytes(head)) {
                    const e = new Error('返回的音频缺少有效音轨帧，请重试。');
                    e.code = 'invalid_audio';
                    throw e;
                }
            } catch (err) {
                if (err && err.code === 'invalid_audio') throw err;
            }
        }
    }
    function makeTimeoutError(stage) {
        const msg = stage === 'ttfb'
            ? '语音首包等待超时，请重试。'
            : (stage === 'chunk_idle' ? '语音流传输中断超时，请重试。' : '语音生成等待超时，请稍后重试。');
        const err = new Error(msg);
        err.name = 'TimeoutError';
        err.code = 'timeout';
        err.timeoutStage = stage || 'total';
        return err;
    }
    function number(value, fallback, min, max) {
        const n = parseFloat(value);
        return Number.isFinite(n) ? Math.max(min, Math.min(max, n)) : fallback;
    }
    function flag(value, fallback = true) {
        if (value === undefined || value === null) return fallback;
        if (typeof value === 'boolean') return value;
        const s = String(value).trim().toLowerCase();
        if (['1', 'true', 'yes', 'on'].includes(s)) return true;
        if (['0', 'false', 'no', 'off'].includes(s)) return false;
        return fallback;
    }
    function cleanToken(value, pattern, maxLen = 64) {
        const s = String(value == null ? '' : value).trim();
        if (!s || s.length > maxLen) return '';
        return pattern.test(s) ? s : '';
    }
    function normalizeFish(cfg = {}) {
        const chunk = Math.round(number(cfg.chunk_length, 180, 100, 300));
        const fmt = ['mp3', 'opus', 'wav'].includes(cfg.format) ? cfg.format : 'mp3';
        const mp3Rate = [64, 128, 192].includes(Number(cfg.mp3_bitrate)) ? Number(cfg.mp3_bitrate) : 128;
        const opusRate = [-1000, 24000, 32000, 48000, 64000].includes(Number(cfg.opus_bitrate)) ? Number(cfg.opus_bitrate) : -1000;
        const allowedRates = FORMAT_RATES[fmt];
        const rawRate = Number(cfg.sample_rate);
        const sampleRate = allowedRates.includes(rawRate) ? rawRate : allowedRates[allowedRates.length - 1];
        return {
            speed: +number(cfg.speed, 1, 0.5, 2).toFixed(2),
            volume: +number(cfg.volume, 0, -20, 20).toFixed(1),
            normalize_loudness: flag(cfg.normalize_loudness, true),
            temperature: +number(cfg.temperature, 0.68, 0, 1).toFixed(2),
            top_p: +number(cfg.top_p, 0.75, 0, 1).toFixed(2),
            latency: ['low', 'normal', 'balanced'].includes(cfg.latency) ? cfg.latency : 'balanced',
            chunk_length: chunk,
            min_chunk_length: Math.min(chunk, Math.round(number(cfg.min_chunk_length, 40, 0, 100))),
            repetition_penalty: +number(cfg.repetition_penalty, 1.18, 1, 2).toFixed(2),
            condition_on_previous_chunks: flag(cfg.condition_on_previous_chunks, true),
            normalize: flag(cfg.normalize, true),
            language: cfg.language === undefined || cfg.language === null ? fishDefaults.language : cleanToken(cfg.language, /^[A-Za-z0-9_-]{1,35}$/, 35),
            format: fmt,
            mp3_bitrate: mp3Rate,
            opus_bitrate: opusRate,
            sample_rate: sampleRate,
            max_new_tokens: Math.round(number(cfg.max_new_tokens, 1024, 128, 4096)),
            early_stop_threshold: +number(cfg.early_stop_threshold, 1.0, 0, 1).toFixed(2),
            quality_guard: flag(cfg.quality_guard, true),
            pronunciation_dictionary_id: cleanToken(cfg.pronunciation_dictionary_id, /^[A-Za-z0-9._:-]{1,128}$/, 128),
            pronunciation_dictionary_version: cleanToken(cfg.pronunciation_dictionary_version, /^[A-Za-z0-9._:-]{1,64}$/, 64)
        };
    }
    function buildPayload(text, cfg = {}, settings = {}, emotion = '', speaker = '', prosodyMod = null, extra = null) {
        const voice = cfg.voice || 'fish:';
        const body = { text, voice, emotion };
        if (speaker) body.speaker = String(speaker);
        if (voice.startsWith('edge:')) {
            Object.assign(body, { rate: cfg.rate || '-8%', pitch: cfg.pitch || '-4Hz', volume: cfg.volume || '+0%', emotion: '' });
        } else {
            const fallbackModel = FREE_DEFAULT_ROLES.has(String(speaker || ''))
                ? (settings.free_tts_model || 's3-pro-free')
                : (settings.fish_tts_model || 's3-pro-free');
            Object.assign(body, normalizeFish(cfg), { tts_model: cfg.tts_model || fallbackModel });
            if (prosodyMod && typeof prosodyMod === 'object') {
                const sc = number(prosodyMod.speed_scale, 1, 0.85, 1.10);
                if (Math.abs(sc - 1) >= 0.005) body.speed_scale = +sc.toFixed(2);
                const eb = number(prosodyMod.expressive_boost, 0, 0, 0.12);
                if (eb >= 0.01) body.expressive_boost = +eb.toFixed(2);
                const il = Math.round(number(prosodyMod.intimate_level, 0, -1, 3));
                if (il !== 0) body.intimate_level = il;
            }
            if (extra && typeof extra === 'object') {
                if (typeof extra.context_hint === 'string' && extra.context_hint.trim()) {
                    body.context_hint = extra.context_hint.trim().slice(0, 60);
                }
                if (typeof extra.subtext_hint === 'string' && extra.subtext_hint.trim()) {
                    body.subtext_hint = extra.subtext_hint.trim().slice(0, 60);
                }
                if (typeof extra.voice_script === 'string' && extra.voice_script.trim()) {
                    body.voice_script = extra.voice_script.trim();
                }
                if (extra.skip_auto_cue === true) body.skip_auto_cue = true;
                if (extra.retake === true) body.retake = true;
                if (extra.raw_params === true) body.raw_params = true;
                if (extra.cache_only === true) body.cache_only = true;
            }
        }
        return body;
    }
    async function checkedResponse(response) {
        if (response.ok) return response;
        const meta = extractResponseMeta(response);
        let message = '服务请求失败，请稍后重试。';
        let data = null;
        try {
            if (typeof response.json === 'function') {
                data = await response.json();
            } else if (typeof response.text === 'function') {
                const rawText = await response.text();
                if (rawText) data = JSON.parse(rawText);
            }
        } catch (_) {}
        if (data && typeof data === 'object') {
            if (data.error || data.msg) message = data.error || data.msg;
        }
        const error = new Error(message);
        error.status = response.status;
        error.code = (data && data.error_code) || meta.errorCode || ('http_' + response.status);
        if (data && Number.isFinite(Number(data.upstream_status))) {
            error.upstreamStatus = Number(data.upstream_status);
        }
        const retrySec = (data && Number.isFinite(Number(data.retry_after))) ? Number(data.retry_after) : meta.retryAfter;
        if (retrySec > 0) error.retryAfter = retrySec;
        throw error;
    }
    async function requestJson(url, options = {}, timeoutMs = 10000) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), timeoutMs);
        try {
            const headers = { ...VOICE_CLIENT_HEADER, ...(options.headers || {}) };
            const response = await checkedResponse(await fetch(url, { ...options, headers, signal: controller.signal }));
            return await response.json();
        } catch (error) {
            if (controller.signal.aborted) throw new Error('连接等待超时，请检查服务后重试。');
            throw error;
        } finally { clearTimeout(timer); }
    }
    function getFishKeyStatus() {
        return requestJson('/api/fish_key?t=' + Date.now(), { cache: 'no-store' }, 8000);
    }
    function saveFishKey(apiKey, verify = false) {
        return requestJson('/api/fish_key', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ api_key: String(apiKey || '').trim(), verify: !!verify })
        }, verify ? 15000 : 8000);
    }
    function clearFishKey() {
        return requestJson('/api/fish_key', { method: 'DELETE' }, 8000);
    }
    function setVoiceTier(tier) {
        return requestJson('/api/voice_tier', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ tier: String(tier || 'free') })
        }, 10000);
    }
    function getAudioAssets() {
        return requestJson('/api/audio_assets?t=' + Date.now(), { cache: 'no-store' }, 6000);
    }
    function getServerDiagnostics(limit = 32) {
        const n = Math.max(1, Math.min(64, Math.round(Number(limit) || 32)));
        return requestJson('/api/tts/diagnostics?limit=' + n + '&t=' + Date.now(), { cache: 'no-store' }, 6000);
    }
    function cancel(channel) {
        const job = channels.get(channel);
        if (job) {
            if (typeof job.dispose === 'function') job.dispose();
            else job.controller.abort();
        }
    }
    async function requestAudio(payload, {
        channel = 'audio',
        timeoutMs = TTS_TIMEOUT_MS,
        ttfbTimeoutMs = 0,
        maxBytes = Infinity,
        cacheOnly = false,
        isPrefetch = false,
        kind = ''
    } = {}) {
        cancel(channel);
        const started = Date.now();
        const reqBody = (cacheOnly || isPrefetch)
            ? { ...payload, ...(cacheOnly ? { cache_only: true } : {}), ...(isPrefetch ? { prefetch: true } : {}) }
            : payload;
        const job = { controller: new AbortController(), timedOut: false, timeoutStage: '' };
        channels.set(channel, job);
        const effTotal = Math.max(1, Number(timeoutMs) || TTS_TIMEOUT_MS);
        // 缓冲接口在整句合成完前不会发送响应头，仅当调用方显式指定 ttfbTimeoutMs（如落幕预暖）时启用首包短超时
        const effTtfb = Number(ttfbTimeoutMs) > 0 ? Math.min(effTotal, Number(ttfbTimeoutMs)) : 0;
        let ttfbTimer = effTtfb > 0 ? setTimeout(() => {
            job.timedOut = true;
            job.timeoutStage = 'ttfb';
            job.controller.abort();
        }, effTtfb) : null;
        const totalTimer = setTimeout(() => {
            job.timedOut = true;
            job.timeoutStage = job.timeoutStage || 'total';
            job.controller.abort();
        }, effTotal);
        let respMeta = { cacheHit: '', keyPrefix: '', model: '', fallback: false };
        let ttfbMs = null;
        try {
            const response = await checkedResponse(await fetch('/api/tts', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', ...VOICE_CLIENT_HEADER },
                body: JSON.stringify(reqBody),
                signal: job.controller.signal
            }));
            if (ttfbTimer) { clearTimeout(ttfbTimer); ttfbTimer = null; }
            ttfbMs = Date.now() - started;
            respMeta = extractResponseMeta(response);
            if (!(response.headers.get('content-type') || '').startsWith('audio/')) {
                const e = new Error('服务没有返回可播放的音频。');
                e.code = 'non_audio';
                throw e;
            }
            let blob;
            if (Number.isFinite(maxBytes) && response.body) {
                const reader = response.body.getReader(), parts = [];
                let size = 0;
                try {
                    while (true) {
                        const part = await reader.read();
                        if (part.done) break;
                        size += part.value.byteLength;
                        if (size > maxBytes) {
                            await reader.cancel();
                            const e = new Error('音频超过预取容量限制。');
                            e.code = 'too_large';
                            throw e;
                        }
                        parts.push(part.value);
                    }
                    blob = new Blob(parts, { type: response.headers.get('content-type') });
                } finally { reader.releaseLock(); }
            } else blob = await response.blob();
            if (blob.size > maxBytes) {
                const e = new Error('音频超过预取容量限制。');
                e.code = 'too_large';
                throw e;
            }
            if (!blob.size) {
                const e = new Error('生成的音频为空，请重试。');
                e.code = 'empty_audio';
                throw e;
            }
            await validateAudioBlobHeader(blob, response.headers.get('content-type') || '');
            if (job.controller.signal.aborted) throw new DOMException('已取消语音等待', 'AbortError');
            recordDiag({
                channel,
                speaker: payload?.speaker || '',
                kind,
                mode: cacheOnly ? 'cache_only_buffered' : 'buffered',
                cache_hit: respMeta.cacheHit || 'miss',
                server_key_prefix: respMeta.keyPrefix,
                model: respMeta.model || payload?.tts_model || '',
                fallback: respMeta.fallback,
                ttfb_ms: ttfbMs,
                total_ms: Date.now() - started,
                bytes: blob.size,
                http_status: 200,
                error_code: 'ok',
                stage: 'done'
            });
            return blob;
        } catch (error) {
            const finalErr = job.timedOut ? makeTimeoutError(job.timeoutStage || 'total') : error;
            if (finalErr?.name !== 'AbortError') {
                recordDiag({
                    channel,
                    speaker: payload?.speaker || '',
                    kind,
                    mode: cacheOnly ? 'cache_only_buffered' : 'buffered',
                    cache_hit: respMeta.cacheHit || 'miss',
                    server_key_prefix: respMeta.keyPrefix,
                    model: respMeta.model || payload?.tts_model || '',
                    fallback: respMeta.fallback,
                    ttfb_ms: ttfbMs,
                    total_ms: Date.now() - started,
                    http_status: finalErr?.status || null,
                    error_code: finalErr?.code || finalErr?.name || 'error',
                    stage: job.timedOut ? (job.timeoutStage || 'timeout') : 'fetch',
                    detail: finalErr?.message || String(finalErr)
                });
            }
            throw finalErr;
        } finally {
            if (ttfbTimer) clearTimeout(ttfbTimer);
            clearTimeout(totalTimer);
            if (channels.get(channel) === job) channels.delete(channel);
        }
    }
    async function requestStream(payload, {
        channel = 'story',
        onReady,
        onComplete,
        onFallbackBlob,
        timeoutMs = TTS_TIMEOUT_MS,
        ttfbTimeoutMs = 0,
        chunkIdleTimeoutMs = TTS_CHUNK_IDLE_TIMEOUT_MS,
        maxCacheBytes = 12 * 1024 * 1024,
        kind = ''
    } = {}) {
        const fmt = String(payload.format || 'mp3').toLowerCase();
        if (fmt !== 'mp3' || !global.MediaSource || !MediaSource.isTypeSupported('audio/mpeg') || String(payload.voice || '').startsWith('edge:')) return null;
        cancel(channel);
        const started = Date.now();
        const controller = new AbortController();
        const job = { controller, timedOut: false, timeoutStage: '' };
        channels.set(channel, job);
        const media = new MediaSource();
        const url = URL.createObjectURL(media);
        let reader = null;
        let disposed = false;
        let urlRevoked = false;
        let first = true;
        let headersReceived = false;
        let mseFailed = false;
        let ttfbMs = null;
        let totalBytes = 0;
        let respMeta = { cacheHit: '', keyPrefix: '', model: '', fallback: false };
        let contentType = 'audio/mpeg';
        const collectedChunks = [];
        let collectAborted = false;

        const effTotal = Math.max(1, Number(timeoutMs) || TTS_TIMEOUT_MS);
        const effTtfb = Math.min(effTotal, Number(ttfbTimeoutMs) > 0 ? Number(ttfbTimeoutMs) : defaultTtfbFor(payload));
        const effIdle = Math.min(effTotal, Math.max(50, Number(chunkIdleTimeoutMs) || TTS_CHUNK_IDLE_TIMEOUT_MS));

        let ttfbTimer = setTimeout(() => {
            job.timedOut = true;
            job.timeoutStage = 'ttfb';
            controller.abort();
        }, effTtfb);
        let idleTimer = null;
        const resetIdleTimer = () => {
            if (idleTimer) clearTimeout(idleTimer);
            idleTimer = setTimeout(() => {
                job.timedOut = true;
                job.timeoutStage = 'chunk_idle';
                controller.abort();
            }, effIdle);
        };
        const totalTimer = setTimeout(() => {
            job.timedOut = true;
            job.timeoutStage = job.timeoutStage || 'total';
            controller.abort();
        }, effTotal);
        const clearAllTimers = () => {
            if (ttfbTimer) { clearTimeout(ttfbTimer); ttfbTimer = null; }
            if (idleTimer) { clearTimeout(idleTimer); idleTimer = null; }
            clearTimeout(totalTimer);
        };
        const revokeUrlOnce = () => {
            if (urlRevoked) return;
            urlRevoked = true;
            try { URL.revokeObjectURL(url); } catch (_) {}
        };
        const dispose = () => {
            if (disposed) return;
            disposed = true;
            controller.abort();
            clearAllTimers();
            if (reader) reader.cancel().catch(() => {});
            revokeUrlOnce();
            if (channels.get(channel) === job) channels.delete(channel);
        };
        job.dispose = dispose;

        let mediaOpened = (media.readyState === 'open');
        let openWaitResolve = null;
        const onSourceOpen = () => {
            mediaOpened = true;
            if (openWaitResolve) {
                const fn = openWaitResolve;
                openWaitResolve = null;
                fn();
            }
        };
        media.addEventListener('sourceopen', onSourceOpen, { once: true });
        // 仅在收到上游 HTTP 响应头后再启动 MSE 打开超时，避免上游排队耗时误判为 mse_open_timeout
        const waitMediaOpen = () => {
            if (mediaOpened || media.readyState === 'open') return Promise.resolve();
            return new Promise((resolve, reject) => {
                if (disposed || controller.signal.aborted) {
                    reject(new DOMException('已取消', 'AbortError'));
                    return;
                }
                let openTimer = null;
                const cleanOpen = () => {
                    openWaitResolve = null;
                    if (openTimer) { clearTimeout(openTimer); openTimer = null; }
                    controller.signal.removeEventListener('abort', onAbort);
                };
                const onAbort = () => { cleanOpen(); reject(new DOMException('已取消', 'AbortError')); };
                openWaitResolve = () => { cleanOpen(); resolve(); };
                controller.signal.addEventListener('abort', onAbort, { once: true });
                const openMs = Math.min(MSE_OPEN_TIMEOUT_MS, effTotal);
                openTimer = setTimeout(() => {
                    openTimer = null;
                    if (mediaOpened || media.readyState === 'open') {
                        cleanOpen();
                        resolve();
                    } else {
                        cleanOpen();
                        const e = new Error('音频媒体源打开超时。');
                        e.code = 'mse_open_timeout';
                        reject(e);
                    }
                }, Math.max(50, openMs));
            });
        };

        const collectChunk = value => {
            if (collectAborted) return;
            if (totalBytes + value.byteLength > maxCacheBytes) {
                collectAborted = true;
                collectedChunks.length = 0;
                return;
            }
            collectedChunks.push(value);
        };

        const drainToBlob = async (firstPendingChunk = null) => {
            if (firstPendingChunk && firstPendingChunk.byteLength) {
                totalBytes += firstPendingChunk.byteLength;
                collectChunk(firstPendingChunk);
            }
            while (true) {
                const part = await reader.read();
                if (part.done) break;
                if (!part.value || !part.value.length) continue;
                if (disposed || controller.signal.aborted) throw new DOMException('已取消', 'AbortError');
                if (ttfbTimer) { clearTimeout(ttfbTimer); ttfbTimer = null; }
                if (ttfbMs === null) ttfbMs = Date.now() - started;
                resetIdleTimer();
                totalBytes += part.value.byteLength;
                collectChunk(part.value);
            }
            if (!totalBytes || collectAborted || !collectedChunks.length) {
                const e = new Error('音频流降级缓冲失败。');
                e.code = 'mse_fallback_empty';
                throw e;
            }
            return new Blob(collectedChunks, { type: contentType });
        };

        const done = (async () => {
            let failStage = 'fetch';
            try {
                const response = await checkedResponse(await fetch('/api/tts', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', ...VOICE_CLIENT_HEADER },
                    body: JSON.stringify({ ...payload, stream: true }),
                    signal: controller.signal
                }));
                headersReceived = true;
                respMeta = extractResponseMeta(response);
                const ct = response.headers.get('content-type') || '';
                if (!ct.startsWith('audio/') || !response.body) {
                    const e = new Error('没有可播放的音频流。');
                    e.code = 'non_audio';
                    throw e;
                }
                contentType = ct;
                reader = response.body.getReader();

                let buffer = null;
                let pendingChunk = null;
                try {
                    failStage = 'mse_open';
                    await waitMediaOpen();
                    if (disposed || controller.signal.aborted || media.readyState !== 'open') {
                        throw new DOMException('已取消', 'AbortError');
                    }
                    buffer = media.addSourceBuffer('audio/mpeg');
                } catch (mseInitErr) {
                    if (disposed || controller.signal.aborted || mseInitErr?.name === 'AbortError' || typeof onFallbackBlob !== 'function') {
                        throw mseInitErr;
                    }
                    mseFailed = true;
                }

                if (!mseFailed) {
                    failStage = 'stream_read';
                    while (true) {
                        const part = await reader.read();
                        if (part.done) break;
                        if (!part.value || !part.value.length) continue;
                        if (disposed || controller.signal.aborted) {
                            throw new DOMException('已取消', 'AbortError');
                        }
                        if (ttfbTimer) { clearTimeout(ttfbTimer); ttfbTimer = null; }
                        if (ttfbMs === null) ttfbMs = Date.now() - started;
                        resetIdleTimer();
                        if (media.readyState !== 'open') {
                            if (typeof onFallbackBlob === 'function') {
                                mseFailed = true;
                                pendingChunk = part.value;
                                break;
                            }
                            throw new DOMException('已取消', 'AbortError');
                        }
                        totalBytes += part.value.byteLength;
                        collectChunk(part.value);
                        try {
                            failStage = 'mse_append';
                            await new Promise((resolve, reject) => {
                                const clean = () => {
                                    buffer.removeEventListener('updateend', ok);
                                    buffer.removeEventListener('error', fail);
                                    controller.signal.removeEventListener('abort', abort);
                                };
                                const ok = () => { clean(); resolve(); };
                                const fail = () => { clean(); const e = new Error('音频解码失败。'); e.code = 'mse_decode'; reject(e); };
                                const abort = () => { clean(); reject(new DOMException('已取消', 'AbortError')); };
                                buffer.addEventListener('updateend', ok, { once: true });
                                buffer.addEventListener('error', fail, { once: true });
                                controller.signal.addEventListener('abort', abort, { once: true });
                                try {
                                    if (disposed || media.readyState !== 'open' || buffer.updating) {
                                        clean();
                                        reject(new DOMException('已取消', 'AbortError'));
                                        return;
                                    }
                                    buffer.appendBuffer(part.value);
                                } catch (error) { clean(); reject(error); }
                            });
                            failStage = 'stream_read';
                        } catch (appendErr) {
                            if (disposed || controller.signal.aborted || appendErr?.name === 'AbortError' || typeof onFallbackBlob !== 'function') {
                                throw appendErr;
                            }
                            mseFailed = true;
                            break;
                        }
                        if (first && totalBytes >= 256) {
                            first = false;
                            if (onReady) onReady({ meta: respMeta, ttfbMs });
                        }
                    }
                    if (first && totalBytes > 0 && !mseFailed) {
                        const headProbe = concatChunksCapped(collectedChunks, 8192);
                        if (String(contentType || '').toLowerCase().includes('mpeg') && isId3OnlyBytes(headProbe)) {
                            const e = new Error('音频流缺少有效音轨帧，请重试。');
                            e.code = 'invalid_audio';
                            throw e;
                        }
                        first = false;
                        if (onReady) onReady({ meta: respMeta, ttfbMs });
                    }
                }

                if (mseFailed) {
                    failStage = 'mse_fallback_drain';
                    if (media.readyState === 'open') { try { media.endOfStream(); } catch (_) {} }
                    revokeUrlOnce();
                    const fbBlob = await drainToBlob(pendingChunk);
                    await validateAudioBlobHeader(fbBlob, contentType);
                    if (disposed || controller.signal.aborted) throw new DOMException('已取消', 'AbortError');
                    if (typeof onComplete === 'function') { try { onComplete(fbBlob); } catch (_) {} }
                    await onFallbackBlob(fbBlob);
                    recordDiag({
                        channel,
                        speaker: payload?.speaker || '',
                        kind,
                        mode: 'mse_fallback_blob',
                        cache_hit: respMeta.cacheHit || 'miss',
                        server_key_prefix: respMeta.keyPrefix,
                        model: respMeta.model || payload?.tts_model || '',
                        fallback: true,
                        ttfb_ms: ttfbMs,
                        total_ms: Date.now() - started,
                        bytes: fbBlob.size,
                        http_status: 200,
                        error_code: 'ok',
                        stage: 'done'
                    });
                    return { blob: fbBlob, fallbackUsed: true, meta: respMeta };
                }

                if (first) {
                    const e = new Error('音频为空。');
                    e.code = 'empty_audio';
                    throw e;
                }
                if (!disposed && media.readyState === 'open' && !buffer.updating) {
                    try { media.endOfStream(); } catch (_) {}
                }
                let fullBlob = null;
                if (!collectAborted && collectedChunks.length) {
                    fullBlob = new Blob(collectedChunks, { type: contentType });
                    await validateAudioBlobHeader(fullBlob, contentType);
                    if (typeof onComplete === 'function') {
                        try { onComplete(fullBlob); } catch (_) {}
                    }
                }
                recordDiag({
                    channel,
                    speaker: payload?.speaker || '',
                    kind,
                    mode: 'stream',
                    cache_hit: respMeta.cacheHit || 'miss',
                    server_key_prefix: respMeta.keyPrefix,
                    model: respMeta.model || payload?.tts_model || '',
                    fallback: respMeta.fallback,
                    ttfb_ms: ttfbMs,
                    total_ms: Date.now() - started,
                    bytes: totalBytes,
                    http_status: 200,
                    error_code: 'ok',
                    stage: 'done'
                });
                return { blob: fullBlob, fallbackUsed: false, meta: respMeta };
            } catch (error) {
                if (!first && media.readyState === 'open') { try { media.endOfStream('network'); } catch (_) {} }
                const finalErr = job.timedOut ? makeTimeoutError(job.timeoutStage || 'total') : error;
                if (finalErr && typeof finalErr === 'object') {
                    finalErr.headersReceived = headersReceived;
                    finalErr.streamStarted = !first;
                    if (!finalErr.stage) finalErr.stage = job.timedOut ? (job.timeoutStage || 'timeout') : failStage;
                }
                if (finalErr?.name !== 'AbortError') {
                    recordDiag({
                        channel,
                        speaker: payload?.speaker || '',
                        kind,
                        mode: mseFailed ? 'mse_fallback_blob' : 'stream',
                        cache_hit: respMeta.cacheHit || 'miss',
                        server_key_prefix: respMeta.keyPrefix,
                        model: respMeta.model || payload?.tts_model || '',
                        fallback: respMeta.fallback,
                        ttfb_ms: ttfbMs,
                        total_ms: Date.now() - started,
                        bytes: totalBytes,
                        http_status: finalErr?.status || null,
                        error_code: finalErr?.code || finalErr?.name || 'stream_error',
                        stage: finalErr?.stage || failStage,
                        detail: finalErr?.message || String(finalErr)
                    });
                }
                throw finalErr;
            } finally {
                clearAllTimers();
                if (disposed || controller.signal.aborted || first || mseFailed) {
                    if (reader) reader.cancel().catch(() => {});
                    if (!disposed) {
                        disposed = true;
                        revokeUrlOnce();
                    }
                }
                if (channels.get(channel) === job) channels.delete(channel);
            }
        })();
        done.catch(() => {});
        return { url, done, dispose };
    }

    class AudioUrlStore {
        constructor(maxEntries = 36, maxBytes = 24 * 1024 * 1024) {
            this.entries = new Map(); this.tags = new Map();
            this.maxEntries = maxEntries; this.maxBytes = maxBytes;
            this.bytes = 0; this.pinned = null;
        }
        add(blob, tag = '') {
            const url = URL.createObjectURL(blob);
            this.entries.set(url, blob.size); this.bytes += blob.size;
            if (tag) this.tags.set(url, String(tag));
            this.trim(url);
            return url;
        }
        touch(url) {
            if (!this.entries.has(url)) return false;
            const size = this.entries.get(url);
            this.entries.delete(url);
            this.entries.set(url, size);
            return true;
        }
        pin(url) { this.pinned = url; this.touch(url); this.trim(url); }
        has(url) { return this.entries.has(url); }
        remove(url, { force = false } = {}) {
            if (!url || !this.entries.has(url)) return false;
            if (!force && this.pinned === url) return false;
            const size = this.entries.get(url) || 0;
            URL.revokeObjectURL(url);
            this.entries.delete(url);
            this.tags.delete(url);
            this.bytes = Math.max(0, this.bytes - size);
            if (this.pinned === url) this.pinned = null;
            return true;
        }
        pruneOlderTurns(keepTags) {
            const keep = new Set(Array.isArray(keepTags) ? keepTags.filter(Boolean).map(String) : []);
            if (!keep.size) return 0;
            let removed = 0;
            for (const [url, size] of [...this.entries.entries()]) {
                if (url === this.pinned) continue;
                const tag = this.tags.get(url);
                if (tag && !keep.has(tag)) {
                    URL.revokeObjectURL(url);
                    this.entries.delete(url);
                    this.tags.delete(url);
                    this.bytes = Math.max(0, this.bytes - size);
                    removed += 1;
                }
            }
            return removed;
        }
        trim(newest) {
            for (const [url, size] of this.entries) {
                if (this.entries.size <= this.maxEntries && this.bytes <= this.maxBytes) break;
                if (url === this.pinned || url === newest) continue;
                URL.revokeObjectURL(url); this.entries.delete(url); this.tags.delete(url); this.bytes -= size;
            }
        }
        clear() {
            for (const url of this.entries.keys()) URL.revokeObjectURL(url);
            this.entries.clear(); this.tags.clear(); this.bytes = 0; this.pinned = null;
        }
    }
    function prefetchBatch(items, opts = {}) {
        if (!Array.isArray(items) || !items.length) return Promise.resolve({ scheduled: 0 });
        const clean = items.slice(0, 40).filter(it => it && typeof it.text === 'string' && it.text.trim()).map(it => {
            const row = {
                text: it.text,
                speaker: it.speaker || '',
                voice: it.voice || ''
            };
            if (typeof it.emotion === 'string' && it.emotion.trim()) {
                row.emotion = it.emotion.trim().slice(0, 48);
            }
            if (it.speed_scale !== undefined) row.speed_scale = it.speed_scale;
            if (it.expressive_boost !== undefined) row.expressive_boost = it.expressive_boost;
            if (it.intimate_level !== undefined && it.intimate_level !== null && Number.isFinite(Number(it.intimate_level))) {
                row.intimate_level = Math.max(-1, Math.min(3, Math.trunc(Number(it.intimate_level))));
            }
            if (typeof it.context_hint === 'string' && it.context_hint.trim()) {
                row.context_hint = it.context_hint.trim().slice(0, 60);
            }
            if (typeof it.subtext_hint === 'string' && it.subtext_hint.trim()) {
                row.subtext_hint = it.subtext_hint.trim().slice(0, 60);
            }
            if (typeof it.voice_script === 'string' && it.voice_script.trim()) {
                row.voice_script = it.voice_script.trim();
            }
            if (it.skip_auto_cue === true) {
                row.skip_auto_cue = true;
            }
            if (Number.isInteger(it.seq_index) && it.seq_index >= 0) row.seq_index = it.seq_index;
            if (Number.isInteger(it.priority) && it.priority >= 1 && it.priority <= 3) row.priority = it.priority;
            if (typeof it.curtain_required === 'boolean') row.curtain_required = it.curtain_required;
            if (typeof it.kind === 'string' && it.kind.trim()) row.kind = it.kind.trim();
            for (const k of PREFETCH_PASSTHROUGH_KEYS) {
                if (it[k] !== undefined && it[k] !== null && it[k] !== '') {
                    row[k] = it[k];
                }
            }
            return row;
        });
        if (!clean.length) return Promise.resolve({ scheduled: 0 });
        const body = { items: clean };
        if (opts && typeof opts === 'object') {
            if (typeof opts.turn_id === 'string' && opts.turn_id.trim()) body.turn_id = opts.turn_id.trim();
            if (Number.isInteger(opts.cursor) && opts.cursor >= 0) body.cursor = opts.cursor;
            if (opts.replace_turn === true) body.replace_turn = true;
        }
        return fetch('/api/tts/prefetch', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', ...VOICE_CLIENT_HEADER },
            body: JSON.stringify(body)
        }).then(r => (r.ok ? r.json().catch(() => ({ scheduled: clean.length })) : { scheduled: 0 })).catch(() => ({ scheduled: 0 }));
    }

    function getTurnTtsStatus(turnId = '', cursor = null) {
        const params = [];
        if (turnId) params.push('turn_id=' + encodeURIComponent(String(turnId)));
        if (Number.isInteger(cursor) && cursor >= 0) params.push('cursor=' + encodeURIComponent(String(cursor)));
        params.push('t=' + Date.now());
        return requestJson('/api/tts/turn_status?' + params.join('&'), { cache: 'no-store' }, 6000);
    }

    function updateTurnCursor(turnId, cursor = 0) {
        const tid = String(turnId || '').trim();
        if (!tid) return Promise.resolve({ ok: false });
        return requestJson('/api/tts/turn_cursor', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ turn_id: tid, cursor: Math.max(0, Math.trunc(Number(cursor) || 0)) })
        }, 6000).catch(() => ({ ok: false }));
    }

    function retryTurnFailedTts(turnId = '') {
        const tid = String(turnId || '').trim();
        return requestJson('/api/tts/turn_retry_failed', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(tid ? { turn_id: tid } : {})
        }, 8000);
    }

    function clearTtsCache(scope = 'free') {
        return requestJson('/api/tts/cache/clear', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ scope: String(scope || 'free') })
        }, 10000);
    }

    function setVoiceRouting(patch) {
        return requestJson('/api/voice_routing', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(patch && typeof patch === 'object' ? patch : {})
        }, 10000);
    }

    function designVoice(params = {}) {
        const payload = {
            description: String(params.description || '').trim(),
            text: String(params.text || '').trim(),
            language: String(params.language || 'zh').trim() || 'zh',
            count: Math.max(2, Math.min(4, Math.round(number(params.count, 3, 2, 4)))),
            temperature: +number(params.temperature, 0.9, 0.3, 1.0).toFixed(2)
        };
        return requestJson('/api/voice_design', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        }, TTS_TIMEOUT_MS);
    }

    global.VoiceClient = Object.freeze({
        TTS_TIMEOUT_MS, TTS_TTFB_TIMEOUT_MS, TTS_PAID_TTFB_TIMEOUT_MS, TTS_DRAMA_TTFB_TIMEOUT_MS, TTS_CHUNK_IDLE_TIMEOUT_MS,
        fishDefaults, normalizeFish, buildPayload,
        requestJson, requestAudio, requestStream, prefetchBatch, cancel, AudioUrlStore,
        getTurnTtsStatus, updateTurnCursor, retryTurnFailedTts, clearTtsCache,
        recordDiag, getDiagnostics, clearDiagnostics, getServerDiagnostics,
        getFishKeyStatus, saveFishKey, clearFishKey, setVoiceTier, setVoiceRouting, getAudioAssets, designVoice
    });
})(typeof window === 'undefined' ? globalThis : window);

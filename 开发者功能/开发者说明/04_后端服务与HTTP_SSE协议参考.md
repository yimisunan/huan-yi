# 04 · 后端服务与 HTTP / SSE / Long-Polling 协议参考

> **非数据源声明**：本文件为开发者架构参考文档，严禁作为 AI 剧情运行时提示词或世界书注入。
> **覆盖模块**：[`语音运行.py`](../../语音运行.py)、[`story_service.py`](../../story_service.py)、[`scene_chat.py`](../../scene_chat.py)、[`scene_world.py`](../../scene_world.py)。

---

## 1. 服务启动与路由装配架构

整个后端以单个 Flask 实例运行（无 Blueprint，按函数注册到同一 `app`）：

1. **入口 [`语音运行.py`](../../语音运行.py)**：
   - `app = Flask(__name__, static_folder=None)`（关闭默认静态目录，改用白名单路由），`MAX_CONTENT_LENGTH = 5 MiB`。
   - 调用 `register_story_routes(app, BASE_DIR)`（挂载正式互动路由与全局 `/api/story/*` 安全中间件，实例存 `app.extensions['story_service']`）。
   - `register_story_routes` 内部自动调用 `register_scene_routes(app, root, service)`（挂载实验场景路由，实例存 `app.extensions['scene_chat']`）。
   - 启动时顺序执行：`_initialize_config()` → `_cleanup_temp_audio()`（清 `vosi/` 中超过 6h 的临时 mp3）→ 1.5s 后异步唤起浏览器打开 `http://127.0.0.1:5000` → `app.run(host='127.0.0.1', port=5000, threaded=True)`。

### 1.1 `/api/story/*` 统一安全边界与错误映射（[`story_service.py:1539-1585`](../../story_service.py#L1539-L1585)）

对**全部 `/api/story/*`（含 `/api/story/scene/*`）**生效的 `@app.before_request` / `@app.after_request` / `@app.errorhandler`：

| 检查项 | 规则 | 失败状态码 |
|---|---|---|
| 重置熔断 `_reset_guard()` | `.round-runtime/reset-journal.json` 存在则拒绝所有请求 | `400` (`RecoveryError`) |
| Loopback 主机限制 | `request.host` 主机名必在 `{'127.0.0.1', 'localhost', '::1'}` | `403` |
| 同源防 CSRF | 若含 `Origin` 头必须等于 `request.host_url.rstrip('/')`；拒绝 `Sec-Fetch-Site: cross-site` | `403` |
| Worker 鉴权（路径含 `/worker/`） | 请求头 `X-Story-Bridge` 经 `hmac.compare_digest` 匹配 `.round-runtime/story/bridge-key.json` | `403` |
| 浏览器写接口（非 GET 且非 Worker） | 必须带 `X-Story-Client: 1`（`403`）且 `Content-Type: application/json`（`415`） | `403` / `415` |
| 缓存禁止（`after_request`） | 全部响应附带 `Cache-Control: no-store` | — |
| 统一异常映射 | `rr.ConflictError` → `409 {"error": ...}`；其他 `rr.RoundError` / `RecoveryError` → `400 {"error": ...}`；`HTTPException` → 对应状态码 JSON；未捕获服务端异常由 `@app.errorhandler(500)` 兜底返 JSON `500`（生产环境绝不泄漏 HTML 堆栈页） | `400` / `409` / `4xx` / `500` |

### 1.2 语音与配置 `/api/*` 安全边界（[`语音运行.py`](../../语音运行.py)）

对非 `/api/story/*` 的语音与配置路由（`/api/fish_key`、`/api/voice_tier`、`/api/voice_routing`、`/api/voice_design`、`/api/config`、`/api/voice_repo`、`/api/tts`、`/api/tts/prefetch`、`/api/tts/diagnostics`、`/api/voices`、`/api/edge_voices`、`/api/fish_wallet`）统一施加 `@app.before_request` 防护：

| 检查项 | 规则 | 失败状态码 |
|---|---|---|
| Loopback 主机限制 | `request.host` 主机名必在 `{'127.0.0.1', 'localhost', '::1'}` | `403` |
| 同源防 CSRF | 若含 `Origin` 或 `Referer` 头必须匹配 `request.host_url.rstrip('/')`；拒绝 `Sec-Fetch-Site ∈ {'cross-site', 'same-site'}` | `403` |
| 写接口显式客户端头 | 非 `GET`/`HEAD`/`OPTIONS` 的变更接口（`POST/DELETE /api/fish_key`、`POST /api/voice_tier`、`POST /api/voice_routing`、`POST /api/voice_design`、`POST /api/config`、`POST/PATCH/DELETE /api/voice_repo`、`POST /api/tts/prefetch`）强制要求 `X-Voice-Client: 1` | `403` |
| 密钥绝不回显与潜台词/心声零泄露分层 | `/api/fish_key` 仅返回掩码指纹与来源（`cache`/`env`/`none`）；上游报错日志自动脱敏所有 `sk-` / Bearer 令牌；`/api/tts` 对 `drama-3` 严禁将 `[T:]` 心声或 `｛表层｜潜台词｝` 右侧原文 / `hiding:` 拼入括弧，仅剥离右侧并按白名单提取极短英文声学词（仅朗读表层），对 `s2.1-pro*` / `edge` 严格剥离潜台词仅读表层 | — |

---

## 2. 实时通信机制：`_EventHub`、Long-Polling、SSE 与内存预览

### 2.1 `_EventHub` 进程内发布/订阅（[`story_service.py:35-75`](../../story_service.py#L35-L75)）
- 基于 `threading.Condition()` 与环形事件缓冲 `_events`（最多保留最近 **96** 条），维护两条单调递增序号：
  - `seq`：全部客户端可见事件序号（`bridge_control`, `bridge_state`, `save_reset`, `task_state`, `committed`, `story_stream`）。
  - `worker_seq`：仅当 `publish(..., wake_worker=True)` 时递增（新任务入队 `queued`、实验场景入队/重试或网页下发 `bridge_control` 指令）。

### 2.2 Worker Long-Polling（`GET /api/story/worker/wait`）与自适应保活
- 取代传统 3 秒轮询，实现秒级领单与零空转功耗：
  1. 进接口与返回前同步刷新进程内内存时间戳 `self._last_worker_wait_at`（零磁盘写入），并立即检查 `_pending_flags()`（是否有正式 `queued` 任务、120s 内未确认的 `bridge_control` 指令，或 `scene_chat` SQLite 中的 `queued` 任务）。
  2. 有待办立即返回 `{wake: true, reason: "task"|"control", seq, worker_seq, has_task, has_control, service_epoch}`。
  3. 否则阻塞在 `hub.wait_worker(since_seq, timeout)`（`timeout` 钳位 `[0.2, 25.0]` 秒），被事件唤醒或超时后复查 `_pending_flags()` 返回。
  - `_bridge_view()` 结合 `monitor.received_at < 45s` 与 `_last_worker_wait_at < 40s` 判定桥接在线，配合桥接插件 `6s` 活跃 / `30s` 空闲退避心跳，空闲永不误报离线。
  - `scene_chat.py` 在提交实验消息与重试时均同步调用 `story.hub.publish('scene_task', ..., wake_worker=True)`，实现实验任务秒级唤醒。

### 2.3 浏览器 SSE 推送流（`GET /api/story/stream`, `L1605-1629`）
- 查询参数 `?since=<seq>`（缺省取当前最新 `hub.seq`）；响应头 `Content-Type: text/event-stream`、`Cache-Control: no-store`、`X-Accel-Buffering: no`。
- 连接建立立刻发送 `event: ready\ndata: {"seq": N}\n\n`；此后每轮最长等 15s，超时发 `: keepalive\n\n`，有事件则推 `id: <seq>\nevent: <type>\ndata: <json>\n\n`。
- 推送事件类型：`story_stream`（流式预览帧）、`committed`（事务落盘完成）、`task_state`（任务状态变更）、`bridge_state`（桥接运行态/模型/配置变化）、`save_reset`（新档重置完成）。

### 2.4 纯内存 `_stream_preview`、付费语音预热门禁与 `allow_settlement_retry` 协议
- **纯内存预览、Stage 1 前置门禁与早期断点保底（[`stream_chunk()`](../../story_service.py) & [`_trigger_tts_prewarm()`](../../story_service.py)）**：
  - 仅在任务为 `live_interaction` 且处于 `generating`、持有合法租约时接受 `POST /api/story/worker/<key>/stream`（可选附带 `stage1_checkpoint`）。
  - 要求单调 `revision >= 0`（旧帧忽略）、`stage ∈ {'thinking', 'streaming', 'settling', 'settling_retry'}`，并按 `context['cast']` 过滤非法说话人与超长句（≤4000 字传输防呆）。
  - **零延迟前置护栏门禁与提前保底**：当 `stage ∈ {'settling', 'settling_retry'}` 时，若携带 `stage1_checkpoint` 立即调用 `ir.save_stage1_checkpoint()` 原子落盘并置位 `has_stage1_checkpoint = True`（防止 Stage 2 途中崩溃或断网丢稿，且 `submit_result()` 收到无断点的裸错误上报时自动经 `ir.load_stage1_checkpoint()` 校验并保留已有早期断点）；同时对清洗后的 `clean_msgs` 执行 `< 2ms` 一级 `guardrail_check()`，将 `stage1_ready`（布尔）与 `stage1_guard_error` 写入预览帧、SSE `story_stream` 及接口返回，未过检时阻止前端「先幕后结」揭幕与 `settling` 语音预热。
  - 流式到达触发 `_trigger_tts_prewarm(..., stage=stage, voice_director_pending=...)`：默认免费档 `voice_tier: "free"`（`s3-pro-free` / `s2.1-pro-free`）保持 100% 原样（`streaming` 与过检 `settling` 预热前 3 句），切换付费档时自动启用保护门禁（客户端静音跳过、跳过 `streaming` 待过检 `settling` 再预热且限前 2 句），当 Stage 1.5 并行语音导演运行中（`voice_director_pending=True`）暂缓未精修女主台词预热以防重复计费，待精修热补丁到达后自动带 `skip_auto_cue=True` 预热精修剧本；并同构附带 `context_hint`（未精修句的相邻同角色动作兜底）、分档 `voice_scripts[tier]` / `voice_script` 与校验 `intimate.present_actors` 后的韵律参数，同时通过跨阶段行级去重键 `line:{dedup_prefix}:...` 防止 `settling` 已预热台词在 `committed` 落盘后二次外呼。
  - 预览帧数据仅存 `self._stream_preview` 内存字典，**绝不写入 `tasks.json` 或 `RoundStore`**；在 `new_game`、`claim`、租约超时、失败、取消或 `_finish()` 结束时立即 `_clear_preview()`。
- **后台结算原地重试协议（[`result()`](../../story_service.py)）**：
  - 双阶段第 1、2 次提交携带 `allow_settlement_retry: true` 与 `dual_stage_version: 1`；服务端先经 `_sanitize_settlement_mechanical_noise()` 清洗无歧义机械噪声，再试运行 `ir.assemble()` 与 `ir.validate()`。
  - 若抛 `RoundError`（非 `ConflictError`）且错误原因**不含** Stage 1 前台/红线不可重试关键字（例外：错误含 `可补充 fallback_decision` 时允许补全），**保留 `generating` 状态、租约与预扣不退**，返回 HTTP `200 {"retryable_settlement": true, "error": "...", "task": ...}` 供桥接原地重跑 Stage 2；命中 Stage 1 不可重试错则立刻结束不烧 Stage 2 额度。

---

## 3. 全量 HTTP API 路由参考（共 70 个路由装饰器）

### 3.1 入口页面、静态白名单与语音路由（`语音运行.py`，17 装饰器 / 15 路径）

| 方法 | 路径 | 处理器 | 请求参数 / Body | 响应与说明 |
|---|---|---|---|---|
| `GET` | `/` | `index` | — | 返回 `main_template.html`（`Cache-Control: no-cache`） |
| `GET` | `/admin` | `admin` | — | 返回 `voice_manager.html` 声学工坊（`no-cache`） |
| `GET` | `/<path:filename>` | `public_file` | 路径参数 | 严格白名单：放行 8 个根/存档文件（页面/脚本/样式/`data.json` 返回 `no-cache`）、`txt文件/image/` 下合法图片及 `txt文件/audio/` 下合法音频（`Cache-Control: public, max-age=86400`）；拒绝 `..` 与隐藏路径（`404`） |
| `GET` | `/api/audio_assets` | `audio_assets_api` | — | 零配置热扫描 `txt文件/audio/ambient/`（递归含 `scene/` `mood/` `theme/` `stinger/` 子目录，跳过 `.`/`_` 开头目录）与 `txt文件/audio/greetings/<角色名>/`，返回背景音景映射与按 `s1`/`s2`/`s3`/`night`/`default` 分组的角色入场预录语音清单（附 `audio_root`/`greetings_root`） |
| `GET`/`POST`/`DELETE` | `/api/fish_key` | `fish_key_api` | `POST`: `{api_key}`（须 `X-Voice-Client: 1`） | 查询/保存/清空受保护本地 Fish API Key 缓存 `.cache/fish_api_key.json`（`0600` 原子写入）；仅返 `{configured, source, masked}`，绝不回显明文 |
| `POST` | `/api/voice_tier` | `set_voice_tier` | `{tier: "free"|"pro"|"drama"}`（须 `X-Voice-Client: 1`） | 一键切换三女主音质分档并自动套用 `DRAMA3_ROLE_PROFILES`（`drama`）或 `S2_ROLE_PROFILES`（`free`/`pro`），`FREE_DEFAULT_ROLES`（`旁白/动作/徐志北`）保持免费档，原子写回 `voice_config.json` |
| `POST` | `/api/voice_routing` | `set_voice_routing` | `{protagonist_voice_enabled?, action_voice_mode?, action_voice_scope?}`（须 `X-Voice-Client: 1`） | 原子更新 `__settings__` 中的主角语音开关（默认 `false`）及旁白/动作分声道路由（`follow_narrator`/`separate`/`muted`、`all`/`heroines`） |
| `POST` | `/api/voice_design` | `voice_design_api` | `{description, text, language?, count?(2..4), temperature?}`（须 `X-Voice-Client: 1`） | 代理 Fish Audio `POST /v1/voice-design`（`model: voice-design-1`），返回清洗后的 `{status, count, candidates}` 供 `/admin`「✦ 母带工坊」试听与下载克隆 |
| `GET` | `/api/config` | `get_config` | — | 返回规范化后的 `voice_config.json`；文件损坏返 `503` |
| `POST` | `/api/config` | `save_config` | JSON 配置对象（须 `X-Voice-Client: 1`） | 校验、清空 `emotion`、原子覆写 `voice_config.json`；现有文件损坏返 `409` |
| `GET` | `/api/voices` | `get_voices` | `?search=` / `?title=` (≤80字) | 拉取 Fish 私有+公开音色列表（私有优先去重）与可用 `tts_models` |
| `GET` | `/api/edge_voices` | `get_edge_voices` | — | 动态枚举 Edge 中文音色（8s 超时降级静态列表）与不可用提示 |
| `GET` | `/api/fish_wallet` | `get_fish_wallet` | — | 查询 Fish 账户套餐与 API Credit 余额（6s 超时） |
| `GET` | `/api/voice_repo` | `get_voice_repo` | — | 读取 `语音仓库/voice_repo.json` 收藏音色列表 `{items, count}` |
| `POST` | `/api/voice_repo` | `add_voice_repo` | `{id, name?, note?}`（须 `X-Voice-Client: 1`） | 规范化并新增收藏音色（重复返 `409`） |
| `PATCH` | `/api/voice_repo` | `update_voice_repo` | `{id, name?, note?}`（须 `X-Voice-Client: 1`） | 更新指定收藏音色的名称与备注（未找到返 `404`） |
| `DELETE` | `/api/voice_repo` | `delete_voice_repo` | `?id=...`（须 `X-Voice-Client: 1`） | 删除指定收藏音色 |
| `GET`/`POST` | `/api/tts` | `tts_api` | `text`(1–12000), `voice_script?`, `voice`, `speaker?`, `emotion?`, `tts_model?`, `context_hint?`, `speed_scale?`, `expressive_boost?`, `retake?`, `raw_params?`, `stream?`, `cache_only?` | 剥离 `【】*`；`_FREE_FISH_MODELS` 剥离受限 `prosody.speed`/`prosody.volume`（遇上游 400 拒收 `prosody` 自动零计费剥离重试 1 次），`drama-3` 物理丢弃 `subtext_hint` 与 `hiding:` 拼接，仅对无标/单薄单标启用 `context_hint` 安全英文声学白名单转译及精简高动态参数载荷，非 `drama-3` 执行 `[pause]→[break]`、XML 与反义词安全中文降级；基于共享流式在途任务 `_InflightTtsJob` + 4 并发槽，命中后台预热在途任务直接零等待流式尾随（`X-TTS-Cache: inflight_stream`），`cache_only: true` 仅读缓存/在途（未命中返 `404 cache_miss` 不外呼）；`retake: true` 绕过并原子覆写内存/磁盘 LRU；响应附加 `X-Fish-Model`/`X-TTS-Cache`/`X-TTS-Key`/`X-TTS-Fallback`/`X-TTS-TTFB-Ms`/`X-TTS-Error-Code`/`Retry-After` |
| `POST` | `/api/tts/prefetch` | `tts_prefetch_api` | `{items: [{text, voice_script?, voice?, speaker?, tts_model?, emotion?, context_hint?, speed_scale?, expressive_boost?, intimate_level?, ...规范化风格字段}]}`（须 `X-Voice-Client: 1`） | 批量向后预热至多 6 句台词（与 `/api/tts` 共享同一 `_prepare_tts_job` 缓存键、`_InflightTtsJob` 流式在途及付费/免费分区磁盘缓存），由固定 2 Worker 最新批次优先队列低优先级执行（实时活跃 `>=2` 或 429 冷却期自动让路并写入诊断环） |
| `GET` | `/api/tts/diagnostics` | `tts_diagnostics_api` | `?limit=<1..64>` | 同源只读返回后端 `TTS_DIAG_RING` 最近合成/预热诊断记录（缓存命中类型、12 位键前缀、有效模型/是否回退、TTFB/总耗时、HTTP 与上游状态码、脱敏错误分类）及内存缓存/429 冷却/S3 回退态，严禁暴露任何 API Key 或 Bearer 凭据 |

### 3.2 正式互动、档案室、确定性交易、任务、流式推送与 Worker 路由（`story_service.py`）

> **统一行动、零体力交易与无感旁路 AI 融合分界**：地图移动、道具部分/整组赠予（`transfer_item`，含融合暗料 Buff 继承）、主动道具单/多份使用（`use_item`）、单轮多物批量组合（`batch_item_actions`）、隐蔽装置部署/回收/远程查看（`deploy_item` / `retrieve_item` / `inspect_deployed`）、私密珍藏互动（`keepsake_action`）、剧情内 `【商城定制】` 进货、免费恢复道具（含 `×N` 多份封顶连用）与休息（`REST`＋`rest_hours`/`rest_place`，就地或回主宅）统一经 `POST /api/story/tasks` 进入 `story_progression.create()`；**档案室存档槽快照/回档/删除、系统商城兑换、动态进货下架、委托奖励实体化领取、行囊道具轻量改名（`POST /api/story/item/rename`）、经验被动升级、宿主全局专长解锁（`POST /api/story/skill/unlock`）、道具恢复额度积分阶梯扩容（`POST /api/story/item-budget/upgrade`）、商业情报获取与商业杠杆切换**为 0 体力、0 模型调用的纯确定性事务；**行囊道具 AI 无感融合（`POST /api/story/item/combine`）**为 0 体力三阶段无锁事务（先预检、释放锁调用副/主模型推演新道具与合规 Buff、再 2PC WAL 落盘，失败零扣料）；以上全部经独立路由共用 `RoundStore` WAL 原子落盘并广播 SSE `committed` / `save_reset` / `shop_updated`。

| # | 方法 | 路径 | 鉴权 | 关键参数 / Body | 核心行为与返回 |
|---|---|---|---|---|---|
| 1 | `GET` | `/api/story/live` | 同源 | `?before=<seq>&limit=<1..60>` | 正式剧场快照（`DEFAULT_LIVE_LIMIT = 10` 倒序懒加载）：`world`（含 `weekday`、`buffs`、`vigilance`、`passive_tiers`、`host_skills`、`social_insight_hints`、`secrets_unlocked`、`intel`、`shop_state`、`micro_states`（实时同步 `confusion_debt/residual_tension/momentary_ease`）、只读 `greeting_stages` 与脱敏零数字 `mind_cues`（`dissonance/residual_tension/guarded_tier/fragile_recover/has_mood/insight_aura_label`，`insight_aura_label` 仅限 `被动>=Lv.1` 或 `social_insight` 导出，彻底移除原始 `npc_mind[*].resentment` 整数直泄）、`physiology`（含四相周期 `hormone_phase/hormone_hint`、10 日预告 `cycle_day/days_to_ovulation/days_to_next_phase/next_hormone_phase`、`red_ginseng_active/cocoon_active`、只读隐藏互动窗标记 `adrenaline_active/tipsy_turns/public_mask_active/withdrawal_active/masturbation_trace/inter_heroine_max` 与知情阶段，已孕/遮罩严守不泄倒计时、绝不泄露暗箱 `resentment`）、`intimate`、`active_costs`、`stamina_guard`、`progression`（含 `item_budget` / `item_budget_cap` / `item_budget_cap_max` / `item_budget_level` / `item_budget_max_level` / `item_budget_next`）、`host_charm_tier`、`body_zone_meta`、`keepsake_meta`、`items`（含 `fused_from`）、独立 `deployed_items`、`delivered_items`、`visual_assets`）、`settlement`、`playback`、`history`、`has_older`、`stream_preview`、`undo`（5 步滚动撤回摘要）、`revision`、`bridge`（含 `auto_delete_old_chats`/`last_cleanup`）、`save_epoch`、`interaction_protocol` |
| 2 | `GET` | `/api/story/stream` | 同源 | `?since=<seq>` | SSE 实时推送流（`ready` / `story_stream` / `committed` / `task_state` / `bridge_state` / `save_reset` / `shop_updated`） |
| 3 | `POST` | `/api/story/live/progress` | Client | `{save_epoch, segment_id, revealed, completed, catchup?}` | 单调步进演播进度并仅写入 `playback.json` 与 `存档/近期演播.json`，默认返回 `compact: true` 单幕轻量增量降低长局刷新开销；演播未完成时 `_public_segment()` 仅在 `in_progress` 分支附带只读 `trailing_npc_thought_count`（紧随 `messages[:revealed]` 后连续非主角 `thought` 条数，不泄露未揭露文本），供移动端单句焦点舞台与 `catchup: true` 同拍打包女主心声 |
| 4 | `POST` | `/api/story/new-game` | Client | `request_id, save_epoch, confirm, scenario_id?, reroll_only?` | 确认值 `new_game`。仅兼容且尚无正式行动的档案可免费重摇。完整重开前自动备份（含 `phone_store.json`），备份失败即中止；成功后保留 `bridge_monitor` 防闪烁离线并清空 TTS 预热队列。 |
| 5 | `GET` | `/api/story/prologues` | 同源 | — | 返回 12 个序幕的元数据及 `current`、`actions`、`can_reroll`、`incompatible` 和 `save_epoch`。 |
| 6 | `GET` | `/api/story/saves` | 同源 | — | 返回当前存档摘要 `current`（天数/时刻/地点/行动数/魅力/珍藏/剧本标题）、全部轻量化档槽 `slots[]` 与 `save_epoch` |
| 7 | `POST` | `/api/story/saves/snapshot` | Client | `{save_epoch, label?}`（备注 ≤60 字） | 零体力原子创建手工存档槽（`.round-runtime/save-slots/<slot_id>/`）并返回新档槽元数据 |
| 8 | `POST` | `/api/story/saves/restore` | Client | `{save_epoch, slot_id, confirm:"restore_save", request_id?}` | 按 `experimental.lock → store._locked()` 锁序先自动留存当前档 `pre_restore` 快照（含 `phone_store.json`），再通过 2PC 回档至指定档槽、保留 `bridge_monitor`、清空 TTS 预热队列与一次性 `persona-correction.json` 及撤回栈、刷新 `save_epoch` 并广播 SSE `save_reset` |
| 9 | `POST` | `/api/story/undo` | Client | `{save_epoch, confirm:"undo_last_turn", request_id?}` | 按 `experimental.lock → store._locked()` 锁序通过 `plan_undo_reset()` 增量 2PC WAL 从 `.round-runtime/undo-stack/` 精确回滚至上一幕行动前（含预扣前体力、记忆、道具、`phone_store.json` 与演播进度，仅裁剪 `seq > last_segment_seq` 新幕，保留 `bridge_monitor` 并清空 TTS 预热队列；连拍 `cluster_pop` 具 `request_id` 幂等并同步清理 `wager-tickets.json`），同步清空过期 `shop-undo.json` 并轮换 `save_epoch`，返回 `restored_input` 供输入框回填；`GET /api/story/live` 的 `undo` 摘要覆盖全部 15 类零回合回执 `affected_zero_turn_ops` |
| 10 | `DELETE` | `/api/story/saves/<slot_id>` | Client | `?save_epoch=...` 或 JSON `{save_epoch}` | 校验空闲与 `save_epoch` 后原子删除指定档槽目录 |
| 11 | `GET` | `/api/story/snapshot` | 同源 | — | 旧完整回合页面快照 |
| 12 | `GET` | `/api/story/tasks` | 同源 | — | 返回最新任务状态（含 `awaiting_review` 与 `review` 载荷）、桥接在线/配置视图、协议标志与 `save_epoch`/`service_epoch` |
| 13 | `GET` | `/api/story/tasks/<key>` | 同源 | Path `<key>` | 查询单个任务公开状态（`404` 表示不存在，供前端 `pending` 幂等恢复核查） |
| 14 | `POST` | `/api/story/tasks` | Client | `{request_id, base_revision, action, entry_mode, selection, operation?, save_epoch?, model_key?}` | 提交行动；支持 9 类登记操作（含 `batch_item_actions` 与多份连用）及剧情内 `【商城定制】` 标签触发（存在 `awaiting_review` 在途任务时 `409` 拦截）；`cluster` 连拍模式下命中自由文本主动道具使用或 `【商城定制】` 时即时退出 `skip_stage2` 直进完整 Stage 2（链式打断同步判定），常规快拍自动运行限时 `4.5s` Stage 1.5 Voice Director 并持久保存 `voice_scripts`（中断时按 `cut_after_index` 裁剪防越界） |
| 15 | `POST` | `/api/story/tasks/<key>/cancel` | Client | `{}` | 取消任务（含 `awaiting_review`），清预览与 TTS 预热队列并调用 `sp.refund()` 全额退还预扣体力、丢弃撤回暂存 |
| 16 | `POST` | `/api/story/tasks/<key>/retry` | Client | `{model_key?}` | 沿用原 `request_id` 与输入重试失败/中断/冲突任务 |
| 17 | `POST` | `/api/story/tasks/<key>/review-decision` | Client | `{decision: "regenerate"\|"accept_with_correction"\|"accept"\|"cancel"}` | 对 `awaiting_review` 偏离任务执行玩家裁决：`regenerate` 全额退款重扣并带定向纠偏提示重排 `queued`；`accept_with_correction` 0 模型费原子落盘并写入一次性 `.round-runtime/story/persona-correction.json`；`accept` 仅落盘；`cancel` 全额退还预扣 |
| 18 | `GET` | `/api/story/shop` | 同源 | — | 合并静态 44 件双轨商品（`abyss 31 / concierge 13`，含 6 款高频消耗品 `daily_limit` 每日补货状态与 `SHOP-038`～`044`）与 `save_state.json["shop"]["dynamic_catalog"]` 动态货架，附带 4 轴 `unlock_req`、`unlocked_grade`（`T1～T4`）、魅力与买手商业折扣、`points`/`exp`/`current_day`、`concierge_services`/`concierge_state`、`abyss_temper`/`abyss_temper_costs`、`fusion_fees` 与 `can_transact` |
| 19 | `POST` | `/api/story/shop/redeem` | Client | `{request_id, base_revision, save_epoch, item_id, expected_price?}` | 确定性 0 体力兑换静态 `SHOP-*` 或动态 `DYN-*` 商品入囊（强制校验 4 轴 `unlock_req`、`max_per_save`、`daily_limit` 每日限购、非整数/过期 `expected_price`、魅力/买手商业折扣与 `pack_qty`，记录实付单价 `paid_price` 并在库存与回执中保留 `wardrobe` 元数据），在同一笔 WAL 中记录 `.round-runtime/shop-undo.json`，返回含存放位置的完整回执并广播 SSE `committed` |
| 19a | `POST` | `/api/story/shop/custom-draft` | Client | `{query, item_kind?, target_heroine?, target_slot?, source_item_id?, max_budget?, locked_constraints?, revise_draft_id?, revise_index?, include_scene_context?, preferred_shelf?, model_target?, save_epoch?}` | 0 回合 0 体力无锁 AI 商城定制推演（不限次数免费试炼，复用隔离旁路通道；支持按部位/衣橱原件改款/预算上限/锁定约束及单款定向改稿，新旧关联草案对未改动方案共享已购标记；`include_scene_context=False` 时剥离场景与记忆；按 `save_epoch` 隔离并附货架满额挤出预览，30 分钟 TTL） |
| 19b | `POST` | `/api/story/shop/custom-commit` | Client | `{request_id, base_revision, save_epoch, draft_id, draft_index, mode: "buy"\|"list", expected_price?, confirmed_eviction_ids?}` | 确定性 0 体力 2PC WAL 确认定制草案：校验 `expected_price`、改款原件未变及满 30 件货架时的 `confirmed_eviction_ids` 显式确认（不符即 `409`）；`buy` 扣费堆叠入囊、核销草案并同事务写入 `shop-undo.json`，`list` 仅上架动态货架；广播 SSE `committed` 与 `shop_updated` |
| 19c | `POST` | `/api/story/shop/proposal` | Client | `{request_id, base_revision, save_epoch, index, name, decision: "list"\|"dismiss", confirmed_eviction_ids?}` | 确定性 0 体力处理剧情内写入 `shop.pending_restock_proposals`（上限 12 条）的待上架提案：选择 `list` 时校验同名冲突与满架 `confirmed_eviction_ids` 后上架 `DYN-*`，选择 `dismiss` 放弃提案；广播 SSE `committed` |
| 19d | `POST` | `/api/story/shop/receipt` | Client | `{request_id, save_epoch, ...}` | 断网或响应丢失后的购物回执核查：在锁内校验 `save_epoch`、账本 `request_id` 与请求载荷哈希，确认该笔 `shop_*` 交易是否已提交并返回原回执（未找到返 `{status: "unknown"}`，载荷不一致返 `409`） |
| 19e | `POST` | `/api/story/shop/undo-purchase` | Client | `{request_id, base_revision, save_epoch, purchase_request_id?}` | 确定性 0 体力撤销最近一笔普通购买或工坊直购（不消耗剧情撤回次数）：严格校验 `save_epoch`、当前 `revision`/`sequence`、账本回执、金额、挤出清单及可选 `purchase_request_id`，原子恢复买前状态并清理 `shop-undo.json` |
| 20 | `DELETE` | `/api/story/shop/dynamic/<item_id>` | Client | `?save_epoch=...&base_revision=...&request_id=...` 或 JSON `{save_epoch?, base_revision?, request_id?}` | 确定性下架并移除 `save_state.json["shop"]["dynamic_catalog"]` 中指定 `DYN-*` 商品（查询参数与 JSON 双路径兼容，支持 `base_revision` 乐观锁、`request_id` 幂等重放与未落印连拍 `cluster_seal_required` 冲突守卫），广播 SSE `shop_updated` |
| 21 | `POST` | `/api/story/task/claim` | Client | `{request_id, base_revision, save_epoch}` | 确定性 0 体力按 FIFO 顺序领取 `tasks.pending_items` 队列队首待发奖励（经 `normalize_task_reward_fields()` 实体化清洗并按任务目标/档位附 `preferred_by`、品级与中/大任务 `aura:`）入囊 |
| 21a | `POST` | `/api/story/item/combine` | Client | `{request_id, base_revision, save_epoch, base_item_id, material_item_id, custom_name?, fusion_hint?, fusion_model_target?}` | 0 体力三阶段无锁 AI 融合：品级上限硬锁 `host_unlocked_shop_grade`，按目标品级扣除阶梯淬炼费（`T1:5/0`、`T2:15/10`、`T3:35/25`、`T4:70/50` 积分/经验），释放锁调用副/主模型推演新道具与合规效果，通过后 2PC WAL 落盘并记录 `paid_price`；任何失败直接报错且**绝不消耗材料与费用** |
| 21b | `POST` | `/api/story/item/rename` | Client | `{request_id, base_revision, save_epoch, item_id, new_name}` | 确定性 0 体力 2PC WAL 轻量重命名活跃仓库道具（1～20 字净名，便于整理旧档长名） |
| 21c | `POST` | `/api/story/item/discard` | Client | `{request_id, base_revision, save_epoch, item_id, quantity?, recycle?}` | 确定性 0 体力 2PC WAL 清理/丢弃或折价拆解活跃随身道具：`recycle=true` 时对 `paid_price > 1` 且非宿主法则的付费道具按 35% 返还积分并清除冲突 `shop_undo` 凭据；清理宿主上限器物时自动重算并夹紧体力 |
| 21d | `POST` | `/api/story/keepsake/manage` | Client | `{request_id, base_revision, save_epoch, keepsake_id, action}` | 确定性 0 体力 2PC WAL 管理私密珍藏（`discard` 毁迹丢弃 / `seal` 密盒封存 / `unseal` 取出），自动重算宿主癖好并联动编译过滤 |
| 21e | `POST` | `/api/story/wardrobe/equip` | Client | `{request_id, base_revision, save_epoch, heroine, item_id, confirm_replace_pinned?}` | 确定性 0 体力 2PC WAL 直接换穿合资格私人衣橱衣饰：经 `evaluate_wardrobe_direct_equip_context()` 统一校验场景与穿戴事实（日常低尺度 `boldness <= 1`，或同件已有穿戴记录 + 仍有效的明确再穿约定 + 已确认私密场景；高尺度首次穿戴须在剧情内成立，被动 `Lv.4`、`pending_wear`、`pinned` 均不绕过首次同意），顶替已固定项需 `confirm_replace_pinned: true` |
| 21f | `POST` | `/api/story/wardrobe/unequip` | Client | `{request_id, base_revision, save_epoch, heroine, slot}` | 确定性 0 体力 2PC WAL 将指定槽位衣饰收回该女主衣橱（同步清空连体多槽占用） |
| 21g | `POST` | `/api/story/wardrobe/to-keepsake` | Client | `{request_id, base_revision, save_epoch, heroine, item_id}` | 确定性 0 体力 2PC WAL 将已穿戴过或刚褪下的贴身衣饰一键转存至 `intimate.keepsakes` 私密珍藏盒（`taken_intimate`，按湿润度标 `fresh_warm`/`stained_damp`） |
| 21h | `POST` | `/api/story/wardrobe/cycle-daily` | Client | `{request_id, base_revision, save_epoch, heroine}` | 确定性 0 体力 2PC WAL 在 `txt文件/女主常服衣橱池.json` 中为指定女主切换下一套今日外出/居家常服（重置 `announced_key`） |
| 21i | `POST` | `/api/story/wardrobe/pin` | Client | `{request_id, base_revision, save_epoch, heroine, item_id}` | 确定性 0 体力 2PC WAL 切换指定已拥有定制衣饰的 `pinned` 固定标记（跨日轮换与主动挑穿不自动卸下） |
| 21j | `POST` | `/api/story/wardrobe/pending-wear` | Client | `{request_id, base_revision, save_epoch, heroine, item_id, context?, note?}` | 确定性 0 体力 2PC WAL 登记或清空指定女主的单个「留到下次更衣」候选（`item_id=""` 清空；仅作下次更衣机会的候选提示，不替代实际穿戴同意） |
| 22 | `POST` | `/api/story/passive/upgrade` | Client | `request_id, base_revision, save_epoch, target` | 对指定人物逐级扣经验，升级本身不奖励魅力。 |
| 23 | `POST` | `/api/story/skill/unlock` | Client | `request_id, base_revision, save_epoch, skill_id` | 解锁宿主全局专长。 |
| 23a | `POST` | `/api/story/skill/specialize` | Client | `request_id, base_revision, save_epoch, mode, spec_id` | `try` 试用、`buy` 购买、`equip` 装备；按原请求号重试时复用收据，返回体含最新 `snapshot`。 |
| 23b | `POST` | `/api/story/item-budget/upgrade` | Client | `{request_id, base_revision, save_epoch}` | 确定性 0 体力 0 回合 2PC WAL 道具恢复额度积分阶梯扩容（`mechanics.item_budget_level` `0→20`）：核对 `系统宿主.积分` 后扣费（首升 `+30` 免费，Lv.2 起 `40` 分起步每次 `+20` 额度、累计 `5,310` 分封顶 `500`，附 Lv.3/6/10 耐力续航红利），不动时钟与已用额度 `item_recovered`，广播 SSE `committed` |
| 23c | `POST` | `/api/story/exp/temper` | Client | `{request_id, base_revision, save_epoch, mode, target?, zone?}` | 确定性 0 体力 2PC WAL 深渊淬炼（EXP 销路）：`focus_wager`（`35 EXP` 武装免费 `+12%` 天平筹码）、`zone_imprint`（`45 EXP` Lv.2+ 敏区 3 回合余颤，同部位 `turns>=3` 拦截防重复扣费）、`refresh_spec`（`30 EXP` 每日 1 次重燃本场横向专精），广播 SSE `committed` |
| 23d | `POST` | `/api/story/concierge/service` | Client | `{request_id, base_revision, save_epoch, service_id, target?, item_id?, expected_price?}` | 确定性 0 体力 2PC WAL 黑卡私享调度（积分销路，享商嗅+魅力折上折、每项每日限 1 次）：`clear_room`（清场 3 回合）、`trace_cleanup`（同场可见痕善后整装）、`secret_parcel`（暗递衣橱衣饰进 Zone 2），广播 SSE `committed` |
| 24 | `POST` | `/api/story/intel/acquire` | Client | `request_id, base_revision, save_epoch, intel_id` | 核验当面确认的材料、目录条件及持有和消耗状态。 |
| 25 | `POST` | `/api/story/intel/leverage` | Client | `request_id, base_revision, save_epoch, action, intel_id` | `arm` 绑定可用情报，`disarm` 解除绑定。 |
| 25a | `POST` | `/api/story/intel/pr-suppress` | Client | `{request_id, base_revision, save_epoch}` | 确定性 0 体力「资本公关 · 压制风声」（`商业嗅觉 >= 60`，`biz_mastery` 降为 `45`，每日 1 次）：压降未目击全员警惕 `-10 / -18 / -28`（目击锁死目标严守底线 `50` 且 `pr_suppress_breaks_lock = False` 不破锁），广播 SSE `committed` |
| 25b | `POST` | `/api/story/intel/leverage-refill` | Client | `{request_id, base_revision, save_epoch}` | 确定性 0 体力「再生商战暗牌」（一次性情报耗尽且无持有/无护盾，`商业嗅觉 >= 60`/`45`，每日 1 次）：直接重开 `3` 次（`biz_mastery` `4` 次）商业杠杆护盾，广播 SSE `committed` |
| 26 | `GET` | `/api/story/bridge-info` | 同源 | — | 读取或懒生成 `.round-runtime/story/bridge-key.json` 返回 `{token}`（Worker 侧缓存复用） |
| 27 | `GET` | `/api/story/diagnostics` | 同源 | `?request_id=<id>&limit=<1..20>` | 读取 `日志/story_diagnostics.jsonl` 返回近期异常记录与可直接粘贴的 Markdown 诊断文本 `copy_text`（同步持久化至自动滚动的 `日志/story_diagnostics.log`） |
| 28 | `POST` | `/api/story/bridge/control` | Client | `{action, ...}` | 下发 Worker/桥接控制指令并 `wake_worker=True`（含无参 `refresh_quota` 触发 Antigravity Worker 手动刷新官方额度） |
| 28a | `GET` | `/api/story/agy-config` | 同源 | — | 读取 `agy_worker_config.json` 脱敏视图（含 `primary` / `session` / `settlement` / `fusion` / `voice_director`［含通道就绪态与默认 `mode: "off"`］及实时 `.agent/rules/*.md` 列表，绝不回传明文 `api_key`） |
| 28b | `POST` | `/api/story/agy-config` | Client | `{primary?, session?, settlement?, fusion?, voice_director?}` | 校验并原子保存 `agy_worker_config.json`（含 `fusion.target` 与 `voice_director` 开关/通道参数），唤醒运行中的 `agy_story_worker.py` 实时热重载 |
| 28c | `POST` | `/api/story/agy-config/test-settlement` | Client | `{protocol?, base_url?, model_id?, api_key?}` | 使用已保存或表单临时参数执行副模型 JSON 连通自检，返回 `{ok, latency_ms, model_id, error?}` |
| 28d | `POST` | `/api/story/voice-director/retake` | Client | `{segment_id?, request_id?, save_epoch?, message_index, tier?, tts_model?, intimate_level?}` | 对预览、未落印连拍（`pending-cluster.json`）或已提交历史中的单句女主对白按需调用 Stage 1.5 语音导演精修（完整透传全部 12 轨含第 10 轨 `privacy`/`just_expired_buffs`/`abyss_temper`），经原文零篡改与 UTF-8 字节硬锁校验后锁内二次核验 `save_epoch` 与连拍存活（已切档/已落印返 `409`），原子回写 `.round-runtime/interaction/*.json`、`存档/近期演播.json`、`pending-cluster.json`（连拍落印经 `build_batch_stage2_bundle` 裁剪越界索引与 `save_stage1_checkpoint` 完整续传）或 `_stream_preview` 并返回 `{ok, tier, voice_script, polished, duration_ms, stats}` |
| 29 | `POST` | `/api/story/worker/control` | Bridge | `{runtime, ack_id?, ack_error?}` | Worker 上报运行态与确认指令结果（含可选 `runtime.quota`，经 `_sanitize_quota()` 严格白名单清洗、范围钳制后落盘并通过 `_bridge_view()` / SSE `bridge_state` 透传给前端） |
| 30 | `GET` | `/api/story/worker/wait` | Bridge | `?since=<int>&timeout=<float>` | Long-Polling 等待剧情任务、控制指令或旁路 AI 任务（返回 `has_task` / `has_control` / `has_aux`），同步刷新内存保活时间 |
| 31 | `POST` | `/api/story/worker/claim` | Bridge | `{model?}` | 领取队首 `queued` 剧情任务，签发 120s `lease` 并附带仅哈希 Zone 0 偏好的 `prefs_epoch` |
| 32 | `POST` | `/api/story/worker/shop-inquiry/claim` | Bridge | `{}` | 兼容历史桥接插件的静默空返回路由（恒返 `{"inquiry": null}`） |
| 32a | `POST` | `/api/story/worker/aux/claim` | Bridge | `{}` | Antigravity Worker 领取队首待执行的轻量旁路 AI 任务（`item_fusion` / `shop_custom` / `shop_wardrobe`，按 `kind` 隔离运行锁），返回 `{aux_task}` 或 `{aux_task: null}` |
| 32b | `POST` | `/api/story/worker/aux/<aux_id>/result` | Bridge | `{text?, model_id?, protocol?, target?, duration_ms?, error?}` | Antigravity Worker 回传旁路 AI 任务结果或错误信息，即时唤醒等待中的前端同步接口 |
| 33 | `POST` | `/api/story/worker/<key>/material` | Bridge | `{lease, chat_id, participant_id, synced_zone1_flags?, injected_refs?, injected_guides?, injected_memory_fps?, prev_state_hashes?, ...}` | 颁发 v1 / v2 冻结资料（含 `protagonist_style` 与动态 `max_player_dialogue`: `10/5/0`）、`settlement_spec` 与待提交 `session_meta`（含 `char_stage`/`unlocked_secrets`） |
| 34 | `POST` | `/api/story/worker/<key>/stream` | Bridge | `{lease, stage, messages?, revision?, stage1_checkpoint?, voice_director_pending?}` | 上报瞬时流式预览节点（含合法 `[T:]` 心声与可选 `voice_script`/`voice_scripts`/`voice_director_polished` 热补丁）、广播 SSE `story_stream` 并触发分档语音预热 |
| 35 | `POST` | `/api/story/worker/<key>/heartbeat` | Bridge | `{lease}` | 续期 `lease_until = now + 120` |
| 36 | `POST` | `/api/story/worker/<key>/preflight` | Bridge | `{lease, text, conversation_audit}` | v1 / 旧回合提交前读审计预检 |
| 37 | `POST` | `/api/story/worker/<key>/result` | Bridge | `{lease, text?, error?, conversation_audit?, timing?, allow_settlement_retry?}` | 提交最终结果或报错；经机械预清洗、审计、硬校验与两级偏离检测后按 `drift_review_mode` 分流（正常落盘 / `awaiting_review` / `auto_regen` / `soft_only`），失败与重试均自动写入异常诊断日志 |
| 38 | `POST` | `/api/story/preferences` | Client | `{protagonist_style?, director_pacing?, beat_density?, settlement_cadence?, cluster_idle_seal?, scale_wager_enabled?, anchor_history_mode?, drift_review_mode?, voice_playback_enabled?, custom_rules_enabled?, custom_rules_position?, custom_rules_text?, settlement_custom_rules_enabled?, settlement_custom_rules_position?, settlement_custom_rules_text?}` | 保存并广播玩家演播偏好至 `.round-runtime/story/prefs.json`（新增剧场快拍/场次收束/挂机落印/前置天平检定偏好，不触发 Zone 0 静态前缀失效） |
| 39 | `POST` | `/api/story/cluster/seal` | Client | `{save_epoch, reason?, request_id?}` | 将 `.round-runtime/story/pending-cluster.json` 中 1–6 拍未落印短交锋一次性打包为 Stage-2-Only 任务批量精算落盘，并经 `RoundStore` 2PC WAL 原子多退少补体力；落印禁止再掷幽灵 `director_roll`，改为汇总核销簇内真实 `director_rolls`（按 `beat_steps` 推进冷却与 `scene_turns`）及已播 `delivered_echo_ids`（缓冲拍间同步去重不复播） |
| 40 | `POST` | `/api/story/interrupt` | Client | `{request_id, save_epoch, base_revision?, target_kind: "preview"\|"cluster_beat"\|"committed", target_id, cut_after_index, action, operation?}` | 全程无缝句中打断：流式期秒停并截断、未落印缓冲期 O(1) 直裁、已落盘未读完期自动回滚原幕并仅就前 $k$ 句重结后自动链式衔接打断行动，未读后文零污染 |
| 41 | `POST` | `/api/story/micro-beat` | Client | `{save_epoch, text}` | System 1 0 体力快探（每幕间上限 3 拍、强制免思考走高速副模型 HTTP API，严守只读与暗线守卫；命中越界/转场/道具升级意图自动返 `escalate: true` 转交主模型） |
| 42 | `GET` | `/api/story/phone` | 同源 | — | 返回三合一拟真随身手机只读视图：微信/来电会话流（优先消费 Stage 2 结构化 `phone_events` 并兼容 `settlement` 回退与严苛防误抓兜底，按已揭晓进度剥离潜台词并同步未封存连拍，另在 `playback_progress(compact=True)` 同步推 `phone_badge`）、暗镜监控（统一 `resolve_device_remote_cast()` SSOT、0 体力 `offline_alert`、`spycam_evidence`/`spycam_clues` 留证与 100% 没收 `seized_notices`，排除熏香与已失效装置）、行程备忘（轻量化 4 选 1 消雾与雾态脱敏 `schedule_radar`、`pending_arrivals` 与 `opportunity_windows`） |
| 43 | `POST` | `/api/story/phone/message` | Client | `{save_epoch, contact, text}` | 向场外女主主动发微信由独立锁 AGY/外部快模型回信（60s TTL `pending_send_locks` 并发严格 `<= 2` 条/幕间，4 阶动态语气锚/近期剧情/徐承邺同地警告与动态摊牌放行；支持可选 `intent: promise|meetup` 经 Lock 2 并发与全套门禁重检后原子提交 `memory_store`/`arrivals.pending`；`phone_bridge` 双层隔离进下幕 Zone 2 且覆盖双协议） |
| 44 | `POST` | `/api/story/phone/disposition` | Client | `{save_epoch, contact, disposition: "mark_read"\|"ignore_read"\|"mute_flip"\|"dismiss_seized"}` | 对未读消息执行标为已读/已读不回、仅对未接来电执行静音反扣（桥接 Zone 2 并记 `pending_mute_flip_adr` 随 WAL 消费且跨 epoch 自动清理），或清除暗镜没收警报 `dismiss_seized` |
| 45 | `POST` | `/api/story/wager/preview` | Client | `{save_epoch, action, selection?, operation?, daily_tactic?, selected_stakes?}` | 评估行动是否命中 4 类高张力冲突并返回确定性四档概率、天平倾角与扣除集群暂记后的真实合法可押注筹码列表 |
| 46 | `POST` | `/api/story/wager/roll` | Client | `{save_epoch, base_revision, action, selection, operation?, daily_tactic?, selected_stakes?}` | 服务端落锤签发单次消费、防篡改防重摇票据（绑定 `save_epoch + base_revision + action_sig`），产出四档 Fail-Forward 裁决供 `POST /api/story/tasks` 核销并注入 Zone 2 |

#### 行动收据和读取视图
版本校验失败时，服务返回 HTTP 409，正文包含 `code=incompatible_save` 和 `action=new_game`。客户端显示档案室入口，等待玩家选择。自动重试同一请求无法消除版本冲突。

固定选项按选中档报价，自定义输入预扣当时的最高档并按最终档退差。结算中用 `reserved`、`refunded`、`net_cost` 核对预扣、返还和实付。`cost_detail` 仅在有完整报价的行动中提供，记录档位、日常基价、续拍适用价、续航后报价和保护抵扣。缺少明细时保留原回执金额，不按当前装备倒算。

`growth` 提供成就与专精选项。人物 `relation_options` 按本幕现场生成，`recalled` 仅在有来源、未撤回且仍有适用提议时提供。换场后需重新读取视图。客户端选择提议只修改草稿，提交时服务端再次检查条件。

### 3.3 隔离实验场景与只读旧档导入路由（`scene_chat.py`，15 个路由）

| 方法 | 路径 | 处理器 | 职责说明 |
|---|---|---|---|
| `GET` | `/scene-live` | `scene_live_page` | 托管 `scene_chat_dev/src/scene_live/index.html`（同席交流候选页） |
| `GET` | `/scene-live/assets/<name>` | `scene_live_asset` | 仅放行 `live.css` / `live.js` |
| `GET` | `/scene-chat` | `scene_page` | 托管根目录 `scene_chat.html`（极简实验页） |
| `GET` | `/api/story/scene/connection` | `scene_connection` | 协议握手：`scene_protocol: 3`, `world_state_protocol: 1`, `world_mode: "isolated_read_only"` |
| `GET` | `/api/story/scene/world` | `scene_world` | `?id=` 查询隔离旧档快照及其相对当前正式存档的新鲜度（`source_current`） |
| `POST` | `/api/story/scene/world/import` | `scene_world_import` | 在实验空闲时调用 `LegacyWorld.import_latest()` 只读导入最新正式存档 |
| `GET` | `/api/story/scene/list` | `scene_list` | 列出 `.scene-chat/state.sqlite3` 中所有实验场景 |
| `GET` | `/api/story/scene` | `scene_snapshot` | `?id=` 获取指定（或最新）实验场景与最新任务 |
| `POST` | `/api/story/scene` | `scene_create` | 创建实验场景（1–2 位角色；绑定 `world_id` 时强制同地校验） |
| `POST` | `/api/story/scene/messages` | `scene_submit` | 提交实验发言（`request_id` 须以 `scene-` 开头；上限 24 轮 / 160 KB 包） |
| `GET` | `/api/story/scene/request/<key>` | `scene_request` | 按请求 ID 查单条实验任务 |
| `POST` | `/api/story/scene/retry/<key>` | `scene_retry` | 校验源指纹与存档基线未变后重试失败/中断的实验任务 |
| `GET` | `/api/story/scene/audit/<key>` | `scene_audit` | 查看已接受实验任务的完整文件工具覆盖审计 |
| `POST` | `/api/story/scene/worker/claim` | `scene_claim` | Worker 领取实验任务（租约 **660s**） |
| `POST` | `/api/story/scene/worker/<key>/<action>` | `scene_worker` | `heartbeat`(+660s) / `preflight` / `result`（核验包全行覆盖并提交到 `.scene-chat/state.sqlite3`） |

---

## 4. 已退役路由与实验隔离层归档说明（2026-12-15 清理）

> 自 2026-12-15 全仓技术债清理起，以下旧协议与无 Worker 消费的隔离实验路由及模块已正式下线并移除：
> - **已下线旧协议端点**：`GET /api/story/snapshot`、`POST /api/story/worker/shop-inquiry/claim`、`POST /api/story/worker/<key>/preflight`、旧 `story_bridge` / `story_semantics_v1` / `program_inline_v1` 管线与 `story_reading.py`（行级回执辅助 `_verified_lines` 内联保留于 `interaction_runtime.py`）。
> - **已下线实验栈**：`scene_chat.py`、`scene_world.py`、`scene_chat.html`、`scene_chat_dev/src/scene_live/*`、`legacy_visibility.json` 及全部 `/scene-chat`、`/scene-live`、`/api/story/scene*` 路由；原被生产热路径复用的 `extract_references()` 已抽离至 `interaction_runtime.py`。
> - **AGY Worker 显式识别**：`agy_story_worker.py` 在 `/api/story/worker/control` 心跳中显式上报 `worker_kind: "agy"`，`story_service._bridge_view()` 透传该字段，不再依赖冻结的 Operit 2 `manifest.json`。

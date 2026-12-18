# 故事桥接

当前源码维护入口为本目录的 `main.js`、`ui/settings.ui.js`、`ui/theater.ui.js`、`tools.js` 和 `manifest.json`；插件 ID 为 `local.story.operit_bridge`，当前版本 **2.3.7**，API 2.0.0。根目录运行 `python3 scene_chat_dev/build.py` 构建到 `scene_chat_dev/artifacts/`，再在 Operit 同 ID 导入才会更新已安装插件（每次改动源码必须递增版本号再打包）。

**v2.3.7 Schema v3 结算兼容加固与思考超时降级重试**：`normalizeSettlementJson()` 兼容无开头标签的孤立 `</think>`/`</thinking>` 推理后缀、移除旧版 `resolution.conditions` 本地硬拦截与易碎的 `jsonMemberSpan` 字符串偏移替换（改为安全对象级空串归零，适配 Schema v3 嵌套字段）；Stage 2 重试新增 `previous_settlement_errors` 错因历史并在超时/思考耗尽时自动降级关闭思考重试。

**v2.3.6 后台结算 `user_tail` 消息末尾规则透传**：Stage 2 组装 `user` 消息时自动识别并追加 `material.settlement_spec.user_tail`，与后端 `agy_story_worker.py` 100% 对齐主/副模型三档自定义规则注入位置（`系统置顶` / `系统置底` / `消息末尾`）。

**v2.3.5 流式混写动作拆轨与动态主角戏份同步**：`normalizeStreamNodeJs()` 新增与后端 Python 对称的 `splitMixedProtagonistActionJs()`，在流式预览阶段即按句界自动拆分非主角 `[A:名]` 中混写的主角「你」动作（不误拆宾语「你」）；同步纳入动态 `material.max_player_dialogue` 主角三档对白上限读取。

**v2.3.4 撤回无污染切窗与旧窗自动清理**：新增 `autoDeleteOldChats`（默认开启），切窗、撤回、回档或新建干净会话时自动通过 `Tools.Chat.deleteChat` 删除被替换的废弃桥接窗口，彻底杜绝侧边栏无限堆积；新增一键「清理历史旧窗」（`/storybridge cleanup` / `cleanup_old_chats`），精准匹配桥接专属标题与扩展标记，安全批量清扫积压的历史闲置剧情窗口，绝不误伤当前活动会话与用户个人聊天。

**v2.3.3 全量体检收口加固**：修复提交回执 `actualSeq` 读取 `res.task.receipt.state_version` 恢复同窗 Zone 2 省流；Stage 1 JS 清洗与后端 Python 完全对齐（旁白/动作/主角剥离全量声学与 Drama 3 XML 标签、支持换行标签头与全角括号/围栏清洗）；内嵌剧场 `reload()` 自动重读最新地址；`tools.js` 清理废弃参数声明。

**v2.3.2 Drama 3 声演导演词同步**：`STREAM_LEADING_ASCII_FISH_RE` 与 `STREAM_LEADING_VOICE_TAGS_RE` 标签长度上限由 `80` 放宽至 `180`（并兼容英文撇号/分号），与本地引擎精炼英文/双语导演词及句中转折规范 100% 对齐。

**v2.3.1 人设稳态与暗线隔离联动适配**：`buildTailHook()` 清洗对白中未说出口的 `｜潜台词` 防止跨窗钩子泄漏；`applyCommittedSessionMeta()` 完整透传 `zone1_flags` 中的 `char_stage` 与 `unlocked_secrets` 会话冻结桶；服务端进入 `awaiting_review` 沉浸裁决态时静默执行 `markLiveDirty` 确保「重演本幕」走 100% 干净新会话。

**v2.3.0 全链路降本增效与零漂移前缀锁定**：演播专用会话默认净化 Operit 宿主样板（`<workspace_rule_file>`、`AGENTS.md`、文件同步/附件说明，可在高级设置开关，零干扰普通聊天与只读工具）；Zone 1 彻底剥离场外提及与中段动态标志切换，实现同场景 100% 字节级 KV 前缀锁定；Zone 2 真差分与指纹去重、按 `prefs_epoch` 精确触发重卷、以及 `monitor()` Token 缓存与 6s/30s 空闲自适应退避。

**v2.2.0 零角色卡原生自托管架构**：彻底移除对 `com.operit.character_cards` 的外部依赖，改用 Operit 2 原生 `model:chat` 纯会话配合 `Tools.Chat.writeExtension / readExtension`、`registerSystemPromptComposeHook`、`registerToolPromptComposeHook`、`registerToolLifecycleHook`、`registerPromptFinalizeHook` 与 `registerPromptEstimateFinalizeHook` 实现前缀冻结注入、5 个只读文件工具白名单拦截以及外部世界书隔离，永久免疫角色卡插件改版或下架。

**Operit 2 内嵌 WebView 剧场**：新增 `ui/theater.ui.js`（`ComposeDslWebView`），自动挂载于 Operit 主侧边栏「插件」区与「工具箱」中的「深渊天平剧场」，可直接在 Operit 2 App 内部全屏打开本地网页剧场（默认 `http://127.0.0.1:5000`），避免安卓端切屏被杀后台；同时完整保留外部浏览器访问。

正式首页使用 `live_interaction` 路由与唯一 `RoundStore` 事务；`scene_chat` 是保留的独立实验入口。插件内置 Operit 2 原生 Compose DSL 设置界面（`ui/settings.ui.js`）与网页端「连接与桥接」面板双端实时联动：主模型跟随 Operit `CHAT` 功能槽并支持双端一键改绑，副模型可独立选择 `SUMMARY` / `TRANSLATION` / `TITLE_GENERATION` 等任意槽位并配置思考模式（`auto` 智能自适应 / `off` 常关 / `on` 常开），同时支持双阶段流式/单阶段精简切换、会话策略、防漂移切窗轮数（2～30 轮）及 `/storybridge` 命令。主/副模型的无字数上限自定义系统级 Rule 可在剧场「设置 → 阅读与体验」中独立配置。

CommonJS JavaScript 是当前可维护源码；`scene_chat_dev/types/` 保留宿主 API 类型。运行与维护的详细交接见 `../src/新窗口交接.md`。

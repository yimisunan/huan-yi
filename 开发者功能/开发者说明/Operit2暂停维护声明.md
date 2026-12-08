# Operit 2 桥接暂停维护声明（聚焦 Antigravity Worker 单轨路线）

> **生效日期**：2026-12-08
> **当前状态**：计划停止支持 · 暂停新功能同步与日常维护（保留历史源码归档，暂不删除）
> **非数据源硬声明**：本文件仅供人类开发者与维护代理阅读，**严禁作为 AI 剧情运行时提示词、世界书或上下文注入**。

---

## 一、路线调整背景

随着 `agy_story_worker.py`（Antigravity CLI + 独立副模型 API / 本机 `agy` 双通道直连）在 Termux 侧稳定落地并完整接管主模型前景流式演播、副模型后台结算与无感旁路模型推演，项目已不再依赖 Operit 2 作为唯一桥接宿主。

为减轻前后端与插件两侧双源适配的代码负担、避免每次新特性都被迫同步修改 QuickJS 插件并重复打包 `.toolpkg`，项目自 **2026-12-08** 起正式进入 **Antigravity Worker 单轨演进阶段**，暂停对 Operit 2 桥接通道的功能维护。

---

## 二、维护边界与后续开发约定

1. **新功能默认仅适配 Antigravity Worker**：
   - 后续新增的 AI 能力、旁路任务与模型配置项（自本次「道具融合接入副/主模型无感推演」起，包括 `/api/story/worker/aux/*` 与 `agy_worker_config.json -> fusion`），**只对接 `agy_story_worker.py` 与本地独立模型 API**，不再向 `scene_chat_dev/local.story.operit_bridge/` 反向移植，也不再为此递增插件版本号或重打包 `.toolpkg`。
2. **禁止两头维护与无指令改动**：
   - 除非宿主后续明确指令「恢复 Operit 2 桥接支持」或定向修复某个 Operit 2 缺陷，开发与维护代理在日常迭代中**不得主动修改 `scene_chat_dev/local.story.operit_bridge/` 下的插件源码**，也不应为照顾旧版 Operit 2 插件而限制新架构设计。
3. **历史源码与既有接口保留原则**：
   - `scene_chat_dev/local.story.operit_bridge/`（冻结基线 **v2.3.5**）、`scene_chat_dev/artifacts/故事桥接-continuous-2.3.5.toolpkg` 及 [`06_Operit2桥接插件架构.md`](06_Operit2桥接插件架构.md) 现阶段继续作为历史归档保留，不仓促删除；后端既有通用 `/api/story/worker/*` 主干协议仍兼容既有心跳/领取格式，但不再为 Operit 2 扩展专属契约。
4. **文档与变更追踪**：
   - 后续工程说明、运行配置与排障手册优先以 `agy_story_worker.py` + `agy_worker_config.example.json` + 本地剧场前端（`main_template.html` / `story_client.js`）为现行权威路径。

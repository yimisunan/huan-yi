# 深渊天平引擎 · 互动叙事项目

Android（Termux / Pydroid 3）+ Antigravity Worker 本地互动叙事项目。正式首页采用 Editorial Dark 极简出版物暗黑剧场，支持双阶段流式微幕演播（`dual_stream_v2`）、逐句点按、Fish Audio Drama 3 / S2.1 与 Edge TTS 语音朗读及预取、段末 A/B/C 抉择与自由编辑、双态三档体力/耐力结算、游戏时钟、8 槽衣橱与自定义商城工坊、12 幕随机序幕以及 Schema v3（P3）三轨结构化记忆。

- **玩家上手**：请直接阅读根目录 [游玩指南.md](游玩指南.md)（依赖安装、`语音运行.py` + `agy_story_worker.py` 启动、副模型 API 与语音配置、操作与排障）。
- **开发与维护**：先读 [开发者说明](开发者功能/开发者说明/README.md)、[AGENTS.md](AGENTS.md)、[DESIGN.md](DESIGN.md)、[新窗口交接](scene_chat_dev/src/新窗口交接.md) 与 [维护环境说明](scene_chat_dev/src/维护环境.md)。运行测试：`bash scene_chat_dev/run_tests.sh --fast`。

## 运行

1. **启动本地后端服务**：在项目目录安装 `flask`、`requests`（及所用语音后端依赖），在 Termux 或 Pydroid 3 运行 `python 语音运行.py`，浏览器打开 `http://127.0.0.1:5000`。
2. **启动 Antigravity 故事 Worker（主力单轨）**：参照 [agy_worker_config.example.json](agy_worker_config.example.json) 创建本地 `agy_worker_config.json`（已被 `.gitignore` 保护），运行 `python agy_story_worker.py`，并在首页「连接与桥接」面板查看主模型额度、配置后台副模型结算与旁路融合/衣橱 API。
3. **语音密钥**：Fish 语音密钥可通过首页「系统设定」或 `/admin` 写入受保护本地缓存 `.cache/fish_api_key.json`（或经环境变量 `FISH_API_KEY` 提供），切勿提交密钥。

> **历史桥接附注**：Operit 2 桥接插件（`scene_chat_dev/local.story.operit_bridge/`，冻结基线 v2.3.5，归档包 [故事桥接 2.3.5](scene_chat_dev/artifacts/故事桥接-continuous-2.3.5.toolpkg)）已自 2026-12-08 起暂停维护（详见 [Operit2暂停维护声明.md](开发者功能/开发者说明/Operit2暂停维护声明.md)），日常游玩与新特性均以 `agy_story_worker.py` 单轨为准。

## 下载和更新

- **手机端一键同步（推荐，无需 Git）**：先停止 `语音运行.py` 与 `agy_story_worker.py`，运行根目录 [一键同步GitHub.py](一键同步GitHub.py)。脚本按 Git Blob SHA-1 增量对比 `main` 并完成新增/更新/删除，**硬保护**根目录 `.git/` 以及 `data.json`、`存档/`、`voice_config.json`、`.round-runtime/`、`语音仓库/`、`agy_worker_config.json`，且变更前自动备份至 `.sync-backup/`（支持 `--dry-run` 预览、`--rollback` 一键撤销及 `--zip` 离线包同步）。
- **Git / 手动 ZIP**：首次手动下载请解压到新目录（**把 ZIP 覆盖解压到旧目录不会删除旧文件**）。已有 Git 工作副本停服务后 `git pull origin main`；有本地改动时先妥善处理，勿强制重置或清空运行目录。

继续原存档时须成套保留 `data.json`、`存档/`、`voice_config.json`、`.round-runtime/` 和 `语音仓库/`，并恢复本地密钥与 `agy_worker_config.json`。维护代理不得提交这些本地运行态变化。

## 收录范围与手机图库防扫描

仓库保留当前源码、权威规则与人物设定、现用立绘、初始 Schema v3 `存档/` 模板与音色配置、冻结归档的 Operit 2 桥接基线（v2.3.5）、全量维护测试及工程文档。仓库内 `data.json` 为空档初始快照，首次游玩请点首页「档案中心 → 新游戏」生成序幕。

`scene_chat_dev/.nomedia` 与 `txt文件/image/.nomedia` 已随仓库提供，防止 Android 媒体库误扫 `types/*.d.ts`（会被识别为 `.ts` 视频）与角色立绘污染手机相册。

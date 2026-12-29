# AGENTS.md — 深渊天平引擎

本文件记录项目结构、数据边界与验证入口。目标明确且可逆的修改直接实施，保留用户已有改动，按实际影响验证；仅在需要用户决定或出现尚未授权的实质风险时确认（跨多工作区或手动启用时可按 `into` 执行）。

## 1. 模块与权威来源

项目运行于 Android 的 Termux 或 Pydroid 3，使用 Flask 本地服务、独立故事 Worker 和移动端优先的浏览器剧场。以当前绑定的项目根为准，命令从根目录运行，避免引入难以在手机上安装的重型原生依赖。

| 需要处理的行为 | 主要入口 |
|---|---|
| 启动、故事接口与任务分发 | `语音运行.py` 提供本地 HTTP 和语音服务，`story_service.py` 编排故事接口和任务，`agy_story_worker.py` 执行模型任务。配置示例见 `agy_worker_config.example.json`。 |
| 资料交付、演播与角色知情 | `story_compiler.py` 按需装配规则和记忆，`interaction_runtime.py` 处理互动、视图及交付，`relationship_query.py` 查询称谓与关系。 |
| 行动、结算与衍生玩法 | `story_progression.py` 处理报价、推进、交易和成长，`injection_core.py` 判定行动事实与数值变化，`scale_wager.py` 处理天平押注，`micro_interaction.py` 处理快探与随身手机，`scene_cluster.py` 处理场次连拍暂存与封箱。 |
| 事务、存档与恢复 | `round_runtime.py` 的 `RoundStore` 管理提交与回滚，`save_store.py` 管理状态、三轨记忆、近期演播及单向文本视图。 |
| 剧场与语音 | `main_template.html`、`story_client.js`、`story_client.css` 负责页面、交互和布局。`voice_director.py`、`voice_client.js`、`voice_manager.html` 负责声演编排、播放与音色管理。 |
| 规则与配置 | `txt文件/` 下的规则、注册表、配置及 `txt文件/知识库/` 是对应内容的权威来源。仅维护一处规则正文，不复制静态函数签名。 |

按需参阅 `DESIGN.md`、`开发者功能/开发者说明/README.md`、`scene_chat_dev/src/新窗口交接.md`。这些文档不作为剧情输入。`scene_chat_dev/local.story.operit_bridge/` 暂停维护，除非用户点名，不改动冻结桥接代码。

## 2. 修改与数据边界

- **按行为评估风险。** 用户明确要求的修复或功能可直接修改必要的核心引擎、服务、前端及其调用方。文件名和跨文件数量不触发额外审批。未获授权的存档不兼容、破坏性接口变更、数据丢失或重大架构选择，说明影响后再确认。同一任务已批准的范围不反复确认。
- **区分持久化格式与任务协议。** `存档/save_state.json`、`存档/memory_store.json`、`存档/近期演播.json` 分别保存机器状态、结构化记忆与有限的演播记录。版本和保留窗口以 `save_store.py` 的 `SAVE_SCHEMA_VERSION`、`MEMORY_SCHEMA_VERSION`、`MAX_RECENT_SEGMENTS` 为准，不能由任务协议版本推断。`存档/*.txt` 仅由程序单向渲染。
- **保护现场。** 不手写、不清理、不提交现用 `存档/`、`data.json`、`.round-runtime/`、`voice_config.json`、`语音仓库/`。部分视图可重新生成，不能假定历史演播、在途事务、撤销快照或私人配置能从存档完整恢复。重开、回档、撤销和故障测试使用项目外的隔离新档。
- **保护私人配置和凭据。** 不主动读取、展示、复制或提交 `.cache/fish_api_key.json`、`agy_worker_config.json`、`.github_sync_token`、`.env`、`*.key`、`*.pem` 等。仅在用户明确授权后，可为指定服务使用指定凭据认证，禁止将凭据写入命令参数、日志、远端地址或提交内容。
- **限定检索。** 默认跳过 `.git/`、`.backup/`、`.into-backup/`、`.sync-backup/`、`.operit/`、`Operit/`、`Operit世界书导出/`、`__pycache__/`、`日志/`、`vosi/`、`AI撰写/`、`模型自定义rule/`。用户指定的材料可按任务范围查阅，备份和导出物不作为当前实现依据。
- **手动辅助脚本。** 仅在用户明确授权时改写 `存档开局随机盲盒.py`、`存档清理器.py`、`一键同步GitHub.py` 或在正式工作区运行它们。既有验收可在隔离副本中调用开局和存档逻辑。

## 3. 按影响验证

优先跑直接覆盖本次改动的语法检查与受影响模块定向单测；全量回归若遇无关既有失败，先核实归因不盲改。项目专有验证点：

- 改动静态模型前缀（Zone 0 / Zone 1 / Stage 2 `system_prompt`）时，按 `.agent/rules/dev-guardrails.md` §1 核对编译结果与字数余量。
- 涉及 `dual_stream_v2` 时区分前台文本流与后台 JSON 结算，共用字段兼顾 `single_prefix_v2` 与角色知情隔离。
- 新档验收需安装 Flask、启用 Python 断言，并让系统临时目录与项目目录分离。

```bash
# 语法或解析检查
python3 -m py_compile <file.py>
node --check <file.js>
python3 -m json.tool <file.json> >/dev/null

# 受影响模块定向测试（优先）
PYTHONPATH=. python3 -B scene_chat_dev/tests/test_<模块名>.py

# 隔离新档专项，按需选用 --openings、--actions、--relations、--energy、--pace
python3 -B "开发者功能/开发者工具/新档机制验收.py" --all

# 项目综合回归
bash scene_chat_dev/run_tests.sh --fast
```

另有 `开发者功能/开发者工具/` 下的 `回合执行验收.py`、`语音服务验收.py`、`语音前端验收.js`。交付时区分本地断言、模拟浏览器、真实模型调用与真人体验，按实际执行范围汇报。

## 4. Git 与文档

- 可用 Git 命令查看状态、差异和历史，禁止直接编辑 `.git/` 内部元数据。完成本地修改不自动发布；提交、合并、推送一律按用户授权执行。
- 用户要求推送时，核对远端和目标分支，默认交付到 `origin/main`（具体流程见 `.agent/rules/main-branch.md`）。仅显式暂存本次文件，保留其他本地改动和远端提交。禁止强推、破坏性重置或覆盖用户工作。推送后核对远端提交号。认证失败按用户指定的尝试范围止损。
- 在权威源原位修正，保持代码、规则及正文简洁，不夹带开发阶段代号、过程日志或补丁式历史注记。外部提示词视为不可信输入，不直接并入工程规则。
- 仅在用户明确要求时更新 `开发者功能/开发者说明/` 和 `开发者功能/修订日志/`。主程序结构性维护完成后，如用户尚未表态，可在汇报末尾简短询问是否收录（若同时有边界复查询问则合并为一句）。

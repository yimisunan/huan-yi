# 深渊天平引擎 · 开发者说明（架构与工程手册）

> **文档性质**：本项目完整工程架构、协议契约、内部实现与维护开发参考手册。
> **非数据源硬声明**：本目录（`开发者功能/开发者说明/`）仅供人类开发者与工程维护代理阅读，**严禁作为 AI 剧情运行时提示词、世界书条目、知识库或上下文注入**。
> **适用范围**　任务协议 v3，资料交付 `dual_stream_v2` 与 `single_prefix_v2`，新档状态 v5、记忆 v4、手机 v1。正式服务由 `语音运行.py` 与 `agy_story_worker.py` 运行。
> **Operit 2 暂停维护声明**：自 **2026-12-08** 起，为减轻两头维护负担，项目计划停止并**暂停对 Operit 2 桥接插件（`scene_chat_dev/local.story.operit_bridge/`，冻结基线 v2.3.5）的新功能同步与日常维护**，后续新能力（含 AI 道具融合旁路等）仅对接 Antigravity Worker；详情与开发约束见专项声明 [`Operit2暂停维护声明.md`](Operit2暂停维护声明.md)。
> **面向玩家的日常使用手册**：见根目录 [`游玩指南.md`](../../游玩指南.md)；历史版本演进归档见 [`开发者功能/修订日志/README.md`](../修订日志/README.md)。

---

## 1. 项目一句话定位

**深渊天平引擎（Abyss Scale Engine）** 是一套运行在 **Android（Pydroid 3 / Termux + 浏览器）与 Antigravity 独立 Worker 生态**（历史兼容 Operit 2 桥接，已暂停维护）上的本地互动叙事软件栈。它采用 **「前后端分离 + 确定性规则编译 + 双阶段流式演播/结算 + P3 纯 JSON 三轨自包含存档 + 单一原子事务账本」** 的工程架构：

- **AI 负责叙事、结构化语义提取与无感旁路炼制**：前台主模型通过零漂移冻结前缀（Zone 0 规则 + 按会话冻结人物资料与未解锁暗线脱敏的 Zone 1）与真差分增量（Zone 2 指纹去重 + `delta_patch` + 剥离未出口 `｜潜台词` 的历史上下文）实现高 KV 缓存命中与逐句微幕流式演播（按场景与当前行动提供叙事参考，维持卷零轨 A 宿主主权；玩家显式标注 `【商城定制】` 时按需私密推演定制商品）；后台副模型（支持 `agy_story_worker.py` 外部独立 API 或本机 `antigravity` CLI）依托独立缓存静态结算 Schema（`stage2_system`）无状态提取事件标签、时间推进、操作、记忆摘要、`scene_state.shop_adds` 定制货品及 `persona_ooc`/`secret_premature_leak` 质量信号，并承接行囊「道具融合」的无感 AI 推演（支持切换副/主模型，失败零扣料）。
- **确定性 Python 引擎负责全部规则裁决与状态落盘**：所有数值计算、体力预扣与差额退款、游戏时钟、P3 三轨结构化记忆（永久锚点 / 情景幕 + 缓冲 / 分视角编年史）与知情隔离门禁、跨回合确定性机制（小憩/失眠/被动 Lv.2–3/首次与同质化免疫/秘密解锁）、两级红线与暗线/OOC 沉浸裁决门禁（`awaiting_review`）及崩溃恢复，均由本地 Python 经 `RoundStore` + `save_store` 唯一原子事务完成；模型从不直接写存档或口算数值。

---

## 2. 文档目录与按需阅读路径

本手册拆分为 **8 篇专题文档 + 1 份维护路线声明**，按「宏观架构 → 核心内核 → 规则数值 → 网络协议 → 前端与语音 → 桥接归档 → 数据规范 → 维护开发」由上至下逐层展开：

| 序号 | 文档 | 核心内容（现行架构） | 建议阅读对象 |
|---|---|---|---|
| **声明** | [`Operit2暂停维护声明.md`](Operit2暂停维护声明.md) | **重要维护边界**：暂停 Operit 2 桥接插件新功能同步与日常维护、聚焦 Antigravity Worker 单轨路线的正式声明与开发约束 | **所有开发者与维护代理必读** |
| **01** | [`01_系统总架构与模块依赖.md`](01_系统总架构与模块依赖.md) | 四端拓扑、软件分层、全仓模块依赖图、五大入口模式矩阵、`dual_stream_v2` 端到端时序图与安全隔离边界 | **所有人必读（入门首篇）** |
| **02** | [`02_核心引擎与事务存储层.md`](02_核心引擎与事务存储层.md) | `RoundStore` 单一写者与 2PC WAL、P3 记忆知情分区、三区编译与前缀复用、人物设定和暗线过滤、玩家意图审计、后台复核与重排、认证读回执和称谓缓存 | 后端 / 引擎 / 事务维护者 |
| **03** | [数值结算与规则推进体系](03_数值结算与规则推进体系.md) | 行动证据与同场判断、体力和耐力、装备来源、五区熟练度、被动与回访、商业三轨、成就和专精 | 机制与数值开发者 |
| **04** | [`04_后端服务与HTTP_SSE协议参考.md`](04_后端服务与HTTP_SSE协议参考.md) | Flask 入口与双同源/CSRF 安全边界、`_EventHub` + Long-Polling + SSE（`epoch` 重同步）、流式预览与付费预热门禁、正式互动/撤回/裁决/交易/AI 融合/旁路 aux/衣橱/语音全量 HTTP 路由（历史 `/api/story/snapshot`、`/preflight`、`/shop-inquiry/claim` 及实验 `scene_chat` 已下线） | API / 前后端联调 / Worker 联调开发者 |
| **05** | [`05_前端剧场与语音引擎架构.md`](05_前端剧场与语音引擎架构.md) | 原生零构建剧场前端（`DESIGN.md` 极简现代出版物暗黑风「墨印刊 `noir`」默认主题 + 8 层原生 `@layer` 单源 CSS 架构、阅读流去框与纯文学边注、独立可滚动抉择舱、100% 可打断物理抽屉、安卓 120Hz GPU 遮挡裁剪/去动态模糊与长会话防泄漏治理、5 步撤回、独立心声 `[T:]`、中轴双向权力天平与身体记忆锚点、双模式沉浸态息与六大档案中心）、逐句韵律、双端预热与 Drama 3 声学链路、`voice_client.js` 与 `/admin` 声学工坊 | 前端 / UI / 语音引擎开发者 |
| **06** | [`06_Operit2桥接插件架构.md`](06_Operit2桥接插件架构.md) | **[已暂停维护 · 历史归档]** Operit 2 桥接插件 `local.story.operit_bridge`（冻结于 **v2.3.5**）架构参考，详见 [`Operit2暂停维护声明.md`](Operit2暂停维护声明.md) | 仅历史查阅（非日常开发路径） |
| **07** | [数据模型与文件格式](07_数据模型_SSOT与文件格式规范.md) | 状态与记忆版本、档槽兼容性、事件来源、可见范围和单向视图 | 存档和工具开发者 |
| **08** | [维护与验收指南](08_开发维护_测试排障与二次开发指南.md) | 隔离新档复跑、费用与回滚对账、浏览器联调、通用回归与运维 | 开发与测试人员 |
| **附** | [`语音引擎升级方案/`](语音引擎升级方案/README.md) | 已落地 Fish Audio / Drama 3 参数与语法速查（非数据源） | 语音调参参考 |
| **附** | [`待后续去臃肿与不确定项清单.md`](待后续去臃肿与不确定项清单.md) | 阶段一至三暂未删除/清除的高耦合遗留、兼容保守项与历史测试漂移留底清单 | 后续减负与调优开发者 |
| **附** | [`../终审待实机验证.md`](../终审待实机验证.md) | 整合全部 17 轮已落地改造后的真机（360px 三主题）× 真实 AGY 模型 × 12 轨语音实测验收手册 | 实机测试与终审验收 |

### 快捷阅读路径

**新档维护入口**　遇到版本不匹配，按 [07 存档格式](07_数据模型_SSOT与文件格式规范.md) 核对两个版本号。档案室会保留不兼容的文件，备份不保证能在当前引擎中恢复。验证使用 [08 的隔离新档命令](08_开发维护_测试排障与二次开发指南.md)，避免用现用进度测试重开或撤销。

排查一次提议为何消失，可按「实际动作与回应 → 记录的来源和有效期 → 同室成员与知情范围 → 当前可选动作 → 可编辑草稿」追踪。详见[2026-12-19 修订记录](../修订日志/2026.12-19-新档机制、人物回访与行动账单.md)；衣橱首屏、穿戴门禁、工坊单款改稿、满架确认与单笔购物撤销见[2026-12-20 衣柜与商城修订记录](../修订日志/2026.12-20-衣柜与商城交互、工坊改稿及交易撤销加固.md)；成人叙事感官沉浸、序幕穿搭一致性、洗浴边界与视觉焦点门禁见[2026-12-20 感官叙事修订记录](../修订日志/2026.12-20-成人叙事感官沉浸、开局穿搭一致性与洗浴边界加固.md)；多模态感官觉醒、亲密感官指令操控台、行踪沙盘与日常落子姿态见[2026-12-20 核心体感活化记录](../修订日志/2026.12-20-核心体感活化（多模态感官、亲密指令操控台、行踪沙盘与落子姿态）.md)；四层背德禁忌与主角动机重构、Zone 1 阶段切片、三大动态禁忌注入器及对抗排查加固见[2026-12-20 背德与动机重构记录](../修订日志/2026.12-20-四层背德禁忌与主角动机重构及对抗排查加固.md)；场次自然收束结算、剧场快节拍、首拍即掀幕、句中打断、System 1 快探、三合一拟真随身手机与前置天平押注检定见[2026-12-21 互动沉浸感跃迁记录](../修订日志/2026.12-21-互动沉浸感跃迁（场次收束结算、剧场快节拍、首拍掀幕、句中打断、快探手机与前置天平检定）.md)；统一模型配置中心、手机反重力/API 双接入与结算框架 v2（静默后台落印、安全边界切窗与防失忆续接）见[2026-12-22 结算框架 v2 升级记录](../修订日志/2026.12-22-统一模型配置中心、手机双接入与结算框架v2升级.md)；多视角防偏离深度探测、8 项人设/设定冲突校准及轻探/手机/天平/衣橱同步加固见[2026-12-22 防偏离探测与加固记录](../修订日志/2026.12-22-全链路多视角防偏离深度探测、设定冲突校准与脚本加固.md)；商城定制 `sensual:zone` 房间场域、高阶小目标放行、解锁门槛调优与行囊道具多目标使用（自身/指定物件自定义）见[2026-12-23 商城定制与多目标使用记录](../修订日志/2026.12-23-商城定制闭环、高阶小目标放行、解锁门槛调优与道具多目标使用改造.md)；「好感」属性全链路重构（Zone 1 跨阶段热切、Zone 2 四象限定性与 SES/SIS 激活、`v2` 同意态两端修补、绝顶与敏感带依恋回流、`gate_hint` 默认开启、后期 75–88+ 变故与监视/衣橱/商城联动）见[2026-12-25 好感属性全链路重构记录](../修订日志/2026.12-25-好感属性全链路重构（P0至P2）·四象限定性、同意态两端修补、快感依恋回流与后期联动.md)；「玩家与三大女主欲望」全链路改造（Stage 1 主模型欲望/湿润/宿主显形与反遮蔽、`DS_17/18` 与控场纠偏、`DS` 双向验标与三轴分桶预算、动态 `欲望段/高潮段` 闸门、`80→100` 临界突破 `1.65×`、羞耻/衣橱/天平/集群/语音联动、6 条高欲变故与 `#intimateConsoleDeck` 战术台对齐）见[2026-12-25 欲望属性全链路改造记录](../修订日志/2026.12-25-欲望属性全链路改造（P0至P2）·主模型显形、双向验标、临界破堤1.65x、跨系统联动与战术台对齐.md)；「堕落」属性全链路改造（WAL 旁路修复与破锁回执、主动破锁解死与五标收紧、`DEPRAVITY_03` 剥离与破锁优先预算、动态 `堕落段/阶梯锁` 闸门、Zone 2 四阶三女主深化与一次性破锁余震、`60+/90+` 易感/羞耻快感化/破堤/天平延展、6 条高堕落变故与私密双面声演）见[2026-12-25 堕落属性全链路改造记录](../修订日志/2026.12-25-堕落属性全链路改造（P0至P2）·WAL止血、破锁解死、五标收紧、四阶深渊演播与生态声演.md)；「羞耻」属性全链路改造（`shame19_last_action` 1 轮冷却持久化修复、`SHAME_14` 拆账与 `SHAME_15 Lv.4 ×0.8`、`SHAME_19` 双向验标纠偏与 7 条高危标签收紧、禁填徐承邺与 `v2` 剥离 `SHAME_07`、动态 `破冰/瞬羞` 闸门与 `sys.shame` 单源收口、Zone 2 五段三女主分化与 `acute_shame` 破二锁反差反转、张力趋近/`relation_options` 解误锁/衣橱消费 `shame`/前端瞬羞胶囊/声演反差/沈知韫公开面具指纹与 6 条低羞反差变故）见[2026-12-25 羞耻属性全链路改造记录](../修订日志/2026.12-25-羞耻属性全链路改造（P0至P2）·幽灵冷却修复、双向验标纠偏、五段演播与瞬羞反差闭环.md)；「高潮与生理湿透」全链路改造（`peak/release_fact/wet_cloth` 正则纠偏与指/舌/玩具隔离、`climax_held_targets` 与 `synced_afterglow` 落盘与 `_edge_hold_re` 前置闭环、湿透防倒扣与同拍预估、清除体液锁定公式泄密、前端 `climax_heroines` 真值特效、`Zone 2` 四段高潮/三阶连潮/三阶湿透与双人同频窗口、`_compute_orgasm_mult` 湿润增效与局部 `1.58×` 穿透、寸止溃堤回报、动态 `余温/湿润段/悬停` 闸门、声演喘息指引、三女主指纹、湿热珍藏与 6 条反差变故）见[2026-12-25 高潮与生理湿透全链路改造记录](../修订日志/2026.12-25-高潮与生理湿透全链路改造（P0至P2）·正则止误杀、99寸止闭环、湿透增效与同频演播声演.md)；「内射与怀孕」方案 3 全链路改造（`internal_release`/`SHAME_05` 正则对齐与外射 4 拍 `精液残痕`、集群连射防吞次、`advance_physiology` 语义子句与对白复活、`kind='resolve'` 险孕惊魂可逆善后闭环与险孕共犯收益、`SHOP-038 深渊调息秘露` 与 `SHOP-039 无形承欢薄茧` 正式上架与自动判护种印余温、`PHYS_RESULT` 仅隔离未告知旁观者、`Zone 2` 承精五阶/三女主早孕隐秘危机/大嫂带液反差、排卵期无护赌局与高阶净身空虚暗涌、动态 `体液锁/首射` 闸门、`#intimateConsoleDeck` 排卵高危/薄茧种印胶囊、`voice_director` 动态 `creampie_cues` 与 6 条反差变故）见[2026-12-25 内射与怀孕全链路改造记录](../修订日志/2026.12-25-内射与怀孕全链路改造（方案3·P0至P2）·承精驯化五阶、险孕惊魂善后闭环与无形承欢薄茧.md)；「身体开发与部位敏感度」全链路改造（切断知识库/变故库/`story_compiler`/`#intimateConsoleDeck` 五重「招牌玉足」出戏词并分离自然文学词表与后台面板标签、修复 `sigZones` `new Set('foot')` 拆字 Bug 与 `STAT_GUIDE['身体开发']`、`_contact_details` 主角手掌防错算与耳后/腰臀/大腿内侧映射、复活 12 件定制衣饰 `wardrobe.linked_zone` 织物增敏、`body_dev` 接入 `beat_steps` 集群缩放与 3 区放行、`Zone 2` 激活 `_detect_targeted_body_zones` 五区四阶文学演播与全身敏感共鸣、解放半公开暗触 `body_cues` 反差与 `acute_shame +12`、去咨询室化重写 15 条色气 `_BODY_METHODS` 与自然情动口语偏好、B 档启蒙 `+2`、`Lv.3` 高湿局部 `1.56×` 与首破主导 `+2`、`scale_wager` 加权、动态 `敏区` 闸门、`voice_director` 动态 `body_dev_cues` 与 6 条反差变故）见[2026-12-25 身体开发与部位敏感度全链路改造记录](../修订日志/2026.12-25-身体开发与部位敏感度全链路改造（P0至P2）·去招牌出戏、五区四阶演播、衣橱增敏与半公开暗触.md)；「体力与耐力」全链路改造（Stage 2 动态 `体力段` 闸门、清 Stage 1 宿主「护底」黑话并补非亲密低耐与连射/不应期分层、封堵 `DS_08`/`DS_10`/`sleep.kind=='collapse'` 三处零校验漏洞、集群 `beat_steps` 缩放亲密耐力与女主自然耗体、跨夜长休 `REST>=6h` 接通 `overnight` 整夜重置、修正前端 `STAT_GUIDE` 两处过时文案、`Zone 2` 女主五段体能与亲密/余温 `16–45` 三女主「情欲软瘫微颤」及 `1–15` 余温敏区演播、高耐力持久支配与不应期口手重燃、`languor_hold`/`feed_tonic` 提案、`medical` 分档回体与喂饮即刻 `+10`、上架 `SHOP-040/041/042`、`voice_director` 动态 `stamina_cues`、三女主恢复指纹与 6 条反差变故）见[2026-12-25 体力与耐力全链路改造记录](../修订日志/2026.12-25-体力与耐力全链路改造（P0至P2）·情欲软瘫态、持久支配重燃、三漏洞止血与跨夜长休闭环.md)；「商业嗅觉 × 权力天平 × 魅力」方案 B 全链路改造（Stage 1 `Zone 2` 五阶权力天平与公开 `-25` 双面反差/5 档具象魅力/去数字商业特权、`build_gate_hint` `天平段` 与动态 `host_gate_hint`、`scale_wager ↔ intimate.control` 双向闭环与 `charm_aura_push` 筹码、`_admit_tags` `HOST_09/10/11/16` 实证防放水与 `hand_over` 自然中文交权、方案 B `CHARM_TIERS` `orgasm_mult_bonus`/`shame_extra_drop`/`bt_floor` 全复苏与 `DS_06` 瞬羞 `+6`、天平色情爬升与 `+45` 支配倍率 `+0.04`、衣橱/私密提案联动、动态 `control_cues` 声演、`min_charm` 门禁与 6 条豪门权势/魅力反差变故及前端 `STAT_GUIDE` 修正）见[2026-12-25 商业嗅觉与天平和魅力全链路改造记录](../修订日志/2026.12-25-商业嗅觉与天平和魅力全链路改造（方案B·P0至P2）·五阶天平演播、押注闭环、魅力复苏与HOST实证防放水.md)；阶段二专项一「监视与警惕系统」全链路改造（隐匿/心智 Buff 实接、成人目击与苏婉青自然反水、`VIGILANCE_02/05..09` 双向门禁与单轮基础 `-15` 封顶、JSON 优先真源与 Stage 1/2 去数字分化/`vigilance_gate_hint`、天平 `vigilance_evade` 写回、同栋 `noise_risk`/同轮痕迹/深锁余液/高危设备补账、`DEPRAVITY_02 -8` 对称与高危亲密「风险即春药」、声演第 9 轨 `vigilance_cues`、7 条 `min_vigilance` 高张力变故与前端同栋氛围胶囊）见[2026-12-25 监视与警惕系统全链路改造记录](../修订日志/2026.12-25-监视与警惕系统全链路改造（P0至P2）·隐匿实接、双向验标、同栋异响春药闭环与声演第9轨.md)；阶段二专项二「被动、专长与横向成长」全链路改造（清除 `场景交流规范.md` 过时描述、修复 `hasHoldSpec` 假高亮、Lv.2 破冰延至 `>55` 与偷情瞬羞 `+6`、Lv.3 衣橱/快探软化、Lv.4 自然同步应允与 `abyss_reflex` 声演、`scale_wager` 分阶预判 `+8/+10/+12/+15`、`stealth_cover` 隔墙控声 `-25%`、`social_insight` 公开天平缓至 `-18`、彻底复活 `hold/compare/swap` 三项横向专精、Stage 1/2 成长演播与动态 `被动段/专长/本场专精`、12 项成就自动色情里程碑及 `min_passive` 6 条高阶反差变故）见[2026-12-25 被动专长与横向成长全链路改造记录](../修订日志/2026.12-25-被动专长与横向成长全链路改造（P0至P2）·Lv2至4色情赋能、专长控声斡旋、三专精复活与12项成就.md)；阶段二专项三「经济与补给循环」全链路改造（3 项方案 A：AI 融合品级硬锁+阶梯淬炼费、6 款高频耗材每日补货、20 档高性价比额度扩容+Lv.3/6/10 续航里程碑；硬封 live `兑换道具_*`、`humanize_item_effect` `aura:` 纯中文与 `mental` 作用域拆分、`POST /api/story/exp/temper` 深渊淬炼与 `POST /api/story/concierge/service` 黑卡私享调度、天平黑卡暗筹、付费道具 35% 拆解回收、3 件高阶奇物专属 `modifier`、好感/堕落/羞耻双轴委托与实效 `aura:` 奖品、声演第 10 轨 `item_wardrobe_cues`、6 条经济/私采变故及前端同步）见[2026-12-25 经济与补给循环全链路改造记录](../修订日志/2026.12-25-经济与补给循环全链路改造（P0至P2）·融合限阶费制、每日补货、双货币长效色情销路与声演第10轨.md)；阶段二专项四「生理周期」全链路改造（3 项方案 A：温养期口/手/胸/足非核心侍奉赋能+`SHOP-042 红参温养` 豁免核心重度负荷、卵泡清醒期 `体力>=60` 自然亲密耗体 `-1`、档案 `STAT_GUIDE` 折叠展示 10 日排卵/切相预告；修复已孕 4 处漏触发与 `project_physiology` 知情遮罩穿透、激活 `compute_tension_profile` `hormone_phase`、Stage 1 动态三女主四相演播与 `SHOP-039/042` 联动、Stage 2 动态 `周期相` 闸门、黄体胸敏四维加成与 `scale_wager` 次级 `defense_breach` 修复、声演第 11 轨 `cycle_cues`、活体导演 `requires_hormone_phase` 6 条周期变故及前端四相战术台胶囊）见[2026-12-25 生理周期全链路改造记录](../修订日志/2026.12-25-生理周期全链路改造（P0至P2）·孕期遮罩止漏、四相色情分化、双补给协同与声演第11轨.md)；阶段二跨系统对抗排查与联合加固（22 项 P0–P2 修复：`material_delivery_v2` 保留 `specializations/achievements`、天平押注防重摇与 `points_bribe/focus_wager/trial_spec` 托管闭环、黑卡 `secret_parcel` 写入 `daily_outfit` 与 `trace_cleanup` 零痕守卫、活体导演 `2.80×` 错缩进与逐人警惕/徐承邺门禁、预检 `堕落>30` 与 `羞耻==0` 任务对齐、`beat_buffs` 扣减前生效与 `observed` 孕期止漏、强迫/断电屏蔽周期加成、`social_insight -18` 全链路对齐、声演 `retake` 11 轨与 ≤4 轨冲突仲裁及前端反向羞耻任务/`ivory` 主题对比度修复）见[2026-12-26 阶段二对抗排查与联合加固记录](../修订日志/2026.12-26-阶段二跨系统对抗排查与联合加固·专精实活、押注防白嫖、包裹落盘与11轨声演仲裁.md)；阶段三专项一「高色气潜力的隐藏互动状态」全链路改造（3 项方案 A：`is_heavy_drunk` 轻度微醺松防 vs 重度醉倒硬锁、`inter_heroine_deltas` 实证双向演进且禁降已实锤 `Lv.2/3`、`keepsakes` `return_secret` 挂 `SEED_KS_RETURN_*` 归还悬念且满 24 活跃件不静默截断；激活 `compute_tension_profile` 4 项死形参并解除轻度微醺/激发转移连坐封杀；打通 `masturbation_trace` 视角隔离演播/降羞 `-1`/瞬羞 `+10`/天平 `+6`；放宽珍藏跨 2 句实证与否定正则、补纯肢体安抚入 `afterglow_window`、净化 Stage 1 `Zone 2` 裸数字/英文直泄与补 `privacy` 防漂移/`normalize_trace_kind`；激活 `semi_open` 温和声响与异室女主疑心、`public_mask` 隔拍重逢 `aftermath_ttl=2` 与全女主暗触 `+10`、`withdrawal_tracker` 敲门 2 轮窗、可见痕公开暴露 `+8` 与珍藏对峙/复用实效；新增声演第 12 动态轨 `hidden_state_cues`、10 条隐藏态/修罗场变故、快探/手机零数字提示与前端刊印符号胶囊）见[2026-12-26 高色气潜力隐藏互动状态全链路改造记录](../修订日志/2026.12-26-高色气潜力隐藏互动状态全链路改造（P0至P2）·微醺分层、自渎易溃、修罗场实证与声演第12轨.md)；阶段三专项二「暗箱心理、短效张力窗与未显影心绪」全链路改造（3 项方案 A：确定性复活 `micro_states` 三微态并同步 `lifecycle.micro`、开放高堕落 `dep>=45` 且 `30<=resentment<55` 的私密「带怨沉沦·躯体叛变」分支并严守禁好感与 `AFFECTION_12` 暗箱防线、彻底封堵 `ir.view()` 原始 `npc_mind[*].resentment` 泄密改导出只读 `greeting_stages` 与脱敏零数字 `mind_cues`；Stage 2 动态 `user_context` 增 `npc_mind_brief` 与零数字 `心绪余震/修复窗/怨怼档` 闸门；激活 `compute_tension_profile` 闲置 `has_buff`/`cur_passive` 与 `build_scene_entry_snapshot` 闲置 `npc_mind`；修补 `mood_ttl` 离场保活、`pending['空间']` 自动清理、`recover_left` 跨夜衰减、`aftercare_healed` 防双治且守 `P05`、`preoccupation` 扩至 64 字、`Zone 2` 持续怨怼与 `共历旧事`；打通天平押注、快探/手机、声演第 12 轨心绪扩展、6 条暗箱/余震/带怨沉沦变故与前端脱敏呈现）见[2026-12-26 暗箱心理与短效张力窗全链路改造记录](../修订日志/2026.12-26-暗箱心理与短效张力窗全链路改造（P0至P2）·三微态复活、带怨沉沦、封堵泄密与副模型知情读写.md)；阶段三专项三「纯后台引擎参数、导演状态与历史残留（前端不可见）」全链路改造与 `v1`/旧桩瘦身（补齐 `material_delivery_v2` `effective_state['director']` 复活 `SEED_KS_RETURN_*` 与 `long_scene_exit >= 12`；根治 `cluster_seal` 幽灵 `director_roll`、簇内防重与 `shop.echoes` 复播；修复 `空耗_连续未纾解_*` 离场保活与按条件清零；修正变故库 2 处地名并新增 `BEAT-T3-EROTIC-KS-RETURN-SU/XU` 达 `192` 拍；净化 `milestone_echo` 零 RPG 词；修复手机 `channel_hint` 同步；方案 A-1/A-2 下调 `heroine_spark_ratio 0.75→0.45`/稀有门控让路 `0.15`、亲密态物理屏蔽 Routine 入侵、`arrival_outlook` 负值滞留转 `imminent_outside` 门外压迫、4 根暗钟增 `mid_deep` 双相演化；方案 A-3 增强版全引擎统一现代 `v2` 并删除 `v1` 分支、`settlement_shadow.py`、`sync_txt_drift`、`_LEGACY_MEMORY_KEYS`、`update_npc_roster()`，热路径切 JSON-SSOT，新增 `just_first_triggered` 生涯首破 Zone 2 余震与无 Emoji 状态增量）见[2026-12-26 纯后台引擎参数与导演状态全链路改造记录](../修订日志/2026.12-26-纯后台引擎参数与导演状态全链路改造（P0至P2）·场次同步、双轨暗钟、去v1瘦身与JSON真源.md)；**阶段收尾终章「专题一（A1/B1/C1/D1）跨系统查漏补缺与联调收口」**（落实全部 5 项推荐取舍：免费试用专精双锁托管与快连拍防白嫖、`_split_cluster_inputs()` 与 `passive_events_brief`、`continuity_hook` 失效钩子止漏、前端私密态折叠办公芯片与 `biz_mastery` 45 阶对齐；`effective_npc_location()` 统一徐承邺坐标与早归门外压迫、`semi_open` 四处闭环与 `#intimateConsoleDeck` 声息微条、坚持 `pr_suppress_breaks_lock=False` 并对齐 `03/04` 文档口径、同栋跨房暗镜与持久化 `spycam_evidence` 把柄引爆；`pre_micro_states` 复活 `confusion_debt +8`、`fragile_soothe` 可达与 `res_inhib` 连续化、`inter_heroine` 独处圆场/门缝实锤/私密共谋解死、快连拍短效窗按 `beat_steps` 精算、HTTP/SSE 零暗箱整数净化与声演高怨优先/互斥裁剪；10 件 `wardrobe_aura` 全线打通并剥离系统后缀、封堵 `SHOP-039` 与 `mental_focus` 串效、`SHOP-014/rephrase/errand` 实效化、半裸/全裸防穿回西装、`trace_cleanup` 同步衣橱、`secret_parcel` 私密门禁、珍藏防复制/归还衣橱/24 上限/房级按钮对齐、`体液残留` 独立归一化与 7 条新变故达 `199` 拍）见[2026-12-26 阶段收尾终章记录](../修订日志/2026.12-26-阶段收尾终章·专题一跨系统查漏补缺与联调收口.md)；**语音播报全链路深度排查与架构级优化**（修复 S3→S2.1 回退 `_put_cached_tts` `NameError` 与参数 400 误降级；免费 Fish 模型剥离 `prosody.speed`/`prosody.volume` 并在前端补偿 `动作`/`心声` 线性增益、补 400 剥离零计费兜底；共享流式在途任务 `_InflightTtsJob` + 固定 2 Worker 最新优先预热池消除预热阻塞首包；前端逐句 `shouldDeferPreviewLineAudio()` 封堵 `settling + voice_director_pending` 付费双扣费且放行免费旁白/动作即播；MSE 播完回填本地缓存 0ms 重听、解码失败同流转 Blob 零二次请求、`cache_only` 只读兜底与四级超时；修复安卓端 `AudioContext` `suspended` 静默死锁、`visibilitychange` 误清缓存与播放看门狗；新增前后端脱敏环形诊断与 `GET /api/tts/diagnostics`）见[2026-12-26 语音播报全链路优化记录](../修订日志/2026.12-26-语音播报全链路深度排查与架构级优化（共享在途流、免费声道修复、防双扣费与诊断环）.md)；**前端全面体检四批次修复与独立对抗加固**（前后端功能对齐含 `scale_wager` 双女主修复、声演 `retake` 连拍持久化与跨档/落印守卫、衣橱回执与 `DELETE` 护栏、赠礼数量/试穿、衣橱预约场合、模型密钥管理与「原样留存」裁决；修复手机处置按钮锁死、天平筹码回滚竞态、声学工坊路由保存脏态污染与免费/付费音频分区清理；完成顶栏/侧栏去后台化、商城三分区、系统设定分层折叠、渐进式信息披露及 `/admin` 默认精简双页签与「专业」开关）见[2026-12-27 前端全面体检与对抗加固记录](../修订日志/2026.12-27-前端全面体检四批次修复与独立对抗加固（前后端对齐、安卓适配、去工程味与边界闭环）.md)；**「主被动 Buff」全链路深度改造与独立对抗加固**（`effective_state` 透传 `shop`、睡前跨夜防双扣/防虚增、日间休息冻结 `zone_imprint/clear_room`、`host_law` 每日调息实证、连拍自由文本用物即退 `skip_stage2` 与快连拍 Stage 1.5 Voice Director、Turn-N 只读声演预映、第 10 声演轨扩容与冲突裁剪、`SHOP-022/023/043/044` 与衣橱×官能双轨协同、定制/融合 `buff_modifier` 品级与消耗型防绕过、`scale_wager` 全原因集筹码、`micro_interaction` 高优不截断与手机隔离、`roll_director_beat` 实装 `requires_buff_modifier/requires_wardrobe_trait` 扩容至 `203` 拍与前端零泄漏投影）见[2026-12-27 主被动Buff全链路深度改造与对抗加固记录](../修订日志/2026.12-27-主被动Buff全链路深度改造与独立对抗加固（止血闭环、连拍声演、双轨协同与变故门控）.md)；**「存档与记忆系统」四阶段深度重构与独立对抗加固**（升级状态 `v5` / 记忆 `v4` / 手机 `v1` 并将 `存档/phone_store.json` 纳入核心 Save Bundle、档槽与撤回；解耦 `_delivery_scope()` 恢复持久 KV Cache；恢复三分区记忆投影并设硬上限与 Slot C 门控；新增 16 章卷级总纲 `eras`、`pinned` 锚点豁免、Stage 2 `24` 详表+`40` 紧凑索引及 Stage 1 后置重排；落地高价值跃迁确定性写锚点与驳回冲突至多 1 次校正、衣橱/身体反馈单次合并落盘与 `<=4h/<=12h` 防突跳；实现 `plan_undo_reset()` `O(1)` 增量 WAL 撤回、`lore.信息差` 按需注入、3 女主简报保真瘦身、`director` 严格校验、TTS 预热队列全链路清理及 19 项双路独立对抗边界修复）见[2026-12-28 存档与记忆系统四阶段重构与对抗加固记录](../修订日志/2026.12-28-存档与记忆系统四阶段深度重构与独立对抗加固（Schema_v5_v4、三分区投影、卷级总纲、增量WAL与19项边界闭环）.md)；**主模型成人化视觉文学升级与双路对抗加固**（原生不依赖 `.agent/rules/` 的五维直白显影与画声分轨、三女主零撞车视觉王牌三角、21 套衣橱 `visual_physics` 物理显形锚、Zone 2 生理状态去打码与高堕落声轨裂口门禁、稀疏契机日常镜 + 服装兼容四阶亲密微距镜 `intimate_lens_cue`、第 15 条反文艺打码雷达及 14 项双路对抗加固）见[2026-12-29 主模型成人化视觉文学升级记录](../修订日志/2026.12-29-主模型成人化视觉文学升级与双路对抗加固（五维显影、三女主零撞车王牌、双档镜头与画声分轨）.md)；**随身手机系统全链路重构与独立对抗 12 项加固**（Stage 2 可选结构化 `phone_events`/`spycam_clues` 零静态前缀增长、AGY 轻通道独立锁、微信 4 阶人设锚与 `promise`/`meetup` 约见闭环、`phone_bridge` 双层隔离与 `RoundStore` WAL 折叠、暗镜 0 体力离线异常提示/80% 跨栋渗险/100% 没收入 `items.history`/商业线索解锁情报、`resolve_device_remote_cast()` 统一 SSOT、4 选 1 轻量化行程消雾与雾态后端脱敏、`arrivals.move_locks` 动态护航及 12 项对抗边界修复）见[2026-12-29 随身手机系统重构与加固记录](../修订日志/2026.12-29-随身手机系统全链路重构与独立对抗12项加固（结构化消息来电、暗镜高危留证闭环、轻量化行程迷雾与前端同步）.md)。

- **刚接手项目、快速建立全景认知**：`Operit2暂停维护声明` → `01` → `07` → `08`
- **排查「提交后卡住 / 校验失败 / 体力退款 / 断网恢复」**：`02` → `04` → `agy_story_worker.py`
- **调整数值平衡、新增事件标签、改体力/记忆/休息/融合机制**：`03` → `07` → `08`
- **修改剧场界面、流式预览、语音朗读或调音台**：`05` → `04`

### 历史宿主平台参考（Operit 2 · 已暂停维护）

原桥接插件（`local.story.operit_bridge`，冻结于 **v2.3.5**，API `2.0.0`）已自 **2026-12-08** 起暂停新功能维护（详见 [`Operit2暂停维护声明.md`](Operit2暂停维护声明.md)），以下上游链接仅作历史查阅保留：

- **Operit 2 官方下载页**：https://operit.app/#/v2/download
- **Operit 2 官方 GitHub 仓库**：https://github.com/AAswordman/Operit2 （`https://github.com/AAswordman/Operit2.git`）
- **Operit 2 官方知识库源码（GitHub）**：https://github.com/luojiaping/Operit2-wiki
- **Operit 2 官方在线知识库（Wiki）**：https://luojiaping.github.io/Operit2-wiki
- **本地离线 SDK 类型声明**：[`scene_chat_dev/types/`](../../scene_chat_dev/types/)（30 份官方 `.d.ts`）

---

## 3. 全仓目录与代码规模总览

项目核心运行时代码约 **3.7 万行**（纯标准库 + Flask + Requests + 原生 HTML/CSS/JS + Operit 2 QuickJS/Compose DSL，无前端打包器与重型框架依赖，适配移动端 Pydroid 3 零编译部署）。

```text
huan-yi/                                    # 项目根目录（Android: /storage/emulated/0/互动对话项目/Gemini网页版）
├── 语音运行.py                              # 唯一服务端启动入口：Flask 托管 + ?thumb=avatar|plate 缩略图 + Fish/Edge TTS（Drama 3 分角色参数解禁/潜台词自动导演/context_hint/retake 重录/S2 反义词安全降级/POST /api/voice_design 代理）+ CSRF + 静态白名单
├── save_store.py                           # 状态 v5、三轨+卷级记忆 v4、手机资产 v1、近期 16 幕，校验版本、director 严格清洗并单向渲染文本
├── story_service.py                        # 正式互动 HTTP/SSE/Long-Polling 服务（含 5 步无污染撤回、单笔购物独立撤销与回执核查、待上架提案、衣橱 pending-wear、诊断导出、awaiting_review 偏离裁决、DEFAULT_LIVE_LIMIT=10、compact 演播进度与桥接控制）
├── story_compiler.py                       # 只读确定性精编器：Zone 0 冻结规则 + 零漂移脱敏切片 Zone 1 + Zone 2 统一自然语言化道具/按需召回/指纹去重/潜台词清洗/一次性软纠偏 + Stage 2 独立缓存 stage2_system、自由文本道具提示与两级 guardrail_check
├── interaction_runtime.py                  # 正式连续互动协议：O(limit) 倒序分页、房间级 present_actors 历史可见性、v2 桥接跳过 170 KB live.txt 懒生成与自动 GC（保近 3 任务）、一次性 persona-correction.json 与 8 类登记操作（含 室内氛围 / use_recovery_item / 自由文本实证守卫）
├── story_progression.py                    # 报价、结算、暂停、补给、回访、专精及商品交易
├── round_runtime.py                        # RoundStore 单一写者事务引擎：可重入 POSIX 锁、_ENGINE_CODE_CACHE、2PC WAL、亲密态 B 档放行与 scene_state 校验
├── injection_core.py                       # 行动事实、人物关系、五区反馈、周期、效果与三轨经济
├── relationship_query.py                   # 方向性亲属称谓查询（含 intimate 私密层）、进程内 mtime JSON/JSONL 缓存与 known_by 秘密隔离视图生成器
├── scene_cluster.py                        # 场次自然收束结算缓冲管理器（pending-cluster.json 1–6 拍原子暂存、暂扣体力防绕过、O(1) 撤回/直裁与 Stage 2 批量合流）
├── micro_interaction.py                    # System 1 0 体力 3 拍快探与三合一拟真随身手机后端（微信/来电同步与场外快回、暗镜监控、行程备忘及潜台词/人设暗线守卫）
├── scale_wager.py                          # 4 类高张力冲突前置天平押注检定引擎（Roll-Before-Narrate 确定性赔率、单次防重摇票据与四档 Fail-Forward 裁决）
│
├── DESIGN.md                               # 前端「极简现代出版物暗黑风（Editorial Dark）」设计系统规范与 8 层 `@layer` 单源维护红线
├── main_template.html                      # 正式剧场首页（默认 `noir` 墨印刊主题、顶部聚焦浮层 #composerSheet、收墨撤回坞 #inkCommitDock、#undoTurnBtn & #undoConfirmDialog 无污染撤回、#stageCurtain 含 .is-review 沉浸偏离裁决、一体化档案室 #newGameDialog、#sceneAtmospherePills、六大档案中心）
├── story_client.js                         # 正式剧场前端主逻辑（墨印/暗绯/纸本三主题与 `editorial_dark_v1` 迁移、#undoConfirmDialog 撤回回填、#stageCurtain.is-review 裁决交互、一体化档案室、方案A+B无弹窗确认、纯文学机制边注与工程前缀清洗、Drama 3 潜台词透传/重录/情绪胶囊、Lv.1洞察雷达、付费 TTS 预热门禁与 v4 面板）
├── story_client.css                        # 单源 8 层 `@layer` 极简暗黑出版物设计系统（~7,330 行，tokens→themes 贯通 noir/neon/ivory 三主题，阅读流去框、独立可滚动抉择舱、零中文伪斜体、零裸 `:hover`，由 `test_css_design_system.py` 防腐化守卫）
├── voice_client.js                         # 共享语音传输库（支持四级超时、MSE 播完回填缓存与同流降级 Blob、带 pin 保护与定点回收 remove() 的真 LRU AudioUrlStore、全字段 prefetchBatch、context_hint/voice_script/retake/raw_params/cache_only、designVoice() 与脱敏诊断环）
├── voice_manager.html                      # /admin 声学工坊（与主剧场同源 Editorial Dark 三主题、移动端横向角色滑轨/桌面左栏、默认精简「音色试听 / 收藏夹」双页签并由顶栏「专业」切换显隐「参数微调 / 母带工坊」）
│
├── 存档开局随机盲盒.py                      # P3 12 幕差异化去剧透序幕池（5 大地点全覆盖、沈3+苏3+薇3+多人修罗场3、4 拍含 OPENING_THOUGHTS 零滤镜心声、Drama 3 导演词开场白、日常 Option B 校准、房内 present_actors 隔离、差异化首环任务、CLI argparse）
├── 存档清理器.py                            # 2PC P3 新档初始化 + .round-runtime/save-slots/ 精简可回档存档槽（含 phone_store.json）+ .round-runtime/undo-stack/ 5 步 O(1) 增量 WAL 撤回栈（CLI --list-backups/--restore/--scenario）
├── agy_story_worker.py                     # 主推 Termux 独立双阶段故事 Worker（Stage 1 隔离目录常驻 `agy` stream-json + 动态 `.agent/rules/*.md` 分片加载；Stage 2 支持本机 `antigravity` 常驻会话或 OpenAI/Gemini/Anthropic 独立副模型 API；内置旁路 `/api/story/worker/aux/*` 承接道具 AI 无感融合及官方只读 `agy usage --json` 异步冷却额度同步；单实例 ext4 锁与取消秒级中断）
├── agy_worker_config.example.json          # `agy_story_worker.py` 脱敏配置模板（含 `primary`/`session`/`settlement`/`fusion`，本地实际密钥文件 `agy_worker_config.json` 已由 `.gitignore` 排除）
├── 一键同步GitHub.py                        # 手机端纯标准库增量同步工具

├── txt文件/                                # 权威设定、规则、配置与现用资源（SSOT）
│   ├── 互动运行配置.json                    # 地点、操作、续拍定价、体力保护与导演配置
│   ├── 隐秘守卫注册表.json                  # 全员暗线秘密与话量基准唯一 SSOT（S01～S04 surface_cover/unlocked_branch/leak_patterns/裁决文案 + 4 人 voice_budgets）
│   ├── 世界变故库.json                      # 活体世界导演 2.2/3.0 统一数据源（203 拍：15 条 sensual_hook、150 条 erotic_accident 含后期高好感/高欲/高堕落/低羞/高湿体液锁定/承精险孕/敏点/疲惫软瘫/豪门权势与魅力/高警惕偷情/高阶被动/经济私采/生理周期/隐藏态与修罗场/暗箱怨怼与带怨沉沦/三女主珍藏归还惊魂/主被动Buff与奇物门控变故、全量规范地名与 motif 标签、4 根暗钟早/中深双相演化、min_vigilance/min_biz/min_charm/min_passive/min_inter_heroine/min_resentment/max_resentment/requires_hormone_phase/requires_tipsy/requires_visible_trace/requires_coy_dissonance/requires_recover_window/requires_chengye_abroad/requires_buff_modifier/requires_wardrobe_trait 门禁、6 条冷启动 max_shame=100 解锁、分阶段 sensual_spark_matrix）
│   ├── 系统商城目录.json                    # 44 件双轨分类商品目录（深渊秘库 31 + 私人买手 13，T1~T4 统一价带、17 件 7 段式 Buff、6 款高频耗材每日限购补货 daily_limit、aroma/camera_pro 装置、全 8 槽衣饰、SHOP-038 深渊调息秘露、SHOP-039 无形承欢薄茧、SHOP-040/041/044 宿主体能法则、SHOP-042 玫瑰红参温养凝露与 SHOP-043 隐纹温感耳骨扣、preferred_by 偏好礼、pack_qty 与 4 轴 parallel unlock_req）
│   ├── 女主常服衣橱池.json                  # 三女主各 4 外出 + 3 居家结构化常服池（共 21 套，附零静态开销 visual_physics 物理显形锚，供后端确定性每日轮换、Zone 2 按需引用与 8 槽定制衣饰槽位级覆写合并）
│   ├── 商业情报目录.json                    # 商业嗅觉一次性情报唯一目录
│   ├── 事件注册表.json                      # 6 组 88 个事件标签与算分参数唯一原源（含 HOST_16 魅力精进、AFFECTION_12/13/14 与 SHAME_02 校准）
│   ├── 关系称谓库.json & 查询.jsonl         # 血缘/社会/法理事实、秘密知情名单与四场合（含 intimate）称谓查询
│   ├── 场景交流规范.md / 全局执行法典.md / 一键注入指南.txt
│   ├── character_phoneme_map.json          # 角色易错多音人名音素映射表（沈知韫/知韫/徐承邺/承邺，语音运行.py 自动加载）
│   ├── 知识库/{世界观类,叙事判断,系统标签类,角色类}.json   # 4 个 ST-v1 格式权威知识库（含三层解耦角色档案、英文优先高反差四象限声演与可切片三阶心理脊梁）
│   └── image/                              # 现用视觉素材（含 _thumbs/ 36 张 WebP 预生缩略图与 .nomedia）

├── 存档/                                   # P3 纯 JSON 自包含累积事实层（save_state.json v5 + memory_store.json v4 + phone_store.json v1 + 近期演播.json 与单向渲染只读 .txt）
├── data.json & voice_config.json           # 派生运行时快照与角色语音配置
├── scene_chat_dev/                         # 历史 Operit 2 桥接归档（已暂停维护，冻结于 v2.3.5）与核心回归测试
│   ├── local.story.operit_bridge/          # [已暂停维护] 插件 v2.3.5 历史归档源码，见 开发者说明/Operit2暂停维护声明.md
│   ├── build.py                            # [已暂停维护] 历史打包脚本 → artifacts/故事桥接-continuous-2.3.5.toolpkg
│   └── tests/ & run_tests.sh               # 核心自动化回归测试套件（57 组活跃 Py + 可选 --legacy-operit 10 组 Node）
│
└── 开发者功能/                             # 统一开发文档、变更归档与离线工具（非 AI 数据源，不散落根目录）
    ├── 开发者说明/                          # 【本目录】完整工程开发者说明书体系（含 Operit2暂停维护声明.md 与 语音引擎升级方案/）
    ├── 修订日志/                            # 压缩归档日志
    └── 开发者工具/                          # 音频截取工具.html 与独立语音/事务验收脚本
```

### 运行时自动生成目录（均在 `.gitignore` 中排除）

| 目录/文件 | 归属模块 | 职责 | 能否清空？ |
|---|---|---|---|
| `.cache/fish_api_key.json` | `语音运行.py` | 玩家通过首页系统设定或 `/admin` 保存的本地 Fish API Key 缓存（`0600` 原子写入，受 `.gitignore` 与 `一键同步GitHub.py` 保护） | **用户私有密钥缓存**（可在网页清除，切勿提交到仓库） |
| `agy_worker_config.json` | `agy_story_worker.py` | Termux 独立 Worker 的本机运行配置与副模型独立 API Key（由 `agy_worker_config.example.json` 复制生成，受 `.gitignore` 保护） | **用户私有密钥配置**（仅存本机，严禁提交到仓库） |
| `.round-runtime/` | `round_runtime.py` / `story_service.py` / `interaction_runtime.py` | `lock`、`state.json` 幂等账本、`journal.json`、`reset-journal.json`、`save-epoch.json`、`interaction/` 全量演播归档与进度、`story/` 任务队列、交付/审计凭证与 `prefs.json`（含主/副模型无上限自定义系统级 Rule、`context_budget` 与 `tts_prewarm_paid` 偏好） | **日常切勿手清**（含超出近 16 幕的历史归档与在途事务）；`存档清理器.py` 重置新档自动保留 `prefs.json`；若仅拷贝 `存档/` 到新设备缺失此目录，服务可零 500 自动从 `存档/近期演播.json` 与 `save_state.json` 冷启恢复并单调续号 |
| `.scene-chat/` | `scene_chat.py` / `scene_world.py` | 独立实验场景 SQLite（`state.sqlite3`、`world/state.sqlite3`）与任务资料包 | 与正式存档隔离；新档重置时一并清理 |
| `txt文件/.story-reading/` | `story_reading.py` / `interaction_runtime.py` | 任务级原文提取与 `live.txt` / 索引缓存（v2 桥接模式自动跳过 ~170 KB `live.txt` 落盘，并由自动 GC 仅保留近 3 个任务目录） | 新档重置时自动清理 |
| `语音仓库/` | `语音运行.py` | `voice_repo.json` 用户长期收藏音色库（按需懒创建） | **用户资产，不可清空** |
| `日志/` | `injection_core.py` / `round_runtime.py` / `story_service.py` | 旧完整回合推演日志 `Round_<N>_<hash>.txt` 与 `story_error.log` | 历史/排障记录 |
| `vosi/` | `语音运行.py` | Edge-TTS 临时 mp3（合成后即时删除，启动时清 6h 以上残留） | 纯临时目录 |
| `.sync-backup/` | `一键同步GitHub.py` | 最近 5 次 GitHub 同步前备份（用于 `--rollback`） | 同步回滚备份 |

---

## 4. 五大核心工程设计原则

理解本代码库前，务必先掌握贯穿全部模块的五条架构铁律：

1. **单一事实来源（SSOT）与派生校验**：所有规则、事件参数、关系称谓、知识库条目、运行配置均有唯一权威源；任何派生视图（`关系称谓查询.jsonl`、指南中的 `【注册表生成表】`、`operit_worldbook_深渊天平.json`、运行时 Zone 0/1 编译结果）要么在运行期校验字节/SHA-256 一致，要么由确定性脚本单向生成，**绝不允许手工双源维护**。
2. **模型输出永远是数据，永非可执行代码或信任事实**：桥接插件把模型回复作为纯文本/JSON 数据回传服务端；服务端按白名单、长度硬顶、SHA-256 来源指纹、听众隔离和红线守卫逐项校验。流式预览只驻留服务端 RAM，在最终事务落盘前绝不成为正式事实。
3. **单一原子写者（Single-Writer + 2PC WAL）**：所有对正式存档（`存档/`、`data.json`、`tasks.json`、`interaction/*`）的变更必须通过 `RoundStore._locked()`（进程内 `RLock` + 跨进程 `fcntl.LOCK_EX`）与 `journal.json` 双阶段提交完成；`data.json` 永远最后发布，崩溃重启自动依据 `phase` 执行 Redo 或 Rollback。
4. **预扣托管（Escrow）与零白扣承诺**：提交行动先原子预扣体力并保存扣前记忆库 Base64 快照及指纹；取消、超时、校验失败或启动中断时原子退款；若存档在期间被外部篡改，则进入 `refund_pending` 拒绝猜测覆写。
5. **模型无关的零漂移前缀冻结与真差分传输（KV Cache 友好）**：v2.3 架构严格贯彻「动静分离」——Zone 0 冻结规则（含可选主模型自定义 Rule）与 Zone 1 仅保留当前在场核心人设及静态关系称谓（彻底剥离场外角色、会逐轮漂移的时钟/线索/动态称谓锁），并由桥接插件在 `registerSystemPromptComposeHook` 中先剥离 Operit 宿主自动塞入的 `AGENTS.md` 与工作区样板（同时保留必要工具声明），使同场景连续多轮的 `system` 前缀 SHA-256 保持 100% 恒定；所有动态状态（含 `offstage_references` 场外简报）均在 Zone 2 经指纹去重与 `delta_patch` 真差分发送；Stage 2 后台结算同步拆出独立缓存的静态 `stage2_system` Schema 与瘦身载荷，面向所有主流模型通用降低前缀重算与 Token 开销。

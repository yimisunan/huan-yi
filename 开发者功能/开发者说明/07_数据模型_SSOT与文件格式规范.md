# 07 · 数据模型、SSOT 与文件格式规范

> **非数据源声明**：本文件为开发者架构参考文档，严禁作为 AI 剧情运行时提示词或世界书注入。

---

## 1. 单一事实来源（SSOT）与派生视图依赖图

本项目以严格的 **SSOT + 运行期指纹/逐字核验** 杜绝「改一处漏三处」的规则分裂：

```mermaid
flowchart LR
    subgraph Sources["权威原源 (SSOT · 唯一允许手工编辑处)"]
        CFG["txt文件/互动运行配置.json\n(地点/别名/双轨体力/记忆预算)"]
        EVT["txt文件/事件注册表.json\n(6组 86个事件ID与算分参数)"]
        REL["txt文件/关系称谓库.json\n(7实体/12类型/13事实/17角色/4场合/5身份规则/3信念)"]
        KB["txt文件/知识库/*.json\n(4库 24条目 · ST-v1格式)"]
        SEC["txt文件/隐秘守卫注册表.json\n(4条暗线守卫 S01~S04 + 4人话量预算)"]
        RULES["txt文件/{场景交流规范,全局执行法典,\n一键注入指南}"]
    end

    subgraph Derived["派生视图 (由代码/脚本生成，运行期校验同步)"]
        GUIDE_TBL["一键注入指南.txt 内嵌 6 块【注册表生成表】"]
        REL_JSONL["txt文件/关系称谓查询.jsonl\n(42行 · relationship_query.py render)"]
        ZONES["story_compiler.py 内存编译产物\nZone 0 / Zone 1 / Zone 2 / Settlement Spec"]
    end

    EVT -->|"round_runtime._event_registry() 提交前强校验"| GUIDE_TBL
    EVT -->|"AST 校验 _event_tag/_event_param"| IC["injection_core.py"]
    EVT -->|"compile_event_catalog()"| ZONES
    REL -->|"relationship_query.py verify_view() 字节一致校验"| REL_JSONL
    REL -->|"compile_relationships() / guardrail_check()"| ZONES
    KB -->|"compile_characters() / compile_knowledge_rules()"| ZONES
    SEC -->|"compile_characters() 门控解锁 & 两级守卫"| ZONES
    SEC -->|"check_stage1_persona_and_secrets()"| RT
    RULES --> ZONES
    CFG -->|"唯一运行参数源"| RT["interaction_runtime / story_progression / story_service"]
```

### 修改权威源后的必做同步检查表

| 修改了哪个权威源 | 必须同步的派生文件与校验命令 |
|---|---|
| `txt文件/知识库/*.json` | 1) 保持 `系统标签类.json` 精简单源（8 条，无旧生成表/后端公式）与 `角色类.json`/`叙事判断.json` 一致<br>2) 跑 `test_story_compiler.py`（含静态前缀字数红线 `test_prompt_slimming_headroom_and_dynamic_shop_schema`）与 `test_persona_secret_guards.py` |
| `txt文件/隐秘守卫注册表.json` | 校验 `S01～S04` 的 `unlock_key` / `surface_cover` / `unlocked_branch` / `leak_patterns` / 沉浸话术及 4 人 `voice_budgets` 合法性，并跑 `test_persona_secret_guards.py` |
| `txt文件/关系称谓库.json` | 运行 `python3 relationship_query.py render > txt文件/关系称谓查询.jsonl` 后跑 `python3 relationship_query.py check` |
| `txt文件/事件注册表.json` | 如需保持手动 `一键注入指南.txt` 同步则更新其中 6 块 `【注册表生成表】`；正式互动直接由 `story_compiler.compile_event_catalog()` 读取注册表原源，并复检 `injection_core.py` AST 引用 |
| `txt文件/互动运行配置.json` | 校验 `story_progression.config()` 与 `interaction_runtime.location_aliases()` 合法性（尤其 `costs`/`intimate_continuation_costs`/`maximum`/`minimum_action`/`memory`/`shop`/`intel`/`passive`/`director` 键集不可缺） |
| `txt文件/世界变故库.json` | 通过 `story_progression.load_world_beats()` 校验结构与客观外部变故条款（零 AI 禁用套词、不越权代打、不泄密 K01），并跑 `test_living_director_v2.py` 与 `test_adult_systems_v3.py` |
| `txt文件/系统商城目录.json` | 通过 `story_progression.load_shop_catalog()` 校验价格档位区间、唯一 `SHOP-NNN`、`system_effect` 白名单及禁篡改时效红线，并跑 `test_task_shop.py` |
| `txt文件/商业情报目录.json` | 通过 `story_progression.load_intel_catalog()` 校验唯一 `INTEL-NNN`、`min_biz`、`min_su_ab_contacts`、`leverage_min_biz` 与目标 `effects` 合法性，并跑 `test_phase_ab_linkage.py` |

---

## 2. 权威配置文件 JSON Schema 详表

### 2.1 `txt文件/互动运行配置.json`
```json
{
  "version": 2,
  "locations": ["徐家主宅", "市中心顶层公寓", "大学", "工作室", "公司"],
  "resource": {
    "status": "active", "version": 2, "scheme": "fixed_tiers",
    "attribute": "体力",
    "costs": {"A": 2, "B": 5, "C": 8},
    "intimate_continuation_costs": {"A": 1, "B": 2, "C": 3},
    "intimate_stamina_floor": 10,
    "vigor_maximum": 100,
    "vigor_min_floor_guard": 15,
    "vigor_costs": {"A": 2, "B": 4, "C": 7, "release": 12},
    "hourly_stamina_recovery": {"base": 4, "vitality_pacing": 6, "max_per_step": 24, "vitality_pacing_max_per_step": 30},
    "custom_reserve": 8, "maximum": 100, "minimum_action": 2,
    "item_recovery_percent": 100,
    "recovery_cycle": "between_completed_overnight_sleeps",
    "overnight": "restore_to_maximum"
  },
  "progression": {
    "clock": "game_day_and_HH:MM",
    "close_memory": "cross_midnight_or_final_stamina_below_2",
    "actions": "accepted_paid_story_actions",
    "legacy_timers": "...", "stage_threshold": null, "game_minutes": null
  },
  "secret_disclosure": {"status": "pending", "rule": "..."},
  "memory": {
    "fact_chars": 160, "round_chars": 600, "l2_chars": 240, "l3_chars": 600,
    "l4_chars": 900, "context_chars": 6000, "history_turns": 6,
    "history_chars": 12000, "index_entries": 24
  },
  "location_aliases": {
    "家": "徐家主宅", "家里": "徐家主宅", "家中": "徐家主宅",
    "主宅": "徐家主宅", "徐家": "徐家主宅", "公寓": "市中心顶层公寓",
    "画室": "工作室", "校外画室": "工作室", "念薇画室": "工作室"
  },
  "shop": {
    "status": "active",
    "catalog": "txt文件/系统商城目录.json",
    "cost_stamina": 0
  },
  "intel": {
    "status": "active",
    "catalog": "txt文件/商业情报目录.json",
    "leverage_min_biz": 60,
    "cost_stamina": 0
  },
  "passive": {
    "status": "active",
    "cost_stamina": 0,
    "costs": {"1": 20, "2": 50, "3": 90, "4": 150}
  },
  "director": {
    "status": "active",
    "catalog": "txt文件/世界变故库.json",
    "base_prob": 0.08, "max_prob": 0.85,
    "stagnation_curve": [0.0, 0.07, 0.16, 0.28, 0.44, 0.62],
    "global_cooldown": 1, "soft_cooldown_penalty": 0.25,
    "tier_weights": {"tier1": 50, "tier2": 38, "tier3": 12},
    "scene_exit_threshold": 3,
    "track_weights": {"thread_spark": 45, "offstage_clock": 30, "preset_beat": 25},
    "max_active_threads": 5, "max_thread_age": 12,
    "channel_cooldown_window": 4, "motif_cooldown_window": 4,
    "heroine_spark_ratio": 0.45, "rare_gate_spark_ratio": 0.15, "clock_tick_interval": 3
  }
}
```

### 2.2 `txt文件/事件注册表.json`（6 组 88 条）
- 顶层：`{"version": 1, "groups": {<group>: [EventEntry, ...]}}`。
- 6 个事件组规模：`shame_events` (20，含 `SHAME_03` 好感联动、`SHAME_10` 确诊怀孕 `-30` 且锁顶 `<=35`、`SHAME_19` `心理破冰_暧昧试探`、`SHAME_20` `意外撞破_私密自渎`) · `depravity_events` (10，含 `DEPRAVITY_07/08/09` 渐进堕落与 `DEPRAVITY_10` `堕落_私密自渎`) · `ds_events` (18，含 `DS_05` 高潮回落、`DS_12` `恢复_小憩` `+15`、`DS_17` 绝顶体力扣减与 `DS_18` `自慰_暗中纾解`) · `affection_events` (14，含 `AFFECTION_10/11` 60+ 非越界成长、`AFFECTION_12` `欲拒还迎_嘴硬心软`、`AFFECTION_13` `尊重边界_修复`［仅引擎派生，不进白名单］、`AFFECTION_14` `明确应允`［同意信号不计分］，且 `v2` 白名单过滤引擎派生 `AFFECTION_07`) · **`host_events` (16**，含动态正则模板 `HOST_12: 兑换道具_X` 与新增 **`HOST_16: 情欲操控_温水攻心`** `+5分/+3经`) · `vigilance_events` (10)。
- 单条目固定 7 键：`id` (`^[A-Z]+_[0-9]{2}$`)、`tag`、`parameters`（具名数值字典）、`parameter_usage`（同键用途说明）、`description`、`pattern`（`null` 或模板正则）、`shared_parameters`（禁止循环或多级转引）。

### 2.3 `txt文件/关系称谓库.json` 与 `关系称谓查询.jsonl`
- 原库精确 8 键：`version: 1`、`entities`（`{short, status: "active"|"deceased"|"category"}`）、`types`（`{layer: "blood"|"social"|"legal", roles: []|[r1,r2]}`）、`facts`（`{type, subject, object, known_by: "*"|[entity...], text}`，同层无序实体对禁止重复或反向双写）、`roles`（`{label, self:{formal,relaxed,business,intimate}, address:{formal,relaxed,business,intimate}}`）、`title_rules`（支持可选 `target: "self" | "address"` 精准指定合入自称或称呼候选）、`beliefs`（`{holder, text}`）、`selection`（`{optional: true, rule}`）。
- 当前数据基线：7 个实体（5 活跃：沈知韫/苏婉青/徐念薇/徐承邺/徐志北；1 已故：徐家亡父；1 类别：次要NPC）、12 条公开事实 `R01–R12` + 1 条私有绝密 `K01`（`known_by: ["沈知韫", "徐志北"]`，瑞士不可撤销遗嘱与 21 岁资质审核底盘）、**5 条身份称谓规则**（`次要NPC → 苏婉青`：`少奶奶`/`苏女士`；`→ 沈知韫`：`沈董`/`董事长`；`→ 徐念薇`：`徐小姐`/`二小姐`；`→ 徐承邺`：`大少爷`/`徐总`/`徐先生`；`→ 徐志北`：`二少爷`/`徐少爷`/`徐先生`）、3 条信念 `B01–B03`，以及针对三女主私密失防语境的 `intimate` 场合专属称谓表。`relationship_query.py` 内置 `ELDER_ROLES` 与 `SENIOR_ADDRESS_ROLES`（纳入养姐/养兄/嫂子），常规场合自动剔除尊长及 `次要NPC` 直呼简称，常规自称仅晚辈面向长辈附带简称，`intimate` 场合保留显式失防称谓且仅对独处/失守的特定对象单独生效。
- 派生 `关系称谓查询.jsonl` 共 **42 行**：第 1 行为含 `source.sha256` 与 `resolver.sha256` 的元数据头；第 2–37 行为 36 条 `lore.称谓.<speaker>.<listener|未明确>`；第 38–42 行为 5 条 `lore.知情.<person>`。

### 2.4 `txt文件/知识库/*.json`（4 库 24 条，ST-v1 格式）
- 容器结构：`{version: 1, type: "lorebook", data: {id, name, description, enabled, entries: [...]}}`。
- 每条固定 13 键：`id`, `name`, `content`, `keywords[]`, `useRegex`, `caseSensitive`, `constantActive`, `enabled`, `priority`, `scanDepth`, `position`, `role`, `injectDepth`。
- 索引 key 通过正文内 `※索引key※ <prefix>.<name>` 声明（缺标时回退 `name.split('（', 1)[0]`）。共 **8 条 `constantActive: true`**（`lore.命名锁`, `lore.驻地`, `narrative.pace`, `narrative.sensory`, `narrative.dialogue_tts`, `sys.breakout`, `sys.task`, `char.徐志北`）+ **16 条按需/门控条目**（含双通道门控条目 `narrative.intimate` 与 `narrative.vigilance`）。
- **人物与世界观定基（情色/官能体验为主、商战逻辑为辅）**：年龄与身份基线锁定为 `沈知韫 40 岁（外貌 28–29，代掌集团女董事长，16 岁识徐父、20 岁生志北、26 岁丧夫、28 岁代掌并收养 13 岁承邺与 11 岁念薇作挡箭牌，外冷强控内护犊且暗中反制苏婉青）`、`徐志北 20 岁（大学生，距 21 岁瑞士遗嘱资质审核剩一年，8 岁起遭十二年冷落、藏锋示弱，每轮行动仍严格归属玩家主权）`、`徐承邺 25 岁（搬离主宅在外资本围剿逼宫的被蒙蔽野心家，低警觉期不抢戏）`、`苏婉青 24 岁（独居顶层公寓 + 按夫遥控高频回主宅稳住婆婆的双场地清醒聪慧眼线）`、`徐念薇 23 岁（长志北三岁、美院硕士/独立画家，最先察觉志北藏锋与苏婉青眼线身份的沉默观察者）`；三位女主发型与穿搭与 `txt文件/image/{沈知韫,苏婉青,徐念薇}/{into,fullbody,fullbody2}.png` 严格图文对齐（含沈知韫白七分袖深V衬衫+黑开叉短裙+黑漆皮红底尖头高跟鞋、徐念薇蝴蝶结高扎半马尾长发与画室方领泡泡袖长裙、苏婉青白镂空开衫与米白蝴蝶结凉拖）。

### 2.5 `txt文件/系统商城目录.json`（双轨 4 阶 3 类 44 件商品 + 全 8 槽衣饰 + 体能法则 + 动态货架）
- 顶层：`{"version": 1, "tiers": {"low"|"mid"|"high": {"label", "min_price", "max_price"}}, "categories": {"sensual"|"covert"|"daily": {"label"}}, "items": [ShopItem, ...]}`，按 `shelf` 拆分为 `abyss`（深渊秘库 31 件，含 `SHOP-011/012` 升级、`SHOP-030`～`037` 情趣/支配衣饰、`SHOP-039 无形承欢薄茧`、`SHOP-040 墨玉养息扳指` / `SHOP-041 玄金龙息秘录` / `SHOP-044 玄玉调息吊坠` 宿主体能法则及 `SHOP-043 隐纹温感耳骨扣`）与 `concierge`（私人买手 13 件，含 `SHOP-028/029` 端庄鞋袜手套、`SHOP-038 深渊调息秘露` 与 `SHOP-042 玫瑰红参温养凝露`）。
- 单商品固定键：`id`（`^SHOP-\d+$` / 动态 `^DYN-\d+$`）、`name`、`shelf`、`grade`（`T1: 4–20`、`T2: 22–48`、`T3: 55–95`、`T4: 110–180`）、`tier`（`low: 1–20`、`mid: 21–48`、`high: 49–999999`，缺省由 `grade` 自动推导）、`price`、`type`、`desc`、`duration`、`expire_rule`、`system_effect`（`""` / `host_stamina:<正整数>` / `host_cap:stamina:<1-50>[:<说明>]` / `host_endure:<L1|L2|L3>:<说明>` / `host_vital:<1-50>:<L1|L2|L3>:<说明>` / **7 段式自描述 `buff:<名>:<1-4>:<L1|L2|L3>:<domain>:<scope>:<说明>`**（静态目录 17 件 `buff:` 商品与自定义工坊/融合产物全量对齐；`domain ∈ {sensual,physiology,medical,stealth,proxy,mental}`、`scope ∈ {actor,host,zone}`） / `aura:<名>:<L1|L2>:<说明>` / `deploy_device:<camera|camera_pro|audio|aroma>`）、`giftable`（布尔）、`max_per_save`（`null` 或正整数）；可选字段 `daily_limit`（`null` 或 `1..10` 每日限购补货，`SHOP-022/026/027/038/039/042` 启用）、`category`（`sensual`/`covert`/`daily`）、`usage_mode`（`gift`/`consumable_host`/`consumable_target`/`reusable_tool`/`deployable_device`）、`pack_qty`（单次兑换入囊件数）、`preferred_by`（女主偏好名单子集）、`unlock_req`（4 轴 `{min_biz, min_any_affection, min_max_depravity, min_charm, mode}` 叠加门槛）、可选 `buff_modifier` / `buff_washable`（定制/融合特化继承，受 `_BUFF_MODIFIER_MIN_GRADE` 与 `_CONSUMABLE_ONLY_MODIFIERS` 强校验防绕过）、**`wardrobe`**（可选 8 槽服装元数据 `{slot, occupies[], layer, boldness(1..4), concealable, linked_zone, traits[], sensory_tags[], public_ok, wear_prompt_hint}`）。
- **硬红线与动态货架规范化**：`story_progression.load_shop_catalog()`、`apply_scene_shop_adds()` 与 `_validate_custom_shop_forge_output()` 强制禁止篡改时效与直接数值修改器；对合法声明 `host_cap`/`host_endure`/`host_vital` 的宿主体能法则器物按品级硬夹紧（`T2≤cap+10/L1`、`T3≤cap+20/L2/vital 15+L1`、`T4≤cap+35/L3/vital 35+L2`，总上限封顶 `200`，强锁 `reusable_tool` + `giftable=false` + 目标 `徐志北`），同时仍用 `SHOP_FORBIDDEN_DYN_NON_VITAL_RE` 严禁一切非体能面板数值作弊词（校验 `name+desc` 前先剥离否定子句）；所有 `DYN-*` 动态商品由 `save_store.normalize_dynamic_shop_item()` 统一规范落盘（补齐 `shelf`/`grade_label`/`max_per_save`/`source`/`query`/`tactical_tip`/`wardrobe`）。动态货架新增上限为 `SHOP_DYNAMIC_LIMIT (30)`：满架新增需服务端校验 `confirmed_eviction_ids` 后方可移出队首，旧档若已超 30 件则原样无损加载不静默裁剪；剧情内进货建议先入 `shop.pending_restock_proposals`（上限 12 条，队满明确提示且保留既有队列）待玩家确认。

### 2.6 `txt文件/商业情报目录.json`（3 条一次性商业情报）
- 顶层：`{"version": 1, "leverage_min_biz": 60, "items": [IntelItem, ...]}`。
- 单情报固定键：`id`（`^INTEL-\d+$`：`INTEL-001` 深圳账目异常 / `INTEL-002` 苏婉青眼线身份 / `INTEL-003` 徐承邺收购盲区）、`name`、`min_biz`（`10/30/60`）、`min_su_ab_contacts`（`0/3/0`）、`desc`、`effect_summary`（含 60+ 商业杠杆展开 3 次越界护盾——解锁 `biz_mastery` 商战统御后增至 4 次——与非目击警惕压制说明）、`effects`（按目标角色映射 `{attr, delta}` 或 `{host_bonus: {积分, 经验值, 商业嗅觉}}`）。

### 2.7 `txt文件/世界变故库.json`（v2.2 · 活体世界导演统一数据源）
- 顶层：`{"version": 2, "channels": {...}, "spark_matrix": {...}, "sensual_spark_matrix": {...}, "offstage_clocks": {...}, "beats": [WorldBeat, ...]}`。
- `channels`（8 类规范媒介通道）：`phone_msg`、`door_visit`、`object_trace`、`sensory_slip`、`third_party`、`schedule_clash`、`conversation_twist`、`offstage_ripple`。
- `spark_matrix` & `sensual_spark_matrix`：25×25 常规生活张力火花矩阵 + 分阶段专属私密情欲张力火花矩阵（含初防安全子集 `early_actions`/`early_textures` 供新档在 Track 1 安全直通 `heroine_spark`），配 `moves.soft`（6 条）与 `moves.hard`（5 条）。
- `offstage_clocks`：4 条角色暗钟（`CLK_XCY` / `CLK_SZY` / `CLK_XNW` / `CLK_SWQ`），每条含 `owner`、`max_segments=4`、`soft_at=3`、`k01_guard` 与 2～3 个循环阶段 `phases[{label, channel_hint, soft_omen, hard_landing, mid_deep_omen, mid_deep_landing}]`（`early` 用克制权争文案，`mid`/`deep` 自动切换禁忌/查岗/独占/背德双相演化文案）。
- `beats`（**203 条**精选支点事件，含常规支点 + 5 条 NPC 自主作为事件 + 1 条 `covert_risk` 装置风控 + **15 条 `category: "sensual_hook"` 感官契机** + **150 条 `category: "erotic_accident"` 四阶香艳突发意外**，覆盖全部色情属性、隐藏态与修罗场、暗箱怨怼与带怨沉沦、三女主 `SEED_KS_RETURN_*` 珍藏归还惊魂及 Buff/奇物门控变故，全部地名均属于 5 个规范开放地点）：单条含 `id`、`tier`（`tier1`–`tier4`）、`category`、`motif`（全部女主事件具备主题防复读标签）、`channel`、`locations[]`、`required_cast[]`、`time_slots[]`、`min_vigilance`、`min_biz`、可选 `min_charm` / `min_passive` / `min_inter_heroine` / `min_resentment` / `max_resentment` / `requires_hormone_phase` / `requires_tipsy` / `requires_visible_trace` / `requires_coy_dissonance` / `requires_recover_window` / `requires_chengye_abroad` / `requires_buff_modifier` / `requires_wardrobe_trait`（由 `roll_director_beat()` 强制过滤）、可选生理门控与 `requires_door_catch` 防瞬移字段、`weight`、`cooldown`、`once`、`seed_to_add`、`requires_seed`、`objective_event`。

### 2.8 `txt文件/隐秘守卫注册表.json` 与运行时纠偏缓冲（全员暗线隔离与话量预算 SSOT）
- **权威文件**：`txt文件/隐秘守卫注册表.json`（`version: 1`），由 `story_compiler.load_secret_guard_registry()` 按 `(mtime_ns, size)` 线程安全热缓存加载：
  - `secrets`（4 条全员暗线条目，按 ID 键控）：`S01_SU_SPY`（苏婉青，共持者徐承邺/沈知韫，`unlock_key: "INTEL-002"`）、`S02_SHEN_LEDGER`（沈知韫，`unlock_key: "INTEL-001"`）、`S03_XU_PAINTING`（徐念薇，`unlock_key: "SECRET-XNW-PAINTING"`）、`S04_CHENGYE_MERGER`（徐承邺，`unlock_key: "INTEL-003"`）。
  - 单条结构：`owner`、`co_holders[]`、`unlock_key`、`severity`（`"review"`）、`surface_cover`（未解锁时注入 Zone 1 的正面掩护描写，零含敏感词防「粉红大象效应」）、`unlocked_branch`（解锁后注入 Zone 1 的显式摊牌态描写）、`leak_patterns[]`（两级守卫硬级正则集）、`immersive_title` / `immersive_summary`（前端 `#stageCurtain.is-review` 沉浸裁决文案）、`correction_hint`（一次性纠偏提示）。
  - `voice_budgets`（4 位主要角色 `苏婉青/徐念薇/沈知韫/徐承邺`）：单条含 `style` 与 `daily_hint`，供编译期 `Zone 1` 与运行时软级监测共用。
- **一次性纠偏运行时缓冲**：`.round-runtime/story/persona-correction.json`（受 `.gitignore` 忽略，由 `story_service.save_persona_correction()` / `pop_persona_correction()` 管理）。玩家在 `awaiting_review` 裁决窗选择「沿用本段，下幕自然收束」（`accept_with_correction`）或策略切为 `soft_only` 时，写入 `{hints[], reasons[], created_at}`；下一幕取料 `POST /worker/<id>/material` 注入 `Zone 2` 末尾后立即消费删除（不污染 `Zone 0/1` KV 前缀）。

---

## 3. 运行时快照与正式存档文件格式

### 3.1 `data.json`（前端展示与运行态快照）
`data.json` 由 `RoundStore` 每回合**最后覆写**，AI 与维护脚本绝不手写。正式互动（schema v3）落盘结构：
```json
{
  "round": 1,
  "sceneTitle": "徐家主宅",
  "storyNodes": [
    {"type": "narration", "text": "..."},
    {"type": "dialogue", "speaker": "沈知韫", "text": "..."}
  ],
  "presence": {
    "沈知韫": {"location": "徐家主宅", "reason": "周末居家主持家宴"},
    "徐念薇": {"location": "徐家主宅", "reason": "周日在家"},
    "苏婉青": {"location": "徐家主宅", "reason": "周日家庭午餐窗回主宅陪餐"},
    "徐志北": {"location": "徐家主宅", "reason": "在餐厅落座"}
  },
  "state_version": 1,
  "request_id": "prologue-...",
  "options_text": "",
  "prologue": {"request_id": "...", "scenario_id": "zhiyun_sunday_noon", "weekday": "周日", "title": "..."},
  "interaction": {"count": 1, "actions": 0, "last_sequence": 1, "segment_id": "prologue-..."},
  "story_runtime": {
    "version": 1, "clock": {"day": 1, "time": "11:50"},
    "memory_round": 1, "last_closed": 0, "phase": "ready",
    "item_recovered": 0, "action_index": 0, "closed_by": ""
  },
  "last_settlement": { "...": "最近一笔结算变动回执（含 weekday/schedule_moves/leverage_triggered/intel_consumed）" }
}
```

### 3.2 新档结构、档槽和单向视图

`save_store.py` 对 `save_state.json` 使用整数版本 **5**（`SAVE_SCHEMA_VERSION = 5`），对 `memory_store.json` 使用整数版本 **4**（`MEMORY_SCHEMA_VERSION = 4`），对 `phone_store.json` 使用整数版本 **1**（`PHONE_SCHEMA_VERSION = 1`）。任务的 `schema_version` 独立于这三个版本。存档文件版本不匹配时，`require_schema()` 抛出 `IncompatibleSaveVersionError` 并保留原始文件。禁止通过修改版本号绕过校验。

**`存档/save_state.json`（v5）** 保存 `panels`、`presence`、`runtime`、`npc_mind`、`director`（`normalize_state()` 对全部 18 个导演字段实施严格类型与上下限校验，阻断非可迭代损坏 JSON 崩溃）、交易状态和正式机制记录。维护时按下表检查字段的来源（表中提及的历史扩展字段均已在 v5 中统一拉齐保留）。

| 字段 | 记录与读取约束 |
|---|---|
| `intimate.host_phys` 与三女主体力五段/软瘫派生态 | `host_phys` 保存宿主 `desire`/`climax`/`vigor`/`refractory`/`release_count`/`session_releases`/`edging_streak`；女主体力五段、亲密/余温「情欲软瘫态（`pleasure_languor`）」、高耐力持久支配（`vigor>=75`）、不应期侍奉重燃、动态 `gate_hint['体力段']` 与声演 `stamina_cues` 均由既有字段实时派生，**不抬 `SAVE_SCHEMA_VERSION`（仍 4）**。 |
| `intimate.control`、`mechanics.charm_scene_used` 与商战/魅力派生态 | `intimate.control` 保存三女主权力天平（`-100..+100`，初始 `-60/-35/-15`），`mechanics.charm_scene_used` 追踪同场 `HOST_16` 冷却；`Zone 2` 五阶主导格局与公开 `-25` 双面反差、5 档具象魅力、去数字商业特权、`scale_wager` 双向胜率/押注反哺（单拍 `wager_verdict` 与集群 `wager_verdicts` 随 WAL `audit` 传递）、动态 `gate_hint['天平段']`/`host_gate_hint` 及声演 `control_cues` 均复用既有字段，**不抬 `SAVE_SCHEMA_VERSION`（仍 4）**。 |
| `intimate.body_dev`、`body_feedback`、`cue_sources` | 按人物和部位区分熟练度（`0–100` · `Lv.0–3`）、反馈原话与记忆来源。撤回状态优先于历史推荐，`body_cues` 只保留有来源的项；全身敏感共鸣（`>=3` 区 `Lv.2+` 或天赋敏区+`core` 双 `Lv.3`）、`wardrobe.linked_zone` 织物增敏及 `Zone 2` 五区四阶文学演播均实时派生（不抬 Schema 版本仍 v4）；`save_store.BODY_ZONE_LABELS` 仅用于账单/档案视图，主模型上下文一律经 `_BODY_ZONE_PROSE_LABELS` 自然解剖词渲染。 |
| `buffs.host`、`actors`、`zones` 与 `just_expired_buffs` | 分别保存宿主、人物、区域效果及上轮刚消退状态（均 Schema v4 零升级兼容）。按 `effect_id` 归类，同类效果仍保留各自的来源、覆盖条件和剩余时长。`normalize_buff_entry()` 保留特化 `modifier` 白名单（`sensory` 下的 `blindfold`/`wine`/`remote_vibe`/`restraint`/`aphrodisiac_potent`/`sensory_lock`/`micro_tease`，以及 `invisible_cocoon`/`scare_remedy`/`mist_rewind`）与暗料赠礼标记 `covert_source`；`just_expired_buffs` 保留 `modifier` 与 `reason`（`natural`/`overnight`/`washed`），`items` 可选保留 `buff_modifier`/`buff_washable` 供融合与定制继承，`mechanics.host_law_vigor_day` 记录宿主法则每日调息回耐日戳，均不抬 Schema 版本。 |
| `mechanics.passive_events`、`host_opportunities`、`visits` | 分别登记被动使用依据、材料核验和人物回访。只按白名单保留有效记录，界面从中推导可用提议。 |
| `mechanics.achievements`、`specializations`、`abyss_temper`、`spycam_evidence`、`spycam_clues` | 成就以编号、人物和目标去重。专精区分已拥有、当前装备、试用、场内锁定与当拍托管标记 `trial_committed_turn`（`reserve()` 锁定 `used=True` 防双押同时挂 `trial_committed_turn=True` 让当拍完整兑现收益，`settle_growth()` 清除、取消退款同时清除；快连拍另由 `scene_cluster.provisional_trial_spec_used` 封堵连拍白嫖）。`abyss_temper`（Schema v4 兼容清洗）记录 EXP 深渊淬炼的 `focus_wager_ready`、`zone_imprint`（按女主 3 回合余颤，跨夜清零）与 `spec_refreshed_day`（禁止复活无权 `trial`）。`spycam_evidence`（Schema v4 兼容清洗）持久化远程暗镜/窃听撞破自渎沉淀的把柄留证（区分 `video`/`audio` 通道），留待同室面对面出示时引爆完整 `SHAME_20`；`spycam_clues`（上限 12 条，v5 兼容清洗）保存 Stage 2 实证核验后的暗镜商业/眼线线索并解锁 `host_opportunities['intel']`，情报入库后同步回写 `claimed=True`。100% 暴露没收的装置转入 `items.history` 并置 `signal_live=False`/`status='已没收'`/`seized_clock`/`seized_reason`；`arrivals.move_locks` 为稀疏可选键（空态不落键兼容旧档），用于 120 分钟锁定 `npc_moves` 场外调动不被静态日程覆写。 |
| `mechanics.item_budget_level` | 道具恢复额度扩容档位（`0..20`，旧档缺省归一为 `0`，旧高位 `>20` 夹紧至 `20` 仍满顶 `500` 零倒扣）。`story_progression.item_budget_cap()` / `item_budget_next()` / `item_budget_milestones()` 据此推导上限（`100→500`）、下一档价格（总耗 `5,310` 分）与 Lv.3/6/10 耐力续航红利；上限本身不落盘。 |
| `mechanics.settlement_policy` | 统一现代结算策略固定为 `'v2'`：旧档缺字段或残留 `'v1'` 在 `normalize_state()` 自动无损升级为 `'v2'`，历史 `v1` 分支、`settlement_shadow.py`、`sync_txt_drift` 死形参、`_LEGACY_MEMORY_KEYS` 与空函数 `update_npc_roster()` 已移除；运行时导演/情报/回响/计数器热路径全面直读 JSON-SSOT。 |
| `mechanics.just_first_triggered` | 生涯首破一次性过渡标记（Schema v4 兼容清洗，旧档缺省补 `{}`，仅保留 `HEROINES` 下合法键 `内射 / C_深度 / C_重度`）：由 `apply_story_events()` 在首次触发时同步写入，供下一拍 Stage 1 `Zone 2` 注入三女主差异化初破余震，次轮付费行动结算自动清零。 |
| `npc_mind[*]`（`aff_hist`、`recover_left`、`mood_ttl`、`preoccupation`、`pending`）与 `micro_states` | 暗箱心理与三微态实时记录（仅三女主，**不抬 `SAVE_SCHEMA_VERSION`（仍 4）**）：`aff_hist` 保留末 3 条 `{round, delta, tags}`（`round > 0`、`delta` 夹 ±20、`tags ≤6`）；`recover_left` 0–2（跨夜衰减 `-1`）；`mood_ttl` 离场保活、仅在场或跨夜衰减且高张力自动兜底生成心绪；`preoccupation` 清洗上限扩至 `64` 字；`pending['空间']` 随跨夜/转场自动清理并兼容自然中文修复；`micro_states`（`confusion_debt` 2 轮受 C 烈度翻转为 `residual_tension`、`residual_tension` 1 轮、`momentary_ease` 1 轮）由 `advance_npc_mind()` 确定性复活并与 `lifecycle.micro` 同步维护；`ir.view()` 严禁直出原始 `npc_mind[*].resentment`，改为只读投影 `greeting_stages` 与脱敏零数字 `mind_cues`。 |
| `intimate.session_intimate_aff` | 单场亲密绝顶依恋好感已获计数（三女主各 `0..3`，退出亲密态/切地点/过夜清零；旧档缺省由 `normalize_state()` 补零，**不抬 `SAVE_SCHEMA_VERSION`（仍 4）**）。由 `advance_intimate_state()` 7.15 节读写，防止单场无限刷好感；招牌敏感带跨级一次性 `+2` 另存于 `mechanics.first_triggers[h]`（键 `aff_sig:{zone}:{lv}`）。 |
| `mechanics.depravity_unlocked_caps`、`just_unlocked_depravity_caps` | 三女主堕落阶梯锁上限（默认 `30`，合法枚举 `30/60/90/100`）与一次性破锁过渡标记（仅存合法 `(from, to) ∈ {(30,60),(60,90),(90,100)}`；旧档缺省在 `normalize_state()` 归一为 `{}`，**不抬 `SAVE_SCHEMA_VERSION`（仍 4）**）。由 `apply_story_events()` 在单次 WAL 写入内原子更新，`just_unlocked_depravity_caps` 供下一拍 Stage 1 `Zone 2` 注入一次性破锁余震并在次轮付费行动结算后自动清零。 |
| `mechanics.shame19_last_action` | 三女主 `SHAME_19（心理破冰_暧昧试探）` 上次生效的 `action_index` 冷却表（仅保留 `HEROINES` 内非负整数；旧档缺省由 `normalize_state()` 归一为 `{}`，**不抬 `SAVE_SCHEMA_VERSION`（仍 4）**）。由 `apply_story_events()` 在单次 WAL 写入内同步落盘，`process_shame_system()` 据此执行同角色 1 轮冷却，`story_compiler.build_gate_hint()` 据此动态透出纯中文 `破冰`（`可用 / 冷却 / 超窗`）。 |
| `intimate.climax_held_targets`、`intimate.synced_afterglow` | 99% 临界寸止悬停名单（仅保留 `HEROINES` 去重，退出亲密/切场/过夜由 `advance_intimate_state()` 与 `normalize_state()` 自动清空）及双人同频绝顶 2 轮「同频余韵」倒计时（三女主各 `0..2`，过夜清零；旧档缺省补 `[]` / 全 `0`，**不抬 `SAVE_SCHEMA_VERSION`（仍 4）**）。供 `story_compiler`（`Zone 2` 寸止崩溃锚/同频余韵、`gate_hint` `悬停`）、`scale_wager`（99% 临界压线）、`relation_options`（`edge_release_push`）、`voice_director`（`orgasm_cues`）及前端 `#intimateConsoleDeck` / `hapticCue('edge')` 统一消费。 |
| `mechanics.physiology_seed`、`physiology_history`、`pregnancy_latent_until` | 保存重放所需的种子、事件顺序和潜伏日期。事件发生、检测、谁已知情与可逆险孕善后（`kind='resolve'`，不抬 Schema 仍 v4）各自记录；`physiology_status()` 与 `advance_physiology()` 经 `_active_physiology_rows()` 仅统计最新一条 `resolve` 之后的活跃周期，禁止将整张时间轴或潜伏倒计时交给角色；`interaction_runtime.view()` 另从既有字段只读派生 `imprint_tier`、`cocoon_active` 与 `scare_resolved_count`。 |
| `intimate.wardrobe[h].owned[*]`、`intimate.daily_outfit[h]` | 单女主衣橱新增上限 48 件（旧档超限原样保留不截断），同名异 `id`/`source_item_id` 保持独立，已退役珍藏不复活；单件保存 `followup`（收下/穿过/约定/反应状态）；`daily_outfit` 记录 `applied_day`、当日候选及单个 `pending_wear`（仅作下次更衣候选提示，不替代穿戴同意）。 |
| `intimate.public_mask[h]`、`intimate.withdrawal_tracker[h]`、`intimate.keepsakes`、`intimate.last_ks_revealed`、`intimate.traces`、`director.keepsake_return_seeds` | Schema v4 零升级兼容扩展：`public_mask[h]` 新增可选 `aftermath_ttl (1..2)` 支持离房隔拍重逢稳定挂载；`withdrawal_tracker[h]` 扩展 `source in ('call', 'knock')`（`0..2` 轮，缺 `source` 归零兼容 `P09`）；`keepsakes` 活跃上限 `KEEPSAKE_ACTIVE_LIMIT = 24`（`unseal` 解封同样硬校验上限，读档不再静默截断），偷取定制衣饰时原子拆离至 `source_wardrobe_item`，`return_secret` 原样归还衣橱并将一次性归还悬念 `SEED_KS_RETURN_<CODE>` 写入独立队列 `director.keepsake_return_seeds`（不与 3 槽常规 `pending_seeds` 互挤）；`last_ks_revealed` 记录当拍自由文本珍藏揭露失主名单供 `voice_director` 触发 `keepsake_confront`；`traces` 经 `normalize_trace_kind()` 规范归类（`体液残留` 独立保留不误归 `精液残痕`）；徐承邺位置统一经 `save_store.effective_npc_location(state, '徐承邺')` 解析，绝不污染 `DEFAULT_PRESENCE`。 |
| `shop.dynamic_catalog`、`shop.pending_restock_proposals`、`shop.daily_redeemed`、`shop.concierge_services`、`.round-runtime/shop-undo.json` | 动态货架新增上限 30 件（旧档超限无损保留，满架移出须核对 `confirmed_eviction_ids`）；`pending_restock_proposals` 最多保留 12 条待上架提案；`daily_redeemed` 记录按游戏日重置的 6 款高频耗材限购计数并随 `shop_undo` 原子回滚；`concierge_services` 记录每日黑卡私享调度次数、`active_clear_room` 与 `pending_parcel`；活跃道具可选 `paid_price` 供 35% 拆解回收防刷分校验；`.round-runtime/shop-undo.json` 与购买同进 `RoundStore` 2PC WAL，拆解回收时自动失效防套利。 |


- **`存档/memory_store.json`（v4 三轨 + 卷级总纲结构化记忆真相）**：
  - `version: 4`、`prologue_active`、`next_anchor_seq` / `next_episode_seq` / `next_chronicle_seq` / `next_era_seq`；
  - `anchors`（上限 60）与 `resolved_anchors`（上限 40）：单条含 `id`/`kind`/`importance`/`pinned`（高价值确定性里程碑/秘密永久豁免淘汰）/`last_recalled_round`/`day`/`topic_key`（不同非空 `topic_key` 严禁模糊文本去重误吞）/`keywords`（零依赖自动提取 2～6 核心检索词元）/`entities`/`known_by`/`status`（`active` / `resolved` / `superseded`）/`superseded_by`/`text`；支持 `anchor_ops` 的 `add`/`supersede`/`update`/`share`/`resolve`，以及后端权威 `trusted_known_by=True` 保留盲视女主自身锚点知情权（仍受 K01 遗嘱锁守卫）；`settle_wardrobe_followups` 与 `record_body_feedback` 锚点合入当轮单次 `record_memory_turn()` 提交；单日同人 `milestone <= 3` 安全阀严保 `pinned=True` 与不同 `topic_key` 不误合并；
  - `episodes`（热窗 24，硬上限 32）+ `pending_buffer`（满 4 条/360 字或地点/知情者/跨日/过夜自动封箱，增量 Slot A 预算 `0.42*budget` 保障 `pending_buffer` 与最新 `episode` 同框）；
  - `retrieve_memory_view()` 完整投影三分区 `shared_scene_memory`、`actor_private_memory`（设硬字数上限）与 `host_private_memory`（设硬字数上限 + Slot C 关键词门控），同时产出 `pending_known_by`、`active_anchors_index`（Stage 2 详表上限 `24`）、`active_anchors_catalog`（`<=40` 条 ID+类型+14 字头部紧凑索引）与 `era_archive_batch`；已确认空房间严格遵守 `present_actors` 不回退 `cast`，防止 `body.*` 外泄；
  - `chronicle`（上限 `MAX_CHRONICLE_CHAPTERS = 16` 章）与 **`eras`（卷级总纲，上限 `MAX_ERAS = 8` 卷）**：达到 24 幕时由 Stage 2 搭车将最旧 8 幕折算为分视角编年史；编年史满 16 章时由 Stage 2 搭车（`era_archive_request`）或确定性兜底将最旧 `ERA_ARCHIVE_BATCH = 4` 章浓缩为卷级总纲 `ERA-NNN`（含 `public`/`views`/`chapter_range`/`day_range`），支撑 200+ 回合长局早期脉络不腰斩。
- **`存档/phone_store.json`（v1 拟真随身手机资产）**：独立持久化 `version: 1` 及各女主微信会话线程、来电记录、60s TTL `pending_send_locks`、`meetup_gap_anchor_id`、`seized_notices`（100% 没收告警）与双层桥接队列 `pending_bridge`；随核心 Save Bundle 纳入 `RoundStore` 2PC WAL（与正式行动同批提交消费/首句同步/没收通知，跳过 `item`/`pause` 零成本回合，`cluster_seal` 原地重映射锚点防白送配额，`cluster_pop` 清理幽灵消息并恢复额度）、`save-slots` 多档槽、开局重置与 5 步撤回栈。
- **`存档/近期演播.json`**：滚动保存最新 **16 幕**（`MAX_RECENT_SEGMENTS`）已接受演播原文与 `playback` 播放游标；刻意置于 `round_runtime.FILES` 之外，避免单纯推进播放进度改变世界版本指纹。
- **档槽**　`存档清理器.py` 的 `list_save_slots()` 检查状态（v5）、记忆（v4）与可选手机（v1）文件。缺失或版本不匹配的槽标为 `incompatible`，恢复前还要复核来源。重开前自动备份失败即中止。保留旧槽不表示当前引擎能读取其中的进度。
- **派生视图**　`全局记忆库.txt` 和 `徐志北道具图鉴.txt` 由 JSON 单向渲染。不要通过编辑文本、`data.json` 或运行缓存修复版本冲突。

### 3.3 `存档/全局记忆库.txt`（单向自动渲染的人类/手动只读视图）
由 `save_store.render_memory_txt()` 从 `save_state.json + memory_store.json` 单向渲染供人工与手动入口查阅（已移除冗余的 `▶ 上回合历史快照` 与序幕隐藏标记行），**区块锚点顺序严格固定**：

1. `【实时面板快照】` → `▶ 当前最新数值`（`[系统宿主]`、`[沈知韫]`、`[徐念薇]`、`[苏婉青]`；徐承邺无堕落面板，旧档读取自动兼容）
2. `【人物所在】`（`<角色>：<地点> | 事由：<事由>`）
3. `【当前激活微状态】`（三女主统一按 `momentary_ease | residual_tension | confusion_debt` 顺序渲染）
4. `【当前持久化状态与BUFF】`（按 `▶ 系统宿主（持续法则）`、`▶ 房间环境法则`、`▶ 沈知韫/苏婉青/徐念薇` 与 `▶ 本轮刚消退状态（只读提示）` 渲染，附语义域与档位标签）
5. `【回合计数器】`（4 破局计数 + 破局冷却 + 分角色 `空耗_连续未纾解_<名>` + `连续守护回合`）
6. `【情欲与空间态势】`（当前细分空间、隐私档位、着装层级、亲密续演节拍、房内参与者，及非默认的 `host_phys` 欲火/耐力/释放次数、`body_dev` 身体开发进度、`body_cues` 已铭刻身体记忆锚点与 `keepsakes` 私密珍藏清单）
7. `【监视状态】`（`徐承邺位置：...` + 4 行 `徐承邺_<目标>：警惕 N | 发现 N | 发现几率 N[ | 动因：...]`）
8. `【任务状态】`（`当前任务：`、`最近完成：`、`待发道具：`（支持多行 `pending_items` 队列））
9. `【道具倒计时】`（由 `items.active` 与 `items.deployed` 双源派生：`ITEM-NNN：X回合 | 名称：... | 状态：进行中` 或 `（空）`）
10. `【商城与回响状态】`（`已兑统计：`、`最近兑换：`、`待播回响：`；前台内存中与 `【任务状态】` 一同剥离）
11. `【商业情报与杠杆状态】`（`持有情报：`、`已耗情报：`、`苏婉青AB接触：`、`商业杠杆预备：`；前台内存剥离原文）
12. `【世界导演状态】`（单行紧凑 JSON，前台头部投影自动剥离）
13. `【回合生命周期】`（单行紧凑 JSON：`version/round/micro/ab_streak/scopes/legacy_counters`）
14. 三轨记忆单向投影区（由 `save_store.layer_strings()` 从 `memory_store.json` 投影，仅作只读视图）：
    - `▲ 第一层：【即时运存区】`（最新热幕 + `pending_buffer` 暂存）
    - `▲ 第二层：【回想运存区】`（较早热幕 `episodes`）
    - `▲ 第三层：【近期事实缓存区】`（永久活跃锚点 `anchors`）
    - `▲ 第四层：【深渊纪元浓缩区】`（分视角编年史 `chronicle`）

### 3.4 `存档/徐志北道具图鉴.txt`（V3.0 单向自动渲染；含已部署装置区）
- **道具图鉴 V3.0**：由 `save_store.render_items_txt()` 单向渲染，以 `▼ 活跃道具区 ▼`、`▼ 已部署装置区 ▼`、`▼ 已交付道具区 ▼`、`▼ 已过期/已消耗道具历史区 ▼`、`▼ 格式模板区 ▼` 五锚点切分（含 `【分类】`、`【使用模式】`、`【安装点位】`、`【隐蔽部署】`、`【部署时间】`、`【暴露风险】` 与 `【可赠予】`），兼容 `scene_world.py` 边界识别；已交付道具独立隔离，商城重购同名绝不覆盖历史交付记录。
- **次要 NPC 名册与旧四层 JSON 已退役**：原 `存档/次要NPC名册.txt` 与 `存档/四层记忆.json` 已移除，偶发配角由 `memory_store.json` 与活体导演线头自然承载；`execute_injection(..., npc_entries=...)` 与 `update_npc_roster()` 保留为安全兼容空操作。

### 3.5 `voice_config.json`、`语音仓库/voice_repo.json` 与 `legacy_visibility.json`
- **`voice_config.json`**：顶层 `"__settings__": {"fish_tts_model": "s2.1-pro-free", "voice_tier": "free"}` + 各角色配置（默认 `language: "zh-CN"`、`quality_guard: true`、`normalize_loudness: true`、安全音量 `0.0 dB` / 苏婉青 `-1.0 dB`，`default` 槽位清空女声音色 ID 防错串；Fish 配置保留规范化参数 + `voice_ids` + `tts_model`，Edge 配置仅保留 `voice`/`rate`/`pitch`/`volume`；两侧均强制 `emotion: ""` 且兼容保留未知未来键）。玩家 Fish API Key 独立存于受保护本地缓存 `.cache/fish_api_key.json`（`0600`），绝不写入 `voice_config.json`。
- **`语音仓库/voice_repo.json`**：对象数组 `[{"id", "name", "note", "created_at"}]`，目录在首次收藏时懒创建。
- **`scene_chat_dev/src/legacy_visibility.json`**：`{"schema_version": 1, "entries": {"<sha256_hex>": {"known_by": [...], "basis": {"path", "start_line", "reason"}}}}`（`scene_world.py` 运行时强依赖）。

---

## 4. 保护边界与历史注释澄清

1. **严禁手写或提交的运行态与隐私资产**：根目录 `.git/`（绝对禁改）、`.cache/fish_api_key.json`、`.fish_api_key`、`data.json`、`存档/*`（仅在明确批准刷新仓库默认干净种子档时提交，日常运行态严禁顺带提交）、`voice_config.json`（仅在变更默认模板时显式提交）、`.round-runtime/`、`.scene-chat/`、`语音仓库/`、`txt文件/.story-reading/`、`txt文件/audio/`（玩家本地离线背景音景，受 `.gitignore` 与 `一键同步GitHub.py` 保护；仅放行 `ambient/README.md` 维护说明）、`日志/`、`vosi/`。
2. **关于 `.backup/` 的代码事实澄清**：`AGENTS.md` 与 `injection_core.py` 部分历史注释仍提及「`.backup/` 自动回滚点」，但**核查全仓代码后确认现役代码已没有任何写入 `.backup/` 的逻辑**——实际事务回滚完全由 `RoundStore` 的 `.round-runtime/journal.json`（与 `work-*` 沙箱）承载，轻量化可回档存档槽由 `存档清理器.py` 的 `.round-runtime/save-slots/`（兼容旧版 `.round-runtime/reset-backups/`）承载，GitHub 同步备份由 `一键同步GitHub.py` 的 `.sync-backup/` 承载。

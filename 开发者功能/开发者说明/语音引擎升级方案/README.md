# Fish Audio 语音引擎参考速查（已落地归档）

> **状态说明**：原 `2026-11-19` 语音升级调研草案（原 `01`～`04` 提案文件）所涵盖的核心能力均**已全部落地至现役主程序**（[`语音运行.py`](../../../语音运行.py)、[`voice_client.js`](../../../voice_client.js)、[`story_client.js`](../../../story_client.js) 与 [`voice_manager.html`](../../../voice_manager.html)）。现将原 4 份过时提案合并归档为此单一速查手册，过时调参建议（如旧 S2 低温度方案）已按现役实现校准；系统架构与路由详情见 [`05_前端剧场与语音引擎架构.md`](../05_前端剧场与语音引擎架构.md)。

---

## 1. 现役模型分档与参数边界

| 档位（`/api/voice_tier`） | 三女主模型 | 旁白 / 动作 / 徐志北 | 关键参数约定 |
|---|---|---|---|
| `free`（默认） | `s2.1-pro-free` | `s2.1-pro-free` | `latency: "balanced"`、`chunk_length: 180`、`language: "zh-CN"`、`S2_ROLE_PROFILES` |
| `pro` | `s2.1-pro` | `s2.1-pro-free` | 同上高并发商业档 |
| `drama`（旗舰） | **`drama-3`** | `s2.1-pro-free` | 套用 `DRAMA3_ROLE_PROFILES`（沈 `0.94/0.90/1.00`·苏 `0.98/0.93/1.00`·徐 `0.92/0.88/1.02`、`volume=0.0`），`_build_fish_payload()` 自动省略官方在 Drama 3 上忽略的 `chunk_length`/`min_chunk_length`/`condition_on_previous_chunks`/`early_stop_threshold`/`repetition_penalty`，默认关闭 `quality-guard` |

> **关键陷阱**：`repetition_penalty` 仅对已弃用的 S1 生效，在 `s2.1-pro*` / `drama-3` 中均无作用；调音台支持 `raw_params: true` 对照盲测。

---

## 2. Drama 3 导演语法与 S2 自动降级

- **句首/句中导演括号**：支持英文优先或自然中文 `[...]` 导演提示（最长 180 字符；前端对白气泡自动隐藏并映射为情绪胶囊）；`drama-3` 严禁将 `[T:]` 心声或中文动作/潜台词原文拼入括弧（物理杜绝 Tag Bleed-Through 漏读与未解锁剧透），仅通过 `_extract_safe_vocal_cue()` 白名单把相邻动作或 `｛表层｜潜台词｝` 右侧的纯发声/气息信号转译为极短英文声学词，克制补色于无标裸句或单薄单标（多标换挡与饱满导演词直接原样直通）。
- **7 种词级成对 XML 标签**（仅限三女主 `[D:]`，严禁用于 `[N]`/`[A:]`/`[D:徐志北]`）：
  `<whisper>` / `<soft>` / `<emphasis>` / `<stress>` / `<slow>` / `<fast>` / `<shout>`
- **非 `drama-3` 无损降级**：`s2.1-pro*` 自动将 `[pause]→[break]`、`[long pause]→[long-break]`、XML 标签转为 S2 英文控制词并剥离潜台词；`edge-tts` 彻底剥离全部声学、潜台词、音素与 XML 标签。

---

## 3. 中文多音字与专有词注音

- **本地自动注音表**：[`txt文件/character_phoneme_map.json`](../../../txt文件/character_phoneme_map.json)（仅维护高频易错人名，如 `沈知韫 yùn`、`徐承邺 yè`），由 `语音运行.py` `_apply_fish_phonemes()` 仅对 Fish 后端注入 `<|phoneme_start|>...<|phoneme_end|>`。
- **Fish 云端 Pronunciation Dictionary**：可在 Fish Audio 控制台创建词典并将 Dictionary ID 填入 `/admin` 参数页 `pronunciation_dictionary` 字段，支持在服务端统一修正自定义生僻词读音。

---

## 4. Voice Design 角色音色定制

- **在线母带工坊**：在 `/admin` 切换至 **`✦ 母带工坊`** 页签，使用内置的沈知韫 / 苏婉青 / 徐念薇音色描述模板，经 `POST /api/voice_design`（代理 Fish `POST /v1/voice-design`，`model: voice-design-1`）生成 2～4 组候选 WAV 试听并下载上传克隆。
- **离线批处理参考脚本**：[`开发者功能/开发者工具/voice_design_generator.py`](../../开发者工具/voice_design_generator.py)（需环境变量 `FISH_API_KEY`）。

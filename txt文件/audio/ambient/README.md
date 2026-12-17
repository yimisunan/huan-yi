# 背景音 `txt文件/audio/ambient/` 维护说明

本目录存放游戏内的循环背景音与一次性提示音。放入文件后在「设置 → 声景与音效」点「刷新检测」即可生效，无需改后端。
槽位清单的唯一事实源是 `story_client.js` 里的 `AMBIENT_CATALOG`；本文件是它的人类说明，两边要同步修改。
录制用的提示词见 `AI报告/BGM_FlowMusic提示词与扩展评估.md`。

## 1. 目录结构

```
ambient/
├─ scene/     场景底曲：按地点、时段选择
├─ mood/      心绪底曲：按警惕、亲密状态选择
├─ theme/     主题曲：单女主角色主题与标题页主题
├─ stinger/   提示音：短促一次性，叠在底曲上
├─ _unused/   （可选）停用文件放这里，不会被扫描
└─ README.md
```

规则：
- 后端递归扫描全部子目录，文件名主干（不含扩展名）就是槽位 key，与所在子目录无关，子目录只是给人看的分类。
- 以 `.` 或 `_` 开头的目录、以 `.` 开头的文件会被忽略。
- 支持 `.mp3` `.ogg` `.opus` `.wav` `.m4a` `.webm`。
- 不同子目录里出现同名主干时，修改时间最新的那个生效，请避免重名。
- 文件名不要带空格、括号，例如 `calm_home (1).mp3` 会变成一个无法识别的 key。
- 设置页会列出「未识别」的文件名，用来发现拼错的 key。未识别的文件不会被播放。

## 2. 槽位清单与触发条件

选曲优先级从上到下，命中即停（实现见 `chooseAmbientSlot()`）：

| 优先级 | 触发条件 | 播放的槽位 | 缺文件时的回退 |
|---|---|---|---|
| 1 | 首页 / 尚无剧情段（`mode-empty`） | `title_theme` | calm_home → rain_night |
| 2 | 警惕心绪且警惕峰值 ≥ 80 | `tension_peak` | tension_stealth → rain_night → calm_home |
| 3 | 警惕心绪（峰值 ≥ 50，或徐承邺在场） | `tension_stealth` | rain_night → calm_home |
| 4 | 亲密心绪，已收束的余韵或在场女主体力 ≤ 15 | `aftermath_quiet` | intimate_warm → rain_night → calm_home |
| 5 | 亲密心绪，其余情况（含实质亲密进行中） | `intimate_warm` | rain_night → calm_home |
| 6 | 地点为公司 | `office_pressure` | calm_home |
| 7 | 地点为工作室 | `studio_turpentine` | calm_home |
| 8 | 地点为大学，且不是深夜 | `campus_day` | calm_home |
| 9 | 地点为市中心顶层公寓，且为傍晚或夜间 | `penthouse_night` | rain_night → calm_home |
| 10 | 傍晚 / 夜间，或开场标题或亲密子场景含「雨」 | `rain_night` | calm_home |
| 11 | 清晨（05–09 点） | `dawn_soft` | calm_home |
| 12 | 白天且场上恰好一位女主 | `theme_shen` / `theme_su` / `theme_xu` | calm_home |
| 13 | 其余 | `calm_home` | rain_night |

回退链走完仍没有文件时，只会在 `scene/` 与 `mood/` 的槽位里找一首兜底，不会误播主题曲或提示音；全都没有就静音。

### 分类对照

| 子目录 | 槽位 | 建议时长 | 是否循环 |
|---|---|---|---|
| `scene/` | `calm_home` `rain_night` `dawn_soft` `office_pressure` `studio_turpentine` `penthouse_night` `campus_day` | 2–3 分钟 | 循环 |
| `mood/` | `tension_stealth` `tension_peak` `intimate_warm` `aftermath_quiet` | 2–3 分钟 | 循环 |
| `theme/` | `theme_shen` `theme_su` `theme_xu` `title_theme` | 2–3 分钟 | 循环 |
| `stinger/` | `stinger_alert` `stinger_resolve` `stinger_reveal` | 3–10 秒 | 不循环 |

## 3. 同槽位变体

同一槽位可放多首，文件名在槽位名后加数字后缀即可：`calm_home.mp3`、`calm_home1.mp3`、`calm_home_02.mp3` 都属于 `calm_home`。
进入某个槽位时随机选一首，并避开该槽位上次播放的那首；停留在同一槽位期间不会换曲。
提示音同理，触发时随机选一首。

## 4. 提示音（`stinger/`）

| 槽位 | 触发 | 状态 |
|---|---|---|
| `stinger_alert` | 进入警惕心绪，或警惕峰值首次跨过 80 | 已接入 |
| `stinger_resolve` | 脱离警惕心绪 | 已接入 |
| `stinger_reveal` | 重大揭示 | 已录入，预留。目前没有可靠的触发信号，接入前不会播放 |

播放规则：叠在底曲上，音量约为背景音量的 1.6 倍（上限 0.7），15 秒冷却，最长播放约 12 秒并在末段淡出。
首次加载页面、背景音关闭、页面在后台、首页状态时都不会触发。
建议每首裁到 10 秒以内，用下面的命令裁 8 秒并加淡出：

```bash
ffmpeg -y -i in.mp3 -t 8 -af "afade=t=out:st=6.5:d=1.5" out.mp3
```

## 5. 新增或改动槽位的步骤

1. 在 `story_client.js` 的 `AMBIENT_CATALOG` 里登记槽位。
2. 在 `chooseAmbientSlot()` 里加触发分支，并写好回退链。
3. 把文件放进对应子目录。
4. 更新本文件的优先级表与分类对照表。
5. 运行 `python3 -m pytest scene_chat_dev/tests/test_ambient_bgm_catalog.py -q` 与 `node --check story_client.js`。
   这个测试会检查本文件是否提到了 `AMBIENT_CATALOG` 里的每个槽位。

## 6. 录制与后处理备忘

- 统一声音签名：毡锤钢琴、暖调电钢、大提琴与弦乐铺底；调性 D 小调 / F 大调；速度 60 / 72 / 84 BPM。这样切曲时 1.15 秒的交叉淡入不会和声冲突。
- 提示词里要排除人声质感的铺底，避免和角色 TTS 混淆；中频留空给台词。
- 循环接缝：`<audio loop>` 在 mp3 上回头时可能有咔哒声。曲尾与曲头做等功率交叉淡化可以消除，命令见 `AI报告/BGM_FlowMusic提示词与扩展评估.md` 第 5 节。
- 本目录被 `.gitignore` 忽略（音频体积大），只有本 README 被放行。换设备时音频需要手动拷贝。

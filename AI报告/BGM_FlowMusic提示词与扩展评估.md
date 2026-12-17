# BGM 重录：Google Flow Music 提示词与扩展评估

适用目录：`txt文件/audio/ambient/`。文件名主干就是槽位 key，放入后点「刷新」即识别（`语音运行.py` 的 `_scan_audio_bucket`）。
本报告只是文档，没有改任何代码。表中「已接入」的槽位放进去就能播，「待接入」的需要后续在 `story_client.js` 的 `chooseAmbientTrackKey()` 里加分支，文件可以先录好存着。

---

## 0. 先读：Flow Music 的不确定项

时长上限、纯器乐开关、是否支持无缝循环，我只查到零散的网页信息，没有在官方文档确认。建议先用 `rain_night` 试跑 1 次，确认以下三点再批量生成：
1. 提示词里写 `2:30` 是否真的出到约 2.5 分钟，不行就改用界面里的时长选项。
2. 是否真的没有人声质感的铺底。
3. 结尾是否自然淡出。是的话走第 5 节的循环后处理。

---

## 1. 为什么要重录：从现状推出的写法

| 事实（取自代码和现有文件） | 对提示词的要求 |
|---|---|
| 两个 `Audio` 交替，切曲交叉淡入淡出约 1.15 秒，`loop=true` | 各曲调性和速度要成家族，否则切曲时和声打架；曲子不能有开头渐强和结尾 |
| 默认音量 0.32，角色 TTS 说话时压到约 0.28 倍 | 中频（人声频段）留空，旋律线放高或放低，不要主奏乐器抢台词 |
| TTS 是人声 | 铺底里不能有「啊/哦」式人声 pad、合唱、口哨，否则和配音混淆 |
| 现有 5 首约 110–131 秒，都是 cordrenown88 的 Velvet 系列，风格相近但没有统一调性 | 新版统一声音签名和调性，并为每个槽位给 2–3 个变体 |
| 目录里有两个游离文件：`Shadow Mansion (601012ad).mp3`（410 秒）、`calm_home (1).mp3` | 它们会成为多余 key，缺槽时回退到 `keys[0]` 可能误播。重录前建议移出目录或改名 |

### 统一声音签名（所有提示词都带）
毡锤钢琴（felted piano）、暖调电钢（warm Rhodes）、大提琴与弦乐铺底、整体低通、干净的长混响。
调性家族：D 小调（暗、夜、警惕）与 F 大调（日、暖、余韵），它们是关系大小调，交叉淡入时最顺。
速度档：60 / 72 / 84 BPM。

### 通用后缀（每条提示词末尾都加）
```
instrumental only, no vocals, no choir, no vocal-like pads, no whistling, no spoken samples, steady dynamics, no intro build, no outro, no ending, no drum fills, no sudden climax, keep the midrange sparse for dialogue overlay, seamless loop-friendly
```
如果界面有单独的排除项输入框，把这些词放进去：`vocals, choir, humming, lyrics, drum fill, riser, crash cymbal, fade out, ending`。

### 文件命名约定
- 基础槽位：`calm_home.mp3` 这种纯 key。
- 变体：`calm_home_02.mp3`、`calm_home_03.mp3`。变体需要前端按前缀轮换（见第 4 节），接入前只会被当作多余 key，不会误播。
- 不要用 `(1)`、空格和括号。

---

## 2. 现有 5 个槽位（已接入）的新版提示词

建议时长 2:30，每个槽位生成 2–3 个候选，选最稳的作为主文件，其余留作变体。

### `calm_home`（日常居家，白天）
```
Warm quiet domestic daytime ambient, felted piano with slow sparse phrases, soft Rhodes chords, low cello pad, faint nylon guitar harmonics, 72 BPM, F major, airy long reverb, gentle and unhurried, + [通用后缀]
```
- 意图：安稳、不喧宾夺主，是出现频率最高的底曲。
- 和旧版的差异：旧版是 Quiet Elegance，偏优雅但没有固定调性。新版明确 F 大调，和 `aftermath_quiet`、`dawn_soft` 同调，切换时不突兀。
- 推荐理由：使用时长最长的槽位，必须最耐听、最少起伏。

### `rain_night`（夜晚居家 / 夜雨）
```
Slow nocturnal ambient piano, rain-on-glass mood, quiet apartment at night, felted grand piano with spaced single notes, soft cello pad, low Rhodes, 60 BPM, D minor, wide soft reverb, steady dynamics, + [通用后缀]
```
- 意图：对应前端夜间和雨景视觉，安静、孤立、有一点冷。
- 和旧版的差异：旧版 Nocturnal Velvet 偏柔。新版降到 60 BPM 并固定 D 小调，和 `tension_stealth` 同调，警惕升高时切曲自然。
- 提示：不要写「rain sound」，Flow 容易混入真实雨声采样，和画面上的雨滴动画重复。

### `tension_stealth`（警惕 / 暗流，警惕值 ≥ 50）
```
Restrained noir suspense underscore, low sustained strings, muted pizzicato pulse, distant sub drone, faint ticking percussion, 72 BPM, D minor, tension without release, + [通用后缀]
```
- 意图：有压力但不抢戏，适合台词对峙。
- 和旧版的差异：旧版 Shadow Mansion 偏悬疑配乐。新版强调「持续不释放」，不会出现需要收尾的高潮，循环不露接缝。

### `intimate_warm`（高欲前戏 / 氛围升温阶段）
```
Warm slow-burn nocturne, candlelit mood, velvet cello melody in the low register, felted piano, smoky Rhodes, soft brushed pulse barely audible, 60 BPM, D minor to F major drift, close and warm, + [通用后缀]
```
- 意图：暖、慢、贴近，用音色而不是旋律烘托氛围。
- 和旧版的差异：旧版 Velvet Shadows 更偏爵士。新版旋律下沉到低音区，给台词留出中频。

### `aftermath_quiet`（余韵 / 收束 / 体力耗竭）
```
Sparse quiet afterglow ambient, single felted piano notes with long decay, airy string pad, very soft Rhodes, slowly settling, 60 BPM, F major, lots of silence between notes, + [通用后缀]
```
- 意图：降温、安静、放松。我今天修复的 BGM 过早切换 bug 之后，它只在真正收束或耗竭时才会出现，所以可以写得更空。
- 和旧版的差异：旧版 Velvet Breath 的名字带有呼吸感，容易被模型生成成人声气声。新版明确禁人声质感，并用稀疏钢琴代替。

---

## 3. 新增槽位

### 3.1 ★ 难度（只改 `chooseAmbientTrackKey()`，约 3–5 行/个，信号都已存在）
读地点用 `getActiveStageContext(w).location`（和雨景同一来源），时段用 `timeOfDay(...)`。
缺文件时回退到 `calm_home`，所以先录先放都不会出错。

| key | 触发条件 | 提示词（再加通用后缀） | 回退 |
|---|---|---|---|
| `dawn_soft` | 时段 dawn（05–09 点） | `Soft early-morning ambient, pale light through curtains, felted piano with gentle rising motifs, warm string pad, light glockenspiel hints, 72 BPM, F major` | calm_home |
| `office_pressure` | 地点「公司」且白天 | `Restrained corporate noir underscore, muted pulse, low strings, soft electric piano stabs, glassy pad, polished and controlled, 84 BPM, D minor` | calm_home |
| `studio_turpentine` | 地点「工作室」 | `Quiet artist studio ambient, dusty afternoon light, felted piano, bowed vibraphone, soft paper-scratch texture, warm analog tape feel, 72 BPM, F major` | calm_home |
| `penthouse_night` | 地点「市中心顶层公寓」且夜间 | `Glass-and-skyline night ambient, soft glassy synth pad, deep warm sub, distant sparse piano, slow city hush, 60 BPM, D minor` | rain_night |
| `campus_day` | 地点「大学」 | `Light academic daytime ambient, soft pizzicato strings, gentle glockenspiel, airy piano figures, bright but calm, 84 BPM, F major` | calm_home |

推荐理由：五个地点已是写死的登记地点，信号 100% 可靠；地点切换时音乐跟着变，是最有「场景感」的提升，性价比最高。

### 3.2 ★★ 难度（需要小段新逻辑，约 15–30 行，仍只改前端）

| key | 触发条件 | 提示词（再加通用后缀） | 改动要点 |
|---|---|---|---|
| `tension_peak` | 警惕值 ≥ 80（现有 ≥ 50 用 `tension_stealth`） | `Heavier noir suspense underscore, low brass swells kept subtle, tight pizzicato pulse, deep sub drone, 84 BPM, D minor, tension without release` | 复用已读的警惕值，分两档 |
| `theme_shen` | 单个女主在场：沈知韫 | `Cold elegant theme, measured piano, crisp strings, restrained cello, composed and imposing, 72 BPM, D minor` | 要定义和场景槽位的优先级 |
| `theme_su` | 单个女主在场：苏婉青 | `Soft delicate theme, warm music-box-like felted piano, light strings, gentle and graceful, a hint of unease, 72 BPM, F major` | 同上 |
| `theme_xu` | 单个女主在场：徐念薇 | `Quiet solitary artist theme, sparse piano, bowed vibraphone, glass harmonics, cool and observant, 72 BPM, D minor` | 同上 |
| `title_theme` | 首页 / 开场 | `Cinematic opening theme, felted piano motif, warm strings, slow build kept gentle, 72 BPM, D minor to F major, can end on a long tail` | 需挂接手势解锁和首页生命周期；唯一允许有渐强的曲子，且不循环也可以 |
| 多变体轮换 | 同槽位有 `_02` `_03` 时随机选 | 同主槽位提示词，只换动机 | 前端按前缀取数组并随机，约 15 行，后端不动 |

优先级建议：场景/地点 > 警惕 > 亲密 > 角色主题 > 默认。角色主题只在没有更强信号时才替换默认曲。

推荐理由：变体轮换是用积分最划算的方式，能直接降低「同一首循环到烦」的问题；角色主题能强化人物辨识，但会和地点槽位争优先级，需要你确认后再接入。

### 3.3 ★★★ 难度（需要新播放器和事件钩子，暂不建议先做）

| key | 用途 | 提示词 | 为什么难 |
|---|---|---|---|
| `stinger_reveal` | 重大揭示 / 并购案 / 继承权相关事件 | `Short cinematic stinger, low piano hit with a soft string swell and clean decay, 4 seconds, no reverb tail beyond 1 second, instrumental only` | 需要非循环播放器、事件触发点、和主 BGM 的避让 |
| `stinger_alert` | 被发现 / 警惕骤升 | `Short tense stinger, muted low pulse and a dissonant string touch, 3 seconds, instrumental only` | 同上 |
| `stinger_resolve` | 危机解除 / 阶段收束 | `Short warm resolve stinger, piano and strings settling to a major chord, 4 seconds, instrumental only` | 同上 |

不建议做的：抉择倒计时底噪。它会和 TTS 的 ducking 互相牵制，收益低。

提示：这三个只有几秒，Flow 的最短输出可能是 30 秒，录出来后用 ffmpeg 裁剪即可。

---

## 4. 积分使用建议

| 优先级 | 内容 | 数量 |
|---|---|---|
| 1 | 5 个现有槽位的主文件 | 5 槽 × 2–3 候选 |
| 2 | 5 个 ★ 地点/时段槽位 | 5 槽 × 2 候选 |
| 3 | 变体 `_02`（calm_home、rain_night、tension_stealth 各 1 个） | 3 槽 × 2 候选 |
| 4 | `tension_peak` | 1 槽 × 2 候选 |
| 5 | 三个角色主题和 `title_theme` | 4 槽 × 2 候选 |
| 6 | 三个 stinger | 3 槽 × 2 候选（可等接入后再录） |

先录 1–3 就能覆盖绝大多数游戏时间。

---

## 5. 循环后处理（可选，已实测）

`<audio loop>` 在 mp3 上循环回头时可能有短暂静音或咔哒声。下面的做法把曲尾 4 秒和曲头 4 秒做等功率交叉淡化，使首尾自然衔接。我用现有的 `aftermath_quiet.mp3` 试跑成功，输出时长缩短 4 秒（116.84 秒 → 112.84 秒）。

```bash
SRC=in.mp3; OUT=out.mp3; X=4
D=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$SRC")
E=$(python3 -c "print(round($D-$X,3))")
ffmpeg -y -i "$SRC" -filter_complex \
"[0]atrim=$X:$E,asetpts=N/SR/TB[body];\
[0]atrim=$E:$D,afade=t=out:d=$X:curve=qsin,asetpts=N/SR/TB[tail];\
[0]atrim=0:$X,afade=t=in:d=$X:curve=qsin,asetpts=N/SR/TB[head];\
[tail][head]amix=inputs=2:duration=longest:normalize=0[x];\
[body][x]concat=n=2:v=0:a=1[out]" \
-map "[out]" -c:a libmp3lame -q:a 2 "$OUT"
```
- 难度：低，纯命令行，Termux 已有 ffmpeg 8.1。
- 局限：节奏感很强的曲子（有明显鼓点）会在接缝处错拍，所以提示词里才要求「稳定、无鼓点填充、无渐强」。
- 如果 Flow 生成的曲子本来就是稳定铺底，可以不做这一步，先听一遍循环再决定。

---

## 6. 后续接入（需要你决定要不要做）

录好的文件放进目录即可被后端识别，后端不用改。接入新槽位需要的代码改动：
1. `chooseAmbientTrackKey()` 增加地点/时段/警惕/角色分支（★ 约 3–5 行/个，★★ 约 15–30 行）。
2. 设置页提示文案（`story_client.js` 约 L15633）补上新槽位名，纯文案。
3. 对应测试补一条选曲断言。

如果你确认要接入，告诉我接入哪一档（只 ★，或 ★ 加 ★★），我另开一轮实现并走 `node --check` 与前端测试。

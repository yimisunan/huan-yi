# DESIGN.md — 深渊天平 · 极简现代出版物暗黑设计系统（Editorial Dark）

> 本文件是 `深渊天平` 前端界面的视觉与样式架构单一事实来源（配合 `.agent/skills/abyss-ui-guard/SKILL.md` 共同生效）。任何对 `story_client.css`、`main_template.html`、`story_client.js` 的界面修改必须遵循本规范，严禁在 CSS 文件末尾追加覆盖补丁。

---

## 1. 视觉世界观（Editorial Dark）

- **定位**：现代精装出版物 / 暗黑文学杂志阅读剧场（Experience + Read + Operate）。
- **核心原则**：
  1. **内容领衔，界面退隐**：阅读正文是唯一主角，HUD、状态条与导航栏用极细 1px 发丝线（hairline）退居配角。
  2. **去框化（Zero Box Clutter）**：用留白、字阶、对比度与发丝线建立层次，严禁万物套圆角发光盒、严禁“框套框（card-in-card）”、严禁在圆角卡片左侧贴厚彩条。
  3. **单一主强调色**：每套主题仅允许 1 个低饱和主强调色；绝不在同一屏混拼霓虹粉紫、藏青蓝、珊瑚橘、土金与明黄。
  4. **声明一次高度（Single Elevation）**：边界用 1px 发丝线，浮层用克制阴影，不叠加发光晕（zero-offset colored halo）。
  5. **纯正中文排版**：严禁对中文正文/注记使用 `font-style: italic`（安卓无真斜体会导致笔画机械拉斜发虚）；严禁使用系统彩色 Emoji（如 `⚡`）充当 UI 图标。

---

## 2. 语义令牌体系（Single Source of Truth）

所有组件颜色必须通过语义 CSS 变量（或 `color-mix(in srgb, var(--token) X%, transparent)`）表达，禁止在组件层硬编码仅适合单主题的 `#hex` / `rgba()`。

### 2.1 三主题色阶对照

| 语义 Token | `noir`（默认 · 墨印刊） | `ivory`（象牙刊 · 浅纸本） | `neon`（暗绯刊 · 克制玫瑰） | 用途 |
|---|---|---|---|---|
| `--bg` | `#0b0b0d` | `#f5f2eb` | `#0b090c` | 主画布底色 |
| `--bg-elev` | `#121215` | `#faf8f3` | `#131016` | 顶底栏与次级面板 |
| `--surface` | `#17171b` | `#ffffff` | `#1a151e` | 卡片 / 选项 / 抽屉底面 |
| `--surface-2` | `#1f1f25` | `#ece7dd` | `#231c28` | 按压态 / 悬浮微层 |
| `--surface-3` | `#282830` | `#e1dad0` | `#2d2434` | 活跃控件微层 |
| `--surface-glass` | `rgba(11, 11, 13, 0.90)` | `rgba(245, 242, 235, 0.92)` | `rgba(11, 9, 12, 0.90)` | 半透明吸顶/吸底面 |
| `--surface-card` | `rgba(23, 23, 27, 0.92)` | `rgba(255, 254, 250, 0.96)` | `rgba(26, 21, 30, 0.92)` | 浮层内容面 |
| `--ink` | `#ece8e0` | `#1d1b18` | `#efeaf0` | 主正文（高对比暖纸白/墨黑） |
| `--ink-soft` | `#b7b2a8` | `#4e4942` | `#bdb3bf` | 次正文 / 心声 / 边注 |
| `--muted` | `#7a766e` | `#7d776e` | `#847989` | 元信息 / 时间 / 弱化辅助 |
| `--gold` | `#cbb58e` | `#8a6b39` | `#cfa0ae` | **唯一主强调色** |
| `--gold-bright` | `#e4d5b7` | `#6d5227` | `#e6c6d0` | 高亮强调色 |
| `--gold-deep` | `#8b7856` | `#5d451f` | `#8f5b6c` | 深强调色 |
| `--line` | `rgba(236, 232, 224, 0.08)` | `rgba(29, 27, 24, 0.09)` | `rgba(239, 234, 240, 0.09)` | 默认 1px 印刷发丝线 |
| `--line-strong` | `rgba(203, 181, 142, 0.24)` | `rgba(138, 107, 57, 0.26)` | `rgba(207, 160, 174, 0.26)` | 强调态 1px 边框 |
| `--jade` | `#74a88d` | `#2d6e4f` | `#7da89e` | 正向 / 恢复 / 护航 |
| `--rose` | `#c47b86` | `#a44d59` | `#d47d96` | 亲密 / 欲望 / 好感 |
| `--crimson` | `#c96868` | `#9e3b3b` | `#cc5b72` | 警戒 / 扣减 / 危急 |
| `--mist` | `#8ba3b8` | `#456d88` | `#8da8c7` | 冷静 / 洞察 / 思绪 |
| `--plum` | `#9f85a6` | `#765480` | `#ad82b3` | 暗流 / 支配 / 特殊状态 |

### 2.2 排版与空间阶梯

- **衬线阅读体 (`--font-serif`)**：`"Songti SC", "Noto Serif CJK SC", "Source Han Serif SC", "STSong", Georgia, serif` — 用于场景题眉、旁白、文学边注、序言。
- **无衬线界面体 (`--font-sans`)**：`"PingFang SC", "HarmonyOS Sans SC", "MiSans", "Noto Sans CJK SC", system-ui, -apple-system, sans-serif` — 用于正文对白、控件标签、导航与数据。
- **正文阅读基准**：常规 `16px` / `line-height: 1.78`；大字号 `18px` / `line-height: 1.82`；数字一律 `font-variant-numeric: tabular-nums`。
- **圆角阶梯**：`--r-xs: 2px`（印刷线标）、`--r-sm: 6px`（标签与次按钮）、`--r-md: 10px`（选项与卡片）、`--r-lg: 14px`（抽屉与弹窗）、`--r-pill: 999px`（微型胶囊）。

---

## 3. 原生 CSS `@layer` 单源架构（防腐化红线）

`story_client.css` 保持单文件零构建直出，顶部严格声明级联层顺序：

```css
@layer tokens, base, layout, hud, stage, controls, sheets, themes;
```

1. **`tokens`**：唯一变量声明区（含三主题变量、时段变量、大字号变量）。
2. **`base`**：Reset、滚动条、选区、Mobile-Native 触控与防缩放基线、`@keyframes`。
3. **`layout`**：极克制氛围背景、主阅读列、桌面 `>=860px` 双栏栅格、键盘/横屏适配。
4. **`hud`**：极简 46px 顶栏、融合式单行杂志页眉（场景 + 余韵去重）、底部 5 项发丝导航。
5. **`stage`**：去框化故事流（旁白 / 动作 / 心声 / 对白 / 潜台词 / 杂志边注检定 / 剧照）与 Galgame 全幅立绘舞台 + 左侧竖排印记轨。
6. **`controls`**：无截断单行「天平落印」结算条、落子抉择区（单源 `.story-option`）、折叠条、输入面板。
7. **`sheets`**：底抽屉与「深渊典籍」6 Tab、衣橱、商城、序言、关系图谱、后台结算浮标与提示。
8. **`themes`**：极简主题微调与 `prefers-reduced-motion` / `data-stage-motion="off"` 守卫。

### 强制维护铁律（由 `test_css_design_system.py` 自动校验）
- 修改任意组件样式，必须回到其所属 `@layer` 内的**唯一原定义处**修改，禁止在文件末尾追加“覆盖补丁节”。
- 全文件总行数保持在 `< 7,500` 行以内，`!important` 总数 `<= 20`。
- 核心组件（`.topbar`、`.story-option`、`.game-dock`、`.scene-atmosphere-pills`、`.disco-check-banner`、`.game-settlement`）禁止在多个顶层块反复重定义。
- 禁止对中文正文或边注引入 `italic` 伪斜体。

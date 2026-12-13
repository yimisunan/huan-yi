---
name: abyss-ui-guard
description: >-
  Project-specific UI and interaction design guardrails for 深渊天平 (Abyss Balance)
  vanilla HTML/CSS/JS interactive narrative game frontend (main_template.html,
  story_client.css, story_client.js, voice_manager.html). Always read this skill
  before applying generic UI skills (impeccable, emil-design-eng, mobile-native,
  animate, etc.) or modifying any frontend layout, styles, HUD, drawers, modals,
  or animations.
---

# 深渊天平 · 前端界面与交互护栏 (`abyss-ui-guard`)

本技能是本项目所有前端视觉与交互改动的**最高约束基准**。当与 `impeccable` 或 `emil-*` 系列通用设计技能同时使用时，**任何框架假设（React/Tailwind/SaaS 官网模板）与本文件冲突时，一律以本文件为准**。

## 1. 技术栈与文件范围（不可越界）

- **纯原生零构建前端**：原生 HTML5 + 原生 CSS3 + 原生 ES6+ JS，直接由本地 Python HTTP 服务向安卓手机浏览器与桌面浏览器交付。
  - 主演播界面：`main_template.html`、`story_client.css`、`story_client.js`、`voice_client.js`
  - 独立语音工坊：`voice_manager.html`
- **禁止项**：
  - 严禁引入 React、Vue、Tailwind CSS、Motion/Framer、Base UI、Vaul 等外部构建依赖或 CDN 框架。
  - 严禁擅自把单文件原生模板拆成需要 bundler 才能运行的工程。
  - 严禁破坏 `AGENTS.md` 中的只读运行时边界（不手写 `data.json`、`voice_config.json`、`存档/*`）。

## 2. DOM 契约与 JS 钩子保护

- `story_client.js` 与 `voice_client.js` 通过大量固定 `id`、`class`、`data-*` 属性与 `[hidden]` 控制状态流转（如 `#topbar`、`#ambientStage`、`#hudStaminaFill`、`#hudStaminaHold`、`#topPeekDrawer`、`#sideFocusCard`、`#sceneLocationBtn`、`#settingsBtn` 等）。
- **改动铁律**：
  1. 做视觉精修或布局重构时，**默认保留所有既有 `id`、`data-*`、`aria-*` 与 `[hidden]` 切换语义**。
  2. 确需增删或移动交互节点时，必须先 `grep` 确认 `story_client.js` / `voice_client.js` 的全部引用并同步更新，确保无空引用异常。
  3. 改动 JS 后必须执行 `node --check story_client.js`（如改 `voice_client.js` 一并检查）；改动 `main_template.html` 或 `voice_manager.html` 须校验标签闭合与脚本语法。

## 3. 多主题、双模式与状态矩阵（改一处需保全部）

所有新增或修改的样式必须优先复用 `story_client.css` 顶部的既有 Design Tokens（`--bg`、`--bg-elev`、`--surface`、`--surface-2/3`、`--surface-glass`、`--surface-card`、`--ink`、`--ink-soft`、`--muted`、`--gold*`、`--jade*`、`--rose*`、`--crimson*`、`--mist`、`--plum`、`--line*`、`--aura-color`、`--ease-spring`），**禁止硬编码仅在单一主题可见的文字或边框色**。

必须同时兼容以下属性组合：

| 属性 | 取值 | 约束要点 |
|---|---|---|
| `data-theme` | `noir` / `neon` / `ivory` | 暗色（暗金胶片/霓虹）与亮色（象牙纸感 `ivory`）均须保持清晰文字对比度与表面层次，不可出现白底浅字或黑底黑框 |
| `data-stage-mode` | `galgame` / `stream` | `galgame` 模式下**严禁 HUD、遥测细条或遮罩遮挡立绘面部**；`stream` 模式以无干扰中文长文阅读节奏优先 |
| `data-time-of-day` | `dawn` / `day` / `dusk` / `night` | 氛围光晕联动 `--aura-color`，不写死单一色光覆盖时段变化 |
| `data-mood` | `catch` / `exhausted` / `flustered` / `intimate` / `playful` / `restrained` / `sharp` / `tremble` / `vigilance` / `whisper` | 情绪态视觉反馈保持克制剧场感，不干扰正文可读性 |
| `data-font` | `normal` / `large` | 大字号模式（`--story-size: 18px`）下按钮、选项卡片、顶栏与弹窗不得溢出裁切 |
| `data-stage-motion` | `on` / `off` | `off` 及 `@media (prefers-reduced-motion: reduce)` 下必须关闭非必要持续装饰动画 |

## 4. 安卓移动端优先与桌面双栏规则

- **核心视口**：默认按安卓竖屏手机（360px–430px 宽）设计，同时兼容 `>= 860px` 桌面双栏剧场（`.scene-info` 侧栏）与 `max-height: 540px` 矮屏/横屏。
- **安全区与软键盘**：
  - 顶栏与吸顶元素遵循 `--top: calc(46px + env(safe-area-inset-top))`；
  - 底部操作栏、抽屉与浮层必须尊重 `--bottom`、`--keyboard` 与 `env(safe-area-inset-bottom)`，严禁被安卓导航条或软键盘遮挡。
- **触控与防误触**：
  - 可点击控件保持舒适热区（高频操作按钮建议 `>= 40px–44px`），保留 `touch-action: manipulation`；
  - 悬停效果用 `@media (hover: hover) and (pointer: fine)` 隔离，杜绝手机点击后出现粘滞 hover 态。

## 5. 游戏交互质感与 60fps 性能红线

- **合成层优先**：动效仅驱动 `transform`、`opacity`（必要时 `clip-path`），严禁 `transition: all` 或高频动画修改 `width`/`height`/`top`/`left`/`blur`。
- **随时可打断**：剧情推进、抽屉展开（如 `#topPeekDrawer`）、选项折叠、档案/地图/设置弹窗切换必须允许用户中途打断或快速连点，不因动画锁死点击。
- **零布局跳动（CLS）**：流式剧情输出、立绘/背景图加载、数值与体力环变化时，预留稳定占位空间与等宽数字（`font-variant-numeric: tabular-nums`），避免按钮在点击瞬间移位。
- **剧场审美调性**：属于 **Experience + Read + Operate** 混合游戏界面——克制暗金胶片质感与电影感留白优先，拒绝 SaaS 营销页常见的“大号彩虹渐变按钮 / 卡片套卡片 / 过度毛玻璃堆叠”。

## 6. 与已安装外部设计技能的协作分工

- **视觉诊断、排版层次、减负去噪、配色与整体抛光** → 配合 `impeccable`（按需读其 `reference/audit.md`、`polish.md`、`distill.md`、`typeset.md`、`colorize.md`、`layout.md` 与 `craft-floor.md`）。
- **手机端原生质感、触控、安全区与滚动** → 配合 `mobile-native`。
- **微动效曲线、60fps 帧预算、可打断交互与防抖动** → 配合 `emil-design-eng`、`animate`、`animation-performance`、`interrupt-ui`、`fix-layout-shift`。

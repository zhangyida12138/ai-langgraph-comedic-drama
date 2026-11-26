---
name: frontend-glass-premium
description: 本项目（apps/web、packages/ui）前端界面的视觉与实现规范：磨砂玻璃（glassmorphism）+ 简约高级感。当需要新建或修改任何前端页面、布局、卡片、面板、弹窗、抽屉、导航、表单、空态、加载态、配色、字体、间距、动效、响应式或可访问性时使用；当用户提到「磨砂玻璃 / 玻璃拟态 / 毛玻璃 / glass / 高级感 / 简约 / 质感 / 视觉风格不统一」时必定使用。
---

# 磨砂玻璃 · 简约高级感 前端技能

> 状态：v1（2026-11-26）。与仓库现状对齐：`apps/web` 是 React 19 + Vite 8 + TypeScript 7，
> 样式为**原生 CSS**（`apps/web/src/index.css`，`main.tsx:5` 引入），**没有** Tailwind、CSS-in-JS、
> UI 组件库、图标库、动效库。因此本技能的产物必须是「原生 CSS 变量 + 普通 class」，
> 不得引入新依赖来实现这套风格。

---

## 1. 什么该用、什么不该用

**用**：内容承载层（卡片、面板、侧栏、表格容器）、浮层（弹窗、下拉、命令面板、Toast）、
导航与工具栏、生成任务的进度与预览界面、需要「层次感但不喧哗」的任何区域。

**不用**：

| 场景 | 原因 | 替代 |
| --- | --- | --- |
| 视频/图片成片预览的画布、全屏播放器 | 玻璃层会降低画面保真度，且 blur 与视频合成开销大 | 纯色/纯黑画布 + 细描边 |
| 大段可读长文（剧本正文、分镜台词） | 半透明底 + 背景透出会持续干扰阅读 | 不透明内容底（`--surface-solid`） |
| 长列表中成千上万个 item | 每项一层 blur 会拖垮滚动帧率 | 容器级一层玻璃，内部用描边/底色区分 |
| 数据密集表格的行内高亮 | 玻璃叠加后对比度不可控 | 实色行背景 + accent 左边线 |

> 判定口诀：**玻璃只用于「浮在内容之上」的容器，不用于「内容本身」。**

---

## 2. 设计令牌（唯一来源）

令牌全部定义在 `skills/frontend-glass-ui/tokens.css`，落地时复制或 `@import` 进
`apps/web/src/index.css`。**禁止在组件里写死颜色、模糊半径、圆角、阴影**。

### 2.1 基础色（继承仓库现状，不要另起一套）

| 令牌 | 值 | 用途 | 与现有 `index.css` 的关系 |
| --- | --- | --- | --- |
| `--bg-sunken` | `#0a0c10` | 页面最底层（画布） | 新增，比现状再暗一档 |
| `--bg-base` | `#0f1115` | 页面主背景 | 沿用 `index.css:10` 的 `body` 底色 |
| `--bg-raised` | `#14171d` | 内容区 | 由现状 `#171a21` 提暗一档 |
| `--surface-solid` | `#171a21` | 不透明卡片 / 长文底 | 沿用 `index.css:34` 的 `.card` 底色 |
| `--fg-strong` | `#eef0f3` | 标题 | 新增，比正文亮一档 |
| `--fg-default` | `#e8eaed` | 正文 | 沿用 `index.css:11` |
| `--fg-muted` | `#9aa0a6` | 次要信息 | 沿用 `index.css:27` |
| `--fg-faint` | `#6b7178` | 占位 / 禁用 | 新增 |
| `--hairline` | `rgba(255,255,255,.08)` | 1px 描边 | 由 `index.css:31` 的实色 `#2a2e36` 改为半透明 |
| `--danger` | `#e0766e` | 错误 | 保留 `index.css:59` 的色相，降饱和 |

### 2.2 玻璃层（三级，不要发明第四级）

| 层 | 用在哪 | 类名 | 模糊 | 底色 | 边框 |
| --- | --- | --- | --- | --- | --- |
| 1 | 常规卡片、面板、侧栏 | `.glass` | `--glass-1-blur` 12px | `--glass-1-bg` `rgba(255,255,255,.045)` | `--glass-1-border` `rgba(255,255,255,.08)` |
| 2 | 悬浮工具条、下拉、Toast | `.glass--raised` | `--glass-2-blur` 20px | `--glass-2-bg` `rgba(255,255,255,.065)` | `--glass-2-border` `rgba(255,255,255,.11)` |
| 3 | 模态、命令面板、抽屉 | `.glass--overlay` | `--glass-3-blur` 28px | `--glass-3-bg` `rgba(24,27,34,.72)` | `--glass-3-border` `rgba(255,255,255,.14)` |

层级越高，模糊与不透明度同步上升 —— 这是「空间纵深」的唯一表达方式。

第 3 级故意用**深底 + 高不透明**而不是更透明的白：模态上的文字必须最先被读清，
玻璃感由模糊提供，不能靠"更透"来营造。

`--glass-1-filter` / `--glass-2-filter` / `--glass-3-filter` 是把 blur 与 saturate
打包好的组合值，直接写给 `backdrop-filter`，不要在组件里再拼一遍。

### 2.3 强调色（单色相，两个语义角色）

| 令牌 | 值 | 规则 |
| --- | --- | --- |
| `--accent` | `#d6a75c`（低饱和暖琥珀） | 唯一色相；链接、选中项、进度条、主按钮共用 |
| `--accent-soft` | `rgba(214,167,92,.14)` | 选中态 / 徽标底色 |
| `--accent-ring` | `rgba(214,167,92,.45)` | focus ring 外圈 |
| `--accent-contrast` | `#1a1207` | 琥珀底上的文字色 |
| `--cta` / `--cta-hover` | `#d6a75c` / `#e3bf8a` | 主行动按钮的语义别名，**不引入第二个色相** |

为什么是暖琥珀而不是蓝/紫：漫剧平台的内容是影像，暖调与成片画面同色系；
而靛蓝→紫色渐变是 AI 生成 UI 最典型的廉价信号（见 §5 反例）。

一屏内强调色着色的**像素占比目标 < 5%**。多色渐变、双强调色、彩色图标组一律禁止。

### 2.4 圆角 / 间距 / 字号 / 动效

- 圆角：`6 / 10 / 14 / 20`（`--radius-sm/md/lg/xl`）。`pill`（999px）**只**用于标签与开关。
  卡片一律 `--radius-lg`（14），浮层用 `--radius-lg` 或 `--radius-xl`，按钮用 `--radius-sm`（6）。
- 间距：4 的倍数 `4/8/12/16/24/32/48/64`。组件内边距至少 16；卡片间距 16 或 24，不混用。
- 字号阶梯（px）：`12 / 13 / 14 / 16 / 20 / 24 / 32`。**中文正文 ≥ 14**，12 仅限辅助标注。
  行高：正文 1.6，标题 1.3。字重只用 `400 / 500`，标题最多 `600`。
- 动效：`--dur-fast 120ms` / `--dur-base 180ms` / `--dur-slow 240ms`，
  曲线 `cubic-bezier(.2,0,0,1)`。只允许 `opacity` 与 `transform`，
  **禁止**对 `backdrop-filter` / `box-shadow` 做 transition（每帧重算，掉帧）。

---

## 3. 实现范式（原生 CSS）

```css
/* 正例：一层玻璃容器 */
.glass-card {
  background: var(--glass-1-bg);
  border: 1px solid var(--glass-1-border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
  backdrop-filter: var(--glass-1-filter);
  -webkit-backdrop-filter: var(--glass-1-filter);
}

/* 必须同时给不支持 backdrop-filter 的浏览器回退，否则文字会糊在花背景上 */
@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
  .glass-card { background: var(--surface-solid); }
}

/* 用户开启「减少透明度」时，玻璃降级为实色 */
@media (prefers-reduced-transparency: reduce) {
  .glass-card { background: var(--surface-solid); backdrop-filter: none; }
}
```

要点：

1. 玻璃元素**背后必须有内容**（背景图、渐变、列表、画布）。纯色页面上放玻璃卡片 = 只有
   一层半透明灰，看起来是「脏」而不是「高级」。此时应改用 `--surface-solid` + 细描边。
2. 一个 `position: relative` 的容器内不要嵌套两层以上 blur。
3. 滚动容器上的 blur 用 `position: sticky` 的**固定高度条**，不要给每个 item 加。
4. 遮罩（模态背板）用 `rgba(0,0,0,.48)`，**不要**再叠 blur —— 内层已有 `.glass--overlay`。
5. 只用 `box-shadow` 表达浮起，**不要**同时加发光 `0 0 Npx accent`（俗气的主要来源）。

---

## 4. 正例 / 反例对照

| 维度 | ✅ 正例 | ❌ 反例 | 为什么 |
| --- | --- | --- | --- |
| 配色 | 深灰底 + 单色暖琥珀强调 | 紫→粉渐变、彩虹渐变文字 | 渐变是最快的「AI 生成感」信号 |
| 玻璃 | 1 层卡片玻璃 + 背后的内容微透 | 全屏 `blur(40px)`、卡片里再套玻璃卡片 | 叠层模糊成本翻倍且视觉浑浊 |
| 阴影 | 一级柔和阴影 `var(--shadow-md)` | 三层阴影 + 发光 + 内阴影同时用 | 三重强调 = 没有重点 |
| 边框 | 1px 半透明白 | 2px 高饱和描边 + 外发光 | 描边越亮，越像「网页游戏按钮」 |
| 圆角 | 卡片 14，按钮 6，标签 pill | 所有元素 999px | 圆角是层级信号，滥用则层级消失 |
| 字重 | 标题 600、正文 400 | 全部 700/800 + 全大写 + 字间距放大 | 全是重音 = 没有重音 |
| 动效 | hover 只改 `background` + 120ms | hover 同时位移、缩放、发光、旋转 | 一个交互只给一个反馈 |
| 图标 | 统一 1.5px 线性、24px 网格 | emoji 当图标、混用实心/线性 | 图标风格不统一会立刻显得廉价 |
| 留白 | 卡片内 20~24px，区块间 32~48px | 密集堆砌、元素贴边 | 高级感 ≈ 留白率 |
| 空态 | 一行说明 + 一个主操作 | 大插画 + 三行营销文案 + 两个按钮 | 空态是工作界面，不是落地页 |

---

## 5. 组件约定

- **卡片** `GlassCard`：`.glass`；有标题时标题 16/`--weight-semibold`，正文 14/`--fg-muted`；
  卡片内最多一个主操作，其余降级为文字按钮。
- **弹窗/抽屉** `GlassDialog`：`.glass--overlay` + 背板 `rgba(0,0,0,.48)`；
  必须实现焦点陷阱、`Esc` 关闭、`aria-modal="true"`、关闭后焦点回到触发元素。
- **工具栏** `GlassToolbar`：`.glass--raised`，`position: sticky; top: 0`，高度 56，内部按钮 32×32。
- **进度**：生成任务是长耗时流程，用「阶段列表 + 当前阶段细进度条」，进度条高 2px、
  颜色 `--accent`；不要用旋转大 loading 遮住整个页面。
- **表单**：输入框底 `var(--glass-1-bg)`，聚焦时描边变 `var(--accent-ring)` + 1px 内阴影，
  不要改高度（会导致布局跳动）。

---

## 6. 可访问性与性能硬约束（不满足即视为不合格）

1. 正文对比度 ≥ 4.5:1，大字（≥ 20px）≥ 3:1 —— 玻璃底上要按**最亮可能背景**核算。
2. `:focus-visible` 必须有可见环：`outline: 2px solid var(--accent); outline-offset: 2px`。
3. `prefers-reduced-motion: reduce` 时所有过渡时长归零。
4. 一屏内同时存在的 blur 层 ≤ 3；滚动列表禁止逐项 blur。
5. 移动端（`max-width: 768px`）把 `--glass-*` 的 blur 降到 ≤ 12px，或直接切 `--surface-solid`。
6. 不引入任何新的 npm 依赖（图标用内联 SVG，动效用 CSS）。

---

## 7. 交付前自检清单

- [ ] 所有颜色/圆角/间距/时长都取自令牌，组件内无硬编码色值
- [ ] 玻璃层背后确实有内容；纯色区域已改用 `--surface-solid`
- [ ] 已写 `@supports not (backdrop-filter)` 与 `prefers-reduced-transparency` 回退
- [ ] 一屏 blur 层 ≤ 3，无嵌套 blur
- [ ] 焦点可见、`Esc` 可关、模态有 `aria-modal`
- [ ] 字号阶梯内取值，中文正文 ≥ 14px
- [ ] 强调色只出现于 CTA / 选中 / 进度
- [ ] 无渐变背景、无发光阴影、无 emoji 图标、无三重强调
- [ ] `pnpm --filter @cdrama/web typecheck` 与 `build` 通过

---

## 8. 调用方式

| 谁 | 怎么用 |
| --- | --- |
| 人 | 直接读本文件 + `tokens.css`，按第 5 节组件约定写页面 |
| Agent（通用） | 在任务开始时读取 `skills/frontend-glass-ui/SKILL.md`，把第 6、7 节当作验收标准 |
| Claude Code / 支持 Skills 的客户端 | 把 `skills/frontend-glass-ui/` 复制或软链到 `.claude/skills/`，靠 frontmatter 的 `description` 自动触发 |
| 代码 | `@import "./tokens.css";`（或把令牌并入 `apps/web/src/index.css`），组件参考 `examples/` |

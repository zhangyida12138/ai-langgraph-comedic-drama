# skills

本目录存放**可复用的作业规范**（agent 与人都能直接执行的文件），与 `docs/` 的区别：

- `docs/` = 事实与决策（架构、接口、ADR、部署）；
- `skills/` = 做法与标准（怎么写、什么算合格、交付前查什么）。

## 现有技能

| 技能 | 目录 | 触发场景 | 状态 |
| --- | --- | --- | --- |
| 磨砂玻璃 · 简约高级感前端 | `frontend-glass-ui/` | 新建/修改任何前端页面、组件、配色、布局、动效、空态；或出现「磨砂玻璃 / 玻璃拟态 / 高级感 / 视觉不统一」等表述 | v1，已落地 |

## 调用约定

### 1. 人工使用

打开 `<技能>/SKILL.md`，按「设计令牌 → 实现范式 → 正例/反例 → 交付前自检清单」顺序执行；
需要代码时取 `examples/` 下的参考实现。

### 2. Agent 使用

任务涉及前端时，**先读** `skills/<技能>/SKILL.md` 再动手，并把其中的「硬约束」与
「自检清单」当作验收标准，而不是参考建议。技能文件优先于模型的默认审美偏好。

### 3. Claude Code 等支持 Skills 的客户端

`SKILL.md` 带 YAML frontmatter（`name` + `description`），可按客户端约定挂载：

```powershell
# 在仓库根目录执行（Windows）
New-Item -ItemType Directory -Force .claude\skills | Out-Null
Copy-Item -Recurse -Force skills\frontend-glass-ui .claude\skills\
```

挂载后由 `description` 中的触发词自动命中，无需在 prompt 里重复描述风格。

### 4. 与代码的绑定

令牌文件 `frontend-glass-ui/tokens.css` 是**唯一色值来源**。落地时在
`apps/web/src/index.css` 顶部 `@import` 或直接合并，组件内不得再硬编码颜色与圆角。

## 新增技能的格式要求

```
skills/<技能名>/
  SKILL.md          # 必须：frontmatter(name, description) + 适用/不适用 + 规则 + 自检清单
  tokens.*          # 可选：该技能产出的唯一事实来源（颜色/间距/枚举）
  examples/         # 可选：可复制的正例；反例写进 SKILL.md 的对照表
```

`SKILL.md` 必须包含：**适用场景**、**不适用的场景及替代方案**、**硬约束（可验证）**、
**交付前自检清单**。只写「要好看、要高级」的形容不给分。

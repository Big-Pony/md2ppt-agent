# PPT 生成 Prompt 设计优化方案

## 背景

当前 md2ppt-agent 生成的 PPT 存在四个主要质量问题：
1. 内容溢出/拥挤
2. 配色/风格不够专业
3. 版面布局单一
4. 信息层级不清晰

通过分析 `docs/Kimi_Agent_PPT设计规范` 中的调研内容，筛选出可直接提升生成质量的设计规则，融入现有 `Design.yaml` 的 prompt 模板中。

## 方案选择

**A+B 结合方案**：同时优化 `planning_system`（规划阶段）和 `slide_system`（单页生成阶段），预估新增 ~1200 tokens/次调用（planning_system +400 tokens 一次性，slide_system +800 tokens/页）。

## 修改范围

仅修改 `Design.yaml` 文件中的以下 prompt 区块（中文和英文版本）：
- `planning_system`（parallel 模式规划阶段）
- `slide_system`（parallel 模式单页生成阶段）

**显式排除**：`react` 模式的 `system` 字段（Design.yaml 第 1-74 行）不在本次优化范围内。原因：parallel 模式是推荐模式且使用量占绝大多数，react 模式后续可单独迭代。

---

## 第一部分：`planning_system` 增强

### 插入位置

在现有的「字体规则」（第 132-133 行）之后、「CSS 骨架生成规则」（第 134 行）之前。顺序为：60-30-10 配色法则 → 场景化配色参考 → 内容密度预规划。

### 新增内容

#### 1. 60-30-10 配色法则

```
配色比例法则（60-30-10）：
- 60% 主色（--c-bg）：背景、大面积区域，奠定基调
- 30% 辅助色（--c-secondary）：区块、装饰、次要元素
- 10% 强调色（--c-accent）：重点数据、核心标题、CTA
- 对比度建议（软约束，依赖 LLM 自觉遵守，无自动验证机制）：正文与背景对比度 ≥ 4.5:1
```

#### 2. 场景化配色参考

```
场景化配色参考（当用户未指定风格时，根据文稿内容自动匹配）：
- 商务/汇报：深蓝灰(#2C3E50) + 中性灰(#95A5A6) + 警示红(#E74C3C)
- 学术/研究：深蓝(#003366) + 浅蓝(#6699CC) + 深红(#C0392B)
- 科技/产品：深紫黑(#1A1A2E) + 深蓝(#16213E) + 玫红(#E94560)
- 教育/培训：绿色(#27AE60) + 灰色(#7F8C8D) + 橙色(#F39C12)
```

#### 3. 内容密度预规划

在 slides 输出格式说明附近增加：

```
每页内容量预估（指导 LLM 在规划时的内部思考，不产生额外 JSON 字段）：
- 规划时预估每页的内容量，确保不超出单页承载能力
- 核心原则：一页一核心 —— 每页只传达一个核心观点或结论
- 内容多的话题拆分为多页，而非堆在一页
- 每页 key_points 建议 ≤ 5 条，source_paragraphs 控制在核心段落
```

---

## 第二部分：`slide_system` 增强

### 插入位置

在 `</html2pptx 约束规则>` 之后、`<设计 token 使用规则>` 之前，新增一个 `<设计原则>` 区块。

### 新增内容

```
<设计原则>
内容密度控制（违反会导致内容溢出或阅读体验差）：
- 一页一核心：单页只阐述一个核心观点或结论
- 正文文字 ≤ 8 行，每行 ≤ 20 个中文字符（table/timeline 版式除外，但仍需确保不溢出）
- 内容区域面积 ≤ 页面的 70%，留白 ≥ 30%
- 内容超量时优先精简要点数量，其次缩小字号，禁止压缩间距
  （此条替换原 <布局安全> 第 4 条中的类似表述，避免重复）

视觉层级（确保信息主次分明）：
- 一级：页面标题/核心数字 → --fs-xl 或 --fs-2xl + --c-primary + bold
- 二级：主要内容/要点 → --fs-md 或 --fs-lg + --c-text
- 三级：辅助说明/描述 → --fs-sm + --c-text-muted
- 四级：来源/脚注/注释 → --fs-xs + opacity:0.5
- 相邻层级字号比 ≥ 1.3x，确保层级差异可感知

布局设计原则：
- 对比：标题与正文字号比 ≥ 1.5x；重要元素用 --c-accent 突出
- 对齐：所有元素基于网格对齐，同级元素边缘严格对齐
- 亲密性：相关内容紧密分组（间距 --sp-xs ~ --sp-sm），不同组间用 --sp-lg 或分隔线区分
- 重复：相同层级元素保持一致的字号、颜色、间距
</设计原则>
```

---

## 利弊分析

### 有利影响

| 改善点 | 对应规则 | 预期效果 |
|-------|---------|---------|
| 减少溢出/拥挤 | 内容密度硬约束（≤8行/≤70%） | LLM 有明确数值限制，主动精简内容 |
| 配色更专业 | 60-30-10 + 场景化推荐 + WCAG 对比度 | 配色比例协调，场景匹配更精准 |
| 版面更丰富 | CRAP 布局原则 + 对比/对齐要求 | 增强视觉变化和设计感 |
| 层级更清晰 | 4 级视觉层级体系 + 字号比约束 | 信息主次分明，重点突出 |

### 不利影响

| 风险 | 说明 | 缓解措施 |
|------|------|---------|
| Token 成本增加 | planning +400 tokens（一次性），slide +800 tokens（每页，含重试时也会携带） | 规则已精简到最小有效集；最差情况（3次重试）额外消耗 ~2400 tokens/页 |
| 规则冲突 | 密度限制可能与内容完整性冲突 | "优先精简要点"给了 LLM 明确的取舍方向 |
| 创意受限 | 更多硬约束可能限制 LLM 的创意发挥 | 约束集中在布局安全和信息层级，装饰/版式仍然自由 |
| 中英文差异 | 英文版需同步更新 | 设计文档中包含英文对照 |

---

## 不适用的调研内容（排除项）

以下内容虽然在调研文档中有价值，但 **不适合** 加入本项目 prompt：

| 内容 | 排除原因 |
|------|---------|
| 动画/过渡效果 | HTML→PPTX 转换不支持动画 |
| 中文特定字体（微软雅黑/宋体/黑体等） | 项目限制为跨平台安全字体 |
| 3D/沉浸式设计 | HTML→PPTX 无法实现 |
| 母版设置规范 | 本项目用 CSS token 骨架替代母版机制 |
| 导出/演讲者备注规范 | 不在生成阶段的控制范围 |
| 图表类型选择指南 | 当前项目不生成数据图表（仅 table 版式） |
| 12列网格系统 | 已有 CSS grid 工具类，不需要重复 |

---

## 实施步骤

1. 修改 `Design.yaml` 中 `planning_system.zh` — 增加 60-30-10 法则、场景化配色、内容密度预规划
2. 修改 `Design.yaml` 中 `planning_system.en` — 英文对照
3. 修改 `Design.yaml` 中 `slide_system.zh` — 增加设计原则区块，同时删除 `<布局安全>` 第 4 条中的重复内容
4. 修改 `Design.yaml` 中 `slide_system.en` — 英文对照
5. 本地测试验证效果

## 实施细节：与现有规则的协调

### `slide_system` 布局安全第 4 条处理

现有内容（第 273 行）：
```
内容量大时主动精简要点数量或缩小字号，确保所有内容在 {{ body_size }} 内完整显示
```
**处理方式**：删除此条，由新增 `<设计原则>` 中的"内容密度控制"替代（更具体、有量化指标）。

**英文版同步处理**：删除 `slide_system.en` 中 `<html2pptx constraints>` 第 4 条最后一行（Design.yaml 第 340 行）：
```
If content is heavy, reduce the number of key points or decrease font size to ensure everything fits within {{ body_size }}
```
由新增 `<design principles>` 中的 "Content density control" 替代。

### `<设计原则>` 位置选择理由

放在 `</html2pptx 约束规则>` 之后、`<设计 token 使用规则>` 之前，原因：
- html2pptx 约束是硬性技术限制（必须遵守），设计原则是质量提升指导（应当遵守），token 使用规则是样式实现细节 —— 按约束强度递减排列
- 设计原则引用了 token 变量名（--fs-xl、--c-accent 等），放在 token 规则之前可以让 LLM 先理解"为什么用这些变量"，再看"如何使用这些变量"

---

## 英文对照文本

### planning_system.en 新增内容

```
Color proportion rule (60-30-10):
- 60% primary (--c-bg): background and large areas, sets the overall tone
- 30% secondary (--c-secondary): blocks, decorations, secondary elements
- 10% accent (--c-accent): key data, core titles, CTA
- Contrast suggestion (soft constraint, no auto-verification): text-to-background contrast ≥ 4.5:1

Scene-based color reference (auto-match based on document content when user doesn't specify style):
- Business/report: navy gray(#2C3E50) + neutral gray(#95A5A6) + alert red(#E74C3C)
- Academic/research: deep blue(#003366) + light blue(#6699CC) + deep red(#C0392B)
- Tech/product: dark purple(#1A1A2E) + dark blue(#16213E) + magenta(#E94560)
- Education/training: green(#27AE60) + gray(#7F8C8D) + orange(#F39C12)

Per-slide content estimation (guides LLM internal reasoning, no extra JSON fields):
- Estimate content volume per slide during planning to avoid exceeding single-slide capacity
- Core principle: one core per page — each slide conveys only one core message or conclusion
- Split content-heavy topics across multiple slides rather than cramming into one
- Limit key_points to ≤ 5 per slide, keep source_paragraphs to core excerpts
```

### slide_system.en 新增内容

```
<design principles>
Content density control (violations cause overflow or poor readability):
- One core per page: each slide conveys only one core message or conclusion
- Body text ≤ 8 lines, ≤ 20 CJK characters per line (table/timeline layouts exempt, but must still avoid overflow)
- Content area ≤ 70% of slide, whitespace ≥ 30%
- When content overflows: first reduce number of points, then reduce font size; never compress spacing
  (This replaces the similar rule in <layout safety> section 4)

Visual hierarchy (ensure clear information priority):
- Level 1: page title / key numbers → --fs-xl or --fs-2xl + --c-primary + bold
- Level 2: main content / points → --fs-md or --fs-lg + --c-text
- Level 3: supplementary notes → --fs-sm + --c-text-muted
- Level 4: sources / footnotes → --fs-xs + opacity:0.5
- Adjacent level font-size ratio ≥ 1.3x for perceptible hierarchy

Layout design principles:
- Contrast: title-to-body font-size ratio ≥ 1.5x; highlight key elements with --c-accent
- Alignment: all elements align to grid; same-level elements share strict edge alignment
- Proximity: group related content tightly (gap --sp-xs ~ --sp-sm); separate groups with --sp-lg or dividers
- Repetition: same-level elements use consistent font-size, color, and spacing
</design principles>
```

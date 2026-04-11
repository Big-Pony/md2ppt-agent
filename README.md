# md2ppt Agent

从 Markdown 文稿一键生成 PPT 幻灯片。

**核心特性：**

- **两阶段并行架构** — 全局规划 + 并发生成，相比传统 ReAct 串行模式 token 消耗降低 90%、耗时缩短 60-85%
- **双层视觉校验** — 结构解析 + Playwright 像素级溢出检测，自动修复不合规页面
- **CSS 骨架注入** — 按内容自动生成设计 token，跨页风格一致且每份文稿风格各异
- **多模型适配** — 统一适配器层抹平厂商差异，支持 Kimi / DeepSeek / OpenAI / Qwen 等
- **灵活部署** — CLI、HTTP API、Docker 三种方式开箱即用

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt

# html2pptx 转换依赖（Node.js）
cd html2pptx && npm install
```

### 2. 配置模型

将`config.yaml.demo`改为 `config.yaml`并编辑其中内容（至少配置主模型）：

```yaml
adapter: kimi
base_url: "https://api.moonshot.cn/v1"
model: "kimi-k2.5"
api_key: "sk-xxx"
```

> 更多模型配置选项见 [模型配置](#模型配置) 章节。

### 3. 准备输入文件

将 Markdown 文稿和配套图片放在**同一个干净目录**下，程序会自动复制该目录中的所有图片到工作区。

```
my-slides/
├── 讲义.md
├── cover.png
└── images/
    ├── fig1.png
    └── fig2.png
```

### 4. 运行

```bash
# parallel 模式（推荐）
python3 main.py \
  -i ./input-demo/讲义.md \
  -o ./output/test_033001 \
  --prompt "请根据文稿内容制作幻灯片"

# react 模式（原 ReAct 循环）
python3 main.py \
  -i ./my-slides/讲义.md \
  -o ./output \
  --mode react
```

输出文件在 `./output/output.pptx`。

## 完整参数

```
--input,  -i   输入 Markdown 文件路径（必填）
--output, -o   输出目录路径（默认: ./output）
--config, -c   LLM 配置文件路径（默认: config.yaml）
--language, -l 语言: zh / en（默认: zh）
--aspect-ratio 幻灯片比例: 16:9 / 4:3 / A1-A4（默认: 16:9）
--prompt, -p   自定义生成要求（默认: 请根据文稿内容制作幻灯片）
--mode, -m     生成模式: parallel / react（默认: parallel）
--concurrency  parallel 模式最大并发数（默认: 5）
--max-retries  parallel 模式每页最大重试次数（默认: 3）
--fix-history  [调试] 开启重试历史记录（见下方说明，默认: 关闭）
```

### `--fix-history`（调试参数）

开启后，每次重试时会将当前页**所有历史失败记录**（attempt 编号 + 错误描述）一并附在修复 prompt 中，让 LLM 看到"前几次尝试了什么、为什么还不够"，从而避免重复相同的修复思路。

```bash
python3 main.py -i ./slides.md -o ./output --fix-history
```

> **注意**：每次重试会多携带约 200-400 tokens 的历史记录，`max-retries` 越大消耗越多。建议仅在本地调试时开启。

## 模型配置

### config.yaml 完整示例

```yaml
# 主模型（必填，其余模型未配置时兜底）
adapter: kimi
base_url: "https://api.moonshot.cn/v1"
model: "kimi-k2.5"
api_key: "sk-xxx"

# 纯文本模型（可选）：规划 + 首次生成 + 无截图修复
# base_url / api_key 不填则继承主模型
text_model:
  adapter: deepseek
  base_url: "https://api.deepseek.com"
  model: "deepseek-chat"
  api_key: "sk-xxx"

# 视觉模型（可选）：有截图的修复调用，不配置则使用主模型
# vision_model:
#   adapter: kimi
#   model: "kimi-k2.5"
```

### 模型路由规则

在同等效果下，将大量文本调用路由到更便宜的文本模型，可显著降低 token 成本。

| 调用场景                 | 使用模型                        |
| ------------------------ | ------------------------------- |
| Phase 1 规划             | `text_model`（未配置→主模型）   |
| Phase 2 首次生成         | `text_model`（未配置→主模型）   |
| 修复（无截图，结构问题） | `text_model`（未配置→主模型）   |
| 修复（有截图，视觉问题） | `vision_model`（未配置→主模型） |

### 支持的适配器

| adapter     | 模型示例          | parallel | react | 说明                                       |
| ----------- | ----------------- | -------- | ----- | ------------------------------------------ |
| `kimi`      | moonshot-v1-32k   | ✅       | ✅    | Kimi 官方 API，兼容性最好，支持图片渲染    |
| `kimi-code` | kimi-for-coding   | ✅       | ✅    | Kimi Code（Claude Code 工具集成专用）      |
| `deepseek`  | deepseek-reasoner | ✅       | ❌    | 不支持 tool calling，HTML 图片引用可能空白 |
| `deepseek`  | deepseek-chat     | ✅       | ✅    |                                            |
| `openai`    | gpt-4o            | ✅       | ✅    |                                            |
| `minimax`   | MiniMax-Text-01   | ✅       | ✅    | MiniMax API（api.minimaxi.com）            |

> **注意**：`deepseek-reasoner` 不支持 tool calling，只能用于 `parallel` 模式。

### 适配器层设计

适配器层的核心作用是**抹平模型差异**。无论底层模型是否支持 Structured Output、Tool Calling，还是响应中混合了 `<think>` 推理块，适配器都能通过标准化接口处理干净，使编排器无需关心底层细节。

新增模型仅需 4 步：

1. 继承 `ModelAdapter` 创建子类（如 `DeepSeekAdapter`）
2. 根据模型特性覆盖特定方法（如 `clean_response()` 剥离推理块、`supports_structured_output` 标识等）
3. 在 `_ADAPTER_REGISTRY` 中注册
4. 在 `config.yaml` 中配置 `adapter: xxx`

## 部署

### HTTP API

通过 FastAPI 将 PPT 生成能力暴露为 HTTP 接口，支持同步和异步两种调用模式。

**启动：**

```bash
pip install -r requirements.txt
python3 -m uvicorn api:app --host 0.0.0.0 --port 8000
```

Swagger UI：http://localhost:8000/docs

**接口列表：**

| 方法   | 路径                        | 说明                           |
| ------ | --------------------------- | ------------------------------ |
| `GET`  | `/health`                   | 健康检查                       |
| `POST` | `/generate/sync`            | 同步生成，直接返回 PPTX 文件流 |
| `POST` | `/generate/async`           | 异步生成，立即返回 `task_id`   |
| `GET`  | `/tasks/{task_id}`          | 查询任务状态                   |
| `POST` | `/tasks/batch`              | 批量查询任务状态（最多 500 个）|
| `GET`  | `/tasks/{task_id}/download` | 下载已完成任务的 PPTX          |

**请求参数（sync / async 共用，`multipart/form-data`）：**

| 参数           | 类型                       | 默认值                       | 说明                    |
| -------------- | -------------------------- | ---------------------------- | ----------------------- |
| `file`         | UploadFile（.md）          | 必填                         | Markdown 文稿，最大 1MB |
| `prompt`       | str                        | `"请根据文稿内容制作幻灯片"` | 自定义提示语            |
| `language`     | `zh` / `en`                | `zh`                         | 语言                    |
| `aspect_ratio` | `16:9` / `4:3` / `A1`~`A4` | `16:9`                       | 幻灯片比例              |
| `mode`         | `parallel` / `react`       | `parallel`                   | 生成模式                |
| `concurrency`  | int（1-20）                | `5`                          | 并发数（parallel 模式） |
| `max_retries`  | int（0-10）                | `3`                          | 每页最大重试次数        |
| `fix_history`  | bool                       | `false`                      | [调试] 开启重试历史记录 |

**调用示例：**

```bash
# 同步生成（等待完成，直接下载）
curl -X POST http://localhost:8000/generate/sync \
  -F "file=@slides.md" \
  -F "prompt=制作幻灯片，内容简洁" \
  -o output.pptx

# 异步生成
TASK_ID=$(curl -s -X POST http://localhost:8000/generate/async \
  -F "file=@slides.md" | python3 -c "import sys,json; print(json.load(sys.stdin)['task_id'])")

# 查询状态
curl http://localhost:8000/tasks/$TASK_ID

# 下载结果
curl http://localhost:8000/tasks/$TASK_ID/download -o output.pptx
```

**任务状态与 TTL：**

- 任务状态流转：`pending → running → done / failed`
- 已完成任务文件在 24 小时后自动清理（可通过 `TASK_TTL_SECONDS` 环境变量调整）

### Docker 部署

**快速启动：**

```bash
# 复制并填写环境变量
cp .env.example .env
# 编辑 .env，填入 LLM_API_KEY 等字段

# 构建并启动
docker compose up -d

# 验证
curl http://localhost:8000/health
```

**配置方式：**

方式一：环境变量（推荐，优先级更高）

```env
LLM_ADAPTER=kimi
LLM_BASE_URL=https://api.moonshot.cn/v1
LLM_MODEL=kimi-k2.5
LLM_API_KEY=sk-your-key-here
LLM_CONTEXT_WINDOW=128000
TASK_TTL_SECONDS=86400
CLEANUP_INTERVAL=300
```

方式二：挂载配置文件（fallback）

```yaml
volumes:
  - ./config.yaml:/app/config.yaml
```

**配置优先级：**

```
$LLM_API_KEY 存在 → 动态生成 /app/config.yaml（优先）
      ↓ 否
/app/config.yaml 存在 → 直接使用（挂载文件）
      ↓ 否
启动失败，输出错误提示
```

**workspaces 持久化：**

`docker-compose.yml` 已将 `./workspaces` 挂载为 volume，任务文件在容器重启后仍可访问（直到 TTL 到期自动清理）。

## 工作原理

### parallel 模式（两阶段并行，推荐）

```mermaid
flowchart TD
    A([Markdown 文稿 + 图片]) --> B

    subgraph Phase1["Phase 1 — 规划（单次 LLM 调用）"]
        B[读取文稿 & 扫描图片] --> C[LLM 全局规划]
        C --> D["DesignPlan JSON\n页数 / 每页标题+要点+版式\n整体配色 & 字体方案"]
    end

    D --> E

    subgraph Phase2["Phase 2 — 并行生成（asyncio.Semaphore）"]
        E["拆分 N 个 SlideOutline"] --> F1 & F2 & FN
        F1["Slide 1\nLLM 生成 HTML"]
        F2["Slide 2\nLLM 生成 HTML"]
        FN["Slide N\nLLM 生成 HTML"]

        F1 & F2 & FN --> V

        subgraph Validate["每页双层校验（validate_slide_visual）"]
            V["① html2pptx 结构校验"] -->|通过| W
            W["② Playwright JS 溢出检测\n· 竖向/横向内容溢出\n· overflow:hidden 裁剪\n· 元素坐标快照"]
            V -->|失败| R
            W -->|有问题| R
            R["LLM 修复\n附截图 + 元素坐标快照"] --> V
        end

        W -->|通过| G["slide_N.html ✅"]
    end

    G --> H["html2pptx CLI（Node.js + pptxgenjs）"]
    H --> I([output.pptx])
```

**关键设计点：**

- **上下文隔离**：每页 LLM 调用的上下文固定在 ~1-2K tokens，不随页数增长
- **并发控制**：`asyncio.Semaphore(concurrency)` 限制同时进行的 LLM 调用数，默认 5
- **双层校验**：先做结构解析校验，再用 Playwright 真实渲染做像素级溢出检测
- **精准修复上下文**：修复时同时提供截图（视觉感知）+ 元素坐标快照（像素级定量信息），帮助 LLM 做出精确修复
- **CSS 骨架注入**：Phase 1 根据文稿内容（或用户指定风格）生成一份设计 token 骨架，所有页共享；Phase 2 直接使用 token 变量，保证跨页视觉一致，同时让每份演示文稿拥有独立风格

**与 react 模式的效果对比：**

| 指标          | react 模式     | parallel 模式         |
| ------------- | -------------- | --------------------- |
| Prompt tokens | ~950K          | ~80K（-90%）          |
| 端到端耗时    | ~14 min        | ~2-6 min              |
| 页数控制      | Agent 自由发挥 | Planning 阶段精确决定 |

#### 单页生成状态机

```mermaid
stateDiagram-v2
    [*] --> 生成HTML : 首次（attempt 1）
    生成HTML --> 结构校验 : html2pptx --validate

    结构校验 --> 视觉校验 : ✅ 结构合法
    结构校验 --> 修复HTML : ❌ 解析失败

    视觉校验 --> 成功 : ✅ 无溢出/裁剪
    视觉校验 --> 修复HTML : ❌ 检测到问题\n附截图 + 坐标快照

    修复HTML --> 结构校验 : attempt N+1
    修复HTML --> 失败 : 超过 max-retries

    成功 --> [*]
    失败 --> [*]
```

#### 视觉校验与修复上下文详解

**溢出检测（4 种类型）：**

Playwright 渲染后通过 JS 检测以下问题，任一触发即进入修复循环：

| 检测类型               | 说明                                                  |
| ---------------------- | ----------------------------------------------------- |
| 纵向 body 溢出         | `body.scrollHeight > slideH`                          |
| 横向 body 溢出         | `body.scrollWidth > slideW`                           |
| 元素底边/右边越界      | `rect.bottom > slideH` 或 `rect.right > slideW`       |
| `overflow:hidden` 裁剪 | 容器设置了裁剪但内容超出（纵向/横向），内容被静默截断 |

**修复上下文 — 元素坐标快照：**

触发修复时，除截图外还附带一份结构化的元素布局快照，格式示例：

```
画布：1280×720px
元素布局（有问题优先，面积降序）：
  <div.content> (60,145)→(1220,559) [行数:28/21容量] {overflow=hidden} ⚠️ 纵向裁剪+117px
  <div.left-column> (60,145)→(734,559) [行数:22/21容量]
  <p> (60,590)→(1220,627) [行数:2/1容量] {fs=13px,lh=18.2px}
  <h1.title> (458,48)→(828,98) {fs=36px}
  ...
```

每条记录包含：

- **坐标范围** `(x1,y1)→(x2,y2)` — 元素在画布上的精确位置
- **文本行数分析** `[行数:实际/容量]` — 实际渲染行数 vs 容器最大容纳行数，超出时直接指出需削减多少行
- **关键 CSS** `{fs=,lh=,overflow=,pad=}` — 仅输出影响布局的非默认值（字号、行高、溢出模式、内边距）
- **溢出 delta** `⚠️ 纵向裁剪+117px` — 量化超出像素数，给 LLM 提供精确修复目标

排序规则：有问题的元素排最前，其次按面积降序（大容器优先于小装饰元素），最多输出 50 条。

#### CSS 骨架注入：风格一致性与多样性

**设计动机：**

无骨架时，LLM 在每页独立发明 CSS，导致跨页间距、字号、圆角随机漂移——颜色虽然对了，细节却不统一。直接用固定模板又会让所有演示文稿千篇一律。

CSS 骨架方案的核心是**按内容生成设计系统，而不是固定模板**：

- Phase 1 规划时，同时生成一份 `:root{}` CSS 变量骨架（设计 token）
- 骨架通过两个信号决定风格：**用户 prompt 中有风格描述则遵循，没有则根据文稿内容自动推断**
- 所有页 HTML 共享这份骨架，跨页视觉一致；不同文稿得到不同骨架，风格各异

**骨架内容：**

骨架只包含 `:root{}` CSS 变量，不包含任何选择器规则：

```css
:root {
  /* 颜色 */
  --c-bg: #f5f7fa;
  --c-primary: #1e3a5f;
  --c-secondary: #4a6fa5;
  --c-accent: #e07a5f;
  --c-text: #2d3748;
  --c-text-muted: #718096;
  /* 字体 */
  --f-title: "Arial", sans-serif;
  --f-body: "Arial", sans-serif;
  /* 间距（密度随风格调整：学术宽松/科技紧凑） */
  --sp-xs: 8px;
  --sp-sm: 14px;
  --sp-md: 24px;
  --sp-lg: 40px;
  --sp-xl: 60px;
  /* 字号（基准随风格调整） */
  --fs-xs: 14px;
  --fs-sm: 16px;
  --fs-md: 18px;
  --fs-lg: 22px;
  --fs-xl: 32px;
  --fs-2xl: 44px;
  /* 风格 token */
  --radius: 4px; /* 0=严肃 / 4-8px=商务 / 12px+=活泼 */
  --shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
}
```

Phase 2 每页生成时，HTML `<style>` 中首先注入该骨架，LLM 使用变量名而非硬编码颜色值。

此外，`slide_system` 中内置了一组布局工具类（`.cols-2`、`.cols-3`、`.cols-6-4` 等），LLM 可直接使用，无需每页重写 grid CSS。

**风格对比示例：**

同一份学术讲义，自动推断 vs 用户指定"赛博朋克科技感"的骨架差异：

| token         | 自动推断（学术风） | 用户指定（赛博朋克） |
| ------------- | ------------------ | -------------------- |
| `--c-bg`      | `#f5f7fa` 浅灰白   | `#0a0a12` 深黑       |
| `--c-primary` | `#1e3a5f` 深蓝     | `#00f0ff` 霓虹青     |
| `--c-accent`  | `#e07a5f` 暖橙     | `#39ff14` 荧光绿     |
| `--radius`    | `4px` 商务感       | `0px` 冷峻感         |
| `--sp-xl`     | `60px` 宽松        | `48px` 紧凑          |

### react 模式（ReAct 循环）

```mermaid
flowchart LR
    A([开始]) --> B[read_file\n读取 Markdown]
    B --> C[thinking\n制定设计方案]
    C --> D[write_file\n生成 slide_N.html]
    D --> E[inspect_slide\n结构校验]
    E -->|有问题| D
    E -->|通过| F{还有页面?}
    F -->|是| D
    F -->|否| G[finalize\n指定 slides 目录]
    G --> H["html2pptx 转换"]
    H --> I([output.pptx])
```

Agent 通过 tool calling 串行完成每一步，上下文随对话轮次累积（适合页数少、需要精细控制的场景）。

## 项目结构

```
lite-presenter/
├── main.py           # 入口脚本
├── api.py            # HTTP API（FastAPI）
├── orchestrator.py   # parallel 模式编排器
├── agent.py          # react 模式 ReAct Agent
├── adapters.py       # 模型适配器层
├── typings.py        # 数据模型（DesignPlan、SlideOutline 等）
├── llm.py            # LLM 客户端
├── tools.py          # 本地工具（inspect_slide、html2pptx 等）
├── Design.yaml       # 所有 prompt 模板
├── config.yaml       # LLM 配置（不要提交到 git）
├── Dockerfile        # 容器镜像
├── docker-compose.yml
├── entrypoint.sh     # 容器启动脚本
├── .env.example      # 环境变量模板
└── html2pptx/        # HTML → PPTX 转换（Node.js）
```

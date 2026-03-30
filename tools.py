"""本地工具函数 — 替代 sandbox + MCP server"""

import asyncio
import os
import re
from pathlib import Path
from typing import Literal

from log import debug, warning, info

# ============ Node.js 依赖检测 ============
_REQUIRED_PACKAGES = ("fast-glob", "minimist", "pptxgenjs")
_SCRIPT_DIR = Path(__file__).parent / "html2pptx"
_CACHE_HTML2PPTX_DIR = Path.home() / ".cache/deeppresenter/html2pptx"
_NODE_MODULE_CANDIDATES = (
    _SCRIPT_DIR / "node_modules",
    _CACHE_HTML2PPTX_DIR / "node_modules",
)

_NODE_PATH = None
for _p in _NODE_MODULE_CANDIDATES:
    if all((_p / pkg).exists() for pkg in _REQUIRED_PACKAGES):
        _NODE_PATH = str(_p)
        break


# ============ convert_html_to_pptx (精简版) ============

async def convert_html_to_pptx(
    html_inputs: Path | str | list[Path | str],
    output_pptx: Path | str | None = None,
    aspect_ratio: Literal["16:9", "4:3", "A1", "A2", "A3", "A4"] = "16:9",
    soft_parsing: bool = False,
):
    """Convert HTML files to PPTX, or validate HTML if output_pptx is None."""
    if _NODE_PATH is None:
        raise FileNotFoundError(
            "Node.js dependencies not found. "
            f"Please run: cd {_SCRIPT_DIR} && npm install {' '.join(_REQUIRED_PACKAGES)}"
        )
    script_path = _SCRIPT_DIR / "html2pptx_cli.js"
    if not script_path.exists():
        raise FileNotFoundError(f"html2pptx CLI not found at {script_path}")

    validate_only = output_pptx is None
    output_path = None if validate_only else Path(output_pptx)

    html_dir: Path | None = None
    html_files: list[str] = []

    if isinstance(html_inputs, (str, Path)):
        input_path = Path(html_inputs)
        if not input_path.exists():
            raise FileNotFoundError(f"HTML input does not exist: {input_path}")
        if input_path.is_dir():
            html_dir = input_path
        else:
            html_files = [str(input_path.resolve())]
    else:
        for item in html_inputs:
            item_path = Path(item)
            if not item_path.exists():
                raise FileNotFoundError(f"HTML input does not exist: {item_path}")
            if item_path.is_dir():
                if html_dir is not None or html_files:
                    raise ValueError("html_inputs cannot mix directories and files")
                html_dir = item_path
            else:
                html_files.append(str(item_path.resolve()))

    if html_dir is None and not html_files:
        raise ValueError("No HTML inputs provided")

    env = os.environ.copy()
    env["NODE_PATH"] = _NODE_PATH

    cmd = ["node", str(script_path.resolve()), "--layout", aspect_ratio]
    if html_dir is not None:
        cmd.extend(["--html_dir", str(html_dir.resolve())])
    else:
        for html_file in html_files:
            cmd.extend(["--html", html_file])

    if validate_only:
        cmd.append("--validate")
    else:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd.extend(["--output", str(output_path)])

    if soft_parsing:
        cmd.append("--soft")

    process = await asyncio.create_subprocess_exec(
        *cmd,
        env=env,
        cwd=str(script_path.parent),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    if process.returncode != 0:
        details = (stderr or stdout or b"").decode("utf-8", errors="replace").strip()
        if "Cannot find module" in details:
            raise RuntimeError(
                "html2pptx Node dependencies are missing. "
                f"Try: cd {_SCRIPT_DIR} && npm install {' '.join(_REQUIRED_PACKAGES)}"
            )
        raise RuntimeError(f"html2pptx failed: {details.split('at html2pptx (')[0]}")


_SLIDE_VIEWPORT: dict[str, tuple[int, int]] = {
    "16:9": (1280, 720),
    "4:3": (960, 720),
    "A1": (2244, 3178),
    "A2": (1587, 2244),
    "A3": (1122, 1587),
    "A4": (794, 1123),
}

# JS：检测超出幻灯片边界的元素（含横向溢出 + overflow:hidden 裁剪）
_OVERFLOW_CHECK_JS = """
([slideW, slideH]) => {
    const issues = [];
    const tol = 3;

    if (document.body.scrollHeight > slideH + tol) {
        issues.push(
            `内容高度溢出：渲染高度 ${document.body.scrollHeight}px，` +
            `超出幻灯片高度 ${slideH}px（溢出 ${document.body.scrollHeight - slideH}px）`
        );
    }
    if (document.body.scrollWidth > slideW + tol) {
        issues.push(
            `内容宽度溢出：渲染宽度 ${document.body.scrollWidth}px，` +
            `超出幻灯片宽度 ${slideW}px（溢出 ${document.body.scrollWidth - slideW}px）`
        );
    }

    const seenB = new Set(), seenR = new Set(), seenCY = new Set(), seenCX = new Set();
    document.querySelectorAll('*').forEach(el => {
        if (el === document.body || el === document.documentElement) return;
        if (el.classList && el.classList.contains('speaker-notes')) return;
        const rect = el.getBoundingClientRect();
        if (rect.height === 0 || rect.width === 0) return;
        const cls = el.className && typeof el.className === 'string'
            ? '.' + el.className.trim().split(/\\s+/)[0] : '';
        const key = el.tagName + cls;

        if (rect.bottom > slideH + tol && !seenB.has(key)) {
            seenB.add(key);
            issues.push(
                `元素 <${el.tagName.toLowerCase()}${cls}> 底边 ${Math.round(rect.bottom)}px 超出幻灯片高度 ${slideH}px`
            );
        }
        if (rect.right > slideW + tol && !seenR.has(key)) {
            seenR.add(key);
            issues.push(
                `元素 <${el.tagName.toLowerCase()}${cls}> 右边 ${Math.round(rect.right)}px 超出幻灯片宽度 ${slideW}px`
            );
        }

        const style = window.getComputedStyle(el);
        if ((style.overflowY === 'hidden' || style.overflowY === 'clip')
                && el.scrollHeight > el.clientHeight + tol && !seenCY.has(key)) {
            seenCY.add(key);
            issues.push(
                `元素 <${el.tagName.toLowerCase()}${cls}> 内容被纵向裁剪` +
                `（clientHeight=${el.clientHeight}px，scrollHeight=${el.scrollHeight}px，` +
                `隐藏 ${el.scrollHeight - el.clientHeight}px）`
            );
        }
        if ((style.overflowX === 'hidden' || style.overflowX === 'clip')
                && el.scrollWidth > el.clientWidth + tol && !seenCX.has(key)) {
            seenCX.add(key);
            issues.push(
                `元素 <${el.tagName.toLowerCase()}${cls}> 内容被横向裁剪` +
                `（clientWidth=${el.clientWidth}px，scrollWidth=${el.scrollWidth}px，` +
                `隐藏 ${el.scrollWidth - el.clientWidth}px）`
            );
        }
    });
    return issues;
}
"""

# JS：导出元素坐标快照（供 AI fix 时参考）
# 输出格式：坐标 + 溢出 delta + 文本行数分析 + 关键 CSS（仅非默认值）
# 排序策略：有问题的元素优先，其次按面积降序，最多 50 条
_LAYOUT_DUMP_JS = """
([slideW, slideH]) => {
    const tol = 3;

    // 收集所有可见元素
    const all = Array.from(document.querySelectorAll('*')).filter(el => {
        if (el === document.body || el === document.documentElement) return false;
        if (el.classList && el.classList.contains('speaker-notes')) return false;
        const r = el.getBoundingClientRect();
        return r.width >= 20 && r.height >= 10;
    });

    // 计算每个元素的问题列表 + 关键信息，便于排序和输出
    const entries = all.map(el => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        const tag = el.tagName.toLowerCase();
        const cls = el.className && typeof el.className === 'string'
            ? ('.' + el.className.trim().split(/\\s+/)[0]) : '';

        // 问题标记
        const flags = [];
        if (rect.bottom > slideH + tol)
            flags.push(`底边溢出+${Math.round(rect.bottom - slideH)}px`);
        if (rect.right > slideW + tol)
            flags.push(`右边溢出+${Math.round(rect.right - slideW)}px`);
        if ((style.overflowY === 'hidden' || style.overflowY === 'clip')
                && el.scrollHeight > el.clientHeight + tol)
            flags.push(`纵向裁剪+${el.scrollHeight - el.clientHeight}px`);
        if ((style.overflowX === 'hidden' || style.overflowX === 'clip')
                && el.scrollWidth > el.clientWidth + tol)
            flags.push(`横向裁剪+${el.scrollWidth - el.clientWidth}px`);

        // 文本行数分析（仅对含文本的叶子节点或直接持有文本的容器）
        let lineInfo = '';
        const text = el.innerText ? el.innerText.trim() : '';
        if (text.length > 0) {
            const lhRaw = parseFloat(style.lineHeight);
            const fs = parseFloat(style.fontSize);
            const lh = isNaN(lhRaw) ? fs * 1.2 : lhRaw;
            if (lh > 0) {
                const rendered = Math.round(el.scrollHeight / lh);
                const capacity = Math.floor(el.clientHeight / lh);
                if (rendered > capacity && capacity > 0)
                    lineInfo = `行数:${rendered}/${capacity}容量`;
                else if (rendered > 1)
                    lineInfo = `行数:${rendered}`;
            }
        }

        // 关键 CSS（仅输出非默认值，减少噪音）
        const cssHints = [];
        const fs2 = style.fontSize;
        if (fs2 && fs2 !== '16px') cssHints.push(`fs=${fs2}`);
        const lh2 = style.lineHeight;
        if (lh2 && lh2 !== 'normal' && lh2 !== style.fontSize) cssHints.push(`lh=${lh2}`);
        if (style.whiteSpace && style.whiteSpace !== 'normal' && style.whiteSpace !== 'nowrap')
            cssHints.push(`ws=${style.whiteSpace}`);
        // overflow 仅在非 visible 时输出（visible 是默认值）
        const oy = style.overflowY, ox = style.overflowX;
        if (oy && oy !== 'visible' && ox && ox !== 'visible' && oy === ox)
            cssHints.push(`overflow=${oy}`);
        else {
            if (oy && oy !== 'visible') cssHints.push(`overflow-y=${oy}`);
            if (ox && ox !== 'visible') cssHints.push(`overflow-x=${ox}`);
        }
        // padding 仅在有值时输出（用简写）
        const pt = style.paddingTop, pr = style.paddingRight,
              pb = style.paddingBottom, pl = style.paddingLeft;
        if (pt !== '0px' || pr !== '0px' || pb !== '0px' || pl !== '0px') {
            if (pt === pb && pr === pl)
                cssHints.push(`pad=${pt}/${pr}`);
            else
                cssHints.push(`pad=${pt}/${pr}/${pb}/${pl}`);
        }

        return {
            el, tag, cls, rect, flags, lineInfo, cssHints,
            hasIssue: flags.length > 0 || lineInfo.includes('/'),
            area: rect.width * rect.height,
        };
    });

    // 排序：有问题的先，其次按面积降序（大容器优先）
    entries.sort((a, b) => {
        if (a.hasIssue !== b.hasIssue) return a.hasIssue ? -1 : 1;
        return b.area - a.area;
    });

    const rows = [];
    for (const e of entries.slice(0, 50)) {
        const x1 = Math.round(e.rect.left), y1 = Math.round(e.rect.top);
        const x2 = Math.round(e.rect.right), y2 = Math.round(e.rect.bottom);
        const parts = [`<${e.tag}${e.cls}> (${x1},${y1})→(${x2},${y2})`];
        if (e.lineInfo) parts.push(`[${e.lineInfo}]`);
        if (e.cssHints.length) parts.push(`{${e.cssHints.join(',')}}`);
        if (e.flags.length) parts.push('⚠️ ' + e.flags.join('; '));
        rows.push('  ' + parts.join(' '));
    }
    return `画布：${slideW}×${slideH}px\\n元素布局（有问题优先，面积降序）：\\n` + rows.join('\\n');
}
"""


# 禁止使用的 HTML 标签
_FORBIDDEN_TAGS_RE = re.compile(
    r'<\s*(label|mark|figure|figcaption|blockquote|cite|abbr|time|details|summary|dl|dt|dd)\b',
    re.IGNORECASE,
)

# 网络字体引用
_WEB_FONT_RE = re.compile(
    r'fonts\.googleapis\.com|@font-face',
    re.IGNORECASE,
)


def pre_validate_html(html_content: str, expected_body_size: str = "1280x720") -> list[str]:
    """轻量级 HTML 预校验，只检测高置信度问题。

    返回问题列表，空列表表示通过。
    """
    issues = []

    # 1. 检测禁止的 HTML 标签
    for match in _FORBIDDEN_TAGS_RE.finditer(html_content):
        tag = match.group(1).lower()
        issues.append(
            f"[预校验] 使用了禁止的标签 <{tag}>，"
            f"该标签在 PPT 中不会被识别，内容将丢失。"
            f"请用 <div>/<span> + CSS 替代"
        )

    # 2. 检测网络字体引用
    if _WEB_FONT_RE.search(html_content):
        issues.append(
            "[预校验] 检测到网络字体引用（@font-face 或 Google Fonts），"
            "容器内无网络访问，字体将加载失败。请使用跨平台安全字体"
        )

    # 3. 检测 body 尺寸声明是否存在
    w, h = expected_body_size.split("x")
    if f"width:{w}px" not in html_content.replace(" ", "") or \
       f"height:{h}px" not in html_content.replace(" ", ""):
        # 不作为错误，而是检查 body 尺寸是否完全缺失
        if "body" in html_content and ("width:" not in html_content or "height:" not in html_content):
            issues.append(
                f"[预校验] body 可能缺少固定尺寸声明（期望 {w}x{h}px），"
                "这会导致幻灯片尺寸异常"
            )

    return issues


async def validate_slide_visual(
    html_path: Path,
    aspect_ratio: Literal["16:9", "4:3", "A1", "A2", "A3", "A4"] = "16:9",
    browser=None,
) -> tuple[list[str], bytes | None, str | None]:
    """Playwright 截图 + JS 溢出检测 + 元素坐标快照。
    返回 (issues, screenshot_bytes, layout_info)。若 Playwright 未安装则返回 ([], None, None)。
    browser: 可传入已启动的 Browser 实例以复用（避免每次冷启动），为 None 时自行创建并关闭。
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        debug("Playwright 未安装，跳过视觉验证。运行 `playwright install chromium` 以启用。")
        return [], None, None

    w, h = _SLIDE_VIEWPORT.get(aspect_ratio, (1280, 720))

    async def _run(br) -> tuple[list[str], bytes, str]:
        page = await br.new_page(viewport={"width": w, "height": h})
        try:
            await page.goto(
                f"file://{html_path.absolute()}",
                wait_until="load",
                timeout=10000,
            )
            issues: list[str] = await page.evaluate(_OVERFLOW_CHECK_JS, [w, h])
            layout_info: str = await page.evaluate(_LAYOUT_DUMP_JS, [w, h])
            screenshot: bytes = await page.screenshot()
        finally:
            await page.close()
        return issues, screenshot, layout_info

    if browser is not None:
        return await _run(browser)

    async with async_playwright() as p:
        br = await p.chromium.launch()
        try:
            return await _run(br)
        finally:
            await br.close()





# ============ Mermaid 渲染 ============

# mermaid.js 本地路径候选
_MERMAID_JS_CANDIDATES = [
    _SCRIPT_DIR / "node_modules" / "mermaid" / "dist" / "mermaid.min.js",
]

_MERMAID_DIV_RE = re.compile(
    r'<div\s+class="mermaid"[^>]*>(.*?)</div>',
    re.DOTALL,
)


def _find_mermaid_js() -> Path | None:
    """查找本地 mermaid.min.js 文件。"""
    # 先检查已知候选路径
    for p in _MERMAID_JS_CANDIDATES:
        if p.exists():
            return p
    # 兜底：递归搜索 node_modules 中的 mermaid.min.js
    for p in (_SCRIPT_DIR / "node_modules").rglob("mermaid.min.js"):
        return p
    return None


async def render_mermaid_in_html(html_path: Path, browser=None) -> bool:
    """扫描 HTML 中的 <div class="mermaid"> 块，渲染为 PNG 图片并替换为 <img> 标签。

    返回 True 表示有 mermaid 块被渲染，False 表示无需处理。
    """
    html = html_path.read_text(encoding="utf-8")
    matches = list(_MERMAID_DIV_RE.finditer(html))
    if not matches:
        return False

    mermaid_js_path = _find_mermaid_js()
    if mermaid_js_path is None:
        warning("[Mermaid] mermaid.min.js 未找到，跳过渲染。请运行: cd html2pptx && pnpm install")
        return False

    mermaid_js_content = mermaid_js_path.read_text(encoding="utf-8")
    codes = [m.group(1).strip() for m in matches]

    # 构造临时 HTML 页面（白色背景，每个图表独立 div）
    divs = "\n".join(
        f'<div id="mermaid-block-{i}" class="mermaid" style="display:inline-block;">{code}</div><br>'
        for i, code in enumerate(codes)
    )
    render_html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"></head>
<body style="background:white;padding:20px;">
{divs}
<script>{mermaid_js_content}</script>
<script>
mermaid.initialize({{ startOnLoad: false, theme: 'default', securityLevel: 'loose' }});
mermaid.run().then(() => {{ window.__mermaid_done = true; }}).catch(e => {{
    console.error('mermaid error:', e);
    window.__mermaid_done = true;
    window.__mermaid_error = e.message || String(e);
}});
</script>
</body></html>"""

    try:
        from playwright.async_api import async_playwright
    except ImportError:
        warning("[Mermaid] Playwright 未安装，跳过 mermaid 渲染")
        return False

    # PNG 输出目录与 HTML 同级
    output_dir = html_path.parent
    slide_stem = html_path.stem  # e.g. "slide_03"

    async def _run(br):
        page = await br.new_page(viewport={"width": 1280, "height": 2000})
        try:
            await page.set_content(render_html, wait_until="load", timeout=15000)
            await page.wait_for_function("window.__mermaid_done === true", timeout=15000)

            error = await page.evaluate("window.__mermaid_error || null")
            if error:
                warning(f"[Mermaid] 渲染错误: {error}")
                return False

            # 逐个截图为 PNG
            png_paths: list[str | None] = []
            for i in range(len(codes)):
                container = await page.query_selector(f"#mermaid-block-{i} svg")
                if container is None:
                    container = await page.query_selector(f"#mermaid-block-{i}")
                if container:
                    png_name = f"{slide_stem}_mermaid_{i}.png"
                    png_path = output_dir / png_name
                    await container.screenshot(path=str(png_path), omit_background=True)
                    png_paths.append(png_name)
                else:
                    png_paths.append(None)

            # 替换原始 HTML 中的 mermaid div 为 <img>
            result_html = html
            for match, png_name in zip(reversed(matches), reversed(png_paths)):
                if png_name:
                    replacement = (
                        f'<img src="{png_name}" '
                        f'style="max-width:100%;max-height:100%;object-fit:contain;" />'
                    )
                    result_html = result_html[:match.start()] + replacement + result_html[match.end():]

            html_path.write_text(result_html, encoding="utf-8")
            rendered_count = sum(1 for p in png_paths if p)
            info(f"[Mermaid] 渲染完成: {rendered_count}/{len(codes)} 个图表 → PNG")
            return rendered_count > 0
        finally:
            await page.close()

    if browser is not None:
        return await _run(browser)

    async with async_playwright() as p:
        br = await p.chromium.launch()
        try:
            return await _run(br)
        finally:
            await br.close()


def read_file(path: str, offset: int = 0, limit: int = 2000) -> str:
    """Read a file and return its contents. Supports offset and limit for large files.

    Args:
        path: The path to the file to read
        offset: The line number to start reading from (0-based)
        limit: The maximum number of lines to read
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    with open(file_path, encoding="utf-8") as f:
        lines = f.readlines()

    selected = lines[offset : offset + limit]
    # add line numbers
    numbered = []
    for i, line in enumerate(selected, start=offset + 1):
        numbered.append(f"{i:>6}\t{line.rstrip()}")
    return "\n".join(numbered)


def write_file(path: str, content: str) -> str:
    """Write content to a file. Creates parent directories if needed.

    Args:
        path: The path to the file to write
        content: The content to write
    """
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(content, encoding="utf-8")
    return f"Successfully wrote {len(content)} characters to {path}"


def list_directory(path: str = ".") -> str:
    """List files and directories at the given path.

    Args:
        path: The directory path to list
    """
    dir_path = Path(path)
    if not dir_path.is_dir():
        raise NotADirectoryError(f"Not a directory: {path}")
    entries = sorted(dir_path.iterdir(), key=lambda p: (p.is_file(), p.name))
    lines = []
    for entry in entries:
        prefix = "[DIR] " if entry.is_dir() else "      "
        lines.append(f"{prefix}{entry.name}")
    if not lines:
        return "(empty directory)"
    return "\n".join(lines)


def thinking(thought: str) -> str:
    """This tool is for explicitly reasoning about the current task state and next actions.

    Args:
        thought: Your current thinking and reasoning
    """
    debug(f"Thought: {thought}")
    return thought


async def inspect_slide(
    html_file: str,
    aspect_ratio: Literal["16:9", "4:3", "A1", "A2", "A3", "A4"] = "16:9",
) -> str:
    """Read the HTML file and validate it as a slide.

    Args:
        html_file: Path to the HTML file to inspect
        aspect_ratio: The aspect ratio for the slide
    """
    html_path = Path(html_file).absolute()
    if not html_path.is_file() or html_path.suffix != ".html":
        return f"HTML path {html_path} does not exist or is not an HTML file"
    try:
        await convert_html_to_pptx(html_path, aspect_ratio=aspect_ratio)
    except Exception as e:
        return str(e)
    return "This slide is valid."


def finalize(outcome: str, agent_name: str = "") -> str:
    """When all tasks are finished, call this function to finalize the loop.

    Args:
        outcome: The path to the final outcome file or directory.
    """
    path = Path(outcome)
    if not path.exists():
        return f"Outcome {outcome} does not exist"

    if agent_name == "Design":
        html_files = list(path.glob("*.html"))
        if len(html_files) <= 0:
            return "Outcome path should be a directory containing HTML files"
        if not all(f.stem.startswith("slide_") for f in html_files):
            return "All HTML files should start with 'slide_'"

    debug(f"Agent {agent_name} finalized the outcome: {outcome}")
    return outcome

"""A4 编排（async）：parse→规划→逐页并发 edit-in-place+校验+三级兜底→可编辑 pptx。"""
from __future__ import annotations
import asyncio, html, json, re
from pathlib import Path

from .parse import parse_pages
from .plan import plan_deck_a4
from .fill import fill_page_editmode, achat
from .gate import validate, fallback_svg
from .convert import svgs_to_pptx
from .templates import read_template

_FALLBACK_KEY = "vertical_list"


async def render_one(page_plan: dict, llm, *, chat_fn=achat) -> tuple[str, bool]:
    key = page_plan["key"]
    for attempt_key in (key, key, _FALLBACK_KEY):
        try:
            svg = await fill_page_editmode(attempt_key, page_plan, llm, chat_fn=chat_fn)
            ok, _ = await asyncio.to_thread(validate, svg)
            if ok:
                return svg, (attempt_key != key)
        except Exception:
            continue
    return fallback_svg(page_plan.get("title", "本页"), page_plan.get("items") or []), True


def _cover_headings(md: str) -> tuple[str, str]:
    """文稿第一页（首个 --- 前）的一级/二级标题 → 封面主标题/副标题。"""
    first = re.split(r"(?m)^\s*-{3,}\s*$", md, maxsplit=1)[0]
    h1 = h2 = ""
    for line in first.splitlines():
        s = line.strip()
        if not h1 and s.startswith("# "):
            h1 = s[2:].strip()
        elif not h2 and s.startswith("## "):
            h2 = s[3:].strip()
    return h1, h2


def render_cover_svg(title: str, subtitle: str) -> str:
    """确定性封面：只填主标题(#)/副标题(##)，跳过 LLM edit-in-place。

    杜绝弱模型在答辩风模板里臆造答辩人/指导老师/单位/日期，并保证多章封面一致。
    """
    svg = read_template("cover")
    svg = svg.replace("{{TITLE}}", html.escape(title or "", quote=False))
    svg = svg.replace("{{SUBTITLE}}", html.escape(subtitle or "", quote=False))
    # 兜底清空模板可能残留的其它占位（LOGO/AUTHOR/ADVISOR/INSTITUTION/DATE 等）
    svg = re.sub(r"\{\{[A-Z_]+\}\}", "", svg)
    return svg


async def generate_a4(md_path: str, out_path: str, llm, *, concurrency: int = 40,
                      chat_fn=achat) -> dict:
    md_text = Path(md_path).read_text(encoding="utf-8")
    pages = parse_pages(md_text)
    plan = await plan_deck_a4(pages, llm, chat_fn=chat_fn)
    cover_h1, cover_h2 = _cover_headings(md_text)
    out_dir = Path(out_path).parent
    out_dir.mkdir(parents=True, exist_ok=True)

    sem = asyncio.Semaphore(max(1, min(len(pages) or 1, concurrency)))

    async def work(i):
        async with sem:
            # 封面页确定性渲染：跳过 LLM，主标题=课程名(#)、副标题=章节名(##)，
            # 不出现主讲教师/答辩人/单位/日期等文稿未提供信息。
            if plan[i].get("key") == "cover" and cover_h1:
                return render_cover_svg(cover_h1, cover_h2), False
            return await render_one(plan[i], llm, chat_fn=chat_fn)

    results = await asyncio.gather(*[work(i) for i in range(len(pages))])

    svg_paths, fb_count = [], 0
    stem = Path(out_path).stem
    for i, (svg, fb) in enumerate(results):
        fb_count += 1 if fb else 0
        sp = out_dir / f"{stem}_p{i+1:02d}.svg"
        sp.write_text(svg, encoding="utf-8")
        svg_paths.append(sp)

    svgs_to_pptx(svg_paths, out_path)
    keys = [p["key"] for p in plan]
    Path(out_path).with_suffix(".keys.json").write_text(
        json.dumps(keys, ensure_ascii=False), encoding="utf-8")
    return {"pages": len(pages), "keys": keys, "fallback": fb_count, "out": str(out_path)}

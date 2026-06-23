"""A4 编排（async）：parse→规划→逐页并发 edit-in-place+校验+三级兜底→可编辑 pptx。"""
from __future__ import annotations
import asyncio, json
from pathlib import Path

from .parse import parse_pages
from .plan import plan_deck_a4
from .fill import fill_page_editmode, achat
from .gate import validate, fallback_svg
from .convert import svgs_to_pptx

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


async def generate_a4(md_path: str, out_path: str, llm, *, concurrency: int = 40,
                      chat_fn=achat) -> dict:
    pages = parse_pages(Path(md_path).read_text(encoding="utf-8"))
    plan = await plan_deck_a4(pages, llm, chat_fn=chat_fn)
    out_dir = Path(out_path).parent
    out_dir.mkdir(parents=True, exist_ok=True)

    sem = asyncio.Semaphore(max(1, min(len(pages) or 1, concurrency)))

    async def work(i):
        async with sem:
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

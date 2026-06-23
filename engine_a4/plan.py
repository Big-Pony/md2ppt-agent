"""A4 结构感知规划器（async）：每页选槽位匹配模板 + 把内容整形成槽位 + 结构页确定性指派 + 多样性。"""
from __future__ import annotations
import json, re
from .templates import POOL_KEYS, STRUCT, summary
from .slots import SLOT_META, template_type, subpool, shape_items
from .fill import achat, _clean_title

_DEFAULT = "vertical_list"
_TOC_RE = re.compile(r"目录|大纲|提纲|本章内容|agenda", re.I)


def page_content_load(page: dict) -> int:
    n = len(page.get("bullets") or [])
    if page.get("code"):
        n += 2
    return n


def parse_plan_json(raw: str) -> list:
    s = (raw or "").strip()
    a, b = s.find("["), s.rfind("]")
    if a < 0 or b < 0:
        raise ValueError(f"无JSON数组: {s[:120]!r}")
    return json.loads(s[a:b + 1])


def assign_structural(pages: list[dict]) -> dict[int, str]:
    n = len(pages)
    out: dict[int, str] = {}
    if n == 0:
        return out
    out[0] = "cover"
    out[n - 1] = "ending"
    for i in range(1, n - 1):
        p = pages[i]
        if _TOC_RE.search(p.get("title", "")):
            out[i] = "toc"
        elif page_content_load(p) == 0:
            out[i] = "chapter"
    return out


def map_unknown(struct_type: str | None) -> str:
    pool = subpool(struct_type) if struct_type else []
    return pool[0] if pool else _DEFAULT


def enforce_no_triple(keys: list[str], struct_idx: set[int]) -> list[str]:
    out = list(keys)
    for i in range(2, len(out)):
        if i in struct_idx:
            continue
        if out[i] == out[i - 1] == out[i - 2]:
            for alt in POOL_KEYS:
                if alt != out[i]:
                    out[i] = alt
                    break
    return out


def normalize_plan(raw_list: list, pages: list[dict]) -> list[dict]:
    n = len(pages)
    struct = assign_structural(pages)
    out: list[dict] = []
    for i in range(n):
        item = raw_list[i] if (i < len(raw_list) and isinstance(raw_list[i], dict)) else {}
        key = item.get("key")
        stype = item.get("type")
        if key not in POOL_KEYS:
            key = map_unknown(stype)
        title = _clean_title(item.get("title") or pages[i].get("title") or "本页") or "本页"
        items = [str(x) for x in (item.get("items") or pages[i].get("bullets") or [])]
        items = shape_items(key, items)
        out.append({"key": key, "title": title, "items": items,
                    "code": pages[i].get("code") or ""})
    # 结构页确定性覆盖（清空 items/code）
    for idx, kind in struct.items():
        out[idx] = {"key": kind,
                    "title": _clean_title(pages[idx].get("title") or kind) or kind,
                    "items": [], "code": ""}
    # 多样性：打散连续3页同模板（跳过结构页）
    keys = enforce_no_triple([o["key"] for o in out], set(struct))
    for i, k in enumerate(keys):
        if i not in struct:
            out[i]["key"] = k
            out[i]["items"] = shape_items(k, out[i]["items"])
    return out


_SYS = (
    "你是PPT版式规划器。我给你一章每页的标题与要点，以及一个模板库"
    "(每行 '模板key | 结构类型 | 何时选用')。对每一页：\n"
    "1) 判定其内在结构类型(list列表/compare对比/process流程/data数据/hierarchy层级/single单概念)；\n"
    "2) 从匹配该类型的模板里选一个最贴合的 key；\n"
    "3) 把本页内容整形成该模板的条目(items)：精炼成短句、数量与模板槽位相称、每条尽量短。\n"
    "只输出一个JSON数组，长度等于页数，元素为 "
    '{"type":"<结构类型>","key":"<模板key>","title":"<本页标题>","items":["...", "..."]}，'
    "不要解释、不要markdown。优先多样，避免整章同一个模板。"
)


async def plan_deck_a4(pages: list[dict], llm, *, chat_fn=achat) -> list[dict]:
    lines = []
    for i, p in enumerate(pages):
        load = page_content_load(p)
        bl = "；".join((p.get("bullets") or [])[:4])
        lines.append(f"第{i+1}页 标题《{p.get('title','')}》 要点数{load} 摘要：{bl}")
    pool_lines = "\n".join(
        f"{k} | {SLOT_META[k]['type']} | {summary(k)}" for k in POOL_KEYS
    )
    user = (f"模板库：\n{pool_lines}\n\n共{len(pages)}页：\n" + "\n".join(lines)
            + f"\n\n输出长度{len(pages)}的JSON数组。")
    try:
        raw = await chat_fn([{"role": "system", "content": _SYS},
                             {"role": "user", "content": user}], llm)
        raw_list = parse_plan_json(raw)
    except Exception:
        raw_list = []
    return normalize_plan(raw_list, pages)

"""A4 edit-in-place 填充（async）：把[模板SVG + 已成形槽位内容]喂模型，只改文字/数值。"""
from __future__ import annotations
import re
from .templates import read_template

SYS_A4 = (
    "你在对一个现成的 SVG 幻灯片模板做就地改写(edit-in-place)。规则：\n"
    "1) 只替换其中的示例文字和数值为我给的中文教学内容；\n"
    "2) 完整保留 <defs>、所有渐变/filter/阴影/图标、所有坐标、font-size、结构元素，不要改它们；\n"
    "3) 不新增任何元素(尤其不要加 mask/foreignObject/skew)；保持合法 XML，保留所有 id；\n"
    "4) 中文要简短到能放进原来的文字位置(原是英文，中文更宽，必要时精简措辞，宁可短不可溢出)；\n"
    "5) 条目/数据数量尽量与模板原有数量一致；按新数值在原图表区内调整比例；\n"
    "6) 只输出 SVG 源码本身，<svg 开头、</svg> 结尾，不要解释、不要 markdown。"
)


async def achat(messages, llm) -> str:
    """默认 chat_fn：经现有 llm.LLM 异步调用，取回纯文本内容。"""
    resp = await llm.run(messages)
    return resp.choices[0].message.content or ""


def extract_svg(raw: str) -> str:
    s = re.sub(r"^```(?:xml|svg)?\s*", "", (raw or "").strip())
    s = re.sub(r"\s*```$", "", s)
    a, b = s.find("<svg"), s.rfind("</svg>")
    if a < 0 or b < 0:
        raise ValueError(f"输出无SVG: {(raw or '')[:120]!r}")
    return s[a:b + 6]


def _clean_title(title: str) -> str:
    cleaned = re.sub(r"^幻灯片\s*\d+\s*[：:]\s*", "", title or "")
    return cleaned if cleaned else (title or "")


def build_user(template_svg: str, page_plan: dict) -> str:
    title = _clean_title(page_plan.get("title", "本页")) or "本页"
    items = page_plan.get("items") or []
    bullets = "\n".join(f"- {b}" for b in items) or "（无要点，按标题自行组织）"
    code = page_plan.get("code") or ""
    code_block = f"\n相关代码：\n{code}" if code else ""
    return (f"模板SVG：\n{template_svg}\n\n"
            f"教学主题：{title}\n要填的内容：\n{bullets}{code_block}")


async def fill_page_editmode(key: str, page_plan: dict, llm, *, chat_fn=achat) -> str:
    tpl = read_template(key)
    raw = await chat_fn(
        [{"role": "system", "content": SYS_A4},
         {"role": "user", "content": build_user(tpl, page_plan)}],
        llm,
    )
    return extract_svg(raw)

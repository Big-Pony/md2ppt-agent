"""A4 模板池：精选 ppt-master 内容模板 + academic_defense 结构页。"""
from __future__ import annotations
import json
from pathlib import Path

_ASSETS = Path(__file__).resolve().parent / "assets"
_CHARTS = _ASSETS / "charts"
_THEME = "academic_defense"

POOL_KEYS = [
    "vertical_list", "agenda_list", "icon_grid", "kpi_cards",
    "comparison_table", "comparison_columns", "matrix_2x2", "quadrant_text_bullets",
    "venn_diagram", "pros_cons_chart",
    "numbered_steps", "process_flow", "chevron_process", "timeline",
    "roadmap_vertical", "funnel_chart",
    "hub_spoke", "mind_map", "pyramid_chart", "fishbone_diagram", "layered_architecture",
    "bar_chart", "horizontal_bar_chart", "line_chart", "donut_chart", "radar_chart",
]

STRUCT = {
    "cover": "01_cover.svg",
    "toc": "02_toc.svg",
    "chapter": "02_chapter.svg",
    "ending": "04_ending.svg",
}

_INDEX = json.loads((_CHARTS / "charts_index.json").read_text(encoding="utf-8"))["charts"]


def summary(key: str) -> str:
    return _INDEX.get(key, {}).get("summary", "")


def read_template(key: str) -> str:
    if key in STRUCT:
        return (_ASSETS / "layouts" / _THEME / STRUCT[key]).read_text(encoding="utf-8")
    if key in POOL_KEYS:
        return (_CHARTS / f"{key}.svg").read_text(encoding="utf-8")
    raise KeyError(f"未知模板 key: {key}")


def pool_summary_block() -> str:
    return "\n".join(f"{k}: {summary(k)}" for k in POOL_KEYS)

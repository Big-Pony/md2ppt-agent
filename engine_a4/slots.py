"""A4 槽位元数据：模板结构类型 + 条目数/字数预算，供结构感知规划与内容整形。"""
from __future__ import annotations
import json
from pathlib import Path

STRUCT_TYPES = ["list", "compare", "process", "data", "hierarchy", "single"]

_META_PATH = Path(__file__).resolve().parent / "assets" / "slot_meta.json"
SLOT_META: dict[str, dict] = json.loads(_META_PATH.read_text(encoding="utf-8"))


def template_type(key: str) -> str:
    return SLOT_META.get(key, {}).get("type", "list")


def subpool(struct_type: str) -> list[str]:
    return [k for k, m in SLOT_META.items() if m.get("type") == struct_type]


def shape_items(key: str, items: list[str]) -> list[str]:
    meta = SLOT_META.get(key)
    if not meta:
        return list(items)
    cap = int(meta.get("max", len(items)))
    budget = int(meta.get("char_budget", 9999))
    out = []
    for it in items[:cap]:
        s = str(it)
        out.append(s[:budget])
    return out

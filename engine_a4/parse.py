"""markdown→pages：区分正文要点与讲师备注（备注进 notes），抽取代码块。"""
from __future__ import annotations
import re

_HEAD_BULLETS = re.compile(r"\*\*\s*(要点列表|要点)\s*[:：]?\s*\*\*")
_HEAD_NOTES = re.compile(r"\*\*\s*(讲师备注|备注)\s*[:：]?\s*\*\*")
_CODE = re.compile(r"```[a-zA-Z]*\n(.*?)```", re.S)


def parse_pages(md: str) -> list[dict]:
    blocks = [b for b in re.split(r"\n-{3,}\n", "\n" + md.strip() + "\n") if b.strip()]
    pages = []
    for block in blocks:
        code_m = _CODE.search(block)
        code = code_m.group(1).strip() if code_m else None
        body = _CODE.sub("", block)
        title = ""
        bullets: list[str] = []
        notes: list[str] = []
        mode = "bullets"
        for line in body.splitlines():
            s = line.strip()
            if not s:
                continue
            if _HEAD_NOTES.search(s):
                mode = "notes"
                continue
            if _HEAD_BULLETS.search(s):
                mode = "bullets"
                continue
            if not title and s.startswith("#"):
                raw = s.lstrip("#").strip()
                raw = re.sub(r"^封面[：:]\s*", "", raw)
                title = raw
                continue
            if s.startswith(("- ", "* ")):
                (notes if mode == "notes" else bullets).append(s[2:].strip())
            elif not title:
                title = s
        pages.append({"title": title, "bullets": bullets,
                      "notes": "\n".join(notes).strip(), "code": code})
    return pages

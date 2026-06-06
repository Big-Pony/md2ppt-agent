#!/usr/bin/env python3
"""课件 PPT 按章节并发生成 —— 原型脚本（零第三方依赖，标准库即可运行）。

链路：讲义/大纲(docx→文本) → LLM 拆章 → 按章并行(生成大纲+提交PPT任务) → 批量轮询 → 打包 zip。
每个函数对应一个 dify 节点类型，便于复刻为 dify 工作流。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path


# ============ 配置 ============

@dataclass
class LLMCfg:
    base_url: str
    api_key: str
    model: str


# ============ 纯工具函数 ============

_RE_THINK = re.compile(r"<think>[\s\S]*?</think>\s*")


def _strip_think(text: str) -> str:
    """剥离 qwen 思考模型可能残留的 <think>...</think> 块"""
    return _RE_THINK.sub("", text or "").strip()


def _parse_json_array(raw: str):
    """从 LLM 输出中提取 JSON 数组（容忍 ```json 代码块包裹与前后解释文字）"""
    s = (raw or "").strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    a, b = s.find("["), s.rfind("]")
    if a < 0 or b < 0:
        raise ValueError(f"未找到 JSON 数组: {raw[:200]!r}")
    return json.loads(s[a:b + 1])


_RE_P = re.compile(r"<w:p[ >].*?</w:p>", re.S)
_RE_T = re.compile(r"<w:t[^>]*>(.*?)</w:t>", re.S)


def _paragraphs_from_document_xml(xml: str) -> list[str]:
    """从 docx 的 word/document.xml 文本中提取非空段落"""
    out: list[str] = []
    for p in _RE_P.findall(xml):
        txt = "".join(_RE_T.findall(p))
        if txt.strip():
            out.append(txt)
    return out


def extract_docx_text(path: str) -> str:
    """读取 docx，返回按段落换行拼接的纯文本（测试桩：dify 中由工作流入参提供）"""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    return "\n".join(_paragraphs_from_document_xml(xml))


# ============ 章节切分 ============

def _slice_by_headings(text: str, headings: list[dict]) -> list[dict]:
    """按 LLM 识别出的章节标题，在原文中单调向后定位并切片。
    每个 heading: {"no", "title", "heading"}；返回 [{"no", "title", "content"}]。
    """
    positions: list[tuple[int, dict]] = []
    cursor = 0
    for h in headings:
        marker = (h.get("heading") or "").strip()
        idx = text.find(marker, cursor) if marker else -1
        if idx < 0:
            mt = re.search(r"第\s*%d\s*章" % int(h["no"]), text[cursor:])
            idx = (cursor + mt.start()) if mt else -1
        if idx < 0:
            continue
        positions.append((idx, h))
        cursor = idx + 1

    chapters: list[dict] = []
    for i, (idx, h) in enumerate(positions):
        end = positions[i + 1][0] if i + 1 < len(positions) else len(text)
        chapters.append({
            "no": int(h["no"]),
            "title": h.get("title", "").strip(),
            "content": text[idx:end].strip(),
        })
    return chapters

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
import sys
import time
import urllib.error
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
    章节标题须独立成行：定位时锚定行首（行首或换行之后），避免正文中"详见第N章"之类的
    内联引用被误判为分界。定位不到的标题会跳过并打印告警到 stderr。
    """
    positions: list[tuple[int, dict]] = []
    cursor = 0
    for h in headings:
        marker = (h.get("heading") or "").strip()
        idx, matched_len = -1, 1
        seg = text[cursor:]
        # 1) 行首锚定的精确匹配
        if marker:
            mt = re.search(r"(?:^|\n)" + re.escape(marker), seg)
            if mt:
                start = mt.start()
                idx = cursor + start + (1 if seg[start] == "\n" else 0)
                matched_len = len(marker)
        # 2) 回退：行首锚定的「第N章」正则
        if idx < 0:
            try:
                no_int = int(h["no"])
            except (ValueError, TypeError, KeyError):
                no_int = None
            if no_int is not None:
                mt = re.search(r"(?:^|\n)\s*第\s*%d\s*章" % no_int, seg)
                if mt:
                    start = mt.start()
                    idx = cursor + start + (1 if seg[start] == "\n" else 0)
                    matched_len = mt.end() - mt.start()
        if idx < 0:
            print(f"[warn] 未在讲义中定位到章节: no={h.get('no')} title={h.get('title')!r}",
                  file=sys.stderr)
            continue
        positions.append((idx, h))
        cursor = idx + max(1, matched_len)

    chapters: list[dict] = []
    for i, (idx, h) in enumerate(positions):
        end = positions[i + 1][0] if i + 1 < len(positions) else len(text)
        try:
            no_out = int(h["no"])
        except (ValueError, TypeError, KeyError):
            no_out = h.get("no")
        chapters.append({
            "no": no_out,
            "title": (h.get("title") or "").strip(),
            "content": text[idx:end].strip(),
        })
    return chapters


# ============ LLM 调用 ============

def llm_chat(messages: list[dict], llm: LLMCfg, *, temperature: float = 0.3,
             max_tokens: int = 4096, timeout: int = 300) -> str:
    """调用 OpenAI 兼容 /chat/completions，返回去思考块后的文本内容。"""
    url = llm.base_url.rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": llm.model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {llm.api_key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")
        raise RuntimeError(f"LLM HTTP {e.code}: {detail[:300]}") from e
    if not data.get("choices"):
        raise RuntimeError(f"LLM 返回空 choices: {json.dumps(data, ensure_ascii=False)[:300]}")
    return _strip_think(data["choices"][0]["message"]["content"])


# ============ Prompt ============

SPLIT_PROMPT = """你是教材结构解析专家。我会给你一份课程讲义全文，请识别出其中**真正的章节标题**，输出全部章节的有序列表。

# 识别规则
- 真正的章节标题形如「第 N 章：标题」「第N章 标题」，独立成行，是该章正文的起始。
- 正文中**引用其它教材**的「第X章」（如"《Java 核心技术》第 3 章""参考第 5 章"）**不是**本讲义的章节标题，必须忽略。
- 按出现顺序，从第 1 章开始连续编号。

# 输出格式
只输出一个 JSON 数组，不要任何解释、不要 markdown 代码块。每个元素：
{"no": 章节序号(整数), "title": "章节标题(不含'第N章'前缀)", "heading": "讲义中该章标题行的原文(尽量逐字，含'第N章'前缀)"}

示例：
[{"no":1,"title":"Java 语言概述","heading":"第 1 章：Java 语言概述"}]"""

OUTLINE_PROMPT = """# 角色
你是一位资深课程教学设计专家，精通教材分析与课件结构化呈现。

# 任务
基于我提供的「本章讲义内容」，为该章生成一份 Markdown 课件大纲；「教学大纲」作为参考，确保内容与课程目标、重点难点对齐。

# 核心要求
1. 基于讲义提取本章核心知识点、定义、原理、案例、示例。
2. 若讲义内容不足以支撑"至少 15 张幻灯片"，可结合教学大纲与课程知识体系合理补充（须与本章目标一致、不与讲义矛盾）。
3. 本章课件**至少 15 张幻灯片**，可增至 20 张以上。
4. 每张幻灯片包含：标题、展开说明的要点列表（非仅关键词）、讲师备注（含教学建议与用时参考）。

# 推荐结构（可调整顺序与数量，封面页必须在第一页）
- 封面页（课程名称、章节标题）
- 课程导入 / 学习目标
- 核心概念解析（每个概念可拆为 2 张：概念解析 + 深入剖析/应用拓展）
- 案例分析（1-3 个案例，每个 2-3 张）
- 互动环节 / 课堂练习（至少 1 个）
- 知识结构图 / 重难点总结
- 常见误区与答疑
- 拓展知识 / 前沿动态
- 本章小结
- 课后任务与预习

# 输出格式
- 只输出 Markdown，不要任何额外解释。
- 用 `---` 分隔每一张幻灯片，第一页为封面页。"""


# ============ 组合：拆章 / 生成大纲 ============

def split_chapters(lecture_text: str, llm: LLMCfg) -> list[dict]:
    """LLM 识别章节标题 → 代码切片。返回 [{"no","title","content"}]。"""
    raw = llm_chat(
        [{"role": "system", "content": SPLIT_PROMPT},
         {"role": "user", "content": lecture_text}],
        llm, temperature=0.0, max_tokens=4096,
    )
    headings = _parse_json_array(raw)
    return _slice_by_headings(lecture_text, headings)


def gen_outline(chapter: dict, syllabus: str, llm: LLMCfg) -> str:
    """为单章生成课件 Markdown 大纲。
    注意：用字符串拼接而非 str.format —— 讲义/大纲正文含大量 {} （Java 代码），format 会报错。
    """
    user = (
        "# 教学大纲（参考，用于对齐课程目标）\n" + syllabus +
        "\n\n# 本章信息\n第 " + str(chapter["no"]) + " 章：" + chapter["title"] +
        "\n\n# 本章讲义内容\n" + chapter["content"] +
        "\n\n请为本章生成课件大纲（Markdown，用 --- 分隔每页，封面页在第一页，至少 15 页）。"
    )
    return llm_chat(
        [{"role": "system", "content": OUTLINE_PROMPT},
         {"role": "user", "content": user}],
        llm, temperature=0.4, max_tokens=8192,
    )


# ============ PPT 服务客户端 ============

_TERMINAL = {"done", "failed", "not_found"}


def _all_terminal(items: list[dict]) -> bool:
    return all(it.get("status") in _TERMINAL for it in items)


def _post_json(url: str, payload: dict, timeout: int = 60):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")
        raise RuntimeError(f"HTTP {e.code} @ {url}: {detail[:300]}") from e


def submit_ppt(content: str, *, ppt_base_url: str, concurrency: int = 40,
               prompt: str = "请根据文稿内容制作幻灯片", timeout: int = 60) -> str:
    """提交异步生成任务，返回 task_id。"""
    data = _post_json(
        ppt_base_url.rstrip("/") + "/generate/text/async",
        {"content": content, "prompt": prompt, "language": "zh",
         "aspect_ratio": "16:9", "mode": "parallel", "concurrency": concurrency},
        timeout=timeout,
    )
    return data["task_id"]


def batch_poll(task_ids: list[str], *, ppt_base_url: str, interval: int = 30,
               max_wait: int = 3600, log=print) -> list[dict]:
    """每 interval 秒 POST /tasks/batch，直到全部终态；返回最终 tasks 列表（顺序同 task_ids）。"""
    url = ppt_base_url.rstrip("/") + "/tasks/batch"
    waited = 0
    while True:
        items = _post_json(url, {"task_ids": task_ids})["tasks"]
        if len(items) != len(task_ids):
            raise RuntimeError(f"/tasks/batch 返回 {len(items)} 条，预期 {len(task_ids)} 条")
        done = sum(1 for it in items if it.get("status") in _TERMINAL)
        log(f"[poll] {done}/{len(task_ids)} 终态 | " +
            " ".join(it.get("status", "?") for it in items))
        if _all_terminal(items):
            return items
        if waited >= max_wait:
            raise TimeoutError(f"批量轮询超时 {max_wait}s")
        time.sleep(interval)
        waited += interval


def download_zip(task_ids: list[str], names: list[str], *, ppt_base_url: str,
                 out_path: str, timeout: int = 300) -> str:
    """调用 /tasks/zip 下载打包结果并写盘，返回 out_path。"""
    body = json.dumps({"task_ids": task_ids, "names": names}).encode("utf-8")
    req = urllib.request.Request(
        ppt_base_url.rstrip("/") + "/tasks/zip", data=body, method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        Path(out_path).write_bytes(r.read())
    return out_path


# ============ 编排 ============

def process_chapter(chapter: dict, syllabus: str, llm: LLMCfg, *,
                    ppt_base_url: str, per_task_concurrency: int, log=print) -> dict:
    """单章流程：生成大纲 → 提交 PPT 任务。返回 {"no","title","task_id"}。（在线程池中并行执行）"""
    t0 = time.time()
    md = gen_outline(chapter, syllabus, llm)
    task_id = submit_ppt(md, ppt_base_url=ppt_base_url, concurrency=per_task_concurrency)
    log(f"[ch{chapter['no']:02d}] 大纲+提交完成 {time.time() - t0:.0f}s task={task_id}")
    return {"no": chapter["no"], "title": chapter["title"], "task_id": task_id}


def main() -> None:
    ap = argparse.ArgumentParser(description="按章并发生成课件 PPT 原型")
    ap.add_argument("--lecture", required=True, help="讲义 docx 路径")
    ap.add_argument("--syllabus", required=True, help="教学大纲 docx 路径")
    ap.add_argument("--ppt-url", default="http://172.16.10.174:8000")
    ap.add_argument("--llm-url", default="https://dashscope.aliyuncs.com/compatible-mode/v1")
    ap.add_argument("--llm-model", default="qwen3.6-flash")
    ap.add_argument("--llm-key", default=os.getenv("DASHSCOPE_API_KEY", ""))
    ap.add_argument("--max-inflight", type=int, default=0, help="同时并发章节数，0=全部")
    ap.add_argument("--per-task-concurrency", type=int, default=40, help="单个PPT任务页级并发(1-40)")
    ap.add_argument("--poll-interval", type=int, default=30)
    ap.add_argument("--out", default="courseware.zip")
    args = ap.parse_args()

    if not args.llm_key:
        raise SystemExit("缺少 LLM key：用 --llm-key 或环境变量 DASHSCOPE_API_KEY 提供")

    llm = LLMCfg(base_url=args.llm_url, api_key=args.llm_key, model=args.llm_model)
    t_start = time.time()

    lecture = extract_docx_text(args.lecture)
    syllabus = extract_docx_text(args.syllabus)
    print(f"[1/4] 讲义 {len(lecture)} 字，大纲 {len(syllabus)} 字")

    chapters = split_chapters(lecture, llm)
    print(f"[2/4] 拆出 {len(chapters)} 章：" +
          "，".join(f"{c['no']}.{c['title']}" for c in chapters))

    workers = args.max_inflight if args.max_inflight > 0 else max(1, len(chapters))
    results: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(process_chapter, ch, syllabus, llm,
                          ppt_base_url=args.ppt_url,
                          per_task_concurrency=args.per_task_concurrency): ch
                for ch in chapters}
        for fut in concurrent.futures.as_completed(futs):
            ch = futs[fut]
            try:
                results.append(fut.result())
            except Exception as e:  # noqa: BLE001
                print(f"[ch{ch['no']:02d}] 失败: {type(e).__name__}: {e}", file=sys.stderr)

    results.sort(key=lambda r: r["no"])
    task_ids = [r["task_id"] for r in results]
    if not task_ids:
        raise SystemExit("没有成功提交的章节任务，终止")
    print(f"[3/4] 已提交 {len(task_ids)} 个任务，开始批量轮询…")

    items = batch_poll(task_ids, ppt_base_url=args.ppt_url, interval=args.poll_interval)
    done = [(r, it) for r, it in zip(results, items) if it.get("status") == "done"]
    failed = [(r, it) for r, it in zip(results, items) if it.get("status") != "done"]
    for r, it in failed:
        print(f"[警告] 第{r['no']}章 {r['title']} 状态={it.get('status')} err={it.get('error')}")
    print(f"[3/4] 完成 {len(done)}/{len(task_ids)}")

    if done:
        ids = [r["task_id"] for r, _ in done]
        names = [f"{r['no']:02d}_{r['title']}" for r, _ in done]
        download_zip(ids, names, ppt_base_url=args.ppt_url, out_path=args.out)
        print(f"[4/4] 已保存 {args.out}（含 {len(ids)} 份 pptx），总耗时 {time.time() - t_start:.0f}s")
    else:
        print("[4/4] 无成功任务，未生成 zip")


if __name__ == "__main__":
    main()

import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import chapter_ppt_gen as m  # noqa: E402


def test_strip_think():
    assert m._strip_think("<think>推理</think>结果") == "结果"
    assert m._strip_think("无思考") == "无思考"


def test_parse_json_array_strips_fences():
    raw = '```json\n[{"no": 1, "title": "甲", "heading": "第 1 章：甲"}]\n```'
    assert m._parse_json_array(raw) == [{"no": 1, "title": "甲", "heading": "第 1 章：甲"}]


def test_parse_json_array_plain():
    assert m._parse_json_array('[{"no":2,"title":"乙","heading":"第 2 章：乙"}]') == [
        {"no": 2, "title": "乙", "heading": "第 2 章：乙"}
    ]


def test_paragraphs_from_document_xml():
    xml = (
        "<w:body>"
        "<w:p><w:r><w:t>第 1 章：概述</w:t></w:r></w:p>"
        "<w:p></w:p>"
        "<w:p><w:r><w:t>正文</w:t></w:r><w:r><w:t>内容</w:t></w:r></w:p>"
        "</w:body>"
    )
    assert m._paragraphs_from_document_xml(xml) == ["第 1 章：概述", "正文内容"]


def test_slice_by_headings_splits_and_keeps_inline_refs_in_body():
    text = "前言\n第 1 章：甲\n甲的内容\n参考《X》第 9 章 内容\n第 2 章：乙\n乙的内容"
    headings = [
        {"no": 1, "title": "甲", "heading": "第 1 章：甲"},
        {"no": 2, "title": "乙", "heading": "第 2 章：乙"},
    ]
    chs = m._slice_by_headings(text, headings)
    assert len(chs) == 2
    assert chs[0]["no"] == 1 and chs[0]["title"] == "甲"
    assert "甲的内容" in chs[0]["content"]
    assert "参考《X》第 9 章 内容" in chs[0]["content"]  # 内联引用留在第1章正文
    assert "第 2 章" not in chs[0]["content"]            # 不越界
    assert "乙的内容" in chs[1]["content"]


def test_slice_by_headings_fallback_regex_when_heading_missing():
    # heading 文本与原文不完全一致时，回退用 第N章 正则定位
    text = "第 1 章 甲\n内容甲\n第 2 章 乙\n内容乙"
    headings = [
        {"no": 1, "title": "甲", "heading": "第1章：甲"},  # 故意不匹配
        {"no": 2, "title": "乙", "heading": "第2章：乙"},
    ]
    chs = m._slice_by_headings(text, headings)
    assert [c["no"] for c in chs] == [1, 2]
    assert "内容甲" in chs[0]["content"]
    assert "内容乙" in chs[1]["content"]


def test_slice_by_headings_line_anchored_ignores_same_number_inline_ref():
    text = "第 1 章：甲\n详见第 2 章：乙 的说明\n第 2 章：乙\n乙的正文"
    headings = [
        {"no": 1, "title": "甲", "heading": "第 1 章：甲"},
        {"no": 2, "title": "乙", "heading": "第 2 章：乙"},
    ]
    chs = m._slice_by_headings(text, headings)
    assert len(chs) == 2
    assert "详见第 2 章：乙 的说明" in chs[0]["content"]   # 行中的内联引用留在第1章
    assert chs[1]["content"].startswith("第 2 章：乙")      # 第2章从真正的标题行开始
    assert "乙的正文" in chs[1]["content"]


class _FakeResp:
    def __init__(self, payload):
        self._b = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._b


def test_llm_chat_parses_and_strips_think(monkeypatch):
    payload = {"choices": [{"message": {"content": "<think>z</think>你好"}}]}
    monkeypatch.setattr(m.urllib.request, "urlopen", lambda req, timeout=0: _FakeResp(payload))
    out = m.llm_chat([{"role": "user", "content": "hi"}], m.LLMCfg("http://x", "k", "qwen3.6-flash"))
    assert out == "你好"


def test_split_chapters_composes_llm_and_slicer(monkeypatch):
    text = "第 1 章：甲\n甲内容\n第 2 章：乙\n乙内容"
    arr = [
        {"no": 1, "title": "甲", "heading": "第 1 章：甲"},
        {"no": 2, "title": "乙", "heading": "第 2 章：乙"},
    ]
    monkeypatch.setattr(m, "llm_chat", lambda messages, llm, **kw: json.dumps(arr))
    chs = m.split_chapters(text, m.LLMCfg("http://x", "k", "qwen3.6-flash"))
    assert [c["no"] for c in chs] == [1, 2]
    assert "甲内容" in chs[0]["content"]


def test_llm_chat_raises_on_empty_choices(monkeypatch):
    import pytest
    monkeypatch.setattr(m.urllib.request, "urlopen",
                        lambda req, timeout=0: _FakeResp({"choices": []}))
    with pytest.raises(RuntimeError) as ei:
        m.llm_chat([{"role": "user", "content": "hi"}], m.LLMCfg("http://x", "k", "q"))
    assert "choices" in str(ei.value).lower()


def test_llm_chat_wraps_http_error(monkeypatch):
    import io
    import urllib.error
    import pytest

    def boom(req, timeout=0):
        raise urllib.error.HTTPError("http://x", 429, "Too Many", {}, io.BytesIO(b"rate limited"))

    monkeypatch.setattr(m.urllib.request, "urlopen", boom)
    with pytest.raises(RuntimeError) as ei:
        m.llm_chat([{"role": "user", "content": "hi"}], m.LLMCfg("http://x", "k", "q"))
    msg = str(ei.value)
    assert "429" in msg and "rate limited" in msg


def test_all_terminal():
    assert m._all_terminal([{"status": "done"}, {"status": "failed"}, {"status": "not_found"}])
    assert not m._all_terminal([{"status": "done"}, {"status": "running"}])


def test_submit_ppt_returns_task_id(monkeypatch):
    captured = {}

    def fake_urlopen(req, timeout=0):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp({"task_id": "T1", "status": "pending"})

    monkeypatch.setattr(m.urllib.request, "urlopen", fake_urlopen)
    tid = m.submit_ppt("# md", ppt_base_url="http://ppt:8000", concurrency=8)
    assert tid == "T1"
    assert captured["url"] == "http://ppt:8000/generate/text/async"
    assert captured["body"]["concurrency"] == 8
    assert captured["body"]["mode"] == "parallel"


def test_download_zip_writes_file(monkeypatch, tmp_path):
    class _Raw:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"ZIPBYTES"

    monkeypatch.setattr(m.urllib.request, "urlopen", lambda req, timeout=0: _Raw())
    out = tmp_path / "c.zip"
    m.download_zip(["T1"], ["第1章"], ppt_base_url="http://ppt:8000", out_path=str(out))
    assert out.read_bytes() == b"ZIPBYTES"


def test_batch_poll_loops_until_terminal(monkeypatch):
    seq = [
        {"tasks": [{"status": "running"}, {"status": "pending"}]},
        {"tasks": [{"status": "done"}, {"status": "running"}]},
        {"tasks": [{"status": "done"}, {"status": "done"}]},
    ]
    calls = {"n": 0}

    def fake_post(url, payload, timeout=60):
        r = seq[calls["n"]]
        calls["n"] += 1
        return r

    monkeypatch.setattr(m, "_post_json", fake_post)
    monkeypatch.setattr(m.time, "sleep", lambda *_: None)
    items = m.batch_poll(["a", "b"], ppt_base_url="http://ppt:8000", interval=0, log=lambda *_: None)
    assert calls["n"] == 3
    assert [it["status"] for it in items] == ["done", "done"]


def test_batch_poll_timeout(monkeypatch):
    import pytest
    monkeypatch.setattr(m, "_post_json",
                        lambda url, payload, timeout=60: {"tasks": [{"status": "running"}]})
    monkeypatch.setattr(m.time, "sleep", lambda *_: None)
    with pytest.raises(TimeoutError):
        m.batch_poll(["a"], ppt_base_url="http://ppt:8000", interval=1, max_wait=2, log=lambda *_: None)


def test_process_chapter_generates_and_submits(monkeypatch):
    monkeypatch.setattr(m, "gen_outline", lambda ch, syl, llm: "# 大纲")
    monkeypatch.setattr(m, "submit_ppt", lambda md, **kw: "TASK-9")
    res = m.process_chapter(
        {"no": 3, "title": "丙", "content": "x"}, "大纲", m.LLMCfg("u", "k", "qwen3.6-flash"),
        ppt_base_url="http://ppt:8000", per_task_concurrency=5, log=lambda *_: None,
    )
    assert res == {"no": 3, "title": "丙", "task_id": "TASK-9"}

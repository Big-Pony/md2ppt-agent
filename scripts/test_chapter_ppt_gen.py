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

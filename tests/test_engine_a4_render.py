import pytest
from engine_a4 import render
from engine_a4.templates import read_template

REAL = read_template("vertical_list")


@pytest.mark.asyncio
async def test_render_one_success_no_fallback():
    async def fake_chat(messages, llm):
        return REAL
    svg, fb = await render.render_one(
        {"key": "vertical_list", "title": "标题", "items": ["a"], "code": ""},
        llm=None, chat_fn=fake_chat)
    assert "<svg" in svg and fb is False


@pytest.mark.asyncio
async def test_render_one_deterministic_fallback_on_bad_output():
    async def fake_chat(messages, llm):
        return "彻底坏掉没有svg"
    svg, fb = await render.render_one(
        {"key": "vertical_list", "title": "标题", "items": ["要点"], "code": ""},
        llm=None, chat_fn=fake_chat)
    assert svg.startswith("<svg") and svg.endswith("</svg>") and fb is True
    assert "标题" in svg


@pytest.mark.asyncio
async def test_generate_a4_end_to_end_offline(tmp_path):
    md = "# 封面\n- 导论\n\n---\n\n## 正文\n- 甲\n- 乙\n- 丙\n\n---\n\n## 谢谢\n"
    md_path = tmp_path / "ch.md"
    md_path.write_text(md, encoding="utf-8")
    out = tmp_path / "out.pptx"

    async def fake_chat(messages, llm):
        # 规划请求(system 含"版式规划器")返回数组；填充请求返回真实模板
        if "版式规划器" in messages[0]["content"]:
            import json
            return json.dumps([
                {"type": "list", "key": "vertical_list", "title": "封面", "items": []},
                {"type": "list", "key": "kpi_cards", "title": "正文", "items": ["甲", "乙", "丙"]},
                {"type": "list", "key": "agenda_list", "title": "谢谢", "items": []},
            ], ensure_ascii=False)
        return REAL

    rep = await render.generate_a4(str(md_path), str(out), llm=None,
                                   concurrency=4, chat_fn=fake_chat)
    assert rep["pages"] == 3
    assert out.exists() and out.stat().st_size > 0
    assert (tmp_path / "out.keys.json").exists()

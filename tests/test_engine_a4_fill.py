import pytest
from engine_a4 import fill

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
       'width="1280" height="720"><rect width="1280" height="720" fill="#fff"/></svg>')


def test_extract_svg_strips_fence():
    raw = "```svg\n" + SVG + "\n```"
    assert fill.extract_svg(raw) == SVG


def test_extract_svg_no_svg_raises():
    with pytest.raises(ValueError):
        fill.extract_svg("没有svg")


def test_clean_title_strips_slide_prefix():
    assert fill._clean_title("幻灯片 3：封面页") == "封面页"
    assert fill._clean_title("正常标题") == "正常标题"


def test_build_user_contains_title_items_code():
    u = fill.build_user(SVG, {"title": "幻灯片 1：主题", "items": ["要点A", "要点B"], "code": "x=1"})
    assert "主题" in u and "幻灯片 1" not in u
    assert "要点A" in u and "x=1" in u


@pytest.mark.asyncio
async def test_fill_page_editmode_with_fake_chat():
    async def fake_chat(messages, llm):
        # 校验喂进去的是 system+user 两条，user 含模板与内容
        assert messages[0]["role"] == "system"
        assert "模板SVG" in messages[1]["content"]
        return "```\n" + SVG + "\n```"
    out = await fill.fill_page_editmode(
        "vertical_list", {"title": "标题", "items": ["a"], "code": ""},
        llm=None, chat_fn=fake_chat)
    assert out == SVG
